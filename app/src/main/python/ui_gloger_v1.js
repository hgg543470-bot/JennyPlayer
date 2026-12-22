/* [JENNY-FILE-INFO] ui_gloger_v1.js
 * Что здесь:
 *   [FIX-GLOGER-RADIO-V1] Отдельный модуль-миниплеер в шапке для Глогер Радио (https://glogerradio.com/).
 *   - Иконка в шапке (SOURCES_CATALOG_V91, автозакрепление до 8 иконок)
 *   - Управление: ⏮ Пред · ▶ Плей / ⏸ Пауза · ⏭ След, скорость 1x..2x, перемотка
 *   - Умная кнопка сохранения: «⬇ Скачать MP3» для готового аудиофайла или «⏺ Записать эфир» для живого потока
 *   - Поиск, вкладки (Сегодня / Вчера / 7 дней / Важное / Все), отметки прослушанного и запоминание позиции
 *   - Поддержка ссылки с ключом доступа или произвольного аудио/потока в настройках модуля
 *   - Интеграция с «Вырубить все модули» (JENNY_MODULE_KILL_HOOKS_V427)
 */
;(function installGlogerRadioModuleV1() {
    if (window._glogerRadioModuleV1Installed) return;
    window._glogerRadioModuleV1Installed = true;

    var MODAL_ID = 'jennyGlogerModalV1';
    var SOURCE_ID = 'gloger';
    var DEFAULT_SITE = 'https://glogerradio.com/';
    var LS_POS_KEY = 'jenny_gloger_pos_v1';
    var LS_WATCHED_KEY = 'jenny_gloger_watched_v1';
    var LS_SOURCE_URL_KEY = 'jenny_gloger_source_url_v1';
    var LS_SPEED_KEY = 'jenny_gloger_speed_v1';
    var LS_PIN_MIGRATED = 'jenny_gloger_pin_migrated_v1';

    window.JENNY_NEON_SVGS_V92 = window.JENNY_NEON_SVGS_V92 || {};
    window.JENNY_NEON_SVGS_V92.gloger =
        '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="#f0b429" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" style="filter:drop-shadow(0 0 5px rgba(240,180,41,0.75));">' +
            '<rect x="9" y="3" width="6" height="11" rx="3"/>' +
            '<path d="M5.5 11.5a6.5 6.5 0 0 0 13 0"/>' +
            '<line x1="12" y1="18" x2="12" y2="21.5"/>' +
            '<line x1="8.5" y1="21.5" x2="15.5" y2="21.5"/>' +
        '</svg>';

    var state = window._glogerRadioStateV1 = {
        items: [],
        total: 0,
        filtered: 0,
        offset: 0,
        limit: 50,
        hasMore: false,
        tab: 'all',
        query: '',
        currentIdx: -1,
        currentItem: null,
        audio: null,
        isPlaying: false,
        isDownloading: false,
        isRecording: false,
        dlPollTimer: null,
        recPollTimer: null,
        seeking: false,
        speed: 1.0,
        sourceUrl: DEFAULT_SITE,
        loading: false,
        positions: {},
        watched: {}
    };

    try { state.positions = JSON.parse(localStorage.getItem(LS_POS_KEY) || '{}') || {}; } catch (e) {}
    try { state.watched = JSON.parse(localStorage.getItem(LS_WATCHED_KEY) || '{}') || {}; } catch (e) {}
    try {
        var savedUrl = localStorage.getItem(LS_SOURCE_URL_KEY);
        if (savedUrl && /^https?:\/\//i.test(savedUrl)) state.sourceUrl = savedUrl;
    } catch (e) {}
    try {
        var savedSpd = parseFloat(localStorage.getItem(LS_SPEED_KEY) || '1');
        if (savedSpd >= 0.75 && savedSpd <= 2.5) state.speed = savedSpd;
    } catch (e) {}

    function savePositions() {
        try {
            var keys = Object.keys(state.positions);
            if (keys.length > 250) {
                keys.slice(0, keys.length - 200).forEach(function(k) { delete state.positions[k]; });
            }
            localStorage.setItem(LS_POS_KEY, JSON.stringify(state.positions));
        } catch (e) {}
    }

    function saveWatched() {
        try { localStorage.setItem(LS_WATCHED_KEY, JSON.stringify(state.watched)); } catch (e) {}
    }

    function toast(msg) {
        if (typeof window.showToast === 'function') window.showToast(msg);
    }

    function escHtml(s) {
        return String(s || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function fmtSec(sec) {
        sec = Math.max(0, Math.floor(sec || 0));
        var h = Math.floor(sec / 3600);
        var m = Math.floor((sec % 3600) / 60);
        var s = sec % 60;
        var pad = function(n) { return n < 10 ? '0' + n : '' + n; };
        return h > 0 ? (h + ':' + pad(m) + ':' + pad(s)) : (pad(m) + ':' + pad(s));
    }

    function setHeaderBadge(txt) {
        if (typeof window.applyHeaderIconBadgeV99 === 'function') {
            try { window.applyHeaderIconBadgeV99(SOURCE_ID, txt || ''); } catch (e) {}
        }
    }

    function pauseMainPlayerIfPlaying() {
        try {
            var mainAudio = document.getElementById('audio') || document.querySelector('audio#player');
            if (mainAudio && !mainAudio.paused) mainAudio.pause();
        } catch (e) {}
        try {
            if (window._radioStateV91 && window._radioStateV91.audio && !window._radioStateV91.audio.paused) {
                window._radioStateV91.audio.pause();
            }
        } catch (e) {}
    }

    function ensureAudio() {
        if (state.audio) return state.audio;
        var a = new Audio();
        a.preload = 'metadata';
        a.playbackRate = state.speed || 1.0;

        a.addEventListener('play', function() {
            state.isPlaying = true;
            pauseMainPlayerIfPlaying();
            updatePlayerUI();
            if (!state.isRecording && !state.isDownloading) setHeaderBadge('▶');
        });

        a.addEventListener('pause', function() {
            state.isPlaying = false;
            updatePlayerUI();
            if (!state.isRecording && !state.isDownloading) setHeaderBadge('');
        });

        a.addEventListener('loadedmetadata', function() {
            a.playbackRate = state.speed || 1.0;
            var it = state.currentItem;
            if (it && !it.is_live && it.mp3) {
                var saved = parseFloat(state.positions[it.mp3] || 0);
                var dur = isFinite(a.duration) ? a.duration : 0;
                if (saved > 3 && (!dur || saved < dur - 12)) {
                    try { a.currentTime = saved; } catch (e) {}
                }
            }
            updatePlayerUI();
        });

        var lastSaveAt = 0;
        a.addEventListener('timeupdate', function() {
            var it = state.currentItem;
            if (it && !it.is_live && it.mp3 && isFinite(a.currentTime)) {
                var now = Date.now();
                if (now - lastSaveAt > 3000) {
                    lastSaveAt = now;
                    var dur = isFinite(a.duration) ? a.duration : 0;
                    if (dur > 0 && a.currentTime >= dur - 10) {
                        delete state.positions[it.mp3];
                    } else if (a.currentTime > 2) {
                        state.positions[it.mp3] = Math.floor(a.currentTime);
                    }
                    savePositions();
                }
            }
            updateSeekBar();
        });

        a.addEventListener('ended', function() {
            var it = state.currentItem;
            if (it && it.mp3) {
                delete state.positions[it.mp3];
                savePositions();
                state.watched[it.id || it.mp3] = 1;
                saveWatched();
                renderList();
            }
            state.isPlaying = false;
            if (state.currentIdx >= 0 && state.currentIdx + 1 < state.items.length) {
                window.glogerPlayIndexV1(state.currentIdx + 1);
            } else {
                updatePlayerUI();
                setHeaderBadge('');
            }
        });

        a.addEventListener('error', function() {
            state.isPlaying = false;
            updatePlayerUI();
            if (!state.isRecording && !state.isDownloading) setHeaderBadge('');
            toast('⚠️ Ошибка воспроизведения Глогер Радио');
        });

        state.audio = a;
        return a;
    }

    function streamUrlForItem(it) {
        if (!it) return '';
        if (it.custom_url) {
            return '/api/gloger/stream?u=' + encodeURIComponent(it.custom_url);
        }
        return '/api/gloger/stream?mp3=' + encodeURIComponent(it.mp3 || '');
    }

    function updateSeekBar() {
        var rng = document.getElementById('glogerSeekRangeV1');
        var tCur = document.getElementById('glogerTimeCurV1');
        var tDur = document.getElementById('glogerTimeDurV1');
        var a = state.audio;
        var it = state.currentItem;
        if (!rng || !tCur || !tDur) return;

        if (!it || !a) {
            rng.disabled = true;
            rng.value = 0;
            tCur.textContent = '00:00';
            tDur.textContent = '--:--';
            return;
        }
        if (it.is_live) {
            rng.disabled = true;
            rng.max = 100;
            rng.value = 100;
            tCur.textContent = 'LIVE ' + fmtSec(a.currentTime || 0);
            tDur.textContent = 'ЭФИР';
            return;
        }
        var dur = (isFinite(a.duration) && a.duration > 0) ? a.duration : 0;
        var cur = isFinite(a.currentTime) ? a.currentTime : 0;
        rng.disabled = dur <= 0;
        if (!state.seeking) {
            rng.max = dur > 0 ? Math.floor(dur) : 100;
            rng.value = dur > 0 ? Math.floor(cur) : 0;
        }
        tCur.textContent = fmtSec(cur);
        tDur.textContent = dur > 0 ? fmtSec(dur) : (it.duration || '--:--');
    }

    function updateActionButton() {
        var btn = document.getElementById('glogerActionBtnV1');
        if (!btn) return;
        var it = state.currentItem;

        if (!it) {
            btn.disabled = true;
            btn.style.background = '#21262d';
            btn.style.color = '#8b949e';
            btn.textContent = '⬇ Скачать MP3 (выбери выпуск)';
            return;
        }

        btn.disabled = false;
        if (it.is_live) {
            if (state.isRecording) {
                btn.style.background = '#da3633';
                btn.style.color = '#ffffff';
            } else {
                btn.style.background = '#238636';
                btn.style.color = '#ffffff';
                btn.textContent = '⏺ Записать эфир';
            }
        } else {
            if (state.isDownloading) {
                btn.style.background = '#9e6a03';
                btn.style.color = '#ffffff';
            } else {
                btn.style.background = '#1f6feb';
                btn.style.color = '#ffffff';
                btn.textContent = '⬇ Скачать MP3 в библиотеку';
            }
        }
    }

    function updatePlayerUI() {
        var titleEl = document.getElementById('glogerNowTitleV1');
        var metaEl = document.getElementById('glogerNowMetaV1');
        var badgeEl = document.getElementById('glogerTypeBadgeV1');
        var playBtn = document.getElementById('glogerPlayBtnV1');
        var spdBtn = document.getElementById('glogerSpeedBtnV1');
        var it = state.currentItem;

        if (titleEl) {
            titleEl.textContent = it
                ? ((it.id ? ('#' + it.id + ': ') : '') + it.title)
                : 'Выбери выпуск ниже или нажми ▶';
        }
        if (metaEl) {
            metaEl.textContent = it
                ? ([it.date, it.duration].filter(Boolean).join(' • ') || (it.is_live ? 'Прямой поток' : 'Готовый аудиофайл'))
                : 'glogerradio.com';
        }
        if (badgeEl) {
            if (!it) {
                badgeEl.textContent = 'MP3';
                badgeEl.style.background = 'rgba(240,180,41,0.16)';
                badgeEl.style.color = '#f0b429';
            } else if (it.is_live) {
                badgeEl.textContent = 'LIVE';
                badgeEl.style.background = 'rgba(218,54,51,0.22)';
                badgeEl.style.color = '#ff7b72';
            } else {
                badgeEl.textContent = 'MP3';
                badgeEl.style.background = 'rgba(63,185,80,0.18)';
                badgeEl.style.color = '#3fb950';
            }
        }
        if (playBtn) {
            playBtn.textContent = state.isPlaying ? '⏸ Пауза' : '▶ Плей';
            playBtn.style.background = state.isPlaying ? '#d29922' : '#238636';
        }
        if (spdBtn) {
            spdBtn.textContent = state.speed + 'x';
        }
        updateSeekBar();
        updateActionButton();
        highlightActiveRow();
    }

    function highlightActiveRow() {
        var list = document.getElementById('glogerListV1');
        if (!list) return;
        var rows = list.querySelectorAll('.gloger-row-v1');
        var curMp3 = state.currentItem ? (state.currentItem.mp3 || state.currentItem.custom_url) : '';
        for (var i = 0; i < rows.length; i++) {
            var r = rows[i];
            var isAct = curMp3 && r.getAttribute('data-key') === curMp3;
            r.style.borderColor = isAct ? '#f0b429' : '#21262d';
            r.style.background = isAct ? 'rgba(240,180,41,0.12)' : '#0d1117';
        }
    }

    function renderList() {
        var list = document.getElementById('glogerListV1');
        var cntEl = document.getElementById('glogerCountInfoV1');
        if (!list) return;

        if (cntEl) {
            cntEl.textContent = state.loading
                ? 'Загрузка каталога...'
                : ('Показано ' + state.items.length + ' из ' + state.filtered + ' (всего ' + state.total + ')');
        }

        if (!state.items.length) {
            list.innerHTML = '<div style="padding:24px 12px;text-align:center;color:#8b949e;font-size:12px;">' +
                (state.loading ? '⏳ Загружаю выпуски Глогер Радио...' : 'Ничего не найдено') + '</div>';
            return;
        }

        var curKey = state.currentItem ? (state.currentItem.mp3 || state.currentItem.custom_url) : '';
        var html = state.items.map(function(it, idx) {
            var key = it.mp3 || it.custom_url || String(idx);
            var isAct = curKey && key === curKey;
            var isDone = Boolean(state.watched[it.id || it.mp3]);
            var savedPos = it.mp3 ? (state.positions[it.mp3] || 0) : 0;
            var posBadge = savedPos > 5 ? ('<span style="color:#f0b429;margin-left:6px;">⏱ ' + fmtSec(savedPos) + '</span>') : '';
            var doneBadge = isDone ? '<span style="color:#3fb950;margin-right:4px;">✅</span>' : '';
            return '<div class="gloger-row-v1" data-key="' + escHtml(key) + '" onclick="window.glogerPlayIndexV1(' + idx + ')" ' +
                'style="padding:8px 10px;border-radius:9px;border:1px solid ' + (isAct ? '#f0b429' : '#21262d') + ';background:' + (isAct ? 'rgba(240,180,41,0.12)' : '#0d1117') + ';cursor:pointer;display:flex;flex-direction:column;gap:4px;">' +
                '<div style="font-size:12px;font-weight:700;color:#e6edf3;line-height:1.3;">' +
                    doneBadge +
                    '<span style="color:#f0b429;font-family:monospace;margin-right:5px;">' + escHtml(it.id ? ('#' + it.id) : '•') + '</span>' +
                    escHtml(it.title) +
                '</div>' +
                '<div style="display:flex;justify-content:space-between;align-items:center;font-size:10.5px;color:#8b949e;">' +
                    '<span>' + escHtml(it.date || '') + posBadge + '</span>' +
                    '<span style="font-family:monospace;color:#c9d1d9;font-weight:700;">' + escHtml(it.duration || (it.is_live ? 'LIVE' : '')) + '</span>' +
                '</div>' +
            '</div>';
        }).join('');

        if (state.hasMore) {
            html += '<button type="button" onclick="window.glogerLoadMoreV1()" style="width:100%;padding:9px;border-radius:8px;border:1px solid #30363d;background:#161b22;color:#58a6ff;font-size:12px;font-weight:700;cursor:pointer;">⬇ Показать ещё выпуски</button>';
        }
        list.innerHTML = html;
    }

    window.glogerPlayIndexV1 = function(idx) {
        if (idx < 0 || idx >= state.items.length) return;
        var it = state.items[idx];
        var a = ensureAudio();
        var same = state.currentItem && (state.currentItem.mp3 === it.mp3) && (state.currentItem.custom_url === it.custom_url);
        if (same) {
            window.glogerTogglePlayV1();
            return;
        }
        state.currentIdx = idx;
        state.currentItem = it;
        pauseMainPlayerIfPlaying();
        a.src = streamUrlForItem(it);
        a.playbackRate = state.speed || 1.0;
        a.play().catch(function() {});
        updatePlayerUI();
    };

    window.glogerTogglePlayV1 = function() {
        var a = ensureAudio();
        if (!state.currentItem) {
            if (state.items.length > 0) {
                window.glogerPlayIndexV1(0);
            } else {
                toast('⏳ Сначала загрузите список выпусков');
            }
            return;
        }
        if (a.paused) {
            pauseMainPlayerIfPlaying();
            if (!a.src) a.src = streamUrlForItem(state.currentItem);
            a.play().catch(function() {});
        } else {
            a.pause();
        }
    };

    window.glogerPrevV1 = function() {
        if (!state.items.length) return;
        var nextIdx = state.currentIdx > 0 ? (state.currentIdx - 1) : (state.items.length - 1);
        window.glogerPlayIndexV1(nextIdx);
    };

    window.glogerNextV1 = function() {
        if (!state.items.length) return;
        var nextIdx = (state.currentIdx >= 0 && state.currentIdx + 1 < state.items.length) ? (state.currentIdx + 1) : 0;
        window.glogerPlayIndexV1(nextIdx);
    };

    window.glogerCycleSpeedV1 = function() {
        var speeds = [1.0, 1.25, 1.5, 1.75, 2.0];
        var idx = speeds.indexOf(state.speed);
        state.speed = speeds[(idx + 1) % speeds.length];
        try { localStorage.setItem(LS_SPEED_KEY, String(state.speed)); } catch (e) {}
        if (state.audio) state.audio.playbackRate = state.speed;
        updatePlayerUI();
    };

    function stopDlPolling() {
        if (state.dlPollTimer) {
            clearInterval(state.dlPollTimer);
            state.dlPollTimer = null;
        }
    }

    function stopRecPolling() {
        if (state.recPollTimer) {
            clearInterval(state.recPollTimer);
            state.recPollTimer = null;
        }
    }

    window.glogerActionClickV1 = async function() {
        var it = state.currentItem;
        if (!it) return;

        if (it.is_live) {
            if (state.isRecording) {
                try {
                    var rStop = await fetch('/api/gloger/record_stop', { method: 'POST' });
                    var dStop = await rStop.json();
                    state.isRecording = false;
                    stopRecPolling();
                    setHeaderBadge(state.isPlaying ? '▶' : '');
                    updateActionButton();
                    toast('✅ Эфир сохранён: ' + (dStop.filename || 'MP3') + ' (' + (dStop.size_mb || 0) + ' МБ)');
                    if (typeof window.fetchData === 'function') window.fetchData();
                } catch (e) {
                    toast('⚠️ Ошибка остановки записи');
                }
                return;
            }
            try {
                var rStart = await fetch('/api/gloger/record_start', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ mp3: it.mp3 || '', url: it.custom_url || '', title: it.title || 'Gloger_Live' })
                });
                var dStart = await rStart.json();
                if (dStart.status !== 'ok') {
                    toast('⚠️ ' + (dStart.error || 'Не удалось начать запись'));
                    return;
                }
                state.isRecording = true;
                setHeaderBadge('⏺');
                updateActionButton();
                stopRecPolling();
                state.recPollTimer = setInterval(async function() {
                    try {
                        var rs = await fetch('/api/gloger/record_status');
                        var ds = await rs.json();
                        var btn = document.getElementById('glogerActionBtnV1');
                        if (!ds.active) {
                            state.isRecording = false;
                            stopRecPolling();
                            setHeaderBadge(state.isPlaying ? '▶' : '');
                            updateActionButton();
                            return;
                        }
                        if (btn) {
                            btn.textContent = '⏹ Стоп запись (' + fmtSec(ds.elapsed_sec) + ' • ' + (ds.size_mb || 0) + ' МБ)';
                        }
                    } catch (e) {}
                }, 1000);
            } catch (e) {
                toast('⚠️ Ошибка запуска записи');
            }
            return;
        }

        if (state.isDownloading) {
            try { await fetch('/api/gloger/download_cancel', { method: 'POST' }); } catch (e) {}
            state.isDownloading = false;
            stopDlPolling();
            setHeaderBadge(state.isPlaying ? '▶' : '');
            updateActionButton();
            toast('⏹ Скачивание отменено');
            return;
        }

        try {
            var rDl = await fetch('/api/gloger/download', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    id: it.id || '',
                    mp3: it.mp3 || '',
                    url: it.custom_url || '',
                    title: it.title || ''
                })
            });
            var dDl = await rDl.json();
            if (dDl.status !== 'ok') {
                toast('⚠️ ' + (dDl.error || 'Не удалось начать скачивание'));
                return;
            }
            state.isDownloading = true;
            setHeaderBadge('⬇');
            updateActionButton();
            stopDlPolling();
            state.dlPollTimer = setInterval(async function() {
                try {
                    var rSt = await fetch('/api/gloger/download_status');
                    var dSt = await rSt.json();
                    var btn = document.getElementById('glogerActionBtnV1');
                    if (dSt.active) {
                        var pct = dSt.percent || 0;
                        setHeaderBadge('⬇' + pct + '%');
                        if (btn) {
                            btn.textContent = '⏳ Скачивание ' + pct + '% (' + (dSt.downloaded_mb || 0) + '/' + (dSt.total_mb || '?') + ' МБ) — Отмена';
                        }
                        return;
                    }
                    state.isDownloading = false;
                    stopDlPolling();
                    setHeaderBadge(state.isPlaying ? '▶' : '');
                    updateActionButton();
                    if (dSt.status === 'done') {
                        toast('✅ Скачано в библиотеку: ' + (dSt.filename || 'MP3'));
                        if (typeof window.fetchData === 'function') window.fetchData();
                    } else if (dSt.status === 'error') {
                        toast('⚠️ Ошибка скачивания: ' + (dSt.error || ''));
                    }
                } catch (e) {}
            }, 700);
        } catch (e) {
            toast('⚠️ Ошибка скачивания');
        }
    };

    window.glogerLoadCatalogV1 = async function(forceRefresh, append) {
        state.loading = true;
        if (!append) {
            state.offset = 0;
            state.items = [];
        }
        renderList();
        try {
            var qs = 'tab=' + encodeURIComponent(state.tab) +
                '&q=' + encodeURIComponent(state.query) +
                '&offset=' + state.offset +
                '&limit=' + state.limit +
                '&refresh=' + (forceRefresh ? '1' : '0') +
                '&source_url=' + encodeURIComponent(state.sourceUrl || DEFAULT_SITE);
            var r = await fetch('/api/gloger/catalog?' + qs);
            var d = await r.json();
            if (d.status !== 'ok') {
                toast('⚠️ ' + (d.error || 'Ошибка загрузки каталога'));
                state.loading = false;
                renderList();
                return;
            }
            state.total = d.total || 0;
            state.filtered = d.filtered || 0;
            state.hasMore = Boolean(d.has_more);
            if (append) {
                state.items = state.items.concat(d.items || []);
            } else {
                state.items = d.items || [];
            }
            state.offset = state.items.length;
        } catch (e) {
            toast('⚠️ Нет связи с сервером Глогер Радио');
        } finally {
            state.loading = false;
            renderList();
            updatePlayerUI();
        }
    };

    window.glogerLoadMoreV1 = function() {
        window.glogerLoadCatalogV1(false, true);
    };

    window.glogerSetTabV1 = function(tab) {
        state.tab = tab;
        var pills = document.querySelectorAll('.gloger-tab-v1');
        for (var i = 0; i < pills.length; i++) {
            var active = pills[i].getAttribute('data-tab') === tab;
            pills[i].style.background = active ? 'rgba(240,180,41,0.22)' : '#161b22';
            pills[i].style.borderColor = active ? '#f0b429' : '#30363d';
            pills[i].style.color = active ? '#f0b429' : '#8b949e';
        }
        window.glogerLoadCatalogV1(false, false);
    };

    var searchDebounce = null;
    window.glogerOnSearchV1 = function(val) {
        state.query = String(val || '').trim();
        clearTimeout(searchDebounce);
        searchDebounce = setTimeout(function() {
            window.glogerLoadCatalogV1(false, false);
        }, 280);
    };

    window.glogerToggleSettingsV1 = function() {
        var box = document.getElementById('glogerSettingsBoxV1');
        if (box) box.style.display = (box.style.display === 'none') ? 'flex' : 'none';
    };

    window.glogerApplyCustomUrlV1 = async function() {
        var inp = document.getElementById('glogerCustomUrlInpV1');
        var raw = inp ? inp.value.trim() : '';
        if (!raw) {
            state.sourceUrl = DEFAULT_SITE;
            try { localStorage.setItem(LS_SOURCE_URL_KEY, DEFAULT_SITE); } catch (e) {}
            window.glogerToggleSettingsV1();
            window.glogerLoadCatalogV1(true, false);
            return;
        }
        if (!/^https?:\/\//i.test(raw)) raw = 'https://' + raw;

        if (/glogerradio\.com/i.test(raw) && !/\.mp3(\?|$)/i.test(raw)) {
            state.sourceUrl = raw;
            try { localStorage.setItem(LS_SOURCE_URL_KEY, raw); } catch (e) {}
            window.glogerToggleSettingsV1();
            toast('🔄 Обновляю каталог Глогер Радио...');
            window.glogerLoadCatalogV1(true, false);
            return;
        }

        toast('🔎 Проверяю источник (поток или аудиофайл)...');
        try {
            var rp = await fetch('/api/gloger/probe', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url: raw })
            });
            var dp = await rp.json();
            var isLive = Boolean(dp && dp.is_live);
            var title = (dp && dp.icy_name) || raw.split('/').pop().split('?')[0] || 'Внешний источник';
            var customItem = {
                id: isLive ? 'LIVE' : 'URL',
                mp3: '',
                custom_url: raw,
                title: title,
                duration: isLive ? 'LIVE' : '',
                date: isLive ? 'Прямой эфир' : 'Готовый файл',
                is_live: isLive
            };
            state.items.unshift(customItem);
            state.currentIdx = 0;
            state.currentItem = customItem;
            var a = ensureAudio();
            pauseMainPlayerIfPlaying();
            a.src = streamUrlForItem(customItem);
            a.play().catch(function() {});
            renderList();
            updatePlayerUI();
            window.glogerToggleSettingsV1();
            toast(isLive ? '🔴 Подключён живой эфир (доступна запись)' : '🎵 Открыт готовый аудиофайл (доступно скачивание)');
        } catch (e) {
            toast('⚠️ Не удалось проверить URL');
        }
    };

    window.minimizeGlogerModalV1 = function() {
        var m = document.getElementById(MODAL_ID);
        if (m) m.style.setProperty('display', 'none', 'important');
    };

    window.openGlogerModalV1 = function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        var ex = document.getElementById(MODAL_ID);
        if (ex) {
            var isHid = (ex.style.display === 'none' || getComputedStyle(ex).display === 'none');
            ex.style.setProperty('display', isHid ? 'flex' : 'none', 'important');
            if (isHid) updatePlayerUI();
            return;
        }

        var m = document.createElement('div');
        m.id = MODAL_ID;
        m.className = 'jenny-modal-backdrop-v71';
        m.onclick = function(e) { if (e.target === m) window.minimizeGlogerModalV1(); };

        m.innerHTML =
            '<div class="jenny-modal-card-v71" onclick="event.stopPropagation()" style="max-width:450px;max-height:88vh;display:flex;flex-direction:column;">' +
                '<div class="jenny-modal-hdr-v71" style="background:linear-gradient(90deg,rgba(240,180,41,0.22),rgba(190,115,35,0.20));">' +
                    '<span style="color:#f0b429;font-weight:900;font-size:13px;display:flex;align-items:center;gap:6px;">' +
                        window.JENNY_NEON_SVGS_V92.gloger +
                        '<span>ГЛОГЕР РАДИО</span>' +
                    '</span>' +
                    '<div style="display:flex;gap:5px;align-items:center;">' +
                        '<button type="button" onclick="window.glogerLoadCatalogV1(true,false)" title="Обновить выпуски" style="padding:4px 7px;font-size:11px;border-radius:7px;background:rgba(240,180,41,0.16);border:1px solid #f0b429;color:#f0b429;font-weight:bold;">🔄</button>' +
                        '<button type="button" onclick="window.glogerToggleSettingsV1()" title="Ссылка / Поток" style="padding:4px 7px;font-size:11px;border-radius:7px;background:rgba(88,166,255,0.14);border:1px solid #58a6ff;color:#58a6ff;font-weight:bold;">⚙️</button>' +
                        '<button type="button" onclick="window.minimizeGlogerModalV1()" style="padding:4px 9px;font-size:11px;border-radius:7px;background:rgba(88,166,255,0.18);border:1px solid #58a6ff;color:#58a6ff;font-weight:bold;">➖ В фон</button>' +
                    '</div>' +
                '</div>' +

                '<div id="glogerSettingsBoxV1" style="display:none;flex-direction:column;gap:6px;padding:9px 12px;background:#11161f;border-bottom:1px solid #f0b429;">' +
                    '<div style="font-size:11px;color:#c9d1d9;line-height:1.35;">Ссылка Глогер Радио (с ключом доступа) или прямой URL потока / MP3:</div>' +
                    '<div style="display:flex;gap:6px;">' +
                        '<input type="text" id="glogerCustomUrlInpV1" value="' + escHtml(state.sourceUrl) + '" placeholder="https://glogerradio.com/" style="flex:1;padding:6px 8px;font-size:11.5px;background:#06080b;color:#e6edf3;border:1px solid #30363d;border-radius:7px;">' +
                        '<button type="button" onclick="window.glogerApplyCustomUrlV1()" style="padding:6px 10px;border-radius:7px;border:none;background:#f0b429;color:#000;font-weight:800;font-size:11.5px;">ОК</button>' +
                    '</div>' +
                '</div>' +

                '<div style="padding:10px 12px;background:#090d14;border-bottom:1px solid #21262d;display:flex;flex-direction:column;gap:8px;">' +
                    '<div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">' +
                        '<div style="flex:1;min-width:0;">' +
                            '<div id="glogerNowTitleV1" style="font-size:12px;font-weight:800;color:#e6edf3;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">Выбери выпуск ниже или нажми ▶</div>' +
                            '<div id="glogerNowMetaV1" style="font-size:10.5px;color:#8b949e;margin-top:2px;">glogerradio.com</div>' +
                        '</div>' +
                        '<span id="glogerTypeBadgeV1" style="padding:2px 7px;border-radius:6px;font-size:10px;font-weight:900;font-family:monospace;background:rgba(240,180,41,0.16);color:#f0b429;flex-shrink:0;">MP3</span>' +
                    '</div>' +

                    '<div style="display:flex;align-items:center;gap:8px;">' +
                        '<span id="glogerTimeCurV1" style="font-size:10.5px;font-family:monospace;color:#c9d1d9;min-width:44px;">00:00</span>' +
                        '<input type="range" id="glogerSeekRangeV1" min="0" max="100" value="0" disabled style="flex:1;accent-color:#f0b429;cursor:pointer;">' +
                        '<span id="glogerTimeDurV1" style="font-size:10.5px;font-family:monospace;color:#8b949e;min-width:44px;text-align:right;">--:--</span>' +
                    '</div>' +

                    '<div style="display:flex;align-items:center;gap:6px;">' +
                        '<button type="button" onclick="window.glogerPrevV1()" style="flex:1;padding:8px 6px;border-radius:8px;border:1px solid #30363d;background:#161b22;color:#e6edf3;font-size:12px;font-weight:800;cursor:pointer;">⏮ Пред</button>' +
                        '<button type="button" id="glogerPlayBtnV1" onclick="window.glogerTogglePlayV1()" style="flex:1.4;padding:8px 8px;border-radius:8px;border:none;background:#238636;color:#fff;font-size:12.5px;font-weight:900;cursor:pointer;">▶ Плей</button>' +
                        '<button type="button" onclick="window.glogerNextV1()" style="flex:1;padding:8px 6px;border-radius:8px;border:1px solid #30363d;background:#161b22;color:#e6edf3;font-size:12px;font-weight:800;cursor:pointer;">⏭ След</button>' +
                        '<button type="button" id="glogerSpeedBtnV1" onclick="window.glogerCycleSpeedV1()" title="Скорость" style="padding:8px 8px;border-radius:8px;border:1px solid #30363d;background:#161b22;color:#f0b429;font-size:11.5px;font-weight:800;font-family:monospace;cursor:pointer;">' + state.speed + 'x</button>' +
                    '</div>' +

                    '<button type="button" id="glogerActionBtnV1" onclick="window.glogerActionClickV1()" disabled style="width:100%;padding:8px;border-radius:8px;border:none;background:#21262d;color:#8b949e;font-size:12px;font-weight:800;cursor:pointer;">⬇ Скачать MP3 (выбери выпуск)</button>' +
                '</div>' +

                '<div style="padding:8px 12px 6px;background:#0b0f17;border-bottom:1px solid #21262d;display:flex;flex-direction:column;gap:6px;">' +
                    '<input type="text" id="glogerSearchInpV1" placeholder="🔍 Поиск выпуска или номера..." oninput="window.glogerOnSearchV1(this.value)" style="width:100%;box-sizing:border-box;padding:7px 10px;font-size:12px;background:#06080b;color:#e6edf3;border:1px solid #30363d;border-radius:8px;">' +
                    '<div style="display:flex;gap:5px;overflow-x:auto;padding-bottom:2px;">' +
                        '<button type="button" class="gloger-tab-v1" data-tab="all" onclick="window.glogerSetTabV1(\'all\')" style="padding:4px 9px;border-radius:7px;border:1px solid #f0b429;background:rgba(240,180,41,0.22);color:#f0b429;font-size:11px;font-weight:700;white-space:nowrap;">Все</button>' +
                        '<button type="button" class="gloger-tab-v1" data-tab="today" onclick="window.glogerSetTabV1(\'today\')" style="padding:4px 9px;border-radius:7px;border:1px solid #30363d;background:#161b22;color:#8b949e;font-size:11px;font-weight:700;white-space:nowrap;">Сегодня</button>' +
                        '<button type="button" class="gloger-tab-v1" data-tab="yesterday" onclick="window.glogerSetTabV1(\'yesterday\')" style="padding:4px 9px;border-radius:7px;border:1px solid #30363d;background:#161b22;color:#8b949e;font-size:11px;font-weight:700;white-space:nowrap;">Вчера</button>' +
                        '<button type="button" class="gloger-tab-v1" data-tab="week" onclick="window.glogerSetTabV1(\'week\')" style="padding:4px 9px;border-radius:7px;border:1px solid #30363d;background:#161b22;color:#8b949e;font-size:11px;font-weight:700;white-space:nowrap;">7 дней</button>' +
                        '<button type="button" class="gloger-tab-v1" data-tab="important" onclick="window.glogerSetTabV1(\'important\')" style="padding:4px 9px;border-radius:7px;border:1px solid #30363d;background:#161b22;color:#8b949e;font-size:11px;font-weight:700;white-space:nowrap;">Важное</button>' +
                    '</div>' +
                    '<div id="glogerCountInfoV1" style="font-size:10.5px;color:#8b949e;">Загрузка...</div>' +
                '</div>' +

                '<div id="glogerListV1" style="flex:1;overflow-y:auto;padding:8px 12px 12px;display:flex;flex-direction:column;gap:6px;min-height:180px;"></div>' +
            '</div>';

        document.body.appendChild(m);

        var rng = document.getElementById('glogerSeekRangeV1');
        if (rng) {
            rng.addEventListener('input', function() {
                state.seeking = true;
                var tCur = document.getElementById('glogerTimeCurV1');
                if (tCur) tCur.textContent = fmtSec(parseFloat(rng.value || 0));
            });
            rng.addEventListener('change', function() {
                state.seeking = false;
                if (state.audio && isFinite(state.audio.duration)) {
                    try { state.audio.currentTime = parseFloat(rng.value || 0); } catch (e) {}
                }
            });
        }

        updatePlayerUI();
        if (!state.items.length) {
            window.glogerLoadCatalogV1(false, false);
        } else {
            renderList();
        }
    };

    function registerHeaderModule() {
        window.SOURCES_CATALOG_V91 = window.SOURCES_CATALOG_V91 || [];
        if (!window.SOURCES_CATALOG_V91.some(function(s) { return s && s.id === SOURCE_ID; })) {
            window.SOURCES_CATALOG_V91.push({
                id: SOURCE_ID,
                svg: window.JENNY_NEON_SVGS_V92.gloger,
                title: 'Глогер Радио (Мини-плеер)'
            });
        }

        if (typeof window.readLockedPinnedSourcesV236 === 'function' && !window.readLockedPinnedSourcesV236._glogerV1Patched) {
            var origRead = window.readLockedPinnedSourcesV236;
            window.readLockedPinnedSourcesV236 = function() {
                var arr = origRead.apply(this, arguments) || [];
                if (!localStorage.getItem(LS_PIN_MIGRATED)) {
                    try { localStorage.setItem(LS_PIN_MIGRATED, '1'); } catch (e) {}
                    if (arr.indexOf(SOURCE_ID) === -1) arr.push(SOURCE_ID);
                    try { localStorage.setItem('jenny_pinned_sources_locked_v236', JSON.stringify(arr.slice(0, 8))); } catch (e) {}
                }
                return arr.slice(0, 8);
            };
            window.readLockedPinnedSourcesV236._glogerV1Patched = true;
        }

        if (typeof window.writeLockedPinnedSourcesV236 === 'function' && !window.writeLockedPinnedSourcesV236._glogerV1Patched) {
            window.writeLockedPinnedSourcesV236 = function(arr) {
                var clean8 = Array.isArray(arr) ? arr.slice(0, 8) : [];
                window._lockedPinnedSourcesV236 = clean8.slice();
                window.appConfig = window.appConfig || {};
                window.appConfig.pinnedSourcesV91 = clean8.slice();
                try { localStorage.setItem('jenny_pinned_sources_locked_v236', JSON.stringify(clean8)); } catch (e) {}
                try { localStorage.setItem('ytm_config', JSON.stringify(window.appConfig)); } catch (e) {}
                if (typeof window.syncPersistentUserDataV218 === 'function') window.syncPersistentUserDataV218(true);
            };
            window.writeLockedPinnedSourcesV236._glogerV1Patched = true;
        }

        if (typeof window.triggerSourceActionV91 === 'function' && !window.triggerSourceActionV91._glogerV1Patched) {
            var origTrigger = window.triggerSourceActionV91;
            window.triggerSourceActionV91 = function(srcId, ev) {
                if (srcId === SOURCE_ID) {
                    if (ev && ev.stopPropagation) ev.stopPropagation();
                    var menu = document.getElementById('jennySourcesDropMenuV91');
                    if (menu) menu.style.display = 'none';
                    [
                        'jennyKhinsiderModalV88',
                        'jennyFlacRadioModalV91',
                        'jennySoundCloudModalV93',
                        'jennyTorrentModalV91',
                        'jennyTorInspectorModalV128',
                        'jennyYoutubeStudioModalV230',
                        'jennySpacesStudioModalV264',
                        'jennyFolderManagerModal'
                    ].forEach(function(id) {
                        var el = document.getElementById(id);
                        if (el) el.style.setProperty('display', 'none', 'important');
                    });
                    window.openGlogerModalV1(ev);
                    return;
                }
                var gm = document.getElementById(MODAL_ID);
                if (gm) gm.style.setProperty('display', 'none', 'important');
                return origTrigger.apply(this, arguments);
            };
            window.triggerSourceActionV91._glogerV1Patched = true;
        }

        window.JENNY_MODULE_KILL_HOOKS_V427 = window.JENNY_MODULE_KILL_HOOKS_V427 || [];
        window.JENNY_MODULE_KILL_HOOKS_V427.push(function() {
            stopDlPolling();
            stopRecPolling();
            state.isDownloading = false;
            state.isRecording = false;
            state.isPlaying = false;
            if (state.audio) {
                try { state.audio.pause(); state.audio.removeAttribute('src'); state.audio.load(); } catch (e) {}
                state.audio = null;
            }
            setHeaderBadge('');
            try { fetch('/api/gloger/stop_all', { method: 'POST' }); } catch (e) {}
            var gm = document.getElementById(MODAL_ID);
            if (gm) try { gm.remove(); } catch (e) {}
        });

        var menu = document.getElementById('jennySourcesDropMenuV91');
        if (menu) menu._builtOnceV236 = false;
        if (typeof window.renderHeaderSourcesHubV91 === 'function') {
            try { window.renderHeaderSourcesHubV91(true); } catch (e) {}
        }
        if (typeof window.renderSourcesSettingsSectionV91 === 'function') {
            try { window.renderSourcesSettingsSectionV91(); } catch (e) {}
        }
    }

    registerHeaderModule();
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', registerHeaderModule);
    } else {
        setTimeout(registerHeaderModule, 350);
    }
})();
