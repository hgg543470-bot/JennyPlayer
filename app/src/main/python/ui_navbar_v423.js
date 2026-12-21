/* ============================================================================
 * ui_navbar_v423.js — Свой мини-бар «назад / домой / список открытых окон»
 *
 * Склейка:  /bundle_2_player.js, последний модуль списка JENNY_BUNDLE_PLAYER (player.py).
 * Внутри:   jennyNavV423 (вход для кнопок), jennyNavListOpenWindowsV423
 * Подробно: FILES.md (карта файлов).
 *
 * [FIX-SYSTEM-ZONES-V423] Сами кнопки рисует приложение (MainActivity.java) в нижней чёрной зоне экрана —
 * она находится вне страницы. Кнопки зовут window.jennyNavV423('back' | 'home' | 'list'), а эта часть
 * решает, что делать с окнами плеера (настройки, торрент, YouTube, Spaces, радио, экспорт и т. д.):
 *   назад  — убрать верхнее окно: если у него есть кнопка «в фон» — в фон (остаётся в списке), иначе закрыть;
 *   домой  — спрятать все открытые окна, не закрывая (они остаются в списке как «в фоне»);
 *   список — показать/убрать список открытых и свёрнутых окон: нажатие на строку выводит окно вперёд,
 *            смахивание строки вбок закрывает ([FIX-NAV-SWIPE-CLOSE-V439]; раньше был крестик). В строке —
 *            оценка памяти окна ([FIX-NAV-RAM-V439]).
 * Ни одно окно плеера не переделывалось: модуль только находит их на странице и прячет/показывает.
 * ============================================================================ */
;(function() {
    if (window._jennyNavBarV423Installed) return;
    window._jennyNavBarV423Installed = true;

    var WINDOW_SELECTOR = '.jenny-modal-backdrop-v71, .exp-modal-backdrop-v69, .modal-overlay, [id$="Modal"], [id*="ModalV"], [id$="ModalDeckB"]';
    var SHEET_ID = 'jennyNavSheetV423';

    // Понятные названия известных окон (остальные берут заголовок из самого окна)
    var TITLES = {
        settingsModal: ['⚙️ Настройки', '⚙️ Settings'],
        settingsModalDeckB: ['⚙️ Настройки Деки Б', '⚙️ Deck B settings'],
        favModal: ['❤️ Избранное', '❤️ Favorites'],
        eqModal: ['🎚 Эквалайзер', '🎚 Equalizer'],
        eqModalDeckB: ['🎚 Эквалайзер Деки Б', '🎚 Deck B equalizer'],
        specModal: ['📊 Анализатор спектра', '📊 Spectrum analyzer'],
        specModalDeckB: ['📊 Спектр Деки Б', '📊 Deck B spectrum'],
        themeModal: ['🎨 Темы', '🎨 Themes'],
        jennyHelpModal: ['📖 Справка', '📖 Help'],
        exportModalV69: ['💾 Экспорт', '💾 Export'],
        trackInfoModal: ['ℹ️ Сведения о треке', 'ℹ️ Track info'],
        jennyTorrentModalV91: ['🧲 Торрент-студия', '🧲 Torrent studio'],
        jennySoundCloudModalV93: ['☁️ SoundCloud', '☁️ SoundCloud'],
        jennyYoutubeModalV230: ['▶️ YouTube', '▶️ YouTube'],
        jennyYoutubeStudioModalV230: ['▶️ YouTube-студия', '▶️ YouTube studio'],
        jennySpacesStudioModalV264: ['🌌 Spaces', '🌌 Spaces'],
        jennyFlacRadioModalV91: ['📻 Радиоэфир', '📻 Radio'],
        jennyKhinsiderModalV88: ['🎮 OST / архив', '🎮 OST / archive'],
        jennyFolderManagerModal: ['📁 Папки', '📁 Folders'],
        jennyTrackersModalV110: ['🧲 Трекеры', '🧲 Trackers'],
        jennyTorInspectorModalV128: ['🔎 Инспектор торрента', '🔎 Torrent inspector'],
        jennyMetaEditorModalV71: ['🏷 Теги трека', '🏷 Track tags'],
        jennyThemeFilesModal: ['🎨 Файлы тем', '🎨 Theme files']
    };

    var minimized = [];   // окна, спрятанные кнопкой «домой»: { el, inlineDisplay, inlinePriority, viaToggle }

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function hint(text) { if (typeof window.showToast === 'function') window.showToast(text); }

    function isShown(el) {
        if (!el || !el.isConnected || el.tagName === 'STYLE' || el.tagName === 'SCRIPT' || el.id === SHEET_ID) return false;
        if (el.classList.contains('modal-overlay')) return el.classList.contains('open');
        var cs = window.getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') < 0.05) return false;
        var r = el.getBoundingClientRect();
        // Окно — это то, что занимает заметную часть экрана (мелкие всплывающие меню не считаем)
        return r.width >= window.innerWidth * 0.5 && r.height >= window.innerHeight * 0.25;
    }

    function zIndexOf(el) {
        var z = parseInt(window.getComputedStyle(el).zIndex, 10);
        return isFinite(z) ? z : 0;
    }

    // Открытые окна, верхнее — первым
    function openWindows() {
        var all = Array.prototype.slice.call(document.querySelectorAll(WINDOW_SELECTOR));
        var shown = all.filter(function(el, i) {
            if (!isShown(el)) return false;
            // вложенные совпадения (окно внутри окна) не считаем отдельными окнами
            for (var p = el.parentElement; p; p = p.parentElement) {
                if (p.matches && p.matches(WINDOW_SELECTOR) && isShown(p)) return false;
            }
            return true;
        });
        var order = shown.map(function(el, i) { return { el: el, z: zIndexOf(el), i: i }; });
        order.sort(function(a, b) { return (b.z - a.z) || (b.i - a.i); });
        return order.map(function(o) { return o.el; });
    }

    function pruneMinimized() {
        minimized = minimized.filter(function(m) { return m.el && m.el.isConnected && !isShown(m.el); });
    }

    function titleOf(el) {
        // [FIX-KH-SPLIT-V1] окно может само сказать своё название (OST и архив — одно окно в двух режимах)
        if (el.dataset && el.dataset.navTitleV1) return el.dataset.navTitleV1;
        var t = TITLES[el.id];
        if (t) return tr(t[0], t[1]);
        var hdr = el.querySelector('.jenny-modal-hdr-v71 span, .cp-title, h1, h2, h3, [id$="Title"]');
        var txt = hdr ? String(hdr.textContent || '').replace(/\s+/g, ' ').trim() : '';
        if (txt) return txt.length > 38 ? (txt.slice(0, 37) + '…') : txt;
        return el.id ? el.id.replace(/^jenny/, '').replace(/Modal.*$/, '') : tr('Окно', 'Window');
    }

    function hideWindow(el) {
        if (el.classList.contains('modal-overlay')) {
            if (typeof window.toggleModal === 'function' && el.id) window.toggleModal(el.id);
            else el.classList.remove('open');
            return { el: el, viaToggle: true };
        }
        var rec = { el: el, viaToggle: false, inlineDisplay: el.style.getPropertyValue('display'), inlinePriority: el.style.getPropertyPriority('display') };
        el.style.setProperty('display', 'none', 'important');
        return rec;
    }

    function restoreWindow(rec) {
        var el = rec.el;
        if (!el || !el.isConnected) return;
        if (rec.viaToggle) {
            if (!el.classList.contains('open')) {
                if (typeof window.toggleModal === 'function' && el.id) window.toggleModal(el.id);
                else el.classList.add('open');
            }
            return;
        }
        if (rec.inlineDisplay && rec.inlineDisplay !== 'none') el.style.setProperty('display', rec.inlineDisplay, rec.inlinePriority || '');
        else el.style.setProperty('display', 'flex', 'important');   // все окна-подложки плеера показываются как flex
    }

    // [FIX-NAV-BACKGROUND-V424] Кнопки окна делятся на «закрыть» (✕ ✖ Закрыть Отмена) и «в фон» (➖ В фон, Свернуть,
    // всё, что зовёт minimize…). Причина правки: окно, отправленное «в фон» его собственной кнопкой, просто
    // пряталось — и пропадало из списка мини-бара, будто его закрыли. Теперь отправленное в фон окно остаётся
    // в списке как «в фоне» и висит там, пока его не закроют явно (крестик в списке или кнопка ✕ самого окна).
    var CLOSE_LABEL_RX = /^(✖|✕|×|❌|x|закрыть|close|отмена|cancel)$/i;
    var BG_LABEL_RX = /В фон|➖|Свернуть|To background|Minimi[sz]e/i;
    var suppressBgTracking = false;

    function buttonKind(b, win) {
        var label = String(b.textContent || '').trim();
        var oc = String(b.getAttribute('onclick') || '');
        if (CLOSE_LABEL_RX.test(label)) return 'close';
        if (BG_LABEL_RX.test(label) || /minimi[sz]e/i.test(oc)) return 'bg';
        if (win && win.id && oc.indexOf(win.id) !== -1 && /display/.test(oc) && /none/.test(oc)) return 'close';
        return '';
    }

    function findButton(win, kind) {
        var btns = win.querySelectorAll('button, .cp-close-btn');
        for (var i = 0; i < btns.length && i < 60; i++) {
            if (buttonKind(btns[i], win) === kind) return btns[i];
        }
        return null;
    }

    function rememberAsBackground(el) {
        if (!el || !el.isConnected) return;
        for (var i = 0; i < minimized.length; i++) if (minimized[i].el === el) return;
        minimized.push({ el: el, viaToggle: false, inlineDisplay: 'flex', inlinePriority: 'important' });
    }

    // Явное закрытие (крестик в списке мини-бара): своей кнопкой ✕ окна, а если её нет — просто прячем.
    function closeWindow(el) {
        suppressBgTracking = true;
        try {
            // [FIX-AUTOLOAD-OPENED-V447] сообщаем наружу, что окно закрыто явно (смахнуто в списке) — по этому
            // событию ui_autoload_v445.js вычёркивает модуль из списка «вернуть при следующем запуске»
            try { window.dispatchEvent(new CustomEvent('jenny-nav-window-closed-v447', { detail: { id: el.id || '' } })); } catch (eEv) {}
            minimized = minimized.filter(function(m) { return m.el !== el; });
            if (el.classList.contains('modal-overlay')) {
                if (el.classList.contains('open')) {
                    if (typeof window.toggleModal === 'function' && el.id) window.toggleModal(el.id);
                    else el.classList.remove('open');
                }
                return;
            }
            var b = findButton(el, 'close');
            if (b) { try { b.click(); } catch (e) {} }
            if (isShown(el)) el.style.setProperty('display', 'none', 'important');
        } finally {
            setTimeout(function() { suppressBgTracking = false; }, 150);
        }
    }

    // Кнопка «назад»: если у окна есть «в фон» — оно уходит в фон (и остаётся в списке), иначе закрывается.
    function backOutOfWindow(el) {
        // [FIX-NAV-SWIPE-CLOSE-V439] Просьба пользователя (17.12.2026): закрытие — только смахиванием строки в списке
        // окон. Поэтому «назад» теперь ничего не закрывает: окно уходит в фон и остаётся в списке.
        // было: if (el.classList.contains('modal-overlay')) { closeWindow(el); return; }
        if (el.classList.contains('modal-overlay')) { minimized.push(hideWindow(el)); return; }
        var bg = findButton(el, 'bg');
        if (bg) {
            suppressBgTracking = true;
            try { bg.click(); } catch (e) {}
            if (isShown(el)) el.style.setProperty('display', 'none', 'important');
            rememberAsBackground(el);
            setTimeout(function() { suppressBgTracking = false; }, 150);
            return;
        }
        // [FIX-NAV-SWIPE-CLOSE-V439] было: closeWindow(el);
        minimized.push(hideWindow(el));
    }

    // Следим за нажатиями внутри окон: если после нажатия на «в фон» (или на подложку окна, которая у него
    // сворачивает) окно спряталось — запоминаем его как фоновое.
    document.addEventListener('click', function(ev) {
        try {
            setTimeout(ensureBackgroundButtons, 60);
            setTimeout(ensureBackgroundButtons, 500);
            setTimeout(hideWindowCrosses, 80);      // [FIX-NAV-SWIPE-CLOSE-V439]
            setTimeout(hideWindowCrosses, 520);
            if (suppressBgTracking) return;
            var t = ev.target;
            if (!t || !t.closest) return;
            var win = t.closest(WINDOW_SELECTOR);
            if (!win || win.id === SHEET_ID || win.classList.contains('modal-overlay') || !isShown(win)) return;
            var kind = '';
            if (t === win) {
                kind = /minimi[sz]e/i.test(String(win.onclick || '')) ? 'bg' : 'close';
            } else {
                var btn = t.closest('button, .cp-close-btn');
                if (btn && win.contains(btn)) kind = buttonKind(btn, win);
            }
            if (kind !== 'bg') return;
            setTimeout(function() {
                if (!suppressBgTracking && win.isConnected && !isShown(win)) { rememberAsBackground(win); reportCount(); }
            }, 30);
        } catch (e) {}
    }, true);

    // [FIX-NAV-BACKGROUND-V424] У окон YouTube-студии и Spaces была только кнопка ✕. Добавляем рядом «➖ В фон»,
    // как у радио и торрента. Сами окна не переписываются: кнопка вставляется в их шапку перед ✕.
    var BG_BUTTON_TARGETS = {
        jennyYoutubeStudioModalV230: function() {
            if (typeof window.minimizeYoutubeStudioToSearchSlotV259 === 'function') window.minimizeYoutubeStudioToSearchSlotV259();
            else { var m = document.getElementById('jennyYoutubeStudioModalV230'); if (m) m.style.setProperty('display', 'none', 'important'); }
        },
        jennySpacesStudioModalV264: function() {
            var m = document.getElementById('jennySpacesStudioModalV264');
            if (m) m.style.setProperty('display', 'none', 'important');
        }
    };
    function ensureBackgroundButtons() {
        Object.keys(BG_BUTTON_TARGETS).forEach(function(id) {
            try {
                var win = document.getElementById(id);
                if (!win || win.querySelector('.jenny-bg-btn-v424')) return;
                var closeBtn = findButton(win, 'close');
                if (!closeBtn || !closeBtn.parentNode) return;
                var b = document.createElement('button');
                b.type = 'button';
                b.className = 'jenny-bg-btn-v424';
                b.textContent = '➖ ' + tr('В фон', 'To background');
                b.title = tr('Спрятать окно, не закрывая. Вернуть можно через список окон в нижней панели', 'Hide the window without closing it');
                b.style.cssText = 'padding:5px 9px;font-size:11px;border-radius:7px;background:rgba(88,166,255,0.18);border:1px solid #58a6ff;color:#58a6ff;font-weight:bold;white-space:nowrap;flex-shrink:0;cursor:pointer;';
                b.addEventListener('click', function(e) {
                    e.stopPropagation();
                    BG_BUTTON_TARGETS[id]();
                    rememberAsBackground(win);
                    reportCount();
                });
                closeBtn.parentNode.insertBefore(b, closeBtn);
            } catch (e) {}
        });
    }

    function reportCount() {
        pruneMinimized();
        var n = openWindows().length + minimized.length;
        if (n === reportCount._last) return;
        reportCount._last = n;
        try {
            if (window.AndroidBridge && typeof window.AndroidBridge.setNavOpenCountV423 === 'function') {
                window.AndroidBridge.setNavOpenCountV423(n);
            }
        } catch (e) {}
    }

    // ---------- список окон (выезжает снизу страницы, прямо над мини-баром) ----------
    function ensureSheetStyle() {
        if (document.getElementById('jennyNavSheetStyleV423')) return;
        var st = document.createElement('style');
        st.id = 'jennyNavSheetStyleV423';
        st.textContent = [
            '#' + SHEET_ID + '{position:fixed;left:0;right:0;bottom:0;top:0;z-index:2147483645;display:flex;align-items:flex-end;',
            'justify-content:center;background:rgba(0,0,0,0.45);opacity:0;transition:opacity .18s ease;}',
            '#' + SHEET_ID + '.show{opacity:1;}',
            '#' + SHEET_ID + ' .jn-card{width:100%;max-width:520px;max-height:62vh;overflow-y:auto;box-sizing:border-box;',
            'background:linear-gradient(180deg,#1b212c,#0d1117);border:1px solid rgba(255,255,255,0.10);border-bottom:none;',
            'border-radius:18px 18px 0 0;padding:10px 10px 12px;box-shadow:0 -10px 30px rgba(0,0,0,0.7);',
            'transform:translateY(24px);transition:transform .22s cubic-bezier(.2,.9,.3,1.1);}',
            '#' + SHEET_ID + '.show .jn-card{transform:translateY(0);}',
            '#' + SHEET_ID + ' .jn-grip{width:38px;height:4px;border-radius:2px;background:rgba(255,255,255,0.22);margin:0 auto 8px;}',
            '#' + SHEET_ID + ' .jn-head{color:#8b949e;font-size:11px;font-weight:800;letter-spacing:.6px;text-transform:uppercase;padding:0 6px 6px;}',
            '#' + SHEET_ID + ' .jn-row{display:flex;align-items:center;gap:8px;min-height:46px;padding:4px 4px 4px 12px;margin-top:6px;',
            'border-radius:12px;background:rgba(255,255,255,0.045);border:1px solid rgba(255,255,255,0.07);color:#e6edf3;',
            'font-size:13.5px;font-weight:700;-webkit-tap-highlight-color:transparent;}',
            '#' + SHEET_ID + ' .jn-row.min{opacity:0.72;}',
            '#' + SHEET_ID + ' .jn-name{flex:1 1 auto;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
            '#' + SHEET_ID + ' .jn-state{flex:0 0 auto;font-size:10.5px;font-weight:800;padding:2px 7px;border-radius:8px;',
            'color:#3fb950;background:rgba(63,185,80,0.14);}',
            '#' + SHEET_ID + ' .jn-row.min .jn-state{color:#e3b341;background:rgba(227,179,65,0.14);}',
            '#' + SHEET_ID + ' .jn-x{flex:0 0 40px;width:40px;height:38px;border-radius:10px;border:none;background:rgba(248,81,73,0.14);',
            'color:#f85149;font-size:15px;font-weight:900;box-shadow:none;padding:0;}',
            // [FIX-NAV-SWIPE-CLOSE-V439] строка смахивается вбок; [FIX-NAV-RAM-V439] память в строке
            '#' + SHEET_ID + ' .jn-row{touch-action:pan-y;user-select:none;-webkit-user-select:none;will-change:transform;}',
            '#' + SHEET_ID + ' .jn-mem{flex:0 0 auto;font-size:10.5px;font-weight:800;padding:2px 7px;border-radius:8px;',
            'color:#58a6ff;background:rgba(88,166,255,0.13);font-variant-numeric:tabular-nums;white-space:nowrap;}',
            '#' + SHEET_ID + ' .jn-tip{color:#6e7681;font-size:10.5px;font-weight:600;padding:0 6px 2px;}',
            '#' + SHEET_ID + ' .jn-total{color:#58a6ff;font-size:10.5px;font-weight:700;padding:0 6px 4px;font-variant-numeric:tabular-nums;}',
            '#' + SHEET_ID + ' .jn-empty{color:#8b949e;font-size:13px;text-align:center;padding:18px 8px;}'
        ].join('');
        (document.head || document.documentElement).appendChild(st);
    }

    function closeSheet() {
        var sh = document.getElementById(SHEET_ID);
        if (!sh) return false;
        // Список исчезает плавно (0,2 с); уже исчезающий считаем закрытым, чтобы быстрые нажатия не терялись
        sh.id = SHEET_ID + 'Closing';
        sh.style.pointerEvents = 'none';
        sh.style.opacity = '0';
        setTimeout(function() { try { sh.remove(); } catch (e) {} }, 200);
        return true;
    }

    function bringForward(target, rec) {
        touchUsed(target);    // [FIX-NAV-MRU-ORDER-V1]
        // выводим выбранное окно вперёд: остальные открытые уходят в «свёрнутые»
        openWindows().forEach(function(el) { if (el !== target) minimized.push(hideWindow(el)); });
        if (rec) {
            minimized = minimized.filter(function(m) { return m !== rec; });
            restoreWindow(rec);
        }
    }

    // ---------- [FIX-NAV-SWIPE-CLOSE-V439] смахивание строки списка ----------
    function attachSwipe(row, onClose) {
        var st = { id: null, x0: 0, y0: 0, dx: 0, drag: false, movedTs: 0 };
        var setX = function(dx, anim) {
            row.style.transition = anim ? 'transform .18s ease, opacity .18s ease' : 'none';
            row.style.transform = dx ? ('translateX(' + dx + 'px)') : '';
            row.style.opacity = dx ? String(Math.max(0.15, 1 - Math.abs(dx) / (row.offsetWidth || 300))) : '';
        };
        row.addEventListener('pointerdown', function(e) {
            if (st.id !== null) return;
            st.id = e.pointerId; st.x0 = e.clientX; st.y0 = e.clientY; st.dx = 0; st.drag = false;
        });
        row.addEventListener('pointermove', function(e) {
            if (e.pointerId !== st.id) return;
            var dx = e.clientX - st.x0, dy = e.clientY - st.y0;
            if (!st.drag) {
                if (Math.abs(dx) < 12 || Math.abs(dx) < Math.abs(dy) * 1.3) return;
                st.drag = true;
                try { row.setPointerCapture(e.pointerId); } catch (er) {}
            }
            st.dx = dx; st.movedTs = Date.now();
            setX(dx, false);
            e.preventDefault();
        });
        var finish = function(e, cancelled) {
            if (e.pointerId !== st.id) return;
            st.id = null;
            if (!st.drag) return;
            st.drag = false; st.movedTs = Date.now();
            var w = row.offsetWidth || 300;
            if (!cancelled && Math.abs(st.dx) > Math.min(110, w * 0.3)) {
                setX(st.dx > 0 ? w : -w, true);
                try { if (typeof navigator.vibrate === 'function') navigator.vibrate(12); } catch (er) {}
                setTimeout(onClose, 170);
            } else {
                setX(0, true);
            }
        };
        row.addEventListener('pointerup', function(e) { finish(e, false); });
        row.addEventListener('pointercancel', function(e) { finish(e, true); });
        return { moved: function() { return Date.now() - st.movedTs < 400; } };
    }

    // ---------- [FIX-NAV-SWIPE-CLOSE-V439] крестики закрытия внутри окон спрятаны ----------
    // Просьба пользователя (17.12.2026): «все крестики закрытия при заходе в модули удали, оставь закрытие только
    // жестом смахивания в недавно открытых». Кнопки не удаляются из окон, а прячутся: смахивание в списке
    // по-прежнему «нажимает» спрятанный крестик окна, чтобы окно закрылось своим штатным способом.
    // Прячутся только крестики, закрывающие само окно (не «убрать строку», «отменить загрузку» и т. п.), и только
    // когда нижний мини-бар действительно есть (приложение на телефоне) — иначе из окна было бы не выйти.
    // Выключить: в консоли localStorage.setItem('jenny_keep_cross_v439', '1').
    var CROSS_RX = /^(✖|✕|×|❌)\uFE0F?(\s*(закрыть|close))?$/i;
    function navBarPresent() {
        try { return Boolean(window.AndroidBridge && typeof window.AndroidBridge.setNavOpenCountV423 === 'function') || Boolean(window._forceHideCrossV439); } catch (e) { return false; }
    }
    function hideWindowCrosses() {
        try {
            if (!navBarPresent()) return;
            try { if (localStorage.getItem('jenny_keep_cross_v439') === '1') return; } catch (e) {}
            var wins = document.querySelectorAll(WINDOW_SELECTOR);
            for (var w = 0; w < wins.length; w++) {
                var win = wins[w];
                if (win.id === SHEET_ID) continue;
                var btns = win.querySelectorAll('button, .cp-close-btn');
                for (var i = 0; i < btns.length && i < 80; i++) {
                    var b = btns[i];
                    if (b._crossHiddenV439) continue;
                    var label = String(b.textContent || '').trim();
                    if (!CROSS_RX.test(label)) continue;
                    var oc = String(b.getAttribute('onclick') || '');
                    var closesWin = b.classList.contains('cp-close-btn')
                        || (win.id && oc.indexOf(win.id) !== -1)
                        || /close|minimi[sz]e/i.test(oc)
                        || (!oc && b.closest && b.closest('.jenny-modal-hdr-v71, .cp-header, .modal-header'));
                    if (!closesWin) continue;
                    if (b.closest && b.closest(WINDOW_SELECTOR) !== win && !(win.id && oc.indexOf(win.id) !== -1)) continue;
                    b._crossHiddenV439 = true;
                    b.style.setProperty('display', 'none', 'important');
                }
            }
        } catch (e) {}
    }
    // окно, спрятанное в фон, могли открыть заново новым экземпляром с тем же id — старый спрятанный убираем
    function dropSupersededHidden() {
        minimized = minimized.filter(function(m) {
            try {
                if (!m.el || !m.el.id || !m.el.isConnected) return true;
                var same = document.querySelectorAll('[id="' + m.el.id + '"]');
                if (same.length < 2) return true;
                for (var i = 0; i < same.length; i++) {
                    if (same[i] !== m.el && isShown(same[i])) { m.el.remove(); return false; }
                }
            } catch (e) {}
            return true;
        });
    }

    // ---------- [FIX-NAV-RAM-V439] память по окнам ----------
    // Просьба пользователя (17.12.2026): показывать в строке окна, сколько оперативной памяти оно занимает,
    // обновляя раз в 10 секунд. Важно: все окна плеера — части одной страницы, и система не сообщает память
    // отдельно по каждому. Поэтому в строке — ОЦЕНКА по тому, что окно реально держит (элементы страницы, текст,
    // картинки, холсты, кадры видео), со знаком «≈». Знак «+» — в окне есть встроенная страница или видео, чью
    // память измерить нельзя. Настоящие измеренные числа (всё приложение, вся страница) — в шапке списка.
    // Модуль может сообщить точнее: window.jennyNavMemProvidersV439['idОкна'] = function() { return байты; }.
    window.jennyNavMemProvidersV439 = window.jennyNavMemProvidersV439 || {};
    function fmtBytes(n) {
        if (!isFinite(n) || n <= 0) return '0';
        if (n < 1024 * 1024) return Math.max(1, Math.round(n / 1024)) + tr(' КБ', ' KB');
        var mb = n / 1048576;
        return (mb < 100 ? mb.toFixed(1) : String(Math.round(mb))).replace('.', tr(',', '.')) + tr(' МБ', ' MB');
    }
    function estimateWindowBytes(el) {
        var bytes = 0, more = false;
        try {
            var all = el.getElementsByTagName('*');
            bytes += (all.length + 1) * 900;                               // сам элемент страницы со стилем и раскладкой
            bytes += String(el.textContent || '').length * 2;
            var i, list = el.getElementsByTagName('img');
            for (i = 0; i < list.length; i++) bytes += (list[i].naturalWidth || 0) * (list[i].naturalHeight || 0) * 4;
            list = el.getElementsByTagName('canvas');
            for (i = 0; i < list.length; i++) bytes += (list[i].width || 0) * (list[i].height || 0) * 4;
            list = el.getElementsByTagName('video');
            for (i = 0; i < list.length; i++) {
                bytes += (list[i].videoWidth || 0) * (list[i].videoHeight || 0) * 4 * 6;
                if (list[i].currentSrc || list[i].src) more = true;
            }
            if (el.getElementsByTagName('iframe').length || el.getElementsByTagName('audio').length) more = true;
            var prov = el.id && window.jennyNavMemProvidersV439[el.id];
            if (typeof prov === 'function') { var extra = Number(prov()); if (isFinite(extra) && extra > 0) bytes += extra; }
        } catch (e) {}
        return { bytes: bytes, more: more };
    }
    function memText(el) {
        var m = estimateWindowBytes(el);
        return '≈' + fmtBytes(m.bytes) + (m.more ? '+' : '');
    }
    function totalMemText() {
        var parts = [];
        try {
            if (window.AndroidBridge && typeof window.AndroidBridge.getAppMemoryKbV439 === 'function') {
                var kb = Number(window.AndroidBridge.getAppMemoryKbV439());
                if (isFinite(kb) && kb > 0) parts.push(tr('приложение ', 'app ') + fmtBytes(kb * 1024));
            }
        } catch (e) {}
        try {
            var pm = window.performance && window.performance.memory;
            if (pm && pm.usedJSHeapSize) parts.push(tr('страница ', 'page ') + fmtBytes(pm.usedJSHeapSize));
        } catch (e) {}
        return parts.length ? (tr('Память сейчас: ', 'Memory now: ') + parts.join(' · ')) : tr('Память: по окнам — оценка (≈)', 'Memory: per-window figures are estimates (≈)');
    }
    function refreshSheetMemory() {
        var sh = document.getElementById(SHEET_ID);
        if (!sh) return;
        try {
            var t = sh.querySelector('.jn-total'); if (t) t.textContent = totalMemText();
            var ms = sh.querySelectorAll('.jn-mem');
            for (var i = 0; i < ms.length; i++) if (ms[i]._winEl) ms[i].textContent = memText(ms[i]._winEl);
        } catch (e) {}
    }
    setInterval(refreshSheetMemory, 10000);      // раз в 10 секунд, и только пока список открыт

    function renderSheet() {
        ensureSheetStyle();
        var old = document.getElementById(SHEET_ID);
        if (old) old.remove();
        pruneMinimized();
        var sh = document.createElement('div');
        sh.id = SHEET_ID;
        sh.addEventListener('click', function(e) { if (e.target === sh) closeSheet(); });
        var card = document.createElement('div'); card.className = 'jn-card';
        var grip = document.createElement('div'); grip.className = 'jn-grip'; card.appendChild(grip);
        var head = document.createElement('div'); head.className = 'jn-head';
        head.textContent = tr('Открытые окна', 'Open windows'); card.appendChild(head);
        // [FIX-NAV-RAM-V439] общая память (настоящие числа) и подсказка про смахивание
        var total = document.createElement('div'); total.className = 'jn-total'; total.textContent = totalMemText(); card.appendChild(total);
        var tip = document.createElement('div'); tip.className = 'jn-tip';
        tip.textContent = tr('Смахните строку вбок, чтобы закрыть окно', 'Swipe a row sideways to close the window'); card.appendChild(tip);

        var items = openWindows().map(function(el) { return { el: el, rec: null }; })
            .concat(minimized.map(function(m) { return { el: m.el, rec: m }; }));
        // [FIX-NAV-MRU-ORDER-V1] Просьба пользователя (19.12.2026): «нажал домой, в недавних ОСТ вверху; открыл его,
        // снова домой — он уже в самом низу. Не логично». Причина: список шёл в порядке, в каком окна уходили в фон,
        // и окно, снова ушедшее в фон, вставало в конец. Теперь — по последнему использованию: сверху то, чем
        // пользовались последним (открытое сейчас — выше всех), как в недавних приложениях телефона.
        items.forEach(function(it, i) { it.i = i; it.ts = usedTs(it.el); });
        items.sort(function(a, b) { return ((a.rec ? 1 : 0) - (b.rec ? 1 : 0)) || (b.ts - a.ts) || (a.i - b.i); });
        if (!items.length) {
            var empty = document.createElement('div'); empty.className = 'jn-empty';
            empty.textContent = tr('Открытых окон нет', 'No open windows'); card.appendChild(empty);
        }
        items.forEach(function(it) {
            var row = document.createElement('div'); row.className = 'jn-row' + (it.rec ? ' min' : '');
            var name = document.createElement('div'); name.className = 'jn-name'; name.textContent = titleOf(it.el);
            var state = document.createElement('div'); state.className = 'jn-state';
            state.textContent = it.rec ? tr('в фоне', 'background') : tr('открыто', 'open');
            // [FIX-NAV-SWIPE-CLOSE-V439] Крестика в строке больше нет (просьба пользователя, 17.12.2026): окно
            // закрывается смахиванием строки вбок. Прежний код крестика оставлен для справки:
            //   var x = document.createElement('button'); x.type = 'button'; x.className = 'jn-x'; x.textContent = '✕';
            //   x.addEventListener('click', function(e) { e.stopPropagation(); …closeWindow(it.el); renderSheet(); reportCount(); });
            var closeIt = function() {
                if (it.rec) { minimized = minimized.filter(function(m) { return m !== it.rec; }); restoreWindow(it.rec); }
                closeWindow(it.el);
                renderSheet();
                reportCount();
            };
            var swiped = attachSwipe(row, closeIt);
            row.addEventListener('click', function() {
                if (swiped.moved()) return;          // это было смахивание, а не нажатие
                bringForward(it.el, it.rec);
                closeSheet();
                reportCount();
            });
            // [FIX-NAV-RAM-V439] сколько памяти держит окно (оценка; обновляется раз в 10 с)
            var mem = document.createElement('div'); mem.className = 'jn-mem'; mem._winEl = it.el;
            mem.textContent = memText(it.el);
            row.appendChild(name); row.appendChild(mem); row.appendChild(state);
            card.appendChild(row);
        });
        sh.appendChild(card);
        document.body.appendChild(sh);
        setTimeout(function() { sh.classList.add('show'); }, 15);
    }

    // Для проверки и отладки: что модуль считает открытыми окнами
    window.jennyNavListOpenWindowsV423 = function() {
        pruneMinimized();
        return {
            open: openWindows().map(function(el) { return el.id || el.className; }),
            hidden: minimized.map(function(m) { return m.el.id || m.el.className; })
        };
    };

    // Вход для кнопок мини-бара
    window.jennyNavV423 = function(cmd) {
        try {
            if (cmd === 'list') {
                if (!closeSheet()) renderSheet();
            } else if (cmd === 'back') {
                if (closeSheet()) { /* список был открыт — «назад» закрывает его */ }
                else {
                    var wins = openWindows();
                    if (wins.length) backOutOfWindow(wins[0]);
                    else {
                        pruneMinimized();
                        hint(minimized.length
                            ? tr('↩️ Открытых окон нет. Свёрнутые — в списке (квадрат справа)', '↩️ Nothing open. Hidden windows are in the list (square on the right)')
                            : tr('↩️ Закрывать нечего — вы на главном экране', '↩️ Nothing to close — this is the main screen'));
                    }
                }
            } else if (cmd === 'home') {
                closeSheet();
                var open = openWindows();
                open.forEach(function(el) { minimized.push(hideWindow(el)); });
                if (open.length) hint(tr('🏠 Свёрнуто окон: ' + open.length + ' — вернуть можно через список', '🏠 Windows hidden: ' + open.length + ' — bring them back from the list'));
                var list = document.querySelector('.middle-list-container');
                if (!open.length && list) { try { list.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { list.scrollTop = 0; } }
            }
        } catch (e) {}
        reportCount();
    };

    // [FIX-AUTOLOAD-PINNED-V445] Вход для ui_autoload_v445.js (автозагрузка прикреплённых модулей при запуске):
    // отправить одно конкретное окно в фон тем же путём, что и кнопка «назад» (окно остаётся в списке).
    // Раньше наружу был выведен только вход «свернуть всё» (home), а он прятал бы и окна, открытые человеком.
    // [FIX-KH-SPLIT-V1] запомнить уже спрятанное окно как «в фоне» (для отложенного окна OST/архива)
    window.jennyNavRememberBgV1 = function(el) { try { rememberAsBackground(el); } catch (e) {} reportCount(); };
    window.jennyNavTouchUsedV1 = function(el) { touchUsed(el); };
    window.jennyNavSendToBackgroundV445 = function(el) {
        try { if (el && el.isConnected && isShown(el)) backOutOfWindow(el); } catch (e) {}
        reportCount();
    };

    // Число на значке списка: обновляем нечасто и только когда оно изменилось
    setInterval(function() { ensureBackgroundButtons(); hideWindowCrosses(); dropSupersededHidden(); reportCount(); }, 1500);   // [FIX-NAV-SWIPE-CLOSE-V439]
    // [FIX-NAV-MODULE-RECENTS-V1] Просьба пользователя (19.12.2026): «чтоб модуль каждый открывался и фиксировался
    // в недавних просто по тапу на него — и из шапки, и из подменю. Прокликал все значки — и ничего нет в недавних».
    // Причина (проверено на телефоне): при открытии модуля его код прячет окно предыдущего модуля (display:none),
    // минуя кнопку «в фон», — список окон этого не видел, и в нём оставался только последний открытый модуль
    // (радио и архив пропадали, хотя их окна оставались на странице). Теперь: окна модулей, которые были
    // открыты до нажатия и спрятались после него сами (не крестиком и не смахиванием в списке), запоминаются
    // как «в фоне». Явное закрытие (кнопка ✕/«Закрыть» окна, смахивание строки) — как раньше, закрывает.
    // [FIX-NAV-MRU-ORDER-V1] когда окном пользовались последний раз
    function touchUsed(el) { try { if (el) el._navUsedTsV1 = Date.now(); } catch (e) {} }
    function usedTs(el) { return (el && el._navUsedTsV1) || 0; }
    function isModuleWin(el) {
        if (!el || !el.id) return false;
        if (typeof window.isModuleWindowV427 === 'function') return window.isModuleWindowV427(el);
        return /^jenny[A-Za-z0-9]*Modal/.test(el.id);
    }
    document.addEventListener('click', function(ev) {
        try {
            if (suppressBgTracking) return;
            var t = ev.target;
            var btn = t && t.closest ? t.closest('button, .cp-close-btn') : null;
            if (btn) {
                var w0 = btn.closest(WINDOW_SELECTOR);
                if (w0 && buttonKind(btn, w0) === 'close') return;      // явное «закрыть» — не трогаем
            }
            var shownBefore = openWindows();
            var before = shownBefore.filter(isModuleWin);
            // [FIX-NAV-MRU-ORDER-V1] окно, которое показалось после нажатия (открыли модуль), — использовано сейчас
            setTimeout(function() {
                openWindows().forEach(function(el) { if (shownBefore.indexOf(el) < 0) touchUsed(el); });
                if (shownBefore[0] && isShown(shownBefore[0])) touchUsed(shownBefore[0]);   // работа внутри открытого окна
            }, 700);
            if (!before.length) return;
            var check = function() {
                if (suppressBgTracking) return;
                var hit = false;
                before.forEach(function(el) {
                    if (!el.isConnected || isShown(el)) return;
                    for (var i = 0; i < minimized.length; i++) if (minimized[i].el === el) return;
                    rememberAsBackground(el);
                    hit = true;
                });
                if (hit) reportCount();
            };
            setTimeout(check, 700);
            setTimeout(check, 1800);
        } catch (e) {}
    }, true);

    // [FIX-NAV-BACK-HOME-V1] для «назад»: есть ли что закрывать (список или окно). Если нечего — плеер уходит
    // на рабочий стол телефона с плавающим плеером (логика в ui_video_native_v1.js).
    window.jennyNavHasOpenV1 = function() {
        try { return !!document.getElementById(SHEET_ID) || openWindows().length > 0; } catch (e) { return true; }
    };
})();
