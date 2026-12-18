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
