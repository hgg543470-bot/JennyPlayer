/* [JENNY-FILE-INFO] ui_autoload_v445.js
 * Что здесь: [FIX-AUTOLOAD-PINNED-V445] При запуске программы модули, прикреплённые в шапке (торрент, OST,
 *            радио, SoundCloud, YouTube, Spaces…), сами загружаются в фон — по одному, по очереди.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщение пользователя 17.12.2026): «хотелось бы возобновление неслужебных модулей — эквалайзер,
 *   настройки и подобное [не надо], а вот при закрытии приложения всё, что прикреплено в шапке, должно само
 *   загружаться, не … в 1 мс, а по очереди».
 * Как работает:
 *   - через 4 секунды после запуска берётся список прикреплённых в шапке модулей (getPinnedSourcesV91);
 *   - каждый открывается штатным входом (triggerSourceActionV91 — тем же, что и кнопка в шапке), ему даётся
 *     1,5 секунды на загрузку, затем он отправляется в фон (jennyNavSendToBackgroundV445 из ui_navbar_v423.js)
 *     и остаётся в списке открытых окон нижней панели; потом пауза и следующий;
 *   - пока модуль загружается, его окно невидимо и не ловит нажатия — на экране ничего не мелькает;
 *   - если человек в это время сам открыл какое-то окно, очередь ждёт, пока экран освободится (до минуты),
 *     и ничего у него не прячет; модуль, который уже открыт или уже в фоне, пропускается;
 *   - служебные окна (настройки, эквалайзер, темы и т. п.) не затрагиваются — их в списке шапки и нет;
 *   - пока не пройден стартовый гид (первый запуск), автозагрузка не идёт.
 * Выключатель: галочка в настройках; хранится в localStorage jenny_autoload_pinned_v445 ('1'/'0'), по
 *   умолчанию включено (это просьба пользователя).
 * Проверено на стенде (headless Chromium, сервер-заглушка): очередь, порядок, «в фон», ожидание чужого окна.
 * НЕ проверено: что именно каждый модуль успевает загрузить из сети на телефоне и сколько это занимает памяти.
 */
;(function() {
    if (window._jennyAutoloadV445Installed) return;
    window._jennyAutoloadV445Installed = true;

    var KEY = 'jenny_autoload_pinned_v445';
    var START_DELAY_MS = 4000, LOAD_MS = 1500, GAP_MS = 700, APPEAR_MS = 5000, BUSY_WAIT_MS = 60000;
    // какое окно открывает каждый прикреплённый модуль (нужно, чтобы спрятать его на время загрузки)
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
        if (!isOn()) { report.state = 'off'; return; }
        try { if (localStorage.getItem('jenny_onboarding_done_v165') !== '1') { report.state = 'first-run'; return; } } catch (e) {}
        if (typeof window.triggerSourceActionV91 !== 'function' || typeof window.getPinnedSourcesV91 !== 'function') { report.state = 'no-api'; return; }
        report.state = 'running';
        var pins = [];
        try { pins = (window.getPinnedSourcesV91() || []).slice(); } catch (e) {}
        var seenWin = {};
        for (var i = 0; i < pins.length; i++) {
            var id = pins[i], key = (WINDOWS[id] || [id])[0];
            if (seenWin[key]) continue;      // «OST» и «архив» — одно и то же окно
            seenWin[key] = true;
            await loadOne(id);
            if (!isOn()) break;
            await sleep(GAP_MS);
        }
        setCloak(null);
        report.state = 'done';
        if (report.done.length && typeof window.showToast === 'function') {
            window.showToast(tr('📌 Прикреплённые модули загружены в фон: ' + report.done.length + ' — они в списке окон (квадрат внизу)',
                                '📌 Pinned modules loaded in background: ' + report.done.length));
        }
    }
    setTimeout(function() { run().catch(function() { setCloak(null); report.state = 'error'; }); }, START_DELAY_MS);

    // галочка в настройках
    window.onToggleAutoloadPinnedV445 = function(checked, ev) {
        try { localStorage.setItem(KEY, checked ? '1' : '0'); } catch (e) {}
        if (typeof window.showToast === 'function') {
            window.showToast(checked
                ? tr('📌 При следующем запуске прикреплённые в шапке модули загрузятся сами, по очереди', '📌 Pinned modules will load at next start')
                : tr('📌 Автозагрузка прикреплённых модулей выключена', '📌 Pinned modules autoload is off'), ev);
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
            tr('📌 При запуске загружать в фон модули, прикреплённые в шапке (по одному, по очереди)',
               '📌 At start, load header-pinned modules into the background (one by one)') + '</label>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        row.querySelector('input').checked = isOn();
        return true;
    }
    try { ensureRow(); } catch (e) {}
    [1100, 2900, 6000, 13500].forEach(function(ms) { setTimeout(function() { try { ensureRow(); } catch (e) {} }, ms); });
})();
