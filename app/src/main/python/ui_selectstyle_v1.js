/* [JENNY-FILE-INFO] ui_selectstyle_v1.js
 * Что здесь: [FIX-SELECT-STYLE-V1] Выпадающие списки в стиле плеера (вместо серого системного окошка).
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Просьба пользователя (19.12.2026): «давай попробуй сделать в стиле плеера списки, и сразу в окне экспорта так же».
 * Как сделано: сами списки (<select>) остаются как были — от них зависит код окон (ядро поиска, формат в торренте,
 * формат экспорта, реверс в плейлисте, ядра видео). Меняется только то, что открывается по нажатию: вместо
 * системного окна Android — своя панель плеера (тёмная, группы «Аудио/Видео», выбранный пункт подсвечен).
 * Выбор записывается в тот же <select> и посылает то же событие «change», что и системное окно, поэтому все
 * обработчики работают как раньше. Закрытый список получает стрелку в стиле плеера.
 * Кнопка «назад» нижней панели сначала закрывает панель выбора.
 */
;(function installSelectStyleV1() {
    if (window._selectStyleV1) return;
    window._selectStyleV1 = true;

    var PICK_ID = 'jennySelectPickerV1';
    var ACCENT = '#58a6ff';

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }

    // ---------- вид закрытого списка ----------
    (function addStyle() {
        if (document.getElementById('jennySelectStyleV1Css')) return;
        var arrow = "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='12' height='8' viewBox='0 0 12 8'><path d='M1 1l5 5 5-5' fill='none' stroke='%2358a6ff' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/></svg>\")";
        var st = document.createElement('style');
        st.id = 'jennySelectStyleV1Css';
        st.textContent =
            'select:not([multiple]):not([size]){-webkit-appearance:none!important;appearance:none!important;' +
            'background-image:' + arrow + '!important;background-repeat:no-repeat!important;' +
            'background-position:right 8px center!important;background-size:11px 7px!important;padding-right:24px!important;cursor:pointer;}' +
            '#' + PICK_ID + '{position:fixed;inset:0;z-index:2147483600;background:rgba(0,0,0,0.55);display:flex;align-items:flex-end;justify-content:center;' +
            'opacity:0;transition:opacity .14s ease;-webkit-tap-highlight-color:transparent;}' +
            '#' + PICK_ID + '.show{opacity:1;}' +
            '#' + PICK_ID + ' .jsp-card{width:100%;max-width:560px;max-height:72vh;display:flex;flex-direction:column;margin:0 8px 10px 8px;' +
            'background:linear-gradient(160deg,#0d1117,#111824);border:1.5px solid #30363d;border-radius:16px;box-shadow:0 -6px 30px rgba(0,0,0,0.7);' +
            'transform:translateY(16px);transition:transform .16s ease;overflow:hidden;}' +
            '#' + PICK_ID + '.show .jsp-card{transform:none;}' +
            '#' + PICK_ID + ' .jsp-head{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:11px 14px 9px 14px;border-bottom:1px solid #21262d;}' +
            '#' + PICK_ID + ' .jsp-title{font-size:12.5px;font-weight:900;color:' + ACCENT + ';white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}' +
            '#' + PICK_ID + ' .jsp-x{flex-shrink:0;padding:3px 10px;border-radius:8px;border:1px solid #30363d;background:#161b22;color:#8b949e;font-size:12px;font-weight:bold;}' +
            '#' + PICK_ID + ' .jsp-list{overflow-y:auto;-webkit-overflow-scrolling:touch;padding:6px 0 8px 0;}' +
            '#' + PICK_ID + ' .jsp-grp{padding:9px 16px 4px 16px;font-size:10px;font-weight:900;letter-spacing:0.6px;text-transform:uppercase;color:#8b949e;}' +
            '#' + PICK_ID + ' .jsp-opt{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:2px 8px;padding:11px 12px;border-radius:10px;' +
            'font-size:13px;font-weight:700;color:#e6edf3;border:1px solid transparent;}' +
            '#' + PICK_ID + ' .jsp-opt:active{background:rgba(88,166,255,0.10);}' +
            '#' + PICK_ID + ' .jsp-opt.sel{background:rgba(88,166,255,0.16);border-color:rgba(88,166,255,0.55);color:#fff;}' +
            '#' + PICK_ID + ' .jsp-opt.sel .jsp-mark{color:' + ACCENT + ';}' +
            '#' + PICK_ID + ' .jsp-opt.dis{opacity:0.4;}' +
            '#' + PICK_ID + ' .jsp-mark{font-size:14px;font-weight:900;color:transparent;flex-shrink:0;}';
        (document.head || document.documentElement).appendChild(st);
    })();

    // ---------- панель выбора ----------
    function titleFor(sel) {
        var t = sel.getAttribute('aria-label') || sel.getAttribute('title') || '';
        if (!t && sel.id) {
            var lab = document.querySelector('label[for="' + sel.id + '"]');
            if (lab) t = lab.textContent;
        }
        if (!t) {
            var p = sel.previousElementSibling;
            if (p && p.textContent && p.textContent.trim().length < 40) t = p.textContent;
        }
        t = String(t || '').replace(/\s+/g, ' ').replace(/[:：]\s*$/, '').trim();
        return t || tr('Выбор', 'Choose');
    }

    function closePicker() {
        var p = document.getElementById(PICK_ID);
        if (!p) return false;
        p.classList.remove('show');
        setTimeout(function() { try { p.remove(); } catch (e) {} }, 150);
        return true;
    }
    window.jennyCloseSelectPickerV1 = closePicker;

    function choose(sel, idx) {
        closePicker();
        if (idx < 0 || idx === sel.selectedIndex) return;
        sel.selectedIndex = idx;
        try { sel.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
        try { sel.dispatchEvent(new Event('change', { bubbles: true })); } catch (e) {}
    }

    function openPicker(sel) {
        var old = document.getElementById(PICK_ID);
        if (old) old.remove();
        var ov = document.createElement('div');
        ov.id = PICK_ID;
        ov.addEventListener('click', function(e) { if (e.target === ov) closePicker(); });
        var card = document.createElement('div'); card.className = 'jsp-card';
        var head = document.createElement('div'); head.className = 'jsp-head';
        var ttl = document.createElement('div'); ttl.className = 'jsp-title'; ttl.textContent = titleFor(sel);
        var x = document.createElement('button'); x.type = 'button'; x.className = 'jsp-x'; x.textContent = '✕';
        x.addEventListener('click', function(e) { e.stopPropagation(); closePicker(); });
        head.appendChild(ttl); head.appendChild(x); card.appendChild(head);
        var list = document.createElement('div'); list.className = 'jsp-list';
        var selRow = null;
        Array.prototype.forEach.call(sel.children, function(node) {
            var addOpt = function(opt) {
                if (opt.hidden) return;
                var idx = Array.prototype.indexOf.call(sel.options, opt);
                var row = document.createElement('div');
                row.className = 'jsp-opt' + (idx === sel.selectedIndex ? ' sel' : '') + (opt.disabled ? ' dis' : '');
                var tx = document.createElement('span'); tx.textContent = opt.textContent;
                var mk = document.createElement('span'); mk.className = 'jsp-mark'; mk.textContent = '✓';
                row.appendChild(tx); row.appendChild(mk);
                if (!opt.disabled) row.addEventListener('click', function(e) { e.stopPropagation(); choose(sel, idx); });
                if (idx === sel.selectedIndex) selRow = row;
                list.appendChild(row);
            };
            if (node.tagName === 'OPTGROUP') {
                var g = document.createElement('div'); g.className = 'jsp-grp'; g.textContent = node.label || '';
                list.appendChild(g);
                Array.prototype.forEach.call(node.children, function(o) { if (o.tagName === 'OPTION') addOpt(o); });
            } else if (node.tagName === 'OPTION') {
                addOpt(node);
            }
        });
        card.appendChild(list);
        ov.appendChild(card);
        document.body.appendChild(ov);
        setTimeout(function() {
            ov.classList.add('show');
            if (selRow && selRow.scrollIntoView) { try { selRow.scrollIntoView({ block: 'center' }); } catch (e) {} }
        }, 10);
    }

    // ---------- перехват нажатия на список ----------
    function targetSelect(ev) {
        var t = ev.target;
        if (!t || !t.closest) return null;
        var s = t.closest('select');
        if (!s || s.multiple || (s.size && s.size > 1) || s.disabled) return null;
        if (s.getAttribute('data-native-select') === '1') return null;   // если где-то нужен системный список
        return s;
    }
    var lastOpen = 0;
    function onPress(ev) {
        var s = targetSelect(ev);
        if (!s) return;
        ev.preventDefault();          // не открывать системное окно
        ev.stopPropagation();
        var now = Date.now();
        if (now - lastOpen < 400) return;   // одно нажатие даёт и mousedown, и click
        lastOpen = now;
        try { s.blur(); } catch (e) {}
        openPicker(s);
    }
    document.addEventListener('mousedown', onPress, true);
    document.addEventListener('click', function(ev) {
        var s = targetSelect(ev);
        if (!s) return;
        ev.preventDefault();
        if (Date.now() - lastOpen >= 400) onPress(ev);
    }, true);
    document.addEventListener('keydown', function(ev) {
        if (ev.key === 'Escape') closePicker();
    }, true);

    // «назад» нижней панели — сначала закрывает панель выбора
    function wrapNav() {
        var cur = window.jennyNavV423;
        if (typeof cur !== 'function' || cur._selPickV1) return;
        var w = function(cmd) {
            if (cmd === 'back' && closePicker()) return;
            return cur.apply(this, arguments);
        };
        try { Object.keys(cur).forEach(function(k) { w[k] = cur[k]; }); } catch (e) {}
        w._selPickV1 = true;
        window.jennyNavV423 = w;
    }
    wrapNav();
    [1000, 4000, 10000].forEach(function(ms) { setTimeout(wrapNav, ms); });
})();
