/* ================= [FIX-PERM-SHEET-V1] Стартовый гид: все разрешения на одной странице =================
 * Просьба пользователя (19.12.2026):
 *   - все запросы разрешений — на одной странице, столбиком: выданное — зелёное, текущее — синее
 *     (рамка моргает три раза, когда «курсор» на него переезжает), остальные — серые;
 *   - текст наверху — подсказка именно к текущему разрешению; выдал — подсказка меняется на следующую;
 *   - зеленеет только по НАСТОЯЩЕЙ проверке приложением (AndroidBridge.has…), а не потому, что открыли
 *     окно настроек и вернулись назад;
 *   - обязательные (файлы, уведомления, работа в фоне — те же, что требует [FIX-GUIDE-LOCK-V448]) идут
 *     первыми; пока они не выданы, бледная серая кнопка «Продолжить» не пускает дальше; после — зеленеет;
 *     если остались необязательные, первое нажатие только меняет подсказку на «рекомендуем выдать все…»,
 *     второе — пускает дальше;
 *   - над всем этим — кнопка «выдать всё через Shizuku» (Shizuku уже встроен — «Ловля блох»);
 *     сервер: permgrant_routes.py.
 * Как устроено: гид теперь из двух страниц — 0 = эта страница разрешений, 1 = прежняя страница
 *   «Карта главного окна» (её рисует старый код, страница 3 V165). Старые страницы 1–3 и 5 (по отдельному
 *   разрешению, автозапуск) остаются в коде, но гид на них больше не переходит. Старые функции не правились —
 *   renderOnboardingPageV165 обёрнута последней.
 * Модуль — в конце JENNY_BUNDLE_PLAYER (player.py). */
;(function() {
    if (window._jennyPermSheetV1Installed) return;
    window._jennyPermSheetV1Installed = true;

    var MODAL_ID = 'jennyOnboardingModalV165';
    var BLINK_MS = 1650; // три моргания по 0.55 с

    function br() { return window.AndroidBridge || null; }
    function toast(t) { try { if (typeof window.showToast === 'function') window.showToast(t); } catch (e) {} }
    function vib(ms) { try { navigator.vibrate(ms); } catch (e) {} }
    function isXiaomi() {
        try { var b = br(); var m = (b && typeof b.getDeviceMakerV444 === 'function') ? String(b.getDeviceMakerV444() || '') : ''; return /xiaomi|redmi|poco/.test(m); } catch (e) { return false; }
    }

    // ---------- список разрешений ----------
    var ITEMS = [
        { id: 'storage', req: true, icon: '📁', title: 'Доступ к файлам',
          hint: 'Чтобы плеер видел твою музыку и видео в памяти телефона и мог сохранять скачанное и экспорт. Нажми «Выдать», включи переключатель у Jenny Player и вернись назад.',
          check: function(b) { return typeof b.hasStoragePermission === 'function' ? Boolean(b.hasStoragePermission()) : true; },
          ask: function(b) { if (typeof b.requestStoragePermission === 'function') b.requestStoragePermission(); } },
        { id: 'notif', req: true, icon: '🔔', title: 'Уведомления',
          hint: 'Рекламы и рассылок в плеере нет. Это пульт в шторке и на экране блокировки: пока он висит, Android не выключает звук и закачки в фоне. Нажми «Выдать» и «Разрешить».',
          check: function(b) { return typeof b.hasNotificationPermission === 'function' ? Boolean(b.hasNotificationPermission()) : true; },
          ask: function(b) { if (typeof b.requestNotificationPermission === 'function') b.requestNotificationPermission(); } },
        { id: 'battery', req: true, icon: '🔋', title: 'Работа в фоне без ограничений',
          hint: 'Чтобы система не останавливала музыку, радио и закачки, когда экран погашен и телефон в кармане. Нажми «Выдать», в окне — «Разрешить».',
          check: function(b) { return typeof b.isIgnoringBatteryOptimizations === 'function' ? Boolean(b.isIgnoringBatteryOptimizations()) : true; },
          ask: function(b) { if (typeof b.requestIgnoreBatteryOptimizations === 'function') b.requestIgnoreBatteryOptimizations(); } },
        { id: 'overlay', req: false, icon: '🪟', title: 'Поверх других окон',
          hint: 'Для плавающего видео-окна: оно продолжает играть поверх мессенджера или браузера. Нажми «Выдать», включи переключатель и вернись назад.',
          check: function(b) { return typeof b.canDrawOverlays === 'function' ? Boolean(b.canDrawOverlays()) : true; },
          ask: function(b) { if (typeof b.requestOverlayPermission === 'function') b.requestOverlayPermission(); } },
        { id: 'autostart', req: false, icon: '🔁', title: 'Автозапуск', onlyXiaomi: true,
          hint: 'Только для Xiaomi / POCO / Redmi: без него оболочка целиком останавливает плеер, когда его смахивают из недавних, и уведомление пропадает. В списке найди Jenny Player и включи переключатель.',
          check: function(b) { return autostartState(b) === 'allow'; },
          ask: function(b) { if (typeof b.openAutostartSettingsV444 === 'function') b.openAutostartSettingsV444(); } }
    ];

    // автозапуск: сначала само приложение (Java), если оно не может прочитать отметку — Shizuku через сервер
    var autoSrv = { state: 'unknown', ts: 0, busy: false };
    function autostartState(b) {
        var s = 'unknown';
        try { if (typeof b.getAutostartStateV1 === 'function') s = String(b.getAutostartStateV1() || 'unknown'); } catch (e) {}
        if (s !== 'unknown') return s;
        if (!autoSrv.busy && Date.now() - autoSrv.ts > 1500) {
            autoSrv.busy = true;
            fetch('/api/perm/autostart_state').then(function(r) { return r.json(); }).then(function(d) {
                autoSrv.state = (d && d.state) || 'unknown';
            }).catch(function() {}).then(function() { autoSrv.busy = false; autoSrv.ts = Date.now(); });
        }
        return autoSrv.state;
    }
    function autostartUnknown() {
        var b = br(); if (!b) return false;
        var s = 'unknown';
        try { if (typeof b.getAutostartStateV1 === 'function') s = String(b.getAutostartStateV1() || 'unknown'); } catch (e) {}
        return s === 'unknown' && autoSrv.state === 'unknown';
    }

    function items() { var x = isXiaomi(); return ITEMS.filter(function(it) { return !it.onlyXiaomi || x; }); }
    function grantedMap() {
        var b = br(), out = {};
        items().forEach(function(it) {
            if (!b) { out[it.id] = true; return; }
            try { out[it.id] = Boolean(it.check(b)); } catch (e) { out[it.id] = false; }
        });
        return out;
    }

    // ---------- состояние страницы ----------
    var S = { cur: null, blinkId: null, blinkTs: 0, warned: false, waiting: {}, failed: {}, lastSig: '', shz: null, shzBusy: false, shzMsg: '' };
    function requiredLeft(g) { return items().filter(function(it) { return it.req && !g[it.id]; }); }
    function anyLeft(g) { return items().filter(function(it) { return !g[it.id]; }); }
    function moveCursor(g, prefer) {
        var left = anyLeft(g);
        var next = (prefer && !g[prefer]) ? prefer : (left.length ? left[0].id : null);
        if (next !== S.cur) { S.cur = next; if (next) { S.blinkId = next; S.blinkTs = Date.now(); } }
    }

    function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
    function css() {
        if (document.getElementById('jennyPermSheetCssV1')) return;
        var st = document.createElement('style');
        st.id = 'jennyPermSheetCssV1';
        st.textContent =
            '@keyframes jpsBlinkV1{0%,100%{box-shadow:0 0 0 0 rgba(88,166,255,0);border-color:#58a6ff}50%{box-shadow:0 0 0 3px rgba(88,166,255,0.55),0 0 18px rgba(88,166,255,0.55);border-color:#a5d6ff}}' +
            '.jps-row{display:flex;align-items:center;gap:10px;padding:11px 12px;border-radius:11px;border:1px solid #30363d;background:#11161f;color:#6e7681;transition:background .25s,border-color .25s,color .25s;cursor:pointer;-webkit-tap-highlight-color:transparent}' +
            '.jps-row .jps-ic{font-size:19px;width:26px;text-align:center;flex-shrink:0;filter:grayscale(1);opacity:.55}' +
            '.jps-row .jps-t{font-size:13.5px;font-weight:800;line-height:1.25}' +
            '.jps-row .jps-s{font-size:11px;font-weight:700;margin-top:2px;opacity:.9}' +
            '.jps-row .jps-st{margin-left:auto;flex-shrink:0;font-size:11.5px;font-weight:900;padding:5px 10px;border-radius:20px;border:1px solid #30363d;color:#6e7681;white-space:nowrap}' +
            '.jps-row.jps-cur{border-color:#58a6ff;background:linear-gradient(135deg,rgba(31,111,235,0.22),rgba(31,111,235,0.06));color:#e6edf3}' +
            '.jps-row.jps-cur .jps-ic{filter:none;opacity:1}' +
            '.jps-row.jps-cur .jps-st{background:linear-gradient(135deg,#1f6feb,#388bfd);border-color:#58a6ff;color:#fff}' +
            '.jps-row.jps-blink{animation:jpsBlinkV1 .55s ease-in-out 3}' +
            '.jps-row.jps-ok{border-color:rgba(63,185,80,0.65);background:rgba(63,185,80,0.12);color:#3fb950}' +
            '.jps-row.jps-ok .jps-ic{filter:none;opacity:1}' +
            '.jps-row.jps-ok .jps-st{border-color:#3fb950;color:#3fb950;background:rgba(63,185,80,0.14)}' +
            '.jps-grp{font-size:10.5px;font-weight:900;letter-spacing:1.2px;color:#8b949e;text-transform:uppercase;margin:4px 2px -2px}';
        document.head.appendChild(st);
    }

    function hintHtml(g) {
        var req = requiredLeft(g), left = anyLeft(g);
        var title, text, color = '#58a6ff';
        if (!left.length) {
            title = '✅ Все разрешения выданы и проверены';
            text = 'Приложение само проверило каждое. Жми «Продолжить».';
            color = '#3fb950';
        } else if (!req.length && S.warned) {
            title = '✅ Обязательные разрешения выданы';
            text = 'Рекомендуем выдать и остальные — так у тебя будет больше возможностей. Если не хочешь — нажми «Продолжить» ещё раз.';
            color = '#3fb950';
        } else {
            var it = items().filter(function(x) { return x.id === S.cur; })[0] || left[0];
            title = it.icon + ' ' + it.title + (it.req ? '' : ' · по желанию');
            text = it.hint;
            if (S.failed[it.id]) text = '❌ Android пока не подтвердил это разрешение. ' + text;
        }
        return '<div id="jpsHintV1" style="background:linear-gradient(135deg,' + (color === '#3fb950' ? 'rgba(63,185,80,0.14),rgba(35,134,54,0.04)' : 'rgba(88,166,255,0.14),rgba(31,111,235,0.04)') + ');border:1px solid ' + color + ';border-radius:12px;padding:12px 13px;">' +
            '<div style="font-size:15px;font-weight:900;color:' + color + ';margin-bottom:5px;">' + esc(title) + '</div>' +
            '<div style="font-size:12.8px;line-height:1.45;color:#c9d1d9;">' + esc(text) + '</div></div>';
    }

    function shzHtml(g) {
        var left = anyLeft(g), st = S.shz;
        var label, sub, on = false;
        if (!left.length) { label = '⚡ Shizuku: выдавать нечего'; sub = 'Всё уже выдано.'; }
        else if (S.shzBusy) { label = '⏳ Выдаю через Shizuku…'; sub = S.shzMsg || 'Подожди пару секунд.'; on = true; }
        else if (!br()) { label = '⚡ Выдать всё через Shizuku'; sub = 'Работает только в приложении на телефоне.'; }
        else if (!st) { label = '⚡ Выдать всё через Shizuku'; sub = 'Проверяю, запущен ли Shizuku…'; on = true; }
        else if (!st.running) { label = '⚡ Выдать всё через Shizuku'; sub = 'Shizuku не запущен. Запусти его в приложении Shizuku (как для «Ловли блох») — и эта кнопка выдаст всё одним нажатием. Или выдай по одному ниже.'; }
        else if (!st.permission) { label = '⚡ Разрешить Shizuku и выдать всё'; sub = 'Shizuku спросит, можно ли Jenny Player, — нажми «Разрешить всегда». Дальше всё выдастся само.'; on = true; }
        else { label = '⚡ Выдать всё через Shizuku'; sub = 'Одно нажатие — и все разрешения ниже включатся сами.'; on = true; }
        if (S.shzMsg && !S.shzBusy) sub = S.shzMsg;
        return '<button type="button" id="jpsShizukuBtnV1" style="width:100%;text-align:left;padding:11px 13px;border-radius:12px;border:1px solid ' + (on ? '#d2a8ff' : '#30363d') + ';background:' + (on ? 'linear-gradient(135deg,rgba(137,87,229,0.32),rgba(31,111,235,0.18))' : '#11161f') + ';color:' + (on ? '#ffffff' : '#8b949e') + ';cursor:pointer;display:flex;flex-direction:column;gap:3px;' + (on ? 'box-shadow:0 0 14px rgba(163,113,247,0.3);' : '') + '">' +
            '<span style="font-size:14px;font-weight:900;">' + esc(label) + '</span>' +
            '<span style="font-size:11.5px;line-height:1.35;font-weight:600;color:' + (on ? '#d2c4f5' : '#6e7681') + ';">' + esc(sub) + '</span></button>';
    }

    function rowHtml(it, g) {
        var ok = g[it.id], cur = (!ok && it.id === S.cur);
        var cls = 'jps-row' + (ok ? ' jps-ok' : (cur ? ' jps-cur' : ''));
        var style = '';
        if (cur && S.blinkId === it.id) {
            var el = Date.now() - S.blinkTs;
            if (el < BLINK_MS) { cls += ' jps-blink'; style = 'animation-delay:-' + el + 'ms;'; }
        }
        var sub = ok ? 'Выдано — проверено приложением'
            : (S.waiting[it.id] ? '⏳ Жду подтверждения от Android…'
            : (S.failed[it.id] ? '❌ Не выдано — попробуй ещё раз'
            : (it.req ? 'Обязательно' : 'По желанию')));
        if (!ok && it.id === 'autostart' && autostartUnknown()) sub += ' · проверка — через Shizuku';
        var badge = ok ? '✅' : (cur ? 'Выдать' : '•');
        return '<div class="' + cls + '" data-jps-id="' + it.id + '" style="' + style + '">' +
            '<span class="jps-ic">' + it.icon + '</span>' +
            '<div style="min-width:0;"><div class="jps-t">' + esc(it.title) + '</div><div class="jps-s">' + esc(sub) + '</div></div>' +
            '<span class="jps-st">' + badge + '</span></div>';
    }

    function footerHtml(g) {
        var ready = !requiredLeft(g).length;
        return '<button type="button" id="jpsContinueBtnV1" style="flex:1;padding:12px 16px;border-radius:10px;font-size:14.5px;font-weight:900;cursor:pointer;letter-spacing:0.3px;transition:all .25s;' +
            (ready
                ? 'border:1px solid #3fb950;background:linear-gradient(135deg,#238636,#2ea043);color:#ffffff;box-shadow:0 4px 16px rgba(46,160,67,0.45);'
                : 'border:1px solid #30363d;background:#161b22;color:#484f58;opacity:0.6;') +
            '">Продолжить ➔</button>';
    }

    function pillsHtml(p) {
        return [0, 1].map(function(i) {
            var a = i === p, c = i === 0 ? '#58a6ff' : '#e3b341';
            return '<button type="button" onclick="window.renderOnboardingPageV165(' + i + ')" style="width:' + (a ? '28px' : '22px') + ';height:22px;border-radius:11px;border:1px solid ' + (a ? c : '#30363d') + ';background:' + (a ? c : '#161b22') + ';color:' + (a ? '#05070a' : '#8b949e') + ';font-size:11px;font-weight:900;padding:0;cursor:pointer;">' + (i + 1) + '</button>';
        }).join('');
    }

    function hideHolder() {
        var h = document.getElementById('onbPinnedPermsHolder');
        if (h) { h.innerHTML = ''; h.style.display = 'none'; }
    }

    function paint() {
        var body = document.getElementById('onbPageBodyV165');
        var foot = document.getElementById('onbFooterBarV165');
        if (!body || !foot) return;
        css();
        var g = grantedMap();
        if (!S.cur || g[S.cur]) moveCursor(g);
        var list = items(), req = list.filter(function(i) { return i.req; }), opt = list.filter(function(i) { return !i.req; });
        var keep = body.scrollTop;
        body.innerHTML = hintHtml(g) + shzHtml(g) +
            '<div class="jps-grp">Обязательные</div>' + req.map(function(it) { return rowHtml(it, g); }).join('') +
            (opt.length ? '<div class="jps-grp">По желанию</div>' + opt.map(function(it) { return rowHtml(it, g); }).join('') : '');
        body.style.gap = '9px';
        body.scrollTop = keep;
        foot.innerHTML = footerHtml(g);
        S.lastSig = JSON.stringify(g) + '|' + S.cur + '|' + S.warned + '|' + JSON.stringify(S.waiting) + JSON.stringify(S.failed) + '|' + S.shzBusy + S.shzMsg + JSON.stringify(S.shz);
    }

    function onPage0() {
        var m = document.getElementById(MODAL_ID);
        return Boolean(m && m.style.display !== 'none' && window._onbStateV165 && window._onbStateV165.page === 0 && document.getElementById('jpsHintV1'));
    }

    // ---------- действия ----------
    function ask(id) {
        var b = br(), it = ITEMS.filter(function(x) { return x.id === id; })[0];
        if (!it) return;
        vib(20);
        if (!b) { toast('ℹ️ В браузере системные разрешения Android не нужны'); return; }
        var g = grantedMap();
        if (g[id]) return;
        moveCursor(g, id);
        S.failed[id] = false;
        S.waiting[id] = Date.now();
        paint();
        try { it.ask(b); } catch (e) { toast('⚠️ Не удалось открыть окно разрешения: ' + e); }
    }

    function pressContinue() {
        var g = grantedMap(), req = requiredLeft(g);
        if (req.length) {
            vib(40);
            moveCursor(g, req[0].id);
            S.blinkId = S.cur; S.blinkTs = Date.now();
            paint();
            toast('🔐 Сначала выдай обязательные: ' + req.map(function(i) { return i.title.toLowerCase(); }).join(', ') + '.');
            return;
        }
        if (anyLeft(g).length && !S.warned) {
            vib(25);
            S.warned = true;
            paint();
            return;
        }
        vib(30);
        window.renderOnboardingPageV165(1);
    }

    function postGrantNudges(g) {
        // приложению надо самому «подхватить» выданное: канал уведомлений и постоянную службу.
        // Эти вызовы при уже выданном разрешении сразу возвращаются, ничего не открывая.
        var b = br(); if (!b) return;
        try { if (g.notif && typeof b.requestNotificationPermission === 'function') b.requestNotificationPermission(); } catch (e) {}
        try { if (g.battery && typeof b.requestIgnoreBatteryOptimizations === 'function') b.requestIgnoreBatteryOptimizations(); } catch (e) {}
    }

    function fetchShz() {
        return fetch('/api/perm/shizuku_state').then(function(r) { return r.json(); }).then(function(d) {
            S.shz = (d && d.shizuku) || { running: false, permission: false };
            return S.shz;
        }).catch(function() { S.shz = { running: false, permission: false }; return S.shz; });
    }
    function sleep(ms) { return new Promise(function(r) { setTimeout(r, ms); }); }

    function shizukuAll() {
        if (S.shzBusy) return;
        vib(25);
        if (!br()) { toast('ℹ️ Работает только в приложении на телефоне'); return; }
        var g0 = grantedMap(), want = anyLeft(g0).map(function(i) { return i.id; });
        if (!want.length) { toast('✅ Всё уже выдано'); return; }
        S.shzBusy = true; S.shzMsg = 'Проверяю Shizuku…'; paint();
        fetchShz().then(function(st) {
            if (!st.running) throw new Error('notrunning');
            if (st.permission) return st;
            S.shzMsg = 'Жду, пока ты разрешишь Jenny Player в окне Shizuku…'; paint();
            return fetch('/api/perm/shizuku_request', { method: 'POST' }).catch(function() {}).then(function() {
                var t0 = Date.now();
                function loop() {
                    return sleep(700).then(fetchShz).then(function(s2) {
                        if (s2.permission) return s2;
                        if (Date.now() - t0 > 45000) throw new Error('nopermission');
                        return loop();
                    });
                }
                return loop();
            });
        }).then(function() {
            S.shzMsg = 'Выдаю: ' + want.length + ' шт.…'; paint();
            return fetch('/api/perm/grant_all', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: want }) }).then(function(r) { return r.json(); });
        }).then(function(d) {
            if (!d || d.status !== 'ok') throw new Error((d && d.status) || 'grant');
            autoSrv.ts = 0;
            // проверяем по одному, сверху вниз — каждое зеленеет только после проверки приложением
            var chain = Promise.resolve();
            want.forEach(function(id) {
                chain = chain.then(function() { return sleep(320); }).then(function() {
                    var t0 = Date.now();
                    function wait() {
                        var ok = grantedMap()[id];
                        if (ok || Date.now() - t0 > 2500) { paint(); return ok; }
                        return sleep(250).then(wait);
                    }
                    S.shzMsg = 'Проверяю: ' + (ITEMS.filter(function(x) { return x.id === id; })[0] || {}).title + '…';
                    return wait();
                });
            });
            return chain;
        }).then(function() {
            var g = grantedMap(), fail = want.filter(function(id) { return !g[id]; });
            postGrantNudges(g);
            S.shzBusy = false;
            S.shzMsg = fail.length
                ? '⚠️ Не вышло через Shizuku: ' + fail.map(function(id) { return (ITEMS.filter(function(x) { return x.id === id; })[0] || {}).title; }).join(', ') + '. Выдай это вручную ниже.'
                : '✅ Готово: всё выдано и проверено приложением.';
            vib(fail.length ? 40 : 30);
            moveCursor(g);
            paint();
        }).catch(function(e) {
            S.shzBusy = false;
            var m = String(e && e.message || e);
            S.shzMsg = m === 'notrunning' ? 'Shizuku не запущен. Запусти его в приложении Shizuku и нажми ещё раз.'
                : (m === 'nopermission' ? 'Shizuku не дал доступ. Нажми ещё раз и выбери «Разрешить всегда».'
                : '⚠️ Не получилось: ' + m + '. Можно выдать по одному ниже.');
            paint();
        });
    }

    // ---------- клики (один делегированный обработчик на окно гида) ----------
    document.addEventListener('click', function(ev) {
        var t = ev.target;
        if (!t || !t.closest || !t.closest('#' + MODAL_ID)) return;
        if (t.closest('#jpsContinueBtnV1')) { ev.preventDefault(); pressContinue(); return; }
        if (t.closest('#jpsShizukuBtnV1')) { ev.preventDefault(); shizukuAll(); return; }
        var row = t.closest('[data-jps-id]');
        if (row) { ev.preventDefault(); ask(row.getAttribute('data-jps-id')); }
    }, false);

    // ---------- проверка: пока страница открыта и когда возвращаемся из настроек ----------
    function tick(fromReturn) {
        if (!onPage0()) return;
        var g = grantedMap(), changed = false;
        Object.keys(S.waiting).forEach(function(id) {
            if (!S.waiting[id]) return;
            if (g[id]) { S.waiting[id] = 0; changed = true; vib(15); }
            else if (fromReturn && Date.now() - S.waiting[id] > 600) { S.waiting[id] = 0; S.failed[id] = true; changed = true; }
        });
        Object.keys(S.failed).forEach(function(id) { if (S.failed[id] && g[id]) { S.failed[id] = false; changed = true; } });
        if (S.cur && g[S.cur]) moveCursor(g);
        var sig = JSON.stringify(g) + '|' + S.cur + '|' + S.warned + '|' + JSON.stringify(S.waiting) + JSON.stringify(S.failed) + '|' + S.shzBusy + S.shzMsg + JSON.stringify(S.shz);
        if (changed || sig !== S.lastSig) paint();
    }
    setInterval(function() { tick(false); }, 800);
    document.addEventListener('visibilitychange', function() {
        if (document.visibilityState === 'visible') setTimeout(function() { tick(true); }, 700);
    });
    window.addEventListener('focus', function() { setTimeout(function() { tick(true); }, 700); });

    // ---------- обёртка отрисовки гида ----------
    var prevRender = window.renderOnboardingPageV165;
    if (typeof prevRender !== 'function') return;
    window.renderOnboardingPageV165 = function(pageIdx) {
        var p = Number(pageIdx) || 0;
        p = p <= 0 ? 0 : 1;
        if (p === 1 && br() && requiredLeft(grantedMap()).length) p = 0; // дальше — только с обязательными
        var res = prevRender.call(this, 3); // рамка + страница «Карта главного окна»
        try {
            if (window._onbStateV165) window._onbStateV165.page = p;
            hideHolder();
            var pills = document.getElementById('onbStepPillsV165');
            if (pills) pills.innerHTML = pillsHtml(p);
            var sub = document.getElementById('onbStepSubtitleV165');
            var foot = document.getElementById('onbFooterBarV165');
            if (p === 0) {
                if (sub) sub.textContent = 'Шаг 1 из 2 • Разрешения';
                if (!S.shz && br()) fetchShz().then(function() { if (onPage0()) paint(); });
                paint();
                var body = document.getElementById('onbPageBodyV165');
                if (body) body.scrollTop = 0;
            } else {
                if (sub) sub.textContent = 'Шаг 2 из 2 • Главные фишки, жесты и справка';
                var body1 = document.getElementById('onbPageBodyV165');
                if (body1) {
                    body1.style.gap = '12px'; body1.scrollTop = 0;
                    // заголовок старой страницы был «4. Карта…» — теперь это вторая страница
                    var h4 = body1.firstElementChild && body1.firstElementChild.firstElementChild;
                    if (h4 && /4\.\s*Карта/.test(h4.textContent)) h4.textContent = h4.textContent.replace(/4\.\s*Карта/, '2. Карта');
                }
                if (foot) foot.innerHTML =
                    '<button type="button" onclick="window.renderOnboardingPageV165(0)" style="flex:1;padding:11px 14px;border-radius:10px;border:1px solid #30363d;background:#161b22;color:#c9d1d9;font-size:13px;font-weight:800;cursor:pointer;">⬅ Назад</button>' +
                    '<button type="button" onclick="window.finishOnboardingV165()" style="flex:1.8;padding:12px 16px;border-radius:10px;border:1px solid #3fb950;background:linear-gradient(135deg,#238636,#2ea043);color:#ffffff;font-size:14.5px;font-weight:900;cursor:pointer;box-shadow:0 4px 16px rgba(46,160,67,0.45);letter-spacing:0.4px;">🚀 Начать</button>';
            }
        } catch (e) {}
        return res;
    };
    try { Object.keys(prevRender).forEach(function(k) { window.renderOnboardingPageV165[k] = prevRender[k]; }); } catch (e) {}
    window.jennyPermSheetStateV1 = function() { return { cur: S.cur, warned: S.warned, granted: grantedMap(), shizuku: S.shz }; };
})();
