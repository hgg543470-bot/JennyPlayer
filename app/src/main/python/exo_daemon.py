import threading
import time
import subprocess
import collections
import traceback
import exo_config
import exo_shell  # [FIX-YTM-EXO-SHIZUKU] вместо rish из Termux
from exo_core import process_audio_stream, scan_directory, dprint, load_history

is_running = False
logcat_proc = None

def start_daemon():
    global is_running
    if is_running: return
    if not exo_shell.ready():
        dprint("⚠️ Нет доступа Shizuku — разреши JennyPlayer в приложении Shizuku")
        return
    is_running = True
    # [FIX-YTM-EXO-HISTORY] помнить уже сохранённое/пропущенное между запусками приложения
    try:
        exo_config.saved_files |= load_history(exo_config.SAVED_FILE)
        exo_config.ignored_files |= load_history(exo_config.IGNORED_FILE)
    except Exception as e:
        dprint(f"⚠️ История не прочиталась: {e}", write_log=False)
    dprint("🐈 Ловля блох: Демон запущен")
    
    # Запуск читалки логов
    t_log = threading.Thread(target=_logcat_collector, daemon=True)
    t_log.start()
    
    # Запуск обработчика
    t_worker = threading.Thread(target=_daemon_worker, daemon=True)
    t_worker.start()

def stop_daemon():
    global is_running, logcat_proc
    is_running = False
    exo_shell.stop_stream()  # [FIX-YTM-EXO-SHIZUKU]
    if logcat_proc:
        try: logcat_proc.kill()
        except: pass
    dprint("🐈 Ловля блох: Демон остановлен")

def _logcat_collector():
    global logcat_proc
    # [FIX-YTM-EXO-SHIZUKU] logcat читается через Shizuku: Java складывает строки в очередь, здесь их забираем.
    try:
        if not exo_shell.start_stream("logcat -s EXO_KEY_DUMP EXO_NONCE_DUMP"):
            dprint("⚠️ Не удалось запустить logcat через Shizuku")
            return
        while is_running:
            for line in exo_shell.drain_stream():
                exo_config.raw_log_buffer.append(line + "\n")
            if not exo_shell.stream_alive():
                time.sleep(2)
                if is_running:
                    exo_shell.start_stream("logcat -s EXO_KEY_DUMP EXO_NONCE_DUMP")
            time.sleep(0.5)
    except Exception as e:
        dprint(f"⚠️ Ошибка сборщика логов: {e}")

_seen_keys = set()

def _retry_ignored_on_new_keys():
    # [FIX-YTM-EXO-RETRY] Раньше поток, к которому не подошёл ни один ключ, попадал в ignored.txt навсегда —
    # даже если позже трек переслушали и его ключ появился в журнале. Теперь при появлении НОВОГО ключа
    # список «пропущенных» сбрасывается, и каждый такой поток пробуется ещё раз (не подойдёт — снова в список).
    import re
    keys = set(re.findall(r"EXO_KEY_DUMP:\s*(\[[^\]]+\])", "".join(exo_config.raw_log_buffer)))
    new = keys - _seen_keys
    if not new:
        return
    first = not _seen_keys
    _seen_keys.update(keys)
    if exo_config.ignored_files:
        n = len(exo_config.ignored_files)
        exo_config.ignored_files.clear()
        try:
            open(exo_config.IGNORED_FILE, "w", encoding="utf-8").close()
        except Exception:
            pass
        dprint(("🔑 Ключи из журнала получены" if first else "🔑 Новый ключ в журнале") +
               f" — пробую ещё раз пропущенные куски ({n})", write_log=False)

def _daemon_worker():
    while is_running:
        time.sleep(1)
        try:
            _retry_ignored_on_new_keys()
            current_streams = scan_directory(exo_config.YTM_DATA_DIR)
            # [FIX-YTM-EXO-STATUS] список потоков для панели в плейлисте (раньше не заполнялся)
            exo_config.cached_streams_out = {
                sid: {"chunks": [c['filename'] for c in d.get('chunks', [])],
                      "saved": bool(d.get('chunks')) and d['chunks'][0]['filename'] in exo_config.saved_files}
                for sid, d in current_streams.items()}
            for stream_id, data in current_streams.items():
                if not data.get('chunks'): continue
                sample_file = data['chunks'][0]['filename']
                
                if sample_file in exo_config.saved_files or sample_file in exo_config.ignored_files:
                    continue
                
                # Попытка расшифровки
                process_audio_stream(stream_id, data)
        except Exception as e:
            dprint(f"⚠️ Ошибка в воркере: {e}")
            traceback.print_exc()

def get_status():
    return {
        "running": is_running,
        "logs": list(exo_config.daemon_logs) if hasattr(exo_config, 'daemon_logs') else [],
        "streams": exo_config.cached_streams_out if hasattr(exo_config, 'cached_streams_out') else {}
    }
