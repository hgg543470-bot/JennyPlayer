/* [JENNY-FILE-INFO] ui_firstrun_v440.js
 * Что здесь: [FIX-LANG-INTRO-ONCE-V440] Кнопка выбора языка RU/EN у строки поиска и две её анимации
 *            («дребезжит» и «убегает в настройки», а на её место прилетают кнопки обновления) — только
 *            при самом первом запуске.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщение пользователя 17.12.2026): «при закрытии потом открытии выбор языка снова на главной,
 *   такого быть не должно. Те две анимации должны быть только при первом запуске, и сохраняться даже при
 *   удалении-установке».
 *   Раньше признак «кнопка уже убежала» (window._hasLangRunAway) жил только до закрытия программы, поэтому
 *   каждый запуск начинался как первый.
 * Как теперь:
 *   Когда кнопка в первый раз встала в настройки, ставится отметка в двух местах:
 *     1) в памяти страницы (localStorage) — чтобы при следующем запуске сработать мгновенно;
 *     2) в файле настроек на общем диске (Music/jenny_dsp_preset.json, поле langIntroDoneV440) — он не
 *        стирается при удалении программы, поэтому отметка переживает переустановку.
 *   Если отметка есть, при запуске сразу, без анимаций, ставится конечное состояние: кнопки языка у поиска
 *   нет (она в настройках), кнопки обновления стоят на её месте. Сами функции анимаций не менялись.
 *   После переустановки файл настроек читается только после выдачи разрешения на память, поэтому отметка
 *   из файла проверяется несколько раз в первые 28 секунд (анимация «побега» начинается на 30-й).
 */
;(function() {
    if (window._jennyFirstRunV440Installed) return;
    window._jennyFirstRunV440Installed = true;

    var LS_KEY = 'jenny_lang_intro_done_v440';
    var CFG_KEY = 'langIntroDoneV440';
    var applied = false, waitedTicks = 0;

    function localDone() { try { return localStorage.getItem(LS_KEY) === '1'; } catch (e) { return false; } }
    function configDone() { return Boolean(window.appConfig && window.appConfig[CFG_KEY]); }

    function markDone() {
        try { localStorage.setItem(LS_KEY, '1'); } catch (e) {}
        try {
            if (window.appConfig && !window.appConfig[CFG_KEY]) {
                window.appConfig[CFG_KEY] = true;
                try { localStorage.setItem('ytm_config', JSON.stringify(window.appConfig)); } catch (e2) {}
                fetch('/api/config/save_single', { method: 'POST', body: JSON.stringify({ category: 'main', key: CFG_KEY, value: true }) }).catch(function() {});
            }
        } catch (e) {}
    }

    function stopLangTimers() {
        window._langTouchedByUser = true;      // «дребезг» включается только пока кнопку ни разу не трогали
        if (window._langRunawayTimer) { clearTimeout(window._langRunawayTimer); window._langRunawayTimer = null; }
        if (window._langBuzzInterval) { clearInterval(window._langBuzzInterval); window._langBuzzInterval = null; }
        var b = document.getElementById('mainLangToggleBtn');
        if (b) b.classList.remove('lang-buzz-active');
    }

    // Конечное состояние без анимаций
    function applyQuietly() {
        if (applied) return true;
        if (!document.getElementById('trackSearchInput') || !document.getElementById('btn-settingsModal')) return false;
        if (typeof window.dockLangBadgeIntoOpenSettingsV39 !== 'function') return false;
        // кнопку языка прячем сразу, а переезд кнопок обновления ждёт, пока обе появятся на странице (кнопка
        // видео-деки создаётся чуть позже остальных) — иначе на место языка вставала только одна; ждём до 4 с
        var lb = document.getElementById('mainLangToggleBtn');
        if (lb) lb.style.display = 'none';
        // старые функции при перерисовке шапки снова включали кнопку (display:inline-flex) — правило стиля сильнее
        if (!document.getElementById('jennyLangIntroDoneStyleV440')) {
            var st0 = document.createElement('style');
            st0.id = 'jennyLangIntroDoneStyleV440';
            // (в ui_styles.js есть правило «#searchRightSlotV235 #mainLangToggleBtn {display:inline-flex !important}» —
            // оно перебивает обычное скрытие, поэтому здесь правило с большим «весом»)
            st0.textContent = 'body.jenny-lang-intro-done-v440 #mainLangToggleBtn, body.jenny-lang-intro-done-v440 #searchRightSlotV235 #mainLangToggleBtn{display:none !important;}';
            (document.head || document.documentElement).appendChild(st0);
        }
        document.body.classList.add('jenny-lang-intro-done-v440');
        stopLangTimers();
        waitedTicks++;
        var haveA = Boolean(document.getElementById('tracksCount'));
        var haveB = Boolean(document.getElementById('btnRefreshDeckBV216'));
        if ((!haveA || !haveB) && waitedTicks < 40) return false;
        applied = true;
        stopLangTimers();
        if (!document.getElementById('jennyNoIntroAnimStyleV440')) {
            var st = document.createElement('style');
            st.id = 'jennyNoIntroAnimStyleV440';
            st.textContent = 'body.jenny-no-intro-anim-v440 #searchRightSlotV235 *, body.jenny-no-intro-anim-v440 .jenny-ref-btn-vacating-v235,' +
                'body.jenny-no-intro-anim-v440 .jenny-deck-row-expanded-v235, body.jenny-no-intro-anim-v440 .jenny-deck-row-expanded-v235 *,' +
                'body.jenny-no-intro-anim-v440 .lang-docked-appear, body.jenny-no-intro-anim-v440 #btn-settingsModal' +
                '{animation:none !important;transition:none !important;}' +
                'body.jenny-no-intro-anim-v440 .runaway-actor, body.jenny-no-intro-anim-v440 .crawler-actor{display:none !important;}';
            (document.head || document.documentElement).appendChild(st);
        }
        document.body.classList.add('jenny-no-intro-anim-v440');
        try {
            var btn = document.getElementById('mainLangToggleBtn');
            if (btn) btn.style.display = 'none';
            if (typeof window.relocateRefreshButtonsToSearchSlotAnimatedV235 === 'function') window.relocateRefreshButtonsToSearchSlotAnimatedV235();
            window._hasLangRunAway = true;
            window.dockLangBadgeIntoOpenSettingsV39();
        } catch (e) {}
        [0, 500, 1200].forEach(function(d) {
            setTimeout(function() {
                try {
                    var b2 = document.getElementById('mainLangToggleBtn');
                    if (b2) b2.style.display = 'none';
                    if (typeof window.recalcSearchWidthV427 === 'function') window.recalcSearchWidthV427('lang-intro-skip', 0);
                } catch (e) {}
            }, d);
        });
        setTimeout(function() { try { document.body.classList.remove('jenny-no-intro-anim-v440'); } catch (e) {} }, 2500);
        markDone();      // отметка могла быть только в одном из двух мест — выравниваем
        return true;
    }

    // Запоминаем, что кнопка встала в настройки (конец любой из двух анимаций)
    function wrapDock() {
        var prev = window.dockLangBadgeIntoOpenSettingsV39;
        if (typeof prev !== 'function' || prev._v440) return;
        var w = function() {
            var r = prev.apply(this, arguments);
            try { markDone(); } catch (e) {}
            return r;
        };
        try { Object.keys(prev).forEach(function(k) { w[k] = prev[k]; }); } catch (e) {}
        w._v440 = true;
        window.dockLangBadgeIntoOpenSettingsV39 = w;
    }
    wrapDock();

    if (localDone()) {
        // «дребезг» стартует через 0,3 с после загрузки — гасим его признаки сразу, до появления страницы
        window._langTouchedByUser = true;
        window._hasLangRunAway = true;
    }

    var tries = 0;
    var timer = setInterval(function() {
        tries++;
        wrapDock();
        if (applied || tries > 280) { clearInterval(timer); return; }          // 28 секунд
        if (window._hasLangRunAway && !localDone() && !configDone()) return;     // первый запуск, анимация уже идёт
        if (localDone() || configDone()) { applyQuietly(); return; }
        // после переустановки: файл настроек мог ещё не прочитаться — спрашиваем его сами, изредка
        if (tries === 10 || tries === 50 || tries === 120 || tries === 200 || tries === 270) {
            fetch('/api/config').then(function(r) { return r.json(); }).then(function(d) {
                if (d && d[CFG_KEY]) { if (window.appConfig) window.appConfig[CFG_KEY] = true; try { localStorage.setItem(LS_KEY, '1'); } catch (e) {} }
            }).catch(function() {});
        }
    }, 100);
})();
