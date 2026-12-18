import threading
import time
import subprocess
import collections
import traceback
import exo_config
from exo_core import process_audio_stream, scan_directory, dprint

is_running = False
logcat_proc = None

def start_daemon():
    global is_running
    if is_running: return
    is_running = True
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
    if logcat_proc:
        try: logcat_proc.kill()
        except: pass
    dprint("🐈 Ловля блох: Демон остановлен")

def _logcat_collector():
    global logcat_proc
    try:
        cmd = "rish -c 'logcat -s EXO_KEY_DUMP EXO_NONCE_DUMP'"
        logcat_proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        for line in iter(logcat_proc.stdout.readline, ''):
            if not is_running: break
            if line:
                exo_config.raw_log_buffer.append(line)
    except Exception as e:
        dprint(f"⚠️ Ошибка сборщика логов: {e}")

def _daemon_worker():
    while is_running:
        time.sleep(1)
        try:
            current_streams = scan_directory(exo_config.YTM_DATA_DIR)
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
