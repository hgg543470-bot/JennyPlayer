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
