/* ============================================================================
 * ui_hints_v422.js — Всплывающие подсказки нового вида и «отскок» передач Web API на форматах без потока
 *
 * Склейка:  /bundle_2_player.js, последний модуль списка JENNY_BUNDLE_PLAYER (player.py).
 * Внутри:   showToast (обёртка поверх прежних), showJennyHintV422, bounceWebGearIfUnsupportedV422
 * Подробно: FILES.md (карта файлов).
 * ============================================================================ */

/* ================= BEGIN [FIX-TOAST-V422] ПОДСКАЗКИ В ВЕРХНЕЙ ЗОНЕ ЭКРАНА =================
 * Причина: старая подсказка появлялась посреди экрана рядом с местом нажатия, закрывала список и кнопки
 * и исчезала через 3,2 секунды — прочитать длинный текст не успеть.
 * Теперь: подсказки показываются карточками в верхней зоне экрана (первые ~150 пикселей), держатся
 * 5,5–11 секунд (чем длиннее текст, тем дольше), снизу карточки бежит полоска оставшегося времени,
 * касание закрывает подсказку сразу. Одновременно видно не больше двух; повтор того же текста не плодит
 * карточки, а продлевает уже показанную.
 * Прежние функции showToast (ui_config.js и перевод в ui_lang.js) не удалены и продолжают вызываться:
 * они переводят текст, а эта обёртка забирает готовый текст и показывает его по-новому. */
;(function() {
    if (window._jennyHintsToastV422Installed) return;
    window._jennyHintsToastV422Installed = true;

    var MAX_VISIBLE = 2;
    var iconRx = null;
    try {
        iconRx = new RegExp('^\\s*((?:\\p{Extended_Pictographic}|\\p{Regional_Indicator})(?:\\uFE0F|\\u200D\\p{Extended_Pictographic}|[\\u{1F3FB}-\\u{1F3FF}])*)\\s*', 'u');
    } catch (e) { iconRx = null; }

    function ensureStyle() {
        if (document.getElementById('jennyToastStyleV422')) return;
        var st = document.createElement('style');
        st.id = 'jennyToastStyleV422';
        st.textContent = [
            '#jennyToastBoxV422{position:fixed;left:0;right:0;top:calc(env(safe-area-inset-top,0px) + 6px);max-height:144px;',
            'display:flex;flex-direction:column;align-items:center;gap:6px;overflow:hidden;pointer-events:none;',
            'z-index:2147483646;padding:0 8px;box-sizing:border-box;}',
            '.jenny-toast-v422{position:relative;display:flex;align-items:center;gap:10px;box-sizing:border-box;',
            'width:max-content;max-width:min(96vw,520px);min-width:180px;min-height:42px;padding:8px 14px 10px 9px;',
            'border-radius:15px;overflow:hidden;pointer-events:auto;flex-shrink:0;',
            'background:linear-gradient(180deg,rgba(30,35,46,0.97),rgba(12,15,21,0.97));',
            'border:1px solid rgba(255,255,255,0.10);',
            'box-shadow:0 10px 26px rgba(0,0,0,0.65),inset 0 1px 0 rgba(255,255,255,0.07);',
            'color:#e6edf3;font-size:13px;font-weight:600;line-height:1.36;letter-spacing:0.1px;',
            'opacity:0;transform:translateY(-14px) scale(0.97);',
            'transition:opacity .22s ease,transform .26s cubic-bezier(.2,.9,.3,1.2);',
            '-webkit-tap-highlight-color:transparent;}',
            '.jenny-toast-v422.show{opacity:1;transform:translateY(0) scale(1);}',
            '.jenny-toast-v422.pulse{transform:translateY(0) scale(1.03);}',
            '.jenny-toast-v422 .jt-ico{flex:0 0 28px;width:28px;height:28px;border-radius:50%;display:flex;align-items:center;',
            'justify-content:center;font-size:15px;line-height:1;background:var(--jt-tint);',
            'box-shadow:inset 0 0 0 1px var(--jt-color);}',
            '.jenny-toast-v422 .jt-txt{flex:1 1 auto;min-width:0;text-align:left;white-space:normal;word-break:break-word;',
            'overflow-wrap:anywhere;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:4;overflow:hidden;}',
            '#jennyToastBoxV422.multi .jt-txt{-webkit-line-clamp:2;}',
            '.jenny-toast-v422 .jt-bar{position:absolute;left:0;bottom:0;height:2.5px;width:100%;background:var(--jt-color);',
            'opacity:0.9;transform-origin:left center;transform:scaleX(1);}',
            '.jenny-toast-v422.k-info{--jt-color:var(--border-accent,#7341be);--jt-tint:rgba(115,65,190,0.22);}',
            '.jenny-toast-v422.k-ok{--jt-color:var(--accent-green,#3fb950);--jt-tint:rgba(63,185,80,0.20);}',
            '.jenny-toast-v422.k-warn{--jt-color:#f85149;--jt-tint:rgba(248,81,73,0.20);}',
            '.jenny-toast-v422.k-wait{--jt-color:var(--accent-gold,#e3b341);--jt-tint:rgba(227,179,65,0.20);}'
        ].join('');
        (document.head || document.documentElement).appendChild(st);
    }

    function ensureBox() {
        var box = document.getElementById('jennyToastBoxV422');
        if (!box) {
            box = document.createElement('div');
            box.id = 'jennyToastBoxV422';
        }
        if (document.body && box.parentNode !== document.body) document.body.appendChild(box);
        return box;
    }

    function kindOf(text) {
        if (/^\s*(⚠|❌|⛔|🚫|🔒|❗|🛑)/.test(text) || /ошибк|не удалось|не работает|недоступ|error|failed/i.test(text)) return 'warn';
        if (/^\s*(✅|✔|💾|🔓|🎉)/.test(text)) return 'ok';
        if (/^\s*(⏳|⌛|🔄|📥|⬇)/.test(text)) return 'wait';
        return 'info';
    }

    function closeToast(el) {
        if (!el || el._closedV422) return;
        el._closedV422 = true;
        clearTimeout(el._hideTimerV422);
        el.classList.remove('show');
        setTimeout(function() {
            try { el.remove(); } catch (e) {}
            var box = document.getElementById('jennyToastBoxV422');
            if (box) box.classList.toggle('multi', box.children.length > 1);
        }, 260);
    }

    function armTimer(el, ms) {
        clearTimeout(el._hideTimerV422);
        var bar = el.querySelector('.jt-bar');
        if (bar) {
            bar.style.transition = 'none';
            bar.style.transform = 'scaleX(1)';
            void bar.offsetWidth;   // даём браузеру заметить начальное положение полоски
            bar.style.transition = 'transform ' + ms + 'ms linear';
            bar.style.transform = 'scaleX(0)';
        }
        el._hideTimerV422 = setTimeout(function() { closeToast(el); }, ms);
    }

    // Показать подсказку нового вида. text — готовый (уже переведённый) текст.
    window.showJennyHintV422 = function(text) {
        text = String(text == null ? '' : text).trim();
        if (!text || !document.body) return null;
        var ms = Math.max(5500, Math.min(11000, 5000 + text.length * 55));
        // [FIX-SYSTEM-ZONES-V423] Если приложение умеет показывать подсказку в верхней чёрной зоне экрана (она вне
        // страницы, её рисует MainActivity.java) — показываем там. Иначе (альбомная ориентация, оверлей, старая
        // сборка, компьютер) — карточкой на самой странице, как ниже.
        try {
            if (window.AndroidBridge && typeof window.AndroidBridge.showTopHintV423 === 'function'
                && window.AndroidBridge.showTopHintV423(text, kindOf(text), ms)) {
                return null;
            }
        } catch (e) {}
        ensureStyle();
        var box = ensureBox();

        // Тот же текст уже на экране: продлеваем, а не добавляем вторую карточку
        for (var i = 0; i < box.children.length; i++) {
            var ex = box.children[i];
            if (ex._textV422 === text && !ex._closedV422) {
                armTimer(ex, ms);
                ex.classList.add('pulse');
                setTimeout((function(n) { return function() { n.classList.remove('pulse'); }; })(ex), 160);
                return ex;
            }
        }

        var icon = '💬';
        var body = text;
        if (iconRx) {
            var m = text.match(iconRx);
            if (m && m[1] && text.length > m[0].length) { icon = m[1]; body = text.slice(m[0].length); }
        }

        var el = document.createElement('div');
        el.className = 'jenny-toast-v422 k-' + kindOf(text);
        el._textV422 = text;
        var ico = document.createElement('div'); ico.className = 'jt-ico'; ico.textContent = icon;
        var txt = document.createElement('div'); txt.className = 'jt-txt'; txt.textContent = body;
        var bar = document.createElement('div'); bar.className = 'jt-bar';
        el.appendChild(ico); el.appendChild(txt); el.appendChild(bar);
        el.addEventListener('click', function(e) {
            if (e && e.stopPropagation) e.stopPropagation();
            closeToast(el);
        });

        box.insertBefore(el, box.firstChild);
        // Лишние (самые старые) убираем сразу, чтобы всё помещалось в верхней зоне
        var alive = [];
        for (var k = 0; k < box.children.length; k++) if (!box.children[k]._closedV422) alive.push(box.children[k]);
        for (var j = MAX_VISIBLE; j < alive.length; j++) {
            alive[j]._closedV422 = true;
            clearTimeout(alive[j]._hideTimerV422);
            try { alive[j].remove(); } catch (e2) {}
        }
        box.classList.toggle('multi', box.children.length > 1);

        setTimeout(function() { el.classList.add('show'); armTimer(el, ms); }, 15);
        return el;
    };

    var prevShowToast = window.showToast;
    window.showToast = function(msg, ev) {
        var text = String(msg == null ? '' : msg);
        // Прежняя цепочка переводит текст и создаёт старую подсказку — забираем из неё готовый текст и убираем её.
        try {
            if (typeof prevShowToast === 'function') {
                prevShowToast.apply(this, arguments);
                var olds = document.querySelectorAll('.custom-toast');
                if (olds.length) {
                    var t = olds[olds.length - 1].innerText || olds[olds.length - 1].textContent;
                    if (t) text = t;
                    for (var i = 0; i < olds.length; i++) { try { olds[i].remove(); } catch (e) {} }
                }
            }
        } catch (e) {}
        try {
            window.showJennyHintV422(text);
        } catch (e) {}
    };
    window.showToast._v422 = true;
})();
/* ================= END [FIX-TOAST-V422] ================= */


/* ================= BEGIN [FIX-WEBGEAR-BOUNCE-V422] 3-я И 4-я ПЕРЕДАЧИ ОТСКАКИВАЮТ НА 1-ю НА .XFLAC/.WV/.APE/.ALAC =================
 * Причина: 3-я и 4-я передачи (Web API) играют звук встроенным проигрывателем браузера, которому нужен адрес
 * файла. Для .xflac, .wv, .ape и .alac плеер адрес ему не даёт (звук распаковывается в память и играется своим
 * движком), поэтому на этих форматах 3-я и 4-я давали тишину. Решение пользователя (15.12.2026): передача
 * «втыкается», но через полсекунды сама отскакивает на 1-ю с подсказкой. На остальных форматах всё по-прежнему. */
;(function() {
    if (window._jennyWebGearBounceV422Installed) return;
    window._jennyWebGearBounceV422Installed = true;

    var UNSUPPORTED_RX = /\.(xflac|wv|ape|alac)$/i;
    var pendingTimer = null;
    var resumeSnap = null;   // [FIX-WEBGEAR-RESUME-V429] { sec, playing, track } на момент включения 3-й/4-й

    function takeResumeSnap() {
        var name = String(window.currentPlayingTrack || '');
        if (!name || !UNSUPPORTED_RX.test(name) || isWebGear(curGear())) return;   // снимок только с рабочей передачи
        var sec = (typeof window.getTruePlaybackTimeV74_2 === 'function') ? window.getTruePlaybackTimeV74_2() : NaN;
        resumeSnap = {
            sec: sec,
            track: name,
            playing: !window._userPausedV75_2 && Boolean(
                window.isStudioPlaying || typeof window._WaitingForRamPieceAtSecV264 === 'number' || window._resumeWhenRamPieceReadyV420
            )
        };
    }

    // Старые модули по таймеру проверяют свои метки на функции (например playTrack._v245Hooked) и, не найдя,
    // оборачивают её повторно. Поэтому обёртка наследует все метки прежней функции.
    function inheritMarks(wrapper, prev) {
        try { Object.keys(prev).forEach(function(k) { wrapper[k] = prev[k]; }); } catch (e) {}
        return wrapper;
    }

    function curGear() { return (window.appConfig && window.appConfig.gearKeyV66) || 'jbuf-lock'; }
    function isWebGear(g) { return g === 'web-lock' || g === 'web-shift'; }
    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }

    function doBounce(trackName, fromGear, soft) {
        var ext = (String(trackName || '').match(/\.([a-z0-9]+)$/i) || ['', ''])[1].toUpperCase();
        var num = (fromGear === 'web-shift') ? '4' : '3';
        // [FIX-WEBGEAR-RESUME-V429] Замечание пользователя (16.12.2026): после отскока музыка замолкала, и это
        // выглядело как сбой, а не как задуманное поведение. Причина: 3-я/4-я останавливает игру из памяти, а при
        // возврате на 1-ю движок видел «никто не играет» и сам не запускался. Теперь место и признак «играло»
        // запоминаются в момент включения 3-й/4-й (resumeSnap), и после отскока трек продолжается с того же места.
        var snap = resumeSnap;
        resumeSnap = null;
        var canResume = Boolean(snap && snap.playing && snap.track === String(window.currentPlayingTrack || '') && !window._userPausedV75_2);
        var prevFlag = window._resumingFromUserPlayV232;
        if (canResume) window._resumingFromUserPlayV232 = true;
        // [FIX-GEAR-FADE-V431] просьба пользователя (16.12.2026): «чуть затухания и нарастания, чтоб не дёргано
        // переключался». Звук после отскока входит плавно (0,18 с), а не включается сразу на полную.
        try { if (soft && canResume && typeof window.jennyOutputDipV431 === 'function') window.jennyOutputDipV431(0.004, 0.04, 0.18); } catch (e) {}
        // [FIX-PREFER-WEBAPI-V431] метка «передачу сменил не человек, а плеер» — см. блок в конце файла
        window._autoGearChangeV431 = true;
        try {
            if (typeof window.setGearboxStateV66 === 'function') window.setGearboxStateV66('jbuf-lock');
            if (snap && snap.track === String(window.currentPlayingTrack || '') && isFinite(snap.sec)) {
                if (typeof window.seekDeckAToExactSecondV371 === 'function') window.seekDeckAToExactSecondV371(snap.sec);
                if (canResume && typeof window.syncMasterPlaybackEngineV59 === 'function') window.syncMasterPlaybackEngineV59(false);
            }
        } catch (e) {
        } finally {
            window._autoGearChangeV431 = false;
            if (canResume) window._resumingFromUserPlayV232 = prevFlag;
        }
        try { if (typeof navigator.vibrate === 'function') navigator.vibrate([18, 40, 18]); } catch (e) {}
        if (typeof window.showToast === 'function') {
            var prefer = (typeof window.isPreferWebApiV431 === 'function') && window.isPreferWebApiV431();   // [FIX-PREFER-WEBAPI-V431]
            window.showToast(tr(
                '↩️ ' + num + '-я передача (Web API) не работает с форматом .' + ext + (prefer ? ' — временно включена 1-я, Web API вернётся на подходящем треке' : ' — включена 1-я'),
                '↩️ Gear ' + num + ' (Web API) does not work with .' + ext + ' files — ' + (prefer ? '1st gear for now, Web API returns on a supported track' : 'switched to 1st')
            ));
        }
    }

    // delayMs > 0 — рычаг успевает «воткнуться» и потом отскакивает; 0 — сразу (перед запуском трека).
    window.bounceWebGearIfUnsupportedV422 = function(trackName, delayMs) {
        var name = String(trackName || window.currentPlayingTrack || '');
        var g = curGear();
        if (!isWebGear(g) || !UNSUPPORTED_RX.test(name)) return false;
        if (!delayMs) {
            if (pendingTimer) { clearTimeout(pendingTimer); pendingTimer = null; }
            doBounce(name, g);
            return true;
        }
        if (pendingTimer) return true;
        pendingTimer = setTimeout(function() {
            pendingTimer = null;
            var gNow = curGear();
            var nameNow = String(window.currentPlayingTrack || name);
            if (isWebGear(gNow) && UNSUPPORTED_RX.test(nameNow)) doBounce(nameNow, gNow, true);
        }, delayMs);
        return true;
    };

    // 1) Пользователь включил 3-ю/4-ю на таком треке
    var prevSetGear = window.setGearboxStateV66;
    if (typeof prevSetGear === 'function') {
        var gearCallSeq = 0;
        window.setGearboxStateV66 = function(gearKey) {
            var seq = ++gearCallSeq, self = this, args = arguments;
            try { if (isWebGear(gearKey)) takeResumeSnap(); } catch (e) {}   // [FIX-WEBGEAR-RESUME-V429] до остановки звука
            // [FIX-GEAR-FADE-V431] Человек включил 3-ю/4-ю на треке, который Web API не играет: звук сейчас оборвётся.
            // Чтобы он не обрывался рывком, сначала за 0,04 с уводим громкость, и только потом переключаем передачу.
            // Если за эти 0,045 с придёт другая команда смены передачи — отложенная отменяется (выигрывает последняя).
            var softCut = false;
            try {
                softCut = !window._autoGearChangeV431 && isWebGear(gearKey) && !isWebGear(curGear()) && resumeSnap && resumeSnap.playing
                    && resumeSnap.track === String(window.currentPlayingTrack || '') && typeof window.jennyOutputDipV431 === 'function'
                    && window.jennyOutputDipV431(0.04, 0.03, 0.03);
            } catch (e) { softCut = false; }
            if (softCut) {
                setTimeout(function() {
                    if (seq !== gearCallSeq) return;
                    try { prevSetGear.apply(self, args); } catch (e) {}
                    try { window.bounceWebGearIfUnsupportedV422(null, 480); } catch (e) {}
                }, 45);
                return;
            }
            var res = prevSetGear.apply(this, arguments);
            try { if (isWebGear(gearKey)) window.bounceWebGearIfUnsupportedV422(null, 480); } catch (e) {}
            return res;
        };
        inheritMarks(window.setGearboxStateV66, prevSetGear);
    }

    // 2) 3-я/4-я уже включена, и запускается трек такого формата — переключаемся до запуска
    var prevPlayTrack = window.playTrack;
    if (typeof prevPlayTrack === 'function') {
        window.playTrack = function(filename) {
            try { window.bounceWebGearIfUnsupportedV422(filename, 0); } catch (e) {}
            return prevPlayTrack.apply(this, arguments);
        };
        inheritMarks(window.playTrack, prevPlayTrack);
    }

    // 3) Приложение открылось с сохранённой 3-й/4-й и таким треком
    setTimeout(function() { try { window.bounceWebGearIfUnsupportedV422(null, 0); } catch (e) {} }, 2500);
})();
/* ================= END [FIX-WEBGEAR-BOUNCE-V422] ================= */


/* ================= BEGIN [FIX-PREFER-WEBAPI-V431] ГАЛОЧКА «ПРЕДПОЧИТАТЬ WEB API» =================
 * Просьба пользователя (16.12.2026). Человек сам поставил 3-ю или 4-ю передачу (Web API). Попадается трек,
 * который Web API не играет (.xflac, .wv, .ape, .alac) — плеер ставит 1-ю передачу (это делает блок выше).
 *   Галочка ВЫКЛЮЧЕНА (по умолчанию): 1-я передача остаётся насовсем. Ничего не запоминается и не проверяется.
 *   Галочка ВКЛЮЧЕНА: плеер помнит, какую передачу Web API выбрал человек, и перед запуском следующего трека,
 *     который Web API играть умеет, ставит её обратно. Проверка — одна строка в момент запуска трека; таймеров
 *     и постоянного слежения нет. Если человек сам переключил передачу рукой — его выбор главнее, память стирается.
 * Хранится в localStorage: jenny_prefer_webapi_v431 ('1'/'0') и jenny_prefer_webapi_state_v431 (только при включённой). */
;(function() {
    if (window._jennyPreferWebV431Installed) return;
    window._jennyPreferWebV431Installed = true;

    var KEY = 'jenny_prefer_webapi_v431', STATE_KEY = 'jenny_prefer_webapi_state_v431';
    var UNSUPPORTED_RX = /\.(xflac|wv|ape|alac)$/i;
    var st = { wanted: '', parked: false };     // wanted — выбранная человеком передача Web API; parked — «временно стоим на 1-й»

    function isWebGear(g) { return g === 'web-lock' || g === 'web-shift'; }
    function curGear() { return (window.appConfig && window.appConfig.gearKeyV66) || 'jbuf-lock'; }
    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function prefOn() { try { return localStorage.getItem(KEY) === '1'; } catch (e) { return false; } }
    function save() {
        try {
            if (prefOn()) localStorage.setItem(STATE_KEY, JSON.stringify(st));
            else localStorage.removeItem(STATE_KEY);
        } catch (e) {}
    }
    function inheritMarks(wrapper, prev) {
        try { Object.keys(prev).forEach(function(k) { wrapper[k] = prev[k]; }); } catch (e) {}
        return wrapper;
    }
    window.isPreferWebApiV431 = prefOn;
    window._preferWebStateV431 = function() { return { on: prefOn(), wanted: st.wanted, parked: st.parked }; };   // для проверки в отладчике

    try {
        if (prefOn()) {
            var saved = JSON.parse(localStorage.getItem(STATE_KEY) || 'null');
            if (saved && isWebGear(saved.wanted)) { st.wanted = saved.wanted; st.parked = Boolean(saved.parked); }
        }
    } catch (e) {}

    // 1) Смена передачи: рукой — запоминаем/стираем выбор; плеером на 1-ю — помечаем «временно».
    var prevSetGear = window.setGearboxStateV66;
    if (typeof prevSetGear === 'function') {
        window.setGearboxStateV66 = function(gearKey) {
            try {
                if (prefOn()) {
                    if (!window._autoGearChangeV431) {
                        st.wanted = isWebGear(gearKey) ? gearKey : '';
                        st.parked = false;
                        save();
                    } else if (gearKey === 'jbuf-lock') {
                        if (!st.wanted && isWebGear(curGear())) st.wanted = curGear();
                        if (st.wanted) { st.parked = true; save(); }
                    }
                }
            } catch (e) {}
            return prevSetGear.apply(this, arguments);
        };
        inheritMarks(window.setGearboxStateV66, prevSetGear);
    }

    // 2) Запуск трека: если стоим на 1-й «временно», а этот трек Web API играть умеет — возвращаем Web API до запуска.
    var prevPlayTrack = window.playTrack;
    if (typeof prevPlayTrack === 'function') {
        window.playTrack = function(filename) {
            try {
                if (st.parked && st.wanted && prefOn() && filename && !UNSUPPORTED_RX.test(String(filename))) {
                    var back = st.wanted;
                    st.parked = false;
                    save();
                    if (curGear() === 'jbuf-lock' && typeof window.setGearboxStateV66 === 'function') {
                        window._autoGearChangeV431 = true;
                        try { window.setGearboxStateV66(back); } finally { window._autoGearChangeV431 = false; }
                        if (typeof window.showToast === 'function') {
                            var num = (back === 'web-shift') ? '4' : '3';
                            window.showToast(tr('↪️ Этот трек Web API играет — возвращена ' + num + '-я передача',
                                                'ℹ️ Web API can play this track — gear ' + num + ' is back'));
                        }
                    }
                }
            } catch (e) { window._autoGearChangeV431 = false; }
            return prevPlayTrack.apply(this, arguments);
        };
        inheritMarks(window.playTrack, prevPlayTrack);
    }

    // 3) Галочка в настройках
    window.onTogglePreferWebApiV431 = function(checked, ev) {
        var on = Boolean(checked);
        try { localStorage.setItem(KEY, on ? '1' : '0'); } catch (e) {}
        st.wanted = (on && isWebGear(curGear())) ? curGear() : '';
        st.parked = false;
        save();
        if (typeof window.showToast === 'function') {
            window.showToast(on
                ? tr('🌐 Web API в приоритете: на неподходящем формате временно включится 1-я передача, потом Web API вернётся сам',
                     '🌐 Web API preferred: unsupported formats use gear 1 temporarily, then Web API comes back')
                : tr('🌐 Приоритет Web API выключен: на неподходящем формате включится 1-я передача и останется',
                     '🌐 Web API preference off: an unsupported format switches to gear 1 for good'), ev);
        }
    };
    function ensureRow() {
        var cb = document.getElementById('cfg_preferWebApiV431');
        if (cb) { if (cb.checked !== prefOn()) cb.checked = prefOn(); return true; }
        var anchor = document.getElementById('row_showYtSlotBtnV427') || document.getElementById('row_enableSpacesPluginV264')
            || document.getElementById('row_autoResumeDownloadsV264');
        if (!anchor || !anchor.parentElement) return false;
        var row = document.createElement('div');
        row.className = 'setting-row';
        row.id = 'row_preferWebApiV431';
        row.style.cssText = 'border:none; padding-bottom:10px; background:var(--bg-setting-box); padding:10px; border-radius:6px; margin-bottom:15px; border-left:3px solid #58a6ff;';
        row.innerHTML = '<label class="toggle-label" style="color:#e6edf3; font-weight:bold;">' +
            '<input type="checkbox" id="cfg_preferWebApiV431" onchange="if(window.onTogglePreferWebApiV431) window.onTogglePreferWebApiV431(this.checked, event)"> ' +
            '🌐 Предпочитать Web API (3-я/4-я передача): на форматах, которые он не играет, временно включать 1-ю и возвращать Web API обратно</label>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        row.querySelector('input').checked = prefOn();
        return true;
    }
    // строка настроек создаётся другими модулями не сразу — пробуем несколько раз в первые секунды и перестаём
    try { ensureRow(); } catch (e) {}
    [700, 2200, 5200, 12500].forEach(function(ms) { setTimeout(function() { try { ensureRow(); } catch (e) {} }, ms); });
})();
/* ================= END [FIX-PREFER-WEBAPI-V431] ================= */
