/* [JENNY-FILE-INFO] ui_handover_v430.js
 * Что здесь: [FIX-SEAMLESS-HANDOVER-V430] Передача эстафеты «штатный проигрыватель → игра из памяти» без рывка.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщение пользователя 16.12.2026: «играет несжатый, потом дёрг, и потом дальше поёт»):
 *   MP3/FLAC/OGG и другие обычные форматы сначала звучат через штатный проигрыватель <audio> (он стартует сразу),
 *   а когда трек распакован в память, звук переключается на память. Переключение делалось так:
 *     1) место старта бралось из player.currentTime — это число грубое и запаздывает на десятки миллисекунд;
 *     2) пока движок готовил буфер, <audio> продолжал играть, и взятое место успевало устареть;
 *     3) «сторож одного источника» (начало ui_reverse.js) глушил <audio> мгновенно, без плавности.
 *   В сумме — повтор или пропуск кусочка звука и щелчок.
 * Как теперь:
 *   — в момент запуска звука из памяти берётся то, что РЕАЛЬНО звучит из <audio> прямо сейчас (последние ~170 мс),
 *     и это место отыскивается в распакованном треке с точностью до отсчёта;
 *   — память включается чуть в будущем (через 35 мс) ровно с того отсчёта, до которого <audio> доиграет к этому
 *     мгновению, и в то же мгновение <audio> плавно уводится в ноль, а память плавно входит (12 мс);
 *   — если место найти не удалось (тишина, скорость не 1.0, реверс) — берётся свежая оценка и более длинный
 *     перелив (45 мс), чтобы стык не щёлкал.
 * Ничего не следит постоянно: вся работа происходит один раз, в момент запуска звука из памяти.
 * Карта всех файлов: FILES.md в корне репозитория.
 */
;(function installSeamlessHandoverV430() {
    if (window._handoverV430Installed) return;
    window._handoverV430Installed = true;

    var LEAD_SEC = 0.035;       // на сколько вперёд планируется переключение
    var XF_EXACT = 0.012;       // перелив, когда место найдено точно
    var XF_LOOSE = 0.045;       // перелив, когда место оценено приблизительно
    var PATTERN = 4096;         // сколько последних отсчётов <audio> ищем в треке
    var SEARCH_SEC = 0.7;       // на сколько секунд в обе стороны от оценки ищем

    var gate = null;            // состояние «крана» штатного проигрывателя
    var analyser = null;
    var inflight = null;        // идущая сейчас передача эстафеты
    window._handoverLastV430 = null;

    function getPlayer() { return document.getElementById('audioPlayer'); }
    // [FIX-HANDOVER-LEAD-V432] Запас по времени перед запланированным стартом. Сообщение с телефона (17.12.2026):
    // mp3 на 1-й передаче всё ещё «дёргается», хотя на стенде стык ровный. Отличие телефона: звуковая карта
    // забирает звук большими порциями (десятки–сотни мс), и звук просчитывается вперёд рывками. Если старт
    // назначен ближе, чем длина такой порции, он может оказаться «в прошлом» — источник стартует с опозданием,
    // и место уезжает на это опоздание. Поэтому запас теперь не меньше полутора порций (ctx.baseLatency).
    function leadSec(minSec) {
        var c = window.audioCtx, bl = (c && isFinite(c.baseLatency)) ? c.baseLatency : 0;
        return Math.min(0.25, Math.max(minSec, bl * 1.5 + 0.01));
    }
    function stubAudible() {
        var p = getPlayer();
        return Boolean(p && !p.paused && !p.ended && p.currentSrc && p.readyState >= 2);
    }

    // ---------- «кран» штатного проигрывателя (htmlGain) ----------
    // Старый код глушит <audio> записью htmlGain.gain.value = 0 в десятках мест и всегда ДО запуска памяти.
    // Здесь такая запись задерживается до конца текущего шага программы: если следом запускается память —
    // глушение выполняется по расписанию, одновременно с её началом; если нет — выполняется как обычно.
    function installGate() {
        var hg = window.htmlGain, ctx = window.audioCtx;
        if (!hg || !hg.gain || !ctx) return;
        if (gate && gate.param === hg.gain) return;
        var param = hg.gain;
        var desc = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(param), 'value');
        if (!desc || !desc.set || !desc.get) return;
        var st = { param: param, desc: desc, logical: desc.get.call(param), pending: false, until: 0 };
        try {
            Object.defineProperty(param, 'value', {
                configurable: true,
                get: function() { return st.logical; },
                set: function(v) {
                    v = Number(v);
                    var c = window.audioCtx;
                    if (v < 0.5) {
                        if (c && c.currentTime < st.until) { st.logical = v; return; }       // уже запланировано
                        if (st.logical >= 0.5 && stubAudible()) {
                            st.logical = v;
                            st.pending = true;
                            setTimeout(flushPendingMute, 0);
                            return;
                        }
                    } else {
                        st.until = 0;
                        inflight = null;
                    }
                    st.logical = v;
                    st.pending = false;
                    try { param.cancelScheduledValues(0); } catch (e) {}
                    desc.set.call(param, v);
                }
            });
        } catch (e) { return; }
        gate = st;
        // [FIX-HANDOVER-MIDTRACK-V431] при смене передачи движок пересобирает звуковую цепь и отцепляет от «крана»
        // всё подряд, в том числе анализатор и датчик этого модуля — после чего они слушали тишину. Возвращаем их.
        try {
            var hgDisc = hg.disconnect;
            hg.disconnect = function() {
                var r = hgDisc.apply(this, arguments);
                if (arguments.length === 0) {
                    try { if (analyser) hg.connect(analyser); } catch (e) {}
                    try { if (tapNode) hg.connect(tapNode); } catch (e) {}
                }
                return r;
            };
        } catch (e) {}
        try {
            analyser = ctx.createAnalyser();
            analyser.fftSize = 8192;
            analyser.smoothingTimeConstant = 0;
            hg.connect(analyser);
        } catch (e) { analyser = null; }
    }
    function flushPendingMute() {
        if (!gate || !gate.pending) return;
        gate.pending = false;
        setTap(false);
        var c = window.audioCtx;
        try {
            gate.param.cancelScheduledValues(0);
            if (c) {
                gate.param.setValueAtTime(gate.desc.get.call(gate.param), c.currentTime);
                gate.param.linearRampToValueAtTime(0, c.currentTime + 0.006);
            } else {
                gate.desc.set.call(gate.param, 0);
            }
        } catch (e) { try { gate.desc.set.call(gate.param, 0); } catch (e2) {} }
    }

    // ---------- «датчик»: последние отсчёты <audio> с точной меткой времени ----------
    // Маленький обработчик в звуковом потоке. Включается ТОЛЬКО на время, пока трек звучит через штатный
    // проигрыватель в ожидании памяти (от старта трека до передачи эстафеты), и сам выключается после неё.
    var tapNode = null, tapSnap = null, tapOn = false, tapOffTimer = null, tapLoading = false;
    var TAP_SRC = "class JennyTapV430 extends AudioWorkletProcessor{constructor(){super();this.on=false;this.buf=new Float32Array(8192);this.w=0;this.n=0;" +
        "this.fresh=0;this.port.onmessage=e=>{this.on=!!(e.data&&e.data.on);this.fresh=0;this.n=0;};}" +
        "process(inputs){if(!this.on)return true;const inp=inputs[0];const L=inp&&inp[0];if(!L)return true;const R=inp[1]||L;const b=this.buf;let w=this.w;" +
        "for(let i=0;i<L.length;i++){b[w]=(L[i]+R[i])*0.5;w=(w+1)&8191;}this.w=w;this.n+=L.length;this.fresh+=L.length;" +
        "if(this.n>=1024&&this.fresh>=4096){this.n=0;const out=new Float32Array(4096);let r=(w-4096)&8191;for(let i=0;i<4096;i++){out[i]=b[r];r=(r+1)&8191;}" +
        "this.port.postMessage({end:currentFrame+L.length,d:out},[out.buffer]);}return true;}}registerProcessor('jenny-tap-v430',JennyTapV430);";
    // [FIX-TAP-NO-WORKLET] старый датчик на AudioWorklet оставлен ниже под другим именем, но больше не вызывается.
    function ensureTapWorkletV430() {
        var ctx = window.audioCtx, hg = window.htmlGain;
        if (tapNode || tapLoading || !ctx || !hg || !ctx.audioWorklet || typeof AudioWorkletNode !== 'function') return;
        tapLoading = true;
        try {
            var url = URL.createObjectURL(new Blob([TAP_SRC], { type: 'application/javascript' }));
            ctx.audioWorklet.addModule(url).then(function() {
                try {
                    var n = new AudioWorkletNode(ctx, 'jenny-tap-v430', { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 2, channelCountMode: 'explicit' });
                    n.port.onmessage = function(e) { if (tapOn && e.data) tapSnap = { endFrame: e.data.end, data: e.data.d }; };
                    hg.connect(n);
                    n.connect(ctx.destination);      // выход датчика пустой (тишина); подключение нужно, чтобы он работал
                    tapNode = n;
                    if (tapOn) n.port.postMessage({ on: true });
                } catch (e) {}
                tapLoading = false;
            }, function() { tapLoading = false; });
        } catch (e) { tapLoading = false; }
    }
    // [FIX-TAP-NO-WORKLET] Новый датчик — без AudioWorklet.
    // Причина (замеры на телефоне 18.12.2026): стоит странице ОДИН раз подключить узел AudioWorklet, и браузер
    // до перезагрузки страницы переносит всю обработку звука в отдельный поток «Realtime AudioWorklet». На горячем
    // телефоне (ядра урезаны до 0.9 ГГц) этот поток то не успевает, то навёрстывает: часы звука шли x0.87…x1.08,
    // слышно как хруст и «то обгоняет, то отстаёт». Отключение узла после стыка не помогает (опыт 5-секундными окнами:
    // подключён x1.05, отключён x1.10). Без узла — x0.99…1.02 и чисто.
    // Теперь датчик — ScriptProcessor (обычный поток страницы), подключается ТОЛЬКО пока tapOn и отключается после.
    // Точная метка времени: во второй канал датчика подаётся «метроном» — щелчок каждые TAP_TICK отсчётов,
    // запущенный в известный отсчёт. По положению щелчка в куске точно известно, к какому отсчёту часов кусок
    // относится; задержка самого ScriptProcessor (на телефоне она «плавает» на 128 отсчётов) так не мешает.
    var TAP_BS = 2048, TAP_TICK = 1024, spTap = null;
    function dropTap() {
        var t = spTap;
        spTap = null; tapNode = null;
        if (!t) return;
        try { t.sp.onaudioprocess = null; } catch (e) {}
        try { t.tick.stop(); } catch (e) {}
        try { t.tick.disconnect(); } catch (e) {}
        try { window.htmlGain && window.htmlGain.disconnect(t.merger); } catch (e) {}
        try { t.merger.disconnect(); } catch (e) {}
        try { t.sp.disconnect(); } catch (e) {}
    }
    function ensureTap() {
        var ctx = window.audioCtx, hg = window.htmlGain;
        if (spTap || !ctx || !hg || typeof ctx.createScriptProcessor !== 'function') return;
        try {
            var sr = ctx.sampleRate;
            var merger = ctx.createChannelMerger(2);           // вход 0: звук <audio> (сведён в моно 0.5·(L+R)), вход 1: метроном
            var sp = ctx.createScriptProcessor(TAP_BS, 2, 1);
            var tb = ctx.createBuffer(1, TAP_TICK, sr);
            tb.getChannelData(0)[0] = 1;
            // метроном создаётся конструктором, а не createBufferSource(): ту обёртывают «сторож одного источника»
            // и эстафета — они приняли бы метроном за трек (на стенде так и вышло: эстафета выключала датчик)
            var tick = new AudioBufferSourceNode(ctx, { buffer: tb, loop: true });
            var when = ctx.currentTime + 0.02;
            var tickF0 = Math.round(when * sr);
            var ring = new Float32Array(8192), w = 0, filled = 0;
            sp.onaudioprocess = function(e) {
                try { e.outputBuffer.getChannelData(0).fill(0); } catch (e0) {}
                if (!tapOn || spTap !== st) return;
                var L = e.inputBuffer.getChannelData(0), K = e.inputBuffer.getChannelData(1), n = L.length;
                var ti = -1;
                for (var i = 0; i < n; i++) { if (K[i] > 0.5) { ti = i; break; } }
                for (var j = 0; j < n; j++) { ring[w] = L[j]; w = (w + 1) & 8191; }
                filled += n;
                if (ti < 0) return;                            // метроном ещё не дошёл — метки нет, ждём следующий кусок
                var rough = Math.round(e.playbackTime * sr) - n + 128 - (n - ti);   // грубо: отсчёт щелчка
                var k = Math.round((rough - tickF0) / TAP_TICK);
                if (k < 0) return;
                var endFrame = tickF0 + k * TAP_TICK + (n - ti);
                if (filled < 4096) return;
                var out = new Float32Array(4096), r = (w - 4096) & 8191;
                for (var q = 0; q < 4096; q++) { out[q] = ring[r]; r = (r + 1) & 8191; }
                tapSnap = { endFrame: endFrame, data: out };
            };
            hg.connect(merger, 0, 0);
            tick.connect(merger, 0, 1);
            merger.connect(sp);
            sp.connect(ctx.destination);                       // выход пустой (нули); подключение нужно, чтобы датчик работал
            tick.start(when);
            var st = { sp: sp, merger: merger, tick: tick };
            spTap = st;
            tapNode = merger;                                  // чтобы «кран» (см. hg.disconnect выше) переподключал датчик
        } catch (e) { dropTap(); }
    }
    function setTap(on, autoOffMs) {
        tapOn = Boolean(on);
        if (!tapOn) tapSnap = null;
        if (tapOffTimer) { clearTimeout(tapOffTimer); tapOffTimer = null; }
        if (tapOn) {
            ensureTap();
            tapOffTimer = setTimeout(function() { setTap(false); }, autoOffMs || 90000);
        } else {
            dropTap();                                         // [FIX-TAP-NO-WORKLET] ничего не висит в звуковой цепи после стыка
        }
    }
    function isRamGearNow() {
        var g = (window.appConfig && window.appConfig.gearKeyV66) || 'jbuf-lock';
        return g === 'jbuf-lock' || g === 'jbuf-shift' || g === 'vinyl-shift';
    }
    // Событие «штатный проигрыватель заиграл»: если включена передача с игрой из памяти — впереди эстафета.
    function onStubPlaying() {
        try {
            installGate();
            if (gate && isRamGearNow() && stubAudible() && gate.logical >= 0.5) setTap(true);
        } catch (e) {}
    }
    function bindPlayerEvents() {
        var p = getPlayer();
        if (!p || p._tapBoundV430) return;
        p._tapBoundV430 = true;
        p.addEventListener('playing', onStubPlaying);
        p.addEventListener('pause', function() { setTap(false); });
        p.addEventListener('ended', function() { setTap(false); });
    }
    window.jennyHandoverArmV430 = onStubPlaying;   // зовётся и при смене передачи (см. ui_hints_v422.js)

    // ---------- поиск места: что звучит из <audio> прямо сейчас ----------
    function locate(buf, guessSec) {
        var ctx = window.audioCtx;
        if (!analyser || !ctx || !buf) return null;
        var sr = buf.sampleRate;
        // [FIX-SEAMLESS-HANDOVER-V430] Образец с точной меткой времени — от «датчика» в звуковом потоке (см. ниже).
        // Проверено на стенде: снимок обычного анализатора иногда отстаёт от часов на пакет звуковой карты
        // (на стенде ровно 504 отсчёта = 11 мс), и стык уезжал на эту величину. Анализатор оставлен запасным.
        var pat, tRef, exactRef = false;
        if (tapSnap && tapSnap.data && tapSnap.data.length >= PATTERN && (ctx.currentTime - tapSnap.endFrame / sr) < 0.3
            && (ctx.currentTime - tapSnap.endFrame / sr) > -0.05) {
            pat = tapSnap.data.subarray(tapSnap.data.length - PATTERN);
            tRef = tapSnap.endFrame / ctx.sampleRate;
            exactRef = true;
        } else {
            var data = new Float32Array(analyser.fftSize);
            tRef = ctx.currentTime;
            analyser.getFloatTimeDomainData(data);
            pat = data.subarray(data.length - PATTERN);
        }
        var eP = 0, i;
        for (i = 0; i < PATTERN; i++) eP += pat[i] * pat[i];
        if (eP / PATTERN < 1e-5) return null;                        // тишина — искать нечего

        var span = Math.floor(SEARCH_SEC * sr);
        var guess = Math.floor(guessSec * sr);
        var r0 = Math.max(0, guess - span - PATTERN);
        var r1 = Math.min(buf.length, guess + span);
        var rl = r1 - r0;
        if (rl < PATTERN + 64) return null;
        // анализатор сводит стерео в моно как (Л+П)/2 — сравниваем с таким же сведением трека
        var reg = new Float32Array(rl);
        var nCh = Math.min(2, buf.numberOfChannels);
        for (var c = 0; c < nCh; c++) {
            var ch = buf.getChannelData(c).subarray(r0, r1);
            for (i = 0; i < rl; i++) reg[i] += ch[i] / nCh;
        }
        // грубо: каждый 4-й отсчёт (усреднённый); запоминаем три лучших места, затем каждое проверяем точно —
        // так одиночный ложный пик на грубом шаге не уводит стык в сторону.
        var D = 4, pl = PATTERN / D, rd = Math.floor(rl / D);
        var pd = new Float32Array(pl), regd = new Float32Array(rd), k, s;
        for (i = 0; i < pl; i++) { s = 0; for (k = 0; k < D; k++) s += pat[i * D + k]; pd[i] = s / D; }
        for (i = 0; i < rd; i++) { s = 0; for (k = 0; k < D; k++) s += reg[i * D + k]; regd[i] = s / D; }
        var tops = [], lag, e, cc;
        var eRun = 0;
        for (i = 0; i < pl; i++) eRun += regd[i] * regd[i];
        for (lag = 0; lag + pl <= rd; lag++) {
            if (lag > 0) eRun += regd[lag + pl - 1] * regd[lag + pl - 1] - regd[lag - 1] * regd[lag - 1];
            s = 0;
            for (i = 0; i < pl; i++) s += pd[i] * regd[lag + i];
            cc = s / Math.sqrt(Math.max(1e-12, eRun));
            if (tops.length < 3 || cc > tops[tops.length - 1].c) {
                var near = -1;
                for (k = 0; k < tops.length; k++) if (Math.abs(tops[k].l - lag) <= 6) near = k;
                if (near >= 0) { if (cc > tops[near].c) tops[near] = { l: lag, c: cc }; }
                else tops.push({ l: lag, c: cc });
                tops.sort(function(x, y) { return y.c - x.c; });
                if (tops.length > 3) tops.length = 3;
            }
        }
        var fineBest = -Infinity, fineL = 0;
        for (k = 0; k < tops.length; k++) {
            var lo = Math.max(0, tops[k].l * D - 3 * D), hi = Math.min(rl - PATTERN, tops[k].l * D + 3 * D);
            for (lag = lo; lag <= hi; lag++) {
                s = 0; e = 0;
                for (i = 0; i < PATTERN; i++) { s += pat[i] * reg[lag + i]; e += reg[lag + i] * reg[lag + i]; }
                cc = s / Math.sqrt(Math.max(1e-12, e * eP));
                if (cc > fineBest) { fineBest = cc; fineL = lag; }
            }
        }
        // конец образца соответствует моменту tRef звуковых часов
        return { posSec: (r0 + fineL + PATTERN) / sr, tRef: tRef, conf: fineBest, exactRef: exactRef };
    }

    // ---------- план передачи эстафеты для запускаемого источника ----------
    function makePlan(node, when, offset) {
        var ctx = window.audioCtx;
        var now = ctx.currentTime;
        // Вторая подряд команда «старт», пока первая передача ещё идёт: продолжаем по тому же расписанию.
        if (inflight && now < inflight.startWhen + inflight.xf && inflight.buf === node.buffer) {
            var sw2 = Math.max(now + 0.004, inflight.startWhen);
            return {
                startWhen: sw2, xf: inflight.xf, aligned: inflight.aligned, conf: inflight.conf, cont: true,
                offset: inflight.override ? (inflight.offset + (sw2 - inflight.startWhen)) : offset, override: inflight.override
            };
        }
        if (!gate) return null;
        var realVal = gate.desc.get.call(gate.param);
        var audible = stubAudible() && (gate.pending || (gate.logical >= 0.5 && realVal >= 0.5));
        if (!audible) return null;

        var p = getPlayer();
        var startWhen = Math.max(Number(when) || 0, now) + leadSec(LEAD_SEC);
        var plan = { startWhen: startWhen, xf: XF_LOOSE, aligned: false, conf: 0, offset: offset, override: false };
        var sb = window.studioBuffer, nb = node.buffer;
        var isRev = Boolean(window.isReversed || (window.scrubState && window.scrubState.isPhysicallyReversed));
        var rate = (node.playbackRate && node.playbackRate.value) || 1;
        var sameTrackBuf = Boolean(sb && nb && nb.sampleRate === sb.sampleRate && Math.abs(nb.length - sb.length) <= 64 && nb.duration > 2);
        if (!isRev && sameTrackBuf && Math.abs(rate - 1) < 1e-6 && Math.abs((p.playbackRate || 1) - 1) < 1e-6) {
            var m = null;
            var tLoc0 = (window.performance && performance.now) ? performance.now() : 0;
            try { m = locate(nb, p.currentTime); } catch (e) { m = null; }
            plan.locMs = Math.round(((window.performance && performance.now) ? performance.now() : 0) - tLoc0);
            plan.tapAgeMs = (m && m.exactRef) ? Math.round((ctx.currentTime - m.tRef) * 1000) : -1;
            // [FIX-HANDOVER-LATE-START-V431] Поиск места сам занимает время (на стенде 10–35 мс, на телефоне может
            // быть больше). Раньше момент переключения назначался ДО поиска и к запуску успевал пройти — память
            // стартовала с опозданием на эту величину (стенд: 504–1529 отсчётов). Назначаем его заново, после поиска.
            now = ctx.currentTime;
            startWhen = Math.max(Number(when) || 0, now) + leadSec(LEAD_SEC);
            plan.startWhen = startWhen;
            if (m && m.conf >= 0.85) {
                plan.offset = m.posSec + (startWhen - m.tRef);
                plan.aligned = true;
                plan.xf = XF_EXACT;
                plan.conf = m.conf;
                plan.override = true;
                plan.exactRef = Boolean(m.exactRef);
            } else {
                // место не найдено: хотя бы свежая оценка вместо устаревшей
                var est = p.currentTime + (startWhen - now);
                if (isFinite(est) && Math.abs(est - (Number(offset) || 0)) < 3) { plan.offset = est; plan.override = true; }
                plan.conf = m ? m.conf : 0;
            }
            plan.offset = Math.max(0, Math.min(nb.duration - 0.05, plan.offset));
        }
        // [FIX-HANDOVER-NO-LEAD-V431] Если место запуска оставлено движку (скорость не 1.0, задом наперёд, длинный
        // трек, играющий «окнами»), то и момент запуска не сдвигаем: движок сам планирует следующие окна встык
        // по звуковым часам, и сдвиг первого окна на 35 мс дал бы наложение на второе. Перелив при этом остаётся.
        if (!plan.override) plan.startWhen = Math.max(Number(when) || 0, ctx.currentTime);
        return plan;
    }

    // ---------- [FIX-HANDOVER-MIDTRACK-V431] эстафета посреди песни (Web API → J-Buf), когда «датчик» выключен ----------
    // Причина (стенд 16.12.2026): при переключении с Web API на J-Buf посреди трека датчик не работает (он
    // включается только на старте трека), стыковка шла по запасному анализатору и промахивалась на ~57 мс.
    // Теперь в этом случае запуск памяти откладывается на мгновение (обычно 60–120 мс, предел 300 мс): датчик
    // включается, штатный проигрыватель всё это время продолжает звучать, и как только датчик дал свежий образец —
    // память стартует ровно в стык. Датчик после этого снова выключается. Ничего постоянно не работает.
    function tapFresh() {
        var ctx = window.audioCtx;
        if (!tapSnap || !tapSnap.data || !ctx) return false;
        var age = ctx.currentTime - tapSnap.endFrame / ctx.sampleRate;
        return age < 0.12 && age > -0.05;
    }
    function shouldDefer(node) {
        var ctx = window.audioCtx;
        // [FIX-TAP-NO-WORKLET] датчик теперь ScriptProcessor — проверяем его, а не AudioWorklet
        if (!gate || !ctx || typeof ctx.createScriptProcessor !== 'function' || node._deferDoneV431 || node._deferV431) return false;
        if (inflight && ctx.currentTime < inflight.startWhen + inflight.xf) return false;
        if (tapFresh()) return false;
        var realVal = gate.desc.get.call(gate.param);
        if (!(stubAudible() && (gate.pending || (gate.logical >= 0.5 && realVal >= 0.5)))) return false;
        var p = getPlayer();
        return wholeTrackNode(node) && Math.abs((p.playbackRate || 1) - 1) < 1e-6;
    }
    function deferStart(node, when, offset, dur) {
        var ctx = window.audioCtx, t0 = ctx.currentTime, tries = 0;
        var d = { cancelled: false };
        node._deferV431 = d;
        gate.pending = false;                 // глушение штатного проигрывателя придержано до стыка
        gate.until = t0 + 0.5;
        setTap(true);
        var prevStop = node.stop;
        node.stop = function() {              // движок передумал (пауза, перемотка, другая передача) раньше стыка
            if (node._deferV431 === d && !d.cancelled) {
                d.cancelled = true;
                node._deferV431 = null;
                setTap(false);
                gate.until = 0;
                if (gate.logical < 0.5) { try { gate.param.cancelScheduledValues(0); gate.desc.set.call(gate.param, 0); } catch (e) {} }
                return;
            }
            return prevStop.apply(this, arguments);
        };
        (function wait() {
            if (d.cancelled) return;
            tries++;
            if (!tapFresh() && tries < 15) { setTimeout(wait, 20); return; }
            node._deferV431 = null;
            node._deferDoneV431 = true;
            node.stop = prevStop;
            gate.until = 0;
            if (window.studioSourceNode !== node || !window.isStudioPlaying) {      // за это время заиграло что-то другое
                setTap(false);
                if (gate.logical < 0.5 && window.isStudioPlaying) { try { gate.param.cancelScheduledValues(0); gate.desc.set.call(gate.param, 0); } catch (e) {} }
                return;
            }
            gate.pending = true;              // «штатный ещё звучит, глушить в момент стыка»
            var off2 = (Number(offset) || 0) + (ctx.currentTime - t0);
            try {
                if (dur !== undefined) node.start(0, off2, dur); else node.start(0, off2);
            } catch (e) { flushPendingMute(); }
        })();
    }

    // ---------- [FIX-SEAMLESS-RESTART-V431] перезапуск «память → память» (смена передачи) без скачка ----------
    // Причина (стенд 16.12.2026): при смене передачи движок останавливает играющий источник и запускает новый
    // с места «по часам», а реальный запуск происходит на несколько десятков миллисекунд позже/раньше —
    // место прыгало на 30–60 мс. Здесь запоминается, когда и с какого отсчёта стартовал играющий источник;
    // если новый запускается почти с того же места (значит, это не перемотка, а перезапуск), он начинает ровно
    // с продолжения старого, в тот же миг старый плавно уходит (перелив 15 мс).
    // Работает только на скорости 1.0, вперёд и когда оба источника — весь трек целиком; иначе всё по-старому.
    var lastStart = null;      // { node, startWhen, offset, len, track }
    var RESTART_XF = 0.015;
    var SOFT_STOP = 0.03;
    function wholeTrackNode(node) {
        var sb = window.studioBuffer, nb = node.buffer;
        var rate = (node.playbackRate && node.playbackRate.value) || 1;
        var isRev = Boolean(window.isReversed || (window.scrubState && window.scrubState.isPhysicallyReversed));
        return Boolean(!isRev && sb && nb && nb.sampleRate === sb.sampleRate && Math.abs(nb.length - sb.length) <= 64
            && nb.duration > 2 && Math.abs(rate - 1) < 1e-6 && !node._isHorizonWindowV71);
    }
    function makeRestartPlan(node, when, offset) {
        var ctx = window.audioCtx, ls = lastStart;
        window._restartWhyV431 = 'нет играющего источника';
        if (!ls || !ls.node || ls.node === node || ls.ended) return null;
        window._restartWhyV431 = 'старый уже остановлен';
        var softAlive = ls.softUntil && ctx.currentTime < ls.softUntil - 0.004;                                // старый ещё затухает
        if (!softAlive && (ls.softUntil || !window._activeBufferSourcesV71 || !window._activeBufferSourcesV71.has(ls.node))) return null;   // старый уже остановлен
        window._restartWhyV431 = 'другой трек / не целый трек / скорость не 1';
        if (ls.track !== (window.currentPlayingTrack || '') || !wholeTrackNode(node)) return null;
        if (Math.abs(node.buffer.length - ls.len) > 64) return null;
        var now = ctx.currentTime;
        var startWhen = Math.max(Number(when) || 0, now) + leadSec(softAlive ? 0.006 : 0.025);   // [FIX-HANDOVER-LEAD-V432]
        var predicted = ls.offset + (startWhen - ls.startWhen);
        window._restartWhyV431 = 'перемотка: ' + predicted.toFixed(4) + ' против ' + offset;
        if (!isFinite(predicted) || Math.abs(predicted - (Number(offset) || 0)) > 0.06) return null;          // это перемотка
        window._restartWhyV431 = '';
        if (predicted >= node.buffer.duration - 0.1) return null;
        return { startWhen: startWhen, offset: predicted, oldNode: ls.node };
    }

    // ---------- [FIX-HANDOVER-REPORT-V432] отчёт о стыке подсказкой на экране (для разбора на телефоне) ----------
    // На стенде стык ровный, на телефоне — нет, а заглянуть внутрь телефона нельзя. Поэтому через 3 с после стыка
    // показывается одна строка: чем найдено место, насколько уверенно, сколько длился поиск, какой был запас,
    // частота и порция звуковой карты, сколько раз движок перезапускал звук за эти 3 с.
    // Включается галочкой в настройках «Отчёт о стыке» (jenny_handover_report_v432); сейчас по умолчанию включена.
    var REPORT_KEY = 'jenny_handover_report_v432';
    function reportOn() { try { return localStorage.getItem(REPORT_KEY) !== '0'; } catch (e) { return false; } }
    var reportTimer = null;
    function scheduleReport() {
        if (!reportOn() || reportTimer) return;
        var startsBefore = startCount, trackAt = window.currentPlayingTrack || '';
        reportTimer = setTimeout(function() {
            reportTimer = null;
            try {
                var h = window._handoverLastV430, c = window.audioCtx;
                if (!h || !c || h.restart || trackAt !== (window.currentPlayingTrack || '') || typeof window.showToast !== 'function') return;
                var kind = h.aligned ? (h.exactRef ? 'датчик' : 'анализатор') : 'оценка';
                window.showToast('🔧 стык: ' + kind + ' ' + h.conf + ' | поиск ' + h.locMs + 'мс | возраст ' + h.tapAgeMs + 'мс | запас ' + h.marginMs +
                    'мс | ' + c.sampleRate + 'Гц порция ' + Math.round((c.baseLatency || 0) * 1000) + 'мс выход ' + Math.round((c.outputLatency || 0) * 1000) +
                    'мс | запусков ' + (startCount - startsBefore) + ' | сдвиг ' + Math.round((h.offset - h.engineOffset) * 1000) + 'мс');
            } catch (e) {}
        }, 3000);
    }
    window.onToggleHandoverReportV432 = function(checked) {
        try { localStorage.setItem(REPORT_KEY, checked ? '1' : '0'); } catch (e) {}
    };
    function ensureReportRow() {
        var cb = document.getElementById('cfg_handoverReportV432');
        if (cb) { cb.checked = reportOn(); return; }
        var anchor = document.getElementById('row_preferWebApiV431') || document.getElementById('row_showYtSlotBtnV427') || document.getElementById('row_enableSpacesPluginV264');
        if (!anchor || !anchor.parentElement) return;
        var row = document.createElement('div');
        row.className = 'setting-row';
        row.id = 'row_handoverReportV432';
        row.style.cssText = 'border:none; padding-bottom:10px; background:var(--bg-setting-box); padding:10px; border-radius:6px; margin-bottom:15px; border-left:3px solid #8b949e;';
        row.innerHTML = '<label class="toggle-label" style="color:#e6edf3; font-weight:bold;">' +
            '<input type="checkbox" id="cfg_handoverReportV432" onchange="if(window.onToggleHandoverReportV432) window.onToggleHandoverReportV432(this.checked)"> ' +
            '🔧 Отчёт о стыке (для отладки): через 3 с после перехода на игру из памяти показывать строку с цифрами</label>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        row.querySelector('input').checked = reportOn();
    }
    [900, 2600, 5600, 13000].forEach(function(ms) { setTimeout(function() { try { ensureReportRow(); } catch (e) {} }, ms); });

    // Плавный вход источника: между ним и его точкой подключения ставится регулятор громкости 0 → 1.
    function attachFadeGain(node, ctx, now, startWhen, xf, origConnect) {
        try {
            if (!node._destV430) return;
            var g = ctx.createGain();
            if (xf > 0) {
                g.gain.setValueAtTime(0, now);
                g.gain.setValueAtTime(0, startWhen);
                g.gain.linearRampToValueAtTime(1, startWhen + xf);
            }
            try { node.disconnect(node._destV430); } catch (e) { try { node.disconnect(); } catch (e2) {} }
            origConnect.call(node, g);
            g.connect(node._destV430);
            node._fadeGainV431 = g;
        } catch (e) {}
    }
    // короткий журнал последних запусков (30 строк) — только для разбора на стенде/в отладчике
    var startCount = 0;
    function logStart(kind, when, offset) {
        startCount++;
        try {
            var L = window._startLogV431 || (window._startLogV431 = []);
            L.push([Math.round(window.audioCtx.currentTime * 44100), kind, Math.round(when * 44100), Math.round(offset * 44100)]);
            if (L.length > 30) L.shift();
        } catch (e) {}
    }
    function rememberStart(node, startWhen, offset) {
        logStart(node._startKindV431 || 'обычный', startWhen, offset);
        var rec = { node: node, startWhen: startWhen, offset: offset, len: node.buffer ? node.buffer.length : 0, track: window.currentPlayingTrack || '', ended: false };
        lastStart = rec;
        // [FIX-SOFT-STOP-V431] «чуть затухания»: когда движок обрывает играющий источник (пауза, перемотка, смена
        // передачи), звук не рубится в ту же секунду, а уходит за 30 мс. Если следом тут же стартует продолжение
        // (смена передачи) — makeRestartPlan переделывает это затухание в ровный перелив.
        // Движок перед stop() всегда снимает onended, так что запоздавшая на 35 мс остановка ничего не запускает.
        try {
            if (node._fadeGainV431 && !node._rawStopV431) {
                var rawStop = node.stop;
                node._rawStopV431 = rawStop;
                node.stop = function(t) {
                    var cx = window.audioCtx;
                    try {
                        if (!(Number(t) > 0) && cx && !rec.ended && !rec.softUntil && lastStart === rec && cx.currentTime > rec.startWhen + 0.02 && cx.state === 'running') {
                            var nw = cx.currentTime, gp = this._fadeGainV431.gain;
                            gp.cancelScheduledValues(0);
                            gp.setValueAtTime(1, nw);
                            gp.linearRampToValueAtTime(0, nw + SOFT_STOP);
                            rec.softUntil = nw + SOFT_STOP;
                            return rawStop.call(this, nw + SOFT_STOP + 0.005);
                        }
                    } catch (e) {}
                    return rawStop.apply(this, arguments);
                };
                // после stop() движок местами сразу отцепляет источник — тогда затухание обрывалось бы тишиной;
                // пока звук уходит, отцепление откладывается до его конца
                var rawDisc = node.disconnect;
                node.disconnect = function() {
                    var cx = window.audioCtx, self = this, args = arguments;
                    if (cx && rec.softUntil && cx.currentTime < rec.softUntil) {
                        setTimeout(function() { try { rawDisc.apply(self, args); } catch (e) {} }, Math.ceil((rec.softUntil - cx.currentTime) * 1000) + 25);
                        return;
                    }
                    return rawDisc.apply(this, arguments);
                };
            }
        } catch (e) {}
        try { node.addEventListener('ended', function() { rec.ended = true; }); } catch (e) {}
    }
    // часы трека — на точное место (движок выставляет их по своей приблизительной оценке сразу после start)
    function fixClockLater(nodeRef, sw, off) {
        setTimeout(function() {
            var clk = window._studioClockV74_1;
            if (clk && window.studioSourceNode === nodeRef) {
                clk.startCtxTime = sw;
                clk.startTrackSec = off;
                clk.lastKnownSec = off;
            }
        }, 0);
    }

    function patchContext() {
        var AC = window.AudioContext || window.webkitAudioContext;
        if (!AC || AC.prototype._jennyHandoverV430) return;
        // «сторож одного источника» из ui_reverse.js должен быть уже установлен — оборачиваем его, а не наоборот
        if (!AC.prototype._jennyGuardedV71) return;
        AC.prototype._jennyHandoverV430 = true;
        var prevCreate = AC.prototype.createBufferSource;
        AC.prototype.createBufferSource = function() {
            var ctxRef = this;
            var node = prevCreate.apply(this, arguments);
            var guardedStart = node.start;
            var origConnect = node.connect;
            node.connect = function(dest) {
                if (!node._destV430 && dest && arguments.length === 1) node._destV430 = dest;
                return origConnect.apply(this, arguments);
            };
            node.start = function(when, offset, dur) {
                var plan = null;
                try {
                    if (ctxRef === window.audioCtx && !(window.videoDeckV131 && ctxRef === window.videoDeckV131.ctx)) {
                        installGate();
                        if (shouldDefer(node)) { deferStart(node, when, offset, dur); return; }   // [FIX-HANDOVER-MIDTRACK-V431]
                        plan = makePlan(node, when, offset);
                    }
                } catch (e) { plan = null; }
                if (!plan) {
                    // [FIX-SEAMLESS-RESTART-V431] не эстафета от <audio>; может быть, перезапуск «память → память»
                    var rp = null;
                    try {
                        if (ctxRef === window.audioCtx && !(window.videoDeckV131 && ctxRef === window.videoDeckV131.ctx)) rp = makeRestartPlan(node, when, offset);
                    } catch (e) { rp = null; }
                    if (rp) {
                        var cx = ctxRef, nw = cx.currentTime, old = rp.oldNode;
                        try {
                            // старый источник: вынимаем из-под «сторожа» (он оборвал бы его сразу) и плавно уводим сами
                            window._activeBufferSourcesV71.delete(old);
                            old.onended = null;
                            if (lastStart && lastStart.node === old) lastStart.softUntil = rp.startWhen + RESTART_XF;
                            if (old._fadeGainV431) {
                                old._fadeGainV431.gain.cancelScheduledValues(0);
                                old._fadeGainV431.gain.setValueAtTime(1, nw);
                                old._fadeGainV431.gain.setValueAtTime(1, rp.startWhen);
                                old._fadeGainV431.gain.linearRampToValueAtTime(0, rp.startWhen + RESTART_XF);
                                (old._rawStopV431 || old.stop).call(old, rp.startWhen + RESTART_XF + 0.005);
                            } else {
                                (old._rawStopV431 || old.stop).call(old, rp.startWhen);
                            }
                            setTimeout(function() { try { old.disconnect(); } catch (e) {} }, 400);   // к этому времени старый уже отзвучал
                        } catch (e) {}
                        attachFadeGain(node, cx, nw, rp.startWhen, RESTART_XF, origConnect);
                        window._handoverLastV430 = { restart: true, at: Math.round(rp.startWhen * 1000) / 1000, offset: Math.round(rp.offset * 100000) / 100000, engineOffset: offset };
                        node._startKindV431 = 'перезапуск';
                        var r2 = (dur !== undefined) ? guardedStart.call(this, rp.startWhen, rp.offset, dur) : guardedStart.call(this, rp.startWhen, rp.offset);
                        rememberStart(node, rp.startWhen, rp.offset);
                        fixClockLater(node, rp.startWhen, rp.offset);
                        return r2;
                    }
                    try {
                        // обычный запуск целого трека из памяти: ставим регулятор (сразу на полную), чтобы потом уметь мягко увести
                        if (ctxRef === window.audioCtx && wholeTrackNode(node)) attachFadeGain(node, ctxRef, ctxRef.currentTime, ctxRef.currentTime, 0, origConnect);
                    } catch (e) {}
                    var r0 = guardedStart.apply(this, arguments);
                    try {
                        if (ctxRef === window.audioCtx && wholeTrackNode(node)) {
                            rememberStart(node, Math.max(Number(when) || 0, ctxRef.currentTime), Number(offset) || 0);
                        }
                    } catch (e) {}
                    return r0;
                }

                var ctx = ctxRef, now = ctx.currentTime;
                try {
                    gate.pending = false;
                    gate.logical = 0;
                    gate.until = plan.startWhen + plan.xf + 0.05;
                    // <audio>: звучит до самого момента переключения, затем плавно в ноль
                    gate.param.cancelScheduledValues(0);
                    gate.param.setValueAtTime(1, now);
                    gate.param.setValueAtTime(1, plan.startWhen);
                    gate.param.linearRampToValueAtTime(0, plan.startWhen + plan.xf);
                    // память: плавно входит в то же мгновение
                    attachFadeGain(node, ctx, now, plan.startWhen, plan.xf, origConnect);
                } catch (e) {}
                setTap(false);        // эстафета передана — датчик больше не нужен
                inflight = {
                    startWhen: plan.startWhen, xf: plan.xf, aligned: plan.aligned, conf: plan.conf,
                    offset: plan.offset, override: plan.override, buf: node.buffer
                };
                window._handoverLastV430 = {
                    aligned: plan.aligned, conf: Math.round(plan.conf * 1000) / 1000, at: Math.round(plan.startWhen * 1000) / 1000,
                    offset: Math.round(plan.offset * 100000) / 100000, engineOffset: offset, exactRef: Boolean(plan.exactRef), cont: Boolean(plan.cont), xfMs: plan.xf * 1000, stubSec: Math.round(getPlayer().currentTime * 1000) / 1000,
                    locMs: plan.locMs, tapAgeMs: plan.tapAgeMs, marginMs: Math.round((plan.startWhen - ctx.currentTime) * 1000)
                };
                node._startKindV431 = (plan.cont ? 'эстафета-повтор' : 'эстафета') + (plan.aligned ? (plan.exactRef ? '/датчик' : '/анализатор') : '/оценка');
                var res = (dur !== undefined)
                    ? guardedStart.call(this, plan.startWhen, plan.offset, dur)
                    : guardedStart.call(this, plan.startWhen, plan.offset);
                if (plan.override) fixClockLater(node, plan.startWhen, plan.offset);
                try { if (!plan.cont) scheduleReport(); } catch (e) {}
                try { if (wholeTrackNode(node)) rememberStart(node, plan.startWhen, Number(plan.offset) || 0); } catch (e) {}
                return res;
            };
            return node;
        };
    }

    // ---------- [FIX-WEB-TO-JBUF-POS-V431] возврат с Web API на игру из памяти посреди песни ----------
    // Причина (стенд 16.12.2026, воспроизводится и без этого модуля): пока трек играет штатный проигрыватель
    // (3-я/4-я передача), «часы памяти» стоят на месте, где память играла в последний раз. При возврате на 1-ю/2-ю/R
    // движок брал место с этих стоящих часов — звук отскакивал назад на столько секунд, сколько играл Web API.
    // Перед сменой передачи часы подводятся к настоящему месту штатного проигрывателя. Заодно включается датчик,
    // чтобы стык получился точным. Работает один раз в момент смены передачи.
    var prevSetGearH = window.setGearboxStateV66;
    if (typeof prevSetGearH === 'function' && !prevSetGearH._v431Pos) {
        var gearWrapH = function(gearKey) {
            try {
                var isRevH = Boolean(window.isReversed || (window.scrubState && window.scrubState.isPhysicallyReversed));
                if ((gearKey === 'jbuf-lock' || gearKey === 'jbuf-shift' || gearKey === 'vinyl-shift') && stubAudible() && !window.isStudioPlaying && !isRevH) {
                    var pH = getPlayer(), clkH = window._studioClockV74_1;
                    if (clkH && isFinite(pH.currentTime)) {
                        clkH.lastKnownSec = pH.currentTime;
                        clkH.startTrackSec = pH.currentTime;
                        clkH.startCtxTime = window.audioCtx ? window.audioCtx.currentTime : 0;
                        clkH.trackName = window.currentPlayingTrack || '';
                    }
                    installGate();
                    if (gate && gate.logical >= 0.5) setTap(true);
                }
            } catch (e) {}
            return prevSetGearH.apply(this, arguments);
        };
        try { Object.keys(prevSetGearH).forEach(function(k) { gearWrapH[k] = prevSetGearH[k]; }); } catch (e) {}
        gearWrapH._v431Pos = true;
        window.setGearboxStateV66 = gearWrapH;
    }

    // ---------- [FIX-WEBGEAR-TIMER-V432] таймер стоял на 3-й/4-й передаче ----------
    // Сообщение пользователя (17.12.2026): на Web API после перемотки «таймер стоит». Воспроизведено на стенде, в том
    // числе без этого модуля: если трек уже распакован в память (начинал играть на 1-й/2-й), то на 3-й/4-й функция
    // «где мы сейчас» отдаёт не место штатного проигрывателя, а застывшие «часы памяти» (последнее место, где
    // играла память, либо точку перемотки). Теперь на 3-й/4-й место берётся у штатного проигрывателя — он там
    // и играет. Свежая перемотка (первые 0,45 с) и ожидание куска длинного трека обрабатываются по-старому.
    var prevTrueTime = window.getTruePlaybackTimeV74_2;
    if (typeof prevTrueTime === 'function' && !prevTrueTime._v432Web) {
        var trueTimeWrap = function() {
            try {
                var g = window.appConfig && window.appConfig.gearKeyV66;
                if ((g === 'web-lock' || g === 'web-shift') && !window.isStudioPlaying && !window._xflacPreviewNodeV264
                    && typeof window._WaitingForRamPieceAtSecV264 !== 'number'
                    && !(window._pendingSeekTargetV75 && (performance.now() - window._pendingSeekTargetV75.ts < 450))) {
                    var p = getPlayer();
                    if (p && p.currentSrc && p.readyState >= 1 && !p.seeking && isFinite(p.currentTime)) {
                        var clk = window._studioClockV74_1;
                        if (clk && !clk.active && clk.trackName === (window.currentPlayingTrack || '')) clk.lastKnownSec = p.currentTime;
                        return p.currentTime;
                    }
                }
            } catch (e) {}
            return prevTrueTime.apply(this, arguments);
        };
        try { Object.keys(prevTrueTime).forEach(function(k) { trueTimeWrap[k] = prevTrueTime[k]; }); } catch (e) {}
        trueTimeWrap._v432Web = true;
        window.getTruePlaybackTimeV74_2 = trueTimeWrap;
    }

    // ---------- [FIX-DIRECT-MEDIA-SWITCH-V434] выключатель «прямой отдачи с диска» + отчёт о сбое Web API ----------
    // Сообщение пользователя (17.12.2026): на 3-й/4-й передаче после перемотки тишина и стоит таймер, opus не
    // играет вовсе. На стенде (страница + Python-сервер, без Java-перехватчика) всё это работает, в том числе
    // перемотка пальцем. Единственный слой, которого на стенде нет, — перехват /api/media/ в MainActivity.java.
    // 1) Галочка в настройках выключает перехват (jenny_direct_media_v434, по умолчанию включён, как было).
    // 2) Если штатный проигрыватель выдал ошибку или после перемотки не заиграл за 3 с — одна строка-подсказка
    //    с тем, что он сам сообщает о причине. Слушатели событий стоят на <audio> постоянно, но ничего не делают,
    //    пока нет ошибки/перемотки; таймер заводится только на 3 с после перемотки.
    var DIRECT_KEY = 'jenny_direct_media_v434';
    function directOn() { try { return localStorage.getItem(DIRECT_KEY) !== '0'; } catch (e) { return true; } }
    function applyDirect() {
        try {
            if (window.AndroidBridge && typeof window.AndroidBridge.setDirectMediaEnabledV434 === 'function') {
                window.AndroidBridge.setDirectMediaEnabledV434(directOn());
            }
        } catch (e) {}
    }
    window.onToggleDirectMediaV434 = function(checked, ev) {
        try { localStorage.setItem(DIRECT_KEY, checked ? '1' : '0'); } catch (e) {}
        applyDirect();
        if (typeof window.showToast === 'function') {
            window.showToast(checked ? '💽 Звук проигрывателю отдаётся напрямую с диска (как было). Подействует со следующего трека'
                                     : '💽 Звук проигрывателю отдаёт Python-сервер. Подействует со следующего трека', ev);
        }
    };
    function ensureDirectRow() {
        var cb = document.getElementById('cfg_directMediaV434');
        if (cb) { cb.checked = directOn(); return; }
        var anchor = document.getElementById('row_handoverReportV432') || document.getElementById('row_preferWebApiV431')
            || document.getElementById('row_showYtSlotBtnV427') || document.getElementById('row_enableSpacesPluginV264');
        if (!anchor || !anchor.parentElement) return;
        var row = document.createElement('div');
        row.className = 'setting-row';
        row.id = 'row_directMediaV434';
        row.style.cssText = 'border:none; padding-bottom:10px; background:var(--bg-setting-box); padding:10px; border-radius:6px; margin-bottom:15px; border-left:3px solid #8b949e;';
        row.innerHTML = '<label class="toggle-label" style="color:#e6edf3; font-weight:bold;">' +
            '<input type="checkbox" id="cfg_directMediaV434" onchange="if(window.onToggleDirectMediaV434) window.onToggleDirectMediaV434(this.checked, event)"> ' +
            '💽 Отдавать звук проигрывателю напрямую с диска (выключите для проверки Web API: тогда отдаёт Python-сервер)</label>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        row.querySelector('input').checked = directOn();
    }
    applyDirect();
    [1000, 2800, 5800, 13200].forEach(function(ms) { setTimeout(function() { try { applyDirect(); ensureDirectRow(); } catch (e) {} }, ms); });

    function rangesText(r) {
        var out = [];
        try { for (var i = 0; i < r.length && i < 3; i++) out.push(Math.round(r.start(i)) + '–' + Math.round(r.end(i))); } catch (e) {}
        return out.join(',') || 'нет';
    }
    function webReport(why) {
        try {
            if (!reportOn() || typeof window.showToast !== 'function') return;
            var p = getPlayer();
            if (!p) return;
            var err = p.error ? (p.error.code + ' ' + String(p.error.message || '').slice(0, 90)) : 'нет';
            var ext = String(window.currentPlayingTrack || '').split('.').pop();
            window.showToast('🔧 WebAPI ' + why + ' .' + ext + ' | ошибка: ' + err + ' | готов ' + p.readyState + ' сеть ' + p.networkState +
                ' | место ' + Math.round(p.currentTime) + ' из ' + Math.round(p.duration || 0) + ' | можно мотать: ' + rangesText(p.seekable) +
                ' | загружено: ' + rangesText(p.buffered) + ' | пауза ' + (p.paused ? 'да' : 'нет') + ' | диск ' + (directOn() ? 'да' : 'нет') +
                ' | звук на входе: ' + inputLevelText() + ' | кран ' + (gate ? gate.logical : '?') +
                ' | умеет opus: «' + p.canPlayType('audio/ogg; codecs=opus') + '» mp3: «' + p.canPlayType('audio/mpeg') + '»' +
                ' | ' + String(p.currentSrc || '').slice(0, 12));
        } catch (e) {}
    }
    // громкость того, что штатный проигрыватель отдаёт в звуковую цепь (по анализатору на «кране»)
    function inputLevelText() {
        try {
            if (!analyser) return '?';
            var a = new Float32Array(2048), e = 0;
            analyser.getFloatTimeDomainData(a);
            for (var i = 0; i < a.length; i++) e += a[i] * a[i];
            var rms = Math.sqrt(e / a.length);
            return rms < 1e-5 ? 'НЕТ' : ('есть ' + rms.toFixed(3));
        } catch (e2) { return '?'; }
    }
    var seekWatch = null, startWatch = null;
    function bindWebReport() {
        var p = getPlayer();
        if (!p || p._webReportV434) return;
        p._webReportV434 = true;
        p.addEventListener('error', function() { webReport('ошибка'); });
        // [FIX-HINT-COPY-V435] трек на 3-й/4-й не запустился за 5 с или идёт без звука — тоже отчёт
        p.addEventListener('loadstart', function() {
            if (startWatch) clearTimeout(startWatch);
            var g = window.appConfig && window.appConfig.gearKeyV66;
            if (g !== 'web-lock' && g !== 'web-shift') return;
            var trk = window.currentPlayingTrack || '';
            startWatch = setTimeout(function() {
                startWatch = null;
                var g2 = window.appConfig && window.appConfig.gearKeyV66;
                if (trk !== (window.currentPlayingTrack || '') || (g2 !== 'web-lock' && g2 !== 'web-shift') || window._userPausedV75_2) return;
                if (p.paused || p.readyState < 3 || p.currentTime < 0.5) webReport('не запустился');
                else if (inputLevelText() === 'НЕТ') webReport('идёт без звука');
            }, 5000);
        });
        p.addEventListener('seeking', function() {
            if (seekWatch) clearTimeout(seekWatch);
            var g = window.appConfig && window.appConfig.gearKeyV66;
            if (g !== 'web-lock' && g !== 'web-shift') return;
            var t0 = p.currentTime;
            seekWatch = setTimeout(function() {
                seekWatch = null;
                if (!p.paused && !p.ended && (p.seeking || p.readyState < 3 || Math.abs(p.currentTime - t0) < 0.3)) webReport('перемотка зависла');
            }, 3000);
        });
    }
    try { bindWebReport(); } catch (e) {}
    [1200, 4000].forEach(function(ms) { setTimeout(function() { try { bindWebReport(); } catch (e) {} }, ms); });

    patchContext();
    [150, 600, 2000].forEach(function(ms) { setTimeout(patchContext, ms); });
    // «Кран» должен стоять ДО первого запуска трека (иначе первое глушение пройдёт по-старому). Звуковая цепь
    // создаётся при первом касании/запуске, поэтому пробуем несколько раз и прекращаем, как только получилось.
    var gateTries = 0;
    var gateTimer = setInterval(function() {
        gateTries++;
        try { installGate(); patchContext(); bindPlayerEvents(); } catch (e) {}
        if (gate || gateTries > 600) { clearInterval(gateTimer); try { onStubPlaying(); } catch (e) {} }
    }, 200);
    // и сразу в момент создания цепи, если это возможно
    var prevInitAudio = window.initAudio;
    if (typeof prevInitAudio === 'function' && !prevInitAudio._v430) {
        var wrappedInit = function() {
            var r = prevInitAudio.apply(this, arguments);
            try { installGate(); } catch (e) {}
            return r;
        };
        try { Object.keys(prevInitAudio).forEach(function(k) { wrappedInit[k] = prevInitAudio[k]; }); } catch (e) {}
        wrappedInit._v430 = true;
        window.initAudio = wrappedInit;
    }

    // ---------- [FIX-GEAR-LOAD-RAM-V438] с 3-й/4-й на 1-ю/2-ю/R: трек догружается в память сразу ----------
    // Сообщение пользователя (17.12.2026): «не переключает мгновенно. если с 3й воткнуть 1 и вкл обратное воспр
    // ничего не происходит, так как буфера нет и не будет, пока не щёлкнешь след. песню».
    // Причина: трек, запущенный на 3-й/4-й, в память не распаковывается вообще (playTrack выходит сразу после
    // запуска штатного проигрывателя), а функция «догрузить по требованию» ensureStudioBufferLoadedV61
    // (ui_hose.js) позже перекрыта пустышкой в ui_reverse.js. Поэтому после включения 1-й/2-й/R играть из памяти
    // было нечего до следующей песни. Здесь при включении такой передачи трек распаковывается тем же способом,
    // что и при обычном запуске (те же шаги, что в playTrack в ui_transport.js), и штатный проигрыватель
    // бесшовно передаёт эстафету памяти. Счётчик прослушиваний при этом не трогается, песня не перезапускается.
    // Очень длинные треки (больше 15 минут или 95 МБ) и .xflac/.wv/.ape/.alac грузятся кусками только через
    // playTrack — для них трек перезапускается и возвращается на то же место.
    var gearLoadBusyV438 = null;     // имя трека, который сейчас догружается
    function isRamGearNowV438() { return Boolean(!window.appConfig || window.appConfig.studioMode !== false); }
    function titleSetV438(txt) { try { var t = document.getElementById('nowPlaying'); if (t) t.innerText = txt; } catch (e) {} }

    function gearLoadFallbackV438(name, pos) {
        // перезапуск через штатный playTrack с возвратом на место
        var p = getPlayer();
        if (!p || p.paused || window._userPausedV75_2) return;      // на паузе не трогаем: запуск включил бы звук
        try { if (typeof window.jennyOutputDipV431 === 'function') window.jennyOutputDipV431(0.02, 0.05, 0.2); } catch (e) {}
        try { window.playTrack(name); } catch (e) { return; }
        var t0 = Date.now();
        var timer = setInterval(function() {
            if (String(window.currentPlayingTrack || '') !== name || Date.now() - t0 > 25000) { clearInterval(timer); return; }
            if (!window.studioBuffer) return;
            clearInterval(timer);
            try {
                var want = pos + (Date.now() - t0) / 1000 * (Number(p.playbackRate) || 1);
                if (typeof window.seekDeckAToExactSecondV371 === 'function' && want < (window.studioBuffer.duration || 0) - 1) {
                    window.seekDeckAToExactSecondV371(want);
                }
            } catch (e) {}
        }, 120);
    }

    async function gearLoadRamV438() {
        var name = String(window.currentPlayingTrack || '');
        var p = getPlayer();
        if (!name || !p || !window.audioCtx) return;
        if (!isRamGearNowV438() || window.studioBuffer) return;
        if (window._trackActivelyLoadingToRamV237) return;           // playTrack сам сейчас грузит
        if (gearLoadBusyV438 === name) return;
        if (window.isVideoFileNameV130 && window.isVideoFileNameV130(name)) return;
        if (window._isYoutubeDeckAActiveV253) return;
        var src = String(p.currentSrc || p.src || '');
        if (src.indexOf('/api/media/') < 0) return;                  // играет не файл из библиотеки (радио, поток…)
        var seq = window._audioTrackLoadSeqV216;
        var same = function() { return seq === window._audioTrackLoadSeqV216 && String(window.currentPlayingTrack || '') === name; };
        var special = /\.(xflac|wv|ape|alac)$/i.test(name);
        gearLoadBusyV438 = name;
        var abortCtrl = new AbortController();
        window._audioRamAbortCtrlV216 = abortCtrl;                   // следующая песня оборвёт загрузку, как обычно
        var buf = null, blobUrl = null;
        try {
            var meta = { size: 0, duration: 0 };
            if (!special) {
                try {
                    var mr = await fetch('/api/pcm_meta_v71/' + encodeURIComponent(name), { signal: abortCtrl.signal });
                    if (mr.ok) meta = await mr.json();
                } catch (e) {}
            }
            if (!same() || !isRamGearNowV438() || window.studioBuffer) return;
            var durKnown = Number(meta.duration || 0) || (isFinite(p.duration) ? p.duration : 0);
            if (special || Number(meta.size || 0) > 95 * 1024 * 1024 || durKnown > 900) {
                gearLoadBusyV438 = null;
                gearLoadFallbackV438(name, Number(p.currentTime) || 0);
                return;
            }
            titleSetV438('⏳ RAM (пока играет сжатый...): ' + name);
            var resp = await fetch('/api/media/' + encodeURIComponent(name), { signal: abortCtrl.signal });
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            var ab = await resp.arrayBuffer();
            if (!same()) return;
            try { blobUrl = URL.createObjectURL(new Blob([ab], { type: resp.headers.get('Content-Type') || 'audio/mpeg' })); } catch (e) {}
            buf = await window.audioCtx.decodeAudioData(ab);
            if (!buf || !same() || window.studioBuffer) return;
            if (typeof window.loadTrackReversibleDataV67 === 'function') window.loadTrackReversibleDataV67(name, buf);
            if (buf.duration <= 900 && !window.reversedStudioBuffer && typeof window.cloneAndReverseBuffer === 'function') {
                window.reversedStudioBuffer = await window.cloneAndReverseBuffer(buf);
            }
            if (!same() || window.studioBuffer) return;
            window._ramTrackHistoryV71 = [{ name: name, buf: buf, blobUrl: blobUrl }];
            blobUrl = null;
            var ramNow = isRamGearNowV438();
            var pos = (isFinite(p.currentTime) && p.currentTime > 0) ? p.currentTime : 0;
            if (pos >= buf.duration) pos = 0;
            if (ramNow) { try { installGate(); if (gate && gate.logical >= 0.5) setTap(true); } catch (e) {} }
            window.studioBuffer = buf;
            // авто-громкость — тем же плавным способом, что и при обычной эстафете ([FIX-SOFT-AUTOGAIN-V437])
            if (window.appConfig && window.appConfig.opt_autoRms && typeof window.computeBufferAutoGain === 'function') {
                var soft = false, ag = 1.0;
                try { ag = window.computeBufferAutoGain(buf, window.appConfig.val_autoRms); } catch (e) {}
                try { if (typeof window.jennySoftApplyAutoGainV437 === 'function') soft = Boolean(window.jennySoftApplyAutoGainV437(buf, 1.2)); } catch (e) {}
                if (!soft && typeof window.buildAudioGraph === 'function') {
                    try { window.buildAudioGraph(true); } catch (e) {}
                    try { if (typeof window.jennyOutputGlideV433 === 'function' && isFinite(ag) && ag > 0) window.jennyOutputGlideV433(1 / ag, 1.2); } catch (e) {}
                }
            }
            if (!ramNow) { titleSetV438('🎵 ' + name); return; }   // успели вернуться на 3-ю/4-ю: память готова, играет Web API
            window._studioClockV74_1 = {
                active: true,
                startCtxTime: window.audioCtx.currentTime,
                startTrackSec: pos,
                lastKnownSec: pos,
                trackName: name,
                speed: Number(p.playbackRate) || 1
            };
            window._pendingSeekTargetV75 = { sec: pos, ts: performance.now() };
            if (!window._userPausedV75_2 && !p.paused && typeof window.syncMasterPlaybackEngineV59 === 'function') {
                window.syncMasterPlaybackEngineV59(false);
            }
            if (typeof window.ensureStudioMasterUiTickerV264 === 'function') window.ensureStudioMasterUiTickerV264();
            titleSetV438('RAM 🚀: ' + name);
            if (typeof window.updateTrackListPlayIcons === 'function') window.updateTrackListPlayIcons();
        } catch (err) {
            if (same()) titleSetV438((p.paused ? '🎵 ⏸ ' : '🎵 ') + name);
        } finally {
            if (blobUrl) { try { URL.revokeObjectURL(blobUrl); } catch (e) {} }
            if (gearLoadBusyV438 === name) gearLoadBusyV438 = null;
        }
    }
    window.jennyGearLoadRamV438 = gearLoadRamV438;

    var prevSetGearL = window.setGearboxStateV66;
    if (typeof prevSetGearL === 'function' && !prevSetGearL._v438Load) {
        var gearWrapL = function(gearKey) {
            var r = prevSetGearL.apply(this, arguments);
            try {
                if (gearKey === 'jbuf-lock' || gearKey === 'jbuf-shift' || gearKey === 'vinyl-shift') {
                    setTimeout(function() { gearLoadRamV438(); }, 0);
                }
            } catch (e) {}
            return r;
        };
        try { Object.keys(prevSetGearL).forEach(function(k) { gearWrapL[k] = prevSetGearL[k]; }); } catch (e) {}
        gearWrapL._v438Load = true;
        window.setGearboxStateV66 = gearWrapL;
    }
})();
