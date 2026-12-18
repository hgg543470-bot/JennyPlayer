# [FIX-YTM-EXO-SHIZUKU] Команды с правами shell для «Ловли блох» через Shizuku.
# Раньше демон жил в Termux и звал `rish -c '...'`. Внутри JennyPlayer rish недоступен,
# поэтому всё идёт через Java-класс com.jenny.player.ShizukuBridge (см. ShizukuBridge.java).
# Python строго 3.11 — без нового синтаксиса.

_bridge = None
_bridge_error = ""


def _get_bridge():
    global _bridge, _bridge_error
    if _bridge is None:
        try:
            from java import jclass  # Chaquopy, есть только внутри приложения
            _bridge = jclass("com.jenny.player.ShizukuBridge")
        except Exception as e:
            _bridge_error = "Java-мост недоступен: %s" % e
            return None
    return _bridge


def state():
    """Словарь для интерфейса: запущен ли Shizuku и есть ли разрешение."""
    b = _get_bridge()
    if b is None:
        return {"bridge": False, "running": False, "permission": False, "error": _bridge_error}
    try:
        running = bool(b.isRunning())
        perm = bool(b.hasPermission()) if running else False
        return {"bridge": True, "running": running, "permission": perm, "error": str(b.getLastError() or "")}
    except Exception as e:
        return {"bridge": True, "running": False, "permission": False, "error": str(e)}


def ready():
    s = state()
    return s["running"] and s["permission"]


def request_permission():
    b = _get_bridge()
    if b is not None:
        b.requestPermission()


def run(cmd, timeout_ms=60000):
    """Выполнить команду как `rish -c cmd`; вернуть bytes. Ошибка → RuntimeError."""
    b = _get_bridge()
    if b is None:
        raise RuntimeError(_bridge_error or "нет Java-моста")
    out = b.run(cmd, int(timeout_ms))
    if out is None:
        raise RuntimeError("Shizuku: " + str(b.getLastError() or "команда не выполнилась"))
    return bytes(out)


def run_text(cmd, timeout_ms=60000):
    return run(cmd, timeout_ms).decode("utf-8", errors="ignore")


def start_stream(cmd):
    b = _get_bridge()
    if b is None:
        return False
    return bool(b.startStream(cmd))


def stream_alive():
    b = _get_bridge()
    return bool(b is not None and b.isStreamAlive())


def drain_stream():
    b = _get_bridge()
    if b is None:
        return []
    return [str(x) for x in b.drainStream()]


def stop_stream():
    b = _get_bridge()
    if b is not None:
        b.stopStream()
