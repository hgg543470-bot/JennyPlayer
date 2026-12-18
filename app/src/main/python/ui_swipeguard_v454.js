/* [FIX-SWIPE-NOT-TAP-V454] Свайп не должен срабатывать как нажатие.
 *
 * Что было не так (замечено на телефоне, сборка #483):
 *  1. Горизонтальные ползунки (.hz-slider: эквалайзер, «упругость петель», прозрачность темы и т.п.)
 *     меняли значение от первого же касания — в том числе когда палец просто листал окно вверх-вниз
 *     и случайно проходил по ползунку.
 *  2. В окне экспорта кнопки частоты и разрядности (#srBtnGroupV86, #bdBtnGroupV157) срабатывали
 *     в момент касания (pointerdown, ui_export.js, V161), а не при отпускании — то есть и при свайпе.
 *
 * Как сделано (старый код не тронут, всё перехватывается на уровне документа):
 *  1. Ползунок: пока непонятно, тап это или свайп, изменения значения «придерживаются» (обработчики
 *     ползунка их не видят, сам ползунок возвращается на прежнее место). Палец пошёл вбок — это
 *     перетаскивание, ползунок работает как обычно. Палец пошёл вверх-вниз — это листание, значение
 *     остаётся прежним. Палец отпущен на месте — это тап, значение ставится в точку касания.
 *  2. Кнопки экспорта: касание до старого обработчика не доходит; выбор срабатывает при отпускании,
 *     если палец не сдвинулся и остался на той же кнопке.
 *  Мышь не затронута — только касания пальцем.
 */
;(function() {
    if (window._jennySwipeGuardV454Installed) return;
    window._jennySwipeGuardV454Installed = true;

    var MOVE_PX = 8;                    // сдвиг, после которого решаем: перетаскивание или листание
    var SLIDER_SEL = 'input[type="range"].hz-slider';
    var st = null;                      // состояние текущего касания ползунка
    var stats = { held: 0, taps: 0, drags: 0, scrolls: 0, btnTaps: 0, btnSwipes: 0 };
    window._jennySwipeGuardStateV454 = function() { return JSON.parse(JSON.stringify(stats)); };   // для проверки в отладчике

    try {
        var css = document.createElement('style');
        css.id = 'jennySwipeGuardCssV454';
        // вертикальное движение по ползунку отдаётся листанию окна, горизонтальное — самому ползунку
        css.textContent = SLIDER_SEL + '{touch-action:pan-y;}';
        document.head.appendChild(css);
    } catch (e) {}

    function fire(el, type) {
        try { el.dispatchEvent(new Event(type, { bubbles: true })); } catch (e) {}
    }
    function sliderOf(ev) {
        var t = ev.target;
        return (t && t.matches && t.matches(SLIDER_SEL)) ? t : null;
    }

    document.addEventListener('touchstart', function(ev) {
        var el = sliderOf(ev);
        if (!el || !ev.touches || ev.touches.length !== 1) { st = null; return; }
        st = { el: el, old: el.value, pending: null, x: ev.touches[0].clientX, y: ev.touches[0].clientY, mode: null, own: false };
    }, { capture: true, passive: true });

    function holdInput(ev) {
        if (!st || ev.target !== st.el || st.own) return;
        if (st.mode === 'drag') return;                 // перетаскивание — ползунок работает как обычно
        // тап/свайп ещё не определён или это листание: обработчики ползунка событие не получают
        ev.stopImmediatePropagation();
        ev.stopPropagation();
        stats.held++;
        if (st.el.value !== st.old) {
            st.pending = st.el.value;
            st.el.value = st.old;
        }
    }
    document.addEventListener('input', holdInput, true);
    document.addEventListener('change', holdInput, true);

    document.addEventListener('touchmove', function(ev) {
        if (!st || st.mode || !ev.touches || !ev.touches.length) return;
        var dx = Math.abs(ev.touches[0].clientX - st.x), dy = Math.abs(ev.touches[0].clientY - st.y);
        if (dx < MOVE_PX && dy < MOVE_PX) return;
        if (dx >= dy) { st.mode = 'drag'; stats.drags++; }
        else { st.mode = 'scroll'; stats.scrolls++; }
    }, { capture: true, passive: true });

    function finish(ev) {
        if (!st) return;
        var s = st;
        if (ev.type === 'touchend' && !s.mode) {
            // палец отпущен на месте — это тап: ставим значение в точку касания
            stats.taps++;
            if (s.pending !== null && s.pending !== s.el.value) {
                s.own = true;
                s.el.value = s.pending;
                fire(s.el, 'input');
                fire(s.el, 'change');
            }
            // браузер после тапа может ещё раз прислать то же значение — пропускаем его как обычное
            st = null;
            return;
        }
        if (s.mode === 'drag') { st = null; return; }
        // листание или отменённое касание: значение остаётся прежним; «хвост» событий глушим ещё чуть-чуть
        if (s.el.value !== s.old) s.el.value = s.old;
        s.mode = 'scroll';
        setTimeout(function() { if (st === s) st = null; }, 350);
    }
    document.addEventListener('touchend', finish, { capture: true, passive: true });
    document.addEventListener('touchcancel', finish, { capture: true, passive: true });

    // ---- кнопки частоты и разрядности в окне экспорта ----
    var BTN_SEL = '#srBtnGroupV86 button[data-sr], #bdBtnGroupV157 button[data-bd]';
    var bt = null;
    function btnOf(ev) {
        var t = ev.target;
        return (t && t.closest) ? t.closest(BTN_SEL) : null;
    }
    window.addEventListener('pointerdown', function(ev) {
        if (ev.pointerType !== 'touch') return;
        var b = btnOf(ev);
        if (!b) { bt = null; return; }
        bt = { b: b, id: ev.pointerId, x: ev.clientX, y: ev.clientY, moved: false };
        ev.stopPropagation();           // старый обработчик «срабатывать по касанию» (V161) событие не получает
    }, true);
    window.addEventListener('pointermove', function(ev) {
        if (!bt || ev.pointerId !== bt.id) return;
        if (Math.abs(ev.clientX - bt.x) > MOVE_PX || Math.abs(ev.clientY - bt.y) > MOVE_PX) bt.moved = true;
    }, true);
    window.addEventListener('pointercancel', function(ev) {
        if (bt && ev.pointerId === bt.id) { bt = null; stats.btnSwipes++; }     // браузер начал листать — это свайп
    }, true);
    window.addEventListener('pointerup', function(ev) {
        if (!bt || ev.pointerId !== bt.id) return;
        var s = bt; bt = null;
        if (s.moved || btnOf(ev) !== s.b) { stats.btnSwipes++; return; }
        stats.btnTaps++;
        try {
            if (s.b.hasAttribute('data-sr') && typeof window.selectExportSampleRateV86 === 'function') window.selectExportSampleRateV86(s.b.getAttribute('data-sr'));
            else if (s.b.hasAttribute('data-bd') && typeof window.selectExportBitDepthV157 === 'function') window.selectExportBitDepthV157(s.b.getAttribute('data-bd'));
        } catch (e) {}
    }, true);
})();
