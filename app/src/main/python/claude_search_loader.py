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
import re          # [FIX-EA-NEW-GOOGLE-KEY-V1]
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


def _bundled_src():
    """[FIX-CS-ORIGINAL-COPY-V1] Текст встроенного ядра. В собранной программе .py хранится только
    в переведённом виде (Chaquopy), сам файл не читается — поэтому сборка (build.yml) кладёт рядом
    текстовую копию claude_search_core.src.txt. Без неё своя копия и «оригинал» недоступны."""
    p = _bundled_path()
    if os.path.isfile(p):
        return p
    t = os.path.join(os.path.dirname(p), "claude_search_core.src.txt")
    return t if os.path.isfile(t) else ""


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
        bundled_src = _bundled_src()
        override = os.path.join(root, "claude_search_core.py")
        # копия встроенной версии рядом — с неё удобно начинать свою правку
        try:
            orig = os.path.join(root, "claude_search_core.original.py")
            if bundled_src and (not os.path.isfile(orig) or _build_of(orig) != _build_of(bundled_src)
                                or os.path.getsize(orig) != os.path.getsize(bundled_src)):
                shutil.copyfile(bundled_src, orig)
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
        # номер сборки встроенного ядра: из текста, а если текста нет — у Python-модуля (иначе -1 пропускал любую копию)
        b_build = _build_of(bundled_src) if bundled_src else -1
        if b_build < 0:
            try:
                b_build = int(getattr(_load_file(bundled, "claude_search_core_probe"), "CORE_BUILD", -1))
            except Exception:
                b_build = -1
        if os.path.isfile(override) and _build_of(override) >= b_build:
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
    m = load_core(False)
    _nano_attach(m)
    return m


# [FIX-NANO-AI-V1] Gemini Nano в телефоне: ядро зовёт NANO["ask"], а здесь это вызов NanoAiV1.java.
_NANO_J = {"cls": None, "ctx": None, "tried": False}


def _nano_java():
    if not _NANO_J["tried"]:
        _NANO_J["tried"] = True
        try:
            from java import jclass
            _NANO_J["ctx"] = jclass("com.chaquo.python.Python").getPlatform().getApplication()
            _NANO_J["cls"] = jclass("com.jenny.player.NanoAiV1")
        except Exception:
            _NANO_J["cls"] = None
    return _NANO_J["cls"]


def nano_status():
    c = _nano_java()
    if c is None:
        return {"status": "unavailable", "error": "это не телефон или в сборке нет Gemini Nano"}
    try:
        return json.loads(str(c.status(_NANO_J["ctx"])))
    except Exception as e:
        return {"status": "unavailable", "error": str(e)[:300]}


def nano_download():
    c = _nano_java()
    if c is None:
        return {"status": "unavailable", "error": "это не телефон или в сборке нет Gemini Nano"}
    try:
        return json.loads(str(c.download(_NANO_J["ctx"])))
    except Exception as e:
        return {"status": "unavailable", "error": str(e)[:300]}


def _nano_ask_java(prompt, timeout_ms):
    c = _nano_java()
    if c is None:
        raise OSError("Gemini Nano недоступен")
    d = json.loads(str(c.ask(_NANO_J["ctx"], prompt, int(timeout_ms))))
    if d.get("status") != "ok":
        raise OSError("Gemini Nano: %s" % (d.get("error") or "не ответил"))
    return d.get("text") or ""


def _nano_attach(m):
    try:
        if hasattr(m, "NANO") and m.NANO.get("ask") is None and _nano_java() is not None:
            m.NANO["ask"] = _nano_ask_java
            m.NANO["status"] = nano_status
    except Exception:
        pass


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
        # [FIX-CS-ACTIVE-RESET-V1] Причина «ядро не запустилось» (проверено на телефоне 19.12.2026): прежний
        # поиск ядер в конце сбрасывает выбранное ядро на первое, если его нет среди файлов libomni*.so, —
        # а наше ядро добавляется в список уже после этого. Любой запрос списка ядер возвращал Classic.
        # Запоминаем выбор до пересчёта и возвращаем его, когда наше ядро снова в списке.
        try:
            was = pl._OMNI_CORES_STATE_V139.get("active_core")
        except Exception:
            was = None
        r = orig_discover(*a, **kw)
        try:
            pl._OMNI_CORE_REGISTRY_V139[CORE_ID] = {
                "id": CORE_ID, "title": "🤖 Claude Search 5.2", "desc": "Python-ядро внутри программы (:%d)" % PORT,
                "custom_path": None, "so_name": "claude_search_core.py", "port": PORT}
            if was == CORE_ID:
                pl._OMNI_CORES_STATE_V139["active_core"] = CORE_ID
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


# [FIX-OR-MANAGEMENT-KEY-V1] Пользователь (19.12.2026) создал на openrouter.ai «ключ управления»
# (Management key) — им можно только создавать/удалять другие ключи, а модель отвечает 403
# «Management key does not have permission for this request». Теперь при сохранении ключ проверяется
# (/api/v1/key → is_management_key); если это ключ управления — плеер сам создаёт им обычный ключ
# (/api/v1/keys) и сохраняет уже его, а ключ управления на телефоне не хранит.
def _or_fix_key_patch(m, patch):
    if not isinstance(patch, dict):
        return patch, ""
    s = m.settings()
    for kname in ("llm_key", "openrouter_key"):
        k = str(patch.get(kname) or "").strip()
        if not k:
            continue
        if kname == "llm_key" and (patch.get("llm_provider") or s.get("llm_provider") or "openrouter") != "openrouter":
            continue
        st, data, _ = m.http_fetch("https://openrouter.ai/api/v1/key", timeout=15, verified_only=True,
                                   headers={"Authorization": "Bearer " + k})
        info = (json.loads(data.decode("utf-8", "ignore") or "{}") or {}).get("data") or {} if st == 200 else {}
        if st in (401, 403):
            return patch, "⚠️ OpenRouter не узнал этот ключ — скопируй его ещё раз целиком."
        if not info.get("is_management_key"):
            return patch, ""
        body = json.dumps({"name": "Поиск в плеере"}).encode("utf-8")
        st2, data2, _ = m.http_fetch("https://openrouter.ai/api/v1/keys", data=body, timeout=20, verified_only=True,
                                     headers={"Authorization": "Bearer " + k, "Content-Type": "application/json"})
        d2 = json.loads(data2.decode("utf-8", "ignore") or "{}") if data2 else {}
        nk = str((d2 or {}).get("key") or "") if st2 in (200, 201) else ""
        if nk.startswith("sk-or-"):
            patch[kname] = nk
            return patch, "🔑 Это был ключ управления — им модель не отвечает. Плеер сам сделал обычный ключ «Поиск в плеере» и сохранил его."
        patch.pop(kname, None)
        return patch, ("⚠️ Это ключ управления (Management key) — им модель не отвечает, а обычный ключ сделать не вышло "
                       "(OpenRouter ответил %s). Создай на openrouter.ai/keys обычный ключ или нажми «🎁 Включить бесплатный ИИ»." % st2)
    return patch, ""


@route('/api/cs/settings', method=['GET', 'POST'])
def api_cs_settings_v1():
    response.content_type = 'application/json; charset=utf-8'
    m = core()
    note = ""
    if request.method == 'POST':
        patch = _json_body()
        try:
            patch, note = _or_fix_key_patch(m, patch)
        except Exception:
            pass
        d = m.update_settings(patch)
    else:
        d = m.public_settings()
    if note:
        d["key_note"] = note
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


# =================================================================================================
# [FIX-EASY-AI-KEY-V1] «🎁 Бесплатный ИИ в пару нажатий» — для тех, кто не знает, что такое ключ.
# Просьба пользователя (19.12.2026): «тетка откроет мой плеер, ей 50 лет… какой ключ» — получение ключа
# должно быть прокликиванием. Два пути:
#   • OpenRouter — по их официальному способу «вход через приложение» (OAuth PKCE): плеер открывает
#     страницу OpenRouter, человек входит и жмёт «Authorize», OpenRouter сам возвращает браузер на
#     http://localhost:8080/api/cs/easy/or_callback?code=…, плеер меняет code на ключ. Копировать нечего.
#     OpenRouter разрешает обратный адрес localhost на любом порту.
#   • Google AI Studio — такого способа у Google нет: человек жмёт «Create API key» и «Copy», а плеер
#     сам находит ключ в буфере обмена, когда человек возвращается (AndroidBridge.readAiKeyFromClipboardV1).
#     В России Google без VPN не работает — тогда проверка покажет «страна не поддерживается».
# После получения ключа плеер сам подбирает бесплатную модель и проверяет, что она отвечает.
# Ключ, как и при ручном вводе, хранится только в закрытой папке программы и не пишется в журналы.
# =================================================================================================
import base64 as _b64_easy
import hashlib as _hl_easy
import secrets as _sec_easy

_EASY = {"stage": "idle", "msg": "", "provider": "", "model": "", "error": "", "kind": "",
         "verifier": "", "state": "", "t": 0}
_EASY_LOCK = threading.Lock()
_EASY_CALLBACK = "http://localhost:8080/api/cs/easy/or_callback"
_EASY_TEST_Q = "еминем"

# какие бесплатные модели пробовать первыми (если есть в списке) — те, что хорошо знают названия фильмов и музыки
_EASY_OR_PREFER = ["google/gemini", "z-ai/glm-5", "google/gemma-4-31b", "google/gemma", "deepseek/deepseek-chat",
                   "meta-llama/llama-3.3-70b", "qwen/qwen3", "nvidia/nemotron-3-ultra", "nvidia/nemotron-3.5-super",
                   "mistralai/mistral-small", "openai/gpt-oss", "moonshotai/kimi", "z-ai/glm"]
# крошечные и «инструментальные» модели плохо знают названия — их в самый конец
_EASY_OR_LAST = ("toolcall", "1.7b", "nano", "lightning", "flint", "~", "-vl")   # -vl: модели для картинок, названия знают хуже
_EASY_GEMINI_PREFER = ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest",
                       "gemini-flash-lite-latest"]


def _easy_set(**kw):
    with _EASY_LOCK:
        _EASY.update(kw)


def _easy_public():
    with _EASY_LOCK:
        return dict((k, v) for k, v in _EASY.items() if k not in ("verifier", "state"))


def _easy_rank(mid, prefer):
    mid = str(mid or "")
    for i, p in enumerate(prefer):
        if mid.startswith(p) or mid == p:
            return i
    return len(prefer)


def _easy_candidates(provider):
    m = core()
    lst = m.llm_models()
    if provider == "openrouter":
        free = [x for x in lst if x.get("free") and str(x.get("id") or "").endswith(":free")]
        free.sort(key=lambda x: (any(w in x["id"] for w in _EASY_OR_LAST), _easy_rank(x["id"], _EASY_OR_PREFER), x["id"]))
        return [x["id"] for x in free]
    ids = [x["id"] for x in lst if not any(w in x["id"] for w in ("pro", "exp", "preview", "thinking", "nano", "gemma"))]
    ids.sort(key=lambda i: (_easy_rank(i, _EASY_GEMINI_PREFER), i))
    rest = [x["id"] for x in lst if x["id"] not in ids and "pro" not in x["id"]]
    return ids + rest


def _easy_classify(err):
    e = str(err or "").lower()
    if "location" in e or "country" in e or "region" in e or "not supported" in e:
        return "region"
    if "data policy" in e or "privacy" in e or "publication" in e:
        return "privacy"
    if "429" in e or "rate" in e or "quota" in e or "exhausted" in e:
        return "busy"
    if "401" in e or "403" in e or "invalid" in e or "api key" in e or "unauthor" in e:
        return "badkey"
    return "other"


def _easy_setup(provider, key):
    """Сохраняет ключ, подбирает бесплатную модель, проверяет её. Работает в отдельном потоке."""
    title = "OpenRouter" if provider == "openrouter" else "Google"
    try:
        m = core()
        _easy_set(stage="testing", provider=provider, msg="🔑 Ключ %s получен. Подбираю бесплатную модель…" % title,
                  error="", kind="", model="")
        m.update_settings({"llm_provider": provider, "llm_key": key})
        try:
            cands = _easy_candidates(provider)
        except Exception as e:
            if provider != "gemini":
                _easy_set(stage="error", kind=_easy_classify(e), error="Список моделей не загрузился: %s" % str(e)[:200])
                return
            # у Google список моделей отвечает без объяснения (просто «400»); пробуем известные модели —
            # сам вопрос модели вернёт понятную причину («страна не поддерживается», «ключ не подошёл»)
            cands = list(_EASY_GEMINI_PREFER[:3])
        if not cands:
            _easy_set(stage="error", kind="other", error="У %s сейчас нет бесплатных моделей." % title)
            return
        first_err, kinds = "", []
        for i, mid in enumerate(cands[:6]):
            _easy_set(msg="🧪 Проверяю модель %s (%d из %d)…" % (mid, i + 1, min(6, len(cands))))
            try:
                r = m.llm_ask(_EASY_TEST_Q, None, model=mid, timeout=25)
                upd = {"llm_model": mid}
                if (m.settings().get("llm_mode") or "off") == "off":
                    upd["llm_mode"] = "auto"
                m.update_settings(upd)
                _easy_set(stage="done", model=mid, kind="",
                          msg="✅ ИИ включён. Модель: %s. Проверка «%s» → %s" % (mid, _EASY_TEST_Q, ", ".join(r.get("queries") or []) or "—"))
                return
            except Exception as e:
                k = _easy_classify(e)
                kinds.append(k)
                first_err = first_err or str(e)[:300]
                if k in ("region", "badkey", "privacy"):
                    break           # другие модели ответят так же — дальше пробовать незачем
        k = kinds[0] if kinds else "other"
        if kinds and all(x == "busy" for x in kinds):
            # ключ рабочий, просто бесплатные модели сейчас перегружены — оставляем первую, она заработает позже
            m.update_settings({"llm_model": cands[0]})
            _easy_set(stage="done", model=cands[0], kind="busy",
                      msg="✅ Ключ получен и сохранён. Бесплатные модели сейчас перегружены — поиск начнёт их звать, как освободятся. Модель: %s" % cands[0])
            return
        _easy_set(stage="error", kind=k, error=first_err)
    except Exception as e:
        _easy_set(stage="error", kind="other", error=str(e)[:300])


@route('/api/cs/easy/status', method='GET')
def api_cs_easy_status_v1():
    response.content_type = 'application/json; charset=utf-8'
    return json.dumps({"status": "ok", "easy": _easy_public()}, ensure_ascii=False)


@route('/api/cs/easy/or_start', method='POST')
def api_cs_easy_or_start_v1():
    response.content_type = 'application/json; charset=utf-8'
    verifier = _sec_easy.token_urlsafe(48)
    challenge = _b64_easy.urlsafe_b64encode(_hl_easy.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    state = _sec_easy.token_urlsafe(16)
    _easy_set(stage="waiting", provider="openrouter", verifier=verifier, state=state, t=time.time(),
              msg="⏳ Жду, пока вы нажмёте «Authorize» на сайте OpenRouter…", error="", kind="", model="")
    q = urllib.parse.urlencode({"callback_url": _EASY_CALLBACK, "code_challenge": challenge,
                                "code_challenge_method": "S256", "state": state,
                                "key_label": "Поиск в плеере", "limit": "1", "expiration": "never"})
    return json.dumps({"status": "ok", "url": "https://openrouter.ai/auth?" + q}, ensure_ascii=False)


_EASY_PAGE = (u"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
              u"<title>Плеер</title></head><body style='margin:0;background:#0d1117;color:#e6edf3;font-family:sans-serif;"
              u"display:flex;min-height:100vh;align-items:center;justify-content:center;text-align:center;padding:20px;box-sizing:border-box;'>"
              u"<div><div style='font-size:64px'>%s</div><h2 style='margin:10px 0'>%s</h2><p style='color:#8b949e;font-size:17px'>%s</p>"
              u"<a href='intent://#Intent;action=android.intent.action.MAIN;category=android.intent.category.LAUNCHER;package=com.jenny.player;end'"
              u" style='display:inline-block;margin-top:18px;padding:16px 28px;border-radius:14px;background:#238636;color:#fff;"
              u"font-size:19px;font-weight:bold;text-decoration:none'>▶ Вернуться в плеер</a></div></body></html>")


@route('/api/cs/easy/or_callback', method='GET')
def api_cs_easy_or_callback_v1():
    response.content_type = 'text/html; charset=utf-8'
    code = request.query.get('code') or ''
    state = request.query.get('state') or ''
    with _EASY_LOCK:
        verifier, want_state, t0 = _EASY["verifier"], _EASY["state"], _EASY["t"]
    if not code:
        _easy_set(stage="error", kind="denied", error="На сайте OpenRouter не нажали «Authorize».")
        return _EASY_PAGE % (u"🤷", u"Ключ не выдан", u"Вернитесь в плеер и попробуйте ещё раз.")
    if not verifier or state != want_state or time.time() - t0 > 1800:
        return _EASY_PAGE % (u"⌛", u"Ссылка устарела", u"Вернитесь в плеер и нажмите «Бесплатный ИИ» ещё раз.")
    _easy_set(verifier="", state="", msg="🔑 Получаю ключ у OpenRouter…")
    try:
        body = json.dumps({"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}).encode("utf-8")
        st, data, _ = core().http_fetch("https://openrouter.ai/api/v1/auth/keys", data=body, timeout=20,
                                        headers={"Content-Type": "application/json"}, verified_only=True)
        d = json.loads(data.decode("utf-8", "ignore") or "{}")
        key = str(d.get("key") or "") if st == 200 and isinstance(d, dict) else ""
        if not key:
            raise OSError("OpenRouter ответил %s" % st)
    except Exception as e:
        _easy_set(stage="error", kind="other", error="Ключ не получен: %s" % str(e)[:200])
        return _EASY_PAGE % (u"⚠️", u"Не получилось", u"Вернитесь в плеер — там написано, что пошло не так.")
    threading.Thread(target=_easy_setup, args=("openrouter", key), name="cs-easy-setup", daemon=True).start()
    return _EASY_PAGE % (u"✅", u"Готово!", u"Ключ получен. Нажмите кнопку ниже — плеер сам доделает остальное.")


@route('/api/cs/easy/gemini', method='POST')
def api_cs_easy_gemini_v1():
    response.content_type = 'application/json; charset=utf-8'
    key = str((_json_body() or {}).get("key") or "").strip()
    # [FIX-EA-NEW-GOOGLE-KEY-V1] 20.12.2026: новый ключ AI Studio — 53 знака и не «AIza…»; он отбрасывался как «не тот».
    # Проверяем только, что это похоже на ключ; подходит ли — скажет сам Google при проверке.
    if key.startswith("sk-or-") or not re.fullmatch(r"[0-9A-Za-z_\-.]{30,120}", key):
        return json.dumps({"status": "error", "error": "Это не похоже на ключ Google — скопируйте его кнопкой «Copy» ещё раз."}, ensure_ascii=False)
    with _EASY_LOCK:
        if _EASY["stage"] == "testing":
            return json.dumps({"status": "ok", "easy": dict((k, v) for k, v in _EASY.items() if k not in ("verifier", "state"))}, ensure_ascii=False)
        _EASY.update(stage="testing", provider="gemini", msg="🔑 Ключ Google найден. Проверяю…", error="", kind="")
    threading.Thread(target=_easy_setup, args=("gemini", key), name="cs-easy-setup", daemon=True).start()
    return json.dumps({"status": "ok", "easy": _easy_public()}, ensure_ascii=False)

@route('/api/cs/easy/retry', method='POST')
def api_cs_easy_retry_v1():
    """Ещё раз подобрать модель с уже сохранённым ключом (например, после галочки в настройках OpenRouter)."""
    response.content_type = 'application/json; charset=utf-8'
    prov = str((_json_body() or {}).get("provider") or "")
    m = core()
    if prov not in m.LLM_PROVIDERS:
        prov = m.llm_provider()
    if prov == "nano":
        return api_cs_easy_nano_v1()
    key = m.secret().get(m.LLM_PROVIDERS[prov]["key"]) or ""
    if not key:
        return json.dumps({"status": "error", "error": "Ключа ещё нет."}, ensure_ascii=False)
    with _EASY_LOCK:
        if _EASY["stage"] == "testing":
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        _EASY.update(stage="testing", provider=prov, msg="🔁 Проверяю ещё раз…", error="", kind="")
    threading.Thread(target=_easy_setup, args=(prov, key), name="cs-easy-setup", daemon=True).start()
    return json.dumps({"status": "ok"}, ensure_ascii=False)


# [FIX-NANO-AI-V1] третий путь помощника: ИИ в самом телефоне. Если телефон его не умеет — честно
# говорим «не судьба» с причиной, а не молчим (просьба пользователя 19.12.2026).
_NANO_REASONS = {
    "unavailable": "Google не разрешает встроенный ИИ на этом телефоне (или служба AICore выключена).",
}


def _easy_nano():
    try:
        m = core()
        _easy_set(stage="testing", provider="nano", msg="📱 Спрашиваю телефон, есть ли в нём ИИ Google…", error="", kind="", model="")
        st = nano_status()
        if st.get("status") == "downloadable":
            nano_download()
            st = {"status": "downloading"}
        t0 = time.time()
        while st.get("status") == "downloading" and time.time() - t0 < 1800:
            mb = int((nano_status().get("bytes") or 0) / 1048576)
            dl = str(st.get("download") or "")
            if dl.startswith("failed"):
                _easy_set(stage="error", kind="nano_no", error="Скачивание не удалось: %s" % dl[7:].strip())
                return
            _easy_set(msg="📥 Телефон скачивает ИИ Google (бесплатно, один раз)… %s" % ("%d МБ" % mb if mb else "начинаю"))
            time.sleep(2)
            st = nano_status()
        if st.get("status") != "available" and str(st.get("download") or "").startswith("failed"):
            _easy_set(stage="error", kind="nano_no", error="Скачивание не удалось: %s" % str(st.get("download"))[7:].strip())
            return
        if st.get("status") != "available":
            _easy_set(stage="error", kind="nano_no",
                      error=(st.get("error") or _NANO_REASONS.get(st.get("status"), "")) + (" [%s]" % st.get("status") if st.get("status") else ""))
            return
        _easy_set(msg="🧪 Проверяю ИИ в телефоне…")
        m.update_settings({"llm_provider": "nano", "llm_model": m.NANO_MODEL})
        try:
            r = m.llm_ask(_EASY_TEST_Q, None, timeout=30)
        except Exception as e:
            _easy_set(stage="error", kind="nano_no", error="ИИ в телефоне есть, но не ответил: %s" % str(e)[:250])
            return
        if (m.settings().get("llm_mode") or "off") == "off":
            m.update_settings({"llm_mode": "auto"})
        _easy_set(stage="done", model=m.NANO_MODEL, kind="",
                  msg="✅ Работает ИИ прямо в телефоне (%s). Проверка «%s» → %s" % (st.get("model") or "Gemini Nano", _EASY_TEST_Q, ", ".join(r.get("queries") or []) or "—"))
    except Exception as e:
        _easy_set(stage="error", kind="nano_no", error=str(e)[:300])


@route('/api/cs/easy/nano', method='POST')
def api_cs_easy_nano_v1():
    response.content_type = 'application/json; charset=utf-8'
    with _EASY_LOCK:
        if _EASY["stage"] == "testing":
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        _EASY.update(stage="testing", provider="nano", msg="📱 Спрашиваю телефон…", error="", kind="")
    threading.Thread(target=_easy_nano, name="cs-easy-nano", daemon=True).start()
    return json.dumps({"status": "ok"}, ensure_ascii=False)


@route('/api/cs/nano/status', method='GET')
def api_cs_nano_status_v1():
    response.content_type = 'application/json; charset=utf-8'
    return json.dumps({"status": "ok", "nano": nano_status()}, ensure_ascii=False)
# === END [FIX-EASY-AI-KEY-V1] ===


# [FIX-ASSIST-FIND-V1] «🔎 Помочь найти» под поиском торрентов: описание словами → одна строка для поиска.
@route('/api/cs/assist', method='POST')
def api_cs_assist_v1():
    response.content_type = 'application/json; charset=utf-8'
    d = _json_body() or {}
    m = core()
    if not hasattr(m, "assist"):
        return json.dumps({"status": "error", "error": "своя копия ядра старая — в ней нет «Помочь найти»; удалите её или обновите"}, ensure_ascii=False)
    try:
        r = m.assist(d.get("text") or "", d.get("rejected") or [])
        return json.dumps({"status": "ok", "answer": r}, ensure_ascii=False)
    except LookupError:
        return json.dumps({"status": "need_setup"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)[:400]}, ensure_ascii=False)
