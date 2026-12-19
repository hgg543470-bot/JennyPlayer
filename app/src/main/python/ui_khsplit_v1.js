/* [JENNY-FILE-INFO] ui_khsplit_v1.js
 * Что здесь: [FIX-KH-SPLIT-V1] Game OST и Archive.org — два отдельных окна-модуля (каждое в списке недавних).
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (просьба пользователя 19.12.2026: «архив.орг и ост — по сути один сайт, базара нет, но пусть это будут
 * разные модули»): у обоих одно окно jennyKhinsiderModalV88, которое переключается между режимами; при переключении
 * найденное и открытый альбом прежнего режима стирались, а в списке недавних был один модуль.
 * Как теперь: код самого окна не переписан. При открытии другого режима текущее окно целиком «откладывается» —
 * прячется, остаётся в списке недавних под своим названием, а его внутренние имена (id) получают приставку,
 * чтобы код модуля не путал его с рабочим окном. Вместе с окном запоминается его состояние (поиск, найденное,
 * открытый альбом, отмеченные треки). Рабочим всегда остаётся одно окно с обычными именами — то, что на экране.
 * Возврат к отложенному (значком, из подменю или из списка недавних) меняет их местами.
 * Общее у обоих (как и было): прослушивание, закачка и её ход — сервер качает по одному.
 */
;(function installKhSplitV1() {
    if (window._khSplitV1) return;
    window._khSplitV1 = true;

    var CANON = 'jennyKhinsiderModalV88';
    var SUF = '__khPark_';
    var KEYS = ['currentAlbum', 'selectedTracks', 'lastAlbums', 'lastQuery'];
    var parked = {};          // режим -> { el, st }
    var swapping = false;

    function st() { return window._khStateV88 || (window._khStateV88 = {}); }
    function curMode() { return st().currentSourceMode === 'archive' ? 'archive' : 'ost'; }
    function title(mode) {
        var ru = mode === 'archive' ? '🏛️ Archive.org — архивы' : '🎮 Game OST';
        var en = mode === 'archive' ? '🏛️ Archive.org — archives' : '🎮 Game OST';
        return (typeof window.tr === 'function') ? window.tr(ru, en) : ru;
    }
    function isShown(el) { return el && el.isConnected && getComputedStyle(el).display !== 'none'; }
    function snap() { var s = st(), o = {}; KEYS.forEach(function(k) { o[k] = s[k]; }); return o; }
    function renameIds(el, add) {
        [el].concat(Array.prototype.slice.call(el.querySelectorAll('[id]'))).forEach(function(n) {
            var i = n.id.indexOf(SUF);
            if (add) { if (i < 0) n.id = n.id + add; }
            else if (i >= 0) n.id = n.id.slice(0, i);
        });
    }
    function labelCanon() {
        var el = document.getElementById(CANON);
        if (el) el.dataset.navTitleV1 = title(curMode());
    }

    // текущее рабочее окно — в «отложенные» под своим режимом
    function park() {
        var el = document.getElementById(CANON);
        if (!el) return;
        var mode = curMode();
        var old = parked[mode];
        if (old && old.el !== el && old.el.isConnected) { try { old.el.remove(); } catch (e) {} }   // старый отложенный того же режима
        var wasShown = isShown(el);
        el.style.setProperty('display', 'none', 'important');
        renameIds(el, SUF + mode);
        el.dataset.navTitleV1 = title(mode);
        el._khParkModeV1 = mode;
        parked[mode] = { el: el, st: snap() };
        if (typeof window.jennyNavRememberBgV1 === 'function') window.jennyNavRememberBgV1(el);
        if (wasShown && typeof window.jennyNavTouchUsedV1 === 'function') window.jennyNavTouchUsedV1(el);
        watch(el);
    }

    // отложенное окно режима mode — снова рабочее
    function unpark(mode) {
        var p = parked[mode];
        delete parked[mode];
        if (!p || !p.el.isConnected) return false;
        if (document.getElementById(CANON)) park();
        var el = p.el;
        el._khParkModeV1 = null;
        renameIds(el, null);
        var s = st();
        KEYS.forEach(function(k) { s[k] = p.st[k]; });
        s.currentSourceMode = mode;
        try { if (typeof window.applyKhModalModeThemeV95 === 'function') window.applyKhModalModeThemeV95(mode); } catch (e) {}
        el.style.setProperty('display', 'flex', 'important');
        labelCanon();
        if (typeof window.jennyNavTouchUsedV1 === 'function') window.jennyNavTouchUsedV1(el);
        return true;
    }

    // из списка недавних отложенное окно показывают напрямую — тогда меняем местами
    function watch(el) {
        if (el._khWatchV1 || typeof MutationObserver !== 'function') return;
        el._khWatchV1 = new MutationObserver(function() {
            if (swapping || !el._khParkModeV1 || !isShown(el)) return;
            swapping = true;
            try { unpark(el._khParkModeV1); } finally { swapping = false; }
        });
        el._khWatchV1.observe(el, { attributes: true, attributeFilter: ['style', 'class'] });
    }

    // смахнули отложенное окно в списке — убираем только его (его кнопки зовут функции рабочего окна, их глушим)
    window.addEventListener('jenny-nav-window-closed-v447', function(ev) {
        try {
            var id = ev && ev.detail && ev.detail.id || '';
            if (id.indexOf(CANON + SUF) !== 0) return;
            var el = document.getElementById(id);
            if (!el) return;
            Array.prototype.slice.call(el.querySelectorAll('[onclick]')).forEach(function(b) { b.removeAttribute('onclick'); b.onclick = null; });
            var mode = el._khParkModeV1;
            if (mode && parked[mode] && parked[mode].el === el) delete parked[mode];
            setTimeout(function() { try { el.remove(); } catch (e) {} }, 0);
        } catch (e) {}
    });

    var origOpen = window.openKhinsiderModalV88;
    if (typeof origOpen !== 'function') return;
    window.openKhinsiderModalV88 = function(ev, modeOverride) {
        var target = (modeOverride === 'archive' || modeOverride === 'ost') ? modeOverride : null;
        var canon = document.getElementById(CANON);
        try {
            if (target) {
                if (parked[target] && !parked[target].el.isConnected) delete parked[target];
                if (canon && curMode() !== target) {
                    swapping = true;
                    try {
                        park();
                        if (parked[target]) { unpark(target); return; }
                    } finally { swapping = false; }
                    // отложенного нет — откроется новое окно этого режима с чистого листа (поиск прежнего ушёл с ним)
                    var s0 = st();
                    s0.currentAlbum = null;
                    s0.lastAlbums = [];
                    s0.lastQuery = '';
                    if (s0.selectedTracks instanceof Set) s0.selectedTracks = new Set();
                    else if (Array.isArray(s0.selectedTracks)) s0.selectedTracks = [];
                    var r0 = origOpen.apply(this, arguments);
                    try {
                        var inp0 = document.getElementById('khSearchInpV88');
                        if (inp0 && document.getElementById(CANON)) inp0.value = (target === 'archive') ? 'Pink Floyd' : 'Doom';
                    } catch (e2) {}
                    labelCanon();
                    return r0;
                } else if (!canon && parked[target]) {
                    swapping = true;
                    try { unpark(target); } finally { swapping = false; }
                    return;
                }
            }
        } catch (e) {}
        var r = origOpen.apply(this, arguments);
        labelCanon();
        return r;
    };
})();
