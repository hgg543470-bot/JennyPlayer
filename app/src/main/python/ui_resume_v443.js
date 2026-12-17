/* [JENNY-FILE-INFO] ui_resume_v443.js
 * Что здесь: [FIX-REMEMBER-POS-V443] Галочка «Запоминать позицию» для музыки (дека А) с подгалочкой
 *            «только для файлов длиннее … минут».
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщение пользователя 17.12.2026): «на больших файлах запоминает где остановился, на мелких нет,
 *   играет как с нуля. Надо это исправить на опциональную галочку "запоминать позицию", в ней подгалочка
 *   "только для файлов длительностью более" / поле ввода в минутах».
 *   По коду любой трек запускается с нуля (playTrack сбрасывает часы), а отдельной записи места у музыки не
 *   было вовсе. Откуда бралось «запоминание» у длинных .xflac — по коду и на стенде не найдено (стенд .xflac
 *   не играет). Поэтому здесь место записывается и возвращается явно, одинаково для всех форматов.
 * Как работает:
 *   - пока трек играет, раз в 4 секунды его место пишется в память страницы (localStorage), а также в момент
 *     переключения на другой трек и при сворачивании/закрытии программы;
 *   - при запуске трека, у которого есть запись, место возвращается: у обычных форматов (mp3/opus/ogg/m4a/
 *     flac/wav) — сразу, ещё до первого звука; у .xflac/.wv/.ape/.alac (у них нет штатного проигрывателя) —
 *     обычной перемоткой, как только трек заиграл из памяти;
 *   - трек дослушан до конца (осталось меньше 10 с) или остановлен в первые 5 с — запись стирается, в
 *     следующий раз он начнётся с нуля;
 *   - тот же трек нажат повторно, пока он выбран — начинается с нуля (нажатие = «сначала»);
 *   - в режиме «задом наперёд» место не пишется и не возвращается (там часы зеркальные; см.
 *     [FIX-REVERSE-NEXT-TRACK-V442] — трек должен начинаться с конца);
 *   - ссылки и потоки (YouTube, SoundCloud, радио) не затрагиваются — только файлы из списка.
 * Хранится в localStorage: jenny_resume_cfg_v443 ({on, onlyLong, min}), jenny_resume_map_v443 (до 400 треков,
 *   самые старые записи вытесняются). По умолчанию: включено, «только длиннее» включено, 10 минут — то есть
 *   как пользователь видел до этого (длинные помнят, короткие нет).
 * Проверено на стенде (headless Chromium): mp3 длинный и короткий, возврат на трек, обе галочки.
 * НЕ проверено: .xflac и кусковые длинные треки, Web API-передачи на устройстве.
 */
;(function() {
    if (window._jennyResumeV443Installed) return;
    window._jennyResumeV443Installed = true;

    var CFG_KEY = 'jenny_resume_cfg_v443', MAP_KEY = 'jenny_resume_map_v443';
    var MAX_ENTRIES = 400, HEAD_SEC = 5, TAIL_SEC = 10;
    var NO_STUB_RX = /\.(xflac|wv|ape|alac)$/i;
    var cfg = { on: true, onlyLong: true, min: 10 };
    var map = {};
    var holdSaveUntil = 0;      // пока место возвращается, запись не ведём (иначе затрём её нулём)
    var restoreGen = 0;

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    try {
        var c0 = JSON.parse(localStorage.getItem(CFG_KEY) || 'null');
        if (c0 && typeof c0 === 'object') {
            cfg.on = c0.on !== false;
            cfg.onlyLong = c0.onlyLong !== false;
            var m0 = parseFloat(c0.min);
            if (isFinite(m0) && m0 >= 0) cfg.min = m0;
        }
        var mp0 = JSON.parse(localStorage.getItem(MAP_KEY) || 'null');
        if (mp0 && typeof mp0 === 'object') map = mp0;
    } catch (e) {}

    function saveCfg() { try { localStorage.setItem(CFG_KEY, JSON.stringify(cfg)); } catch (e) {} }
    function saveMap() {
        try {
            var keys = Object.keys(map);
            if (keys.length > MAX_ENTRIES) {
                keys.sort(function(a, b) { return (map[a][2] || 0) - (map[b][2] || 0); });
                keys.slice(0, keys.length - MAX_ENTRIES).forEach(function(k) { delete map[k]; });
            }
            localStorage.setItem(MAP_KEY, JSON.stringify(map));
        } catch (e) {}
    }
    function isRev() { return Boolean(window.isReversed || (window.scrubState && window.scrubState.isPhysicallyReversed)); }
    function isFileTrack(name) {
        if (!name || typeof name !== 'string') return false;
        if (/^(https?:|blob:|data:)/i.test(name)) return false;
        if (window._isYoutubeDeckAActiveV253) return false;
        try { if (typeof window.isYtTaggedNameV262 === 'function' && window.isYtTaggedNameV262(name)) return false; } catch (e) {}
        return /\.[a-z0-9]{2,5}$/i.test(name);
    }
    function isWebGear() {
        var g = (window.appConfig && window.appConfig.gearKeyV66) || '';
        return g === 'web-lock' || g === 'web-shift';
    }
    function curDur(name) {
        var player = document.getElementById('audioPlayer');
        if (window.studioBuffer && window.studioBuffer.duration > 0) return window.studioBuffer.duration;
        if (player && isFinite(player.duration) && player.duration > 0 && player.duration < 864000) return player.duration;
        var meta = (window.lastData && window.lastData.track_meta && window.lastData.track_meta[name]) || {};
        return Number(meta.dur || 0) || 0;
    }
    function curPos() {
        var player = document.getElementById('audioPlayer');
        // на передачах Web API часы памяти стоят — там место берётся у штатного проигрывателя
        if (!isWebGear() && typeof window.getTruePlaybackTimeV74_2 === 'function') {
            var t = window.getTruePlaybackTimeV74_2();
            if (isFinite(t)) return t;
        }
        return (player && isFinite(player.currentTime)) ? player.currentTime : 0;
    }
    function eligible(dur) {
        if (!cfg.on) return false;
        if (cfg.onlyLong && !(dur > cfg.min * 60)) return false;
        return true;
    }

    // запись места текущего трека
    function remember(force) {
        try {
            if (!cfg.on) return;
            var name = window.currentPlayingTrack;
            if (!isFileTrack(name) || isRev()) return;
            if (!force && performance.now() < holdSaveUntil) return;
            var dur = curDur(name), pos = curPos();
            if (!(dur > 0) || !isFinite(pos)) return;
            if (pos < HEAD_SEC || pos > dur - TAIL_SEC) {
                if (map[name]) { delete map[name]; saveMap(); }
                return;
            }
            map[name] = [Math.round(pos * 10) / 10, Math.round(dur), Date.now()];
            saveMap();
        } catch (e) {}
    }
    window._jennyResumeStateV443 = function() { return { cfg: cfg, map: map }; };   // для проверки в отладчике

    setInterval(function() {
        try {
            if (!cfg.on || document.hidden && !window.isStudioPlaying) return;
            var player = document.getElementById('audioPlayer');
            var playing = !window._userPausedV75_2 && (window.isStudioPlaying || (player && !player.paused));
            if (playing) remember(false);
        } catch (e) {}
    }, 4000);
    window.addEventListener('pagehide', function() { remember(false); });
    document.addEventListener('visibilitychange', function() { if (document.hidden) remember(false); });

    // возврат места
    function restoreInto(filename, sec, gen) {
        var player = document.getElementById('audioPlayer');
        var hasStub = Boolean(player && player.getAttribute('src')) && !NO_STUB_RX.test(filename);
        holdSaveUntil = performance.now() + 20000;
        if (hasStub) {
            // штатный проигрыватель уже получил файл — ставим место до первого звука; память потом подхватит его же
            var apply = function() {
                if (gen !== restoreGen || window.currentPlayingTrack !== filename) return;
                try { if (Math.abs((player.currentTime || 0) - sec) > 1.5) player.currentTime = sec; } catch (e) {}
            };
            apply();
            var onMeta = function() {
                player.removeEventListener('loadedmetadata', onMeta);
                if (!(window.isStudioPlaying && window.studioBuffer)) apply();
                holdSaveUntil = performance.now() + 1500;
            };
            player.addEventListener('loadedmetadata', onMeta);
            return;
        }
        // .xflac и подобные: штатного проигрывателя нет — ждём, пока трек заиграет из памяти, и перематываем
        var tries = 0;
        var iv = setInterval(function() {
            tries++;
            if (gen !== restoreGen || window.currentPlayingTrack !== filename || tries > 200) { clearInterval(iv); holdSaveUntil = 0; return; }
            if (window.studioBuffer && window.isStudioPlaying && typeof window.seekDeckAToExactSecondV371 === 'function') {
                clearInterval(iv);
                try { if (!isRev()) window.seekDeckAToExactSecondV371(sec); } catch (e) {}
                holdSaveUntil = performance.now() + 1500;
            }
        }, 150);
    }

    var prevPlayTrack = window.playTrack;
    if (typeof prevPlayTrack === 'function') {
        window.playTrack = function(filename) {
            var outgoing = window.currentPlayingTrack;
            var want = null;
            try {
                restoreGen++;
                if (cfg.on) {
                    if (outgoing && outgoing !== filename) remember(true);
                    if (outgoing === filename) {
                        if (map[filename]) { delete map[filename]; saveMap(); }      // повторное нажатие = «сначала»
                    } else if (isFileTrack(filename) && !isRev() && map[filename]) {
                        var e0 = map[filename], sec = Number(e0[0]), dur = Number(e0[1]);
                        if (eligible(dur) && sec >= HEAD_SEC && sec <= dur - TAIL_SEC) want = sec;
                    }
                }
                holdSaveUntil = performance.now() + 2500;      // первые секунды нового трека место не пишем
            } catch (e) {}
            var ret = prevPlayTrack.apply(this, arguments);
            if (want !== null) {
                try { restoreInto(filename, want, restoreGen); } catch (e) {}
            }
            return ret;
        };
        try { Object.keys(prevPlayTrack).forEach(function(k) { window.playTrack[k] = prevPlayTrack[k]; }); } catch (e) {}
    }

    // строка в настройках
    window.onChangeRememberPosV443 = function(ev) {
        var cb = document.getElementById('cfg_rememberPosV443');
        var sub = document.getElementById('cfg_rememberPosOnlyLongV443');
        var inp = document.getElementById('cfg_rememberPosMinV443');
        if (!cb || !sub || !inp) return;
        cfg.on = cb.checked;
        cfg.onlyLong = sub.checked;
        var m = parseFloat(String(inp.value).replace(',', '.'));
        if (isFinite(m) && m >= 0) cfg.min = m;
        saveCfg();
        syncRow();
        if (ev && ev.target === cb && typeof window.showToast === 'function') {
            window.showToast(cfg.on
                ? tr('📍 Место в треке запоминается', '📍 Track position is remembered')
                : tr('📍 Место в треке не запоминается — каждый трек с начала', '📍 Track position is not remembered'), ev);
        }
    };
    function syncRow() {
        var cb = document.getElementById('cfg_rememberPosV443');
        var sub = document.getElementById('cfg_rememberPosOnlyLongV443');
        var inp = document.getElementById('cfg_rememberPosMinV443');
        var box = document.getElementById('box_rememberPosSubV443');
        if (!cb || !sub || !inp) return;
        cb.checked = cfg.on;
        sub.checked = cfg.onlyLong;
        if (document.activeElement !== inp) inp.value = String(cfg.min);
        sub.disabled = !cfg.on;
        inp.disabled = !cfg.on || !cfg.onlyLong;
        if (box) box.style.opacity = cfg.on ? '1' : '0.45';
    }
    function ensureRow() {
        if (document.getElementById('cfg_rememberPosV443')) { syncRow(); return true; }
        var anchor = document.getElementById('row_preferWebApiV431') || document.getElementById('row_showYtSlotBtnV427')
            || document.getElementById('row_enableSpacesPluginV264') || document.getElementById('row_autoResumeDownloadsV264');
        if (!anchor || !anchor.parentElement) return false;
        var row = document.createElement('div');
        row.className = 'setting-row';
        row.id = 'row_rememberPosV443';
        row.style.cssText = 'border:none; background:var(--bg-setting-box); padding:10px; border-radius:6px; margin-bottom:15px; border-left:3px solid #58a6ff; display:block;';
        var h = 'onchange="if(window.onChangeRememberPosV443) window.onChangeRememberPosV443(event)"';
        row.innerHTML =
            '<label class="toggle-label" style="color:#e6edf3; font-weight:bold;">' +
            '<input type="checkbox" id="cfg_rememberPosV443" ' + h + '> ' +
            tr('📍 Запоминать позицию: трек продолжается с того места, где остановился',
               '📍 Remember position: a track continues from where it stopped') + '</label>' +
            '<div id="box_rememberPosSubV443" style="margin:8px 0 0 26px; display:flex; flex-wrap:wrap; align-items:center; gap:6px; color:#c9d1d9;">' +
            '<label class="toggle-label" style="margin:0;"><input type="checkbox" id="cfg_rememberPosOnlyLongV443" ' + h + '> ' +
            tr('только для файлов длиннее', 'only for files longer than') + '</label>' +
            '<input type="number" id="cfg_rememberPosMinV443" min="0" step="1" inputmode="decimal" ' + h +
            ' style="width:64px; padding:4px 6px; border-radius:6px; border:1px solid #30363d; background:#0d1117; color:#e6edf3; text-align:center;">' +
            '<span>' + tr('минут', 'minutes') + '</span></div>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        syncRow();
        return true;
    }
    // строка-якорь создаётся другими модулями не сразу — пробуем несколько раз в первые секунды и перестаём
    try { ensureRow(); } catch (e) {}
    [900, 2600, 5600, 13000].forEach(function(ms) { setTimeout(function() { try { ensureRow(); } catch (e) {} }, ms); });
})();
