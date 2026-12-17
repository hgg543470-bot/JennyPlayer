/* [JENNY-FILE-INFO] ui_autostart_v444.js
 * Что здесь: [FIX-AUTOSTART-GUIDE-V444] Пятая страница стартового гида — «Автозапуск», чтобы закреплённое
 *            уведомление в шторке не пропадало после смахивания программы из списка недавних.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщения пользователя 17.12.2026, POCO F9 Ultra / HyperOS): «в шторке висит заблокированное
 *   уведомление, почему когда я закрываю прогу оно пропадает? … смахиваю, прав на автозапуск нет в проге …
 *   давай пробуем: в начальной настройке, она же гид, добавь страницу в таком же стиле с описанием».
 *   Оболочка Xiaomi при смахивании останавливает программу целиком, если ей не разрешён «Автозапуск»; вместе
 *   с ней гибнет служба, которая держит уведомление. Служба сама по себе объявлена «перезапускаемой»
 *   (START_STICKY в PlaybackService.java) и после обычного завершения возвращает уведомление без участия
 *   этого файла; но без «Автозапуска» Xiaomi не даёт ей подняться.
 *   Включить это разрешение может только владелец телефона, и узнать, включено ли оно, программа не может
 *   (у Xiaomi нет для этого открытого способа). Поэтому страница только объясняет и открывает нужный экран.
 * Как сделано:
 *   Старый гид жёстко рассчитан на 4 страницы (ui_settings.js, renderOnboardingPageV165). Он не правится:
 *   функция обёрнута. Для страниц 1–4 после старой отрисовки подправляются только счётчики («из 4» → «из 5»,
 *   пятый кружок, на 4-й странице кнопка «Начать» заменена на «Далее»). Пятая страница рисуется здесь.
 *   Кнопка зовёт мост AndroidBridge.openAutostartSettingsV444 (MainActivity.java, та же метка).
 * Проверено на стенде (headless Chromium): все 5 страниц листаются вперёд/назад и кружками, «Начать» на 5-й
 *   закрывает гид. НЕ проверено: открытие экрана автозапуска на телефоне и сам результат (осталось ли
 *   уведомление после смахивания) — это видно только на устройстве.
 */
;(function() {
    if (window._jennyAutostartV444Installed) return;
    window._jennyAutostartV444Installed = true;

    var TOTAL = 5, MY_PAGE = 4, COLOR = '#f778ba';
    var DONE_KEY = 'jenny_autostart_opened_v444';      // «экран настроек уже открывали» — только для надписи на кнопке

    function opened() { try { return localStorage.getItem(DONE_KEY) === '1'; } catch (e) { return false; } }
    function maker() {
        try {
            var br = window.AndroidBridge;
            if (br && typeof br.getDeviceMakerV444 === 'function') return String(br.getDeviceMakerV444() || '');
        } catch (e) {}
        return '';
    }
    function isXiaomiFamily(m) { return /xiaomi|poco|redmi/.test(m); }

    window.openAutostartSettingsV444 = function(ev) {
        try { navigator.vibrate(25); } catch (e) {}
        var br = window.AndroidBridge, res = '';
        if (!br || typeof br.openAutostartSettingsV444 !== 'function') {
            if (typeof window.showToast === 'function') {
                window.showToast(br ? '⚠️ Эта сборка программы ещё не умеет открывать экран автозапуска — обнови APK'
                                    : 'ℹ️ В браузерном режиме автозапуск не нужен', ev);
            }
            return;
        }
        try { res = String(br.openAutostartSettingsV444() || ''); } catch (e) { res = ''; }
        if (res) { try { localStorage.setItem(DONE_KEY, '1'); } catch (e2) {} }
        if (typeof window.showToast === 'function') {
            window.showToast(res === 'autostart' ? '🔁 Найди в списке Jenny Player и включи переключатель'
                : res === 'details' ? '🔁 Открыта карточка программы: включи «Автозапуск» и в «Контроль активности» выбери «Нет ограничений»'
                : '⚠️ Не удалось открыть настройки. Открой вручную: Настройки → Приложения → Jenny Player → Автозапуск', ev);
        }
        setTimeout(function() { try { if (window._onbStateV165 && window._onbStateV165.page === MY_PAGE) window.renderOnboardingPageV165(MY_PAGE); } catch (e3) {} }, 400);
    };

    function pillsHtml(p) {
        var colors = ['#58a6ff', '#3fb950', '#d2a8ff', '#e3b341', COLOR], out = '';
        for (var i = 0; i < TOTAL; i++) {
            var active = (i === p), c = colors[i];
            out += '<button type="button" onclick="window.renderOnboardingPageV165(' + i + ')" style="width:' + (active ? '28px' : '22px') +
                ';height:22px;border-radius:11px;border:1px solid ' + (active ? c : '#30363d') + ';background:' + (active ? c : '#161b22') +
                ';color:' + (active ? '#0d1117' : '#8b949e') + ';font-size:11px;font-weight:900;cursor:pointer;padding:0;">' + (i + 1) + '</button>';
        }
        return out;
    }
    function footerNextHtml(p) {     // «Назад / счётчик / Далее» — как у старых страниц
        return '<button type="button" onclick="window.renderOnboardingPageV165(' + (p - 1) + ')" style="flex:1;padding:11px 14px;border-radius:10px;border:1px solid #30363d;background:#161b22;color:#c9d1d9;font-size:13px;font-weight:800;cursor:pointer;">⬅ Назад</button>' +
            '<div style="font-size:11.5px;font-weight:800;color:#8b949e;padding:0 6px;">' + (p + 1) + ' / ' + TOTAL + '</div>' +
            '<button type="button" onclick="window.renderOnboardingPageV165(' + (p + 1) + ')" style="flex:1.3;padding:11px 14px;border-radius:10px;border:1px solid #58a6ff;background:linear-gradient(135deg,#1f6feb,#388bfd);color:#ffffff;font-size:13.5px;font-weight:900;cursor:pointer;box-shadow:0 3px 12px rgba(56,139,253,0.35);">Далее ➔</button>';
    }
    function footerFinishHtml() {
        return '<button type="button" onclick="window.renderOnboardingPageV165(' + (MY_PAGE - 1) + ')" style="flex:1;padding:11px 14px;border-radius:10px;border:1px solid #30363d;background:#161b22;color:#c9d1d9;font-size:13px;font-weight:800;cursor:pointer;">⬅ Назад</button>' +
            '<button type="button" onclick="window.finishOnboardingV165()" style="flex:1.8;padding:12px 16px;border-radius:10px;border:1px solid #3fb950;background:linear-gradient(135deg,#238636,#2ea043);color:#ffffff;font-size:14.5px;font-weight:900;cursor:pointer;box-shadow:0 4px 16px rgba(46,160,67,0.45);letter-spacing:0.4px;">🚀 Начать</button>';
    }
    function pageHtml() {
        var m = maker(), xi = isXiaomiFamily(m), was = opened();
        var badge = xi ? '📱 Твой телефон — из этой семьи' : (m ? 'ℹ️ На твоём телефоне может не понадобиться' : 'ℹ️ Нужно не на всех телефонах');
        return '' +
            '<div style="background:linear-gradient(135deg,rgba(247,120,186,0.14),rgba(191,75,138,0.04));border:1px solid rgba(247,120,186,0.45);border-radius:12px;padding:14px;">' +
                '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;flex-wrap:wrap;">' +
                    '<span style="font-size:16px;font-weight:900;color:' + COLOR + ';">🔁 5. Автозапуск (Xiaomi / POCO / Redmi)</span>' +
                    '<span style="font-size:11.5px;font-weight:800;padding:4px 10px;border-radius:20px;border:1px solid ' + (xi ? '#e3b341' : '#30363d') + ';background:' + (xi ? 'rgba(227,179,65,0.14)' : '#161b22') + ';color:' + (xi ? '#e3b341' : '#8b949e') + ';">' + badge + '</span>' +
                '</div>' +
                '<div style="font-size:13px;line-height:1.5;color:#c9d1d9;">' +
                    'Чтобы закреплённое уведомление в шторке <b>не пропадало</b>, когда ты смахиваешь Jenny Player из списка недавних программ.' +
                '</div>' +
            '</div>' +
            '<div style="background:#161b22;border:1px solid #30363d;border-left:3px solid ' + COLOR + ';border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px;font-size:12.8px;line-height:1.45;color:#e6edf3;">' +
                '<div style="font-weight:800;color:' + COLOR + ';font-size:13px;">Почему оно пропадает:</div>' +
                '<div>🧹 <b>Оболочка Xiaomi (MIUI / HyperOS)</b> при смахивании останавливает программу целиком — вместе со службой, которая держит уведомление и звук в фоне.</div>' +
                '<div>🔁 <b>С разрешением «Автозапуск»</b> телефон позволяет службе подняться заново, и уведомление возвращается само через секунду-другую.</div>' +
                '<div>🙅 <b>Программа не может включить его сама</b> и не может узнать, включено ли оно — так устроена оболочка. Включает только владелец телефона.</div>' +
            '</div>' +
            '<div style="background:#161b22;border:1px solid #30363d;border-left:3px solid #58a6ff;border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px;font-size:12.8px;line-height:1.45;color:#e6edf3;">' +
                '<div style="font-weight:800;color:#79c0ff;font-size:13px;">Что сделать (один раз):</div>' +
                '<div>1️⃣ Нажми кнопку ниже — откроется список «Автозапуск». Найди <b>Jenny Player</b> и включи переключатель.</div>' +
                '<div>2️⃣ Там же, в карточке программы: <b>«Контроль активности» → «Нет ограничений»</b> (кнопка «Фон 24/7» на шаге 2 делает похожее).</div>' +
                '<div>3️⃣ По желанию: в списке недавних программ зажми окно Jenny Player и нажми <b>замочек 🔒</b> — тогда «очистить всё» его не тронет.</div>' +
                '<div style="color:#8b949e;">Если после этого уведомление всё равно пропадает при смахивании — значит, эта версия оболочки останавливает программу жёстко, и изнутри программы это не обойти.</div>' +
            '</div>' +
            '<div style="padding-top:4px;">' +
                '<button type="button" id="onbAutostartBtnV444" onclick="window.openAutostartSettingsV444(event)" style="width:100%;padding:12px 14px;border-radius:11px;border:1px solid ' + (was ? '#3fb950' : COLOR) + ';background:' + (was ? 'rgba(63,185,80,0.16)' : 'rgba(247,120,186,0.16)') + ';color:' + (was ? '#3fb950' : COLOR) + ';font-size:13px;font-weight:900;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:8px;">' +
                    (was ? '🔁 Экран автозапуска уже открывали (открыть ещё раз)' : '🔁 Открыть экран «Автозапуск»') +
                '</button>' +
            '</div>';
    }

    var prevRender = window.renderOnboardingPageV165;
    if (typeof prevRender !== 'function') return;
    window.renderOnboardingPageV165 = function(pageIdx) {
        var p = Math.max(0, Math.min(TOTAL - 1, Number(pageIdx) || 0));
        var res;
        if (p === MY_PAGE) {
            // старая функция рисует рамку и свою последнюю страницу; затем её содержимое заменяется пятой страницей
            res = prevRender.call(this, MY_PAGE - 1);
            try {
                if (window._onbStateV165) window._onbStateV165.page = MY_PAGE;
                var body = document.getElementById('onbPageBodyV165');
                var foot = document.getElementById('onbFooterBarV165');
                var holder = document.getElementById('onbPinnedPermsHolder');
                if (body) { body.innerHTML = pageHtml(); body.scrollTop = 0; }
                if (foot) foot.innerHTML = footerFinishHtml();
                if (holder) {
                    // кнопка — в закреплённую полосу над «Назад / Начать», как кнопки разрешений на шагах 1–3:
                    // её видно сразу, без прокрутки текста
                    holder.innerHTML = '';
                    var btnBlock = body && body.lastElementChild;
                    if (btnBlock && btnBlock.querySelector('#onbAutostartBtnV444')) {
                        btnBlock.style.paddingTop = '0';
                        holder.appendChild(btnBlock);
                        holder.style.display = 'flex';
                    } else {
                        holder.style.display = 'none';
                    }
                }
            } catch (e) {}
        } else {
            res = prevRender.call(this, p);
            try {
                if (p === MY_PAGE - 1) {
                    var foot2 = document.getElementById('onbFooterBarV165');
                    if (foot2) foot2.innerHTML = footerNextHtml(p);          // было: «Назад / 🚀 Начать»
                } else {
                    var foot3 = document.getElementById('onbFooterBarV165');
                    var cnt = foot3 && foot3.querySelector('div');
                    if (cnt && /\/\s*4\s*$/.test(cnt.textContent)) cnt.textContent = (p + 1) + ' / ' + TOTAL;
                }
            } catch (e) {}
        }
        try {
            var pills = document.getElementById('onbStepPillsV165');
            if (pills) pills.innerHTML = pillsHtml(p);
            var sub = document.getElementById('onbStepSubtitleV165');
            if (sub) {
                sub.textContent = (p === MY_PAGE)
                    ? 'Шаг 5 из 5 • Автозапуск: уведомление не пропадает'
                    : String(sub.textContent || '').replace(/из 4/, 'из ' + TOTAL);
            }
        } catch (e) {}
        return res;
    };
    try { Object.keys(prevRender).forEach(function(k) { window.renderOnboardingPageV165[k] = prevRender[k]; }); } catch (e) {}
})();
