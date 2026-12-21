/* ============================================================================
 * ui_video_native_v1.js — [FIX-VIDEO-NATIVE-V1] Родной видеоплеер
 *
 * Склейка:  /bundle_2_player.js, последний модуль списка JENNY_BUNDLE_PLAYER (player.py).
 * Зачем:    старый видеоплеер (ui_video*.js, videoDeckV131) почти всегда гонит файл через перепаковщик
 *           live_remux и отдельный звук в RAM: неверная длительность, перемотка «умирает».
 *           Здесь файл играет НАПРЯМУЮ обычным <video> телефона (аппаратная расшифровка, точная перемотка,
 *           звук внутри видео). Сервер нужен только для пробы формата (/api/video/native_probe_v1) и для
 *           файлов, которые телефон сам не играет (звук AC3/DTS, avi/ts): одна копия .mp4 (/api/video/native_prep_v1).
 *           Реверс — развёрнутые сервером кусочки СО ЗВУКОМ внутри (/api/video/reverse_precache_blob, уже был).
 * Режимы:   localStorage jennyVideoModeV1 = 'native' (по умолчанию) | 'old'. В «Родном» старый плеер не
 *           открывается вовсе (его таймеры/буферы спят); в «Старом» всё как было. Старый код не тронут.
 * YouTube:  пока открывается в старом плеере (там своя сборка потока).
 * ============================================================================ */
;(function () {
    if (window._jnvInstalledV1) return;
    window._jnvInstalledV1 = true;

    var MODE_KEY = 'jennyVideoModeV1';
    var POS_KEY = 'jnvPosV1:';
    var SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

    // [FIX-VIDEO-OLD-SHUT-V1] 20.12.2026, пользователь: «старый плеер отключи, перекрой трубы». Код старого плеера
    // не удалён — просто родной плеер больше никогда туда не отправляет (кроме YouTube, у него свой поток).
    var OLD_SHUT = true;
    function getMode() { if (OLD_SHUT) return 'native'; try { return localStorage.getItem(MODE_KEY) || 'native'; } catch (e) { return 'native'; } }
    function setMode(m) { try { localStorage.setItem(MODE_KEY, m); } catch (e) {} }
    window.getJennyVideoModeV1 = getMode;
    window.setJennyVideoModeV1 = setMode;

    function fmt(sec) {
        sec = Math.max(0, Math.floor(Number(sec) || 0));
        var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
        var mm = (h > 0 && m < 10) ? '0' + m : String(m);
        return (h > 0 ? h + ':' : '') + mm + ':' + (s < 10 ? '0' : '') + s;
    }
    function bridge(name) {
        try { var b = window.AndroidBridge; if (b && typeof b[name] === 'function') return b; } catch (e) {}
        return null;
    }

    var S = window.jnvStateV1 = {
        open: false, src: '', playUrl: '', title: '', opts: {}, probe: null, aidx: 0,
        rev: false, revPaused: false, revSession: 0, revQueue: [], revCur: null, revFetching: false,
        revEnded: false, spd: 1, fit: 'contain', rot: false, hideTimer: null, loopOn: false,
        triedPrep: false, lastSave: 0, wantPlay: true, prepPoll: null
    };

    // ------------------------------------------------------------------ DOM
    function css() {
        if (document.getElementById('jnvCssV1')) return;
        var st = document.createElement('style');
        st.id = 'jnvCssV1';
        st.textContent = [
            '#jnvRootV1{position:fixed;inset:0;z-index:2147483000;background:#000;display:none;overflow:hidden;touch-action:none;user-select:none;-webkit-user-select:none;font-family:system-ui,sans-serif;color:#fff}',
            '#jnvRootV1.on{display:block}',
            '#jnvStageV1{position:absolute;inset:0}',
            /* [FIX-VIDEO-NATIVE-ROT-V1] inset:auto стоял после top/left и обнулял их — картинка уезжала в угол («четверть экрана») */ '#jnvRootV1.rot #jnvStageV1{inset:auto;width:100vh;height:100vw;top:50%;left:50%;transform:translate(-50%,-50%) rotate(90deg)}',
            '#jnvStageV1 video{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}',
            '#jnvRootV1.cover #jnvStageV1 video{object-fit:cover}',
            '#jnvRootV1.fill #jnvStageV1 video{object-fit:fill}', // [FIX-VIDEO-NATIVE-FILL-V1]
            '#jnvRevBtnV1{display:none!important}', // [FIX-VIDEO-NATIVE-DECKB-GESTURE-V1] реверс — жестом на полосе Деки Б
            '#jnvStageV1 video.hid{visibility:hidden}',
            '#jnvUiV1{position:absolute;inset:0;transition:opacity .25s}',
            '#jnvRootV1.idle #jnvUiV1{opacity:0;pointer-events:none}',
            '#jnvRootV1.rot #jnvUiV1{inset:auto;width:100vh;height:100vw;top:50%;left:50%;transform:translate(-50%,-50%) rotate(90deg)}',
            '.jnv-top{position:absolute;left:0;right:0;top:0;display:flex;gap:8px;align-items:center;padding:calc(env(safe-area-inset-top,0px) + 10px) 10px 26px;background:linear-gradient(#000c,#0000)}',
            '.jnv-title{flex:1;min-width:0;font-size:13px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
            '.jnv-b{background:rgba(22,27,34,.82);border:1px solid rgba(255,255,255,.22);color:#fff;border-radius:10px;padding:7px 10px;font-size:13px;font-weight:700;flex-shrink:0}',
            '.jnv-b.on{border-color:#e3b341;color:#e3b341;background:rgba(227,179,65,.18)}',
            '.jnv-sel{max-width:46vw;font-family:inherit}', // [FIX-FRAMEGEN-MODES-V1]
            '.jnv-mid{position:absolute;left:0;right:0;top:50%;transform:translateY(-50%);display:flex;justify-content:center;gap:34px;align-items:center;pointer-events:none}',
            '.jnv-mid .jnv-b{pointer-events:auto;border-radius:50%;width:56px;height:56px;padding:0;font-size:18px}',
            '.jnv-mid .jnv-play{width:74px;height:74px;font-size:28px}',
            '.jnv-bot{position:absolute;left:0;right:0;bottom:0;padding:30px 12px calc(env(safe-area-inset-bottom,0px) + 10px);background:linear-gradient(#0000,#000c)}',
            '.jnv-row{display:flex;gap:7px;align-items:center}',
            '.jnv-time{font-size:12px;font-variant-numeric:tabular-nums;min-width:96px}',
            '#jnvSeekV1{flex:1;accent-color:#58a6ff;height:28px}',
            '#jnvSeekV1.rev{accent-color:#e3b341}',
            '#jnvMsgV1{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);background:rgba(13,17,23,.88);border:1px solid #30363d;border-radius:12px;padding:12px 16px;font-size:13px;max-width:82%;text-align:center;display:none;z-index:3;line-height:1.4}',
            '#jnvMsgV1.on{display:block}',
            '#jnvMsgV1 .jnv-b{margin-top:10px}',
            '.jnv-pop{position:absolute;right:10px;top:calc(env(safe-area-inset-top,0px) + 54px);background:#161b22;border:1px solid #30363d;border-radius:12px;padding:6px;display:none;flex-direction:column;gap:6px;z-index:4;min-width:220px}',
            '.jnv-pop.on{display:flex}',
            '.jnv-pop .jnv-b{text-align:left}'
        ].join('\n');
        document.head.appendChild(st);
    }

    function build() {
        var root = document.getElementById('jnvRootV1');
        if (root) return root;
        css();
        root = document.createElement('div');
        root.id = 'jnvRootV1';
        root.innerHTML =
            '<div id="jnvStageV1">' +
            '  <video id="jnvVidV1" playsinline webkit-playsinline crossorigin="anonymous" preload="auto"></video>' +
            '  <video id="jnvRevAV1" class="hid" playsinline crossorigin="anonymous" preload="auto"></video>' +
            '  <video id="jnvRevBV1" class="hid" playsinline crossorigin="anonymous" preload="auto"></video>' +
            '  <audio id="jnvSndV1" crossorigin="anonymous" preload="auto"></audio>' + // [FIX-VIDEO-NATIVE-AVSYNC-V1]
            '</div>' +
            '<div id="jnvUiV1">' +
            '  <div class="jnv-top">' +
            '    <button class="jnv-b" data-a="close">✕</button>' +
            '    <div class="jnv-title" id="jnvTitleV1"></div>' +
            '    <button class="jnv-b" data-a="fit" id="jnvFitV1">⛶</button>' +
            '    <button class="jnv-b" data-a="full" id="jnvFullBtnV1">⛶</button>' + // [FIX-VIDEO-NATIVE-FULL-V1]
            '    <button class="jnv-b" data-a="rot">⟳</button>' +
            '    <button class="jnv-b" data-a="mini" title="Свернуть в маленькое окно">▣</button>' + // [FIX-VIDEO-NATIVE-MINI-V1]
            '    <button class="jnv-b" data-a="menu">🎬 ▾</button>' +
            '  </div>' +
            '  <div class="jnv-pop" id="jnvPopV1"></div>' +
            '  <div class="jnv-mid">' +
            '    <button class="jnv-b" data-a="back10">−10</button>' +
            '    <button class="jnv-b jnv-play" data-a="play" id="jnvPlayV1">▶</button>' +
            '    <button class="jnv-b" data-a="fwd10">+10</button>' +
            '  </div>' +
            '  <div class="jnv-bot">' +
            '    <div class="jnv-row"><span class="jnv-time" id="jnvTimeV1">0:00 / 0:00</span>' +
            '      <input type="range" id="jnvSeekV1" min="0" max="1000" step="1" value="0"></div>' +
            '    <div class="jnv-row" style="margin-top:6px;justify-content:flex-end">' +
            '      <button class="jnv-b" data-a="audio" id="jnvAudV1" style="display:none">🔊 1</button>' +
            // [FIX-FRAMEGEN-MODES-V1] режимы дорисовки — обычный список плеера (его открывает ui_selectstyle_v1.js)
            '      <select class="jnv-b jnv-sel" id="jnvFgSelV1" title="⚡ Дорисовка кадров">' +
            '<option value="off">⚡ Дорисовка: выкл</option><option value="auto">⚡ Авто</option>' +
            '<option value="120">⚡ 120 всегда</option><option value="x2">⚡ Удвоение</option></select>' +
            '      <button class="jnv-b" data-a="mixvol">🔊</button><button class="jnv-b" data-a="mixeq">🎚</button>' + // [FIX-VIDEO-NATIVE-MIX-V1]
            '      <button class="jnv-b" data-a="trk" id="jnvTrkBtnV1">💬</button>' + // [FIX-VIDEO-NATIVE-SUBS-V1] дорожки и субтитры
            '      <button class="jnv-b" data-a="speed" id="jnvSpdV1">1×</button>' +
            '      <button class="jnv-b" data-a="rev" id="jnvRevBtnV1">⏪ REV</button>' +
            '    </div>' +
            '  </div>' +
            '</div>' +
            '<div id="jnvMsgV1"></div>';
        document.body.appendChild(root);

        root.addEventListener('click', function (ev) {
            var b = ev.target.closest('[data-a]');
            if (!b) return;
            ev.stopPropagation();
            act(b.getAttribute('data-a'), b);
            poke();
        });
        // тап по картинке — показать/спрятать кнопки; двойной тап слева/справа — ±10 с
        var lastTap = 0, lastX = 0;
        root.addEventListener('pointerup', function (ev) {
            if (ev.target.closest('[data-a],#jnvSeekV1,.jnv-pop,#jnvMsgV1,select')) return;
            var now = Date.now(), x = ev.clientX, w = window.innerWidth;
            if (!window.JNV_NO_MID_V1 && now - lastTap < 300 && Math.abs(x - lastX) < 60) { // [FIX-VIDEO-NATIVE-NOMID-V1] двойной тап (±10 с / пауза) перекрыт
                lastTap = 0;
                if (x < w * 0.4) skip(-10); else if (x > w * 0.6) skip(10); else togglePlay();
                poke();
                return;
            }
            lastTap = now; lastX = x;
            setTimeout(function () {
                if (lastTap !== now) return;
                if (root.classList.contains('idle')) poke(); else hideUi();
            }, 310);
        });
        var seek = root.querySelector('#jnvSeekV1');
        seek.addEventListener('input', function () {
            S.seeking = true;
            var d = duration();
            document.getElementById('jnvTimeV1').textContent = fmt(seek.value / 1000 * d) + ' / ' + fmt(d);
            poke();
        });
        seek.addEventListener('change', function () {
            S.seeking = false;
            seekTo(seek.value / 1000 * duration());
        });

        var v = vid();
        v.addEventListener('playing', function () { msg(''); syncBtns(); });
        v.addEventListener('pause', syncBtns);
        v.addEventListener('waiting', function () { if (!S.rev) msg('⏳ Загрузка…', false, 600); });
        v.addEventListener('loadedmetadata', onMeta);
        v.addEventListener('error', onError);
        v.addEventListener('ended', function () { syncBtns(); poke(); });
        [revEl(0), revEl(1)].forEach(function (el) {
            el.addEventListener('ended', function () { if (S.rev && S.revCur && S.revCur.el === el) nextRev(); });
            el.addEventListener('error', function () { if (S.rev && S.revCur && S.revCur.el === el) nextRev(); });
        });
        return root;
    }

    function vid() { return document.getElementById('jnvVidV1'); }
    function revEl(i) { return document.getElementById(i ? 'jnvRevBV1' : 'jnvRevAV1'); }
    function root() { return document.getElementById('jnvRootV1'); }

    var msgTimer = null;
    function msg(text, withButtons, delayMs) {
        var el = document.getElementById('jnvMsgV1');
        if (!el) return;
        clearTimeout(msgTimer);
        if (!text) { el.classList.remove('on'); el.innerHTML = ''; return; }
        var show = function () {
            el.innerHTML = '<div>' + text + '</div>' + (withButtons && !OLD_SHUT ? '<button class="jnv-b" data-a="old">🧪 Открыть в старом плеере</button>' : '');
            el.classList.add('on');
        };
        if (delayMs) msgTimer = setTimeout(show, delayMs); else show();
    }

    function poke() {
        var r = root();
        if (!r) return;
        r.classList.remove('idle');
        clearTimeout(S.hideTimer);
        S.hideTimer = setTimeout(hideUi, 3500);
    }
    function hideUi() {
        var r = root();
        if (!r || S.seeking) return;
        if (!isPlaying()) return; // на паузе кнопки не прячем
        var pop = document.getElementById('jnvPopV1');
        if (pop && pop.classList.contains('on')) return;
        r.classList.add('idle');
    }

    // ------------------------------------------------------------------ время
    function duration() {
        var v = vid();
        var d = (v && isFinite(v.duration) && v.duration > 0) ? v.duration : 0;
        if (!d && S.probe && S.probe.dur) d = S.probe.dur;
        return d;
    }
    function revTime() {
        var c = S.revCur;
        if (!c) return S.revAnchor || 0;
        return Math.max(0, c.end - (c.el.currentTime || 0));
    }
    function curTime() { return S.rev ? revTime() : (vid().currentTime || 0); }
    function isPlaying() {
        if (S.rev) return !S.revPaused;
        var v = vid();
        return v && !v.paused && !v.ended;
    }

    function loop() {
        if (!S.open) { S.loopOn = false; return; }
        S.loopOn = true;
        var d = duration(), t = curTime();
        if (!S.seeking) {
            var tEl = document.getElementById('jnvTimeV1');
            var txt = (S.rev ? '⏪ ' : '') + fmt(t) + ' / ' + fmt(d);
            if (tEl.textContent !== txt) tEl.textContent = txt;
            var sk = document.getElementById('jnvSeekV1');
            if (d > 0) sk.value = String(Math.round(t / d * 1000));
        }
        if (S.rev) revTick();
        var now = Date.now();
        if (now - S.lastSave > 5000 && d > 0) { S.lastSave = now; savePos(t, d); }
        requestAnimationFrame(loop);
    }
    function savePos(t, d) {
        try {
            if (t > 15 && t < d - 20) localStorage.setItem(POS_KEY + S.src, String(Math.round(t)));
            else localStorage.removeItem(POS_KEY + S.src);
        } catch (e) {}
    }

    function syncBtns() {
        var p = document.getElementById('jnvPlayV1');
        if (p) p.textContent = isPlaying() ? '⏸' : '▶';
        var rb = document.getElementById('jnvRevBtnV1');
        if (rb) rb.classList.toggle('on', S.rev);
        var sk = document.getElementById('jnvSeekV1');
        if (sk) sk.classList.toggle('rev', S.rev);
        var sb = document.getElementById('jnvSpdV1');
        if (sb) sb.textContent = S.spd + '×';
        var fb = document.getElementById('jnvFitV1');
        if (fb) fb.classList.toggle('on', S.fit === 'cover');
        // [FIX-VIDEO-NATIVE-FIT-LABEL-V1] «⛶» путали с «во весь экран», а это обрезка краёв — подписываем словами
        if (fb) fb.textContent = (S.fit === 'cover') ? '✂ Обрезка' : (S.fit === 'fill' ? '↔ Растянуть' : '▭ Целиком');
        var ab = document.getElementById('jnvAudV1');
        var tracks = (S.probe && S.probe.audio) || [];
        if (ab) {
            ab.style.display = tracks.length > 1 ? '' : 'none';
            var t = tracks[S.aidx];
            ab.textContent = '🔊 ' + (S.aidx + 1) + (t && t.lang ? ' ' + t.lang : '');
        }
    }

    // ------------------------------------------------------------------ действия
    function act(a, btn) {
        if (a === 'close') return close();
        if (a === 'play') return togglePlay();
        if ((a === 'back10' || a === 'fwd10') && window.JNV_NO_MID_V1) return; // [FIX-VIDEO-NATIVE-NOMID-V1] кнопки ±10 с убраны, вызов перекрыт
        if (a === 'back10') return skip(-10);
        if (a === 'fwd10') return skip(10);
        if (a === 'rev') return S.rev ? stopRev(true) : startRev(curTime());
        if (a === 'speed') {
            var i = SPEEDS.indexOf(S.spd);
            S.spd = SPEEDS[(i + 1) % SPEEDS.length];
            applySpeed();
            return syncBtns();
        }
        if (a === 'fit') {
            // [FIX-VIDEO-NATIVE-FILL-V1] три режима: целиком → обрезка → растянуть
            S.fit = (S.fit === 'contain') ? 'cover' : (S.fit === 'cover' ? 'fill' : 'contain');
            root().classList.toggle('cover', S.fit === 'cover');
            root().classList.toggle('fill', S.fit === 'fill');
            return syncBtns();
        }
        if (a === 'rot') { S.rot = !S.rot; root().classList.toggle('rot', S.rot); return; }
        if (a === 'full') return toggleFull();
        if (a === 'menu') return toggleMenu();
        if (a === 'old') return openInOld(false);
        if (a === 'oldAlways') return openInOld(true);
        if (a === 'audio') return nextAudio();
        if (a === 'mixvol' || a === 'mixeq') { if (window.jnvMixToggleV1) window.jnvMixToggleV1(a === 'mixvol' ? 'vol' : 'eq'); return; }
        if (a === 'fg120') { if (window.jnvToggle120V1) window.jnvToggle120V1(); return; }
        if (a === 'audroute') { if (window.jnvToggleAudioRouteV1) window.jnvToggleAudioRouteV1(); document.getElementById('jnvPopV1').classList.remove('on'); return toggleMenu(); }
        if (a.indexOf('aud:') === 0) return pickAudio(parseInt(a.slice(4), 10) || 0);
        if (a === 'trk') { if (window.jnvTrkToggleV1) window.jnvTrkToggleV1(); return; } // [FIX-VIDEO-NATIVE-SUBS-V1]
        if (a === 'mini') { if (window.jnvMiniV1) window.jnvMiniV1(true); return; } // [FIX-VIDEO-NATIVE-MINI-V1]
    }

    function toggleMenu() {
        var pop = document.getElementById('jnvPopV1');
        if (pop.classList.contains('on')) { pop.classList.remove('on'); return; }
        var p = S.probe || {};
        var info = [];
        if (p.container) info.push(p.container.split(',')[0]);
        if (p.vcodec) info.push(p.vcodec);
        if (p.audio && p.audio.length) info.push('звук: ' + p.audio.map(function (a) { return a.codec + (a.lang ? '/' + a.lang : ''); }).join(', '));
        pop.innerHTML =
            '<div style="font-size:11px;color:#8b949e;padding:4px 6px">🎬 Родной плеер' + (S.playUrl !== S.src ? ' • через копию .mp4' : ' • файл напрямую') +
            (info.length ? '<br>' + info.join(' • ') : '') + '</div>' +
            (OLD_SHUT ? '' : '<button class="jnv-b" data-a="old">🧪 Открыть это видео в старом плеере</button>' +
            '<button class="jnv-b" data-a="oldAlways">🧪 Всегда открывать в старом</button>') +
            // [FIX-VIDEO-NATIVE-DECKB-AUDIO-V1] переключатель: звук через Деку Б или напрямую
            '<button class="jnv-b" data-a="audroute">' + ((window.jnvAudioViaDeckBV1 && window.jnvAudioViaDeckBV1()) ? '🎚 Звук: через Деку Б (нажми — напрямую)' : '🔈 Звук: напрямую (нажми — через Деку Б)') + '</button>';
        pop.classList.add('on');
    }

    function applySpeed() {
        try { vid().playbackRate = S.spd; } catch (e) {}
        try { revEl(0).playbackRate = S.spd; revEl(1).playbackRate = S.spd; } catch (e) {}
    }

    function togglePlay() {
        if (S.rev) {
            S.revPaused = !S.revPaused;
            var c = S.revCur;
            if (c) { if (S.revPaused) c.el.pause(); else c.el.play().catch(function () {}); }
            return syncBtns();
        }
        var v = vid();
        if (v.paused || v.ended) {
            if (v.ended) v.currentTime = 0;
            v.play().catch(function () {});
        } else v.pause();
        syncBtns();
    }
    function skip(d) { seekTo(curTime() + d); }
    function seekTo(sec) {
        var d = duration();
        sec = Math.max(0, d > 0 ? Math.min(d - 0.3, sec) : sec);
        if (S.rev) { startRev(sec, true); return; }
        try { vid().currentTime = sec; } catch (e) {}
    }

    // ------------------------------------------------------------------ реверс кусочками
    function revUrl(end, win) {
        return '/api/video/reverse_precache_blob?src=' + encodeURIComponent(S.src) +
            '&pos=' + end.toFixed(1) + '&win=' + win.toFixed(1) + '&aidx=' + S.aidx +
            '&spd=' + Math.max(1, S.spd).toFixed(2) + '&no_audio=0&t=' + Date.now();
    }
    function startRev(fromSec, keepPause) {
        var wasPaused = keepPause ? (S.rev ? S.revPaused : vid().paused) : false;
        cleanRev();
        S.rev = true;
        S.revPaused = wasPaused;
        S.revSession++;
        S.revAnchor = Math.max(0, fromSec);
        S.revNextEnd = S.revAnchor;
        S.revFirst = true;
        S.revStep = 0; // [FIX-REV-RAMP-V1]
        try { vid().pause(); } catch (e) {}
        if (S.revAnchor < 0.3) { stopRev(true); return; }
        msg('⏪ Готовлю обратный ход…', false, 250);
        syncBtns();
        pumpRev();
    }
    function pumpRev() {
        if (!S.rev || S.revFetching) return;
        if (S.revQueue.length >= 2) return;
        var end = S.revNextEnd;
        if (end <= 0.15) return;
        // первый кусочек короткий — чтобы обратный ход начался быстро; дальше длиннее
        // [FIX-REV-RAMP-V1] 21.12.2026, на телефоне: «2 с задом наперёд — и пишет „готовлю следующий кусок“».
        // Было 4 с, потом сразу 15: кусок 4 с собирался за ~1,1 с, а 15 с — за ~4–5 с, т.е. дольше, чем играл первый.
        // Теперь куски растут постепенно (3, 5, 8, 13, 18 с): каждый следующий успевает собраться, пока играет
        // предыдущий. И серверу говорим длину следующего куска (nwin) — он заготавливает именно его.
        var RAMP = [3, 5, 8, 13, 18], k = Math.max(1, S.spd);
        var step = S.revStep || 0;
        var win = Math.min(end, RAMP[Math.min(step, RAMP.length - 1)] * k);
        S.revStep = step + 1;
        S.revFirst = false;
        S.revNextEnd = Math.max(0, end - win);
        var nwin = Math.min(S.revNextEnd, RAMP[Math.min(step + 1, RAMP.length - 1)] * k);
        var sess = S.revSession;
        S.revFetching = true;
        var ctrl = new AbortController();
        S.revCtrl = ctrl;
        fetch(revUrl(end, win) + '&nwin=' + nwin.toFixed(1), { signal: ctrl.signal }).then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.blob();
        }).then(function (blob) {
            S.revFetching = false;
            if (sess !== S.revSession) return;
            if (!blob || blob.size < 1024) throw new Error('пустой кусок');
            S.revQueue.push({ end: end, win: win, url: URL.createObjectURL(blob) });
            if (!S.revCur) nextRev(); else preloadNext();
            pumpRev();
        }).catch(function (e) {
            S.revFetching = false;
            if (sess !== S.revSession || (e && e.name === 'AbortError')) return;
            S.revErrors = (S.revErrors || 0) + 1;
            if (S.revErrors <= 2) { S.revNextEnd = end; setTimeout(pumpRev, 600); return; }
            stopRev(false);
            msg('⚠️ Обратный ход не получился: ' + (e && e.message ? e.message : e), false);
            setTimeout(function () { msg(''); }, 3500);
        });
    }
    function preloadNext() {
        var nx = S.revQueue[0];
        if (!nx || nx.el) return;
        var free = (S.revCur && S.revCur.el === revEl(0)) ? revEl(1) : revEl(0);
        nx.el = free;
        free.src = nx.url;
        free.playbackRate = S.spd;
        try { free.load(); } catch (e) {}
    }
    function nextRev() {
        var old = S.revCur;
        var nx = S.revQueue.shift();
        if (!nx) {
            if (old && old.end - old.win <= 0.2) { finishRevAtStart(); return; }
            // кусок ещё готовится — держим последний кадр, показываем ожидание
            S.revWaiting = true;
            msg('⏪ Готовлю следующий кусок…', false, 300);
            pumpRev();
            return;
        }
        S.revWaiting = false;
        if (!nx.el) {
            nx.el = (old && old.el === revEl(0)) ? revEl(1) : revEl(0);
            nx.el.src = nx.url;
        }
        nx.el.playbackRate = S.spd;
        nx.el.classList.remove('hid');
        vid().classList.add('hid');
        if (!S.revPaused) nx.el.play().catch(function () {});
        S.revCur = nx;
        msg('');
        if (old) {
            old.el.classList.add('hid');
            try { old.el.pause(); old.el.removeAttribute('src'); old.el.load(); } catch (e) {}
            try { URL.revokeObjectURL(old.url); } catch (e) {}
        }
        syncBtns();
        preloadNext();
        pumpRev();
    }
    function revTick() {
        if (S.revWaiting && S.revQueue.length) nextRev();
    }
    function finishRevAtStart() {
        // дошли до начала: как в старом плеере — дальше обычное воспроизведение с нуля
        stopRev(true, 0);
    }
    function cleanRev() {
        S.revSession++;
        try { if (S.revCtrl) S.revCtrl.abort(); } catch (e) {}
        S.revFetching = false;
        S.revErrors = 0;
        S.revWaiting = false;
        var all = S.revQueue.slice();
        if (S.revCur) all.push(S.revCur);
        all.forEach(function (c) { try { URL.revokeObjectURL(c.url); } catch (e) {} });
        [revEl(0), revEl(1)].forEach(function (el) {
            if (!el) return;
            el.classList.add('hid');
            try { el.pause(); el.removeAttribute('src'); el.load(); } catch (e) {}
        });
        S.revQueue = [];
        S.revCur = null;
    }
    function stopRev(resume, atSec) {
        if (!S.rev) return;
        var t = (atSec !== undefined) ? atSec : revTime();
        var paused = S.revPaused;
        cleanRev();
        S.rev = false;
        var v = vid();
        v.classList.remove('hid');
        try { v.currentTime = t; } catch (e) {}
        if (resume && !paused) v.play().catch(function () {});
        msg('');
        syncBtns();
    }

    // ------------------------------------------------------------------ звуковые дорожки
    function nextAudio() {
        var n = ((S.probe && S.probe.audio) || []).length;
        if (n < 2) return;
        pickAudio((S.aidx + 1) % n);
    }
    function pickAudio(i) {
        var tracks = (S.probe && S.probe.audio) || [];
        if (!tracks[i] || i === S.aidx) return;
        var t = curTime();
        S.aidx = i;
        syncBtns();
        if (i === 0 && !S.probe.need_prep) { setSource(S.src, t); return; }
        prepare(t);
    }

    // ------------------------------------------------------------------ открытие / закрытие
    function setSource(url, startAt) {
        var v = vid();
        S.playUrl = url;
        S.pendingStart = startAt || 0;
        v.classList.remove('hid');
        v.playbackRate = S.spd;
        v.src = url;
        try { v.load(); } catch (e) {}
        if (typeof window.jnvRouteAudioV1 === 'function') window.jnvRouteAudioV1(); // [FIX-VIDEO-NATIVE-DECKB-AUDIO-V1]
        if (S.wantPlay) v.play().catch(function () {});
    }
    function onMeta() {
        var v = vid();
        if (S.pendingStart > 0 && S.pendingStart < v.duration - 1) { try { v.currentTime = S.pendingStart; } catch (e) {} }
        S.pendingStart = 0;
        applySpeed();
        syncBtns();
    }
    function onError() {
        if (!S.open || S.rev) return;
        var v = vid(), code = v.error ? v.error.code : 0;
        if (!S.triedPrep && S.probe && S.probe.is_local_file && S.probe.video_ok && S.playUrl === S.src) {
            S.triedPrep = true;
            prepare(v.currentTime || 0);
            return;
        }
        msg('⚠️ Телефон не смог открыть это видео (код ' + code + ').', true);
    }
    function prepare(startAt) {
        S.triedPrep = true;
        clearInterval(S.prepPoll);
        var sess = S.openSession;
        var tick = function () {
            fetch('/api/video/native_prep_v1?src=' + encodeURIComponent(S.src) + '&aidx=' + S.aidx + '&t=' + Date.now())
                .then(function (r) { return r.json(); })
                .then(function (j) {
                    if (sess !== S.openSession) { clearInterval(S.prepPoll); return; }
                    if (j.state === 'done') {
                        clearInterval(S.prepPoll);
                        msg('');
                        setSource(j.url, startAt);
                    } else if (j.state === 'running') {
                        msg('🔧 Готовлю копию, которую телефон умеет играть (видео не перекодируется): ' + (j.pct || 0) + '%', true);
                    } else {
                        clearInterval(S.prepPoll);
                        msg('⚠️ Не получилось подготовить видео: ' + (j.error || 'ошибка'), true);
                    }
                }).catch(function () {});
        };
        tick();
        S.prepPoll = setInterval(tick, 900);
    }

    function pauseOthers() {
        // [FIX-VIDEO-NATIVE-GUARD-V1] островок должен знать, что играет Дека Б (видео), а не SoundCloud
        try {
            window._islandPauseOptimisticUntilV263 = 0;
            window._isYoutubeDeckBActiveV262 = false;
            window._islandActiveModeV245 = 'music';
            window._lastActiveMediaSourceV243 = 'deckB';
            window._islandExplicitModeTsV245 = Date.now();
        } catch (e) {}
        try { if (typeof window.pauseOtherIslandModesV263 === 'function') window.pauseOtherIslandModesV263('music', 'deckB'); } catch (e) {}
        try { var p = document.getElementById('player'); if (p && !p.paused) p.pause(); } catch (e) {}
        try {
            var st = window._vidStateV130;
            if (st && st.active && typeof window.closeVideoPlayerV130 === 'function') window.closeVideoPlayerV130();
        } catch (e) {}
    }

    function openNative(url, title, opts) {
        build();
        pauseOthers();
        if (S.open) close(true);
        S.open = true;
        S.openSession = (S.openSession || 0) + 1;
        S.src = url; S.title = title || 'Видео'; S.opts = opts || {};
        S.probe = null; S.aidx = 0; S.triedPrep = false; S.rev = false; S.wantPlay = true;
        var r = root();
        r.classList.add('on');
        r.classList.toggle('rot', S.rot);
        r.classList.toggle('cover', S.fit === 'cover');
        r.classList.toggle('fill', S.fit === 'fill');
        document.getElementById('jnvTitleV1').textContent = S.title;
        document.getElementById('jnvPopV1').classList.remove('on');
        msg('⏳ Открываю…', false, 400);
        var b = bridge('setVideoFullscreenLock');
        if (b) { try { b.setVideoFullscreenLock(true, false); } catch (e) {} }
        poke();
        if (!S.loopOn) requestAnimationFrame(loop);

        var startAt = 0;
        try { startAt = parseFloat(localStorage.getItem(POS_KEY + url) || '0') || 0; } catch (e) {}
        var sess = S.openSession;
        var probeCtrl = new AbortController();
        var to = setTimeout(function () { probeCtrl.abort(); }, 9000);
        fetch('/api/video/native_probe_v1?src=' + encodeURIComponent(url) + '&t=' + Date.now(), { signal: probeCtrl.signal })
            .then(function (r) { return r.json(); })
            .catch(function () { return null; })
            .then(function (p) {
                clearTimeout(to);
                if (sess !== S.openSession) return;
                S.probe = (p && p.status === 'ok') ? p : null;
                syncBtns();
                if (S.probe && !S.probe.video_ok && S.probe.vcodec) {
                    msg('Формат видео «' + S.probe.vcodec + '» телефон сам не играет' + (OLD_SHUT ? '. Пока такое не открыть.' : ' — открываю в старом плеере…'));
                    if (!OLD_SHUT) setTimeout(function () { if (sess === S.openSession) openInOld(false); }, 900);
                    return;
                }
                if (S.probe && S.probe.need_prep) {
                    if (!S.probe.is_local_file) {
                        msg('Этот файл ещё качается, а его звук телефону нужно подготовить' + (OLD_SHUT ? '. Пробую играть как есть — если звука нет, открой, когда докачается.' : ' — открываю в старом плеере…'));
                        if (OLD_SHUT) { setTimeout(function () { if (sess === S.openSession) { msg(''); setSource(url, startAt); } }, 2500); return; }
                        setTimeout(function () { if (sess === S.openSession) openInOld(false); }, 900);
                        return;
                    }
                    prepare(startAt);
                    return;
                }
                setSource(url, startAt);
            });
    }

    function close(silent) {
        if (!S.open) return;
        var d = duration();
        if (d > 0) savePos(curTime(), d);
        S.open = false;
        S.openSession = (S.openSession || 0) + 1;
        clearInterval(S.prepPoll);
        cleanRev();
        S.rev = false;
        var v = vid();
        try { v.pause(); v.removeAttribute('src'); v.load(); } catch (e) {}
        msg('');
        var r = root();
        if (r) r.classList.remove('on', 'idle');
        if (!silent) {
            var b = bridge('setVideoFullscreenLock');
            if (b) { try { b.setVideoFullscreenLock(false, false); } catch (e) {} }
        }
    }
    window.closeJennyNativeVideoV1 = close;

    function openInOld(always) {
        if (OLD_SHUT) { msg('Старый плеер отключён.'); return; }
        var url = S.src, title = S.title, opts = S.opts, t = curTime();
        if (always) setMode('old');
        close();
        try { localStorage.setItem('jnvLastOldPosV1', String(t)); } catch (e) {}
        S.forceOld = true;
        try { window.openJennyVideoPlayerV130(url, title, opts); } finally { S.forceOld = false; }
    }

    // ------------------------------------------------------------------ перехват входа
    // повторная установка нужна, если какой-то модуль позже подменит вход; каждая обёртка помнит СВОЙ «предыдущий»
    function chainHasOurs(f) {
        for (var i = 0; f && i < 30; i++) { if (f._jnvWrappedV1) return true; f = f._jnvInnerV1; }
        return false;
    }
    function install() {
        var cur = window.openJennyVideoPlayerV130;
        if (typeof cur !== 'function' || cur._jnvWrappedV1) return;
        var inner = cur;
        var wrapped = function (streamUrl, titleStr, opts) {
            opts = opts || {};
            var s = String(streamUrl || '');
            var isYt = Boolean(opts.isYoutube) || s.indexOf('/api/youtube/') !== -1 || /\[YT\]|YouTube/i.test(String(titleStr || ''));
            // [FIX-YT-NATIVE-V1] пользователь: «ютуб аудио и видео — в отдельном плеере в стиле нашего видеоплеера»: раньше здесь было `&& !isYt`
            if ((OLD_SHUT || !S.forceOld) && !S.inWrapper && getMode() === 'native' && (!isYt || window._jnvYtNativeOffV1 !== true)) {
                openNative(s, titleStr, opts);
                return Promise.resolve(true);
            }
            // внутри цепочки могла остаться наша прежняя обёртка — она должна просто пропустить вызов дальше
            S.inWrapper = true;
            var r;
            try { r = inner.apply(this, arguments); } finally { S.inWrapper = false; }
            if (getMode() === 'old' && !isYt) setTimeout(addNativeChipToOld, 400);
            return r;
        };
        wrapped._jnvInnerV1 = inner;
        wrapped._jnvWrappedV1 = true;
        // флажок острова: его обёртка уже стоит внутри цепочки (или будет поставлена поверх нашей)
        if (cur._v262IslandHooked) wrapped._v262IslandHooked = true;
        window.openJennyVideoPlayerV130 = wrapped;
    }
    // в старом плеере — кнопка вернуться в «Родной»
    function addNativeChipToOld() {
        if (document.getElementById('jnvChipOldV1')) return;
        var closeBtn = document.querySelector('button[onclick*="closeVideoPlayerV130"]');
        if (!closeBtn || !closeBtn.parentElement) return;
        var b = document.createElement('button');
        b.type = 'button';
        b.id = 'jnvChipOldV1';
        b.className = closeBtn.className;
        b.textContent = '🎬 Родной';
        b.onclick = function (ev) {
            if (ev) ev.stopPropagation();
            var st = window._vidStateV130 || {};
            var url = st.currentUrl, title = st.currentTitle;
            setMode('native');
            try { window.closeVideoPlayerV130(); } catch (e) {}
            if (url) window.openJennyVideoPlayerV130(url, title, { torHash: st.torHash || undefined, torFileIdx: st.torFileIdx });
        };
        closeBtn.parentElement.insertBefore(b, closeBtn);
    }

    install();
    document.addEventListener('DOMContentLoaded', install);
    setTimeout(install, 1500);
    setTimeout(install, 5000);

    // «Назад» Android: пока открыт родной плеер, MainActivity зовёт toggleVideoNativeFullscreenV132 — закрываем видео
    function installBack() {
        var cur = window.toggleVideoNativeFullscreenV132;
        if (cur && cur._jnvBackV1) return;
        var w = function () {
            if (S.open && !S.mini) { // [FIX-VIDEO-NATIVE-MINI-V1] в маленьком окне «назад» работает как обычно в приложении
                var pop = document.getElementById('jnvPopV1');
                if (pop && pop.classList.contains('on')) { pop.classList.remove('on'); return; }
                close();
                return;
            }
            if (typeof cur === 'function') return cur.apply(this, arguments);
            var b = bridge('setVideoFullscreenLock');
            if (b) { try { b.setVideoFullscreenLock(false, false); } catch (e) {} }
        };
        w._jnvBackV1 = true;
        window.toggleVideoNativeFullscreenV132 = w;
    }
    installBack();
    setTimeout(installBack, 1500);
    setTimeout(installBack, 5000);


    // ================= [FIX-VIDEO-NATIVE-DECKB-V1] Дека Б управляет родным плеером =================
    // 20.12.2026, пользователь: «видео открывается но управлять я им не могу, оно не управляется декой б».
    // Нижняя панель (#bottomPlayerDock, слой 2147483050) лежит ПОВЕРХ родного плеера (2147483000), а её кнопки
    // привязаны к старому видео (#jennyVideoElV130). Пока родной плеер открыт:
    //  - сам плеер сжимается до верхнего края панели, чтобы панель не закрывала картинку (при повороте ⟳ —
    //    наоборот, плеер ложится поверх панели на весь экран);
    //  - тап по полосе Деки Б = перемотка, ▶/⏸ Деки Б = пауза, ⏮/⏭ = −10/+10 с;
    //  - время и заливка полосы Деки Б показывают родное видео.
    // Остальные кнопки (громкость, эквалайзер, спектр) пока работают как раньше — звук родного плеера идёт мимо
    // них (это отдельная большая работа).
    function dbDock() { return document.getElementById('bottomPlayerDock'); }
    function dbLayout() {
        var r = root();
        if (!r) return;
        if (!S.open) { r.style.bottom = ''; r.style.zIndex = ''; return; }
        if (S.mini) { r.style.bottom = ''; r.style.zIndex = ''; return; } // [FIX-VIDEO-NATIVE-MINI-V1] размеры мини-окна ставит его собственный код
        if (S.rot || S.full) { r.style.bottom = '0px'; r.style.zIndex = '2147483100'; return; }
        r.style.zIndex = '';
        var d = dbDock(), cut = 0;
        if (d) {
            var cs = getComputedStyle(d), rc = d.getBoundingClientRect();
            if (cs.display !== 'none' && cs.visibility !== 'hidden' && rc.height > 10 && rc.top < innerHeight) cut = Math.max(0, innerHeight - rc.top);
        }
        r.style.bottom = Math.round(cut) + 'px';
    }
    function dbPaint() {
        if (!S.open) return;
        var d = duration(), t = curTime();
        var f = document.getElementById('progressFillDeckB');
        if (f && d > 0) f.style.width = Math.max(0, Math.min(100, t / d * 100)).toFixed(2) + '%';
        var a = document.getElementById('currentTimeDeckB'); if (a) a.textContent = fmt(t);
        var b = document.getElementById('durationTimeDeckB'); if (b && d > 0) b.textContent = fmt(d);
        var c = document.getElementById('remainingTimeDeckB'); if (c && d > 0) c.textContent = '-' + fmt(Math.max(0, d - t));
        var n = document.getElementById('nowPlayingDeckB'); if (n && S.title && n.textContent !== S.title) n.textContent = S.title;
        var pb = document.getElementById('playPauseBtnDeckBV216');
        if (pb) pb.classList.toggle('jnv-db-playing', isPlaying());
    }
    setInterval(function () { if (S.open) { dbLayout(); dbPaint(); } else { var r = root(); if (r && r.style.bottom) dbLayout(); } }, 250);
    window.addEventListener('resize', dbLayout);

    // [FIX-VIDEO-NATIVE-DECKB-GESTURE-V1] 20.12.2026, пользователь: «реверс пусть включается так же, как в деке А, и
    // выключается так же; кнопку REV убери». Жесты на полосе Деки Б — как на полосе Деки А (ui_transport.js setupSeekZone):
    //  тап — перемотка в точку; держать левую треть (0,25 с) — реверс, пока держишь; держать правую — ускорение;
    //  держишь и тянешь вниз — режим фиксируется (🔒) и остаётся после отпускания; держать середину (0,16 с) —
    //  обратно в обычный ход. ⏮/⏭ — предыдущее/следующее видео из текущего списка; 🔊 и 🎚 — прозрачные ползунки.
    var dbDown = null;
    var DBSEL = '#playPauseBtnDeckBV216, #btnPrevDeckBV216, #btnNextDeckBV216, #volIconTriggerDeckBV216, #btnEqDeckBV216';
    function dbHit(ev, sel) { return ev.target && ev.target.closest ? ev.target.closest(sel) : null; }
    function dbEat(ev) { ev.stopImmediatePropagation(); ev.stopPropagation(); if (ev.cancelable) ev.preventDefault(); }
    // [FIX-DECKB-LANDSCAPE-V1] в повёрнутом плеере полоса Деки Б лежит поперёк экрана: «вдоль полосы» — это вниз по экрану,
    // а «вниз» для пользователя — влево по экрану. Пересчитываем касание в координаты самой полосы.
    function dbInRot(el) { return !!(S.rot && el && el.closest && el.closest('#jnvRootV1')); }
    function dbFrac(zone, ev) {
        var rc = zone.getBoundingClientRect();
        if (dbInRot(zone)) return (ev.clientY - rc.top) / Math.max(1, rc.height);
        return (ev.clientX - rc.left) / Math.max(1, rc.width);
    }
    function dbSeekFromEvent(zone, x, ev) {
        var rc = zone.getBoundingClientRect(), d = duration();
        if (Math.max(rc.width, rc.height) < 10 || !(d > 0)) return;
        var f = ev ? dbFrac(zone, ev) : (x - rc.left) / rc.width;
        seekTo(Math.max(0, Math.min(1, f)) * d);
        poke();
    }
    function scrubSpeed() {
        var vd = window.videoDeckV131, c = (vd && vd.config) || {}, a = window.appConfig || {};
        var v = parseFloat(c.defaultScrubSpeed) || parseFloat(a.defaultScrubSpeed) || 2.0;
        return Math.max(1.25, Math.min(4, v));
    }
    function lockLabel(t) {
        var el = document.getElementById('speedLockIndicatorDeckB');
        if (!el) return;
        if (!t) { el.style.display = 'none'; return; }
        el.style.display = 'block'; el.textContent = t;
    }
    S.scrub = null; // { side, locked, prevSpd }
    function scrubStart(side) {
        if (S.scrub) return;
        S.scrub = { side: side, locked: false, prevSpd: S.spd };
        try { navigator.vibrate(30); } catch (e) {}
        if (side === 'left') { if (!S.rev) startRev(curTime()); lockLabel('⏪ x' + S.spd); }
        else { S.spd = scrubSpeed(); applySpeed(); syncBtns(); lockLabel('⏩ x' + S.spd); }
    }
    function scrubStop() {
        var sc = S.scrub;
        if (!sc) return;
        S.scrub = null;
        if (sc.side === 'left') { if (S.rev) stopRev(true); }
        else { S.spd = sc.prevSpd || 1; applySpeed(); syncBtns(); }
        lockLabel('');
    }
    function scrubNormal() {
        try { navigator.vibrate(50); } catch (e) {}
        if (S.rev) stopRev(true);
        if (S.scrub && S.scrub.side === 'right') { S.spd = S.scrub.prevSpd || 1; }
        S.scrub = null;
        if (S.spd !== 1) { S.spd = 1; }
        applySpeed(); syncBtns();
        lockLabel('✅ Норм: x1');
        setTimeout(function () { if (!S.scrub) lockLabel(''); }, 1000);
    }
    ['pointerdown', 'touchstart', 'mousedown'].forEach(function (tp) {
        window.addEventListener(tp, function (ev) {
            if (!S.open) return;
            var z = dbHit(ev, '#seekZoneDeckB');
            var btn = dbHit(ev, DBSEL);
            if (!z && !btn) return;
            if (tp === 'pointerdown' && z) {
                var perc = dbFrac(z, ev); // [FIX-DECKB-LANDSCAPE-V1]
                var side = perc < 0.33 ? 'left' : (perc > 0.66 ? 'right' : 'center');
                dbDown = { x: ev.clientX, y: ev.clientY, side: side, seek: true, pulled: false, timer: null, rot: dbInRot(z) };
                var D = dbDown;
                D.timer = setTimeout(function () {
                    D.timer = null; D.seek = false;
                    if (side === 'center') scrubNormal(); else scrubStart(side);
                }, side === 'center' ? 160 : 250);
            }
            // [FIX-DECKB-TOUCH-V1] на кнопке не отменяем касание (preventDefault) — иначе телефон не присылает «нажатие»
            // (click) и кнопка молчит; так не работали громкость, ⏮/▶/⏭ и эквалайзер Деки Б. Только не пускаем дальше.
            if (z) dbEat(ev); else { ev.stopImmediatePropagation(); ev.stopPropagation(); }
        }, true);
    });
    ['pointermove', 'touchmove', 'mousemove'].forEach(function (tp) {
        window.addEventListener(tp, function (ev) {
            if (!S.open || !dbDown) return;
            dbEat(ev);
            if (tp !== 'pointermove') return;
            var D = dbDown, dy = D.rot ? (D.x - ev.clientX) : (ev.clientY - D.y); // [FIX-DECKB-LANDSCAPE-V1] «вниз» для пользователя
            if (D.side === 'center') { if (Math.abs(dy) > 15 && D.timer) { clearTimeout(D.timer); D.timer = null; D.seek = false; } return; }
            if (Math.abs(dy) > (D.rot ? window.innerWidth : window.innerHeight) * 0.05) {
                if (D.timer) { clearTimeout(D.timer); D.timer = null; }
                D.seek = false;
                if (!S.scrub) scrubStart(D.side);
                if (!D.pulled) { D.pulled = true; try { navigator.vibrate(15); } catch (e) {} }
            }
        }, true);
    });
    ['pointerup', 'touchend', 'mouseup', 'click'].forEach(function (tp) {
        window.addEventListener(tp, function (ev) {
            if (!S.open) return;
            var z = dbHit(ev, '#seekZoneDeckB');
            var btn = dbHit(ev, DBSEL);
            if (!z && !btn && !dbDown) return;
            if (btn && !z && !dbDown && tp !== 'click') { ev.stopImmediatePropagation(); ev.stopPropagation(); return; } // [FIX-DECKB-TOUCH-V1]
            dbEat(ev);
            if (tp === 'pointerup' && dbDown) {
                var D = dbDown; dbDown = null;
                if (D.timer) { clearTimeout(D.timer); D.timer = null; }
                if (D.seek) {
                    var zz = document.getElementById('seekZoneDeckB');
                    if (zz) dbSeekFromEvent(zz, ev.clientX, ev);
                } else if (S.scrub) {
                    if (D.pulled) { S.scrub.locked = true; lockLabel('🔒 ' + (S.scrub.side === 'left' ? '⏪' : '⏩') + ' x' + S.spd); }
                    else if (!S.scrub.locked) scrubStop();
                }
                return;
            }
            if (tp !== 'click' || !btn) return;
            if (btn.id === 'playPauseBtnDeckBV216') { togglePlay(); poke(); }
            else if (btn.id === 'btnPrevDeckBV216') playAdjacent(-1, false);
            else if (btn.id === 'btnNextDeckBV216') playAdjacent(1, false);
            else if (btn.id === 'volIconTriggerDeckBV216') { if (window.jnvMixToggleV1) window.jnvMixToggleV1('vol'); }
            else if (btn.id === 'btnEqDeckBV216') { if (window.jnvMixToggleV1) window.jnvMixToggleV1('eq'); }
        }, true);
    });
    window.addEventListener('pointercancel', function () { if (dbDown && dbDown.timer) clearTimeout(dbDown.timer); dbDown = null; if (S.scrub && !S.scrub.locked) scrubStop(); }, true);
    // [FIX-VIDEO-NATIVE-TIMERS-V1] пользователь: «реверс не жестом — тапами по таймерам меняется направление».
    // Как в Деке Б: тап по левому таймеру — реверс (x1), тап по правому — прямой ход (x1); удержание таймера —
    // быстрая перемотка в ту сторону, скорость растёт по параболе (как ui_holdseek_v426.js), отпустил — играет дальше.
    var TB = null;
    function tbFind(ev) { return dbHit(ev, '#leftTimeBlockDeckB, #rightTimeBlockDeckB'); }
    window.addEventListener('pointerdown', function (ev) {
        if (!S.open) return;
        var el = tbFind(ev); if (!el) return;
        dbEat(ev);
        var dir = el.id === 'leftTimeBlockDeckB' ? -1 : 1;
        TB = { dir: dir, x: ev.clientX, y: ev.clientY, held: false, t0: 0, pos: 0, wasPlaying: false, iv: null };
        var T = TB;
        T.timer = setTimeout(function () {
            T.timer = null; T.held = true;
            try { navigator.vibrate(25); } catch (e) {}
            T.wasPlaying = isPlaying(); T.wasRev = S.rev;
            if (S.rev) stopRev(false); // перемотка идёт по обычному видео
            try { vid().pause(); } catch (e) {}
            T.pos = curTime(); T.t0 = performance.now(); T.last = T.t0; T.lastSeek = 0;
            T.iv = setInterval(function () {
                var now = performance.now(), held = (now - T.t0) / 1000, dt = (now - T.last) / 1000; T.last = now;
                var d = duration() || 0;
                // [FIX-DECKB-HOLDSEEK-V2] 20.12.2026, пользователь: «боковые таймеры — перемотка 20 с за секунду, с шагом
                // 0,1; через 5 с должно мотаться по t удержания²; при удержании от 180 мс». Было 10+10·t², потолок d/3.
                var spd = held < 5 ? 20 : held * held;
                T.pos = Math.max(0, Math.min(d > 0 ? d - 0.3 : T.pos, T.pos + T.dir * spd * dt));
                T.lastSeek = now; try { vid().currentTime = T.pos; } catch (e) {}
                var a = document.getElementById('currentTimeDeckB'); if (a) a.textContent = fmt(T.pos);
                var rr = document.getElementById('remainingTimeDeckB'); if (rr && d > 0) rr.textContent = '-' + fmt(Math.max(0, d - T.pos));
            }, 100);
        }, 180);
    }, true);
    window.addEventListener('pointermove', function (ev) {
        if (!TB || TB.held || !TB.timer) return;
        if (Math.abs(ev.clientX - TB.x) > 14 || Math.abs(ev.clientY - TB.y) > 14) { clearTimeout(TB.timer); TB.timer = null; TB.cancel = true; }
    }, true);
    function tbEnd(ev, cancelled) {
        if (!TB) return;
        var T = TB; TB = null;
        if (ev) dbEat(ev);
        if (T.timer) { clearTimeout(T.timer); T.timer = null; }
        if (T.held) {
            clearInterval(T.iv);
            try { vid().currentTime = T.pos; } catch (e) {}
            if (T.wasRev) startRev(T.pos, !T.wasPlaying);
            else if (T.wasPlaying) vid().play().catch(function () {});
            poke();
            return;
        }
        if (cancelled || T.cancel) return;
        if (T.dir < 0) { if (!S.rev) startRev(curTime()); }
        else { if (S.rev) stopRev(true); else if (!isPlaying()) togglePlay(); }
        poke();
    }
    window.addEventListener('pointerup', function (ev) { if (TB) tbEnd(ev, false); }, true);
    window.addEventListener('pointercancel', function () { if (TB) tbEnd(null, true); }, true);
    ['click', 'touchstart', 'touchend', 'mousedown', 'mouseup'].forEach(function (tp) {
        window.addEventListener(tp, function (ev) { if (S.open && tbFind(ev)) dbEat(ev); }, true);
    });
    // ⏮/⏭: соседнее видео из текущего списка Деки Б (та же очередь, что у старого плеера)
    function playAdjacent(dir, auto) {
        if (window.jnvCtxAdjacentV1 && window.jnvCtxAdjacentV1(dir, auto)) return; // [FIX-VIDEO-NATIVE-PLAYLIST-V1] сначала — список, откуда открыто видео
        if (typeof window.playAdjacentVideoDeckBV216 !== 'function') { if (!window.JNV_NO_MID_V1) skip(dir * 10); return; }
        var st = window._vidStateV130 = window._vidStateV130 || {};
        var keep = { t: st.currentTitle, a: st.active, p: st.pipMode };
        st.currentTitle = S.title; st.active = true; st.pipMode = false;
        try { window.playAdjacentVideoDeckBV216(dir, null, auto); }
        finally { st.currentTitle = keep.t; st.active = keep.a; st.pipMode = keep.p; }
    }
    window.jnvPlayAdjacentV1 = playAdjacent;
    // конец видео в прямом ходе — следующая серия, как в старом плеере
    document.addEventListener('ended', function (ev) {
        if (!ev.target || ev.target.id !== 'jnvVidV1' || !S.open || S.rev) return;
        setTimeout(function () { if (S.open && !S.rev && vid().ended) playAdjacent(1, true); }, 600);
    }, true);
    // ================= END [FIX-VIDEO-NATIVE-DECKB-V1] =================

    // ================= [FIX-VIDEO-NATIVE-DECKB-AUDIO-V1] Звук родного плеера через Деку Б =================
    // 20.12.2026, пользователь: «панель лучше не трогать, просто пусти звук через нее».
    // Звук всех трёх видео родного плеера (обычное + два для реверса) подаётся на вход цепочки Деки Б
    // (videoDeckV131.inputMixer): дальше её предусилитель, эквалайзер, компрессоры, громкость и спектр.
    // Подаём не на вход старого видео (htmlGain): старый плеер сам глушит его, когда стоит/реверсит.
    // В меню 🎬 ▾ можно переключить «напрямую» (мимо обработки) — если вдруг звук отстанет от картинки
    // (цепочка обработки добавляет задержку, особенно на Bluetooth). Выбор хранится в jnvAudioRouteV1.
    var AR_KEY = 'jnvAudioRouteV1';
    window.jnvAudioViaDeckBV1 = function () { try { return (localStorage.getItem(AR_KEY) || 'deckb') === 'deckb'; } catch (e) { return true; } };
    var AR = { srcs: [], out: null, ctx: null, via: null };
    window.jnvRouteAudioV1 = function () {
        // [FIX-VIDEO-NATIVE-NO-REBUILD-V1] initVideoDeckAudioV131 в конце ВСЕГДА пересобирает всю цепочку Деки Б
        // (свёртка, компрессоры…) — раньше это происходило на каждом play/playing, то есть после каждой перемотки и
        // подгрузки: короткий провал/щелчок звука. Теперь цепочку создаём один раз, дальше только будим.
        var vd0 = window.videoDeckV131;
        if (!vd0 || !vd0.ctx || !vd0.inputMixer) {
            try {
                if (typeof window.initVideoDeckAudioV131 === 'function') window.initVideoDeckAudioV131();
            } catch (e) {}
        }
        var vd = window.videoDeckV131;
        if (!vd || !vd.ctx || !vd.inputMixer) return false;
        try {
            if (!AR.out || AR.ctx !== vd.ctx) {
                AR.ctx = vd.ctx;
                AR.out = vd.ctx.createGain();
                AR.out.gain.value = 1.0;
                AR.srcs = [];
                [vid(), revEl(0), revEl(1), document.getElementById('jnvSndV1')].forEach(function (el) {
                    if (!el) return;
                    var n = vd.ctx.createMediaElementSource(el);
                    n.connect(AR.out);
                    AR.srcs.push(n);
                });
                AR.via = null;
            }
            var want = window.jnvAudioViaDeckBV1() ? 'deckb' : 'direct';
            if (AR.via !== want) {
                try { AR.out.disconnect(); } catch (e) {}
                AR.out.connect(want === 'deckb' ? vd.inputMixer : vd.ctx.destination);
                AR.via = want;
            }
            if (vd.ctx.state === 'suspended') vd.ctx.resume().catch(function () {});
            return true;
        } catch (e) {
            try { console.warn('[jnv] audio route', e); } catch (e2) {}
            return false;
        }
    };
    window.jnvToggleAudioRouteV1 = function () {
        var nv = window.jnvAudioViaDeckBV1() ? 'direct' : 'deckb';
        try { localStorage.setItem(AR_KEY, nv); } catch (e) {}
        window.jnvRouteAudioV1();
        msg(nv === 'deckb' ? '🎚 Звук идёт через Деку Б' : '🔈 Звук идёт напрямую', false, 0);
        setTimeout(function () { msg(''); }, 1800);
    };
    // Если контекст звука Деки Б уснул (Android его иногда усыпляет) — будим, пока видео играет.
    setInterval(function () {
        if (!S.open || !AR.ctx) return;
        if (AR.ctx.state === 'suspended' && isPlaying()) AR.ctx.resume().catch(function () {});
    }, 1000);
    ['play', 'playing'].forEach(function (tp) {
        document.addEventListener(tp, function (ev) {
            var t = ev.target;
            if (t && t.id && /^jnv(Vid|RevA|RevB)V1$/.test(t.id)) window.jnvRouteAudioV1();
        }, true);
    });
    // ================= END [FIX-VIDEO-NATIVE-DECKB-AUDIO-V1] =================

    // ================= [FIX-VIDEO-NATIVE-AVSYNC-V1] Автоподстройка звука под картинку =================
    // 20.12.2026, пользователь: «автопоправку бы сделать чёткую, чтобы не было даже кнопки или настройки».
    // Замер на телефоне: звук через обработку выходит с задержкой ~0,34 с (Bluetooth), а картинка — сразу.
    // Поэтому звук играет отдельный скрытый <audio> (тот же файл) на эту задержку ВПЕРЕДИ картинки, а у самого
    // видео звук выключен. Задержку телефон сообщает сам (outputLatency + baseLatency) и пересчитывается
    // постоянно — подключил/отключил наушники, и поправка меняется сама. Мелкий уход выравнивается скоростью
    // звука (на 1–5 %, на слух незаметно), большой — перескоком. В реверсе звук идёт как раньше, из кусочков.
    var AV = { on: false, lastSeekTs: 0, stats: { lat: 0, diff: 0, seeks: 0 } };
    window.jnvAvStatsV1 = AV.stats;
    function snd() { return document.getElementById('jnvSndV1'); }
    function avLatency() {
        var vd = window.videoDeckV131, c = vd && vd.ctx;
        if (!c) return 0;
        var l = (Number(c.outputLatency) || 0) + (Number(c.baseLatency) || 0);
        return Math.max(0, Math.min(1.0, l));
    }
    function avStop() {
        var a = snd();
        if (a && !a.paused) { try { a.pause(); } catch (e) {} }
    }
    function avTick() {
        var v = vid(), a = snd();
        if (!v || !a) return;
        var usable = S.open && !S.rev && S.playUrl && AR.out && AR.ctx && AR.ctx.state === 'running';
        if (!usable) {
            avStop();
            if (v.muted && (!S.open || S.rev || !AR.out)) v.muted = false;
            return;
        }
        if (a.getAttribute('data-src') !== S.playUrl) {
            a.setAttribute('data-src', S.playUrl);
            a.src = S.playUrl;
            try { a.load(); } catch (e) {}
        }
        if (a.error) { v.muted = false; return; } // звук отдельно не открылся — пусть играет само видео
        if (!v.muted) v.muted = true;
        var lat0 = avLatency();
        // [FIX-VIDEO-NATIVE-AVTRIM-V1] ручная поправка из «радара» Деки Б (±0,1 с) — тоже учитывается
        var trim = Number(window._jennyVideoUserAvTrimSecV367) || 0;
        if (Math.abs(trim) <= 2) lat0 = Math.max(0, lat0 + trim);
        AV.lat = (AV.lat === undefined || Math.abs(lat0 - AV.lat) > 0.15) ? lat0 : AV.lat * 0.97 + lat0 * 0.03; // [FIX-VIDEO-NATIVE-AVSYNC-SOFT-V1] без дрожи
        var lat = AV.lat;
        AV.stats.lat = Math.round(lat * 1000);
        var vplaying = !v.paused && !v.ended && v.readyState >= 3 && !v.seeking;
        if (!vplaying) { avStop(); return; }
        var target = v.currentTime + lat * (v.playbackRate || 1);
        var now = performance.now();
        // [FIX-VIDEO-NATIVE-AVSYNC-END-V1] звук впереди картинки и кончается раньше; play() у доигравшего звука
        // начинает его с нуля — в конце каждого ролика проскакивал кусочек начала. У конца звук просто ждёт.
        var ad = a.duration;
        if (isFinite(ad) && ad > 0 && (a.ended || target >= ad - 0.05)) return;
        if (a.paused || a.readyState < 2) {
            if (now - AV.lastSeekTs > 400) { try { a.currentTime = target; } catch (e) {} AV.lastSeekTs = now; AV.reset = true; }
            a.playbackRate = v.playbackRate || 1;
            a.play().catch(function () {});
            return;
        }
        // [FIX-VIDEO-NATIVE-AVSYNC-SOFT-V1] пользователь: «звук щёлкает». Замер: скорость звука дёргалась 10 раз в
        // секунду (0,98…1,05) из-за шума в измерениях — каждое изменение скорости давало щелчок. Теперь: измерения
        // сглаживаются, ±30 мс не трогаем вообще, скорость меняется не чаще раза в 1,5 с и не больше чем на 1 %,
        // без «сохранения тона» (простое ускорение, без нарезки звука — она и щёлкала).
        try { if (a.preservesPitch !== false) a.preservesPitch = false; } catch (e) {}
        var raw = a.currentTime - target; // >0 — звук впереди нужного
        AV.ema = (AV.ema === undefined || AV.reset) ? raw : AV.ema * 0.85 + raw * 0.15;
        AV.reset = false;
        var diff = AV.ema;
        AV.stats.diff = Math.round(diff * 1000);
        var base = v.playbackRate || 1;
        if (Math.abs(raw) > 0.25 && Math.abs(diff) > 0.25) {
            if (now - AV.lastSeekTs > 1500) { try { a.currentTime = target; } catch (e) {} AV.lastSeekTs = now; AV.stats.seeks++; AV.reset = true; }
            a.playbackRate = base;
            AV.rateTs = now;
            return;
        }
        if (AV.rateTs && now - AV.rateTs < 1500) return;
        var want = base;
        if (Math.abs(diff) > 0.03) want = base * (1 - Math.max(-0.01, Math.min(0.01, diff * 0.1)));
        if (Math.abs(want - a.playbackRate) > 0.002) { a.playbackRate = want; AV.rateTs = now; }
    }
    setInterval(avTick, 100);
    // ================= END [FIX-VIDEO-NATIVE-AVSYNC-V1] =================

    // ================= [FIX-FRAMEGEN-NATIVE-V1] 120 Гц (дорисовка кадров) в родном плеере =================
    // 20.12.2026, пользователь: «перенеси, если он реально рисует». Движок из ui_framegen.js теперь берёт кадры у
    // родного видео (там 3 места подменены на jnvFramegenVideoV1/jnvFramegenStageV1). Здесь — кнопка ⚡ 120 и
    // ЧЕСТНЫЙ счётчик: считаем, что реально ушло на экран (не настройку), и пропуски экрана.
    // [FIX-FRAMEGEN-MODES-V1] 20.12.2026, пользователь: «120 всегда, удвоение, либо автоопределение: движок пробует
    // гнать 120, видит плохо — пробует удвоение, видит норм — оставляет, видит плохо — пишет «похоже ваш телефон
    // слабоват, лучше не включать». Остыл — назад вверх НЕ лезть: лучше всегда одинаково».
    // Решение авто запоминается для разрешения видео (sd/720/1080) — в следующий раз без проверки.
    var FG_MODE_KEY = 'jnvFgModeV1', FG_AUTO_KEY = 'jnvFgAutoV1:';
    var FG = { mode: 'off', level: 'off', auto: null, peakHz: 0, quietUntil: 0,
               stats: { screenHz: 0, real: 0, synth: 0, out: 0, miss: 0, ok: false } };
    try {
        FG.mode = localStorage.getItem(FG_MODE_KEY) || (localStorage.getItem('jnv120V1') === '1' ? '120' : 'off');
        if (['off', 'auto', '120', 'x2'].indexOf(FG.mode) < 0) FG.mode = 'off';
    } catch (e) {}
    window.jnv120StatsV1 = FG.stats;
    window.jnvFgStateV1 = FG;
    function fgOn() { return S.open && !S.rev && FG.level !== 'off'; }
    window.jnvFramegenVideoV1 = function () { return fgOn() ? vid() : null; };
    window.jnvFramegenStageV1 = function () { return S.open ? document.getElementById('jnvStageV1') : null; };
    // [FIX-FRAMEGEN-FIT-V1] движок спрашивает у родного плеера режим (раньше брал у видео пустое → «целиком» и спорил с обрезкой)
    window.jnvFitCssV1 = function () { return S.open ? (S.fit === 'cover' ? 'cover' : (S.fit === 'fill' ? 'fill' : 'contain')) : null; };
    function fgBucket() { var h = vid() ? vid().videoHeight : 0; return h >= 1000 ? '1080' : (h >= 700 ? '720' : 'sd'); }
    function fgQuiet(ms) { FG.quietUntil = Math.max(FG.quietUntil, performance.now() + (ms || 3000)); }
    function fgSetLevel(lv) {
        FG.level = lv;
        window._jfgQuantV1 = (lv === 'x2') ? 2 : 0;
        window._jfgLastDrawAlphaV1 = -1;
        if (lv === 'off') {
            var m = window._jv166Metrics;
            if (m) m.mode = 'off';
            window._jennyExp120HzEnabledV205 = false;
        }
        fgQuiet(3000);
    }
    function fgStartMode() {
        if (FG.mode !== 'auto') { FG.auto = null; fgSetLevel(FG.mode); return; }
        var saved = null;
        try { saved = localStorage.getItem(FG_AUTO_KEY + fgBucket()); } catch (e) {}
        if (saved === '120' || saved === 'x2' || saved === 'off') {
            FG.auto = { phase: 'done', sec: 0, bad: 0, recent: [] };
            fgSetLevel(saved);
        } else {
            FG.auto = { phase: 'test', sec: 0, bad: 0, recent: [] };
            fgSetLevel('120');
        }
    }
    window.jnvSetFgModeV1 = function (mode) {
        FG.mode = mode;
        try { localStorage.setItem(FG_MODE_KEY, mode); } catch (e) {}
        if (mode === 'auto') { try { localStorage.removeItem(FG_AUTO_KEY + fgBucket()); } catch (e) {} } // выбрал «Авто» заново — проверяем заново
        fgStartMode();
        fgApply();
        var t = { off: '🎞 Дорисовка выключена — родные кадры файла', auto: '⚡ Авто: пробую 120, если телефон не тянет — удвоение',
                  '120': '⚡ 120 всегда', x2: '⚡ Удвоение кадров' }[mode];
        msg(t, false, 0);
        setTimeout(function () { msg(''); }, 2200);
    };
    window.jnvToggle120V1 = function () { window.jnvSetFgModeV1(FG.mode === 'off' ? 'auto' : 'off'); }; // старое имя
    // раз в секунду: решение авто по честному счётчику
    function fgAuto() {
        var st = FG.stats, v = vid();
        if (st.screenHz > FG.peakHz) FG.peakHz = st.screenHz;
        var A = FG.auto;
        if (FG.mode !== 'auto' || !A || FG.level === 'off') return;
        var usable = S.open && !S.rev && v && !v.paused && !v.seeking && v.readyState >= 3 &&
                     document.visibilityState === 'visible' && performance.now() > FG.quietUntil && st.out > 0;
        if (!usable) return;
        var bad = (st.miss >= 3) || (FG.peakHz >= 50 && st.screenHz < FG.peakHz * 0.88);
        if (A.phase === 'test') {
            A.sec++; if (bad) A.bad++;
            if (A.sec < 15) return; // 15 с ровной картинки на ступень; дальше — постоянный присмотр ниже (нагрев приходит через минуты)
            if (A.bad >= 3) {
                if (FG.level === '120') { A.sec = 0; A.bad = 0; fgSetLevel('x2'); msg('⚡ 120 телефон не тянет — пробую удвоение', false, 0); setTimeout(function () { msg(''); }, 2200); return; }
                fgSetLevel('off'); A.phase = 'done';
                try { localStorage.setItem(FG_AUTO_KEY + fgBucket(), 'off'); } catch (e) {}
                msg('📱 Похоже, телефон слабоват для дорисовки на таком видео — лучше не включать. Дорисовка выключена.', false, 0);
                setTimeout(function () { msg(''); }, 5000);
                return;
            }
            A.phase = 'done';
            try { localStorage.setItem(FG_AUTO_KEY + fgBucket(), FG.level); } catch (e) {}
            return;
        }
        // уже решено: вверх не лезем; если долго плохо (5 из 8 с) — на ступень ниже и запоминаем
        A.recent.push(bad ? 1 : 0); if (A.recent.length > 12) A.recent.shift();
        var sum = A.recent.reduce(function (x, y) { return x + y; }, 0);
        if (A.recent.length >= 12 && sum >= 7) {
            var nx = (FG.level === '120') ? 'x2' : 'off';
            A.recent = [];
            fgSetLevel(nx);
            try { localStorage.setItem(FG_AUTO_KEY + fgBucket(), nx); } catch (e) {}
            if (nx === 'off') { msg('📱 Похоже, телефон слабоват для дорисовки — лучше не включать. Дорисовка выключена.', false, 0); setTimeout(function () { msg(''); }, 5000); }
        }
    }
    function fgApply() {
        var m = window._jv166Metrics;
        var on = fgOn();
        if (m) {
            if (on && m.mode !== '120' && m.mode !== 'split') m.mode = '120';
            if (on) window._jennyExp120HzEnabledV205 = true;
        }
        var cv = document.getElementById('jv166InterpCanvas');
        if (cv && on && cv.parentElement && cv.parentElement.id === 'jnvStageV1') {
            if (cv.style.getPropertyPriority('display') === 'important') cv.style.removeProperty('display');
            cv.style.objectFit = S.fit === 'cover' ? 'cover' : (S.fit === 'fill' ? 'fill' : 'contain');
        }
        if (cv && !on && cv.parentElement && cv.parentElement.id === 'jnvStageV1') cv.style.display = 'none';
        var sel = document.getElementById('jnvFgSelV1');
        if (sel) {
            if (sel.value !== FG.mode) sel.value = FG.mode;
            sel.classList.toggle('on', FG.mode !== 'off');
            var st = FG.stats, A = FG.auto;
            var fps = (on && st.out) ? (' · ' + st.out + ' к/с') : '';
            var lvName = { '120': '120', x2: 'удвоение', off: 'выкл' }[FG.level];
            var autoTxt = '⚡ Авто';
            if (FG.mode === 'auto' && A) {
                if (A.phase === 'test') autoTxt = '⚡ Авто · проверяю ' + lvName + '…';
                else if (FG.level === 'off') autoTxt = '⚡ Авто · телефон слабоват';
                else autoTxt = '⚡ Авто · ' + lvName + fps;
            } else autoTxt = '⚡ Авто';
            var txt = { off: '⚡ Дорисовка: выкл', auto: autoTxt, '120': '⚡ 120 всегда' + (FG.mode === '120' ? fps : ''), x2: '⚡ Удвоение' + (FG.mode === 'x2' ? fps : '') };
            for (var i = 0; i < sel.options.length; i++) {
                var o = sel.options[i], t2 = txt[o.value];
                if (t2 && o.textContent !== t2) o.textContent = t2;
            }
        }
    }
    document.addEventListener('change', function (ev) {
        if (ev.target && ev.target.id === 'jnvFgSelV1') window.jnvSetFgModeV1(ev.target.value);
    }, true);
    document.addEventListener('seeking', function (ev) { if (ev.target && ev.target.id === 'jnvVidV1') fgQuiet(3000); }, true);
    document.addEventListener('playing', function (ev) { if (ev.target && ev.target.id === 'jnvVidV1') fgQuiet(2500); }, true);
    document.addEventListener('loadedmetadata', function (ev) { if (ev.target && ev.target.id === 'jnvVidV1') { fgStartMode(); fgApply(); } }, true);
    // честный счётчик: перехватываем рисование только для холста дорисовки
    (function () {
        var P = (typeof WebGL2RenderingContext !== 'undefined') ? WebGL2RenderingContext.prototype : null;
        if (!P || P._jnvFgProbeV1) return;
        P._jnvFgProbeV1 = true;
        var c = { real: 0, synth: 0, out: 0, alpha: 1 };
        var oBind = P.bindFramebuffer, oU1 = P.uniform1f, oDraw = P.drawArrays, oTex = P.texImage2D;
        function mine(g) { return g && g.canvas && g.canvas.id === 'jv166InterpCanvas'; }
        P.bindFramebuffer = function (t, fb) { if (mine(this)) this._jnvFb = fb; return oBind.apply(this, arguments); };
        P.uniform1f = function (l, v) { if (l && l._uName === 'u_alpha' && mine(this)) c.alpha = v; return oU1.apply(this, arguments); };
        P.texImage2D = function () {
            var a = arguments[arguments.length - 1];
            if (a && a.tagName === 'VIDEO' && mine(this) && a.id === 'jnvVidV1') c.realUp = (c.realUp || 0) + 1;
            return oTex.apply(this, arguments);
        };
        P.drawArrays = function (mode, f, n) {
            if (mine(this) && !this._jnvFb && n === 4) {
                c.out++;
                if (c.alpha < 0.999) c.synth++; else c.real++;
            }
            return oDraw.apply(this, arguments);
        };
        var ticks = 0, miss = 0, lastT = 0, t0 = performance.now();
        function raf(t) {
            ticks++;
            if (lastT && FG.stats.screenHz > 30 && (t - lastT) > 1.6 * (1000 / FG.stats.screenHz)) miss++;
            lastT = t;
            if (t - t0 >= 1000) {
                var sec = (t - t0) / 1000;
                FG.stats.screenHz = Math.round(ticks / sec);
                FG.stats.out = Math.round(c.out / sec);
                FG.stats.synth = Math.round(c.synth / sec);
                FG.stats.real = Math.round((c.realUp || 0) / sec); // настоящих кадров файла, взятых в дорисовку
                FG.stats.miss = miss;
                FG.stats.ok = c.out > 0;
                c.out = 0; c.synth = 0; c.real = 0; c.realUp = 0; ticks = 0; miss = 0; t0 = t;
                if (S.open) { fgAuto(); fgApply(); }
            }
            requestAnimationFrame(raf);
        }
        requestAnimationFrame(raf);
    })();
    setInterval(function () { if (S.open) fgApply(); }, 300);
    // [FIX-FRAMEGEN-NATIVE-V1] старая «лаборатория» регулярно пересчитывает режим по своим флажкам и ставит 'off' —
    // пока родной плеер открыт и ⚡ 120 включена, её решение поправляем сразу после неё (иначе режим мигал вкл/выкл).
    function fgWrapLab() {
        var f = window.updateActiveEngineModeV209;
        if (typeof f !== 'function' || f._jnvFgV1) return;
        var w = function () {
            var r = f.apply(this, arguments);
            if (fgOn()) {
                if (window._jv166Metrics && window._jv166Metrics.mode === 'off') window._jv166Metrics.mode = '120';
                window._jennyExp120HzEnabledV205 = true;
                var cv = document.getElementById('jv166InterpCanvas');
                if (cv && cv.style.getPropertyPriority('display') === 'important') cv.style.removeProperty('display');
            }
            return r;
        };
        w._jnvFgV1 = true;
        window.updateActiveEngineModeV209 = w;
    }
    fgWrapLab();
    setTimeout(fgWrapLab, 1500);
    setTimeout(fgWrapLab, 5000);
    // ================= END [FIX-FRAMEGEN-NATIVE-V1] =================

    // ================= [FIX-VIDEO-NATIVE-DECKS-V1] Дека Б включается сама, Дека А прячется, если пустая =================
    // 20.12.2026, пользователь: «прикрути деку Б к звуку, пусть сама включается, и если ничего не играет из аудио —
    // прятать деку А; если хотя бы на паузе — не прятать. Звук и управление видео — только в деку Б; «напрямую»
    // можно оставить, но управление связать с декой Б».
    // Открыли видео → Дека Б включена (иначе её выход заглушён: masterAntiClickGain = 0). Дека А прячется, только
    // если в ней ничего не загружено (нет файла, не играет студийный буфер). Закрыли видео → Дека А возвращается,
    // если её прятали мы. В общее сохранённое состояние дек это не пишется.
    var DK = { hidA: false, wasB: null, applied: false };
    function deckAHasSomething() {
        try {
            if (typeof window.isDeckAActuallyPlayingV232 === 'function' && window.isDeckAActuallyPlayingV232()) return true;
        } catch (e) {}
        var a = document.getElementById('audioPlayer');
        if (a && (a.currentSrc || a.getAttribute('src'))) return true; // играет или на паузе
        if (window.studioBuffer || window.studioSourceNode || window.isStudioPlaying) return true;
        return false;
    }
    function deckSync() {
        try { if (typeof window.syncDualDeckVisibilityAndAudioV211 === 'function') window.syncDualDeckVisibilityAndAudioV211(); } catch (e) {}
        try { if (typeof window.syncAllControlsToActiveDeckV131 === 'function') window.syncAllControlsToActiveDeckV131(); } catch (e) {}
        try { if (typeof window.renderDeckSwitchBannersV131 === 'function') window.renderDeckSwitchBannersV131(); } catch (e) {}
    }
    function decksOnOpen() {
        var d = window._jennyDualDeckV211;
        if (!d) return;
        if (!DK.applied) { DK.wasB = d.deckB; DK.hidA = false; DK.applied = true; }
        var changed = false;
        if (!d.deckB) { d.deckB = true; changed = true; }
        if (d.deckA && !deckAHasSomething()) { d.deckA = false; DK.hidA = true; changed = true; }
        d.uiFocus = 'video';
        if (changed) deckSync();
    }
    function decksOnClose() {
        var d = window._jennyDualDeckV211;
        if (!d || !DK.applied) return;
        if (DK.hidA) d.deckA = true;
        if (DK.wasB === false && !(window._vidStateV130 && window._vidStateV130.active)) d.deckB = false;
        d.uiFocus = d.deckA ? 'music' : 'video';
        DK.applied = false; DK.hidA = false;
        deckSync();
    }
    var dkWasOpen = false;
    setInterval(function () {
        if (S.open && !dkWasOpen) { dkWasOpen = true; decksOnOpen(); }
        else if (!S.open && dkWasOpen) { dkWasOpen = false; decksOnClose(); }
        if (!S.open) return;
        var d = window._jennyDualDeckV211;
        // пока видео открыто: Дека А пустая и спрятана — а если в неё что-то включили, сразу показываем
        if (d && DK.hidA && !d.deckA && deckAHasSomething()) { d.deckA = true; DK.hidA = false; deckSync(); }
        // если Деку Б выключили вручную — видео замолкает и встаёт на паузу (звук видео живёт только в Деке Б)
        if (d && !d.deckB && isPlaying()) { try { togglePlay(); } catch (e) {} }
        // «напрямую»: мимо обработки, но громкость — с Деки Б
        var vd = window.videoDeckV131;
        if (AR.out && vd && vd.gainNode) {
            var g = (AR.via === 'direct') ? vd.gainNode.gain.value : 1.0;
            if (d && !d.deckB) g = 0;
            if (vd.mixMode === 'music_only') g = 0; // [FIX-VIDEO-NATIVE-DECKS-V1] микшер «только Музыка» глушит видео и в «напрямую»
            if (Math.abs(AR.out.gain.value - g) > 0.001) AR.out.gain.value = g;
        }
    }, 300);
    // ================= END [FIX-VIDEO-NATIVE-DECKS-V1] =================

    // ================= [FIX-VIDEO-NATIVE-FULL-V1] «Во весь экран» с автоповоротом =================
    // 20.12.2026, пользователь: «кнопка во весь экран должна сама определять лучшее положение — 90° или вертикально,
    // в зависимости от разрешения». Широкое видео на вертикально стоящем телефоне — поворот на 90°, вертикальное или
    // квадратное — вертикально; плеер ложится поверх панели дек. Повторное нажатие — обратно. ⟳ крутит вручную.
    S.full = false;
    function bestRot() {
        var v = vid(), w = v ? v.videoWidth : 0, h = v ? v.videoHeight : 0;
        if (!w || !h) return false;
        var phonePortrait = window.innerHeight >= window.innerWidth;
        var videoWide = w > h * 1.1;
        return phonePortrait ? videoWide : !videoWide && h > w * 1.1;
    }
    function toggleFull() {
        S.full = !S.full;
        if (S.full) { S.fullPrevRot = S.rot; S.rot = bestRot(); }
        else { S.rot = false; }
        root().classList.toggle('rot', S.rot);
        var b = document.getElementById('jnvFullBtnV1');
        if (b) { b.classList.toggle('on', S.full); b.textContent = S.full ? '🗗' : '⛶'; }
        dbLayout();
        poke();
    }
    window.jnvToggleFullV1 = toggleFull;
    // при закрытии видео — выходим из полного экрана, чтобы следующее открылось обычно
    setInterval(function () {
        if (!S.open && S.full) { S.full = false; S.rot = false; var r = root(); if (r) r.classList.remove('rot'); var b = document.getElementById('jnvFullBtnV1'); if (b) { b.classList.remove('on'); b.textContent = '⛶'; } }
    }, 500);
    // ================= END [FIX-VIDEO-NATIVE-FULL-V1] =================

    // ================= [FIX-VIDEO-NATIVE-MIX-V1] Громкость и эквалайзер Деки Б прямо поверх видео =================
    // 20.12.2026, пользователь: «эквалайзер — только тонкие, но заметные ползунки с зоной касания, чтобы не целиться
    // в 1 пиксель, но прозрачной, за которой играет видео; такая же схема для громкости; убрать окно и плашки».
    // Открывается кнопками 🔊/🎚 Деки Б (или такими же в плеере), закрывается тапом мимо ползунков или через 6 с.
    // Значения те же, что в окне Деки Б: эквалайзер — onDeckBEqSliderInputV359, громкость — applyDeckBVolumeV216.
    (function () {
        var st = document.createElement('style');
        st.textContent = [
            '#jnvMixV1{position:absolute;inset:0;display:none;z-index:6;touch-action:none}',
            '#jnvMixV1.on{display:block}',
            '#jnvRootV1.mixon .jnv-mid{opacity:0;pointer-events:none}',
            '#jnvMixV1 .row{position:absolute;left:0;right:0;top:20%;bottom:22%;display:flex;justify-content:center;align-items:stretch;gap:2vw}',
            '#jnvMixV1 .sl{position:relative;width:52px;touch-action:none}',
            '#jnvMixV1 .tr{position:absolute;left:50%;top:22px;bottom:22px;width:3px;margin-left:-1.5px;border-radius:3px;background:rgba(255,255,255,.45);box-shadow:0 0 3px rgba(0,0,0,.9)}',
            '#jnvMixV1 .mid{position:absolute;left:50%;width:14px;margin-left:-7px;height:2px;background:rgba(255,255,255,.6);box-shadow:0 0 3px #000}',
            '#jnvMixV1 .fi{position:absolute;left:50%;width:3px;margin-left:-1.5px;border-radius:3px;background:#58a6ff;box-shadow:0 0 4px rgba(88,166,255,.9)}',
            '#jnvMixV1 .kn{position:absolute;left:50%;width:18px;height:18px;margin:-9px 0 0 -9px;border-radius:50%;background:#fff;box-shadow:0 0 0 2px #58a6ff,0 1px 6px rgba(0,0,0,.8)}',
            '#jnvMixV1 .lb,#jnvMixV1 .vl{position:absolute;left:-10px;right:-10px;text-align:center;font-size:11px;font-weight:800;color:#fff;text-shadow:0 0 3px #000,0 0 6px #000;pointer-events:none;white-space:nowrap}',
            '#jnvMixV1 .lb{bottom:0}',
            '#jnvMixV1 .vl{top:0}'
        ].join('');
        document.head.appendChild(st);
    })();
    var MIX = { mode: null, timer: null };
    var BANDS = [60, 230, 910, 3600, 14000];
    function mixEl() {
        var m = document.getElementById('jnvMixV1');
        if (m) return m;
        var r = root(); if (!r) return null;
        m = document.createElement('div'); m.id = 'jnvMixV1';
        m.innerHTML = '<div class="row"></div>';
        // [FIX-VIDEO-NATIVE-SUBS-V1] кладём в отдельный слой поверх кнопок, который поворачивается вместе с картинкой
        (window.jnvOverlayLayerV1 ? window.jnvOverlayLayerV1() : r).appendChild(m);
        m.addEventListener('pointerdown', function (ev) { if (ev.target === m || ev.target.classList.contains('row')) { ev.stopPropagation(); mixClose(); } });
        m.addEventListener('pointerup', function (ev) { ev.stopPropagation(); });
        m.addEventListener('click', function (ev) { ev.stopPropagation(); });
        return m;
    }
    function vdCfg() { var vd = window.videoDeckV131; return (vd && vd.config) || {}; }
    function volMax() { var c = vdCfg(); var be = c.boosterEnabled === undefined ? true : c.boosterEnabled; return (be ? (10 + (parseInt(c.boosterPower, 10) || 5)) : 10) * 10; }
    function volNow() { var p = Number(window._deckBVolumePercentV216); if (isFinite(p) && p >= 0) return p; var c = vdCfg(); return Math.round((parseFloat(c.defaultVolume) || 10) * 10); }
    function mixArm() { clearTimeout(MIX.timer); MIX.timer = setTimeout(mixClose, 6000); }
    function mixClose() { var m = document.getElementById('jnvMixV1'); if (m) m.classList.remove('on'); var r0 = root(); if (r0) r0.classList.remove('mixon'); MIX.mode = null; clearTimeout(MIX.timer); }
    function makeSlider(o) {
        // o: {min,max,val,label,fmt,center,onSet}
        var el = document.createElement('div'); el.className = 'sl';
        el.innerHTML = '<div class="vl"></div><div class="tr"></div>' + (o.center ? '<div class="mid"></div>' : '') + '<div class="fi"></div><div class="kn"></div><div class="lb">' + o.label + '</div>';
        function geom() { var r = el.getBoundingClientRect(); return { top: r.top + 22, h: Math.max(10, r.height - 44) }; }
        // [FIX-VIDEO-NATIVE-SUBS-V1] в повёрнутом виде «вверх» у ползунка — это вправо на экране
        function geomRot() { var r = el.getBoundingClientRect(); return { left: r.left + 22, w: Math.max(10, r.width - 44) }; }
        function isRotated() { var r = el.getBoundingClientRect(); return S.rot && r.width > r.height; }
        function paint(v) {
            // [FIX-MIX-SLIDER-GEOM-V1] рисуем в собственных размерах ползунка (offsetHeight), а не экранных: в повёрнутом
            // плеере экранная высота — это его ширина (52 px), и ручка вставала не под пальцем
            var g = { h: Math.max(10, el.offsetHeight - 44) }, f = (v - o.min) / (o.max - o.min);
            var y = 22 + (1 - f) * g.h;
            el.querySelector('.kn').style.top = y + 'px';
            var base = o.center ? 22 + (1 - (0 - o.min) / (o.max - o.min)) * g.h : 22 + g.h;
            var fi = el.querySelector('.fi');
            fi.style.top = Math.min(y, base) + 'px'; fi.style.height = Math.abs(base - y) + 'px';
            if (o.center) el.querySelector('.mid').style.top = (base - 1) + 'px';
            el.querySelector('.vl').textContent = o.fmt(v);
        }
        function fromY(cy, cx) {
            var g = geom(), f = 1 - (cy - g.top) / g.h;
            // [FIX-MIX-SLIDER-GEOM-V1] повёрнутый слой: «вверх» по ползунку — это вправо по экрану
            if (isRotated()) { var gr = geomRot(); f = (cx - gr.left) / gr.w; }
            f = Math.max(0, Math.min(1, f));
            var v = o.min + f * (o.max - o.min);
            return Math.round(v / (o.step || 1)) * (o.step || 1);
        }
        var cur = o.val, drag = false;
        el.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); drag = true; try { el.setPointerCapture(ev.pointerId); } catch (e) {} cur = fromY(ev.clientY, ev.clientX); o.onSet(cur); paint(cur); mixArm(); });
        el.addEventListener('pointermove', function (ev) { if (!drag) return; ev.stopPropagation(); var v = fromY(ev.clientY, ev.clientX); if (v !== cur) { cur = v; o.onSet(cur); paint(cur); } mixArm(); });
        el.addEventListener('pointerup', function (ev) { ev.stopPropagation(); drag = false; });
        el.addEventListener('pointercancel', function () { drag = false; });
        el._paint = function () { paint(cur); };
        return el;
    }
    function ensureEqOn() {
        var c = vdCfg();
        if (c.eqEnabled) return;
        c.eqEnabled = true;
        try { if (typeof window.saveVideoConfigV131 === 'function') window.saveVideoConfigV131(); } catch (e) {}
        try { if (typeof window.buildVideoAudioGraphV131 === 'function') window.buildVideoAudioGraphV131(); } catch (e) {}
    }
    window.jnvMixToggleV1 = function (mode) {
        if (!S.open) return;
        var m = mixEl(); if (!m) return;
        if (MIX.mode === mode) { mixClose(); return; }
        MIX.mode = mode;
        var row = m.querySelector('.row'); row.innerHTML = '';
        if (mode === 'eq') {
            var eq = vdCfg().eq || {};
            BANDS.forEach(function (f) {
                row.appendChild(makeSlider({ min: -12, max: 12, step: 1, center: true, val: parseInt(eq['b' + f], 10) || 0,
                    label: f >= 1000 ? (f / 1000) + 'k' : String(f),
                    fmt: function (v) { return (v > 0 ? '+' : '') + v; },
                    onSet: function (v) { ensureEqOn(); try { window.onDeckBEqSliderInputV359(f, v); } catch (e) {} } }));
            });
        } else {
            row.appendChild(makeSlider({ min: 0, max: volMax(), step: 1, val: volNow(), label: '🔊',
                fmt: function (v) { return v + '%'; },
                onSet: function (v) { try { window.applyDeckBVolumeV216(v); } catch (e) {} } }));
        }
        m.classList.add('on'); root().classList.add('mixon');
        requestAnimationFrame(function () { Array.prototype.forEach.call(row.children, function (c) { c._paint(); }); });
        mixArm();
        poke();
    };
    setInterval(function () { if (!S.open && MIX.mode) mixClose(); }, 500);
    // ================= END [FIX-VIDEO-NATIVE-MIX-V1] =================
    // ================= [FIX-VIDEO-NATIVE-SUBS-V1] Субтитры и выбор звуковой дорожки поверх видео =================
    // 20.12.2026, пользователь: «ещё добавь субтитры и выбор дорожки над видео».
    // Список дорожек берём у сервера (/api/video/native_tracks_v1): звук с языком и названием, субтитры встроенные
    // и файлы рядом с видео (.srt/.ass/.vtt). Выбранные субтитры сервер отдаёт как WEBVTT, а рисуем их сами
    // по текущему времени — так текст виден и поверх дорисовки кадров (холст закрывает <video>), и при реверсе.
    // Выбор запоминается для каждого файла; язык субтитров — ещё и для следующих файлов.
    (function () {
        var st = document.createElement('style');
        st.textContent = [
            '#jnvOvV1{position:absolute;inset:0;z-index:5;pointer-events:none}',
            '#jnvRootV1.rot #jnvOvV1{inset:auto;width:100vh;height:100vw;top:50%;left:50%;transform:translate(-50%,-50%) rotate(90deg)}',
            '#jnvOvV1>#jnvTrkV1,#jnvOvV1>#jnvMixV1{pointer-events:auto}',
            '#jnvTrkV1{position:absolute;inset:0;display:none;z-index:6}',
            '#jnvTrkV1.on{display:flex;justify-content:center;align-items:center;gap:6vw}',
            '#jnvRootV1.trkon .jnv-mid{opacity:0;pointer-events:none}',
            '#jnvTrkV1 .col{max-height:70%;overflow:auto;display:flex;flex-direction:column;gap:2px;min-width:120px;max-width:44%}',
            '#jnvTrkV1 .hd{font-size:11px;font-weight:800;color:#aaa;text-shadow:0 0 3px #000,0 0 6px #000;padding:0 10px 4px;letter-spacing:.5px}',
            '#jnvTrkV1 .it{font-size:14px;font-weight:700;color:#fff;text-shadow:0 0 3px #000,0 0 6px #000,0 0 10px #000;padding:9px 10px;border-radius:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
            '#jnvTrkV1 .it.on{color:#58a6ff}',
            '#jnvTrkV1 .it.on::before{content:"● "}',
            '#jnvTrkV1 .it.dim{opacity:.55}',
            '#jnvTrkV1 .it:active{background:rgba(255,255,255,.12)}',
            '#jnvSubV1{position:absolute;left:4%;right:4%;bottom:12%;z-index:4;text-align:center;pointer-events:none;transition:bottom .2s}',
            '#jnvSubV1 span{display:inline;font-size:clamp(15px,4.2vmin,30px);font-weight:700;line-height:1.35;color:#fff;-webkit-box-decoration-break:clone;box-decoration-break:clone;' +
                'background:rgba(0,0,0,.35);padding:1px 8px;border-radius:5px;text-shadow:0 0 2px #000,0 0 4px #000,1px 1px 2px #000;white-space:pre-line}',
            '#jnvTrkBtnV1.on{color:#58a6ff}'
        ].join('');
        document.head.appendChild(st);
    })();
    // слой для субтитров и прозрачных панелей: над кнопками, не гаснет вместе с ними, поворачивается как они
    function ovLayer() {
        var o = document.getElementById('jnvOvV1');
        if (o) return o;
        var r = root();
        o = document.createElement('div'); o.id = 'jnvOvV1';
        r.appendChild(o);
        return o;
    }
    window.jnvOverlayLayerV1 = ovLayer;
    var TRK = { sess: -1, info: null, sub: '', cues: [], loading: '', lastText: null };
    var SUBSEL_KEY = 'jnvSubSelV1:', AUDSEL_KEY = 'jnvAudSelV1:', SUBLANG_KEY = 'jnvSubLangV1';
    function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
    function lsSet(k, v) { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (e) {} }
    function escH(t) { return String(t || '').replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
    var LANGS = { rus: 'Русский', ru: 'Русский', eng: 'English', en: 'English', ukr: 'Українська', uk: 'Українська', jpn: '日本語', ja: '日本語',
        ger: 'Deutsch', deu: 'Deutsch', de: 'Deutsch', fre: 'Français', fra: 'Français', fr: 'Français', spa: 'Español', es: 'Español',
        ita: 'Italiano', it: 'Italiano', chi: '中文', zho: '中文', kor: '한국어', und: '' };
    function langName(l) { l = String(l || '').toLowerCase(); return (l in LANGS) ? LANGS[l] : l; }
    function trkLabel(t, n) {
        var parts = [];
        var ln = langName(t.lang);
        if (t.title && t.title !== t.lang) parts.push(t.title);
        if (ln && (!t.title || t.title.toLowerCase().indexOf(ln.toLowerCase()) < 0)) parts.push(ln);
        if (!parts.length) parts.push(t.name || ('Дорожка ' + n));
        return parts.join(' · ');
    }
    function subEl() {
        var e = document.getElementById('jnvSubV1');
        if (e) return e;
        var r = root(); if (!r) return null;
        e = document.createElement('div'); e.id = 'jnvSubV1'; ovLayer().appendChild(e);
        return e;
    }
    function trkEl() {
        var m = document.getElementById('jnvTrkV1');
        if (m) return m;
        var r = root(); if (!r) return null;
        m = document.createElement('div'); m.id = 'jnvTrkV1';
        ovLayer().appendChild(m);
        m.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });
        m.addEventListener('pointerup', function (ev) { ev.stopPropagation(); });
        m.addEventListener('click', function (ev) {
            ev.stopPropagation();
            var it = ev.target.closest ? ev.target.closest('.it') : null;
            if (!it) { trkClose(); return; }
            var k = it.getAttribute('data-k'), v = it.getAttribute('data-v');
            if (k === 'a') {
                var i = parseInt(v, 10) || 0;
                lsSet(AUDSEL_KEY + S.src, String(i));
                pickAudio(i);
            } else {
                lsSet(SUBSEL_KEY + S.src, v || '-');
                var t = null; ((TRK.info && TRK.info.subs) || []).forEach(function (x) { if (x.id === v) t = x; });
                lsSet(SUBLANG_KEY, v ? ((t && t.lang) || null) : '-');
                setSub(v);
            }
            trkRender();
            setTimeout(trkClose, 350);
        });
        return m;
    }
    function trkClose() { var m = document.getElementById('jnvTrkV1'); if (m) m.classList.remove('on'); var r = root(); if (r) r.classList.remove('trkon'); }
    function trkRender() {
        var m = trkEl(); if (!m) return;
        var inf = TRK.info || {};
        var au = inf.audio || ((S.probe && S.probe.audio) || []);
        var su = inf.subs || [];
        var h = '';
        if (au.length) {
            h += '<div class="col"><div class="hd">🔊 ЗВУК</div>';
            au.forEach(function (t, i) {
                h += '<div class="it' + (i === S.aidx ? ' on' : '') + '" data-k="a" data-v="' + i + '">' + escH(trkLabel(t, i + 1)) + '</div>';
            });
            h += '</div>';
        }
        h += '<div class="col"><div class="hd">💬 СУБТИТРЫ</div>';
        h += '<div class="it' + (!TRK.sub ? ' on' : '') + '" data-k="s" data-v="">Выкл</div>';
        su.forEach(function (t, i) {
            h += '<div class="it' + (TRK.sub === t.id ? ' on' : '') + (t.ok === false ? ' dim' : '') + '" data-k="s" data-v="' + escH(t.id) + '">' +
                escH(trkLabel(t, i + 1)) + (t.kind === 'ext' ? ' <small style="opacity:.6">файл</small>' : '') +
                (TRK.loading === t.id ? ' ⏳' : '') + '</div>';
        });
        if (!su.length) h += '<div class="it dim" style="font-size:12px">' + (TRK.info ? 'в этом видео нет' : 'ищу…') + '</div>';
        h += '</div>';
        m.innerHTML = h;
    }
    window.jnvTrkToggleV1 = function () {
        if (!S.open) return;
        var m = trkEl(); if (!m) return;
        if (m.classList.contains('on')) { trkClose(); return; }
        try { if (MIX.mode) mixClose(); } catch (e) {}
        trkRender();
        m.classList.add('on'); root().classList.add('trkon');
        poke();
        if (!TRK.info) trkFetch(S.openSession);
    };
    // --- разбор WEBVTT
    function vttTime(s) {
        var p = s.trim().split(':'), sec = 0;
        for (var i = 0; i < p.length; i++) sec = sec * 60 + parseFloat(p[i].replace(',', '.'));
        return sec;
    }
    function parseVtt(text) {
        var out = [];
        var blocks = String(text || '').replace(/\r/g, '').split(/\n\s*\n/);
        blocks.forEach(function (b) {
            var lines = b.split('\n');
            for (var i = 0; i < lines.length; i++) {
                var mm = lines[i].match(/^\s*([\d:.,]+)\s*-->\s*([\d:.,]+)/);
                if (!mm) continue;
                var txt = lines.slice(i + 1).join('\n')
                    .replace(/\{\\[^}]*\}/g, '').replace(/\\N/gi, '\n')
                    .replace(/<\/?(i|b|u|c|v|ruby|rt|lang|font)[^>]*>/gi, '').replace(/<\d+:[\d:.]+>/g, '')
                    .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&nbsp;/g, ' ').trim();
                if (txt) out.push({ a: vttTime(mm[1]), b: vttTime(mm[2]), t: txt });
                break;
            }
        });
        out.sort(function (x, y) { return x.a - y.a; });
        return out;
    }
    function setSub(id) {
        TRK.sub = id || ''; TRK.cues = []; TRK.lastText = null;
        var e = subEl(); if (e) e.innerHTML = '';
        var b = document.getElementById('jnvTrkBtnV1'); if (b) b.classList.toggle('on', !!TRK.sub);
        if (!TRK.sub) return;
        var sess = S.openSession, want = TRK.sub;
        TRK.loading = want;
        fetch('/api/video/native_sub_v1?src=' + encodeURIComponent(S.src) + '&id=' + encodeURIComponent(want))
            .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
            .then(function (txt) {
                if (sess !== S.openSession || TRK.sub !== want) return;
                TRK.loading = ''; TRK.cues = parseVtt(txt);
                if (!TRK.cues.length) msg('💬 В этих субтитрах нет текста (возможно, они картинками — такие пока не показываю).', false), setTimeout(function () { msg(''); }, 3500);
                trkRender();
            })
            .catch(function (code) {
                if (sess !== S.openSession || TRK.sub !== want) return;
                TRK.loading = '';
                msg(code === 415 ? '💬 Эти субтитры картинками — такие пока не показываю.' : '💬 Не получилось загрузить субтитры.');
                setTimeout(function () { msg(''); }, 3500);
                trkRender();
            });
    }
    function subTick() {
        var e = document.getElementById('jnvSubV1');
        if (!S.open || !TRK.sub || !TRK.cues.length) { if (e && TRK.lastText) { e.innerHTML = ''; TRK.lastText = null; } return; }
        var t = curTime(), txt = [];
        for (var i = 0; i < TRK.cues.length; i++) { var c = TRK.cues[i]; if (c.a > t) break; if (t < c.b) txt.push(c.t); }
        var s = txt.join('\n');
        if (s === TRK.lastText) return;
        TRK.lastText = s;
        e = subEl(); if (!e) return;
        e.innerHTML = s ? '<span>' + escH(s) + '</span>' : '';
    }
    // текст держим у нижнего края самой картинки (а не экрана) и поднимаем, когда видны кнопки
    function subPlace() {
        var e = document.getElementById('jnvSubV1'), r = root(), v = vid(), sg = document.getElementById('jnvOvV1');
        if (!e || !r || !sg || !S.open) return;
        var W0 = sg.offsetWidth, H0 = sg.offsetHeight; // размеры картинки до поворота — в них и считаем
        var vw = v.videoWidth || 16, vh = v.videoHeight || 9, ph = H0;
        if (S.fit === 'contain') ph = Math.min(H0, W0 * vh / vw);
        var band = (H0 - ph) / 2;
        var idle = r.classList.contains('idle');
        var b = Math.max(band + ph * 0.05, H0 * (idle ? 0.05 : 0.2));
        b = Math.min(b, H0 * 0.7);
        var want = Math.round(b) + 'px';
        if (e.style.bottom !== want) e.style.bottom = want;
    }
    setInterval(subPlace, 300);
    setInterval(subTick, 100);
    function trkFetch(sess) {
        fetch('/api/video/native_tracks_v1?src=' + encodeURIComponent(S.src) + '&t=' + Date.now())
            .then(function (r) { return r.json(); })
            .then(function (j) {
                if (sess !== S.openSession || !j || j.status !== 'ok') return;
                TRK.info = j;
                // выбор субтитров: сохранённый для файла → тот же язык, что выбирали раньше → выкл
                var saved = lsGet(SUBSEL_KEY + S.src), pick = '';
                var subs = j.subs || [];
                if (saved && saved !== '-') { subs.forEach(function (x) { if (x.id === saved) pick = x.id; }); }
                else if (!saved) {
                    var lang = lsGet(SUBLANG_KEY);
                    if (lang && lang !== '-') subs.forEach(function (x) { if (!pick && x.ok && x.lang === lang) pick = x.id; });
                    if (!pick && lang !== '-') subs.forEach(function (x) { if (!pick && x.ok && x.forced) pick = x.id; });
                }
                if (pick) setSub(pick);
                var b = document.getElementById('jnvTrkBtnV1');
                // [FIX-VIDEO-NATIVE-SUBS-SHOW-V1] кнопку не прячем никогда: пользователь решил, что выбор «пропал», когда в видео
                // была одна дорожка и не было субтитров; в списке тогда просто написано «в этом видео нет»
                if (b) b.style.display = '';
                trkRender();
            }).catch(function () {});
    }
    // при каждом открытии видео: сбросить, подтянуть дорожки, вернуть выбранный звук, когда пришёл probe
    setInterval(function () {
        if (!S.open) { if (TRK.sess !== -1) { TRK.sess = -1; TRK.info = null; setSub(''); trkClose(); } return; }
        if (TRK.sess !== S.openSession) {
            TRK.sess = S.openSession; TRK.info = null; TRK.audDone = false; setSub(''); trkClose();
            trkFetch(S.openSession);
        }
        if (!TRK.audDone && S.probe && S.playUrl) {
            TRK.audDone = true;
            var ai = parseInt(lsGet(AUDSEL_KEY + S.src) || '0', 10) || 0;
            if (ai > 0 && S.probe.audio && S.probe.audio[ai]) pickAudio(ai);
        }
    }, 250);
    // старая кнопка «🔊 1» в нижнем ряду теперь тоже открывает этот список
    nextAudio = function () { window.jnvTrkToggleV1(); };
    // ================= END [FIX-VIDEO-NATIVE-SUBS-V1] =================
    // ================= [FIX-VIDEO-NATIVE-MINI-V1] Маленькое окно видео внутри плеера =================
    // 20.12.2026, пользователь: «сделай свернуть видео в мини-окно в самом плеере, чтобы оно было маленьким — четверть
    // ширины, высота авто в зависимости от разрешения … окно должно засовываться за край экрана, чтобы торчал только
    // ярлычок … засовывается, только если его резко туда пихнуть; если плавно таскать — просто таскается».
    //  ▣ наверху — свернуть; тап по окошку — развернуть обратно; таскать пальцем — двигается;
    //  резкий бросок к левому/правому краю — уезжает за край, торчит полупрозрачный ярлычок (▶/⏸ и полоска времени);
    //  тап по ярлычку или вытянуть его от края — окно возвращается. Ярлычок можно двигать вдоль края вверх-вниз.
    //  Видео и звук при этом играют дальше, Дека Б управляет как обычно. Место окна запоминается.
    (function () {
        var st = document.createElement('style');
        st.textContent = [
            '#jnvRootV1.mini{right:auto!important;bottom:auto!important;border-radius:10px;box-shadow:0 6px 22px rgba(0,0,0,.75),0 0 0 1px rgba(255,255,255,.14);z-index:2147483060!important;touch-action:none}',
            '#jnvRootV1.mini.mini-anim{transition:left .22s cubic-bezier(.2,.8,.3,1),top .22s cubic-bezier(.2,.8,.3,1)}',
            '#jnvRootV1.mini #jnvUiV1,#jnvRootV1.mini #jnvMsgV1,#jnvRootV1.mini #jnvTrkV1,#jnvRootV1.mini #jnvMixV1,#jnvRootV1.mini #jnvSubV1{display:none!important}',
            '#jnvRootV1.mini #jnvStageV1{inset:0!important;width:auto!important;height:auto!important;transform:none!important}',
            '#jnvMiniTabV1{position:fixed;z-index:2147483061;width:22px;height:68px;display:none;flex-direction:column;align-items:center;justify-content:center;gap:6px;' +
                'background:rgba(22,27,34,.45);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);border:1px solid rgba(255,255,255,.22);color:#fff;font-size:11px;touch-action:none;' +
                'box-shadow:0 2px 10px rgba(0,0,0,.5);user-select:none;-webkit-user-select:none}',
            '#jnvMiniTabV1.on{display:flex}',
            '#jnvMiniTabV1.l{left:0;border-left:none;border-radius:0 10px 10px 0}',
            '#jnvMiniTabV1.r{right:0;border-right:none;border-radius:10px 0 0 10px}',
            '#jnvMiniTabV1 .pg{width:3px;height:30px;border-radius:2px;background:rgba(255,255,255,.25);position:relative;overflow:hidden}',
            '#jnvMiniTabV1 .pg i{position:absolute;left:0;right:0;top:0;background:#58a6ff}'
        ].join('');
        document.head.appendChild(st);
    })();
    S.mini = false;
    var MINI = { x: null, y: null, tuck: '', tabY: null, w: 0, h: 0 };
    var MINI_KEY = 'jnvMiniPosV1';
    try { var mp = JSON.parse(localStorage.getItem(MINI_KEY) || 'null'); if (mp) { MINI.x = mp.x; MINI.y = mp.y; } } catch (e) {}
    function miniSave() { try { localStorage.setItem(MINI_KEY, JSON.stringify({ x: MINI.x, y: MINI.y })); } catch (e) {} }
    function miniTab() {
        var t = document.getElementById('jnvMiniTabV1');
        if (t) return t;
        t = document.createElement('div'); t.id = 'jnvMiniTabV1';
        t.innerHTML = '<span class="ic">▶</span><span class="pg"><i></i></span>';
        document.body.appendChild(t);
        tabGestures(t);
        return t;
    }
    function miniSize() {
        var v = vid(), vw = (v && v.videoWidth) || 16, vh = (v && v.videoHeight) || 9;
        var w = Math.max(110, Math.round(innerWidth * 0.25));
        var h = Math.round(w * vh / vw);
        if (h > innerHeight * 0.45) { h = Math.round(innerHeight * 0.45); w = Math.round(h * vw / vh); }
        MINI.w = w; MINI.h = h;
    }
    function dockTop() {
        var d = document.getElementById('bottomPlayerDock');
        if (!d) return innerHeight;
        var rc = d.getBoundingClientRect(), cs = getComputedStyle(d);
        return (cs.display !== 'none' && rc.height > 10 && rc.top < innerHeight) ? rc.top : innerHeight;
    }
    function clampXY() {
        var maxX = innerWidth - MINI.w - 6, maxY = innerHeight - MINI.h - 6;
        if (MINI.x === null) { MINI.x = maxX - 6; MINI.y = Math.max(8, dockTop() - MINI.h - 12); }
        MINI.x = Math.max(6, Math.min(maxX, MINI.x));
        MINI.y = Math.max(6, Math.min(maxY, MINI.y));
    }
    function miniPlace(anim) {
        var r = root(); if (!r || !S.mini) return;
        miniSize();
        r.classList.toggle('mini-anim', !!anim);
        var x, y = MINI.y;
        if (MINI.tuck === 'l') x = -MINI.w - 4;
        else if (MINI.tuck === 'r') x = innerWidth + 4;
        else { clampXY(); x = MINI.x; y = MINI.y; }
        r.style.left = Math.round(x) + 'px'; r.style.top = Math.round(y) + 'px';
        r.style.width = MINI.w + 'px'; r.style.height = MINI.h + 'px';
        var t = miniTab();
        if (MINI.tuck) {
            var ty = MINI.tabY !== null ? MINI.tabY : (y + MINI.h / 2 - 34);
            ty = Math.max(8, Math.min(innerHeight - 76, ty));
            MINI.tabY = ty;
            t.className = 'on ' + MINI.tuck; t.style.top = Math.round(ty) + 'px';
        } else { t.className = ''; }
    }
    function miniTabPaint() {
        var t = document.getElementById('jnvMiniTabV1');
        if (!t || !t.classList.contains('on')) return;
        var ic = t.querySelector('.ic'), want = isPlaying() ? '⏸' : '▶';
        if (ic.textContent !== want) ic.textContent = want;
        var d = duration(), f = d > 0 ? Math.max(0, Math.min(1, curTime() / d)) : 0;
        t.querySelector('.pg i').style.height = (f * 100).toFixed(1) + '%';
    }
    function setMini(on) {
        var r = root(); if (!r || !S.open) return;
        if (on === S.mini) return;
        if (on) {
            if (S.full) { try { toggleFull(); } catch (e) {} }
            if (S.rot) { S.rot = false; r.classList.remove('rot'); }
            try { if (MIX.mode) mixClose(); } catch (e) {}
            try { trkClose(); } catch (e) {}
            try { var pop = document.getElementById('jnvPopV1'); if (pop) pop.classList.remove('on'); } catch (e) {}
            S.mini = true; MINI.tuck = '';
            r.classList.add('mini'); r.classList.remove('idle');
            var b = bridge('setVideoFullscreenLock'); if (b) { try { b.setVideoFullscreenLock(false, false); } catch (e) {} }
            miniPlace(false);
        } else {
            S.mini = false; MINI.tuck = '';
            r.classList.remove('mini', 'mini-anim');
            r.style.left = r.style.top = r.style.width = r.style.height = '';
            var t = document.getElementById('jnvMiniTabV1'); if (t) t.className = '';
            var b2 = bridge('setVideoFullscreenLock'); if (b2) { try { b2.setVideoFullscreenLock(true, false); } catch (e) {} }
            dbLayout(); poke();
        }
        try { window.dispatchEvent(new Event('resize')); } catch (e) {} // дорисовка кадров пересчитывает размер холста
    }
    window.jnvMiniV1 = setMini;
    function untuck(anim) { MINI.tuck = ''; miniPlace(anim !== false); miniSave(); }
    // --- окошко: тап = развернуть, таскать = двигать, резкий бросок к краю = спрятать
    var MD = null;
    var FLING = 1.1; // пикселей за миллисекунду — «резко пихнуть»; спокойное перетаскивание обычно 0.1–0.5
    function onDown(ev) {
        if (!S.mini) return;
        ev.stopPropagation(); ev.preventDefault();
        var r = root();
        MD = { id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, ox: MINI.x, oy: MINI.y, t0: Date.now(), moved: false, hist: [[Date.now(), ev.clientX, ev.clientY]] };
        r.classList.remove('mini-anim');
        try { r.setPointerCapture(ev.pointerId); } catch (e) {}
    }
    function onMove(ev) {
        if (!S.mini || !MD || ev.pointerId !== MD.id) return;
        ev.stopPropagation(); ev.preventDefault();
        var dx = ev.clientX - MD.sx, dy = ev.clientY - MD.sy;
        if (!MD.moved && Math.abs(dx) + Math.abs(dy) > 8) MD.moved = true;
        if (!MD.moved) return;
        var now = Date.now();
        MD.hist.push([now, ev.clientX, ev.clientY]);
        while (MD.hist.length > 2 && now - MD.hist[0][0] > 90) MD.hist.shift();
        // во время перетаскивания окно может немного заходить за край — граница ставится при отпускании
        MINI.x = MD.ox + dx; MINI.y = MD.oy + dy;
        var r = root();
        r.style.left = Math.round(Math.max(-MINI.w * 0.6, Math.min(innerWidth - MINI.w * 0.4, MINI.x))) + 'px';
        r.style.top = Math.round(Math.max(0, Math.min(innerHeight - MINI.h, MINI.y))) + 'px';
    }
    function onUp(ev) {
        if (!S.mini || !MD || ev.pointerId !== MD.id) return;
        ev.stopPropagation(); ev.preventDefault();
        var md = MD; MD = null;
        if (!md.moved) { if (Date.now() - md.t0 < 450) setMini(false); return; }
        var h = md.hist, a = h[0], z = h[h.length - 1], dt = Math.max(1, z[0] - a[0]);
        var vx = (z[1] - a[1]) / dt, vy = (z[2] - a[2]) / dt;
        var fresh = Date.now() - z[0] < 60; // палец не останавливался перед отпусканием
        if (fresh && Math.abs(vx) > FLING && Math.abs(vx) > Math.abs(vy) * 1.2) {
            MINI.tuck = vx < 0 ? 'l' : 'r';
            MINI.tabY = null;
            MINI.y = Math.max(6, Math.min(innerHeight - MINI.h - 6, MINI.y + vy * 120));
            miniPlace(true);
            return;
        }
        miniPlace(true); miniSave();
    }
    function stopEv(ev) { if (S.mini) { ev.stopPropagation(); ev.preventDefault(); } }
    function bindMini() {
        var r = root(); if (!r || r._jnvMiniV1) return;
        r._jnvMiniV1 = true;
        r.addEventListener('pointerdown', onDown, true);
        r.addEventListener('pointermove', onMove, true);
        r.addEventListener('pointerup', onUp, true);
        r.addEventListener('pointercancel', function (ev) { if (S.mini && MD) { MD = null; miniPlace(true); } }, true);
        r.addEventListener('click', stopEv, true);
        r.addEventListener('dblclick', stopEv, true);
    }
    // --- ярлычок: тап или вытянуть от края = вернуть окно; вверх-вниз = двигать вдоль края
    function tabGestures(t) {
        var TD = null;
        t.addEventListener('pointerdown', function (ev) {
            ev.stopPropagation(); ev.preventDefault();
            TD = { id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, oy: MINI.tabY || 0, t0: Date.now(), moved: false };
            try { t.setPointerCapture(ev.pointerId); } catch (e) {}
        });
        t.addEventListener('pointermove', function (ev) {
            if (!TD || ev.pointerId !== TD.id) return;
            ev.stopPropagation(); ev.preventDefault();
            var dx = ev.clientX - TD.sx, dy = ev.clientY - TD.sy;
            var out = MINI.tuck === 'l' ? dx : -dx; // насколько тянем от края внутрь экрана
            if (out > 24) {
                // вытянули: окно выезжает и дальше идёт за пальцем, как обычное перетаскивание
                var r = root();
                MINI.x = MINI.tuck === 'l' ? Math.max(6, ev.clientX - MINI.w) : Math.min(innerWidth - MINI.w - 6, ev.clientX);
                MINI.y = Math.max(6, Math.min(innerHeight - MINI.h - 6, ev.clientY - MINI.h / 2));
                TD = null;
                untuck(true);
                return;
            }
            if (Math.abs(dy) > 6) { TD.moved = true; MINI.tabY = TD.oy + dy; t.style.top = Math.round(Math.max(8, Math.min(innerHeight - 76, MINI.tabY))) + 'px'; }
        });
        t.addEventListener('pointerup', function (ev) {
            if (!TD || ev.pointerId !== TD.id) return;
            ev.stopPropagation(); ev.preventDefault();
            var td = TD; TD = null;
            if (!td.moved) {
                // тап — окно возвращается к тому краю, за которым пряталось, на высоте ярлычка
                MINI.x = MINI.tuck === 'l' ? 6 : innerWidth - MINI.w - 6;
                MINI.y = Math.max(6, Math.min(innerHeight - MINI.h - 6, (MINI.tabY || 0) + 34 - MINI.h / 2));
                untuck(true);
            } else {
                MINI.y = Math.max(6, Math.min(innerHeight - MINI.h - 6, (MINI.tabY || 0) + 34 - MINI.h / 2));
                miniPlace(false);
            }
        });
        t.addEventListener('pointercancel', function () { TD = null; });
        t.addEventListener('click', function (ev) { ev.stopPropagation(); });
    }
    setInterval(function () {
        if (S.open) bindMini();
        if (!S.open && S.mini) {
            S.mini = false; MINI.tuck = '';
            var r = root(); if (r) { r.classList.remove('mini', 'mini-anim'); r.style.left = r.style.top = r.style.width = r.style.height = ''; }
            var t = document.getElementById('jnvMiniTabV1'); if (t) t.className = '';
            return;
        }
        if (S.mini) {
            var v = vid(), ow = MINI.w, oh = MINI.h;
            miniSize();
            if ((ow !== MINI.w || oh !== MINI.h) && !MD) miniPlace(false); // пришли размеры видео — подгоняем высоту
            miniTabPaint();
        }
    }, 250);
    window.addEventListener('resize', function () { if (S.mini && !MD) miniPlace(false); });
    // [FIX-VIDEO-NATIVE-PIP-V1] мини-окно → при выходе на рабочий стол системное окно «картинка в картинке».
    // Сообщаем приложению, свёрнуто ли видео и какие у него пропорции; в окне показываем только картинку.
    (function () {
        var st = document.createElement('style');
        st.textContent = '#jnvRootV1.mini.pip{left:0!important;top:0!important;width:100vw!important;height:100vh!important;border-radius:0!important;box-shadow:none!important}' +
            'body.jnv-pip #jnvMiniTabV1{display:none!important}';
        document.head.appendChild(st);
    })();
    var PIP = { sent: '', on: false };
    setInterval(function () {
        var b = bridge('setNativePipV1'); if (!b) return;
        var v = vid(), want = !!(S.open && S.mini);
        var key = want + ':' + ((v && v.videoWidth) || 16) + 'x' + ((v && v.videoHeight) || 9);
        if (key === PIP.sent) return;
        PIP.sent = key;
        try { b.setNativePipV1(want, (v && v.videoWidth) || 16, (v && v.videoHeight) || 9); } catch (e) {}
    }, 500);
    window.jnvPipChangedV1 = function (on) {
        PIP.on = !!on;
        var r = root();
        if (r) r.classList.toggle('pip', PIP.on);
        document.body.classList.toggle('jnv-pip', PIP.on);
        if (!PIP.on && S.mini) setTimeout(function () { miniPlace(false); }, 200);
    };
    window.jnvPipDismissedV1 = function () {
        if (S.open && isPlaying()) { try { togglePlay(); } catch (e) {} }
        window.jnvPipChangedV1(false);
    };
    // ================= END [FIX-VIDEO-NATIVE-MINI-V1] =================
    // ================= [FIX-DECKB-BUTTONS-V2] Только кнопки Деки Б, без моих дублей =================
    // 20.12.2026, пользователь: «те кнопки, что ты нарисовал, не надо — их функционал встрой в кнопки уже готовой
    // Деки Б; они должны быть полностью раздельны с Декой А, хоть и выглядят одинаково … анализатор спектра полностью
    // убери с Деки Б … экспорт пока скрой, потом задействуем». На вопрос «куда дорожки и субтитры» — «на место спектра»,
    // «стилизуй только значок».
    //  • в нижнем ряду плеера спрятаны 🔊, 🎚, 💬 и старая «🔊 1» — громкость и эквалайзер уже на кнопках Деки Б;
    //  • кнопка спектра Деки Б стала кнопкой «дорожки и субтитры» (значок — 💬, перерисованный линией в стиле остальных);
    //  • окно спектра Деки Б больше не открывается ничем (функции не удалены, только перехвачены);
    //  • кнопка экспорта Деки Б спрятана.
    (function () {
        var st = document.createElement('style');
        st.textContent = '#jnvRootV1 [data-a="mixvol"],#jnvRootV1 [data-a="mixeq"],#jnvRootV1 [data-a="trk"],#jnvAudV1{display:none!important}' +
            // общее правило style.css (#deckBControlsRowV216… > .jenny-sq-btn-v216 {display:inline-flex!important}) сильнее
            // простого #id — поэтому селектор точнее (пользователь увидел кнопку экспорта на месте)
            '#btnExportDeckBV216,#deckBControlsRowV216.jenny-deck-ctrl-row-v216>#btnExportDeckBV216.jenny-sq-btn-v216{display:none!important}';
        document.head.appendChild(st);
    })();
    var TRK_SVG = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">' +
        // 💬 один в один: овальное облачко, хвостик внизу слева, внутри пусто
        '<path d="M3 10.5A9 7 0 1 1 9.4 17.2L5 20.5L6.6 16.2A9 7 0 0 1 3 10.5Z"/></svg>';
    function specBtnRestyle() {
        var b = document.getElementById('btnSpecDeckBV216');
        if (!b || b._jnvTrkIconV2) return;
        b._jnvTrkIconV2 = true;
        b.innerHTML = TRK_SVG;
        b.title = 'Звуковые дорожки и субтитры (Дека Б)';
    }
    function noSpecDeckB() {
        if (typeof window.openDeckBIsolatedSpecModal === 'function' && !window.openDeckBIsolatedSpecModal._jnvNoSpecV2) {
            var w = function (ev) { if (ev && ev.stopPropagation) ev.stopPropagation(); }; // спектра у Деки Б больше нет
            w._jnvNoSpecV2 = true; w._orig = window.openDeckBIsolatedSpecModal;
            window.openDeckBIsolatedSpecModal = w;
        }
        var f = window.openSpectrumForDeckV216;
        if (typeof f === 'function' && !f._jnvNoSpecV2) {
            var w2 = function (which, ev) {
                if (which === 'video' || which === 'B') { if (ev && ev.stopPropagation) ev.stopPropagation(); return; }
                return f.apply(this, arguments);
            };
            w2._jnvNoSpecV2 = true;
            window.openSpectrumForDeckV216 = w2;
        }
    }
    function trkFromDeckB() {
        if (S.open && window.jnvTrkToggleV1) { window.jnvTrkToggleV1(); return; }
        if (typeof window.showToast === 'function') window.showToast('Открой видео — здесь выбираются звуковые дорожки и субтитры');
    }
    ['pointerdown', 'touchstart', 'mousedown', 'pointerup', 'touchend', 'mouseup', 'click'].forEach(function (tp) {
        window.addEventListener(tp, function (ev) {
            var t = ev.target, b = t && t.closest ? t.closest('#btnSpecDeckBV216') : null;
            if (!b) return;
            ev.stopPropagation(); ev.stopImmediatePropagation();
            if (tp === 'click') { ev.preventDefault(); trkFromDeckB(); }
        }, true);
    });
    specBtnRestyle(); noSpecDeckB();
    setInterval(function () { specBtnRestyle(); noSpecDeckB(); }, 1000);
    // ================= END [FIX-DECKB-BUTTONS-V2] =================
    // ================= [FIX-VIDEO-NATIVE-NOMID-V1] Без кнопок посередине экрана =================
    // 20.12.2026, пользователь: «убери кнопки плюс-минус 10 с и перекрой их вызовы временно, и плей-паузу с середины
    // экрана убери, функционал — на обычную плей-паузу внизу» (▶ Деки Б, она уже управляет видео).
    // Кнопки только спрятаны, вызовы перекрыты флажком JNV_NO_MID_V1 (= false вернёт всё как было).
    window.JNV_NO_MID_V1 = true;
    (function () {
        var st = document.createElement('style');
        st.textContent = 'html:not(.jnv-mid-back) #jnvRootV1 .jnv-mid{display:none!important}' +
            // пользователь: «и шкалу тоже убери вверху, нижняя работает». Прячем свою шкалу, пока видна панель Деки Б;
            // во весь экран (плеер закрывает панель) своя шкала остаётся — иначе перематывать нечем
            '#jnvRootV1.jnv-docked .jnv-bot>.jnv-row:first-child{display:none!important}' +
            '#jnvRootV1.jnv-docked .jnv-bot>.jnv-row+.jnv-row{margin-top:0!important}';
        document.head.appendChild(st);
    })();
    setInterval(function () {
        var r = root(); if (!r) return;
        var d = document.getElementById('bottomPlayerDock'), vis = false;
        if (d && S.open && !S.rot && !S.full && !S.mini) { var rc = d.getBoundingClientRect(); vis = getComputedStyle(d).display !== 'none' && rc.height > 10 && rc.top < innerHeight; }
        if (window.jnvDeckInPlayerV1 && window.jnvDeckInPlayerV1()) vis = true; // [FIX-DECKB-LANDSCAPE-V1] Дека Б внутри плеера — своя шкала не нужна
        if (r.classList.contains('jnv-docked') !== vis) r.classList.toggle('jnv-docked', vis);
    }, 300);
    // ================= END [FIX-VIDEO-NATIVE-NOMID-V1] =================

    // ================= [FIX-VIDEO-NATIVE-PLAYLIST-V1] ⏮/⏭ — по списку, откуда открыто видео =================
    // 20.12.2026, пользователь: «сделай, чтобы некст/прев переключали видео в текущем плейлисте». На телефоне:
    // серия «Rick.and.Morty.S09E10» открыта из окна торрента (91 файл), а ⏮/⏭ искали её в списке видеопапки
    // (40 тестовых роликов) — не находили и прыгали на первый ролик. Теперь при открытии запоминаем список:
    //  1) торрент, из которого открыли (opts.torHash), или торрент, где есть файл с таким именем;
    //  2) иначе — общий список видео (если видео в нём есть).
    // Файлы торрента идут по порядку пути (сезоны и серии подряд). Скачанный файл открывается с диска,
    // недокачанный — потоком из торрента.
    var CTX = { sess: -1, list: null, kind: '' };
    function natKey(sx) { return String(sx || '').toLowerCase().replace(/\d+/g, function (n) { return ('0000000000' + n).slice(-10); }); }
    function baseName(p) { p = String(p || ''); return p.split('/').pop(); }
    function torLists() {
        var out = [];
        var map = window._torMapV112 || {};
        Object.keys(map).forEach(function (h) { var j = map[h]; if (j && j.files && j.files.length) out.push({ hash: h, files: j.files }); });
        var ts = window._torStateV96;
        if (ts && ts.currentHash && ts.files && ts.files.length && !map[ts.currentHash]) out.push({ hash: ts.currentHash, files: ts.files });
        return out;
    }
    function torVideoList(t) {
        var isV = window.isVideoFileNameV130 || function (n) { return /\.(mkv|mp4|avi|mov|webm|m4v|ts|wmv|flv)$/i.test(n); };
        return t.files.filter(function (f) { return isV(String(f.path || '')) && !/(^|[\/\s._-])sample([\s._-]|$)/i.test(String(f.path || '')); })
            .map(function (f) { return { name: baseName(f.path), idx: Number(f.index), hash: t.hash, done: !!f.done || Number(f.percent) >= 100, key: natKey(f.full_path || f.path) }; })
            .sort(function (a, b) { return a.key < b.key ? -1 : (a.key > b.key ? 1 : 0); });
    }
    function buildCtx() {
        var o = S.opts || {}, title = S.title;
        var tl = torLists();
        if (o.torHash) {
            for (var i = 0; i < tl.length; i++) if (tl[i].hash === o.torHash) return { kind: 'tor', list: torVideoList(tl[i]) };
        }
        // старый список ещё подходит (листаем внутри него) — держимся за него
        if (CTX.list && CTX.list.some(function (x) { return x.name === title; })) return { kind: CTX.kind, list: CTX.list };
        var ts = window._torStateV96, order = tl.slice().sort(function (a, b) { return (b.hash === (ts && ts.currentHash)) - (a.hash === (ts && ts.currentHash)); });
        for (var k = 0; k < order.length; k++) {
            var L = torVideoList(order[k]);
            if (L.some(function (x) { return x.name === title; })) return { kind: 'tor', list: L };
        }
        try {
            var items = window.resolveActiveVideoQueueItemsV229 ? window.resolveActiveVideoQueueItemsV229() : [];
            if (items && items.some(function (x) { return x && x.name === title; })) {
                return { kind: 'queue', list: items.map(function (x) { return { name: x.name, url: x.stream_url || ('/api/media/' + encodeURIComponent(x.name)), hash: x.tor_hash || '', idx: x.tor_file_idx !== undefined ? Number(x.tor_file_idx) : -1, done: true }; }) };
            }
        } catch (e) {}
        return { kind: '', list: null };
    }
    window.jnvCtxAdjacentV1 = function (dir, auto) {
        if (!S.open) return false;
        if (CTX.sess !== S.openSession || !CTX.list) { var c = buildCtx(); CTX.list = c.list; CTX.kind = c.kind; CTX.sess = S.openSession; }
        var L = CTX.list;
        if (!L || !L.length) return false;
        var i = -1;
        for (var k = 0; k < L.length; k++) if (L[k].name === S.title) { i = k; break; }
        if (i < 0) return false;
        var j = i + dir;
        if (j < 0 || j >= L.length) {
            // конец списка: автопереход молча останавливается, кнопка — подсказывает
            if (!auto && typeof window.showToast === 'function') window.showToast(dir > 0 ? '⏭ Это последнее видео в списке' : '⏮ Это первое видео в списке');
            return true;
        }
        var t = L[j], url, opts = {};
        if (t.url) url = t.url;
        else if (t.done || !t.hash) url = '/api/media/' + encodeURIComponent(t.name);
        else { url = '/api/torrent/stream/' + t.hash + '/' + t.idx; opts = { torHash: t.hash, torFileIdx: t.idx }; }
        if (t.hash && t.idx >= 0 && !opts.torHash) opts = { torHash: t.hash, torFileIdx: t.idx };
        if (auto) opts.autoNextV229 = true;
        var keep = { list: CTX.list, kind: CTX.kind };
        try { window.openJennyVideoPlayerV130(url, t.name, opts); } catch (e) { return false; }
        CTX.list = keep.list; CTX.kind = keep.kind; CTX.sess = S.openSession; // тот же список для следующего нажатия
        return true;
    };
    // кнопки ⏮/⏭ островка и других мест зовут старую функцию — пока открыт родной плеер, ведём их сюда же
    (function () {
        function hook() {
            var f = window.playAdjacentVideoDeckBV216;
            if (typeof f !== 'function' || f._jnvCtxV1) return;
            var w = function (dir, ev, auto) {
                if (S.open && window.jnvCtxAdjacentV1(dir, auto)) { if (ev && ev.stopPropagation) ev.stopPropagation(); return; }
                return f.apply(this, arguments);
            };
            w._jnvCtxV1 = true;
            window.playAdjacentVideoDeckBV216 = w;
        }
        hook(); setInterval(hook, 2000);
    })();
    // ================= END [FIX-VIDEO-NATIVE-PLAYLIST-V1] =================
    // ================= [FIX-DECKB-LANDSCAPE-V1] Дека Б в горизонтальном / полноэкранном режиме =================
    // 20.12.2026, пользователь: «теперь добавь деку в горизонт режим». Во весь экран плеер закрывает панель дек,
    // поэтому полоса и кнопки Деки Б (настоящие, не копии — со всеми их нажатиями) на это время переезжают внутрь
    // плеера, вниз поверх видео: поворачиваются вместе с картинкой и прячутся вместе с остальными кнопками.
    // Вышли из режима — возвращаются на своё место в панели.
    var DH = { moved: false, home: [] };
    var DH_IDS = ['deckBProgressRow', 'deckBControlsRowV216'];
    function dhHost() {
        var h = document.getElementById('jnvDeckHostV1');
        if (h) return h;
        var bot = document.querySelector('#jnvRootV1 .jnv-bot'); if (!bot) return null;
        h = document.createElement('div'); h.id = 'jnvDeckHostV1';
        bot.appendChild(h);
        return h;
    }
    (function () {
        // те же правила вида Деки Б, что в панели ([FIX-DECKB-SLIM-V1] / [FIX-DECKB-ICONS-V1]), — и для неё внутри плеера
        var st = document.createElement('style');
        var base = document.getElementById('jennyDeckBSlimV1');
        st.textContent = '#jnvDeckHostV1{margin-top:8px}#jnvDeckHostV1>#deckBProgressRow{margin-bottom:5px}' +
            // в панели кнопка «обновить список» спрятана — и здесь тоже
            '#jnvDeckHostV1 #deckBControlsRowV216.jenny-deck-ctrl-row-v216>#btnRefreshDeckBV216.jenny-sq-btn-v216{display:none!important}' +
            '#jnvRootV1 .jnv-bot{padding-bottom:calc(env(safe-area-inset-bottom,0px) + 6px)}' +
            (base ? base.textContent.split('#bottomPlayerDock').join('#jnvDeckHostV1') : '');
        document.head.appendChild(st);
    })();
    function dhMoveIn() {
        var h = dhHost(); if (!h) return;
        DH_IDS.forEach(function (id) {
            var e = document.getElementById(id); if (!e || e.parentNode === h) return;
            if (!DH.moved || !DH.home.some(function (x) { return x.el === e; })) DH.home.push({ el: e, parent: e.parentNode, next: e.nextSibling });
            h.appendChild(e);
        });
        DH.moved = true;
    }
    function dhMoveOut() {
        // обратно в том же порядке, на прежние места
        for (var i = DH.home.length - 1; i >= 0; i--) {
            var x = DH.home[i];
            try {
                if (x.next && x.next.parentNode === x.parent) x.parent.insertBefore(x.el, x.next);
                else if (x.parent) x.parent.appendChild(x.el);
            } catch (e) {}
        }
        DH.home = []; DH.moved = false;
    }
    window.jnvDeckInPlayerV1 = function () { return DH.moved; };
    setInterval(function () {
        var want = !!(S.open && (S.rot || S.full) && !S.mini);
        if (want) {
            var h = document.getElementById('jnvDeckHostV1');
            var off = DH_IDS.some(function (id) { var e = document.getElementById(id); return e && (!h || e.parentNode !== h); });
            if (!DH.moved || off) dhMoveIn();
        } else if (DH.moved) dhMoveOut();
    }, 250);
    // нажатия по Деке Б внутри плеера не дают кнопкам спрятаться посреди дела
    ['pointerdown', 'pointermove'].forEach(function (tp) {
        window.addEventListener(tp, function (ev) {
            if (DH.moved && ev.target && ev.target.closest && ev.target.closest('#jnvDeckHostV1')) poke();
        }, true);
    });
    // ================= END [FIX-DECKB-LANDSCAPE-V1] =================
    // ================= [FIX-VIDEO-NATIVE-ICONS-V1] Кнопки плеера — как у Деки Б =================
    // 21.12.2026, пользователь: «перенеси генерацию вверх; во всех режимах саму кнопку стилизуй под нижние в размер
    // и визуал… остальные тоже»; «▶/⏸ — чтобы работала корректно, а не как сейчас всегда отображается ▶».
    //  • все кнопки плеера — значки без рамок и заливки, 29 px в кнопке 34 px, цвет — как у кнопок Деки Б;
    //  • «⚡ Дорисовка» — наверху: молния и маленькая подпись режима (выкл — молния бледная); сам список прежний,
    //    он лежит прозрачным поверх значка и открывается тем же нажатием;
    //  • ▶/⏸ Деки Б рисовал старый код по старому видеоплееру (он выключен) — пока открыт новый плеер, значок берётся из него.
    var IC = {
        close: '<path d="M6 6l12 12M18 6L6 18"/>',
        contain: '<rect x="3" y="5" width="18" height="14" rx="2"/><rect x="7.5" y="8.5" width="9" height="7" rx="1"/>',
        cover: '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
        fill: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 12h10M7 12l2.5-2.5M7 12l2.5 2.5M17 12l-2.5-2.5M17 12l-2.5 2.5"/>',
        full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
        unfull: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
        rot: '<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 3.5V9h-5.5"/>',
        mini: '<rect x="2.5" y="4.5" width="19" height="15" rx="2"/><rect x="12" y="12" width="7" height="5" rx="1" fill="currentColor" stroke="none"/>',
        menu: '<circle cx="12" cy="5" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="19" r="1.6" fill="currentColor" stroke="none"/>',
        bolt: '<path d="M13 2L4.5 13.5H11L10 22l8.5-11.5H12z"/>'
    };
    function svgI(k) { return '<svg viewBox="0 0 24 24" width="29" height="29" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + IC[k] + '</svg>'; }
    (function () {
        var st = document.createElement('style');
        st.textContent = [
            '#jnvRootV1 .jnv-top .jnv-b,#jnvRootV1 .jnv-bot>.jnv-row .jnv-b{background:transparent!important;border:none!important;box-shadow:none!important;' +
                'width:38px;height:34px;min-width:38px;padding:0!important;display:inline-flex;align-items:center;justify-content:center;color:var(--jnvIc,#d2a8ff)!important;border-radius:8px}',
            '#jnvRootV1 .jnv-top .jnv-b svg,#jnvRootV1 .jnv-bot>.jnv-row .jnv-b svg{width:29px;height:29px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.75))}',
            '#jnvRootV1 .jnv-top .jnv-b.on{color:#e3b341!important}',
            '#jnvRootV1 .jnv-top .jnv-b:active svg,#jnvRootV1 .jnv-bot>.jnv-row .jnv-b:active svg{transform:scale(.9)}',
            '#jnvRootV1 #jnvSpdV1{font-size:15px!important;font-weight:800!important;text-shadow:0 1px 2px rgba(0,0,0,.75);width:auto!important;padding:0 6px!important}',
            '#jnvFgWrapV1{position:relative;flex-shrink:0}',
            '#jnvFgWrapV1 .jnv-b{pointer-events:none}',
            '#jnvFgWrapV1.off .jnv-b svg{opacity:.45}',
            '#jnvFgWrapV1 .fgl{position:absolute;right:0;bottom:1px;font-size:9px;font-weight:800;color:#fff;background:rgba(0,0,0,.55);border-radius:4px;padding:0 3px;line-height:12px;pointer-events:none}',
            '#jnvFgWrapV1 select{position:absolute!important;inset:0!important;width:100%!important;height:100%!important;max-width:none!important;opacity:0!important;margin:0!important;padding:0!important;border:none!important}'
        ].join('');
        document.head.appendChild(st);
    })();
    var FGL = { off: '', auto: 'А', '120': '120', x2: '×2' };
    function iconsPaint() {
        var r = root(); if (!r) return;
        if (!r._jnvIconsV1) {
            r._jnvIconsV1 = true;

            // молния дорисовки — наверх, перед кнопкой «Целиком»
            var sel = document.getElementById('jnvFgSelV1'), fit = document.getElementById('jnvFitV1');
            if (sel && fit && !document.getElementById('jnvFgWrapV1')) {
                var w = document.createElement('span'); w.id = 'jnvFgWrapV1'; // молния
                w.innerHTML = '<span class="jnv-b" title="Дорисовка кадров">' + svgI('bolt') + '</span><span class="fgl"></span>';
                fit.parentNode.insertBefore(w, fit);
                w.appendChild(sel);
            }
        }
        ['close', 'rot', 'mini', 'menu'].forEach(function (k) {
            var b = r.querySelector('.jnv-top [data-a="' + k + '"]');
            if (b && !b.querySelector('svg')) { b.innerHTML = svgI(k); b.setAttribute('data-ic', k); }
        });
        // цвет — как у кнопок Деки Б (берём с живой кнопки, чтобы совпадал с темой)
        var ref = document.getElementById('btnFavDeckBV216');
        if (ref) { var c = getComputedStyle(ref).color; if (c && r._jnvIcC !== c) { r._jnvIcC = c; r.style.setProperty('--jnvIc', c); } }
        var fb = document.getElementById('jnvFitV1');
        if (fb) { var k = S.fit === 'cover' ? 'cover' : (S.fit === 'fill' ? 'fill' : 'contain'); if (fb.getAttribute('data-ic') !== k || !fb.querySelector('svg')) { fb.innerHTML = svgI(k); fb.setAttribute('data-ic', k); fb.title = k === 'cover' ? 'Обрезка' : (k === 'fill' ? 'Растянуть' : 'Целиком'); } }
        var ub = document.getElementById('jnvFullBtnV1');
        if (ub) { var k2 = S.full ? 'unfull' : 'full'; if (ub.getAttribute('data-ic') !== k2 || !ub.querySelector('svg')) { ub.innerHTML = svgI(k2); ub.setAttribute('data-ic', k2); } }
        var fw = document.getElementById('jnvFgWrapV1'), fs = document.getElementById('jnvFgSelV1');
        if (fw && fs) {
            // [FIX-FRAMEGEN-LIVE-LABEL-V1] пользователь: «120 написано всегда — живой счётчик не работает?». Подпись
            // показывала только режим. Теперь — живое число кадров в секунду на экране (А — авто, ×2 — удвоение);
            // авто выключило дорисовку — «А✕», молния бледная.
            var lab = '', on = FG.level !== 'off' && S.open;
            if (on) lab = (FG.mode === 'auto' ? 'А' : '') + (FG.level === 'x2' ? '×2 ' : '') + (FG.stats.out > 0 ? FG.stats.out : '…');
            else if (FG.mode === 'auto') lab = 'А✕';
            var l = fw.querySelector('.fgl'); if (l.textContent !== lab) l.textContent = lab; l.style.display = lab ? '' : 'none';
            fw.classList.toggle('off', !on);
        }
        // ▶/⏸ Деки Б — по новому плееру
        if (S.open) {
            var pb = document.getElementById('playPauseBtnDeckBV216');
            var want = isPlaying() ? 'pause' : 'play';
            if (pb && pb.getAttribute('data-jnv-pp') !== want) {
                pb.setAttribute('data-jnv-pp', want);
                pb.innerHTML = want === 'pause'
                    ? '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>'
                    : '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>';
            }
        }
    }
    var _syncBtnsIconsV1 = syncBtns;
    syncBtns = function () { _syncBtnsIconsV1(); try { iconsPaint(); } catch (e) {} };
    (function () {
        function hook() {
            var f = window.syncDeckBPlayBtnIconV216;
            if (typeof f !== 'function' || f._jnvPPV1) return;
            var w = function () {
                if (S.open) { var pb = document.getElementById('playPauseBtnDeckBV216'); if (pb) pb.removeAttribute('data-jnv-pp'); iconsPaint(); return; }
                var pb2 = document.getElementById('playPauseBtnDeckBV216'); if (pb2) pb2.removeAttribute('data-jnv-pp');
                return f.apply(this, arguments);
            };
            w._jnvPPV1 = true;
            window.syncDeckBPlayBtnIconV216 = w;
        }
        hook(); setInterval(hook, 2000);
    })();
    ['play', 'playing', 'pause', 'ended'].forEach(function (tp) {
        document.addEventListener(tp, function (ev) { var id = ev.target && ev.target.id; if (id && /^jnv(Vid|RevA|RevB)V1$/.test(id)) { try { iconsPaint(); } catch (e) {} } }, true);
    });
    setInterval(function () { try { iconsPaint(); } catch (e) {} }, 300);
    // ================= END [FIX-VIDEO-NATIVE-ICONS-V1] =================
    // ================= [FIX-DECKB-LANDPHONE-V1] Телефон повёрнут боком — как во весь экран =================
    // 21.12.2026, пользователь: «когда будет ок, скопируешь стиль полностью в режим при обычном телефонном повороте
    // экрана». Когда сам телефон лежит боком (экран шире, чем выше), плеер занимает весь экран, а полоса и кнопки
    // Деки Б переезжают внутрь него вниз — как в режиме «во весь экран». Картинка тут не поворачивается (телефон
    // уже повернул её сам), поэтому полоса обычная, горизонтальная. Повернули обратно — всё на прежние места.
    function landPhone() { return !!(S.open && !S.mini && !S.rot && !S.full && innerWidth > innerHeight); }
    window.jnvLandPhoneV1 = landPhone;
    var dbLayoutPrevLP = dbLayout;
    dbLayout = function () {
        var r = root();
        if (r && landPhone()) { r.style.bottom = '0px'; r.style.zIndex = '2147483100'; return; }
        return dbLayoutPrevLP.apply(this, arguments);
    };
    // старый таймер возвращает деку на место, если нет поворота / весь экран — при повороте телефона не даём
    var dhMoveOutPrevLP = dhMoveOut;
    dhMoveOut = function () { if (landPhone()) return; return dhMoveOutPrevLP.apply(this, arguments); };
    function lpTick() {
        if (landPhone()) {
            var h = document.getElementById('jnvDeckHostV1');
            var off = DH_IDS.some(function (id) { var e = document.getElementById(id); return e && (!h || e.parentNode !== h); });
            if (!DH.moved || off) dhMoveIn();
            dbLayout();
        }
    }
    setInterval(lpTick, 250);
    window.addEventListener('resize', function () { lpTick(); try { dbLayout(); } catch (e) {} });
    // ================= END [FIX-DECKB-LANDPHONE-V1] =================
    // ================= [FIX-VIDEO-NATIVE-BACKMINI-V1] «Назад» сворачивает видео в окошко; молния нажимается =================
    // 21.12.2026, пользователь:
    //  1) «кнопка назад в вертикальном и горизонтальном положении при воспроизведении видео не должна писать „нет
    //     открытых окон“, а должна сворачивать видео в то самое окошко, 1/4 ширины». Нижняя полоска «назад/домой/
    //     окна» (ui_navbar_v423.js) не знала про плеер и писала «Открытых окон нет»; системный «назад» плеер закрывал.
    //     Теперь: открыта панель (дорожки, громкость, меню) — «назад» закрывает её; иначе — видео в окошко.
    //     Уже в окошке — «назад» работает как обычно в приложении.
    //  2) «в горизонтальном положении брать 1/4 уже высоты, а ширину подстроить по разрешению видео».
    //  3) «кнопка генерации кадров серая всегда… почини». Причина — правило [FIX-VIDEO-NATIVE-ICONS-V1]
    //     «#jnvFgWrapV1 .jnv-b{pointer-events:none}» задевало и сам список выбора (у него тоже класс jnv-b):
    //     касание проходило сквозь, режим не выбирался. Значок оставляем «сквозным», список — снова нажимается.
    (function () {
        var st = document.createElement('style');
        st.textContent = '#jnvFgWrapV1 select#jnvFgSelV1{pointer-events:auto!important}';
        document.head.appendChild(st);
    })();
    var miniSizePrevBM = miniSize;
    miniSize = function () {
        if (innerWidth <= innerHeight) return miniSizePrevBM.apply(this, arguments);
        var v = vid(), vw = (v && v.videoWidth) || 16, vh = (v && v.videoHeight) || 9;
        var h = Math.max(62, Math.round(innerHeight * 0.25));
        var w = Math.round(h * vw / vh);
        if (w > innerWidth * 0.45) { w = Math.round(innerWidth * 0.45); h = Math.round(w * vh / vw); }
        MINI.w = w; MINI.h = h;
    };
    function backToMini() {
        if (!S.open || S.mini) return false;
        var pop = document.getElementById('jnvPopV1');
        if (pop && pop.classList.contains('on')) { pop.classList.remove('on'); return true; }
        var trk = document.getElementById('jnvTrkV1');
        if (trk && trk.classList.contains('on')) { try { trkClose(); } catch (e) { trk.classList.remove('on'); } return true; }
        try { if (MIX.mode) { mixClose(); return true; } } catch (e) {}
        setMini(true);
        return true;
    }
    window.jnvBackToMiniV1 = backToMini;
    function hookBackMini() {
        var n = window.jennyNavV423;
        if (typeof n === 'function' && !n._jnvBackMiniV1) {
            var wn = function (cmd) {
                if (cmd === 'back') { try { if (backToMini()) return; } catch (e) {} }
                return n.apply(this, arguments);
            };
            try { Object.keys(n).forEach(function (k) { wn[k] = n[k]; }); } catch (e) {}
            wn._jnvBackMiniV1 = true;
            window.jennyNavV423 = wn;
        }
        var f = window.toggleVideoNativeFullscreenV132;
        if (typeof f === 'function' && !f._jnvBackMiniV1) {
            var wf = function () {
                try { if (backToMini()) return; } catch (e) {}
                return f.apply(this, arguments);
            };
            try { Object.keys(f).forEach(function (k) { wf[k] = f[k]; }); } catch (e) {}
            wf._jnvBackMiniV1 = true;
            window.toggleVideoNativeFullscreenV132 = wf;
        }
    }
    hookBackMini(); setInterval(hookBackMini, 1500);
    // ================= END [FIX-VIDEO-NATIVE-BACKMINI-V1] =================
    // ================= [FIX-FRAMEGEN-AUTO-FAIR-V1] «Авто» дорисовки: не путать заминки приложения со слабым телефоном =================
    // 21.12.2026, пользователь: «включил авто — написало „телефон слабоват“; Poco F9 Ultra, 16 ГБ, троттлинга нет».
    // Замер на телефоне: 120 к/с держатся ровно, но строго раз в 5 с экран проседает до 108–113 и даёт 3–6 заминок.
    // Профиль показал виновника — таймер ui_video.js (setInterval …5003): syncDiscoveredVideosIntoPlaylistV134(false)
    // каждые 5 с перерисовывает список и полоску плейлистов главного экрана (50–100 мс), хотя их закрывает видео.
    // Оценщик же считал «плохой» секунду уже с 3 заминками из 120, а 3 плохие из 15 — «не тянет»: помеха раз в 5 с
    // ровно и даёт 3 из 15. Удвоение он мерил по тем же цифрам экрана — и оно «проваливалось» так же → «слабоват».
    //  1) пока видео открыто НЕ в окошке, плановая проверка списка (вызов без force) откладывается и делается
    //     один раз после закрытия/сворачивания. Ручные обновления (force=true) — как раньше. Старый таймер не тронут.
    //  2) оценщик: плохая секунда — заминок ≥ 5% кадров экрана (при 120 Гц — 6) или частота ниже 85% от лучшей
    //     за последние 10 с (не «за всё время»); ступень проваливается при ≥ 5 плохих из 15 (треть, а не пятая часть);
    //     «выкл» больше не запоминается навсегда — в следующий раз проверка заново; в сообщении — цифры.
    var SYNC_DEFER = { pending: false, lastMini: 0 };
    // в окошке список виден — но пока там играет видео, проверяем не чаще раза в 30 с (на телефоне окошко тоже дёргалось)
    function syncCovered() {
        if (!S.open) return false;
        if (!S.mini) return true;
        if (!isPlaying()) return false;
        if (Date.now() - SYNC_DEFER.lastMini > 30000) { SYNC_DEFER.lastMini = Date.now(); return false; }
        return true;
    }
    function hookSyncDefer() {
        var f = window.syncDiscoveredVideosIntoPlaylistV134;
        if (typeof f !== 'function' || f._jnvDeferV1) return;
        var w = function (forceScan) {
            if (!forceScan && !SYNC_DEFER.bypass && syncCovered()) { SYNC_DEFER.pending = true; return Promise.resolve(); }
            return f.apply(this, arguments);
        };
        try { Object.keys(f).forEach(function (k) { w[k] = f[k]; }); } catch (e) {}
        w._jnvDeferV1 = true;
        window.syncDiscoveredVideosIntoPlaylistV134 = w;
    }
    hookSyncDefer(); setInterval(hookSyncDefer, 1500);
    setInterval(function () {
        if (SYNC_DEFER.pending && !syncCovered()) {
            SYNC_DEFER.pending = false;
            SYNC_DEFER.bypass = true; // проверка «можно ли» уже сделана — второй раз не спрашиваем (иначе в окошке откладывалось бы вечно)
            try { window.syncDiscoveredVideosIntoPlaylistV134(false); } catch (e) {}
            SYNC_DEFER.bypass = false;
        }
    }, 1000);
    window.jnvSyncDeferStateV1 = SYNC_DEFER;

    // [FIX-APP-ONSCREEN-V1] прямой сигнал от Android (MainActivity: onResume/onPause/onStop/фокус окна).
    // Пока сигналов не было (старая сборка, стенд) — считаем, что на экране; после возвращения 3 с не в счёт.
    var APPST = { resumed: true, focused: true, at: 0, log: [] };
    window.jnvAppStateV1 = function (ev) {
        if (ev === 'resume') APPST.resumed = true;
        else if (ev === 'pause' || ev === 'stop') APPST.resumed = false;
        else if (ev === 'focus') APPST.focused = true;
        else if (ev === 'blur') APPST.focused = false;
        APPST.at = performance.now();
        APPST.log.push(Math.round(APPST.at / 1000) + ':' + ev); if (APPST.log.length > 20) APPST.log.shift();
        if (APPST.resumed && APPST.focused) { try { fgQuiet(3000); } catch (e) {} }
    };
    window.jnvAppStateInfoV1 = APPST;
    function appOnScreen() { return APPST.resumed && APPST.focused && performance.now() - APPST.at > 3000; }
    var FGHZ = [];
    fgAuto = function () {
        var st = FG.stats, v = vid();
        if (st.screenHz > FG.peakHz) FG.peakHz = st.screenHz;
        FGHZ.push(st.screenHz); if (FGHZ.length > 10) FGHZ.shift();
        var A = FG.auto;
        if (FG.mode !== 'auto' || !A || FG.level === 'off') return;
        // [FIX-FRAMEGEN-AUTO-AWAY-V1] на телефоне (#563): ушли в другое приложение / шторку / погас экран — видео
        // играет дальше, а страница этого не узнаёт (visibilityState остаётся visible), экран для неё обновляется 3–12
        // раз в секунду. Такие секунды считались «плохими» → «телефон слабоват». Теперь: экран ниже 40 Гц или
        // «картинка в картинке» — секунда не в счёт (и не попадает в «лучшую частоту»).
        var away = st.screenHz < 40 || (document.body && document.body.classList.contains('jnv-pip')) ||
                   !appOnScreen(); // [FIX-APP-ONSCREEN-V1] прямой сигнал от Android
        if (away) { FGHZ.pop(); return; }
        var usable = S.open && !S.rev && v && !v.paused && !v.seeking && v.readyState >= 3 &&
                     document.visibilityState === 'visible' && performance.now() > FG.quietUntil && st.out > 0;
        if (!usable) return;
        var best = Math.max.apply(null, FGHZ.concat([60]));
        var missLim = Math.max(3, Math.ceil(st.screenHz * 0.05));
        // + сама дорисовка не успела: выдала меньше 80% кадров экрана (это и есть настоящая нагрузка на телефон)
        var bad = (st.miss >= missLim) || (best >= 50 && st.screenHz < best * 0.85) || (st.out < st.screenHz * 0.8);
        A.log = A.log || []; A.log.push(st.screenHz + '/' + st.miss); if (A.log.length > 15) A.log.shift();
        if (A.phase === 'test') {
            A.sec++; if (bad) A.bad++;
            if (A.sec < 15) return;
            if (A.bad >= 5) {
                if (FG.level === '120') { A.sec = 0; A.bad = 0; fgSetLevel('x2'); msg('⚡ 120 не держится ровно (' + A.log.slice(-3).join(' ') + ' Гц/заминки) — пробую удвоение', false, 0); setTimeout(function () { msg(''); }, 2600); return; }
                fgSetLevel('off'); A.phase = 'done';
                try { localStorage.removeItem(FG_AUTO_KEY + fgBucket()); } catch (e) {} // не навсегда: в следующий раз проверим заново
                msg('📱 Дорисовка сейчас идёт неровно (экран ' + st.screenHz + ' Гц, заминок ' + st.miss + ' за секунду) — выключил. В следующий раз проверю снова.', false, 0);
                setTimeout(function () { msg(''); }, 6000);
                return;
            }
            A.phase = 'done';
            try { localStorage.setItem(FG_AUTO_KEY + fgBucket(), FG.level); } catch (e) {}
            return;
        }
        // уже решено: вверх не лезем; если долго плохо (8 из 12 с) — на ступень ниже (только на этот раз)
        A.recent.push(bad ? 1 : 0); if (A.recent.length > 12) A.recent.shift();
        var sum = A.recent.reduce(function (x, y) { return x + y; }, 0);
        if (A.recent.length >= 12 && sum >= 8) {
            var nx = (FG.level === '120') ? 'x2' : 'off';
            A.recent = [];
            fgSetLevel(nx);
            if (nx === 'off') { msg('📱 Дорисовка пошла неровно (экран ' + st.screenHz + ' Гц, заминок ' + st.miss + ') — выключил на это видео.', false, 0); setTimeout(function () { msg(''); }, 6000); }
        }
    };
    // старое решение «выкл», запомненное прежним строгим оценщиком, больше не держим
    try { ['sd', '720', '1080'].forEach(function (b) { if (localStorage.getItem(FG_AUTO_KEY + b) === 'off') localStorage.removeItem(FG_AUTO_KEY + b); }); } catch (e) {}
    // ================= END [FIX-FRAMEGEN-AUTO-FAIR-V1] =================
    // [FIX-DECKB-MAINPOPUP-V1] 21.12.2026 пользователь: «сделай что бы кнопки работали везде и на главном экране —
    // громкость, выбор аудио дорожки/субтитры, эквалайзер». Окна громкости/эквалайзера (#jnvMixV1) и дорожек (#jnvTrkV1)
    // жили только внутри плеера (#jnvOvV1); в плавающем окне плеер маленький, и окно открывалось внутри миниатюры — его не видно.
    // Теперь, когда Дека Б стоит на главном экране (плавающий плеер), эти окна переносятся в отдельный слой поверх всего экрана.
    (function () {
        var cs = document.createElement('style');
        cs.textContent = '#jnvDockPopV1{position:fixed;inset:0;z-index:2147483000;pointer-events:none}' +
            '#jnvDockPopV1>#jnvTrkV1,#jnvDockPopV1>#jnvMixV1{pointer-events:auto}';
        document.head.appendChild(cs);
        function host() {
            var h = document.getElementById('jnvDockPopV1');
            if (!h) { h = document.createElement('div'); h.id = 'jnvDockPopV1'; document.body.appendChild(h); }
            return h;
        }
        function onMain() { return S.open && (S.mini || !DH.moved); }
        function place() {
            var tgt = onMain() ? host() : (document.getElementById('jnvOvV1') || null);
            if (!tgt) return;
            ['jnvMixV1', 'jnvTrkV1'].forEach(function (id) {
                var e = document.getElementById(id);
                if (e && e.parentElement !== tgt) tgt.appendChild(e);
            });
        }
        function wrap(name) {
            var orig = window[name];
            if (typeof orig !== 'function') return;
            window[name] = function () {
                place();
                var r = orig.apply(this, arguments);
                place();
                return r;
            };
        }
        wrap('jnvMixToggleV1');
        wrap('jnvTrkToggleV1');
        // плеер развернули обратно — окна возвращаются внутрь плеера
        setInterval(function () { if (S.open) place(); }, 500);
    })();
    // [FIX-NAV-BACK-HOME-V1] 21.12.2026 пользователь: «назад и тот и тот из видео выходит в главное окно с плавающим
    // плейером, еще назад выходит на раб стол с плав плейером … раб стол приложения выходит на заданный дом экран,
    // который можно указать в настройках». «Тот и тот» — кнопка в нижней панели плеера и кнопка «назад» Android
    // (MainActivity.onBackPressed теперь зовёт window.jnvSysBackV1 вместо закрытия программы).
    (function () {
        var HOME_KEY = 'jnvHomeModuleV1';
        var HOMES = [
            ['', '🏠 Главный экран (аудиоплеер)'],
            ['video', '🎬 Видеоплеер'],
            ['youtube', '▶️ YouTube', 'openYoutubeModalV185'],
            ['ytstudio', '▶️ YouTube-студия', 'openYoutubeStudioModalV230'],
            ['radio', '📻 Радиоэфир', 'openFlacRadioModalV91'],
            ['sc', '☁️ SoundCloud', 'openSoundCloudModalV92'],
            ['torrent', '🧲 Торрент-студия', 'openTorrentHubPreviewModalV91'],
            ['spaces', '🌌 Spaces', 'openSpacesStudioModalV264'],
            ['ost', '🎮 OST / архив', 'openKhinsiderModalV88'],
            ['folders', '📁 Папки', 'openFolderManagerModalV62']
        ];
        function homeGet() { try { return localStorage.getItem(HOME_KEY) || ''; } catch (e) { return ''; } }
        function goDesktop() {
            try { if (window.AndroidBridge && window.AndroidBridge.goDesktopV1) { window.AndroidBridge.goDesktopV1(); return true; } } catch (e) {}
            return false;
        }
        function openHome() {
            var h = homeGet();
            if (h === 'video') {
                if (S.open && S.mini) { try { setMini(false); } catch (e) {} }
                return;
            }
            for (var i = 0; i < HOMES.length; i++) {
                if (HOMES[i][0] === h && HOMES[i][2]) {
                    var f = window[HOMES[i][2]];
                    if (typeof f === 'function') { try { f(); } catch (e) {} }
                    return;
                }
            }
        }
        function nothingToClose() {
            if (S.open && !S.mini) return false;
            try { if (window.jennyNavHasOpenV1 && window.jennyNavHasOpenV1()) return false; } catch (e) { return false; }
            return true;
        }
        var n = window.jennyNavV423;
        if (typeof n === 'function') {
            var wn = function (cmd) {
                if (cmd === 'back' && nothingToClose() && goDesktop()) return;
                if (cmd === 'home') {
                    if (S.open && !S.mini) { try { setMini(true); } catch (e) {} }
                    var r = n.apply(this, arguments);
                    openHome();
                    return r;
                }
                return n.apply(this, arguments);
            };
            try { Object.keys(n).forEach(function (k) { wn[k] = n[k]; }); } catch (e) {}
            window.jennyNavV423 = wn;
        }
        // кнопка «назад» Android: то же, что «назад» в панели. Возвращает true, если обработали.
        window.jnvSysBackV1 = function () {
            try { if (typeof window.jennyNavV423 === 'function') { window.jennyNavV423('back'); return true; } } catch (e) {}
            return false;
        };
        // выбор домашнего экрана — в настройках, сразу под кнопками «загрузить / сохранить»
        setInterval(function () {
            var m = document.getElementById('settingsModal');
            if (!m || document.getElementById('jnvHomeSelV1')) return;
            var c = m.querySelector('.container'); if (!c) return;
            var box = document.createElement('div');
            box.style.cssText = 'display:flex;align-items:center;gap:10px;margin:0 0 15px 0';
            var lb = document.createElement('div'); lb.textContent = '🏠 Кнопка «домой» открывает:'; lb.style.cssText = 'flex:1;font-weight:bold';
            var sel = document.createElement('select'); sel.id = 'jnvHomeSelV1';
            sel.style.cssText = 'flex:1;padding:8px;border-radius:8px';
            HOMES.forEach(function (h) { var o = document.createElement('option'); o.value = h[0]; o.textContent = h[1]; sel.appendChild(o); });
            sel.value = homeGet();
            sel.addEventListener('change', function () { try { localStorage.setItem(HOME_KEY, sel.value); } catch (e) {} });
            box.appendChild(lb); box.appendChild(sel);
            var first = c.firstElementChild;
            if (first && first.nextSibling) c.insertBefore(box, first.nextSibling); else c.appendChild(box);
        }, 1000);
    })();
    // [FIX-ISLAND-MODULES-V1] 21.12.2026 пользователь: «верхнюю строку [островка] забей модулями, которые плюсиком
    // прожаты в шапке плейера, динамически. плюсик снял — он пропал сразу. если он играет — уведомление: невозможно,
    // сейчас играет». Плашку рисует IslandOverlayController.java; сюда — передача списка и проверка «играет».
    (function () {
        function pinned() { try { return (window.getPinnedSourcesV91 && window.getPinnedSourcesV91()) || []; } catch (e) { return []; } }
        var lastCsv = null;
        function send(force) {
            var list = ['music', 'video']; // [FIX-ISLAND-VIDEO-V1] пользователь: «добавь туда деку б, ну типа видео режим»
            pinned().forEach(function (id) { if (id && list.indexOf(id) < 0) list.push(id); });
            var csv = list.join(',');
            if (!force && csv === lastCsv) return;
            lastCsv = csv;
            try { if (window.AndroidBridge && window.AndroidBridge.setIslandModulesV1) window.AndroidBridge.setIslandModulesV1(csv); } catch (e) {}
        }
        window.jnvIslandModulesSendV1 = send;
        function srcUrl() {
            var u = '';
            try { var p = window.player || document.getElementById('player'); if (p) u += ' ' + (p.currentSrc || p.src || ''); } catch (e) {}
            try { var v = document.getElementById('jnvVidV1'); if (v) u += ' ' + (v.currentSrc || ''); } catch (e) {}
            return u;
        }
        function playingModule(id) {
            var sn = {};
            try { sn = window.getActiveSourcesSnapshotV243() || {}; } catch (e) {}
            var mode = window._islandActiveModeV245 || 'music';
            if (id === 'radio') return !!sn.radioPlaying;
            var ostExt = !!(sn.extPlaying && window.isOstAudV1 && window.isOstAudV1(sn.extAud)); // [FIX-ISLAND-OST-V1]
            if (id === 'soundcloud') return !!sn.extPlaying && mode === 'soundcloud' && !ostExt;
            if (id === 'youtube') return mode === 'youtube' && !!(sn.anyPlaying);
            var decks = !!(sn.deckAPlaying || sn.deckBPlaying || (S.open && !(document.getElementById('jnvVidV1') || {}).paused));
            if (id === 'torrent') return decks && (/torrent/i.test(srcUrl()) || !!(sn.stVid && sn.stVid.torHash));
            if (id === 'ost') return ostExt || (decks && /khinsider|ost/i.test(srcUrl()));
            return false;
        }
        window.jnvIslandModulePlayingV1 = playingModule;
        function hookPin() {
            var f = window.togglePinSourceV91;
            if (typeof f !== 'function' || f._islandModV1) return;
            var w = function (srcId, ev) {
                try {
                    if (pinned().indexOf(srcId) >= 0 && playingModule(srcId)) {
                        if (ev && ev.stopPropagation) ev.stopPropagation();
                        if (ev && ev.preventDefault) ev.preventDefault();
                        if (typeof window.showToast === 'function') window.showToast('⛔ Невозможно — сейчас играет');
                        return;
                    }
                } catch (e) {}
                var r = f.apply(this, arguments);
                send(false);
                return r;
            };
            try { Object.keys(f).forEach(function (k) { w[k] = f[k]; }); } catch (e) {}
            w._islandModV1 = true;
            window.togglePinSourceV91 = w;
        }
        function hookCmd() {
            var h = window.handleIslandCommandV245;
            if (typeof h !== 'function' || h._islandModV1) return;
            var w = function (cmd, arg) {
                if (cmd === 'open_module' && arg === 'video') { // [FIX-ISLAND-VIDEO-V1]
                    try {
                        if (S.open) { if (S.mini) setMini(false); }
                        else if (typeof window.showToast === 'function') window.showToast('🎬 Видео сейчас не открыто — выбери его в Деке Б');
                    } catch (e) {}
                    return;
                }
                if (cmd === 'open_module') {
                    try { if (window.triggerSourceActionV91) window.triggerSourceActionV91(arg); } catch (e) {}
                    return;
                }
                if (cmd === 'open_playing') {
                    // развернуть играющий модуль: видео — плеер на весь экран, иначе — окно модуля
                    try {
                        if (S.open && S.mini) { setMini(false); return; }
                        var m = window._islandActiveModeV245 || 'music';
                        try { var sx = window.getActiveSourcesSnapshotV243(); if (m === 'soundcloud' && window.isOstAudV1 && window.isOstAudV1(sx.extAud)) m = 'ost'; } catch (e2) {} // [FIX-ISLAND-OST-V1]
                        if (m !== 'music' && window.triggerSourceActionV91) window.triggerSourceActionV91(m);
                    } catch (e) {}
                    return;
                }
                return h.apply(this, arguments);
            };
            try { Object.keys(h).forEach(function (k) { w[k] = h[k]; }); } catch (e) {}
            w._islandModV1 = true;
            window.handleIslandCommandV245 = w;
        }
        hookPin(); hookCmd(); send(true);
        // старые модули могут переопределить функции позже; плюсик могут поменять и другим путём — сверяем раз в 2 с
        setInterval(function () { hookPin(); hookCmd(); send(false); }, 2000);
        setTimeout(function () { send(true); }, 5000);
    })();
    // [FIX-YT-NATIVE-V1] 21.12.2026 пользователь: «давай порядок сделаем в ютуб — аудио и видео в отдельном плеере
    // (наш плеер), стилизуй его в стиле нашего видеоплеера; кнопка экспорта в хфлак — это мало, по умолчанию опус,
    // он же первый в выпадающем списке (MP3 / M4A, xFLAC, Opus, любые исходные форматы); островок должен показывать
    // ютуб, когда играет этот плеер». Раньше: звук YouTube — в Деке А, видео — в старом плеере Деки Б.
    // Теперь оба открываются в нашем плеере (видео — картинкой, звук — с обложкой ролика). Выключатель для отката:
    // window._jnvYtNativeOffV1 = true (тогда всё как раньше).
    (function () {
        function ytOn() { return window._jnvYtNativeOffV1 !== true && getMode() === 'native'; }
        function isYtOpen() { return S.open && S.opts && S.opts.isYoutube; }
        window.jnvIsYtOpenV1 = function () { return !!isYtOpen(); };

        // --- звук YouTube из списка: в наш плеер (с обложкой), а не в Деку А
        var prevPlayYt = window.playYtStudioItemByIndexV252;
        if (typeof prevPlayYt === 'function' && !prevPlayYt._jnvYtV1) {
            var wp = async function (idx, btnEl) {
                if (!ytOn()) return prevPlayYt.apply(this, arguments);
                var st = window._ytStudioStateV252 || {};
                var items = st.results || [];
                if (idx < 0 || idx >= items.length) return;
                var item = items[idx];
                if (isYtOpen() && S.opts.ytId === item.id) { togglePlay(); poke(); return; }
                st.currentIdx = idx;
                window._lastYtTrackIdxV252 = idx;
                window._lastYtVideoIdV252 = item.id;
                window._lastYtTrackMetaV252 = item;
                window._islandActiveModeV245 = 'youtube';
                window._islandExplicitModeTsV245 = Date.now();
                window._lastActiveMediaSourceV243 = 'youtube';
                var old = btnEl ? btnEl.innerText : '';
                if (btnEl) btnEl.innerText = '⏳ Открываю…';
                try {
                    var pr = await fetch('/api/youtube/prepare_deck_a', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ id: item.id, limit_mb: (window.getYtPreloadLimitMbV253 ? window.getYtPreloadLimitMbV253() : 60), audio_pref: (window.getYtAudioStreamPrefV255 ? window.getYtAudioStreamPrefV255() : '') })
                    });
                    var j = await pr.json();
                    if (!j || j.status !== 'ok' || !j.stream_url) throw new Error((j && j.error) || 'Не удалось подготовить звук');
                    var thumb = item.thumbnail || ('https://i.ytimg.com/vi/' + item.id + '/hqdefault.jpg');
                    openNative(j.stream_url, '[YT] ' + (item.title || item.id), { isYoutube: true, ytId: item.id, ytIdx: idx, audioOnly: true, poster: thumb, duration: Number(j.duration || item.duration || 0) });
                } catch (e) {
                    if (typeof window.showToast === 'function') window.showToast('❌ YouTube: ' + (e.message || e));
                } finally { if (btnEl) btnEl.innerText = old || '▶ Слушать'; }
            };
            try { Object.keys(prevPlayYt).forEach(function (k) { wp[k] = prevPlayYt[k]; }); } catch (e) {}
            wp._jnvYtV1 = true;
            window.playYtStudioItemByIndexV252 = wp;
        }

        // --- обложка для звука, флаги для островка, ⏮/⏭ по списку YouTube
        var prevOpenNative = openNative;
        openNative = function (url, title, opts) {
            var r = prevOpenNative.apply(this, arguments);
            try {
                var v = vid(), o = opts || {};
                if (v) v.poster = o.audioOnly && o.poster ? o.poster : '';
                var stg = document.getElementById('jnvStageV1');
                if (stg) stg.style.background = (o.audioOnly && o.poster) ? ('#000 center/contain no-repeat url("' + o.poster + '")') : '';
                if (o.isYoutube) {
                    if (o.ytId) window._lastYtVideoIdV252 = o.ytId;
                    window._isYoutubeDeckBActiveV262 = true;
                    window._islandActiveModeV245 = 'youtube';
                    window._islandExplicitModeTsV245 = Date.now();
                }
                ytSaveSync();
            } catch (e) {}
            return r;
        };
        var prevAdj = playAdjacent;
        playAdjacent = function (dir, auto) {
            if (isYtOpen() && typeof S.opts.ytIdx === 'number' && window.playYtStudioItemByIndexV252) {
                var items = ((window._ytStudioStateV252 || {}).results || []);
                var n = S.opts.ytIdx + dir;
                if (n >= 0 && n < items.length) { window.playYtStudioItemByIndexV252(n); return; }
                if (auto) return;
                if (typeof window.showToast === 'function') window.showToast(dir > 0 ? 'Это последний в списке YouTube' : 'Это первый в списке YouTube');
                return;
            }
            return prevAdj.apply(this, arguments);
        };

        // --- кнопка «сохранить» (значок + выпадающий список, Opus первым) — только для YouTube
        var SAVE_IC = '<svg viewBox="0 0 24 24" width="29" height="29" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11"/><path d="M7 10l5 5 5-5"/><path d="M5 19h14"/></svg>';
        var fmtFor = '';
        function ytId() {
            if (!isYtOpen()) return '';
            if (S.opts.ytId) return S.opts.ytId;
            var m = String(S.src || '').match(/[?&]v=([A-Za-z0-9_-]{11})/);
            return (m && m[1]) || window._lastYtVideoIdV252 || '';
        }
        function ytSaveSync() {
            var r = root(); if (!r) return;
            var w = document.getElementById('jnvYtSaveWrapV1');
            if (!w) {
                var fit = document.getElementById('jnvFgWrapV1') || document.getElementById('jnvFitV1');
                if (!fit) return;
                w = document.createElement('span'); w.id = 'jnvYtSaveWrapV1';
                w.style.cssText = 'position:relative;flex-shrink:0';
                w.innerHTML = '<span class="jnv-b" title="Сохранить трек">' + SAVE_IC + '</span>';
                var sel = document.createElement('select'); sel.id = 'jnvYtSaveSelV1';
                sel.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;opacity:0;margin:0;padding:0;border:none';
                w.appendChild(sel);
                fit.parentNode.insertBefore(w, fit);
                sel.addEventListener('change', function () { var f = sel.value; sel.value = ''; if (f) doSave(f); });
                w.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });
            }
            var on = !!isYtOpen();
            w.style.display = on ? '' : 'none';
            var id = ytId();
            if (on && id && fmtFor !== id) { fmtFor = id; loadFormats(id); }
        }
        function fillSel(items) {
            var sel = document.getElementById('jnvYtSaveSelV1'); if (!sel) return;
            sel.innerHTML = '';
            var ph = document.createElement('option'); ph.value = ''; ph.textContent = '💾 Сохранить трек как…'; ph.disabled = true; sel.appendChild(ph);
            items.forEach(function (it) { var o = document.createElement('option'); o.value = it.fmt; o.textContent = it.label; sel.appendChild(o); });
            sel.value = '';
        }
        function loadFormats(id) {
            fillSel([{ fmt: 'opus', label: '🎧 Opus (оригинал YouTube)' }, { fmt: 'm4a', label: '🎵 M4A (AAC)' }, { fmt: 'mp3', label: '🎶 MP3 320 кбит/с' }, { fmt: 'xflac', label: '🧬 xFLAC' }]);
            fetch('/api/youtube/formats_v1?v=' + encodeURIComponent(id)).then(function (r) { return r.json(); }).then(function (j) {
                if (j && j.items && fmtFor === id) fillSel(j.items);
            }).catch(function () {});
        }
        var saving = false;
        function doSave(fmt) {
            var id = ytId(); if (!id) return;
            if (saving) { if (typeof window.showToast === 'function') window.showToast('⏳ Уже сохраняю…'); return; }
            saving = true;
            var title = String(S.title || '').replace(/^\[YT[^\]]*\]\s*/, '').replace(/\s*\[\d+p\]\.mp4$/, '');
            if (typeof window.showToast === 'function') window.showToast('💾 Сохраняю: ' + fmt.replace('orig:', 'дорожка '));
            var req = fmt === 'xflac'
                ? fetch('/api/youtube/save_xflac', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: id, title: title, audio_format: 'xflac', xflac_mode: 0 }) })
                : fetch('/api/youtube/save_fmt_v1', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: id, fmt: fmt, title: title }) });
            req.then(function (r) { return r.json(); }).then(function (j) {
                if (j && j.status === 'ok') {
                    if (typeof window.showToast === 'function') window.showToast('✅ Сохранено: ' + (j.name || j.filename || 'в папку музыки'));
                    try { if (typeof window.loadTracks === 'function') window.loadTracks(); } catch (e) {}
                } else if (typeof window.showToast === 'function') window.showToast('❌ Не сохранилось: ' + ((j && j.error) || 'ошибка'));
            }).catch(function (e) {
                if (typeof window.showToast === 'function') window.showToast('❌ Не сохранилось: ' + (e.message || e));
            }).then(function () { saving = false; });
        }

        // --- островок: наш плеер играет — для островка это «Дека Б» (видео) или YouTube
        var prevSnap = window.getActiveSourcesSnapshotV243;
        if (typeof prevSnap === 'function' && !prevSnap._jnvYtV1) {
            var ws = function () {
                var o = prevSnap.apply(this, arguments) || {};
                try {
                    if (S.open && !o.deckBPlaying && isPlaying()) {
                        o.deckBPlaying = true; o.anyPlaying = true; o.vid = vid();
                        // название и адрес — из нашего плеера (островок читает их отсюда); копия, старое состояние не трогаем
                        var sv = {}; try { Object.keys(o.stVid || {}).forEach(function (k) { sv[k] = o.stVid[k]; }); } catch (e2) {}
                        sv.active = true; sv.currentTitle = S.title || ''; sv.currentUrl = S.src || '';
                        o.stVid = sv;
                    }
                    if (S.open) window._isYoutubeDeckBActiveV262 = !!isYtOpen();
                } catch (e) {}
                return o;
            };
            try { Object.keys(prevSnap).forEach(function (k) { ws[k] = prevSnap[k]; }); } catch (e) {}
            ws._jnvYtV1 = true;
            window.getActiveSourcesSnapshotV243 = ws;
        }
        // кнопки островка управляют нашим плеером, пока он открыт и музыка в Деке А не играет
        function hookIslandCmd() {
            var h = window.handleIslandCommandV245;
            if (typeof h !== 'function' || h._jnvYtCmdV1) return;
            var w = function (cmd, arg) {
                try {
                    var deckA = (typeof window.isDeckAActuallyPlayingV232 === 'function') && window.isDeckAActuallyPlayingV232();
                    var m = window._islandActiveModeV245;
                    if (S.open && !deckA && (m === 'youtube' || m === 'music' || isYtOpen())) {
                        if (cmd === 'toggle') { togglePlay(); return; }
                        if (cmd === 'prev') { playAdjacent(-1, false); return; }
                        if (cmd === 'next') { playAdjacent(1, false); return; }
                        if (cmd === 'seek') { var t = parseFloat(arg); if (isFinite(t)) seekTo(t); return; }
                    }
                } catch (e) {}
                return h.apply(this, arguments);
            };
            try { Object.keys(h).forEach(function (k) { w[k] = h[k]; }); } catch (e) {}
            w._jnvYtCmdV1 = true;
            window.handleIslandCommandV245 = w;
        }
        hookIslandCmd();
        setInterval(function () {
            hookIslandCmd();
            try { if (S.open) ytSaveSync(); } catch (e) {}
            if (S.open && isPlaying() && typeof window.syncPermanentForegroundNotificationV212 === 'function') {
                try { window.syncPermanentForegroundNotificationV212(false); } catch (e) {}
            }
        }, 1000);
    })();
})();
