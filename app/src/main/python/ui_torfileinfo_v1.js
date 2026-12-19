/* [JENNY-FILE-INFO] ui_torfileinfo_v1.js
 * Что здесь: [FIX-TOR-FILE-INFO-V1] Окно «Сведения о файле» раздачи — до скачивания, по долгому нажатию.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py). Сервер: torinfo_routes.py.
 *
 * Просьба пользователя (19.12.2026): «получить информацию о файле с торрента до его скачивания при зажатии на 200 мс
 * на названии; информация всевозможная, в каждой строке — следующая, с переносом, без обрезания в одну строку;
 * при тапе по строке — копировать в буфер; окно такое же, как окна модулей, так же уходит в фон, и у него только
 * черта сворачивания, а рядом — «скопировать всё»; если информации много — окно прокручивается».
 * Откуда сведения: список файлов раздачи (уже в памяти страницы), движок торрентов (куски, сиды/пиры, состояние),
 * сохранённый список закачек, .torrent-файл (трекеры, дата, программа, комментарий) и — отдельным запросом —
 * ffmpeg по началу файла (длительность, битрейт, дорожки, теги; для этого движок качает первые куски файла).
 */
;(function installTorFileInfoV1() {
    if (window._torFileInfoV1) return;
    window._torFileInfoV1 = true;

    var WIN_ID = 'jennyTorFileInfoModalV1';
    var HOLD_MS = 200;

    function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
    function toast(t) { try { if (typeof window.showToast === 'function') window.showToast(t); } catch (e) {} }
    function human(n) {
        n = Number(n) || 0;
        var u = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'], i = 0, v = n;
        while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
        return (i ? v.toFixed(v >= 100 ? 0 : (v >= 10 ? 1 : 2)) : String(v)) + ' ' + u[i] + (i ? ' (' + n.toLocaleString('ru-RU') + ' байт)' : '');
    }
    function copy(text) {
        var p = (typeof window.copyTextToClipboard === 'function') ? window.copyTextToClipboard(text) : null;
        if (!p && navigator.clipboard) { try { navigator.clipboard.writeText(text); } catch (e) {} }
    }
    var KIND = { flac: 'аудио без потерь', ape: 'аудио без потерь', wv: 'аудио без потерь', alac: 'аудио без потерь', wav: 'аудио без сжатия', dsf: 'DSD-аудио', dff: 'DSD-аудио',
        mp3: 'аудио (MP3)', m4a: 'аудио (AAC/ALAC)', aac: 'аудио (AAC)', ogg: 'аудио (Ogg)', opus: 'аудио (Opus)',
        mkv: 'видео (Matroska)', mp4: 'видео (MP4)', avi: 'видео (AVI)', m2ts: 'видео (Blu-ray)', ts: 'видео (MPEG-TS)', webm: 'видео (WebM)', mov: 'видео (QuickTime)',
        cue: 'разметка диска (CUE)', log: 'журнал риппинга', jpg: 'картинка', jpeg: 'картинка', png: 'картинка', txt: 'текст', nfo: 'описание релиза', srt: 'субтитры', ass: 'субтитры', iso: 'образ диска' };

    // ---------- окно ----------
    function ensureWin() {
        var w = document.getElementById(WIN_ID);
        if (w) return w;
        w = document.createElement('div');
        w.id = WIN_ID;
        w.style.cssText = 'position:fixed;display:flex;flex-direction:column;background:linear-gradient(160deg,#0b1019,#0d1117);border:1.5px solid #58a6ff;' +
            'border-radius:14px;box-shadow:0 0 35px rgba(0,0,0,0.9);overflow:hidden;box-sizing:border-box;';
        w.innerHTML =
            '<div class="jenny-modal-hdr-v71" style="display:flex;align-items:center;gap:6px;padding:9px 10px;border-bottom:1px solid #21262d;flex-shrink:0;">' +
                '<span id="tfiTitleV1" style="flex:1;min-width:0;font-size:12.5px;font-weight:900;color:#58a6ff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">ℹ️ Сведения о файле</span>' +
                '<button type="button" id="tfiCopyAllV1" style="flex-shrink:0;padding:5px 9px;font-size:11px;border-radius:7px;background:rgba(63,185,80,0.16);border:1px solid #3fb950;color:#3fb950;font-weight:bold;white-space:nowrap;">📋 Скопировать всё</button>' +
                '<button type="button" id="tfiMinV1" title="В фон" style="flex-shrink:0;padding:5px 11px;font-size:12px;border-radius:7px;background:rgba(88,166,255,0.18);border:1px solid #58a6ff;color:#58a6ff;font-weight:bold;">➖</button>' +
            '</div>' +
            '<div id="tfiBodyV1" style="flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch;padding:6px 8px 14px 8px;"></div>';
        document.body.appendChild(w);
        w.querySelector('#tfiMinV1').addEventListener('click', function() { w.style.setProperty('display', 'none', 'important'); });
        w.querySelector('#tfiCopyAllV1').addEventListener('click', function() {
            var all = Array.prototype.map.call(w.querySelectorAll('#tfiBodyV1 [data-tfi-line], #tfiBodyV1 .tfi-sec'), function(el) {
                return el.classList.contains('tfi-sec') ? '\n' + el.textContent : el.getAttribute('data-tfi-line');
            }).join('\n').trim();
            copy(all);
            toast('📋 Скопированы все сведения о файле');
        });
        w.querySelector('#tfiBodyV1').addEventListener('click', function(e) {
            var ln = e.target && e.target.closest && e.target.closest('[data-tfi-line]');
            if (!ln) return;
            copy(ln.getAttribute('data-tfi-line'));
            ln.style.background = 'rgba(63,185,80,0.22)';
            setTimeout(function() { ln.style.background = ''; }, 350);
            toast('📋 Скопировано');
        });
        return w;
    }
    function placeWin(w) {
        var ref = document.getElementById('jennyTorrentModalV91');
        var r = ref && ref.getBoundingClientRect();
        if (r && r.width > 100 && r.height > 100) {
            w.style.top = r.top + 'px'; w.style.left = r.left + 'px'; w.style.width = r.width + 'px'; w.style.height = r.height + 'px';
            var z = parseInt(getComputedStyle(ref).zIndex, 10);
            w.style.zIndex = String((isFinite(z) ? z : 9000) + 2);
        } else {
            w.style.top = '8%'; w.style.left = '8px'; w.style.right = '8px'; w.style.width = 'auto'; w.style.height = '80%'; w.style.zIndex = '2147483000';
        }
        w.style.setProperty('display', 'flex', 'important');
    }

    var lines = [];
    function sec(title) { lines.push({ sec: title }); }
    function add(label, value) {
        if (value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length)) return;
        lines.push({ label: label, value: String(value) });
    }
    function render(w) {
        var body = w.querySelector('#tfiBodyV1');
        body.innerHTML = lines.map(function(l) {
            if (l.sec) return '<div class="tfi-sec" style="margin:10px 4px 4px 4px;font-size:10.5px;font-weight:900;letter-spacing:0.5px;text-transform:uppercase;color:#8b949e;">' + esc(l.sec) + '</div>';
            var txt = l.label + ': ' + l.value;
            return '<div data-tfi-line="' + esc(txt) + '" style="padding:7px 9px;margin:2px 0;border-radius:8px;border:1px solid #21262d;background:#0b0f16;' +
                'font-size:12px;line-height:1.38;color:#e6edf3;white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere;transition:background .2s;">' +
                '<b style="color:#79c0ff;">' + esc(l.label) + ':</b> ' + esc(l.value) + '</div>';
        }).join('');
    }

    function fileLines(f, ts) {
        var path = String(f.path || '');
        var base = path.split('/').pop();
        var dir = path.indexOf('/') >= 0 ? path.slice(0, path.lastIndexOf('/')) : '';
        var ext = (base.match(/\.([a-z0-9]{1,5})$/i) || [])[1] || '';
        sec('📄 Файл');
        add('Имя', base);
        add('Папка в раздаче', dir || '(корень раздачи)');
        add('Полный путь в раздаче', path);
        add('Тип', ext ? ext.toUpperCase() + (KIND[ext.toLowerCase()] ? ' — ' + KIND[ext.toLowerCase()] : '') : '');
        add('Размер', human(f.length || f.size));
        add('Номер файла в раздаче', f.index);
        if (typeof f.percent === 'number' || f.completed) add('Скачано', (f.percent || 0) + '%' + (f.completed ? ' — ' + human(f.completed) : ''));
        add('Куда сохранится', f.full_path);
    }

    function openInfo(hash, idx) {
        var ts = window._torStateV96 || {};
        var f = (ts.files || []).find(function(x) { return Number(x.index) === Number(idx); }) || { index: idx };
        var w = ensureWin();
        var base = String(f.path || ('файл ' + idx)).split('/').pop();
        w.dataset.navTitleV1 = 'ℹ️ ' + (base.length > 34 ? base.slice(0, 33) + '…' : base);
        w.querySelector('#tfiTitleV1').textContent = 'ℹ️ ' + base;
        lines = [];
        fileLines(f, ts);
        sec('⏳ Загружаю сведения раздачи…');
        render(w);
        placeWin(w);
        if (typeof window.jennyNavTouchUsedV1 === 'function') window.jennyNavTouchUsedV1(w);
        var myOpen = w._tfiOpenSeq = (w._tfiOpenSeq || 0) + 1;
        if (!hash) { lines.pop(); sec('⚠️ Неизвестен хэш раздачи — показано только то, что есть в списке'); render(w); return; }
        var q = 'hash=' + encodeURIComponent(hash) + '&file=' + encodeURIComponent(idx);
        // [FIX-CLAUDE-SEARCH-V1] «откуда эта раздача в поиске» — знает только ядро Claude Search 5.2
        w._tfiExplain = null;
        fetch('/api/omni/explain?hash=' + encodeURIComponent(hash)).then(function(r) { return r.json(); })
            .then(function(x) { if (w._tfiOpenSeq === myOpen && x && x.explain) w._tfiExplain = x.explain; }).catch(function() {});
        fetch('/api/torrent/file_info?' + q).then(function(r) { return r.json(); }).then(function(d) {
            if (w._tfiOpenSeq !== myOpen) return;
            lines = [];
            var fe = d.file_entry || {};
            fileLines(Object.assign({}, f, fe), ts);
            var fp = d.file_pieces;
            var t = d.torrent || {}, m = d.meta || {}, sv = d.saved || {};
            var pl = t.piece_length || m.piece_length;
            if (fp) {
                add('Куски файла', '№' + fp.begin + '…' + Math.max(fp.begin, fp.end - 1) + ' — ' + fp.count + ' шт.' + (pl ? ' по ' + human(pl).replace(/ \(.*\)$/, '') : ''));
                if (fp.complete !== null && fp.complete !== undefined) add('Готовых кусков файла', fp.complete + ' из ' + fp.count + (fp.count ? ' (' + Math.round(fp.complete * 100 / fp.count) + '%)' : '') + (fp.partial ? ', ещё ' + fp.partial + ' частично' : ''));
            }
            if (fe.is_lead !== undefined) add('Начало файла уже в приоритете', fe.is_lead ? 'да' : 'нет');
            if (fe.selected !== undefined) add('Выбран для закачки', fe.selected ? 'да' : 'нет');

            sec('🧲 Раздача');
            add('Название', t.name || sv.name);
            add('Хэш (info-hash)', d.hash);
            add('Файлов в раздаче', t.files_count);
            if (t.total_size) add('Общий размер', human(t.total_size));
            if (t.num_pieces) add('Кусков всего', t.num_pieces + (pl ? ' по ' + human(pl).replace(/ \(.*\)$/, '') : ''));
            if (t.pieces_complete !== undefined) add('Кусков готово', t.pieces_complete + (t.pieces_partial ? ' (+' + t.pieces_partial + ' частично)' : ''));
            add('Magnet-ссылка', sv.magnet);
            if (sv.paused !== undefined && sv.paused !== null) add('В списке закачек', sv.paused ? 'на паузе' + (sv.paused_by_kill_all ? ' (кнопкой «выключить все модули»)' : '') : 'активна');

            sec('📡 Сеть сейчас');
            add('Состояние', [t.stage, t.diag_msg].filter(Boolean).join(' — '));
            if (t.seeders !== undefined) add('Сиды (раздают)', t.seeders);
            if (t.peers !== undefined) add('Пиры подключены', t.peers);
            if (t.total_peers !== undefined) add('Пиров известно', t.total_peers + (t.pending_peers ? ' (в очереди на связь: ' + t.pending_peers + ')' : ''));
            if (t.half_open !== undefined) add('Полуоткрытых соединений', t.half_open);
            if (t.speed_kbps !== undefined) add('Скорость', t.speed_kbps + ' КБ/с');
            if (t.last_data_ms) add('Последние данные', Math.round(t.last_data_ms / 1000) + ' с назад');
            add('Откуда оглавление', ({ dht_peers: 'DHT и пиры (по magnet)', torrent_file: '.torrent-файл' })[t.meta_source] || t.meta_source);
            if (t.paused !== undefined) add('Раздача на паузе в движке', t.paused ? 'да' : 'нет');
            add('Узлов DHT', d.dht_nodes);
            add('Версия движка', d.engine_version);

            if (m.torrent_file || (m.trackers && m.trackers.length)) {
                sec('🗂 .torrent-файл');
                add('Создан', m.created);
                add('Программа', m.created_by);
                add('Комментарий', m.comment);
                add('Источник', m.source);
                add('Издатель', [m.publisher, m.publisher_url].filter(Boolean).join(' — '));
                add('Приватная раздача', m.private ? 'да (только свои трекеры, без DHT)' : '');
                add('Кодировка', m.encoding);
                (m.web_seeds || []).forEach(function(u, i) { add('Веб-сид ' + (i + 1), u); });
                (m.trackers || []).forEach(function(u, i) { add('Трекер ' + (i + 1), u); });
                add('Файл на телефоне', m.torrent_file);
            }
            var ex = w._tfiExplain;
            if (ex) {
                sec('🔎 Как нашлось в поиске');
                add('Ядро', ex.core);
                add('Ваш запрос', ex.query);
                add('Совпало по варианту', ex.variant + (ex.reason && ex.reason !== 'как ввели' ? ' — ' + ex.reason : ' (как ввели)'));
                add('Уверенность в варианте', Math.round((ex.conf || 0) * 100) + '%');
                add('Совпало слов варианта', Math.round((ex.coverage || 0) * 100) + '%' + (ex.hits && ex.hits.length ? ' — ' + ex.hits.join(', ') : ''));
                add('Нашли сайты', (ex.sources || []).join(', '));
                if (ex.found_by && ex.found_by !== ex.variant) add('Сайт прислал её на запрос', ex.found_by);
            }
            sec('🔬 Медиа (по началу файла)');
            add('Состояние', '⏳ читаю начало файла… (движок скачивает первые куски)');
            render(w);
            return fetch('/api/torrent/file_probe?' + q).then(function(r) { return r.json(); }).then(function(pr) {
                if (w._tfiOpenSeq !== myOpen) return;
                lines.pop();
                if (pr.status !== 'ok') { add('Состояние', '⚠️ ' + (pr.error || 'не удалось прочитать')); render(w); return; }
                add('Длительность', pr.duration);
                add('Общий битрейт', pr.bitrate);
                (pr.lines || []).forEach(function(s) {
                    var mm = /^Stream #\S+?(?:\((\w+)\))?: (Video|Audio|Subtitle|Data|Attachment): (.*)$/.exec(s);
                    if (mm) { add(({ Video: '🎬 Видео', Audio: '🎵 Звук', Subtitle: '💬 Субтитры', Data: 'Данные', Attachment: '📎 Вложение' })[mm[2]] + (mm[1] ? ' [' + mm[1] + ']' : ''), mm[3]); return; }
                    var kv = /^([A-Za-z0-9_\- ]{1,40}?)\s*:\s(.*)$/.exec(s);
                    if (kv && !/^(Input #|Duration)/.test(s)) { add('Тег ' + kv[1].trim(), kv[2]); return; }
                    if (/^Chapter #/.test(s)) add('Глава', s.replace(/^Chapter #\S+\s*/, ''));
                });
                render(w);
            });
        }).catch(function(e) {
            if (w._tfiOpenSeq !== myOpen) return;
            lines.pop(); sec('⚠️ Не удалось получить сведения раздачи: ' + (e && e.message || e)); render(w);
        });
    }
    window.openTorrentFileInfoV1 = openInfo;

    // ---------- долгое нажатие (200 мс) на строке файла ----------
    var hold = null, suppressClickUntil = 0;
    function rowOf(t) {
        if (!t || !t.closest) return null;
        if (t.closest('input, button, select, a, label')) return null;
        var row = t.closest('[id^="torFileRowV96_"]');
        if (!row || !row.closest('#jennyTorrentModalV91')) return null;
        return row;
    }
    document.addEventListener('pointerdown', function(ev) {
        var row = rowOf(ev.target);
        if (!row) return;
        var x0 = ev.clientX, y0 = ev.clientY;
        if (hold) clearTimeout(hold.t);
        hold = { x: x0, y: y0, t: setTimeout(function() {
            hold = null;
            suppressClickUntil = Date.now() + 700;
            var idx = parseInt(String(row.id).replace('torFileRowV96_', ''), 10);
            var ts = window._torStateV96 || {};
            try { if (navigator.vibrate) navigator.vibrate(12); } catch (e) {}
            openInfo(ts.currentHash || ts.activeHash || '', idx);
        }, HOLD_MS) };
    }, true);
    function cancelHold() { if (hold) { clearTimeout(hold.t); hold = null; } }
    document.addEventListener('pointermove', function(ev) {
        if (hold && (Math.abs(ev.clientX - hold.x) > 10 || Math.abs(ev.clientY - hold.y) > 10)) cancelHold();
    }, true);
    document.addEventListener('pointerup', cancelHold, true);
    document.addEventListener('pointercancel', cancelHold, true);
    document.addEventListener('click', function(ev) {
        // после долгого нажатия «отпускание» даёт click уже по открывшемуся окну (по строке сведений) —
        // гасим любой первый click в этот короткий промежуток, иначе сразу копируется случайная строка.
        if (Date.now() < suppressClickUntil) {
            ev.preventDefault(); ev.stopPropagation(); suppressClickUntil = 0;
        }
    }, true);
    document.addEventListener('contextmenu', function(ev) {
        if (ev.target && ev.target.closest && ev.target.closest('[id^="torFileRowV96_"]')) ev.preventDefault();
    }, true);
})();
