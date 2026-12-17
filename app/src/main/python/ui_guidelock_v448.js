/* [JENNY-FILE-INFO] ui_guidelock_v448.js
 * Что здесь: [FIX-GUIDE-LOCK-V448] Пока не пройден стартовый гид и не выданы три обязательных разрешения
 *            (файлы, уведомления, работа в фоне), из гида нельзя уйти ни кнопкой «Начать», ни кнопками нижней
 *            панели «домой / назад / список».
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщение пользователя 17.12.2026): «если нажать на домик и, наверное, на назад — начальная страница
 *   выдаёт пустой плеер. … может так и не понять, почему нет песен. Надо сделать так, что пока не прощёлкаешь
 *   гид и не поставишь хотя бы доступ к файлам, фону, уведомлениям — не пускало никуда. Можешь добавить
 *   уведомление так же вверху: дай права, без них плеер работать не будет».
 *   Гид — обычное окно, поэтому нижняя панель (ui_navbar_v423.js) прятала его как любое другое, и человек
 *   оказывался в плеере без доступа к файлам: список пуст, а почему — непонятно. Кнопка «Начать» тоже
 *   закрывала гид, не глядя на разрешения.
 * Как теперь:
 *   «Замок» действует, пока гид не пройден ИЛИ не хватает хотя бы одного из трёх разрешений. Под замком:
 *   - «домой», «назад» и «список» нижней панели гид не прячут; вверху появляется подсказка, чего не хватает;
 *     если гид оказался спрятан (например, старой сборкой) — он открывается заново;
 *   - «Начать» не закрывает гид, а открывает страницу с первым невыданным разрешением и показывает подсказку.
 *   Разрешение «поверх других окон» (шаг 3) и автозапуск Xiaomi (шаг 5) обязательными НЕ считаются.
 *   Когда всё выдано и гид пройден, замка нет: гид, открытый из справки, закрывается как обычное окно.
 *   В браузерном режиме (нет моста Android) разрешения считаются выданными, как и в самом гиде.
 *   Старые функции не правились: обёрнуты window.jennyNavV423 и window.finishOnboardingV165.
 * Проверено на стенде (headless Chromium с подставным мостом Android): замок на всех трёх кнопках, «Начать»,
 *   снятие замка после выдачи разрешений. НЕ проверено: на телефоне с настоящими окнами разрешений.
 */
;(function() {
    if (window._jennyGuideLockV448Installed) return;
    window._jennyGuideLockV448Installed = true;

    var MODAL_ID = 'jennyOnboardingModalV165', DONE_KEY = 'jenny_onboarding_done_v165';
    var lastHintTs = 0;

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function guideDone() { try { return localStorage.getItem(DONE_KEY) === '1'; } catch (e) { return true; } }
    function guideShown() {
        var m = document.getElementById(MODAL_ID);
        return Boolean(m && m.isConnected && window.getComputedStyle(m).display !== 'none');
    }
    // чего не хватает: [{ what, page }] — page = страница гида, где это выдаётся
    function missing() {
        var out = [], br = window.AndroidBridge;
        if (!br) return out;
        var st = {};
        try { st = (typeof window.checkPermStatusV165 === 'function') ? (window.checkPermStatusV165() || {}) : {}; } catch (e) {}
        if (st.storageOk === false) out.push({ what: tr('доступ к файлам', 'file access'), page: 0 });
        if (st.notifOk === false) out.push({ what: tr('уведомления', 'notifications'), page: 1 });
        var bgOk = true;
        try {
            if (typeof br.isIgnoringBatteryOptimizations === 'function') bgOk = Boolean(br.isIgnoringBatteryOptimizations());
            else if (window._bgUnrestrictedGrantedV212 === false) bgOk = false;
        } catch (e) {}
        if (!bgOk) out.push({ what: tr('работа в фоне', 'background work'), page: 1 });
        return out;
    }
    function locked() { return !guideDone() || missing().length > 0; }
    window._jennyGuideLockStateV448 = function() { return { done: guideDone(), shown: guideShown(), missing: missing().map(function(m) { return m.what; }), locked: locked() }; };

    function hint(miss) {
        var now = Date.now();
        if (now - lastHintTs < 1200) return;
        lastHintTs = now;
        var text = miss.length
            ? tr('🔐 Сначала выдай разрешения: ' + miss.map(function(m) { return m.what; }).join(', ') + '. Без них плеер не увидит музыку и не сможет играть в фоне — он просто не будет работать.',
                 '🔐 Grant the permissions first: ' + miss.map(function(m) { return m.what; }).join(', ') + '. Without them the player cannot work.')
            : tr('🔐 Сначала пролистай гид до конца и нажми «Начать» — без этого плеер не откроется.',
                 '🔐 Go through the guide and press “Start” first.');
        if (typeof window.showToast === 'function') window.showToast(text);
    }
    function showGuide(page) {
        try {
            if (typeof window.openOnboardingGuideV165 === 'function') {
                if (!guideShown()) window.openOnboardingGuideV165(page || 0);
                else if (page !== undefined && typeof window.renderOnboardingPageV165 === 'function') window.renderOnboardingPageV165(page);
            }
        } catch (e) {}
    }

    // 1) нижняя панель: домой / назад / список
    var prevNav = window.jennyNavV423;
    if (typeof prevNav === 'function') {
        window.jennyNavV423 = function(cmd) {
            try {
                if (locked() && (guideShown() || !guideDone())) {
                    var miss = missing();
                    showGuide(guideShown() ? undefined : (miss.length ? miss[0].page : 0));
                    hint(miss);
                    return;
                }
            } catch (e) {}
            return prevNav.apply(this, arguments);
        };
        try { Object.keys(prevNav).forEach(function(k) { window.jennyNavV423[k] = prevNav[k]; }); } catch (e) {}
    }

    // 2) кнопка «Начать»
    var prevFinish = window.finishOnboardingV165;
    if (typeof prevFinish === 'function') {
        window.finishOnboardingV165 = function() {
            try {
                var miss = missing();
                if (miss.length) {
                    try { navigator.vibrate(40); } catch (eV) {}
                    showGuide(miss[0].page);
                    hint(miss);
                    return;
                }
            } catch (e) {}
            return prevFinish.apply(this, arguments);
        };
        try { Object.keys(prevFinish).forEach(function(k) { window.finishOnboardingV165[k] = prevFinish[k]; }); } catch (e) {}
    }
})();

/* ================= [FIX-GUIDE-NOT-RESTORED-V449] отметка «гид пройден» не переживает удаление программы =================
 * Просьба пользователя (17.12.2026): «давай сделаем, чтобы его прохождение не сохранялось при удалении».
 * Причина: плеер держит копию всей памяти страницы (localStorage) в файле на общем диске
 *   (jenny_user_data_v218.json; collectAllLocalStorageSnapshotV264 → /api/user_data/sync) и после переустановки
 *   возвращает её целиком (loadPersistentUserDataV218). Вместе со всем остальным возвращалась и отметка
 *   jenny_onboarding_done_v165 — гид считался пройденным, хотя разрешения у заново поставленной программы
 *   ещё не выданы: человек попадал в пустой плеер.
 * Как теперь:
 *   - отметка больше не попадает в копию (вычёркивается из снимка перед отправкой);
 *   - если в файле осталась старая копия с отметкой, после возврата данных отметка стирается — но только
 *     когда в этой установке её не было при запуске и кнопку «Начать» в этом сеансе не нажимали.
 *   Остальные данные (настройки, избранное, плейлисты и т. д.) возвращаются как раньше. Обе старые функции
 *   не правились — обёрнуты. */
;(function() {
    if (window._jennyGuideNotRestoredV449Installed) return;
    window._jennyGuideNotRestoredV449Installed = true;

    var DONE_KEY = 'jenny_onboarding_done_v165';
    var hadAtLoad = false, finishedNow = false;
    try { hadAtLoad = localStorage.getItem(DONE_KEY) === '1'; } catch (e) {}

    var prevFinish = window.finishOnboardingV165;
    if (typeof prevFinish === 'function') {
        window.finishOnboardingV165 = function() {
            var r = prevFinish.apply(this, arguments);
            try { if (localStorage.getItem(DONE_KEY) === '1') finishedNow = true; } catch (e) {}
            return r;
        };
        try { Object.keys(prevFinish).forEach(function(k) { window.finishOnboardingV165[k] = prevFinish[k]; }); } catch (e) {}
    }

    var prevSnap = window.collectAllLocalStorageSnapshotV264;
    if (typeof prevSnap === 'function') {
        window.collectAllLocalStorageSnapshotV264 = function() {
            var map = prevSnap.apply(this, arguments);
            try { if (map && typeof map === 'object') delete map[DONE_KEY]; } catch (e) {}
            return map;
        };
    }

    function dropRestoredMark() {
        try {
            if (hadAtLoad || finishedNow) return;
            if (localStorage.getItem(DONE_KEY) !== '1') return;
            localStorage.removeItem(DONE_KEY);
            // гид мог не открыться сам, если отметка вернулась раньше его проверки при запуске
            var m = document.getElementById('jennyOnboardingModalV165');
            var shown = Boolean(m && window.getComputedStyle(m).display !== 'none');
            if (!shown && typeof window.openOnboardingGuideV165 === 'function') window.openOnboardingGuideV165(0);
        } catch (e) {}
    }
    var prevLoad = window.loadPersistentUserDataV218;
    if (typeof prevLoad === 'function') {
        window.loadPersistentUserDataV218 = async function() {
            try { return await prevLoad.apply(this, arguments); }
            finally { dropRestoredMark(); }
        };
    }
})();
/* ================= END [FIX-GUIDE-NOT-RESTORED-V449] ================= */
