/* ============================================================================
 * ui_ytm_exo.js — Модуль перехвата и расшифровки YTM EXO (Ловля блох)
 * ============================================================================ */

window.exoDaemonState = {
    enabled: false,
    timerInterval: null,
    statusText: "ОЖИДАНИЕ КЛЮЧЕЙ...",
    logs: []
};

// Переключатель "Ловля блох"
window.onToggleFleaCatcher = function(checked) {
    window.exoDaemonState.enabled = checked;
    if (checked) {
        startExoDaemon();
    } else {
        stopExoDaemon();
    }
    // Сохраняем в конфиг, если есть механизм
    if (window.config) window.config.ytmFleaCatcher = checked;
};

// Заглушка для нажатия на плейлист "Youtube Music"
window.checkYtmPlaylistAccess = function() {
    if (!window.exoDaemonState.enabled) {
        // Показываем уведомление, если выключено
        if (window.showToast) {
            window.showToast("включи ловлю блох)) 🐈");
        } else {
            alert("включи ловлю блох)) 🐈");
        }
        return false;
    }
    return true; // Можно открывать
};

function startExoDaemon() {
    console.log("[EXO] Демон запущен");
    // Здесь будет вызов Python-бэкенда для запуска logcat-ридера
    if (typeof jennyPython !== 'undefined' && jennyPython.runPython) {
        jennyPython.runPython(`
import app
if hasattr(app, 'start_logcat_collector'):
    app.start_logcat_collector()
        `);
    }
}

function stopExoDaemon() {
    console.log("[EXO] Демон остановлен");
    // Логика остановки
}

// Восстановление состояния при загрузке
document.addEventListener("DOMContentLoaded", function() {
    const cb = document.getElementById("cfg_ytmFleaCatcher");
    if (cb && window.config && window.config.ytmFleaCatcher) {
        cb.checked = true;
        window.exoDaemonState.enabled = true;
        startExoDaemon();
    }
});

// === ФРОНТЕНД ДЛЯ ПЛЕЙЛИСТА YOUTUBE MUSIC ===

window.renderYtmExoUi = function(container) {
    if (!window.exoDaemonState.enabled) return;
    
    container.innerHTML = `
        <div style="padding:15px; text-align:center; background:linear-gradient(45deg, #2a0845, #6441A5); border-radius:12px; margin:10px;">
            <div style="font-size:24px; font-weight:bold; color:#fff; text-shadow:0 0 10px #ff00ff;">
                🐾 ЛОВЛЯ БЛОХ YTM
            </div>
            <div id="ytm_timer" style="font-size:18px; color:#0f0; margin-top:5px; font-family:monospace;">
                Обновление: --
            </div>
            <div id="ytm_status" style="margin-top:10px; color:#ddd; font-size:14px;">
                Инициализация демона...
            </div>
        </div>
        
        <!-- Сюда будут падать готовые расшифрованные треки, если захотим (пока тут просто дашборд) -->
        <div id="ytm_streams_container" style="padding:10px;"></div>

        <!-- ТЕРМИНАЛ -->
        <div style="margin:10px; background:#000; border:2px solid #333; border-radius:8px; padding:10px; height:250px; overflow-y:auto; font-family:monospace; font-size:11px; color:#0f0;" id="ytm_terminal">
            [SYS] Терминал демона запущен...
        </div>
    `;

    startExoPolling();
};

function startExoPolling() {
    if (window.exoDaemonState.timerInterval) clearInterval(window.exoDaemonState.timerInterval);
    
    window.exoDaemonState.timerInterval = setInterval(() => {
        fetch('/api/exo/status')
            .then(r => r.json())
            .then(data => {
                const term = document.getElementById('ytm_terminal');
                if (term && data.logs) {
                    term.innerHTML = data.logs.join('<br>') + '<br><span style="color:#f0f;">_</span>';
                    term.scrollTop = term.scrollHeight; // Автоскролл вниз
                }
                const status = document.getElementById('ytm_status');
                if (status) {
                    status.innerHTML = data.running ? "🟢 Демон активен" : "🔴 Демон спит";
                }
                const timer = document.getElementById('ytm_timer');
                if (timer) {
                    timer.innerHTML = "Обновление: " + new Date().toLocaleTimeString();
                }
                
                // Отрисовка стримов (чанки)
                const streamsDiv = document.getElementById('ytm_streams_container');
                if (streamsDiv && data.streams) {
                    let html = '';
                    for (let sid in data.streams) {
                        const s = data.streams[sid];
                        // [FIX-YTM-EXO-BACKTICK] Здесь стояли \` и \${ (обратная косая перед кавычкой) — это ошибка записи кода, из-за неё не запускалась вся склейка bundle_2_player (20 модулей интерфейса). Косые убраны.
                        html += `<div style="background:#222; padding:8px; margin-bottom:5px; border-radius:6px; border-left:3px solid ${s.saved ? '#0f0' : '#f0f'};">
                            <span style="color:#aaa; font-size:12px;">ID: ${sid.substring(0,8)}...</span><br>
                            <span style="color:#fff;">Чанки: ${s.chunks ? s.chunks.length : 0} | </span>
                            <span style="color:${s.saved ? '#0f0' : '#fa0'};">${s.saved ? 'РАСШИФРОВАНО' : 'ОЖИДАНИЕ...'}</span>
                        </div>`;
                    }
                    streamsDiv.innerHTML = html;
                }
            })
            .catch(e => console.error("Exo poll error", e));
    }, 2000); // Опрашиваем каждые 2 секунды
}

function startExoDaemon() {
    console.log("[EXO] Запрос на старт демона");
    fetch('/api/exo/start', { method: 'POST' });
}

function stopExoDaemon() {
    console.log("[EXO] Запрос на остановку демона");
    fetch('/api/exo/stop', { method: 'POST' });
    if (window.exoDaemonState.timerInterval) {
        clearInterval(window.exoDaemonState.timerInterval);
    }
}

// === ИНЖЕКЦИЯ В RENDER PLAYLIST ===
document.addEventListener("DOMContentLoaded", function() {
    if (typeof window.renderActivePlaylistTracksV71 === 'function') {
        const origRender = window.renderActivePlaylistTracksV71;
        window.renderActivePlaylistTracksV71 = function(skipSort) {
            if (window.activePlaylistV71 === 'Youtube Music' || window.activePlaylistV71 === 'YouTube Music') {
                if (!window.checkYtmPlaylistAccess()) { window.activePlaylistV71 = 'All'; return origRender.apply(this, arguments); }
                const tl = document.getElementById('trackList');
                if (tl) { window.renderYtmExoUi(tl); return; }
            }
            return origRender.apply(this, arguments);
        };
    }
});

/* ============================================================================
 * [FIX-YTM-EXO-PLAYLIST] Исправления «Ловли блох» (декабрь 2026).
 * Почему код выше не срабатывал:
 *   1) он ждал переменную window.activePlaylistV71 — такой нет. Текущая вкладка лежит в
 *      window.activePlaylistTabV71, а для созданного пользователем плейлиста там внутренний
 *      номер вида 'pl_…'; название берётся из appConfig.customPlaylistsV71. Плейлист
 *      «Youtube Music» обычный, ничего не захардкожено — узнаём его по названию;
 *   2) он искал список #trackList, а в приложении список треков — #unifiedList;
 *   3) состояние хранил в window.config (такого нет) и звал window.showToast (тоже нет);
 *   4) адресов /api/exo/* на сервере не было (часть правки player.py не применилась).
 * Старый код выше не удалён (правило проекта) — он теперь просто ни на что не влияет.
 * Здесь: панель встаёт НАД треками плейлиста (сами треки — расшифрованные файлы из папки
 * Music/exo — остаются видны), переключатель запоминается, доступ идёт через Shizuku.
 * ============================================================================ */
(function () {
    if (window._ytmExoFixInstalled) return;
    window._ytmExoFixInstalled = true;

    var LS_KEY = 'jenny_ytm_flea_catcher_v1';
    var pollTimer = null;
    var lastSavedCount = -1;

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function toast(msg) {
        try {
            var t = document.createElement('div');
            t.textContent = msg;
            t.style.cssText = 'position:fixed;left:50%;bottom:120px;transform:translateX(-50%);z-index:2147483000;' +
                'background:#2a0845;color:#fff;padding:10px 16px;border-radius:10px;border:1px solid #a371f7;' +
                'font-size:14px;max-width:86vw;text-align:center;box-shadow:0 4px 18px rgba(0,0,0,.5);';
            document.body.appendChild(t);
            setTimeout(function () { t.remove(); }, 2600);
        } catch (e) {}
    }

    function isEnabled() {
        try { var v = localStorage.getItem(LS_KEY); if (v !== null) return v === '1'; } catch (e) {}
        return !!(window.appConfig && window.appConfig.ytmFleaCatcher);
    }

    function saveEnabled(on) {
        window.exoDaemonState.enabled = on;
        try { localStorage.setItem(LS_KEY, on ? '1' : '0'); } catch (e) {}
        window.appConfig = window.appConfig || {};
        window.appConfig.ytmFleaCatcher = on;
        try { if (typeof window.saveConfigToDisk === 'function') window.saveConfigToDisk(); } catch (e) {}
    }

    function isYtmTab() {
        var tab = window.activePlaylistTabV71;
        if (!tab) return false;
        var pls = (window.appConfig && window.appConfig.customPlaylistsV71) || [];
        var pl = null;
        for (var i = 0; i < pls.length; i++) if (pls[i] && pls[i].id === tab) { pl = pls[i]; break; }
        var name = pl ? pl.name : tab;
        return /^\s*you\s*tube\s*music\s*$/i.test(String(name || ''));
    }

    function apiPost(path) {
        return fetch(path, { method: 'POST' }).then(function (r) { return r.json(); }).catch(function () { return {}; });
    }

    function startDaemon() {
        return apiPost('/api/exo/start').then(function (d) {
            if (d && d.status === 'need_shizuku') {
                var s = d.shizuku || {};
                toast(!s.running ? '⚠️ Shizuku не запущен — открой Shizuku и запусти его'
                                 : '🐈 Разреши JennyPlayer в окне Shizuku и нажми «Включить» ещё раз');
            } else if (d && d.status === 'error') {
                toast('❌ Демон не запустился: ' + String(d.error || '').split('\n').slice(-2).join(' '));
            }
            refreshPanel();
            return d;
        });
    }

    function stopDaemon() { return apiPost('/api/exo/stop').then(refreshPanel); }

    // Переключатель в настройках (index.html вызывает window.onToggleFleaCatcher)
    window.onToggleFleaCatcher = function (checked) {
        var on = !!checked;
        saveEnabled(on);
        if (on) startDaemon(); else stopDaemon();
        syncCheckbox();
        if (isYtmTab()) renderPanel();
    };

    window.checkYtmPlaylistAccess = function () {
        if (!isEnabled()) { toast('включи ловлю блох)) 🐈'); return false; }
        return true;
    };

    function syncCheckbox() {
        var cb = document.getElementById('cfg_ytmFleaCatcher');
        if (cb) cb.checked = isEnabled();
    }

    function panelEl() { return document.getElementById('ytmExoPanelV1'); }

    function renderPanel() {
        var list = document.getElementById('unifiedList');
        if (!list) return;
        var p = panelEl();
        if (!p) {
            p = document.createElement('div');
            p.id = 'ytmExoPanelV1';
            p.style.cssText = 'margin:8px 6px 12px;padding:12px;border-radius:12px;' +
                'background:linear-gradient(45deg,#2a0845,#6441A5);color:#fff;';
        }
        if (list.firstChild !== p) list.insertBefore(p, list.firstChild);

        if (!isEnabled()) {
            stopPolling();
            p.innerHTML = '<div style="font-weight:bold;font-size:16px;">🐈 Ловля блох выключена</div>' +
                '<div style="margin:6px 0 10px;color:#ddd;font-size:13px;">Демон ловит треки, которые ты слушаешь в YouTube Music (Morphe), ' +
                'расшифровывает их и кладёт в папку Music/exo — они появятся в этом плейлисте.</div>' +
                '<button id="ytmExoEnableBtnV1" style="background:#a371f7;color:#fff;border:none;border-radius:8px;padding:8px 14px;font-weight:bold;">Включить</button>';
            var b = document.getElementById('ytmExoEnableBtnV1');
            if (b) b.onclick = function () { window.onToggleFleaCatcher(true); };
            return;
        }

        if (!document.getElementById('ytm_terminal_v1')) {
            p.innerHTML =
                '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">' +
                '  <div style="font-size:18px;font-weight:bold;text-shadow:0 0 10px #ff00ff;">🐾 ЛОВЛЯ БЛОХ YTM</div>' +
                '  <button id="ytmExoOffBtnV1" style="background:rgba(0,0,0,.35);color:#fff;border:1px solid #a371f7;border-radius:8px;padding:4px 10px;">Выключить</button>' +
                '</div>' +
                '<div id="ytm_status_v1" style="margin-top:6px;font-size:14px;color:#ddd;">Связываюсь с демоном…</div>' +
                '<div id="ytm_shizuku_v1" style="margin-top:4px;font-size:13px;"></div>' +
                '<div id="ytm_streams_v1" style="margin-top:8px;"></div>' +
                '<div id="ytm_terminal_v1" style="margin-top:8px;background:#000;border:2px solid #333;border-radius:8px;padding:8px;' +
                'height:150px;overflow-y:auto;font-family:monospace;font-size:11px;color:#0f0;">[SYS] Терминал демона…</div>';
            var off = document.getElementById('ytmExoOffBtnV1');
            if (off) off.onclick = function () { window.onToggleFleaCatcher(false); };
        }
        startPolling();
    }

    function removePanel() {
        stopPolling();
        var p = panelEl();
        if (p) p.remove();
    }

    function refreshPanel() {
        if (!panelEl() || !isEnabled()) return;
        fetch('/api/exo/status').then(function (r) { return r.json(); }).then(function (d) {
            if (!panelEl()) { stopPolling(); return; }
            var sh = d.shizuku || {};
            var st = document.getElementById('ytm_status_v1');
            if (st) st.innerHTML = (d.running ? '🟢 Демон работает' : '🔴 Демон не запущен') +
                ' · ' + new Date().toLocaleTimeString() +
                (d.error ? '<div style="color:#ffb4b4;font-size:12px;white-space:pre-wrap;">' + esc(d.error) + '</div>' : '');

            var shEl = document.getElementById('ytm_shizuku_v1');
            if (shEl) {
                if (!sh.bridge) shEl.innerHTML = '<span style="color:#ffb4b4;">Shizuku: нет моста в приложении (нужна новая сборка APK)</span>';
                else if (!sh.running) shEl.innerHTML = '<span style="color:#ffb4b4;">Shizuku не запущен — открой приложение Shizuku и запусти</span>';
                else if (!sh.permission) shEl.innerHTML = '<span style="color:#ffd27a;">Shizuku: нет разрешения</span> ' +
                    '<button id="ytmExoAskShizukuV1" style="background:#a371f7;color:#fff;border:none;border-radius:6px;padding:3px 8px;">Разрешить</button>';
                else shEl.innerHTML = '<span style="color:#9fffa8;">Shizuku: доступ есть</span>' +
                    (!d.running ? ' <button id="ytmExoRestartV1" style="background:#a371f7;color:#fff;border:none;border-radius:6px;padding:3px 8px;">Запустить</button>' : '');
                var ask = document.getElementById('ytmExoAskShizukuV1');
                if (ask) ask.onclick = function () { apiPost('/api/exo/shizuku_request').then(function () { toast('Подтверди в окне Shizuku'); }); };
                var rs = document.getElementById('ytmExoRestartV1');
                if (rs) rs.onclick = function () { startDaemon(); };
            }

            var term = document.getElementById('ytm_terminal_v1');
            if (term && d.logs && d.logs.length) {
                var atBottom = term.scrollTop + term.clientHeight >= term.scrollHeight - 8;
                term.innerHTML = d.logs.map(esc).join('<br>');
                if (atBottom) term.scrollTop = term.scrollHeight;
            }

            var sd = document.getElementById('ytm_streams_v1');
            if (sd) {
                var html = '', saved = 0;
                var streams = d.streams || {};
                for (var sid in streams) {
                    var s = streams[sid] || {};
                    if (s.saved) saved++;
                    html += '<div style="background:#222;padding:6px 8px;margin-bottom:4px;border-radius:6px;border-left:3px solid ' + (s.saved ? '#0f0' : '#f0f') + ';font-size:12px;">' +
                        'ID: ' + esc(String(sid).substring(0, 8)) + '… · чанки: ' + (s.chunks ? s.chunks.length : 0) + ' · ' +
                        '<span style="color:' + (s.saved ? '#0f0' : '#fa0') + ';">' + (s.saved ? 'РАСШИФРОВАНО' : 'ОЖИДАНИЕ…') + '</span></div>';
                }
                sd.innerHTML = html;
                if (lastSavedCount >= 0 && saved > lastSavedCount) { toast('✨ Новый трек в плейлисте «Youtube Music»'); if (window.syncYtmExoPlaylistFromFolder) window.syncYtmExoPlaylistFromFolder(); }
                lastSavedCount = saved;
            }
        }).catch(function () {
            var st = document.getElementById('ytm_status_v1');
            if (st) st.textContent = '⚠️ Сервер не ответил на /api/exo/status';
        });
    }

    function startPolling() {
        if (pollTimer) return;
        refreshPanel();
        pollTimer = setInterval(function () {
            if (!panelEl() || !isYtmTab()) { stopPolling(); return; }
            refreshPanel();
        }, 2000);
    }

    function stopPolling() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }

    // Обёртка над текущей (последней) версией отрисовки плейлиста. Её могут переопределить
    // модули, загруженные позже, — поэтому ставим метку и при необходимости оборачиваем заново.
    function wrapRender() {
        var cur = window.renderActivePlaylistTracksV71;
        if (typeof cur !== 'function' || cur._ytmExoWrapped) return;
        var w = function () {
            var r = cur.apply(this, arguments);
            try { if (isYtmTab()) renderPanel(); else removePanel(); } catch (e) {}
            return r;
        };
        w._ytmExoWrapped = true;
        window.renderActivePlaylistTracksV71 = w;
    }

    function boot() {
        wrapRender();
        syncCheckbox();
        if (isEnabled()) setTimeout(startDaemon, 3000);
        if (isYtmTab()) renderPanel();
    }

    document.addEventListener('DOMContentLoaded', function () { setTimeout(boot, 0); });
    window.addEventListener('load', function () { setTimeout(function () { wrapRender(); syncCheckbox(); if (isYtmTab()) renderPanel(); }, 500); });
    // страховка: если кто-то позже заменил функцию отрисовки целиком
    setInterval(wrapRender, 5000);
})();

/* ============================================================================
 * [FIX-YTM-EXO-BUILTIN] Встроенный неудаляемый плейлист «Youtube Music».
 * - Плейлист создаётся сам (id 'pl_ytm_exo'); если у пользователя уже есть свой «Youtube Music»,
 *   он становится встроенным (id сохраняется, чтобы не потерять выбор вкладки и сортировку).
 * - Папка жёстко задана: <корень памяти этого телефона>/Music/exo (корень даёт Android, см. exo_config.py).
 *   Раньше список треков плейлиста заполнялся один раз по кнопке «+Папка» и сам не обновлялся —
 *   новый расшифрованный трек не появлялся, пока папку не добавят заново. Теперь плейлист сверяется
 *   с папкой сам (/api/exo/tracks): треки, которые пользователь добавил вручную из других мест, остаются.
 * - Кнопки «Удалить» и «+Папка» у него заменены надписью с папкой; удалить и скрыть вкладку нельзя.
 * ============================================================================ */
(function () {
    if (window._ytmExoBuiltinInstalled) return;
    window._ytmExoBuiltinInstalled = true;

    var BUILTIN_ID = 'pl_ytm_exo';
    var syncing = false;
    var exoDirLabel = 'Music/exo';

    function isNameYtm(n) { return /^\s*you\s*tube\s*music\s*$/i.test(String(n || '')); }

    function toast(msg) {
        try {
            var t = document.createElement('div');
            t.textContent = msg;
            t.style.cssText = 'position:fixed;left:50%;bottom:120px;transform:translateX(-50%);z-index:2147483000;' +
                'background:#2a0845;color:#fff;padding:10px 16px;border-radius:10px;border:1px solid #a371f7;' +
                'font-size:14px;max-width:86vw;text-align:center;box-shadow:0 4px 18px rgba(0,0,0,.5);';
            document.body.appendChild(t);
            setTimeout(function () { t.remove(); }, 2600);
        } catch (e) {}
    }

    function getBuiltin() {
        var c = window.appConfig;
        if (!c || !Array.isArray(c.customPlaylistsV71)) return null;
        var pls = c.customPlaylistsV71;
        for (var i = 0; i < pls.length; i++) if (pls[i] && pls[i].builtinYtmExo) return pls[i];
        return null;
    }

    // Создать или «узаконить» встроенный плейлист. Возвращает true, если что-то поменялось.
    function ensureBuiltin() {
        var c = window.appConfig;
        if (!c || !Array.isArray(c.customPlaylistsV71)) return false;
        var changed = false;
        var pl = getBuiltin();
        if (!pl) {
            for (var i = 0; i < c.customPlaylistsV71.length; i++) {
                var x = c.customPlaylistsV71[i];
                if (x && (x.id === BUILTIN_ID || isNameYtm(x.name))) { pl = x; break; }
            }
            if (!pl) {
                pl = { id: BUILTIN_ID, name: 'Youtube Music', tracks: [] };
                c.customPlaylistsV71.push(pl);
            }
            pl.builtinYtmExo = true;
            changed = true;
        }
        if (!Array.isArray(pl.tracks)) { pl.tracks = []; changed = true; }
        c.visiblePlaylistTabsV71 = c.visiblePlaylistTabsV71 || {};
        if (c.visiblePlaylistTabsV71[pl.id] !== true) { c.visiblePlaylistTabsV71[pl.id] = true; changed = true; }
        return changed;
    }
    window.ensureYtmExoBuiltinPlaylist = ensureBuiltin;

    function isBuiltinId(id) { var pl = getBuiltin(); return !!(pl && pl.id === id); }

    function saveQuiet() {
        try { if (typeof window.savePlaylistStateQuietlyV71 === 'function') window.savePlaylistStateQuietlyV71(); } catch (e) {}
    }

    function rerenderChips() {
        try { if (typeof window.renderPlaylistStripChipsV71 === 'function') window.renderPlaylistStripChipsV71(); } catch (e) {}
    }

    // Сверка плейлиста с папкой
    function syncFromFolder() {
        if (syncing) return;
        var pl = getBuiltin();
        if (!pl) return;
        syncing = true;
        fetch('/api/exo/tracks').then(function (r) { return r.json(); }).then(function (d) {
            if (!d || !Array.isArray(d.tracks)) return;
            if (d.dir) exoDirLabel = String(d.dir).replace(/^\/storage\/emulated\/\d+\//, '');
            var pl2 = getBuiltin();
            if (!pl2) return;
            var folder = d.tracks;
            var prevFolder = Array.isArray(pl2.exoFolderTracks) ? pl2.exoFolderTracks : [];
            var inFolder = {};
            folder.forEach(function (f) { inFolder[f] = true; });
            var wasFolder = {};
            prevFolder.forEach(function (f) { wasFolder[f] = true; });
            // оставляем ручные треки; убираем те, что были из папки и пропали из неё
            var kept = pl2.tracks.filter(function (t) { return inFolder[t] || !wasFolder[t]; });
            var have = {};
            kept.forEach(function (t) { have[t] = true; });
            var added = folder.filter(function (f) { return !have[f]; });
            var next = added.concat(kept);   // новые — сверху
            var same = next.length === pl2.tracks.length && next.every(function (t, i) { return t === pl2.tracks[i]; });
            pl2.exoFolderTracks = folder.slice();
            if (same) return;
            pl2.tracks = next;
            saveQuiet();
            rerenderChips();
            if (window.activePlaylistTabV71 === pl2.id && typeof window.renderActivePlaylistTracksV71 === 'function') {
                window.renderActivePlaylistTracksV71(true);
            }
        }).catch(function () {}).then(function () { syncing = false; });
    }
    window.syncYtmExoPlaylistFromFolder = syncFromFolder;

    // Удаление встроенного плейлиста запрещено
    function wrapDelete() {
        var cur = window.deleteCustomPlaylistV71;
        if (typeof cur !== 'function' || cur._ytmExoGuard) return;
        var w = function (plId) {
            if (isBuiltinId(plId)) { toast('🐈 «Youtube Music» — встроенный плейлист, его нельзя удалить'); return; }
            return cur.apply(this, arguments);
        };
        w._ytmExoGuard = true;
        window.deleteCustomPlaylistV71 = w;
    }

    // В панели плейлиста: вместо «+Папка» и «Удалить» — надпись с папкой
    function decorateSubBar() {
        var pl = getBuiltin();
        if (!pl || window.activePlaylistTabV71 !== pl.id) return;
        var bar = document.getElementById('jennySubFilterBarActiveV73') || document.querySelector('.jenny-subfilter-bar-v71');
        if (!bar || bar.getAttribute('data-ytm-exo') === '1') return;
        var btns = bar.querySelectorAll('button');
        var box = null;
        for (var i = 0; i < btns.length; i++) {
            var oc = btns[i].getAttribute('onclick') || '';
            if (oc.indexOf('deleteCustomPlaylistV71') >= 0 || oc.indexOf('openImportFolderToPlaylistModalV71') >= 0) {
                box = btns[i].parentElement;
                btns[i].style.display = 'none';
            }
        }
        if (box) {
            var lab = document.createElement('span');
            lab.textContent = '📁 ' + exoDirLabel + ' · встроенный';
            lab.style.cssText = 'font-size:10.5px;color:#a371f7;padding:3px 8px;border:1px solid rgba(163,113,247,.45);border-radius:6px;white-space:nowrap;';
            box.appendChild(lab);
        }
        bar.setAttribute('data-ytm-exo', '1');
    }

    function wrapRenderForBuiltin() {
        var cur = window.renderActivePlaylistTracksV71;
        if (typeof cur !== 'function' || cur._ytmExoBuiltinWrapped) return;
        var w = function () {
            var r = cur.apply(this, arguments);
            try { decorateSubBar(); } catch (e) {}
            return r;
        };
        w._ytmExoBuiltinWrapped = true;
        // сохраняем метку прежней обёртки панели, чтобы она не оборачивала ещё раз
        if (cur._ytmExoWrapped) w._ytmExoWrapped = true;
        window.renderActivePlaylistTracksV71 = w;
    }

    function tick() {
        wrapDelete();
        wrapRenderForBuiltin();
        if (ensureBuiltin()) { saveQuiet(); rerenderChips(); }
        syncFromFolder();
        decorateSubBar();
    }

    document.addEventListener('DOMContentLoaded', function () { setTimeout(tick, 1500); });
    window.addEventListener('load', function () { setTimeout(tick, 2500); });
    // сверка с папкой: чаще, когда открыт сам плейлист
    setInterval(function () {
        var pl = getBuiltin();
        if (pl && window.activePlaylistTabV71 === pl.id) tick();
    }, 3000);
    setInterval(tick, 15000);
})();
