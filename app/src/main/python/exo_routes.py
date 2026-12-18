# [FIX-YTM-EXO-ROUTES] Адреса /api/exo/* для «Ловли блох».
# Они были в player.py.exo.patch, но та часть правки не применилась (см. player.py.rej),
# поэтому интерфейс стучался в пустоту. Подключается из player.py одной строкой import.
# Демон импортируется лениво: если он не загрузился, статус покажет причину, а не молча упадёт.
import traceback
from bottle import route

import exo_shell

_daemon = None
_daemon_error = ""


def _get_daemon():
    global _daemon, _daemon_error
    if _daemon is None:
        try:
            import exo_daemon
            _daemon = exo_daemon
            _daemon_error = ""
        except Exception:
            _daemon_error = traceback.format_exc(limit=3)
    return _daemon


@route('/api/exo/start', method='POST')
def api_exo_start():
    d = _get_daemon()
    if d is None:
        return {"status": "error", "error": _daemon_error}
    sh = exo_shell.state()
    if not (sh["running"] and sh["permission"]):
        if sh["running"]:
            exo_shell.request_permission()
        return {"status": "need_shizuku", "shizuku": sh}
    try:
        d.start_daemon()
        return {"status": "ok"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@route('/api/exo/stop', method='POST')
def api_exo_stop():
    d = _get_daemon()
    if d is None:
        return {"status": "error", "error": _daemon_error}
    try:
        d.stop_daemon()
        return {"status": "ok"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@route('/api/exo/status', method='GET')
def api_exo_status():
    out = {"running": False, "logs": [], "streams": {}}
    d = _get_daemon()
    if d is None:
        out["error"] = _daemon_error
    else:
        try:
            out.update(d.get_status())
        except Exception as e:
            out["error"] = str(e)
    out["shizuku"] = exo_shell.state()
    return out


@route('/api/exo/shizuku_request', method='POST')
def api_exo_shizuku_request():
    exo_shell.request_permission()
    return {"status": "ok", "shizuku": exo_shell.state()}


# ============================================================================
# [FIX-YTM-EXO-BUILTIN] Встроенный плейлист «Youtube Music» с жёстко заданной папкой <корень>/Music/exo.
# 1) /api/exo/tracks — список треков этой папки (интерфейс сам держит плейлист в согласии с ней);
# 2) папка всегда числится среди «сохранённых» папок плеера — иначе плеер не найдёт файл по имени,
#    если пользователь не добавлял её вручную. load_multi_dirs_v71 перечитывает список из настроек
#    при каждом поиске трека, поэтому дописываем папку ПОСЛЕ каждого чтения (обёртка).
# ============================================================================
import os
import sys
import threading
import time

_EXO_AUDIO_EXT = ('.opus', '.m4a', '.mp3', '.flac', '.ogg', '.webm', '.wav', '.aac', '.xflac')


def _exo_dir():
    try:
        import exo_config
        return exo_config.DIR
    except Exception:
        return ''


@route('/api/exo/tracks', method='GET')
def api_exo_tracks():
    d = _exo_dir()
    items = []
    try:
        for fn in os.listdir(d):
            if fn.lower().endswith(_EXO_AUDIO_EXT) and not fn.startswith(('raw_', 'merged_stream_', 'temp_cover_')):
                fp = os.path.join(d, fn)
                if os.path.isfile(fp) and os.path.getsize(fp) > 0:
                    items.append((os.path.getmtime(fp), fn))
    except Exception:
        pass
    items.sort(reverse=True)
    return {"dir": d, "tracks": [fn for _, fn in items]}


def _install_exo_dir_hook():
    for _ in range(240):  # ждём, пока player.py догрузится (до 2 минут)
        pl = sys.modules.get('player')
        if pl is not None and hasattr(pl, 'load_multi_dirs_v71') and hasattr(pl, 'norm_dir_v71'):
            break
        time.sleep(0.5)
    else:
        return
    orig = pl.load_multi_dirs_v71
    if getattr(orig, '_exo_dir_hook', False):
        return

    def load_multi_dirs_v71_with_exo(*a, **kw):
        r = orig(*a, **kw)
        try:
            d = _exo_dir()
            if d:
                if not os.path.isdir(d):
                    os.makedirs(d, exist_ok=True)
                nd = pl.norm_dir_v71(d)
                if nd not in pl.SAVED_MUSIC_DIRS:
                    pl.SAVED_MUSIC_DIRS.append(nd)
        except Exception:
            pass
        return r

    load_multi_dirs_v71_with_exo._exo_dir_hook = True
    pl.load_multi_dirs_v71 = load_multi_dirs_v71_with_exo


threading.Thread(target=_install_exo_dir_hook, name='exo-dir-hook', daemon=True).start()
