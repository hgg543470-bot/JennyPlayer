/* [JENNY-FILE-INFO] ui_soundsnap_v452.js
 * Что здесь: [FIX-SOUND-SNAPSHOT-V452] ВРЕМЕННАЯ отладочная кнопка «снимок звука»: нажатие на логотип плеера
 *            в шапке три секунды измеряет звук на выходе и показывает отчёт вверху экрана.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщения пользователя 17.12.2026): на телефоне время от времени слышен мелкий треск (opus, mp3).
 *   Он появляется и пропадает на одной и той же сборке и одном и том же треке; на стенде не воспроизводится;
 *   проверены и отброшены: разница сборок, нагрузка на телефон, свежая установка, только что скачанный трек.
 *   Нужно снять состояние плеера именно в момент треска. Пользователь: «сделай её, только встрой временно в
 *   лого плеера. Потом или удалим, или перенесём».
 * Что измеряется за 3 секунды (ничего в звуке не меняется: к выходу на время подключается только «слушатель»):
 *   - иголки: резкие выбросы в волне, которых нет у соседних отсчётов (так выглядит треск);
 *   - перегруз: сколько отсчётов упёрлось в потолок громкости;
 *   - запинки звука: насколько звуковые часы отстали от настоящих (звук не успевает считаться);
 *   - запинки страницы: самая долгая задержка таймера (страница чем-то занята).
 * Что записывается кроме этого: частота и задержки звуковой карты, передача, скорость, направление, громкость,
 *   усилитель/лимитер и на сколько они сейчас давят, сколько источников звучит и не звучат ли штатный
 *   проигрыватель и память одновременно, частота трека и карты, открытые и фоновые окна, память.
 * Отчёт начинается с «🔧» — у таких подсказок есть кнопка «копировать» ([FIX-HINT-COPY-V435]). Последние 12
 *   отчётов лежат в localStorage (jenny_sound_snaps_v452) и вместе с остальной памятью страницы попадают в
 *   файл jenny_user_data_v218.json на общем диске.
 * УДАЛИТЬ ИЛИ ПЕРЕНЕСТИ, когда причина треска будет найдена (решение пользователя).
 * Проверено на стенде (headless Chromium): отчёт собирается на играющем треке и без трека, подставной щелчок
 *   и перегруз ловятся. НЕ проверено: на телефоне.
 */
;(function() {
    if (window._jennySoundSnapV452Installed) return;
    window._jennySoundSnapV452Installed = true;

    var STORE_KEY = 'jenny_sound_snaps_v452', LISTEN_MS = 3000, POLL_MS = 35, KEEP = 12;
    var busy = false;

    function toast(t) { if (typeof window.showToast === 'function') window.showToast(t); }
    function num(v, d) { return (typeof v === 'number' && isFinite(v)) ? v.toFixed(d === undefined ? 2 : d) : '?'; }
    function red(n) { try { return (n && typeof n.reduction === 'number') ? n.reduction.toFixed(1) : '?'; } catch (e) { return '?'; } }
    function navState() {
        try { if (typeof window.jennyNavListOpenWindowsV423 === 'function') return window.jennyNavListOpenWindowsV423(); } catch (e) {}
        return { open: [], hidden: [] };
    }
    function shortWin(id) { return String(id).replace(/^jenny/, '').replace(/Modal.*$/, ''); }
    function memText() {
        var parts = [];
        try {
            var br = window.AndroidBridge;
            if (br && typeof br.getAppMemoryKbV439 === 'function') parts.push('прога ' + Math.round(Number(br.getAppMemoryKbV439()) / 1024) + 'МБ');
        } catch (e) {}
        try {
            var pm = window.performance && window.performance.memory;
            if (pm && pm.usedJSHeapSize) parts.push('страница ' + Math.round(pm.usedJSHeapSize / 1048576) + 'МБ');
        } catch (e) {}
        return parts.join(', ') || '?';
    }

    function staticPart() {
        var c = window.audioCtx, cfg = window._musicConfigRefV131 || window.appConfig || {};
        var pl = document.getElementById('audioPlayer'), sb = window.studioBuffer, vb = document.getElementById('volumeBar');
        var htmlG = (window.htmlGain && window.htmlGain.gain) ? window.htmlGain.gain.value : null;
        var plSounding = Boolean(pl && !pl.paused && pl.getAttribute('src') && !pl.muted && pl.volume > 0 && (htmlG === null || htmlG > 0.001));
        var ramSounding = Boolean(window.isStudioPlaying && window.studioSourceNode);
        var live = (window._activeBufferSourcesV71 && typeof window._activeBufferSourcesV71.size === 'number') ? window._activeBufferSourcesV71.size : '?';
        var spd = '?';
        try { spd = (typeof window.getActiveTargetSpeedV59 === 'function') ? num(window.getActiveTargetSpeedV59(), 3) : '?'; } catch (e) {}
        var rev = Boolean(window.isReversed || (window.scrubState && window.scrubState.isPhysicallyReversed));
        var ns = navState();
        var name = String(window.currentPlayingTrack || '—');
        var ext = (/\.([a-z0-9]{2,5})$/i.exec(name) || [, '?'])[1];
        var pos = '?';
        try { pos = (typeof window.getTruePlaybackTimeV74_2 === 'function') ? num(window.getTruePlaybackTimeV74_2(), 1) : num(pl && pl.currentTime, 1); } catch (e) {}
        return [
            'карта ' + (c ? c.sampleRate + 'Гц порция ' + Math.round((c.baseLatency || 0) * 1000) + 'мс выход ' + Math.round((c.outputLatency || 0) * 1000) + 'мс ' + c.state : 'нет'),
            'трек .' + ext + ' ' + (sb ? sb.sampleRate + 'Гц ' + Math.round(sb.duration) + 'с' + (sb._pieceMapV72 ? ' кусками' : '') : 'не в памяти') + ' место ' + pos,
            'передача ' + (cfg.gearKeyV66 || (window.appConfig && window.appConfig.gearKeyV66) || '?') + ' x' + spd + (rev ? ' НАЗАД' : ''),
            'источники: память ' + (ramSounding ? 'да' : 'нет') + ', штатный ' + (plSounding ? 'да' : 'нет') + (ramSounding && plSounding ? ' ‼ОБА' : '') + ', узлов ' + live + ', кран ' + (htmlG === null ? '?' : num(htmlG, 2)),
            'громк ' + (vb ? vb.value : '?') + '/10 (' + ((window.gainNode && window.gainNode.gain) ? num(window.gainNode.gain.value, 2) : '?') + ') усилитель ' + (cfg.boosterEnabled ? 'вкл ' + (cfg.boosterPower || '') : 'выкл') + ' лимитер ' + (cfg.limiterEnabled ? 'вкл' : 'выкл'),
            'давят дБ: осн ' + red(window.compressorNode) + ' страх ' + red(window.masterSafeComp) + ' н/с/в ' + red(window.compLow) + '/' + red(window.compMid) + '/' + red(window.compHigh),
            'окна: открыто ' + (ns.open.map(shortWin).join(',') || '—') + ' в фоне ' + (ns.hidden.map(shortWin).join(',') || '—'),
            'память: ' + memText()
        ];
    }

    function listen(done) {
        var c = window.audioCtx, tapFrom = window.masterAntiClickGain;
        var res = { ok: false, why: '' };
        if (!c || !tapFrom || c.state !== 'running') { res.why = !c ? 'звук ещё не включался' : (c.state !== 'running' ? 'звук ' + c.state : 'нет точки выхода'); done(res); return; }
        var an;
        try {
            an = c.createAnalyser();
            an.fftSize = 2048;
            an.smoothingTimeConstant = 0;
            tapFrom.connect(an);
        } catch (e) { res.why = 'слушатель не подключился'; done(res); return; }
        var buf = new Float32Array(an.fftSize);
        var t0wall = performance.now(), t0ctx = c.currentTime, lastTick = t0wall;
        var peak = 0, clipped = 0, needles = 0, maxNeedle = 0, silentPolls = 0, polls = 0, maxLag = 0, maxDrift = 0, sumSq = 0, nSq = 0;
        var iv = setInterval(function() {
            var now = performance.now();
            var lag = now - lastTick - POLL_MS; if (lag > maxLag) maxLag = lag;
            lastTick = now;
            var drift = (now - t0wall) - (c.currentTime - t0ctx) * 1000; if (drift > maxDrift) maxDrift = drift;
            try {
                an.getFloatTimeDomainData(buf);
                polls++;
                var B = 128, n = buf.length, pk = 0;
                // вторая разность по блокам: «иголка» — выброс, в 12+ раз выше соседних блоков
                var nb = Math.floor((n - 2) / B), rm = [], mx = [];
                for (var b = 0; b < nb; b++) {
                    var e = 0, m = 0;
                    for (var k = 0; k < B; k++) {
                        var i = 2 + b * B + k, v = buf[i], a = v < 0 ? -v : v;
                        if (a > pk) pk = a;
                        if (a >= 0.985) clipped++;
                        sumSq += v * v; nSq++;
                        var d = buf[i] - 2 * buf[i - 1] + buf[i - 2]; if (d < 0) d = -d;
                        e += d * d; if (d > m) m = d;
                    }
                    rm.push(Math.sqrt(e / B)); mx.push(m);
                }
                if (pk > peak) peak = pk;
                if (pk < 1e-5) silentPolls++;
                for (var j = 2; j < nb - 2; j++) {
                    var ref = (rm[j - 2] + rm[j - 1] + rm[j + 1] + rm[j + 2]) / 4;
                    if (mx[j] > 0.004 && mx[j] > ref * 12) { needles++; if (mx[j] > maxNeedle) maxNeedle = mx[j]; }
                }
            } catch (e2) {}
            if (now - t0wall >= LISTEN_MS) {
                clearInterval(iv);
                try { tapFrom.disconnect(an); } catch (e3) {}
                res.ok = true;
                res.text = 'иголок ' + needles + (needles ? ' (до ' + maxNeedle.toFixed(3) + ')' : '') + ' | перегруз ' + clipped + ' отсч. | пик ' + peak.toFixed(2) +
                    ' ср ' + (nSq ? Math.sqrt(sumSq / nSq).toFixed(3) : '?') + (silentPolls ? ' тишина ' + silentPolls + '/' + polls : '') +
                    ' | запинки звука ' + Math.round(maxDrift) + 'мс | запинки страницы ' + Math.round(maxLag) + 'мс';
                try {
                    var ps = c.playbackStats;      // есть не во всех версиях WebView
                    if (ps && typeof ps.fallbackFramesEvents === 'number') res.text += ' | провалов карты ' + ps.fallbackFramesEvents + ' (' + Math.round((ps.fallbackFramesDuration || 0) * 1000) + 'мс за всё время)';
                } catch (e4) {}
                done(res);
            }
        }, POLL_MS);
    }

    window.jennySoundSnapshotV452 = function() {
        if (busy) return;
        busy = true;
        try { navigator.vibrate(20); } catch (e) {}
        var before = [];
        try { before = staticPart(); } catch (e) { before = ['состояние не прочиталось: ' + (e && e.message)]; }
        toast('🔧 снимок звука: слушаю 3 секунды…');
        listen(function(res) {
            busy = false;
            var d = new Date(), stamp = ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + ':' + ('0' + d.getSeconds()).slice(-2);
            var text = '🔧 звук ' + stamp + ' | ' + (res.ok ? res.text : 'замер не удался: ' + res.why) + ' | ' + before.join(' | ');
            try {
                var arr = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
                if (!Array.isArray(arr)) arr = [];
                arr.push(d.toISOString() + ' ' + text + ' | ' + String(window.currentPlayingTrack || ''));
                localStorage.setItem(STORE_KEY, JSON.stringify(arr.slice(-KEEP)));
                if (typeof window.syncPersistentUserDataV218 === 'function') window.syncPersistentUserDataV218(true);
            } catch (e) {}
            window._lastSoundSnapV452 = text;
            toast(text);
        });
    };

    // нажатие на логотип (сам логотип перерисовывается другими модулями, поэтому слушаем его обёртку)
    function bind() {
        var w = document.getElementById('jennyLogoWrap');
        if (!w || w._soundSnapBoundV452) return Boolean(w);
        w._soundSnapBoundV452 = true;
        w.style.cursor = 'pointer';
        w.addEventListener('click', function(ev) { ev.stopPropagation(); window.jennySoundSnapshotV452(); });
        return true;
    }
    try { bind(); } catch (e) {}
    [700, 2500, 6000].forEach(function(ms) { setTimeout(function() { try { bind(); } catch (e) {} }, ms); });
})();
