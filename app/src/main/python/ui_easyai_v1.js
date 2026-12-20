/* ================= [FIX-EASY-AI-KEY-V1] «🎁 Бесплатный ИИ в пару нажатий» =================
 * [FIX-CS-ONE-LINE-V1] 20.12.2026: называется «🤖 ИИ в поиске» — пользователь: «там ведь и платные есть».
 * Просьба пользователя (19.12.2026): «тетка откроет мой плеер, ей 50 лет… какой ключ» — получение ключа
 * для языковой модели должно быть простым прокликиванием, без копирования и вставки.
 *   • OpenRouter: плеер открывает их страницу во «вкладке Chrome», человек входит (проще всего через Google)
 *     и жмёт «Authorize» — ключ OpenRouter сам возвращает плееру (claude_search_loader.py, /api/cs/easy/*).
 *   • Google AI Studio: человек жмёт «Create API key» и «Copy», возвращается — плеер сам берёт ключ из
 *     буфера обмена (AndroidBridge.readAiKeyFromClipboardV1 отдаёт только текст, похожий на ключ).
 * После ключа плеер сам подбирает бесплатную модель, проверяет её и включает ядро Claude Search 5.2.
 * Карточка стоит в «Настройках» прямо над блоком Claude Search; окно можно открыть и из другого места:
 * window.jennyEasyAiOpenV1(). Модуль — в конце JENNY_BUNDLE_PLAYER (player.py). */
;(function() {
    if (window._jennyEasyAiV1) return;
    window._jennyEasyAiV1 = true;

    var CARD_ID = 'jennyEasyAiCardV1', MODAL_ID = 'jennyEasyAiModalV1';
    var GOOGLE_URL = 'https://aistudio.google.com/apikey';
    // страны, где Google AI Studio без VPN не работает
    var NO_GOOGLE = ['ru', 'by', 'ir', 'kp', 'cu', 'sy', 'cn', 'hk', 'mo'];
    var S = null, view = 'choose', E = {}, pollTimer = null, gWaiting = false, lastErr = '';
    var NANO = null;   // [FIX-NANO-AI-V1] состояние ИИ в телефоне: available / downloadable / downloading / unavailable

    function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function toast(t) { try { if (window.showToast) window.showToast(t); } catch (e) {} }
    function vib(ms) { try { navigator.vibrate(ms); } catch (e) {} }
    function api(path, body) {
        return fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
            .then(function(r) { return r.json(); });
    }
    function bridge() { return window.AndroidBridge || null; }
    function country() {
        try { var b = bridge(); if (b && b.getNetworkCountryV1) return String(b.getNetworkCountryV1() || ''); } catch (e) {}
        return '';
    }
    function googleBlocked() {
        var c = country();
        if (c) return NO_GOOGLE.indexOf(c) >= 0;
        try { return /^(Europe\/(Moscow|Minsk|Samara|Volgograd|Kirov|Astrakhan|Saratov|Ulyanovsk|Kaliningrad)|Asia\/(Yekaterinburg|Omsk|Novosibirsk|Barnaul|Tomsk|Novokuznetsk|Krasnoyarsk|Irkutsk|Chita|Yakutsk|Vladivostok|Magadan|Kamchatka|Sakhalin|Tehran|Shanghai))$/.test(Intl.DateTimeFormat().resolvedOptions().timeZone || ''); } catch (e) { return false; }
    }
    function openTab(url) {
        var b = bridge();
        try { if (b && b.openInChromeTabV1 && b.openInChromeTabV1(url)) return; } catch (e) {}
        try { window.open(url, '_blank'); } catch (e) {}
    }

    var BIG = 'display:block;width:100%;box-sizing:border-box;padding:15px 14px;border-radius:14px;font-size:16px;font-weight:800;cursor:pointer;text-align:left;line-height:1.3;';
    var SMALL = 'padding:9px 13px;border-radius:10px;font-size:13px;font-weight:800;cursor:pointer;';
    function bigBtn(act, col, title, sub) {
        return '<button type="button" data-ea-act="' + act + '" style="' + BIG + 'border:2px solid ' + col + ';background:#161b22;color:' + col + ';">' + title +
            (sub ? '<div style="font-size:12.5px;font-weight:normal;color:#8b949e;margin-top:4px;">' + sub + '</div>' : '') + '</button>';
    }
    function smallBtn(act, col, title) {
        return '<button type="button" data-ea-act="' + act + '" style="' + SMALL + 'border:1px solid ' + col + ';background:#161b22;color:' + col + ';">' + title + '</button>';
    }
    function steps(list) {
        return '<ol style="margin:6px 0 0;padding-left:22px;font-size:15px;line-height:1.55;color:#e6edf3;">' +
            list.map(function(x) { return '<li style="margin-bottom:6px;">' + x + '</li>'; }).join('') + '</ol>';
    }
    function spinner(msg) {
        return '<div style="display:flex;gap:10px;align-items:center;font-size:15px;color:#c9d1d9;padding:6px 0;">' +
            '<span style="display:inline-block;width:18px;height:18px;border:3px solid #30363d;border-top-color:#d2a8ff;border-radius:50%;animation:jennyEaSpinV1 0.9s linear infinite;flex:none;"></span>' +
            '<span>' + esc(msg) + '</span></div>';
    }

    function body() {
        var blocked = googleBlocked();
        if (view === 'choose') {
            var orBtn = bigBtn('or', '#3fb950', '🌐 Простой способ (OpenRouter)', 'Войти через Google и нажать одну кнопку. Работает и в России.');
            var gBtn = bigBtn('google', '#58a6ff', '✨ Через Google' + (blocked ? ' — нужен VPN' : ''),
                blocked ? 'В вашей стране Google это без VPN не даёт.' : 'Нажать «Create API key» и «Copy» — остальное плеер сделает сам.');
            // [FIX-NANO-AI-V1] ИИ прямо в телефоне — первым, если телефон его умеет
            var ns = NANO && NANO.status, nanoBtn = '';
            if (bridge()) {
                nanoBtn = ns === 'unavailable'
                    ? bigBtn('nano', '#6e7681', '📱 ИИ прямо в телефоне — похоже, не судьба', 'Google не разрешает его на этом телефоне. Нажмите, чтобы проверить ещё раз.')
                    : bigBtn('nano', '#e3b341', '📱 ИИ прямо в телефоне (Gemini Nano)',
                        ns === 'available' ? 'Уже есть в телефоне. Без интернета, ключей и VPN — одно нажатие.'
                        : ns === 'downloadable' || ns === 'downloading' ? 'Есть на этом телефоне: телефон один раз скачает его (бесплатно), дальше без ключей и VPN.'
                        : 'Без ключей и VPN, но есть не на всех телефонах — нажмите, проверю.');
            }
            var firstNano = ns === 'available' || ns === 'downloadable' || ns === 'downloading';
            return '<p style="margin:0 0 10px;font-size:15px;color:#c9d1d9;line-height:1.45;">ИИ помогает поиску, когда вы пишете своими словами: <i>«тот фильм, где…»</i>. ' +
                'Это бесплатно. Для этого нужен «ключ» — плеер получит его сам, вам надо только нажать пару кнопок.</p>' +
                '<div style="display:flex;flex-direction:column;gap:10px;">' + (firstNano ? nanoBtn : '') + (blocked ? orBtn + gBtn : gBtn + orBtn) + (firstNano ? '' : nanoBtn) + '</div>' +
                '<p style="margin:12px 0 0;font-size:12px;color:#6e7681;">Поиск работает и без ИИ — это только добавка.</p>';
        }
        if (view === 'or') {
            return '<b style="font-size:16px;color:#3fb950;">🌐 OpenRouter</b>' +
                steps(['Сейчас откроется сайт OpenRouter.', 'Войдите — проще всего кнопкой <b>«Continue with Google»</b>.',
                       'Нажмите кнопку <b>«Authorize»</b>.', 'Нажмите зелёную кнопку <b>«Вернуться в плеер»</b> — дальше всё само.']) +
                spinner(E.msg || 'Жду, пока вы нажмёте «Authorize»…') +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">' + smallBtn('or', '#3fb950', '↗ Открыть сайт ещё раз') + smallBtn('back', '#8b949e', '← Назад') + '</div>';
        }
        if (view === 'google') {
            return '<b style="font-size:16px;color:#58a6ff;">✨ Google AI Studio</b>' +
                steps(['Сейчас откроется страница Google. Если спросит — поставьте галочку и нажмите <b>«Continue»</b> (один раз).',
                       'Нажмите синюю кнопку <b>«Create API key»</b>. Если ключ уже есть — нажмите на него.',
                       'Нажмите <b>«Copy»</b> (значок двух листочков) рядом с ключом.',
                       'Вернитесь в плеер кнопкой «Назад» — ключ подхватится сам.']) +
                spinner('Жду ключ…') +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">' + smallBtn('gpaste', '#58a6ff', '📋 Я скопировал — взять ключ') +
                    smallBtn('google', '#8b949e', '↗ Открыть ещё раз') + smallBtn('back', '#8b949e', '← Назад') + '</div>' +
                (lastErr ? '<div style="margin-top:8px;font-size:13px;color:#e3b341;">' + esc(lastErr) + '</div>' : '') +
                '<details style="margin-top:10px;font-size:12.5px;color:#8b949e;"><summary>Вставить ключ вручную</summary>' +
                    '<div style="display:flex;gap:6px;margin-top:6px;"><input id="jennyEaKeyV1" type="text" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="ключ Google" style="flex:1;min-width:0;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:8px;padding:8px;font-size:13px;">' +
                    smallBtn('gmanual', '#58a6ff', 'OK') + '</div></details>';
        }
        if (view === 'testing') {
            return spinner(E.msg || 'Проверяю…') + '<p style="font-size:12.5px;color:#8b949e;margin:6px 0 0;">Бесплатные модели иногда отвечают медленно — это может занять до минуты.</p>';
        }
        if (view === 'done') {
            return '<div style="font-size:46px;text-align:center;">✅</div><p style="font-size:16px;color:#e6edf3;text-align:center;margin:6px 0;"><b>ИИ включён</b></p>' +
                '<p style="font-size:13px;color:#8b949e;margin:0 0 4px;">' + esc(E.msg || '') + '</p>' +
                '<p style="font-size:13px;color:#8b949e;margin:0 0 10px;">Поиск теперь идёт через ядро «🤖 Claude Search 5.2». Попробуйте написать своими словами, например <i>«песня из ведьмака про чеканную монету»</i>.</p>' +
                bigBtn('close', '#3fb950', '👍 Хорошо', '');
        }
        if (view === 'error') {
            var k = E.kind || 'other', txt, btns;
            if (k === 'nano_no') {
                return '<div style="font-size:40px;text-align:center;">📱🤷</div><p style="font-size:15px;color:#e6edf3;line-height:1.45;"><b>Не судьба.</b> ИИ прямо в телефоне здесь не работает — Google включает его только на части телефонов. Возьмите другой способ, он тоже бесплатный.</p>' +
                    (E.error ? '<p style="font-size:11.5px;color:#6e7681;word-break:break-word;">Причина: ' + esc(E.error) + '</p>' : '') +
                    '<div style="display:flex;flex-direction:column;gap:8px;">' + bigBtn('or', '#3fb950', '🌐 Простой способ (OpenRouter)', '') + smallBtn('back', '#8b949e', '← Выбрать способ') + '</div>';
            }
            if (k === 'region') {
                txt = 'Google ответил, что в вашей стране это не работает. Можно включить VPN и попробовать снова — или взять простой способ, он работает везде.';
                btns = bigBtn('or', '#3fb950', '🌐 Простой способ (OpenRouter)', '') + smallBtn('retry', '#58a6ff', '🔁 Включил VPN — проверить ещё раз');
            } else if (k === 'privacy') {
                txt = 'OpenRouter не пускает к бесплатным моделям, пока в его настройках выключен один переключатель. Откройте настройки, включите переключатели про бесплатные модели (Free…) и вернитесь.';
                btns = bigBtn('orprivacy', '#3fb950', '↗ Открыть настройки OpenRouter', '') + smallBtn('retry', '#3fb950', '🔁 Включил — проверить ещё раз');
            } else if (k === 'badkey') {
                txt = 'Ключ не подошёл. Возможно, скопировался не целиком — попробуйте ещё раз.';
                btns = smallBtn(E.provider === 'gemini' ? 'google' : 'or', '#58a6ff', '🔁 Ещё раз');
            } else if (k === 'denied') {
                txt = 'На сайте не нажали «Authorize». Ничего страшного — попробуйте ещё раз.';
                btns = smallBtn('or', '#3fb950', '🔁 Ещё раз');
            } else {
                txt = 'Что-то пошло не так. Попробуйте ещё раз или другой способ.';
                btns = smallBtn('retry', '#58a6ff', '🔁 Проверить ещё раз') + smallBtn('back', '#8b949e', '← Выбрать способ');
            }
            return '<div style="font-size:40px;text-align:center;">😕</div><p style="font-size:15px;color:#e6edf3;line-height:1.45;">' + txt + '</p>' +
                (E.error ? '<p style="font-size:11.5px;color:#6e7681;word-break:break-word;">' + esc(E.error) + '</p>' : '') +
                '<div style="display:flex;flex-direction:column;gap:8px;">' + btns + smallBtn('back', '#8b949e', '← Выбрать способ') + '</div>';
        }
        return '';
    }

    function modal() {
        var m = document.getElementById(MODAL_ID);
        if (m) return m;
        if (!document.getElementById('jennyEaStyleV1')) {
            var st = document.createElement('style'); st.id = 'jennyEaStyleV1';
            st.textContent = '@keyframes jennyEaSpinV1{to{transform:rotate(360deg)}}';
            document.head.appendChild(st);
        }
        m = document.createElement('div');
        m.id = MODAL_ID;
        m.style.cssText = 'position:fixed;inset:0;z-index:2147483100;background:rgba(1,4,9,0.72);display:flex;align-items:center;justify-content:center;padding:16px;box-sizing:border-box;';
        m.innerHTML = '<div style="width:100%;max-width:440px;max-height:88vh;overflow-y:auto;background:linear-gradient(160deg,#141022,#0f1621);border:1.5px solid #a371f7;border-radius:18px;padding:16px;box-sizing:border-box;">' +
            '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;"><b style="font-size:18px;color:#d2a8ff;">🤖 ИИ в поиске</b>' +
            '<button type="button" data-ea-act="close" aria-label="Закрыть" style="background:none;border:none;color:#8b949e;font-size:22px;cursor:pointer;padding:0 4px;">✕</button></div>' +
            '<div id="jennyEaBodyV1"></div></div>';
        m.addEventListener('click', function(ev) { if (ev.target === m) close(); });
        document.body.appendChild(m);
        return m;
    }
    function paint() {
        var b = document.getElementById('jennyEaBodyV1');
        if (b) b.innerHTML = body();
        paintCard();
    }
    function setView(v) { view = v; paint(); }
    function close() {
        var m = document.getElementById(MODAL_ID); if (m) m.remove();
        stopPoll(); gWaiting = false; lastErr = '';
        loadSettings();
    }

    function stopPoll() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }
    function startPoll() {
        stopPoll();
        pollTimer = setInterval(function() {
            if (!document.getElementById(MODAL_ID)) { stopPoll(); return; }
            api('/api/cs/easy/status').then(function(d) {
                E = (d && d.easy) || {};
                if (E.stage === 'testing') { if (view !== 'testing') { gWaiting = false; setView('testing'); } else paint(); }
                else if (E.stage === 'done') { stopPoll(); onDone(); }
                else if (E.stage === 'error') { stopPoll(); gWaiting = false; setView('error'); }
                else if (view === 'or') paint();
            }).catch(function() {});
        }, 1500);
    }
    function onDone() {
        setView('done'); vib(40);
        if (!(S && S.active)) {
            // [FIX-CS-ACTIVATE-RACE-V1] один путь переключения ядра — как у выпадающего списка (см. ui_claudesearch_v1.js)
            if (window.syncOmniCoreBackendV139) Promise.resolve(window.syncOmniCoreBackendV139('cs52', false)).then(loadSettings, loadSettings);
            else api('/api/omni/switch_core', { core_id: 'cs52' }).then(loadSettings).catch(function() {});
        } else loadSettings();
    }

    function startOpenRouter() {
        api('/api/cs/easy/or_start', {}).then(function(d) {
            if (!d || d.status !== 'ok') { toast('⚠️ Не получилось начать — попробуйте ещё раз'); return; }
            E = { stage: 'waiting', msg: '' };
            setView('or');
            openTab(d.url);
            startPoll();
        }).catch(function() { toast('⚠️ Плеер не ответил — попробуйте ещё раз'); });
    }
    function startGoogle() {
        lastErr = ''; gWaiting = true;
        setView('google');
        openTab(GOOGLE_URL);
    }
    function sendGeminiKey(key) {
        gWaiting = false;
        api('/api/cs/easy/gemini', { key: key }).then(function(d) {
            if (!d || d.status !== 'ok') { lastErr = (d && d.error) || 'Ключ не принят'; gWaiting = true; paint(); return; }
            E = d.easy || { stage: 'testing' };
            setView('testing');
            startPoll();
        }).catch(function() { lastErr = 'Плеер не ответил — попробуйте ещё раз'; gWaiting = true; paint(); });
    }
    function tryClipboard(manual) {
        if (!gWaiting || view !== 'google') return false;
        var key = '';
        try { var b = bridge(); if (b && b.readAiKeyFromClipboardV1) key = String(b.readAiKeyFromClipboardV1() || ''); } catch (e) {}
        // [FIX-EA-NEW-GOOGLE-KEY-V1] новый ключ Google не начинается на AIza (53 знака) — берём любой похожий на ключ,
        // кроме ключа OpenRouter; подходит ли он, проверит сам Google
        if (key && key.indexOf('sk-or-') !== 0 && /^[0-9A-Za-z_\-.]{30,120}$/.test(key)) { sendGeminiKey(key); return true; }
        if (manual) { lastErr = 'В скопированном нет ключа Google. Нажмите «Copy» рядом с ключом на странице Google и вернитесь.'; paint(); }
        return false;
    }
    function onBack() {
        if (document.visibilityState === 'hidden') return;
        if (gWaiting && view === 'google') {
            // Android отдаёт буфер обмена, только когда окно плеера уже в фокусе — пробуем несколько раз
            [350, 1000, 2200].forEach(function(ms) { setTimeout(function() { tryClipboard(false); }, ms); });
        }
        if (view === 'or' || view === 'testing') {
            api('/api/cs/easy/status').then(function(d) {
                E = (d && d.easy) || {};
                if (E.stage === 'done') onDone(); else if (E.stage === 'error') setView('error'); else if (E.stage === 'testing') setView('testing');
            }).catch(function() {});
        }
    }
    document.addEventListener('visibilitychange', onBack, false);
    window.addEventListener('focus', onBack, false);

    document.addEventListener('click', function(ev) {
        var t = ev.target && ev.target.closest && ev.target.closest('[data-ea-act]');
        if (!t) return;
        if (!t.closest('#' + MODAL_ID) && !t.closest('#' + CARD_ID)) return;
        ev.preventDefault();
        vib(15);
        var act = t.getAttribute('data-ea-act');
        if (act === 'open') return open();
        if (act === 'close') return close();
        if (act === 'back') { stopPoll(); gWaiting = false; lastErr = ''; return setView('choose'); }
        if (act === 'or') return startOpenRouter();
        if (act === 'nano') {
            api('/api/cs/easy/nano', {}).then(function() { E = { stage: 'testing', msg: '📱 Спрашиваю телефон…' }; setView('testing'); startPoll(); })
                .catch(function() { toast('⚠️ Плеер не ответил — попробуйте ещё раз'); });
            return;
        }
        if (act === 'google') return startGoogle();
        if (act === 'gpaste') { tryClipboard(true); return; }
        if (act === 'gmanual') {
            var inp = document.getElementById('jennyEaKeyV1');
            var k = String((inp && inp.value) || '').trim();
            if (k) { gWaiting = true; sendGeminiKey(k); }
            return;
        }
        if (act === 'orprivacy') return openTab('https://openrouter.ai/settings/privacy');
        if (act === 'retry') {
            api('/api/cs/easy/retry', { provider: E.provider || '' }).then(function(d) {
                if (d && d.status === 'ok') { E = { stage: 'testing', msg: '🔁 Проверяю ещё раз…' }; setView('testing'); startPoll(); }
                else toast('⚠️ ' + ((d && d.error) || 'Не получилось'));
            }).catch(function() {});
        }
    }, false);

    function open() {
        view = 'choose'; E = {}; lastErr = ''; gWaiting = false;
        modal(); paint();
        if (bridge()) api('/api/cs/nano/status').then(function(d) { NANO = (d && d.nano) || null; if (view === 'choose') paint(); }).catch(function() {});
    }
    window.jennyEasyAiOpenV1 = open;

    // ---------- карточка в «Настройках», над блоком Claude Search ----------
    function loadSettings() {
        return api('/api/cs/settings').then(function(d) { if (d && d.settings) { S = d.settings; paintCard(); } }).catch(function() {});
    }
    function cardHtml() {
        var on = S && S.llm_key_set && S.llm_model && S.llm_mode !== 'off';
        if (on) {
            return '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">' +
                '<span style="font-size:12.5px;color:#3fb950;font-weight:800;">🤖 ИИ в поиске включён <span style="color:#8b949e;font-weight:normal;">· ' + esc(S.llm_model) + '</span></span>' +
                smallBtn('open', '#8b949e', '⚙️ Подключить заново') + '</div>';
        }
        return '<button type="button" data-ea-act="open" style="' + BIG + 'border:2px solid #d2a8ff;background:rgba(163,113,247,0.14);color:#d2a8ff;text-align:center;">🤖 ИИ в поиске' +
            '<div style="font-size:12px;font-weight:normal;color:#8b949e;margin-top:3px;">бесплатные и платные модели · пара нажатий</div></button>';
    }
    function paintCard() {
        var c = document.getElementById(CARD_ID);
        if (c) c.innerHTML = cardHtml();
    }
    function card() {
        var c = document.getElementById(CARD_ID);
        var anchor = document.getElementById('jennyClaudeSearchBoxV1');
        if (!anchor || !anchor.parentNode) return;
        if (c && c.isConnected && c.nextSibling === anchor) return;
        if (!c) {
            c = document.createElement('div');
            c.id = CARD_ID;
            c.style.cssText = 'margin:10px 0 0;';
        }
        anchor.parentNode.insertBefore(c, anchor);
        paintCard();
        if (!S) loadSettings();
    }
    // [FIX-CS-STALE-UI-V1] карточка «ИИ включён · модель» — тоже заново при каждом показе настроек
    var cardShown = false;
    setInterval(function() {
        card();
        var c = document.getElementById(CARD_ID);
        var shown = !!(c && c.isConnected && (c.offsetParent || c.getClientRects().length));
        if (shown && !cardShown) loadSettings();
        cardShown = shown;
    }, 1500);
    document.addEventListener('change', function(ev) {
        if (ev.target && (ev.target.id === 'csModelV1' || ev.target.id === 'csProviderV1' || ev.target.id === 'csLlmModeV1')) setTimeout(loadSettings, 800);
    }, true);
    setTimeout(card, 1200);
    window.jennyEasyAiStateV1 = function() { return { view: view, easy: E, settings: S ? { key: S.llm_key_set, model: S.llm_model } : null }; };
})();
