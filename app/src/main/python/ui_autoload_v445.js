/* [JENNY-FILE-INFO] ui_autoload_v445.js
 * Что здесь: [FIX-AUTOLOAD-PINNED-V445] + [FIX-AUTOLOAD-OPENED-V447] При запуске программы сами возвращаются в фон
 *            те модули (торрент, OST, радио, SoundCloud, YouTube, Spaces), которые были открыты или лежали
 *            в фоне перед закрытием программы, — по одному, последние использованные первыми.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщения пользователя 17.12.2026): «хотелось бы возобновление неслужебных модулей — эквалайзер,
 *   настройки и подобное [не надо] … должно само загружаться, не … в 1 мс, а по очереди».
 *   Первая версия (V445) грузила все модули, прикреплённые в шапке. Уточнение пользователя в тот же день:
 *   «модули должны открываться не сразу все, а только те, которые были открыты и не смахнуты до закрытия или
 *   переустановки; и если сделаешь очерёдность — последние использованные вверху и первыми запускаются».
 * Как работает ([FIX-AUTOLOAD-OPENED-V447]):
 *   - пока программа работает, раз в 2 секунды сверяется список окон нижней панели (jennyNavListOpenWindowsV423):
 *     какие модули открыты или лежат в фоне. Модуль, который сейчас на экране, считается «использованным
 *     только что» и встаёт в начало списка. Убирается модуль из списка только когда его смахнули в списке
 *     окон (событие jenny-nav-window-closed-v447 из ui_navbar_v423.js);
 *   - список хранится в двух местах: в памяти страницы (localStorage jenny_open_modules_v447) и в файле
 *     настроек на общем диске (Music/jenny_dsp_preset.json, поле openModulesV447) — файл не стирается при
 *     удалении программы, поэтому список переживает переустановку;
 *   - при запуске (через 4 секунды; после переустановки — когда пройден стартовый гид) модули из списка
 *     открываются штатным входом (triggerSourceActionV91 — тем же, что и кнопка в шапке), каждому даётся
 *     1,5 секунды на загрузку, затем он уходит в фон (jennyNavSendToBackgroundV445 из ui_navbar_v423.js).
 *     Порядок — от последнего использованного: он запускается первым и стоит в списке окон первым;
 *   - пока модуль загружается, его окно невидимо и не ловит нажатия — на экране ничего не мелькает;
 *   - если человек в это время сам открыл какое-то окно, очередь ждёт, пока экран освободится (до минуты),
 *     и ничего у него не прячет; модуль, который уже открыт или уже в фоне, пропускается;
 *   - служебные окна (настройки, эквалайзер, темы и т. п.) не запоминаются и не возвращаются.
 * Выключатель: галочка в настройках; хранится в localStorage jenny_autoload_pinned_v445 ('1'/'0'), по
 *   умолчанию включено (это просьба пользователя). При выключенной галочке список всё равно ведётся.
 * Проверено на стенде (headless Chromium, сервер-заглушка): запоминание, порядок, смахивание, возврат после
 *   перезапуска и после «переустановки» (пустая память страницы + список из файла настроек).
 * НЕ проверено: что именно каждый модуль успевает загрузить из сети на телефоне и сколько это занимает памяти.
 */
;(function() {
    if (window._jennyAutoloadV445Installed) return;
    window._jennyAutoloadV445Installed = true;

    var KEY = 'jenny_autoload_pinned_v445';
    var LIST_KEY = 'jenny_open_modules_v447', CFG_KEY = 'openModulesV447', TRACK_MS = 2000, GUIDE_WAIT_MS = 300000;
    var START_DELAY_MS = 4000, LOAD_MS = 1500, GAP_MS = 700, APPEAR_MS = 5000, BUSY_WAIT_MS = 60000;
    // какое окно открывает каждый модуль (нужно, чтобы спрятать его на время загрузки и узнать его в списке окон)
    var WINDOWS = {
        torrent: ['jennyTorrentModalV91'],
        ost: ['jennyKhinsiderModalV88'],
        archive: ['jennyKhinsiderModalV88'],
        radio: ['jennyFlacRadioModalV91'],
        soundcloud: ['jennySoundCloudModalV93'],
        youtube: ['jennyYoutubeStudioModalV230', 'jennyYoutubeModalV230'],
        spaces: ['jennySpacesStudioModalV264']
    };
    var STYLE_ID = 'jennyAutoloadStyleV445';
    var report = { state: 'idle', done: [], skipped: [] };
    window._jennyAutoloadReportV445 = function() { return report; };     // для проверки в отладчике

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function isOn() { try { return localStorage.getItem(KEY) !== '0'; } catch (e) { return true; } }
    function sleep(ms) { return new Promise(function(r) { setTimeout(r, ms); }); }
    function visible(el) {
        if (!el || !el.isConnected) return false;
        var cs = window.getComputedStyle(el);
        return cs.display !== 'none' && cs.visibility !== 'hidden';
    }
    function navState() {
        try { if (typeof window.jennyNavListOpenWindowsV423 === 'function') return window.jennyNavListOpenWindowsV423(); } catch (e) {}
        return { open: [], hidden: [] };
    }
    function setCloak(ids) {
        var st = document.getElementById(STYLE_ID);
        if (!ids || !ids.length) { if (st) st.textContent = ''; return; }
        if (!st) { st = document.createElement('style'); st.id = STYLE_ID; document.head.appendChild(st); }
        st.textContent = ids.map(function(id) { return '#' + id; }).join(',') + '{filter:opacity(0) !important;pointer-events:none !important;}';
    }
    async function waitScreenFree() {
        var t0 = performance.now();
        while (performance.now() - t0 < BUSY_WAIT_MS) {
            if (!navState().open.length) return true;
            await sleep(1000);
        }
        return false;
    }
    // ---- [FIX-AUTOLOAD-OPENED-V447] список «что было открыто», от последнего использованного ----
    var mru = [];              // srcId, первый — использован последним
    var tracking = false;
    function cleanList(arr) {
        var out = [];
        (Array.isArray(arr) ? arr : []).forEach(function(id) { if (WINDOWS[id] && out.indexOf(id) === -1) out.push(id); });
        return out;
    }
    function readLocalList() { try { var r = localStorage.getItem(LIST_KEY); return r === null ? null : cleanList(JSON.parse(r)); } catch (e) { return null; } }
    function readConfigList() { return (window.appConfig && Array.isArray(window.appConfig[CFG_KEY])) ? cleanList(window.appConfig[CFG_KEY]) : null; }
    function saveList() {
        try { localStorage.setItem(LIST_KEY, JSON.stringify(mru)); } catch (e) {}
        try {
            if (window.appConfig) {
                window.appConfig[CFG_KEY] = mru.slice();
                try { localStorage.setItem('ytm_config', JSON.stringify(window.appConfig)); } catch (e2) {}
            }
            fetch('/api/config/save_single', { method: 'POST', body: JSON.stringify({ category: 'main', key: CFG_KEY, value: mru.slice() }) }).catch(function() {});
        } catch (e) {}
    }
    function srcOfWindow(winId) {
        for (var id in WINDOWS) { if (WINDOWS[id].indexOf(winId) !== -1 && id !== 'archive') return id; }
        return null;
    }
    function trackTick() {
        if (!tracking) return;
        try {
            var ns = navState(), onScreen = [], present = [];
            (ns.open || []).forEach(function(w) { var s1 = srcOfWindow(w); if (s1) { if (onScreen.indexOf(s1) === -1) onScreen.push(s1); if (present.indexOf(s1) === -1) present.push(s1); } });
            (ns.hidden || []).forEach(function(w) { var s2 = srcOfWindow(w); if (s2 && present.indexOf(s2) === -1) present.push(s2); });
            var next = onScreen.slice();                                   // то, что на экране, — использовано только что
            // Модуль остаётся в списке, даже если его сейчас нет ни на экране, ни в фоне: когда поверх одного модуля
            // открывают другой, плеер просто прячет первый, и из списка окон он пропадает, хотя его никто не закрывал.
            // Вычёркивается модуль только по явному закрытию — см. обработчик события ниже.
            mru.forEach(function(id) { if (next.indexOf(id) === -1) next.push(id); });
            present.forEach(function(id) { if (next.indexOf(id) === -1) next.push(id); });
            if (JSON.stringify(next) !== JSON.stringify(mru)) { mru = next; saveList(); }
        } catch (e) {}
    }
    setInterval(trackTick, TRACK_MS);
    // явное закрытие окна (смахивание строки в списке окон нижней панели) — модуль больше не возвращаем
    window.addEventListener('jenny-nav-window-closed-v447', function(ev) {
        try {
            var src = srcOfWindow(ev && ev.detail && ev.detail.id);
            if (!src || !tracking) return;
            var i = mru.indexOf(src);
            if (i !== -1) { mru.splice(i, 1); saveList(); }
        } catch (e) {}
    });
    window._jennyOpenModulesV447 = function() { return { list: mru.slice(), tracking: tracking }; };     // для проверки в отладчике

    async function loadOne(srcId) {
        var ids = WINDOWS[srcId];
        if (!ids) { report.skipped.push(srcId + ': неизвестный модуль'); return; }
        var ns = navState();
        var already = ids.some(function(id) { return ns.open.indexOf(id) !== -1 || ns.hidden.indexOf(id) !== -1; });
        if (already) { report.skipped.push(srcId + ': уже открыт или в фоне'); return; }
        if (!(await waitScreenFree())) { report.skipped.push(srcId + ': экран занят'); return; }
        if (!isOn()) return;

        setCloak(ids);
        var win = null;
        try {
            window.triggerSourceActionV91(srcId, null);
            var t0 = performance.now();
            while (performance.now() - t0 < APPEAR_MS && !win) {
                await sleep(120);
                for (var i = 0; i < ids.length; i++) {
                    var el = document.getElementById(ids[i]);
                    if (visible(el)) { win = el; break; }
                }
            }
            if (!win) { report.skipped.push(srcId + ': окно не появилось'); return; }
            await sleep(LOAD_MS);
            if (visible(win)) {
                if (typeof window.jennyNavSendToBackgroundV445 === 'function') window.jennyNavSendToBackgroundV445(win);
                if (visible(win)) win.style.setProperty('display', 'none', 'important');
            }
            report.done.push(srcId);
        } catch (e) {
            report.skipped.push(srcId + ': ошибка ' + (e && e.message));
        } finally {
            await sleep(120);
            setCloak(null);
        }
    }
    async function run() {
        if (report.state !== 'idle') return;
        try {
            // после переустановки сначала идёт стартовый гид — ждём, пока его пройдут (до 5 минут)
            var tg = performance.now();
            while (localStorage.getItem('jenny_onboarding_done_v165') !== '1') {
                report.state = 'first-run';
                if (performance.now() - tg > GUIDE_WAIT_MS) { tracking = true; return; }
                await sleep(2000);
            }
        } catch (e) {}
        var list = readLocalList();
        if (list === null) list = readConfigList() || [];        // память страницы пуста (переустановка) — берём из файла настроек
        mru = list.slice();
        if (!isOn()) { report.state = 'off'; tracking = true; return; }
        if (typeof window.triggerSourceActionV91 !== 'function') { report.state = 'no-api'; tracking = true; return; }
        report.state = 'running';
        for (var i = 0; i < list.length; i++) {
            await loadOne(list[i]);
            if (!isOn()) break;
            await sleep(GAP_MS);
        }
        setCloak(null);
        report.state = 'done';
        tracking = true;
        if (report.done.length && typeof window.showToast === 'function') {
            window.showToast(tr('📌 Возвращено в фон модулей: ' + report.done.length + ' — они в списке окон (квадрат внизу)',
                                '📌 Modules restored in background: ' + report.done.length));
        }
    }
    setTimeout(function() { run().catch(function() { setCloak(null); report.state = 'error'; tracking = true; }); }, START_DELAY_MS);

    // галочка в настройках
    window.onToggleAutoloadPinnedV445 = function(checked, ev) {
        try { localStorage.setItem(KEY, checked ? '1' : '0'); } catch (e) {}
        if (typeof window.showToast === 'function') {
            window.showToast(checked
                ? tr('📌 При следующем запуске модули, открытые перед закрытием, вернутся в фон сами, по очереди', '📌 Modules open at exit will come back at next start')
                : tr('📌 Возврат открытых модулей при запуске выключен', '📌 Restoring modules at start is off'), ev);
        }
    };
    function ensureRow() {
        var cb = document.getElementById('cfg_autoloadPinnedV445');
        if (cb) { if (cb.checked !== isOn()) cb.checked = isOn(); return true; }
        var anchor = document.getElementById('row_rememberPosV443') || document.getElementById('row_preferWebApiV431')
            || document.getElementById('row_showYtSlotBtnV427') || document.getElementById('row_enableSpacesPluginV264')
            || document.getElementById('row_autoResumeDownloadsV264');
        if (!anchor || !anchor.parentElement) return false;
        var row = document.createElement('div');
        row.className = 'setting-row';
        row.id = 'row_autoloadPinnedV445';
        row.style.cssText = 'border:none; padding-bottom:10px; background:var(--bg-setting-box); padding:10px; border-radius:6px; margin-bottom:15px; border-left:3px solid #58a6ff;';
        row.innerHTML = '<label class="toggle-label" style="color:#e6edf3; font-weight:bold;">' +
            '<input type="checkbox" id="cfg_autoloadPinnedV445" onchange="if(window.onToggleAutoloadPinnedV445) window.onToggleAutoloadPinnedV445(this.checked, event)"> ' +
            tr('📌 При запуске возвращать в фон модули, которые были открыты перед закрытием (по одному, последние использованные — первыми)',
               '📌 At start, restore the modules that were open at exit (one by one, most recent first)') + '</label>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        row.querySelector('input').checked = isOn();
        return true;
    }
    try { ensureRow(); } catch (e) {}
    [1100, 2900, 6000, 13500].forEach(function(ms) { setTimeout(function() { try { ensureRow(); } catch (e) {} }, ms); });
})();
