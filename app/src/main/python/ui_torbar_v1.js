/* [JENNY-FILE-INFO] ui_torbar_v1.js
 * Что здесь: [FIX-TOR-BAR-V1] новая раскладка верха Торрент-студии (просьба пользователя 20.12.2026, скрин с рисовкой):
 *   • 🧲 и 📂 — одна кнопка «🧲» в шапке рядом с «ТОРРЕНТ»: короткое нажатие — окошко для magnet-ссылки
 *     (если в буфере обмена уже лежит magnet — вставляется сам), долгое — выбор .torrent файла;
 *   • ряд фильтров (формат, «Точно», «≥2», «без 0», год) — в окошко по кнопке «⚙️» на месте прежней 📂;
 *   • строка «✅ Готово • Категорий… Раздач…» — скрыта;
 *   • шапка «🔎 Поиск по: «…» · раздач: N» — не в списке, а подсказкой в верхней зоне экрана (showJennyHintV422);
 *   • другие ядра поиска спрятаны: остаётся Claude Search 5.2, старые — галочкой «Показывать старые ядра» в окошке ⚙️.
 * Прежние элементы не удаляются, а прячутся: окошко ⚙️ нажимает те же кнопки и меняет те же поля, поэтому
 * весь старый код фильтров работает как раньше.
 * Загрузка: последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 */
;(function installTorBarV1() {
    if (window._torBarV1) return;
    window._torBarV1 = true;

    var MODAL = 'jennyTorrentModalV91';
    var POP = 'jennyTorBarPopV1';
    var LS_OLD = 'jennyShowOldCoresV1';

    function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function vib(ms) { try { navigator.vibrate(ms); } catch (e) {} }
    function showOld() { try { return localStorage.getItem(LS_OLD) === '1'; } catch (e) { return false; } }
    function setShowOld(v) { try { localStorage.setItem(LS_OLD, v ? '1' : '0'); } catch (e) {} }

    (function css() {
        if (document.getElementById('jennyTorBarCssV1')) return;
        var st = document.createElement('style');
        st.id = 'jennyTorBarCssV1';
        st.textContent =
            '#torFilterPillsBarV99,#torStatusLineV96{display:none!important;}' +
            '#' + MODAL + ' .btn-pick-tor-file-v113{display:none!important;}' +
            '#' + MODAL + ' details[data-torbar-head="1"]>summary{display:none!important;}' +
            '#' + MODAL + ' details[data-torbar-head="1"]{padding-top:4px!important;}' +
            'body.jenny-hide-old-cores #jennyOmniCoreSwitcherBarV139{display:none!important;}' +
            '#jennyTorMagBtnV1,#jennyTorFiltBtnV1{flex-shrink:0;font-weight:900;cursor:pointer;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;}' +
            '#' + POP + '{position:fixed;inset:0;z-index:2147483300;background:rgba(1,4,9,0.55);display:flex;align-items:flex-start;justify-content:center;padding:70px 12px 0;box-sizing:border-box;}' +
            '#' + POP + ' .tb-card{width:100%;max-width:420px;background:linear-gradient(180deg,#141a24,#0b0f16);border:1.5px solid #d2a8ff;border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,0.6),0 0 18px rgba(210,168,255,0.18);overflow:hidden;}' +
            '#' + POP + ' .tb-hdr{display:flex;justify-content:space-between;align-items:center;padding:10px 12px;background:linear-gradient(90deg,rgba(210,168,255,0.22),rgba(31,111,235,0.22));}' +
            '#' + POP + ' .tb-hdr b{color:#d2a8ff;font-size:13px;font-weight:900;}' +
            '#' + POP + ' .tb-x{background:transparent;border:none;color:#8b949e;font-size:17px;padding:0 4px;}' +
            '#' + POP + ' .tb-body{padding:12px;display:flex;flex-direction:column;gap:10px;}' +
            '#' + POP + ' .tb-lbl{font-size:11px;color:#8b949e;font-weight:800;margin-bottom:4px;}' +
            '#' + POP + ' select,#' + POP + ' input[type=text],#' + POP + ' input[type=number]{width:100%!important;box-sizing:border-box!important;background-color:#0d1117!important;color:#e6edf3!important;border:1px solid #30363d!important;border-radius:9px!important;padding:9px 10px!important;font-size:13px!important;text-align:left!important;height:auto!important;}' +
            '#' + POP + ' .tb-chk{display:flex;align-items:center;gap:10px;padding:9px 10px;border:1px solid #30363d;border-radius:10px;background:#0d1117;color:#c9d1d9;font-size:13px;cursor:pointer;}' +
            '#' + POP + ' .tb-chk .box{width:20px;height:20px;border-radius:6px;border:1.5px solid #484f58;display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:900;flex:none;}' +
            '#' + POP + ' .tb-chk.on{border-color:#3fb950;background:rgba(63,185,80,0.08);color:#e6edf3;}' +
            '#' + POP + ' .tb-chk.on .box{border-color:#3fb950;background:#3fb950;color:#0d1117;}' +
            '#' + POP + ' .tb-chk small{display:block;color:#6e7681;font-size:10.5px;margin-top:1px;}' +
            '#' + POP + ' .tb-go{padding:10px;border-radius:10px;border:1.5px solid #3fb950;background:rgba(63,185,80,0.15);color:#3fb950;font-weight:900;font-size:13px;}' +
            '#' + POP + ' .tb-alt{padding:9px;border-radius:10px;border:1px solid #30363d;background:#161b22;color:#8b949e;font-weight:800;font-size:12px;}' +
            '#' + POP + ' .tb-note{font-size:11px;color:#6e7681;line-height:1.4;}';
        document.head.appendChild(st);
    })();

    function closePop() { var p = document.getElementById(POP); if (p) p.remove(); }
    function openPop(title, bodyHtml, after) {
        closePop();
        var p = document.createElement('div');
        p.id = POP;
        p.innerHTML = '<div class="tb-card"><div class="tb-hdr"><b>' + title + '</b><button type="button" class="tb-x" data-tb="close">✖</button></div>' +
            '<div class="tb-body">' + bodyHtml + '</div></div>';
        p.addEventListener('click', function(e) { if (e.target === p) closePop(); });
        document.body.appendChild(p);
        if (after) after(p);
        return p;
    }

    // ---------- 🧲 magnet / 📂 .torrent ----------
    function clipMagnet() {
        try {
            var b = window.AndroidBridge;
            if (b && b.readMagnetFromClipboardV1) {
                var m = String(b.readMagnetFromClipboardV1() || '');
                if (/^magnet:\?/i.test(m)) return Promise.resolve(m);
            }
        } catch (e) {}
        try {
            if (navigator.clipboard && navigator.clipboard.readText) {
                return navigator.clipboard.readText().then(function(t) {
                    var m = String(t || '').match(/magnet:\?[^\s"'<>]+/i);
                    return m ? m[0] : '';
                }, function() { return ''; });
            }
        } catch (e) {}
        return Promise.resolve('');
    }
    function openMagnet(m) {
        var inp = document.getElementById('torMagnetInpV91');
        if (!inp || typeof window.runTorrentActionV96 !== 'function') return;
        inp.value = m;
        try { inp.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
        closePop();
        window.runTorrentActionV96(true);
    }
    function magnetPop() {
        openPop('🧲 Открыть magnet-ссылку',
            '<div><div class="tb-lbl">Ссылка magnet:?…</div><input id="jennyTorMagInpV1" type="text" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="magnet:?xt=urn:btih:…"></div>' +
            '<div id="jennyTorMagNoteV1" class="tb-note">Скопируйте ссылку — она вставится сама, когда откроете это окошко.</div>' +
            '<button type="button" class="tb-go" data-tb="mag-go">🧲 Открыть раздачу</button>' +
            '<button type="button" class="tb-alt" data-tb="pick">📂 Выбрать .torrent файл (или долгое нажатие на 🧲)</button>',
            function(p) {
                var inp = p.querySelector('#jennyTorMagInpV1');
                clipMagnet().then(function(m) {
                    if (m && inp && !inp.value) {
                        inp.value = m;
                        var n = p.querySelector('#jennyTorMagNoteV1');
                        if (n) n.innerHTML = '<span style="color:#3fb950;">✅ Взял ссылку из буфера обмена.</span>';
                    } else if (inp) { try { inp.focus(); } catch (e) {} }
                });
            });
    }
    function pickFile(ev) {
        closePop();
        try { if (typeof window.triggerPickTorrentFileV113 === 'function') window.triggerPickTorrentFileV113(ev); } catch (e) {}
    }

    // ---------- ⚙️ фильтры ----------
    function ts() { return window._torStateV96 || {}; }
    function chk(key, title, sub) {
        var on = Boolean(ts()[key]);
        return '<div class="tb-chk' + (on ? ' on' : '') + '" data-tb="pill" data-key="' + key + '"><span class="box">' + (on ? '✓' : '') + '</span>' +
            '<span>' + title + (sub ? '<small>' + sub + '</small>' : '') + '</span></div>';
    }
    function filtersHtml() {
        var fsel = document.getElementById('torFormatSelectV1');
        var fopts = fsel ? fsel.innerHTML : '<option value="all">🌐 Все форматы</option>';
        var csel = document.getElementById('jennyOmniCoreSelectV1');
        var year = (document.getElementById('torYearInpV125') || {}).value || '';
        var old = showOld();
        var coreBlock = '';
        if (csel) {
            var cur = csel.value;
            coreBlock = '<div><div class="tb-lbl">🧠 Ядро поиска</div>' +
                (old ? '<select id="jennyTorCoreSelV1">' + Array.prototype.map.call(csel.options, function(o) {
                        return '<option value="' + esc(o.value) + '"' + (o.value === cur ? ' selected' : '') + '>' + esc(o.text) + '</option>'; }).join('') + '</select>'
                     : '<div class="tb-note" style="color:#c9d1d9;">' + esc((csel.options[csel.selectedIndex] || {}).text || cur) + '</div>') +
                '</div>' +
                '<div class="tb-chk' + (old ? ' on' : '') + '" data-tb="old"><span class="box">' + (old ? '✓' : '') + '</span><span>Показывать старые ядра<small>Classic, v40ir, v3.6 — запасной путь без ИИ</small></span></div>';
        }
        return '<div><div class="tb-lbl">📦 Формат раздачи</div><select id="jennyTorFmtSelV1">' + fopts + '</select></div>' +
            chk('exactSearch', '🎯 Точно', 'все слова запроса должны быть в названии') +
            chk('minTwoSeeds', '👥 Не меньше 2 сидов', 'прятать раздачи, где раздаёт один человек') +
            chk('hideZeroSeeds', '🚫 Без 0 сидов', 'прятать мёртвые раздачи') +
            '<div><div class="tb-lbl">📅 Год</div><input id="jennyTorYearInpV1" type="number" inputmode="numeric" placeholder="любой" value="' + esc(year) + '"></div>' +
            coreBlock;
    }
    function filtersPop() {
        openPop('⚙️ Фильтры поиска', filtersHtml(), function(p) {
            var fsel = document.getElementById('torFormatSelectV1');
            var mine = p.querySelector('#jennyTorFmtSelV1');
            if (fsel && mine) {
                mine.value = fsel.value;
                mine.addEventListener('change', function() {
                    fsel.value = mine.value;
                    if (typeof window.selectTorrentFormatTagV101 === 'function') window.selectTorrentFormatTagV101(mine.value);
                    else fsel.dispatchEvent(new Event('change', { bubbles: true }));
                    paintFiltBtn();
                });
            }
            var y = p.querySelector('#jennyTorYearInpV1');
            if (y) y.addEventListener('input', function() {
                var orig = document.getElementById('torYearInpV125');
                if (!orig) return;
                orig.value = y.value.replace(/\D/g, '').slice(0, 4);
                try { orig.dispatchEvent(new Event('input', { bubbles: true })); orig.dispatchEvent(new Event('change', { bubbles: true })); } catch (e) {}
                paintFiltBtn();
            });
            var cs = p.querySelector('#jennyTorCoreSelV1');
            if (cs) cs.addEventListener('change', function() {
                var orig = document.getElementById('jennyOmniCoreSelectV1');
                if (orig) { orig.value = cs.value; orig.dispatchEvent(new Event('change', { bubbles: true })); }
                setTimeout(applyCores, 300);
            });
        });
    }
    function filtersActive() {
        var t = ts(), n = 0;
        if ((t.formatTag || 'all') !== 'all') n++;
        if (t.exactSearch) n++;
        if (t.minTwoSeeds) n++;
        if (((document.getElementById('torYearInpV125') || {}).value || '').trim()) n++;
        return n;
    }
    function paintFiltBtn() {
        var b = document.getElementById('jennyTorFiltBtnV1');
        if (!b) return;
        var n = filtersActive();
        b.innerHTML = '⚙️' + (n ? '<sup style="font-size:9px;margin-left:1px;">' + n + '</sup>' : '');
        b.style.borderColor = n ? '#3fb950' : '#30363d';
        b.style.color = n ? '#3fb950' : '#c9d1d9';
    }

    // ---------- ядра: показываем только Claude Search 5.2, пока не попросят старые ----------
    var autoSwitched = false;
    function applyCores() {
        var csel = document.getElementById('jennyOmniCoreSelectV1');
        var old = showOld();
        // [FIX-TOR-BAR-V1] после переустановки плеер включал старое ядро (v3.6/v40ir — его выбор нигде не хранится),
        // а пользователь решил: главное — Claude Search 5.2. Пока старые ядра спрятаны — один раз переключаем на него.
        if (csel && !old && !autoSwitched && csel.value !== 'cs52' &&
            Array.prototype.some.call(csel.options, function(o) { return o.value === 'cs52'; }) &&
            typeof window.syncOmniCoreBackendV139 === 'function') {
            autoSwitched = true;
            try { Promise.resolve(window.syncOmniCoreBackendV139('cs52', false)).then(function() { setTimeout(applyCores, 300); }); } catch (e) {}
        }
        var onCs = csel && csel.value === 'cs52';
        document.body.classList.toggle('jenny-hide-old-cores', !old && Boolean(onCs));
        if (csel) Array.prototype.forEach.call(csel.options, function(o) { o.hidden = !old && o.value !== 'cs52' && o.value !== csel.value; });
    }

    // ---------- кнопки на своих местах ----------
    function mount() {
        var m = document.getElementById(MODAL);
        if (!m) return;
        var inp = document.getElementById('torMagnetInpV91');
        if (inp && inp.parentElement) {
            var row = inp.parentElement;
            var sbtn = row.querySelector('button[onclick*="runTorrentActionV96"]');
            if (sbtn && sbtn.textContent.indexOf('🧲') !== -1) sbtn.textContent = '🔍';
            if (!document.getElementById('jennyTorFiltBtnV1')) {
                var f = document.createElement('button');
                f.type = 'button'; f.id = 'jennyTorFiltBtnV1'; f.title = 'Фильтры поиска';
                f.style.cssText = 'padding:7px 10px;background:#161b22;border:1px solid #30363d;border-radius:8px;font-size:13px;';
                row.appendChild(f);
            }
            paintFiltBtn();
        }
        var hdr = m.querySelector('.jenny-modal-hdr-v71');
        if (hdr && !document.getElementById('jennyTorMagBtnV1')) {
            var title = hdr.firstElementChild;
            var b = document.createElement('button');
            b.type = 'button'; b.id = 'jennyTorMagBtnV1';
            b.title = 'Нажать — magnet-ссылка, зажать — .torrent файл';
            b.style.cssText = 'padding:3px 9px;font-size:13px;border-radius:8px;background:rgba(248,81,73,0.12);border:1px solid #ff7b72;color:#ff7b72;margin-left:4px;';
            b.textContent = '🧲';
            if (title && title.firstElementChild) title.insertBefore(b, title.firstElementChild.nextSibling);
            else hdr.insertBefore(b, hdr.firstChild);
            var lp = null, longDone = false;
            var start = function(e) {
                longDone = false;
                clearTimeout(lp);
                lp = setTimeout(function() { longDone = true; vib(30); pickFile(e); }, 550);
            };
            var stop = function() { clearTimeout(lp); };
            b.addEventListener('touchstart', start, { passive: true });
            b.addEventListener('mousedown', start);
            b.addEventListener('touchend', stop, { passive: true });
            b.addEventListener('touchcancel', stop, { passive: true });
            b.addEventListener('mouseup', stop);
            b.addEventListener('contextmenu', function(e) { e.preventDefault(); });
            b.addEventListener('click', function(e) {
                e.stopPropagation();
                if (longDone) { longDone = false; return; }
                vib(12); magnetPop();
            });
        }
        applyCores();
    }

    // ---------- «Поиск по: …» — подсказкой наверху ----------
    var lastHead = '';
    function moveHead() {
        var m = document.getElementById(MODAL);
        if (!m) return;
        var ds = m.querySelectorAll('details:not([data-torbar-head])');
        for (var i = 0; i < ds.length; i++) {
            var sm = ds[i].querySelector(':scope > summary');
            if (!sm) continue;
            var t = (sm.innerText || sm.textContent || '').replace(/\s+/g, ' ').trim();
            if (t.indexOf('🔎 Поиск по:') !== 0) { ds[i].setAttribute('data-torbar-head', '0'); continue; }
            ds[i].setAttribute('data-torbar-head', '1');
            ds[i].open = true;
            if (t !== lastHead) {
                lastHead = t;
                try { if (typeof window.showJennyHintV422 === 'function') window.showJennyHintV422(t.replace(/раздач:\s*(\d+)\s*$/, '· раздач: $1')); } catch (e) {}
            }
        }
    }

    document.addEventListener('click', function(ev) {
        var t = ev.target && ev.target.closest && ev.target.closest('[data-tb],#jennyTorFiltBtnV1');
        if (!t) return;
        if (t.id === 'jennyTorFiltBtnV1') { ev.stopPropagation(); vib(12); filtersPop(); return; }
        if (!t.closest('#' + POP)) return;
        ev.stopPropagation();
        var a = t.getAttribute('data-tb');
        if (a === 'close') closePop();
        else if (a === 'mag-go') {
            var v = String((document.getElementById('jennyTorMagInpV1') || {}).value || '').trim();
            if (/^magnet:\?/i.test(v)) openMagnet(v);
            else { var n = document.getElementById('jennyTorMagNoteV1'); if (n) n.innerHTML = '<span style="color:#e3b341;">Это не magnet-ссылка — она начинается с «magnet:?».</span>'; }
        } else if (a === 'pick') pickFile(ev);
        else if (a === 'pill') {
            var key = t.getAttribute('data-key');
            if (typeof window.toggleTorrentFilterPillV99 === 'function') window.toggleTorrentFilterPillV99(key);
            vib(10);
            closePop(); filtersPop(); paintFiltBtn();
        } else if (a === 'old') {
            setShowOld(!showOld()); applyCores(); closePop(); filtersPop();
        }
    }, true);

    setInterval(function() { mount(); moveHead(); }, 800);
    try {
        var queued = false;
        new MutationObserver(function() {
            if (queued) return;
            queued = true;
            requestAnimationFrame(function() { queued = false; moveHead(); });
        }).observe(document.body, { childList: true, subtree: true });
    } catch (e) {}
    window.jennyTorBarMagnetPopV1 = magnetPop;
    window.jennyTorBarFiltersPopV1 = filtersPop;
})();
