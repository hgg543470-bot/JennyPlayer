/* [JENNY-FILE-INFO] ui_holdseek_v426.js
 * Что здесь: [FIX-HOLD-FAST-SEEK-V426] Быстрая беззвучная перемотка по зажатию (180 мс) на боковых
 *            островках времени: левый (прошедшее) — назад, правый (оставшееся) — вперёд.
 *            Скорость растёт по параболе: чем дольше держишь, тем быстрее. Дека А и Дека Б.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Почему отдельным слоем, а не правкой старого кода:
 *   Старая перемотка (ui_controls.js setupTimeBlockControls, ui_video_decks.js setupTimeBlockControlsDeckB)
 *   включалась через 420 мс, шла ровно 10 с/с и на Деке А двигала скрытый штатный проигрыватель <audio>.
 *   У треков, которые играют из памяти (.xflac и др.), этот проигрыватель пустой — поэтому перемотка
 *   там не работала вовсе. Старый код НЕ удалён: этот модуль перехватывает касание островка раньше него
 *   (на уровне документа), а короткий тап (реверс / прямой ход) по-прежнему отдаёт старым обработчикам.
 * Карта всех файлов: FILES.md в корне репозитория.
 */
;(function installHoldFastSeekV426() {
    if (window._holdFastSeekInstalledV426) return;
    window._holdFastSeekInstalledV426 = true;

    var HOLD_MS = 180;          // сколько держать палец до включения перемотки
    var TICK_MS = 40;           // как часто пересчитываем положение
    var BASE_SPEED = 10;        // стартовая скорость, секунд трека за секунду (как было раньше)
    var ACCEL = 10;             // парабола: скорость = BASE_SPEED + ACCEL * t²
    var MOVE_CANCEL_PX = 14;    // если палец уехал до включения — это не зажатие

    var BLOCKS = {
        leftTimeBlock:       { deck: 'A', dir: -1 },
        rightTimeBlock:      { deck: 'A', dir: +1 },
        leftTimeBlockDeckB:  { deck: 'B', dir: -1 },
        rightTimeBlockDeckB: { deck: 'B', dir: +1 }
    };

    var hold = null;            // состояние текущего касания островка
    window._holdFastSeekActiveV426 = false;

    // Парабола скорости. Вынесена наружу, чтобы её можно было проверить и подстроить.
    window.holdSeekSpeedV426 = function(heldSec, durSec) {
        var v = BASE_SPEED + ACCEL * heldSec * heldSec;
        var cap = Math.max(60, (durSec || 0) / 3);
        return Math.min(v, cap);
    };

    function findBlock(target) {
        if (!target || !target.closest) return null;
        var el = target.closest('#leftTimeBlock, #rightTimeBlock, #leftTimeBlockDeckB, #rightTimeBlockDeckB');
        if (!el || !BLOCKS[el.id]) return null;
        return { el: el, deck: BLOCKS[el.id].deck, dir: BLOCKS[el.id].dir };
    }

    // ---------- «кран» звука: отдельный узел перед самым выходом ----------
    // Свой узел нужен потому, что masterAntiClickGain движок сам открывает обратно при перестройке цепи.
    function ensureMuteNode() {
        var ctx = window.audioCtx, master = window.masterAntiClickGain;
        if (!ctx || !master) return null;
        if (window._holdSeekMuteNodeV426 && window._holdSeekMuteNodeV426._ctxV426 === ctx && master._holdSeekWiredV426) {
            return window._holdSeekMuteNodeV426;
        }
        try {
            var node = ctx.createGain();
            node.gain.value = 1.0;
            node._ctxV426 = ctx;
            node.connect(ctx.destination);
            master.connect(node);
            try { master.disconnect(ctx.destination); } catch (e) {}
            master._holdSeekWiredV426 = true;
            window._holdSeekMuteNodeV426 = node;
            return node;
        } catch (e) {
            return null;
        }
    }

    function setMuted(muted, delaySec) {
        var node = ensureMuteNode();
        if (!node || !window.audioCtx) return;
        try {
            var t = window.audioCtx.currentTime + (delaySec || 0);
            node.gain.cancelScheduledValues(0);
            node.gain.setValueAtTime(node.gain.value, window.audioCtx.currentTime);
            if (delaySec) node.gain.setValueAtTime(node.gain.value, t);
            node.gain.linearRampToValueAtTime(muted ? 0.0 : 1.0, t + (muted ? 0.015 : 0.04));
        } catch (e) {
            try { node.gain.value = muted ? 0.0 : 1.0; } catch (e2) {}
        }
    }

    // [FIX-OUTPUT-DIP-V431] Короткий «нырок» общей громкости: плавно в ноль за outSec, пауза holdSec, плавно обратно
    // за inSec. Нужен при принудительной смене передачи (ui_hints_v422.js), чтобы звук не обрывался и не
    // включался рывком. Всё расписание задаётся сразу на звуковых часах — таймеров нет, «застрять» в тишине нельзя.
    window.jennyOutputDipV431 = function(outSec, holdSec, inSec) {
        var node = ensureMuteNode();
        if (!node || !window.audioCtx) return false;
        try {
            var now = window.audioCtx.currentTime, g = node.gain;
            var t1 = now + Math.max(0.002, outSec || 0), t2 = t1 + Math.max(0, holdSec || 0);
            g.cancelScheduledValues(0);
            g.setValueAtTime(g.value, now);
            g.linearRampToValueAtTime(0.0, t1);
            g.setValueAtTime(0.0, t2);
            g.linearRampToValueAtTime(1.0, t2 + Math.max(0.005, inSec || 0));
            return true;
        } catch (e) {
            try { node.gain.value = 1.0; } catch (e2) {}
            return false;
        }
    };

    // [FIX-HANDOVER-LEVEL-V433] Плавный «въезд» громкости: общий выход сразу ставится на startGain и за sec секунд
    // плавно возвращается к 1.0 (см. ui_transport.js, переход на распакованный трек). Расписание — на звуковых часах.
    window.jennyOutputGlideV433 = function(startGain, sec) {
        var node = ensureMuteNode();
        if (!node || !window.audioCtx) return false;
        try {
            var g0 = Math.max(0.2, Math.min(5.0, Number(startGain) || 1.0));
            if (Math.abs(g0 - 1.0) < 0.03) return false;          // разницы на слух нет — ничего не трогаем
            var now = window.audioCtx.currentTime, g = node.gain;
            g.cancelScheduledValues(0);
            g.setValueAtTime(g0, now);
            g.exponentialRampToValueAtTime(1.0, now + Math.max(0.05, sec || 1.0));
            return true;
        } catch (e) {
            try { node.gain.value = 1.0; } catch (e2) {}
            return false;
        }
    };

    // ---------- Дека А ----------
    function deckAIsReverse() {
        return Boolean(window.isReversed || (window.scrubState && window.scrubState.isPhysicallyReversed));
    }
    function deckADuration() {
        var player = document.getElementById('audioPlayer');
        if (window.studioBuffer && window.studioBuffer.duration > 0) return window.studioBuffer.duration;
        if (player && isFinite(player.duration) && player.duration > 0 && player.duration < 864000) return player.duration;
        return Number(window._ytKnownDeckADurationV253 || 0) || 0;
    }
    function deckACurrent() {
        var player = document.getElementById('audioPlayer');
        if (typeof window.getTruePlaybackTimeV74_2 === 'function') {
            var s = window.getTruePlaybackTimeV74_2();
            if (isFinite(s)) return s;
        }
        return (player && isFinite(player.currentTime)) ? player.currentTime : 0;
    }

    // Пока идёт перемотка, обычные «часы» плеера не должны перерисовывать время поверх нашего.
    function installProgressFilterA() {
        var orig = window.updateProgressUI;
        if (typeof orig !== 'function' || orig._holdSeekFilterV426) return;
        var filter = function() {
            if (window._holdFastSeekActiveV426 && hold && hold.deck === 'A' && !hold.drawing) return;
            return orig.apply(this, arguments);
        };
        filter._holdSeekFilterV426 = true;
        filter._origV426 = orig;
        // переносим метки старых слоёв, чтобы их таймеры не обернули функцию повторно
        try { for (var k in orig) { if (!(k in filter)) filter[k] = orig[k]; } } catch (e) {}
        window.updateProgressUI = filter;
    }
    function removeProgressFilterA() {
        var cur = window.updateProgressUI;
        if (cur && cur._holdSeekFilterV426 && cur._origV426) window.updateProgressUI = cur._origV426;
    }

    // ---------- Дека Б (видео) ----------
    function deckBVid() { return document.getElementById('jennyVideoElV130'); }
    function deckBDuration() {
        var vid = deckBVid();
        if (!vid) return 0;
        var d = window.getEffectiveVideoDurationV167 ? window.getEffectiveVideoDurationV167(vid) : (vid.duration || 0);
        return (isFinite(d) && d > 0) ? d : 0;
    }
    function deckBCurrent() {
        var vid = deckBVid();
        if (!vid) return 0;
        var c = window.getEffectiveVideoCurrentTimeV167 ? window.getEffectiveVideoCurrentTimeV167(vid) : (vid.currentTime || 0);
        return isFinite(c) ? c : 0;
    }
    function deckBIsReverse() {
        return Boolean(window.isReversedDeckB || (window.videoDeckV131 && window.videoDeckV131.isReversed));
    }
    function muteDeckB(muted) {
        var vid = deckBVid();
        var vd = window.videoDeckV131;
        if (muted) {
            hold.vidWasMuted = vid ? vid.muted : false;
            if (vid) { try { vid.muted = true; } catch (e) {} }
            if (vd && vd.gainNode && vd.gainNode.gain) {
                hold.vdGainWas = vd.gainNode.gain.value;
                try { vd.gainNode.gain.value = 0; } catch (e) {}
            }
        } else {
            if (vid) { try { vid.muted = Boolean(hold.vidWasMuted); } catch (e) {} }
            if (vd && vd.gainNode && vd.gainNode.gain && typeof hold.vdGainWas === 'number') {
                try { vd.gainNode.gain.value = hold.vdGainWas; } catch (e) {}
            }
        }
    }

    // ---------- сама перемотка ----------
    function engage() {
        if (!hold || hold.engaged) return;
        var dur, cur;
        if (hold.deck === 'A') {
            dur = deckADuration(); cur = deckACurrent();
        } else {
            var st = window._vidStateV130;
            if (!deckBVid() || !st || !st.active) { return; }
            dur = deckBDuration(); cur = deckBCurrent();
        }
        if (!(dur > 0.5)) return;

        hold.engaged = true;
        hold.dur = dur;
        hold.target = Math.max(0, Math.min(dur, cur));
        hold.engageTs = performance.now();
        hold.lastTs = hold.engageTs;
        hold.trackName = window.currentPlayingTrack || '';
        window._holdFastSeekActiveV426 = true;
        try { navigator.vibrate(30); } catch (e) {}

        if (hold.deck === 'A') {
            installProgressFilterA();
            setMuted(true);
        } else {
            muteDeckB(true);
        }
        hold.timer = setInterval(tick, TICK_MS);
        tick();
    }

    function tick() {
        if (!hold || !hold.engaged) return;
        var now = performance.now();
        var dt = Math.min(0.25, Math.max(0, (now - hold.lastTs) / 1000));
        hold.lastTs = now;
        var held = (now - hold.engageTs) / 1000;
        var speed = window.holdSeekSpeedV426(held, hold.dur);

        if (hold.deck === 'A') {
            var isRev = deckAIsReverse();
            // в реверсе «время движка» идёт навстречу экранному — как и в старой перемотке
            var step = (isRev ? -hold.dir : hold.dir) * speed * dt;
            hold.target = Math.max(0, Math.min(hold.dur - 0.05, hold.target + step));
            var fn = window.updateProgressUI;
            if (typeof fn === 'function') {
                hold.drawing = true;
                try { fn(hold.target, hold.dur, isRev); } catch (e) {}
                hold.drawing = false;
            }
        } else {
            var st = window._vidStateV130;
            hold.target = Math.max(0.1, Math.min(hold.dur - 0.2, hold.target + hold.dir * speed * dt));
            if (st) {
                st._lastTrueMediaSecV227 = hold.target;
                st._pendingSeekSecV167 = hold.target;
                st._pendingSeekTsV167 = now;
            }
            if (typeof window.updateProgressUIDeckB === 'function') {
                try { window.updateProgressUIDeckB(hold.target, hold.dur, deckBIsReverse()); } catch (e) {}
            }
        }
    }

    function finish(applySeek) {
        var h = hold;
        hold = null;
        if (!h) return;
        clearTimeout(h.pressTimer);
        if (!h.engaged) return;
        clearInterval(h.timer);
        window._holdFastSeekActiveV426 = false;

        if (h.deck === 'A') {
            removeProgressFilterA();
            var sameTrack = (h.trackName === (window.currentPlayingTrack || ''));
            if (applySeek && sameTrack) {
                window._endOfQueueReachedV247 = false;
                try {
                    if (typeof window.seekDeckAToExactSecondV371 === 'function') {
                        window.seekDeckAToExactSecondV371(h.target);
                    } else {
                        var player = document.getElementById('audioPlayer');
                        if (player) player.currentTime = h.target;
                    }
                } catch (e) {}
            }
            // открываем звук чуть позже, когда движок уже запустился с новой точки
            setMuted(false, 0.09);
        } else {
            hold = h; muteDeckB(false); hold = null;
            if (applySeek && typeof window.seekDeckBAndPlayerSyncedV212 === 'function') {
                try { window.seekDeckBAndPlayerSyncedV212(h.target, false, true); } catch (e) {}
            }
        }
    }

    // ---------- касания (на уровне документа, раньше старых обработчиков островков) ----------
    document.addEventListener('touchstart', function(e) {
        if (hold) finish(hold.engaged);      // потерянное «отпускание» — закрываем аккуратно
        var b = findBlock(e.target);
        if (!b) return;
        if (!e.touches || e.touches.length !== 1) return;
        // Старые обработчики островка не должны запустить свою перемотку на 420 мс.
        e.stopPropagation();
        hold = {
            el: b.el, deck: b.deck, dir: b.dir, engaged: false,
            x: e.touches[0].clientX, y: e.touches[0].clientY
        };
        hold.pressTimer = setTimeout(engage, HOLD_MS);
    }, { capture: true, passive: true });

    document.addEventListener('touchmove', function(e) {
        if (!hold || hold.engaged || !e.touches || !e.touches.length) return;
        var d = Math.hypot(e.touches[0].clientX - hold.x, e.touches[0].clientY - hold.y);
        if (d > MOVE_CANCEL_PX) { clearTimeout(hold.pressTimer); hold.cancelled = true; }
    }, { capture: true, passive: true });

    document.addEventListener('touchend', function(e) {
        if (!hold) return;
        if (hold.engaged) {
            // это было зажатие: старый обработчик не должен принять его за тап (реверс)
            e.stopPropagation();
            if (e.cancelable) { try { e.preventDefault(); } catch (err) {} }
            finish(true);
            return;
        }
        var cancelled = hold.cancelled;
        finish(false);
        // короткий тап уходит дальше — старые обработчики включат реверс / прямой ход, как раньше;
        // а если палец съехал с островка — ничего не делаем
        if (cancelled) e.stopPropagation();
    }, { capture: true, passive: false });

    document.addEventListener('touchcancel', function() {
        if (hold) finish(hold.engaged);
    }, { capture: true, passive: true });

    document.addEventListener('visibilitychange', function() {
        if (hold && document.hidden) finish(hold.engaged);
    });
})();
