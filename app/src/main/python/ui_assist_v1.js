/* ================= [FIX-ASSIST-FIND-V1] «🔎 Помочь найти» под поиском торрентов =================
 * Просьба пользователя (19.12.2026): кнопка под поиском — пишешь как можешь («музыка из фильма сарвиголова»),
 * ИИ по жёсткой инструкции отвечает одной строкой для поиска, она сразу вставляется в поиск и ищется.
 * После первого ответа кнопка становится «🙅 Не то» и такой остаётся: каждое нажатие — другой вариант
 * (ИИ получает список уже отвергнутых). Если человек сам поменял текст в поле — всё начинается заново.
 * Ответ даёт ядро Claude Search (/api/cs/assist → claude_search_core.assist); искать можно любым ядром.
 * Если ИИ ещё не подключён — открывается окно «🎁 Бесплатный ИИ» (ui_easyai_v1.js).
 * Модуль — в конце JENNY_BUNDLE_PLAYER (player.py).
 *
 * [FIX-CS-ONE-LINE-V1] 20.12.2026, пользователь: «кнопку помочь найти следует вообще вырезать… одна и та же строка будет
 * и поиском… и в то же время чатом с ИИ». Теперь, если ИИ подключён, фраза своими словами из строки поиска сначала
 * идёт к ИИ (с поиском Google у Gemini это до ~15 с, обычный поиск столько не ждёт), а затем ищется то, что он понял.
 * Разговор («так 4 сезон или 5?», «качаю, поглядим») ответом под строкой, найденные раздачи при этом остаются.
 * Названия (латиница, 1-2 слова) ищутся сразу, как раньше. Под строкой — «🙅 Не то» и «↺», когда есть ответ.
 * Кнопки «Помочь найти» больше нет; без ИИ — ссылка «🤖 Подключить ИИ в поиске». */
;(function() {
    if (window._jennyAssistFindV1) return;
    window._jennyAssistFindV1 = true;

    var BAR_ID = 'jennyAssistBarV1';
    var A = { orig: '', rejected: [], last: null, busy: false, setting: false, note: '', err: '', aiOn: false, prevResp: '' };

    function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function toast(t) { try { if (window.showToast) window.showToast(t); } catch (e) {} }
    function vib(ms) { try { navigator.vibrate(ms); } catch (e) {} }
    function input() { return document.getElementById('torMagnetInpV91'); }

    function reset() { A.orig = ''; A.rejected = []; A.last = null; A.note = ''; A.err = ''; }

    // [FIX-CS-COST-V1] цена ответа ИИ — только настоящая, как её прислал OpenRouter (ядро шлёт cost или null)
    function costTag(c) {
        if (typeof c !== 'number' || !isFinite(c)) return '';
        var t = c === 0 ? 'бесплатно' : ('$' + (c < 0.001 ? c.toFixed(6) : c.toFixed(4)).replace(/0+$/, '').replace(/\.$/, ''));
        return ' <span style="color:#6e7681;white-space:nowrap;">· ' + t + '</span>';
    }

    function html() {
        // [FIX-ASSIST-FIND-V2] счётчик секунд: бесплатные модели бывают заняты, ядро перебирает их до 40 с —
        // без счётчика казалось, что кнопка заела (пользователь, 19.12.2026)
        var secs = A.busy && A.t0 ? Math.round((Date.now() - A.t0) / 1000) : 0;
        var label = A.busy ? ('⏳ ' + secs + ' с') : '🙅 Не то';
        var col = '#e3b341';
        var line = '';
        if (A.busy) line = '<span style="color:#8b949e;">🤖 ИИ думает' + (A.orig ? ' над «' + esc(A.orig.slice(0, 60)) + '»' : '') + '… ' +
            (secs >= 12 ? '<span style="color:#e3b341;">ищет подробности, ещё немного</span>' : '') + '</span>';
        else if (A.err) line = '<b style="color:#ff7b72;">⚠️ ' + esc(A.err) + '</b>';
        else if (A.note && !A.last) line = '<span style="color:#e6edf3;">' + esc(A.note) + '</span>';   // [FIX-CS-ASSIST-BRACKETS-V1]
        else if (A.last) line = '🤖 Похоже, это: <b style="color:#e6edf3;">' + esc(A.last.what || A.last.query) + '</b>' +
            (A.rejected.length ? ' <span style="color:#6e7681;">(вариант ' + (A.rejected.length + 1) + ')</span>' : '') +
            costTag(A.last.cost);
        else if (A.aiOn) line = '<span style="color:#6e7681;">🤖 Пишите название или своими словами — «тот фильм, где…», «а вторую часть» — ИИ поймёт.</span>';
        else line = '<button type="button" data-as-act="setup" style="padding:5px 10px;border-radius:8px;font-size:11.5px;font-weight:800;cursor:pointer;border:1px solid #d2a8ff;background:#161b22;color:#d2a8ff;">🤖 Подключить ИИ в поиске</button>' +
            ' <span style="color:#6e7681;">— чтобы искать своими словами</span>';
        var showBtn = A.busy || A.last;      // [FIX-CS-ONE-LINE-V1] кнопка только «Не то», когда есть ответ
        return '<div style="display:flex;gap:6px;align-items:center;">' +
                (!showBtn ? '' : '<button type="button" data-as-act="go"' + (A.busy ? ' disabled' : '') + ' style="flex:none;padding:6px 12px;border-radius:8px;font-size:12px;font-weight:800;cursor:pointer;border:1.5px solid ' + col + ';background:#161b22;color:' + col + ';">' + label + '</button>') +
                (A.last && !A.busy ? '<button type="button" data-as-act="reset" aria-label="Начать заново" style="flex:none;padding:6px 9px;border-radius:8px;font-size:12px;cursor:pointer;border:1px solid #30363d;background:#11161f;color:#8b949e;">↺</button>' : '') +
                '<div style="flex:1;min-width:0;font-size:11px;color:#8b949e;line-height:1.35;overflow-wrap:anywhere;">' + line + '</div>' +
            '</div>';
    }
    function paint() { var b = document.getElementById(BAR_ID); if (b) b.innerHTML = html(); }

    function bar() {
        var inp = input();
        if (!inp || !inp.parentElement || !inp.parentElement.parentElement) return;
        var row = inp.parentElement;
        var b = document.getElementById(BAR_ID);
        if (b && b.isConnected && b.previousElementSibling === row) return;
        if (!b) { b = document.createElement('div'); b.id = BAR_ID; }
        row.parentElement.insertBefore(b, row.nextSibling);
        paint();
    }

    function runSearch(q) {
        var inp = input();
        if (!inp) return;
        A.ownQ = q;            // [FIX-CS-ONE-SEARCH-V1] этот поиск запустила сама кнопка — его ответ не перехватываем
        A.setting = true;
        inp.value = q;
        try { inp.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
        A.setting = false;
        try { if (typeof window.runTorrentActionV96 === 'function') window.runTorrentActionV96(true); } catch (e) {}
    }

    function go() {
        if (A.busy) return;
        var inp = input();
        var cur = String((inp && inp.value) || '').trim();
        var pushed = false;
        if (A.last) { A.rejected.push({ query: A.last.query, what: A.last.what || '' }); pushed = true; }
        else {
            if (!cur || cur.toLowerCase().indexOf('magnet:?') === 0) {
                A.err = 'Сначала опишите в поле поиска, что ищете — например «музыка из фильма сорвиголова».';
                paint(); try { inp && inp.focus(); } catch (e) {}
                return;
            }
            A.orig = cur;
        }
        A.busy = true; A.err = ''; A.t0 = Date.now(); paint(); vib(15);
        var tick = setInterval(function() { if (!A.busy) { clearInterval(tick); return; } paint(); }, 1000);
        fetch('/api/cs/assist', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                  body: JSON.stringify({ text: A.orig, rejected: A.rejected }) })
            .then(function(r) { return r.json(); })
            .then(function(d) {
                A.busy = false;
                if (d && d.status === 'ok' && d.answer && d.answer.query) {
                    A.last = d.answer; A.err = '';
                    paint();
                    runSearch(d.answer.query);
                    return;
                }
                if (pushed) A.rejected.pop();          // ответа нет — отвергнутый вариант остаётся текущим
                if (d && d.status === 'need_setup') {
                    A.err = 'ИИ ещё не подключён — сейчас откроется окно, это пара нажатий.';
                    paint();
                    try { if (window.jennyEasyAiOpenV1) window.jennyEasyAiOpenV1(); } catch (e) {}
                    return;
                }
                var em = String((d && d.error) || '');
                // [FIX-CS-ASSIST-BRACKETS-V1] ответ-разговор без строки для поиска (ядро шлёт его с «💬») —
                // показываем как ответ, а не как «ИИ не ответил»
                if (em.indexOf('💬') === 0) { A.err = ''; A.note = em; A.last = null; paint(); return; }
                A.note = '';
                A.err = /429|rate|занят|не ответила вовремя|timed? ?out/i.test(em)
                    ? 'Все бесплатные модели сейчас заняты — попробуйте через минуту. (' + em.slice(0, 120) + ')'
                    : 'ИИ не ответил: ' + (em || 'попробуйте ещё раз');
                paint();
            })
            .catch(function() { if (pushed) A.rejected.pop(); A.busy = false; A.err = 'Плеер не ответил — попробуйте ещё раз'; paint(); });
    }

    document.addEventListener('click', function(ev) {
        var t = ev.target && ev.target.closest && ev.target.closest('#' + BAR_ID + ' [data-as-act]');
        if (!t) return;
        ev.preventDefault();
        var act = t.getAttribute('data-as-act');
        if (act === 'go') go();
        else if (act === 'reset') { reset(); paint(); vib(10); }
        else if (act === 'setup') { try { if (window.jennyEasyAiOpenV1) window.jennyEasyAiOpenV1(); } catch (e) {} }
    }, true);   // [FIX-ASSIST-FIND-V3] окно торрента глушит всплытие нажатий (stopPropagation) — на телефоне кнопка
                // не реагировала вовсе; ловим нажатие на пути вниз (capture), до окна
    // человек сам поменял текст — значит, новое описание: «Помочь найти» начинается заново
    document.addEventListener('input', function(ev) {
        if (A.setting || !ev.target || ev.target.id !== 'torMagnetInpV91') return;
        if (A.last || A.err) { reset(); paint(); }
    }, true);

    // [FIX-CS-ONE-SEARCH-V1] Пользователь (20.12.2026): «надо объединять просто поиск с кнопкой помочь найти».
    // Обычный поиск по описанию ядро теперь понимает так же, как кнопка, и присылает её ответ (llm.assist).
    // Показываем его здесь, как после «Помочь найти»: что это за серия/фильм, цена — и кнопка сразу «Не то».
    function takeSearchAnswer(q, d) {
        var a = d && d.llm && d.llm.assist;
        if (!a || A.busy) return;
        if (A.ownQ && q === A.ownQ) return;
        A.ownQ = '';
        A.orig = a.text || q; A.rejected = []; A.err = '';
        if (a.query) { A.last = { query: a.query, what: a.what || '', cost: a.cost }; A.note = ''; }
        else { A.last = null; A.note = a.what ? '💬 ' + a.what : ''; }
        paint();
    }
    // [FIX-CS-ONE-LINE-V1] одна строка — и поиск, и разговор с ИИ
    function refreshAi() {
        return fetch('/api/cs/settings').then(function(r) { return r.json(); }).then(function(d) {
            var st = (d && d.settings) || {};
            var on = !!(st.llm_key_set && st.llm_model && st.llm_mode !== 'off');
            if (on !== A.aiOn) { A.aiOn = on; paint(); }
        }).catch(function() {});
    }
    function looksLikePhrase(q) {
        if (!q || /^magnet:/i.test(q) || /^https?:/i.test(q)) return false;
        var w = q.split(/\s+/).filter(Boolean);
        return /[а-яё]/i.test(q) && (w.length >= 3 || /\?/.test(q));
    }
    function jsonResp(t) { return new Response(t, { status: 200, headers: { 'Content-Type': 'application/json' } }); }
    var _fetch = window.fetch;
    function remember(p) {
        // последний непустой список раздач — чтобы разговор с ИИ не стирал то, что уже нашлось
        p.then(function(r) { return r.clone().text(); }).then(function(t) {
            try { var d = JSON.parse(t); if (d && d.status === 'ok' && (d.results || []).length) A.prevResp = t; } catch (e) {}
        }).catch(function() {});
        return p;
    }
    function viaAi(self, url, opt, body, q) {
        A.orig = q; A.rejected = []; A.last = null; A.note = ''; A.err = '';
        A.busy = true; A.t0 = Date.now(); paint();
        var tick = setInterval(function() { if (!A.busy) { clearInterval(tick); return; } paint(); }, 1000);
        return _fetch.call(window, '/api/cs/assist', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                      body: JSON.stringify({ text: q, rejected: [] }) })
            .then(function(r) { return r.json(); })
            .catch(function() { return { status: 'error', error: 'Плеер не ответил' }; })
            .then(function(d) {
                A.busy = false;
                if (d && d.status === 'ok' && d.answer && d.answer.query) {
                    A.last = d.answer; paint();
                    var inp = input();
                    if (inp) { A.setting = true; inp.value = d.answer.query; try { inp.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {} A.setting = false; }
                    body.query = d.answer.query;
                    var o2 = {}; for (var k in opt) o2[k] = opt[k]; o2.body = JSON.stringify(body);
                    return remember(_fetch.call(self, url, o2));
                }
                var em = String((d && d.error) || '');
                if (em.indexOf('💬') === 0) {
                    // разговор: отвечаем под строкой, список раздач не трогаем
                    A.note = em; paint();
                    return jsonResp(A.prevResp || JSON.stringify({ status: 'ok', results: [] }));
                }
                if (d && d.status === 'need_setup') { A.aiOn = false; refreshAi(); }
                else A.err = 'ИИ не ответил (' + em.slice(0, 100) + ') — ищу как написано';
                paint();
                return remember(_fetch.call(self, url, opt));
            });
    }
    try {
        window.fetch = function(url, opt) {
            try {
                if (String(url).indexOf('/api/torrent/search') !== -1 && opt && opt.body) {
                    var body = JSON.parse(opt.body) || {};
                    var q = String(body.query || '').trim();
                    if (A.ownQ && q === A.ownQ) { A.ownQ = ''; return remember(_fetch.apply(this, arguments)); }
                    if (A.aiOn && !A.busy && looksLikePhrase(q)) return viaAi(this, url, opt, body, q);
                    if (A.last && q !== A.last.query) { reset(); paint(); }
                    var p = remember(_fetch.apply(this, arguments));
                    p.then(function(r) { return r.clone().json(); }).then(function(d) { takeSearchAnswer(q, d); }).catch(function() {});
                    return p;
                }
            } catch (e) {}
            return _fetch.apply(this, arguments);
        };
    } catch (e) {}
    refreshAi();
    setInterval(refreshAi, 20000);
    document.addEventListener('visibilitychange', function() { if (document.visibilityState === 'visible') refreshAi(); }, false);

    setInterval(bar, 1200);
    setTimeout(bar, 800);
    window.jennyAssistFindStateV1 = function() { return JSON.parse(JSON.stringify(A)); };
})();
