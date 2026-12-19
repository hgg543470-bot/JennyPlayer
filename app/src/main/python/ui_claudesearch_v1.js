/* ================= [FIX-CLAUDE-SEARCH-V1] Настройки ядра «🤖 Claude Search 5.2» =================
 * Просьба пользователя (19.12.2026): новое ядро поиска со всей настройкой функционала, плюс выбор языковой
 * модели OpenRouter (ключ + модель) — «чтобы можно было говорить языковой модели».
 * Блок #jennyClaudeSearchBoxV1 стоит в окне «Настройки» сразу под блоком ядер (#jennyOmniCoreSettingsBoxV139).
 * Всё сохраняет само ядро: /api/cs/settings (claude_search_loader.py → claude_search_core.py), файлы —
 * /storage/emulated/0/JENNY/ClaudeSearch/settings.json и sources.json; ключ — в закрытой папке программы.
 * Модуль — в конце JENNY_BUNDLE_PLAYER (player.py). */
;(function() {
    if (window._jennyClaudeSearchUiV1) return;
    window._jennyClaudeSearchUiV1 = true;

    var BOX_ID = 'jennyClaudeSearchBoxV1';
    var S = null, models = null, modelsErr = '', srcHealth = null, busy = {}, saveTimer = null, pending = {};

    function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function toast(t) { try { if (window.showToast) window.showToast(t); } catch (e) {} }
    function vib(ms) { try { navigator.vibrate(ms); } catch (e) {} }
    function api(path, body) {
        return fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
            .then(function(r) { return r.json(); });
    }

    var BTN = 'padding:5px 9px;border-radius:8px;font-size:11px;font-weight:800;cursor:pointer;';
    function chip(on, label, act, col) {
        col = col || '#58a6ff';
        return '<button type="button" data-cs-act="' + act + '" style="' + BTN + 'border:1px solid ' + (on ? col : '#30363d') + ';background:' + (on ? 'rgba(88,166,255,0.14)' : '#11161f') + ';color:' + (on ? col : '#6e7681') + ';">' + (on ? '✅ ' : '▫️ ') + label + '</button>';
    }
    function grp(title, inner) {
        return '<div style="display:flex;flex-direction:column;gap:5px;"><span style="font-size:10px;color:#8b949e;font-weight:bold;text-transform:uppercase;letter-spacing:0.5px;">' + title + '</span><div style="display:flex;flex-wrap:wrap;gap:5px;align-items:center;">' + inner + '</div></div>';
    }
    var SEL = 'background-color:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:8px;padding:6px 8px;font-size:12px;';

    function healthDot(h) {
        if (!h || h.state === 'unknown') return '';
        return ({ ok: ' 🟢', broken: ' 🔴', down: ' 🟠' })[h.state] || '';
    }

    function html() {
        if (!S) return '<b style="font-size:11.5px;color:#d2a8ff;">🤖 Claude Search 5.2</b><div style="font-size:11px;color:#8b949e;">⏳ загружаю настройки ядра…</div>';
        var srcs = (S.sources || []).map(function(x) {
            var h = srcHealth ? (srcHealth[x.id] || x.health) : x.health;
            return chip(x.on, esc(x.title) + healthDot(h), 'src:' + x.id, '#3fb950');
        }).join('');
        var forgive = '<select id="csForgiveV1" aria-label="🤖 Сколько прощать" style="' + SEL + '">' +
            [['strict', '🎯 Строго — все слова'], ['normal', '⚖️ Обычно — 2 из 3 слов'], ['lenient', '🤗 Много прощать — половина слов']].map(function(o) {
                return '<option value="' + o[0] + '"' + (S.forgive === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
            }).join('') + '</select>';
        var mode = '<select id="csLlmModeV1" aria-label="🤖 Когда звать модель" style="' + SEL + '">' +
            [['off', '🚫 Не звать'], ['fallback', '🆘 Только если мало нашлось'], ['auto', '🧠 Описания словами и когда мало'], ['always', '⚡ Всегда']].map(function(o) {
                return '<option value="' + o[0] + '"' + (S.llm_mode === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
            }).join('') + '</select>';
        var mlist = models || [];
        var filt = (document.getElementById('csModelFilterV1') || {}).value || '';
        var fl = filt.toLowerCase();
        var shown = mlist.filter(function(m) { return !fl || (m.id + ' ' + m.name).toLowerCase().indexOf(fl) >= 0; }).slice(0, 200);
        if (S.llm_model && !shown.some(function(m) { return m.id === S.llm_model; })) shown.unshift({ id: S.llm_model, name: S.llm_model, in: null });
        var modelSel = '<select id="csModelV1" aria-label="🤖 Модель OpenRouter" style="' + SEL + 'max-width:100%;flex:1;min-width:0;">' +
            '<option value="">— выбери модель —</option>' +
            shown.map(function(m) {
                var price = (m.in === null || m.in === undefined) ? '' : (m.free ? ' · бесплатно' : ' · $' + m.in + ' / $' + m.out + ' за 1 млн');
                return '<option value="' + esc(m.id) + '"' + (S.llm_model === m.id ? ' selected' : '') + '>' + esc(m.name) + price + '</option>';
            }).join('') + '</select>';
        var prov = S.llm_provider || 'openrouter';
        var provSel = '<select id="csProviderV1" aria-label="🤖 Сервис языковой модели" style="' + SEL + 'flex:1;min-width:0;">' +
            [['openrouter', '🌐 OpenRouter — сотни моделей, есть бесплатные (:free)'], ['gemini', '✨ Google AI Studio (Gemini) — бесплатный ключ'], ['nano', '📱 Gemini Nano — в телефоне, без ключа (не на всех телефонах)']].map(function(o) {
                return '<option value="' + o[0] + '"' + (prov === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
            }).join('') + '</select>';
        var keyHint = prov === 'gemini' ? 'ключ Google AI Studio (AIza…) — бесплатно на aistudio.google.com' : 'ключ OpenRouter (sk-or-…) — на openrouter.ai';
        var L = S.loader || {};
        var isOverride = L.file && L.override_path && L.file === L.override_path;
        return '<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">' +
                '<b style="font-size:11.5px;color:#d2a8ff;">🤖 Claude Search 5.2 — настройки ядра</b>' +
                (S.active ? '<span style="font-size:10px;color:#3fb950;font-weight:800;">● сейчас ищет это ядро</span>'
                          : '<button type="button" data-cs-act="activate" style="' + BTN + 'border:1px solid #d2a8ff;background:rgba(163,113,247,0.16);color:#d2a8ff;">Сделать ядром поиска</button>') +
            '</div>' +
            grp('Сколько прощать', forgive) +
            grp('Сайты с раздачами <span style="text-transform:none;font-weight:normal;">(🟢 честный · 🔴 сломан · 🟠 не отвечает)</span>', srcs +
                '<button type="button" data-cs-act="check" style="' + BTN + 'border:1px solid #e3b341;background:#161b22;color:#e3b341;">' + (busy.check ? '⏳ Проверяю…' : '🩺 Проверить сайты') + '</button>') +
            grp('Подсказчики', chip(S.use_layout, '⌨️ Раскладка', 'flag:use_layout') + chip(S.use_translit, '🔤 Перевод букв', 'flag:use_translit') +
                chip(S.use_typos, '✏️ Опечатки', 'flag:use_typos') + chip(S.use_music_catalogs, '🎵 Каталоги музыки', 'flag:use_music_catalogs') +
                chip(S.use_anime_catalogs, '🌸 Каталоги аниме', 'flag:use_anime_catalogs') + chip(S.use_wikipedia, '📖 Википедия', 'flag:use_wikipedia')) +
            grp('Языковая модель — по желанию',
                '<div style="display:flex;gap:5px;width:100%;">' + provSel + '</div>' +
                '<input id="csKeyV1" type="password" autocomplete="off" placeholder="' + (S.llm_key_set ? '🔑 ключ сохранён — вставь новый, чтобы заменить' : esc(keyHint)) + '" style="' + SEL + 'flex:1;min-width:0;width:100%;">' +
                '<div style="display:flex;gap:5px;width:100%;"><input id="csModelFilterV1" type="text" value="' + esc(filt) + '" placeholder="🔍 найти модель (например ' + (prov === 'gemini' ? 'flash' : 'free, claude, gemini') + ')" style="' + SEL + 'flex:1;min-width:0;">' +
                '<button type="button" data-cs-act="models" style="' + BTN + 'border:1px solid #58a6ff;background:#161b22;color:#58a6ff;">' + (busy.models ? '⏳' : (models ? '🔄' : '📥 Список')) + '</button></div>' +
                '<div style="display:flex;gap:5px;width:100%;">' + modelSel + '</div>' +
                (modelsErr ? '<div style="font-size:10.5px;color:#ff7b72;width:100%;">' + esc(modelsErr) + '</div>' : '') +
                '<div style="display:flex;gap:5px;width:100%;align-items:center;">' + mode +
                '<button type="button" data-cs-act="llmtest" style="' + BTN + 'border:1px solid #d2a8ff;background:#161b22;color:#d2a8ff;">' + (busy.llm ? '⏳' : '🧪 Проверить') + '</button>' +
                (S.llm_key_set ? '<button type="button" data-cs-act="delkey" style="' + BTN + 'border:1px solid #f85149;background:#161b22;color:#ff7b72;">🗑 ключ</button>' : '') + '</div>' +
                '<div id="csLlmAnsV1" style="font-size:11px;color:#c9d1d9;width:100%;white-space:pre-wrap;word-break:break-word;"></div>') +
            grp('Скрипт ядра — без пересборки',
                '<button type="button" data-cs-act="reload" style="' + BTN + 'border:1px solid #3fb950;background:#161b22;color:#3fb950;">' + (busy.reload ? '⏳' : '🔁 Перезагрузить ядро') + '</button>' +
                '<div style="font-size:10.5px;color:#8b949e;line-height:1.4;width:100%;word-break:break-all;">' +
                    'Сейчас работает: ' + (isOverride ? '<b style="color:#e3b341;">своя копия</b>' : 'встроенная версия') + ' · сборка ' + esc(L.build) + '<br>' +
                    'Своя копия кода: ' + esc(L.override_path || '') + '<br>' +
                    'Настройки: ' + esc((S.paths || {}).settings || '') + '<br>Сайты: ' + esc((S.paths || {}).sources || '') +
                    (L.error ? '<br><span style="color:#ff7b72;">⚠️ Своя копия не загрузилась: ' + esc(String(L.error).split('\n').slice(-2).join(' ')) + '</span>' : '') +
                '</div>');
    }

    function box() {
        var b = document.getElementById(BOX_ID);
        if (b && b.isConnected) return b;
        var anchor = document.getElementById('jennyOmniCoreSettingsBoxV139');
        if (!anchor || !anchor.parentNode) return null;
        b = document.createElement('div');
        b.id = BOX_ID;
        b.style.cssText = 'display:flex;flex-direction:column;gap:8px;margin:10px 0;padding:10px 11px;background:linear-gradient(135deg,#120d1f,#111824);border:1.5px solid #a371f7;border-radius:12px;';
        anchor.parentNode.insertBefore(b, anchor.nextSibling);
        paint(b);
        load();
        return b;
    }
    function paint(b) {
        b = b || document.getElementById(BOX_ID);
        if (!b) return;
        var keep = document.activeElement && b.contains(document.activeElement) ? document.activeElement.id : '';
        var keyVal = (document.getElementById('csKeyV1') || {}).value || '';
        var ans = (document.getElementById('csLlmAnsV1') || {}).innerHTML || '';
        b.innerHTML = html();
        var k = document.getElementById('csKeyV1'); if (k && keyVal) k.value = keyVal;
        var a = document.getElementById('csLlmAnsV1'); if (a) a.innerHTML = ans;
        if (keep) { var el = document.getElementById(keep); if (el) { el.focus(); try { var v = el.value; el.value = ''; el.value = v; } catch (e) {} } }
    }
    function load() {
        return api('/api/cs/settings').then(function(d) { if (d && d.settings) { S = d.settings; paint(); } }).catch(function() {});
    }
    function save(patch) {
        Object.keys(patch).forEach(function(k) {
            if (k === 'sources' && pending.sources) { Object.assign(pending.sources, patch.sources); }
            else pending[k] = patch[k];
        });
        if (saveTimer) clearTimeout(saveTimer);
        saveTimer = setTimeout(function() {
            var p = pending; pending = {}; saveTimer = null;
            api('/api/cs/settings', p).then(function(d) {
                if (d && d.settings) { var keepMods = S && S.active; S = d.settings; if (S.active === undefined) S.active = keepMods; paint();  if (d.settings.key_note) toast(d.settings.key_note); /* [FIX-OR-MANAGEMENT-KEY-V1] */ }
            }).catch(function() { toast('⚠️ Настройка ядра не сохранилась — попробуй ещё раз'); });
        }, 300);
    }

    document.addEventListener('click', function(ev) {
        var t = ev.target && ev.target.closest && ev.target.closest('#' + BOX_ID + ' [data-cs-act]');
        if (!t || !S) return;
        ev.preventDefault();
        vib(15);
        var act = t.getAttribute('data-cs-act');
        if (act.indexOf('flag:') === 0) {
            var k = act.slice(5); S[k] = !S[k]; paint(); var p = {}; p[k] = S[k]; save(p); return;
        }
        if (act.indexOf('src:') === 0) {
            var id = act.slice(4), src = (S.sources || []).find(function(x) { return x.id === id; });
            if (src) { src.on = !src.on; paint(); var sp = {}; sp[id] = src.on; save({ sources: sp }); }
            return;
        }
        if (act === 'activate') {
            // [FIX-CS-ACTIVATE-RACE-V1] Было: switch_core на сервере, а затем syncOmniCoreBackendV139(null) — она брала
            // ядро из памяти окна (прежнее, например 3.6) и отправляла его обратно: в настройках зелёная точка,
            // а в торренте стоит 3.6 (пользователь, 19.12.2026). Теперь — один путь, как у выпадающего списка ядер.
            var done = function() { S.active = true; paint(); toast('🤖 Теперь ищет Claude Search 5.2'); };
            if (window.syncOmniCoreBackendV139) Promise.resolve(window.syncOmniCoreBackendV139('cs52', false)).then(done, done);
            else api('/api/omni/switch_core', { core_id: 'cs52' }).then(done);
            return;
        }
        if (act === 'check') {
            busy.check = true; paint();
            api('/api/cs/check_sources', {}).then(function(d) {
                busy.check = false; srcHealth = {};
                (d.sources || []).forEach(function(x) { srcHealth[x.id] = x.health; });
                paint();
                var bad = (d.sources || []).filter(function(x) { return x.health && x.health.state !== 'ok'; });
                toast(bad.length ? '🩺 Не в порядке: ' + bad.map(function(x) { return x.title + ' — ' + (x.health.state === 'broken' ? 'присылает не то' : 'не отвечает'); }).join('; ')
                                 : '🩺 Все сайты отвечают честно');
            }).catch(function() { busy.check = false; paint(); });
            return;
        }
        if (act === 'models') {
            busy.models = true; modelsErr = ''; paint();
            api('/api/cs/models').then(function(d) {
                busy.models = false;
                if (d.status === 'ok') models = d.models || []; else modelsErr = '⚠️ Список моделей не загрузился: ' + (d.error || '');
                paint();
            }).catch(function(e) { busy.models = false; modelsErr = '⚠️ ' + e; paint(); });
            return;
        }
        if (act === 'llmtest') {
            busy.llm = true; paint();
            var ansEl = document.getElementById('csLlmAnsV1'); if (ansEl) ansEl.textContent = '';
            api('/api/cs/llm_test', { query: 'тот трек из ведьмака где поёт бард' }).then(function(d) {
                busy.llm = false; paint();
                var a = document.getElementById('csLlmAnsV1');
                if (!a) return;
                if (d.status === 'ok') a.innerHTML = '🧪 «тот трек из ведьмака где поёт бард» → <b>' + esc((d.answer.queries || []).join(' · ') || '—') + '</b><br>' + esc(d.answer.explain || '');
                else a.innerHTML = '<span style="color:#ff7b72;">⚠️ ' + esc(d.error) + '</span>';
            }).catch(function(e) { busy.llm = false; paint(); });
            return;
        }
        if (act === 'delkey') { save({ llm_key: '' }); S.llm_key_set = false; toast('🗑 Ключ удалён с телефона'); return; }
        if (act === 'reload') {
            busy.reload = true; paint();
            api('/api/cs/reload', {}).then(function(d) {
                busy.reload = false;
                if (S) S.loader = d.loader;
                paint();
                toast(d.status === 'ok' ? '🔁 Ядро перезагружено (сборка ' + (d.loader && d.loader.build) + ')' : '⚠️ Своя копия с ошибкой — работает встроенная версия');
            }).catch(function() { busy.reload = false; paint(); });
        }
    }, false);

    document.addEventListener('change', function(ev) {
        var t = ev.target;
        if (!t || !t.closest || !t.closest('#' + BOX_ID) || !S) return;
        if (t.id === 'csForgiveV1') { S.forgive = t.value; save({ forgive: t.value }); }
        else if (t.id === 'csLlmModeV1') { S.llm_mode = t.value; save({ llm_mode: t.value }); }
        else if (t.id === 'csProviderV1') { S.llm_provider = t.value; S.llm_model = ''; models = null; modelsErr = ''; save({ llm_provider: t.value }); }
        else if (t.id === 'csModelV1') { S.llm_model = t.value; save({ llm_model: t.value }); toast('🤖 Модель: ' + (t.value || 'не выбрана')); }
        else if (t.id === 'csKeyV1') {
            var k = String(t.value || '').trim();
            if (k) { save({ llm_key: k, llm_provider: S.llm_provider || 'openrouter' }); t.value = ''; S.llm_key_set = true; toast('🔑 Ключ сохранён на телефоне'); if (!models) { var b = document.querySelector('#' + BOX_ID + ' [data-cs-act="models"]'); if (b) b.click(); } }
        }
    }, false);
    var filtTimer = null;
    document.addEventListener('input', function(ev) {
        if (ev.target && ev.target.id === 'csModelFilterV1') {
            if (filtTimer) clearTimeout(filtTimer);
            filtTimer = setTimeout(function() { paint(); }, 250);
        }
    }, false);

    // [FIX-CS-STALE-UI-V1] Блок брал настройки один раз — потом показывал старое: «ядро не включено», хотя в
    // торренте уже выбрано, и прежнюю модель (пользователь, 19.12.2026). Теперь — заново при каждом показе.
    var wasShown = false;
    setInterval(function() {
        var b = document.getElementById(BOX_ID);
        if (!b || !b.isConnected) { box(); wasShown = false; return; }
        var shown = !!(b.offsetParent || b.getClientRects().length);
        if (shown && !wasShown && !(document.activeElement && b.contains(document.activeElement))) load();
        wasShown = shown;
    }, 1500);
    setTimeout(box, 900);
    window.jennyClaudeSearchUiStateV1 = function() { return { settings: S, models: models ? models.length : 0 }; };
})();
