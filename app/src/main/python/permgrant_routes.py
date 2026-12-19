# [FIX-PERM-SHEET-V1] Автовыдача разрешений стартового гида через Shizuku.
# Просьба пользователя (19.12.2026): все разрешения на одной странице, а над ними — кнопка,
# которая через Shizuku выдаёт всё сразу. Shizuku в приложении уже есть («Ловля блох», exo_shell.py):
# команды выполняются с правами shell (как adb), а такие права умеют включать эти разрешения.
# Проверка «выдано ли» здесь НЕ делается: её делает само приложение (AndroidBridge.has…),
# чтобы зелёная отметка в гиде означала, что Android действительно выдал разрешение.
# Подключается из player.py одной строкой import (как exo_routes / torinfo_routes).
# Python строго 3.11 — без нового синтаксиса.

import json
import threading

from bottle import route, request

import exo_shell

_LOCK = threading.Lock()


def _pkg():
    try:
        from com.chaquo.python import Python  # есть только внутри приложения
        return str(Python.getPlatform().getApplication().getPackageName())
    except Exception:
        return "com.jenny.player"


def _sdk():
    try:
        from android.os import Build  # Chaquopy
        return int(Build.VERSION.SDK_INT)
    except Exception:
        return 34


def _commands(item, pkg, sdk):
    if item == "storage":
        if sdk >= 30:
            return ["appops set --uid %s MANAGE_EXTERNAL_STORAGE allow" % pkg,
                    "appops set %s MANAGE_EXTERNAL_STORAGE allow" % pkg]
        return ["pm grant %s android.permission.READ_EXTERNAL_STORAGE" % pkg,
                "pm grant %s android.permission.WRITE_EXTERNAL_STORAGE" % pkg]
    if item == "notif":
        if sdk >= 33:
            return ["pm grant %s android.permission.POST_NOTIFICATIONS" % pkg]
        return ["cmd notification allow_package %s" % pkg]
    if item == "battery":
        return ["dumpsys deviceidle whitelist +%s" % pkg,
                "cmd appops set %s RUN_ANY_IN_BACKGROUND allow" % pkg]
    if item == "overlay":
        return ["appops set %s SYSTEM_ALERT_WINDOW allow" % pkg]
    if item == "autostart":
        # Xiaomi / POCO / Redmi (MIUI, HyperOS): «Автозапуск» — это служебная отметка с номером 10008.
        # Проверено по adb на POCO F9 Ultra (HyperOS, Android 16): «ignore» → «allow».
        return ["appops set %s 10008 allow" % pkg]
    return []


@route('/api/perm/shizuku_state', method='GET')
def api_perm_shizuku_state_v1():
    return {"status": "ok", "shizuku": exo_shell.state()}


@route('/api/perm/shizuku_request', method='POST')
def api_perm_shizuku_request_v1():
    try:
        exo_shell.request_permission()
    except Exception as e:
        return {"status": "error", "error": str(e), "shizuku": exo_shell.state()}
    return {"status": "ok", "shizuku": exo_shell.state()}


@route('/api/perm/grant_all', method='POST')
def api_perm_grant_all_v1():
    try:
        body = request.json or {}
    except Exception:
        body = {}
    if not body:
        try:
            body = json.loads(request.body.read().decode('utf-8') or '{}')
        except Exception:
            body = {}
    items = body.get("items") or ["storage", "notif", "battery", "overlay", "autostart"]
    if not exo_shell.ready():
        return {"status": "need_shizuku", "shizuku": exo_shell.state()}
    pkg, sdk = _pkg(), _sdk()
    results = {}
    with _LOCK:
        for it in items:
            outs = []
            ok = False
            for cmd in _commands(str(it), pkg, sdk):
                try:
                    outs.append(exo_shell.run_text(cmd + " 2>&1; echo __rc=$?", 15000).strip())
                    ok = ok or outs[-1].endswith("__rc=0")
                except Exception as e:
                    outs.append("ошибка: %s" % e)
            results[str(it)] = {"sent": ok, "out": outs}
    return {"status": "ok", "package": pkg, "sdk": sdk, "results": results}


@route('/api/perm/autostart_state', method='GET')
def api_perm_autostart_state_v1():
    # запасная проверка автозапуска, если само приложение не смогло прочитать отметку (Java вернул "unknown")
    if not exo_shell.ready():
        return {"status": "ok", "state": "unknown"}
    try:
        out = exo_shell.run_text("appops get %s 10008 2>&1" % _pkg(), 8000)
    except Exception as e:
        return {"status": "ok", "state": "unknown", "error": str(e)}
    low = out.lower()
    if ": allow" in low:
        st = "allow"
    elif ": ignore" in low or ": deny" in low:
        st = "deny"
    else:
        st = "unknown"
    return {"status": "ok", "state": st, "raw": out.strip()[:300]}


# [FIX-ADB-PORT-V1] Порт «Отладки по Wi-Fi» — сразу, без перебора (просьба пользователя 19.12.2026).
# Телефон показывает порт только на экране настроек, а Termux список портов не видит. Через Shizuku (права
# shell) виден /proc/net/tcp*: порт отладки — тот, что слушает служба adbd (пользователь 2000) на всех
# адресах. Отдаётся только номер порта; если Shizuku не запущен — честно «нет Shizuku».
@route('/api/dev/adb_port', method='GET')
def api_dev_adb_port_v1():
    if not exo_shell.ready():
        return {"status": "need_shizuku", "ports": []}
    try:
        txt = exo_shell.run_text("cat /proc/net/tcp6 /proc/net/tcp 2>/dev/null", 5000)
    except Exception as e:
        return {"status": "error", "error": str(e)[:200], "ports": []}
    ports = []
    for ln in txt.splitlines():
        f = ln.split()
        if len(f) < 8 or f[3] != "0A" or f[7] != "2000":
            continue
        addr, _, ph = f[1].partition(":")
        if addr.strip("0") not in ("", "FFFF"):      # только «слушает всё» (0.0.0.0 / ::), не 127.0.0.1
            continue
        try:
            p = int(ph, 16)
        except Exception:
            continue
        if p not in ports and p != 5037:
            ports.append(p)
    return {"status": "ok", "ports": ports}
