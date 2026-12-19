# -*- coding: utf-8 -*-
# [FIX-CLAUDE-SEARCH-V1] Загрузчик ядра «🤖 Claude Search 5.2».
#
# Что делает:
#   • держит ядро на 127.0.0.1:18997 (в самой программе, отдельный процесс не нужен) — с теми же адресами,
#     что у прежних ядер (/health, /config, /search, /search_start, /search_poll, /shutdown), поэтому весь
#     прежний код плеера (поиск, переключатель ядер, журнал) работает с ним без изменений;
#   • добавляет ядро в список ядер поиска (выпадающий список в окне торрента);
#   • берёт код ядра из файла на телефоне, если он там есть и не старее встроенного:
#       /storage/emulated/0/JENNY/ClaudeSearch/claude_search_core.py
#     — так ядро правится без пересборки программы (кнопка «🔁 Перезагрузить ядро» или просто по изменению
#     файла: перед каждым поиском проверяется, не поменялся ли он);
#   • маршруты для окна настроек: /api/cs/settings, /api/cs/reload, /api/cs/check_sources,
#     /api/cs/models, /api/cs/llm_test; и /api/omni/explain — «откуда эта раздача» для окна сведений о файле.
# Подключается из player.py одной строкой import. Python строго 3.11.

import importlib.util
import json
import os
import shutil
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bottle import route, request, response

PORT = 18997
CORE_ID = "cs52"
_MOD = {"m": None, "src": "", "mtime": 0, "err": ""}
_LOCK = threading.RLock()
_SRV = {"srv": None, "thread": None}


def _pl():
    return sys.modules.get('player')


def _root():
    pl = _pl()
    try:
        base = pl.get_jenny_hub_root_v242() if pl else "/storage/emulated/0/JENNY"
    except Exception:
        base = "/storage/emulated/0/JENNY"
    return os.path.join(base, "ClaudeSearch")


def _private():
    try:
        from java import jclass
        app = jclass("com.chaquo.python.Python").getPlatform().getApplication()
        return os.path.join(str(app.getFilesDir().getAbsolutePath()), "claude_search")
    except Exception:
        return _root()


def _bundled_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_search_core.py")


def _load_file(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_of(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if ln.startswith("CORE_BUILD"):
                    return int(ln.split("=", 1)[1].split("#")[0].strip())
    except Exception:
        pass
    return -1


def load_core(force=False):
    """Загрузить (или перезагрузить) код ядра: своя копия на телефоне, если она не старее встроенной."""
    with _LOCK:
        root = _root()
        try:
            os.makedirs(root, exist_ok=True)
        except Exception:
            pass
        bundled = _bundled_path()
        override = os.path.join(root, "claude_search_core.py")
        # копия встроенной версии рядом — с неё удобно начинать свою правку
        try:
            orig = os.path.join(root, "claude_search_core.original.py")
            if os.path.isfile(bundled) and (not os.path.isfile(orig) or _build_of(orig) != _build_of(bundled)
                                            or os.path.getsize(orig) != os.path.getsize(bundled)):
                shutil.copyfile(bundled, orig)
            readme = os.path.join(root, "README.txt")
            if not os.path.isfile(readme):
                with open(readme, "w", encoding="utf-8") as f:
                    f.write("Claude Search 5.2 — ядро поиска JennyPlayer.\n\n"
                            "settings.json — настройки (их же меняет окно настроек плеера).\n"
                            "sources.json  — сайты с раздачами: адрес, вкл/выкл. Переехал сайт — поправь адрес.\n"
                            "claude_search_core.original.py — копия встроенного кода ядра.\n"
                            "Чтобы поправить код без пересборки: скопируй её в claude_search_core.py рядом,\n"
                            "поправь и нажми «Перезагрузить ядро» в настройках (или просто начни новый поиск).\n"
                            "Своя копия берётся, только если её CORE_BUILD не меньше встроенного.\n"
                            "Удали claude_search_core.py — вернётся встроенная версия.\n")
        except Exception:
            pass
        path = bundled
        if os.path.isfile(override) and _build_of(override) >= _build_of(bundled):
            path = override
        try:
            mt = os.path.getmtime(path)
        except Exception:
            mt = 0
        if not force and _MOD["m"] is not None and _MOD["src"] == path and _MOD["mtime"] == mt:
            return _MOD["m"]
        old = _MOD["m"]
        try:
            m = _load_file(path, "claude_search_core_live")
            m.set_paths(root, _private())
            if old is not None and hasattr(m, "carry_state"):
                m.carry_state(old)
            _MOD.update(m=m, src=path, mtime=mt, err="")
        except Exception:
            _MOD["err"] = traceback.format_exc()[-1500:]
            if path != bundled and old is None:
                m = _load_file(bundled, "claude_search_core_live")
                m.set_paths(root, _private())
                _MOD.update(m=m, src=bundled, mtime=os.path.getmtime(bundled))
        return _MOD["m"]


def core():
    return load_core(False)


def core_info():
    m = _MOD["m"]
    return {"file": _MOD["src"], "build": getattr(m, "CORE_BUILD", None), "version": getattr(m, "CORE_VERSION", ""),
            "error": _MOD["err"], "override_path": os.path.join(_root(), "claude_search_core.py")}


# ---------------- HTTP-сервер ядра (те же адреса, что у Go-ядер) ----------------
_LIVE = {}


class _H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8", "ignore") or "{}")
        except Exception:
            return {}

    def _route(self, method):
        u = urllib.parse.urlsplit(self.path)
        qs = dict(urllib.parse.parse_qsl(u.query))
        body = self._body() if method == "POST" else {}
        p = u.path
        try:
            if p == "/health":
                m = core()
                return self._send({"status": "ok", "version": getattr(m, "CORE_VERSION", "5.2-cs"),
                                   "core": "Claude Search", "file": _MOD["src"]})
            if p == "/config":
                cfg = dict(body) if isinstance(body, dict) else {}
                return self._send({"status": "ok", "config": core().set_engine_cfg(cfg)})
            if p == "/shutdown":
                return self._send({"status": "ok", "note": "ядро живёт внутри программы — выгружать нечего"})
            if p in ("/search", "/search_start"):
                q = (body.get("query") if isinstance(body, dict) else "") or qs.get("q") or qs.get("query") or ""
                cfg = dict(body) if isinstance(body, dict) else {}
                if not q.strip():
                    return self._send({"status": "error", "error": "пустой запрос"})
                if p == "/search":
                    return self._send(core().search(q, cfg))
                sid = "cs%d" % int(time.time() * 1000)
                _LIVE[sid] = {"status": "ok", "in_progress": True, "groups": [], "results": [], "search_id": sid}

                def _run(sid=sid, q=q, cfg=cfg):
                    try:
                        r = core().search(q, cfg)
                    except Exception as e:
                        r = {"status": "error", "error": str(e)}
                    r["search_id"] = sid
                    r["done"] = True
                    _LIVE[sid] = r
                threading.Thread(target=_run, daemon=True, name="cs-live").start()
                return self._send({"status": "ok", "search_id": sid, "wave": 0})
            if p == "/search_poll":
                sid = qs.get("id") or qs.get("search_id") or (sorted(_LIVE.keys())[-1] if _LIVE else "")
                return self._send(_LIVE.get(sid) or {"status": "error", "error": "search session not found",
                                                     "done": True, "in_progress": False})
            if p == "/explain":
                return self._send({"status": "ok", "explain": core().explain(qs.get("hash") or "")})
            return self._send({"status": "error", "error": "нет такого адреса"}, 404)
        except Exception as e:
            return self._send({"status": "error", "error": str(e)[:300]}, 200)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")


def start_server():
    with _LOCK:
        if _SRV["srv"] is not None:
            return True
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", PORT), _H)
            srv.daemon_threads = True
        except Exception:
            return False
        t = threading.Thread(target=srv.serve_forever, daemon=True, name="claude-search-core")
        t.start()
        _SRV.update(srv=srv, thread=t)
        return True


# ---------------- встраивание в список ядер плеера ----------------
def _install():
    for _ in range(600):
        pl = _pl()
        if pl is not None and hasattr(pl, 'serve_media_v420') and hasattr(pl, '_discover_custom_cores_v139'):
            break
        time.sleep(0.2)
    else:
        return
    pl = _pl()
    try:
        load_core(True)
    except Exception:
        pass
    start_server()

    orig_discover = pl._discover_custom_cores_v139

    def _discover_with_claude_v1(*a, **kw):
        r = orig_discover(*a, **kw)
        try:
            pl._OMNI_CORE_REGISTRY_V139[CORE_ID] = {
                "id": CORE_ID, "title": "🤖 Claude Search 5.2", "desc": "Python-ядро внутри программы (:%d)" % PORT,
                "custom_path": None, "so_name": "claude_search_core.py", "port": PORT}
        except Exception:
            pass
        return r
    pl._discover_custom_cores_v139 = _discover_with_claude_v1

    orig_ensure = pl.ensure_active_omni_core_v139

    def _ensure_with_claude_v1(core_id=None):
        cid = core_id or pl._OMNI_CORES_STATE_V139.get("active_core")
        if cid == CORE_ID:
            start_server()
        return orig_ensure(core_id)
    pl.ensure_active_omni_core_v139 = _ensure_with_claude_v1
    try:
        pl._discover_custom_cores_v139()
    except Exception:
        pass


threading.Thread(target=_install, name="claude-search-install", daemon=True).start()


# ---------------- маршруты окна настроек ----------------
def _json_body():
    try:
        return request.json or {}
    except Exception:
        try:
            return json.loads(request.body.read().decode("utf-8") or "{}")
        except Exception:
            return {}


@route('/api/cs/settings', method=['GET', 'POST'])
def api_cs_settings_v1():
    response.content_type = 'application/json; charset=utf-8'
    m = core()
    if request.method == 'POST':
        d = m.update_settings(_json_body())
    else:
        d = m.public_settings()
    d["loader"] = core_info()
    pl = _pl()
    try:
        d["active"] = (pl._OMNI_CORES_STATE_V139.get("active_core") == CORE_ID)
    except Exception:
        d["active"] = False
    return json.dumps({"status": "ok", "settings": d}, ensure_ascii=False)


@route('/api/cs/reload', method='POST')
def api_cs_reload_v1():
    response.content_type = 'application/json; charset=utf-8'
    load_core(True)
    return json.dumps({"status": "ok" if not _MOD["err"] else "error", "loader": core_info()}, ensure_ascii=False)


@route('/api/cs/check_sources', method='POST')
def api_cs_check_sources_v1():
    response.content_type = 'application/json; charset=utf-8'
    try:
        return json.dumps({"status": "ok", "sources": core().check_sources()}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@route('/api/cs/models', method='GET')
def api_cs_models_v1():
    response.content_type = 'application/json; charset=utf-8'
    try:
        return json.dumps({"status": "ok", "models": core().llm_models()}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


@route('/api/cs/llm_test', method='POST')
def api_cs_llm_test_v1():
    response.content_type = 'application/json; charset=utf-8'
    d = _json_body()
    try:
        r = core().llm_ask(d.get("query") or "тот трек из ведьмака где поёт бард", None, d.get("model") or None)
        return json.dumps({"status": "ok", "answer": r}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)[:300]}, ensure_ascii=False)


@route('/api/omni/explain', method='GET')
def api_omni_explain_v1():
    response.content_type = 'application/json; charset=utf-8'
    try:
        return json.dumps({"status": "ok", "explain": core().explain(request.query.get('hash') or '')}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
