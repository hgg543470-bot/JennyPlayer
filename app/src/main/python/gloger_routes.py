# [FIX-GLOGER-RADIO-V1] Модуль мини-плеера Глогер Радио (https://glogerradio.com/)
#
# Маршруты:
#   GET  /api/gloger/catalog          — загрузка, кэширование и фильтрация выпусков с glogerradio.com
#   GET  /api/gloger/stream           — прокси аудио с поддержкой Range (перемотка + обход CORS/nodownload)
#   POST /api/gloger/probe            — проверка произвольного URL: живой поток (is_live=True) или готовый файл
#   POST /api/gloger/download         — скачивание готового MP3 в библиотеку плеера (с прогрессом)
#   GET  /api/gloger/download_status  — статус текущего скачивания
#   POST /api/gloger/download_cancel  — отмена скачивания
#   POST /api/gloger/record_start     — запись живого потока в MP3
#   GET  /api/gloger/record_status    — статус записи эфира
#   POST /api/gloger/record_stop      — остановка и сохранение записи эфира
#   POST /api/gloger/stop_all         — аварийная остановка записи/закачки (рубильник модулей)

import datetime
import gzip
import html as html_lib
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

from bottle import route, request, response

GLOGER_BASE_URL = "https://glogerradio.com/"
GLOGER_UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)
CATALOG_TTL_SEC = 600

_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE = {
    "url": "",
    "fetched_at": 0.0,
    "items": [],
}

_DL_LOCK = threading.Lock()
_DL_STATE = {
    "active": False,
    "cancel": False,
    "title": "",
    "filename": "",
    "downloaded": 0,
    "total": 0,
    "percent": 0,
    "status": "idle",
    "error": "",
}

_REC_LOCK = threading.Lock()
_REC_STATE = {
    "active": False,
    "stop_flag": False,
    "started_at": 0.0,
    "bytes_written": 0,
    "filename": "",
    "out_path": "",
    "title": "",
    "error": "",
}

_ROW_OPEN_RE = re.compile(
    r"<div class='[^']*mp3row[^']*'"
    r"[^>]*data-rowid='(\d+)'"
    r"[^>]*data-podcast-id='(\d+)'"
    r"[^>]*data-mp3='([^']+)'"
    r"[^>]*data-preview='(\d+)'"
    r"(?:[^>]*data-yt='([^']*)')?"
    r"[^>]*data-important='(\d+)'[^>]*>",
    re.S,
)
_TITLE_RE = re.compile(r'data-clean-title="([^"]*)"', re.S)
_DUR_RE = re.compile(r"translate-middle-y pe-3'>([^<]+)</span>")
_DATE_RE = re.compile(r"fst-italic'>([^<]+)</div>")


def _pl():
    return sys.modules.get("player")


def _music_dir():
    pl = _pl()
    if pl is not None:
        mdir = getattr(pl, "MUSIC_DIR", None)
        dflt = getattr(pl, "DEFAULT_MUSIC_DIR", None)
        if mdir and "jennyvideo" not in str(mdir).lower():
            os.makedirs(mdir, exist_ok=True)
            return mdir
        if dflt:
            os.makedirs(dflt, exist_ok=True)
            return dflt
    fallback = "/storage/emulated/0/Music" if os.path.isdir("/storage/emulated/0") else tempfile.gettempdir()
    os.makedirs(fallback, exist_ok=True)
    return fallback


def _cache_file_path():
    pl = _pl()
    base = getattr(pl, "BASE_DIR", None) if pl else None
    if base and os.path.isdir(base):
        p = os.path.join(base, "gloger_catalog_cache_v1.json")
        try:
            with open(p, "a", encoding="utf-8"):
                pass
            return p
        except Exception:
            pass
    return os.path.join(tempfile.gettempdir(), "gloger_catalog_cache_v1.json")


def _register_saved_file(filename, title, subtitle, out_path):
    pl = _pl()
    if not pl:
        return
    try:
        sz_mb = round(os.path.getsize(out_path) / (1024.0 * 1024.0), 2) if os.path.isfile(out_path) else 0.0
    except Exception:
        sz_mb = 0.0
    rec_fn = getattr(pl, "record_jenny_hub_item_v242", None)
    if callable(rec_fn):
        try:
            rec_fn("gloger", filename, title=title, subtitle=subtitle, size_mb=sz_mb)
        except Exception:
            pass
    inv_fn = getattr(pl, "_invalidate_fs_caches_v237", None)
    if callable(inv_fn):
        try:
            inv_fn()
        except Exception:
            pass


def _safe_filename(name, default_prefix="Gloger"):
    clean = re.sub(r'[\\/*?:"<>|\r\n]+', "_", str(name or "")).strip(" .")
    clean = re.sub(r"\s+", " ", clean)
    if not clean:
        clean = f"{default_prefix}_{int(time.time())}"
    return clean[:120]


def _read_json_body():
    try:
        raw = request.body.read()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return {}


def _parse_gloger_html(raw_html):
    matches = list(_ROW_OPEN_RE.finditer(raw_html))
    items = []
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else min(len(raw_html), start + 3000)
        body = raw_html[start : min(end, start + 3000)]
        tm = _TITLE_RE.search(body)
        dm = _DUR_RE.search(body)
        dtm = _DATE_RE.search(body)
        pid = m.group(2)
        title = (
            html_lib.unescape(tm.group(1)).strip().replace("\r", "").replace("\n", " ")
            if tm
            else f"Выпуск #{pid}"
        )
        dur = dm.group(1).strip() if dm else ""
        dt = html_lib.unescape(dtm.group(1)).replace("\xa0", " ").strip() if dtm else ""
        dt = re.sub(r"\s+", " ", dt)
        date_only = dt.split(" ")[0] if dt else ""
        items.append(
            {
                "rowid": int(m.group(1)),
                "id": pid,
                "mp3": m.group(3),
                "preview": m.group(4) == "1",
                "yt": m.group(5) or "",
                "important": m.group(6) == "1",
                "title": title,
                "duration": dur,
                "date": dt,
                "date_only": date_only,
                "is_live": False,
            }
        )
    return items


def _fetch_gloger_catalog(source_url=GLOGER_BASE_URL, force_refresh=False):
    url = (source_url or GLOGER_BASE_URL).strip()
    if not url.startswith(("http://", "https://")):
        url = GLOGER_BASE_URL

    now = time.time()
    with _CATALOG_LOCK:
        if (
            not force_refresh
            and _CATALOG_CACHE["url"] == url
            and _CATALOG_CACHE["items"]
            and (now - _CATALOG_CACHE["fetched_at"]) < CATALOG_TTL_SEC
        ):
            return _CATALOG_CACHE["items"], _CATALOG_CACHE["fetched_at"], False

    cache_path = _cache_file_path()
    if not force_refresh and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as cf:
                disk = json.load(cf)
            if (
                disk.get("url") == url
                and isinstance(disk.get("items"), list)
                and disk["items"]
                and (now - float(disk.get("fetched_at") or 0)) < CATALOG_TTL_SEC
            ):
                with _CATALOG_LOCK:
                    _CATALOG_CACHE["url"] = url
                    _CATALOG_CACHE["fetched_at"] = float(disk["fetched_at"])
                    _CATALOG_CACHE["items"] = disk["items"]
                return disk["items"], float(disk["fetched_at"]), False
        except Exception:
            pass

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": GLOGER_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=25.0) as resp:
        raw_bytes = resp.read(20 * 1024 * 1024)
        if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw_bytes = gzip.decompress(raw_bytes)
        raw_html = raw_bytes.decode("utf-8", errors="replace")

    items = _parse_gloger_html(raw_html)
    fetched_at = time.time()

    with _CATALOG_LOCK:
        _CATALOG_CACHE["url"] = url
        _CATALOG_CACHE["fetched_at"] = fetched_at
        _CATALOG_CACHE["items"] = items

    try:
        with open(cache_path, "w", encoding="utf-8") as cf:
            json.dump({"url": url, "fetched_at": fetched_at, "items": items}, cf, ensure_ascii=False)
    except Exception:
        pass

    return items, fetched_at, True


def _parse_ddmmyyyy(s):
    try:
        return datetime.datetime.strptime(s, "%d.%m.%Y").date()
    except Exception:
        return None


def _resolve_audio_url(mp3_name="", raw_url=""):
    raw_url = str(raw_url or "").strip()
    if raw_url.startswith(("http://", "https://")):
        return raw_url
    mp3_clean = os.path.basename(str(mp3_name or "").strip())
    if mp3_clean:
        return "https://glogerradio.com/podcasts/" + urllib.parse.quote(mp3_clean)
    return ""


def _probe_url_live(target_url):
    """Detect whether target_url is a live stream (is_live=True) or a finite audio file."""
    lower = target_url.lower()
    if any(ext in lower.split("?")[0] for ext in (".m3u8", ".pls", ".m3u", ".aacp")):
        return {"is_live": True, "content_type": "audio/mpeg", "content_length": 0}
    try:
        req = urllib.request.Request(
            target_url,
            method="HEAD",
            headers={"User-Agent": GLOGER_UA, "Referer": GLOGER_BASE_URL},
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            ct = hdrs.get("content-type", "")
            cl = int(hdrs.get("content-length") or 0) if str(hdrs.get("content-length") or "").isdigit() else 0
            has_icy = any(k.startswith("icy-") for k in hdrs)
            is_live = has_icy or (cl <= 0 and "mpegurl" in ct.lower()) or (cl <= 0 and "audio/" in ct.lower())
            return {
                "is_live": bool(is_live),
                "content_type": ct,
                "content_length": cl,
                "icy_name": hdrs.get("icy-name", ""),
            }
    except Exception:
        path_only = lower.split("?")[0]
        is_file = path_only.endswith((".mp3", ".m4a", ".ogg", ".opus", ".flac", ".wav", ".aac"))
        return {"is_live": not is_file, "content_type": "audio/mpeg", "content_length": 0}


@route("/api/gloger/catalog", method="GET")
def api_gloger_catalog_v1():
    response.content_type = "application/json; charset=utf-8"
    q = (request.query.get("q") or "").strip().lower()
    tab = (request.query.get("tab") or "all").strip().lower()
    refresh = (request.query.get("refresh") or "0") in ("1", "true", "yes")
    source_url = (request.query.get("source_url") or GLOGER_BASE_URL).strip()
    try:
        offset = max(0, int(request.query.get("offset") or 0))
    except Exception:
        offset = 0
    try:
        limit = min(200, max(1, int(request.query.get("limit") or 50)))
    except Exception:
        limit = 50

    try:
        items, fetched_at, fresh = _fetch_gloger_catalog(source_url=source_url, force_refresh=refresh)
    except Exception as e:
        return json.dumps({"status": "error", "error": f"Не удалось загрузить Глогер Радио: {e}"}, ensure_ascii=False)

    filtered = items
    if tab in ("today", "yesterday", "week") and items:
        newest_date = None
        for it in items:
            d = _parse_ddmmyyyy(it.get("date_only") or "")
            if d:
                newest_date = d
                break
        if newest_date:
            if tab == "today":
                filtered = [x for x in items if _parse_ddmmyyyy(x.get("date_only") or "") == newest_date]
            elif tab == "yesterday":
                yday = newest_date - datetime.timedelta(days=1)
                filtered = [x for x in items if _parse_ddmmyyyy(x.get("date_only") or "") == yday]
            elif tab == "week":
                cutoff = newest_date - datetime.timedelta(days=7)
                filtered = [
                    x for x in items
                    if (_parse_ddmmyyyy(x.get("date_only") or "") or datetime.date(1970, 1, 1)) >= cutoff
                ]
    elif tab == "important":
        filtered = [x for x in items if x.get("important")]

    if q:
        filtered = [
            x for x in filtered
            if q in (x.get("title") or "").lower()
            or q in str(x.get("id") or "").lower()
            or q in (x.get("date") or "").lower()
        ]

    page = filtered[offset : offset + limit]
    return json.dumps(
        {
            "status": "ok",
            "total": len(items),
            "filtered": len(filtered),
            "offset": offset,
            "limit": limit,
            "has_more": (offset + len(page)) < len(filtered),
            "fresh": fresh,
            "cached_at": int(fetched_at),
            "source_url": source_url,
            "items": page,
        },
        ensure_ascii=False,
    )


@route("/api/gloger/probe", method="POST")
def api_gloger_probe_v1():
    response.content_type = "application/json; charset=utf-8"
    body = _read_json_body()
    raw_u = str(body.get("url") or "").strip()
    if not raw_u.startswith(("http://", "https://")):
        return json.dumps({"status": "error", "error": "Укажите корректный http/https URL"}, ensure_ascii=False)
    info = _probe_url_live(raw_u)
    info["status"] = "ok"
    info["url"] = raw_u
    return json.dumps(info, ensure_ascii=False)


@route("/api/gloger/stream", method=["GET", "HEAD"])
def api_gloger_stream_v1():
    mp3_name = request.query.get("mp3") or ""
    raw_u = request.query.get("u") or ""
    target_url = _resolve_audio_url(mp3_name, raw_u)
    if not target_url:
        response.status = 400
        return "Missing mp3 or u parameter"

    hdrs = {
        "User-Agent": GLOGER_UA,
        "Referer": GLOGER_BASE_URL,
    }
    rng = request.headers.get("Range")
    if rng:
        hdrs["Range"] = rng

    try:
        req = urllib.request.Request(target_url, headers=hdrs, method=request.method)
        upstream = urllib.request.urlopen(req, timeout=25.0)
    except urllib.error.HTTPError as he:
        response.status = he.code
        return f"Upstream HTTP {he.code}"
    except Exception as e:
        response.status = 502
        return f"Stream error: {e}"

    response.status = getattr(upstream, "status", 200) or 200
    ct = upstream.headers.get("Content-Type") or "audio/mpeg"
    response.content_type = ct
    for h_name in ("Content-Length", "Content-Range", "Accept-Ranges"):
        val = upstream.headers.get(h_name)
        if val:
            response.set_header(h_name, val)
    if not upstream.headers.get("Accept-Ranges"):
        response.set_header("Accept-Ranges", "bytes")
    response.set_header("Cache-Control", "no-store")

    if request.method == "HEAD":
        try:
            upstream.close()
        except Exception:
            pass
        return b""

    def _gen():
        try:
            while True:
                chunk = upstream.read(65536)
                if not chunk:
                    break
                yield chunk
        except Exception:
            pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    return _gen()


@route("/api/gloger/download", method="POST")
def api_gloger_download_v1():
    response.content_type = "application/json; charset=utf-8"
    body = _read_json_body()
    target_url = _resolve_audio_url(body.get("mp3") or "", body.get("url") or "")
    if not target_url:
        return json.dumps({"status": "error", "error": "Не указан аудиофайл для скачивания"}, ensure_ascii=False)

    pid = str(body.get("id") or body.get("podcast_id") or "").strip()
    title = str(body.get("title") or "").strip()
    prefix = f"Gloger_{pid}_" if pid else "Gloger_"
    base_name = _safe_filename(prefix + (title or os.path.splitext(os.path.basename(urllib.parse.urlsplit(target_url).path))[0]))

    ext = os.path.splitext(urllib.parse.urlsplit(target_url).path)[1].lower()
    if ext not in (".mp3", ".m4a", ".ogg", ".opus", ".flac", ".wav", ".aac"):
        ext = ".mp3"

    with _DL_LOCK:
        if _DL_STATE["active"]:
            return json.dumps({"status": "error", "error": "Уже идёт скачивание"}, ensure_ascii=False)
        _DL_STATE.update(
            {
                "active": True,
                "cancel": False,
                "title": title or base_name,
                "filename": f"{base_name}{ext}",
                "downloaded": 0,
                "total": 0,
                "percent": 0,
                "status": "downloading",
                "error": "",
            }
        )

    out_dir = _music_dir()
    out_path = os.path.join(out_dir, f"{base_name}{ext}")
    tmp_path = out_path + ".part"

    def _worker():
        try:
            req = urllib.request.Request(
                target_url,
                headers={"User-Agent": GLOGER_UA, "Referer": GLOGER_BASE_URL},
            )
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                cl_str = resp.headers.get("Content-Length") or "0"
                total = int(cl_str) if cl_str.isdigit() else 0
                with _DL_LOCK:
                    _DL_STATE["total"] = total
                written = 0
                with open(tmp_path, "wb") as fout:
                    while True:
                        with _DL_LOCK:
                            if _DL_STATE["cancel"]:
                                raise RuntimeError("CANCELLED")
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        fout.write(chunk)
                        written += len(chunk)
                        pct = int((written * 100) / total) if total > 0 else 0
                        with _DL_LOCK:
                            _DL_STATE["downloaded"] = written
                            _DL_STATE["percent"] = min(99, pct)
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except Exception:
                    pass
            os.replace(tmp_path, out_path)
            _register_saved_file(os.path.basename(out_path), title or base_name, "Глогер Радио", out_path)
            with _DL_LOCK:
                _DL_STATE.update({"active": False, "percent": 100, "status": "done", "error": ""})
        except Exception as e:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            msg = str(e)
            with _DL_LOCK:
                _DL_STATE.update(
                    {
                        "active": False,
                        "status": "cancelled" if msg == "CANCELLED" else "error",
                        "error": "" if msg == "CANCELLED" else msg,
                    }
                )

    threading.Thread(target=_worker, daemon=True).start()
    return json.dumps({"status": "ok", "filename": f"{base_name}{ext}"}, ensure_ascii=False)


@route("/api/gloger/download_status", method="GET")
def api_gloger_download_status_v1():
    response.content_type = "application/json; charset=utf-8"
    with _DL_LOCK:
        st = dict(_DL_STATE)
    st["downloaded_mb"] = round(st["downloaded"] / (1024.0 * 1024.0), 2)
    st["total_mb"] = round(st["total"] / (1024.0 * 1024.0), 2)
    return json.dumps(st, ensure_ascii=False)


@route("/api/gloger/download_cancel", method="POST")
def api_gloger_download_cancel_v1():
    response.content_type = "application/json; charset=utf-8"
    with _DL_LOCK:
        _DL_STATE["cancel"] = True
    return json.dumps({"status": "ok"}, ensure_ascii=False)


@route("/api/gloger/record_start", method="POST")
def api_gloger_record_start_v1():
    response.content_type = "application/json; charset=utf-8"
    body = _read_json_body()
    target_url = _resolve_audio_url(body.get("mp3") or "", body.get("url") or "")
    if not target_url:
        return json.dumps({"status": "error", "error": "Нет URL потока для записи"}, ensure_ascii=False)

    title = str(body.get("title") or "Gloger_Stream").strip()
    ts = time.strftime("%Y%m%d_%H%M%S")
    fname = f"{_safe_filename(title, 'Gloger_REC')}_{ts}.mp3"
    out_path = os.path.join(_music_dir(), fname)

    with _REC_LOCK:
        if _REC_STATE["active"]:
            return json.dumps({"status": "error", "error": "Запись уже идёт"}, ensure_ascii=False)
        _REC_STATE.update(
            {
                "active": True,
                "stop_flag": False,
                "started_at": time.time(),
                "bytes_written": 0,
                "filename": fname,
                "out_path": out_path,
                "title": title,
                "error": "",
            }
        )

    def _rec_worker():
        try:
            req = urllib.request.Request(
                target_url,
                headers={"User-Agent": GLOGER_UA, "Referer": GLOGER_BASE_URL},
            )
            with urllib.request.urlopen(req, timeout=25.0) as resp, open(out_path, "wb") as fout:
                while True:
                    with _REC_LOCK:
                        if _REC_STATE["stop_flag"]:
                            break
                    chunk = resp.read(32768)
                    if not chunk:
                        break
                    fout.write(chunk)
                    with _REC_LOCK:
                        _REC_STATE["bytes_written"] += len(chunk)
            if os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
                _register_saved_file(fname, title, "Запись эфира (Глогер)", out_path)
        except Exception as e:
            with _REC_LOCK:
                _REC_STATE["error"] = str(e)
        finally:
            with _REC_LOCK:
                _REC_STATE["active"] = False

    threading.Thread(target=_rec_worker, daemon=True).start()
    return json.dumps({"status": "ok", "filename": fname}, ensure_ascii=False)


@route("/api/gloger/record_status", method="GET")
def api_gloger_record_status_v1():
    response.content_type = "application/json; charset=utf-8"
    with _REC_LOCK:
        st = dict(_REC_STATE)
    elapsed = int(max(0, time.time() - st["started_at"])) if st["active"] and st["started_at"] else 0
    return json.dumps(
        {
            "active": st["active"],
            "elapsed_sec": elapsed,
            "bytes_written": st["bytes_written"],
            "size_mb": round(st["bytes_written"] / (1024.0 * 1024.0), 2),
            "filename": st["filename"],
            "error": st["error"],
        },
        ensure_ascii=False,
    )


@route("/api/gloger/record_stop", method="POST")
def api_gloger_record_stop_v1():
    response.content_type = "application/json; charset=utf-8"
    with _REC_LOCK:
        _REC_STATE["stop_flag"] = True
        fname = _REC_STATE["filename"]
        out_path = _REC_STATE["out_path"]
        title = _REC_STATE["title"]
    for _ in range(25):
        with _REC_LOCK:
            if not _REC_STATE["active"]:
                break
        time.sleep(0.1)
    sz_mb = round(os.path.getsize(out_path) / (1024.0 * 1024.0), 2) if out_path and os.path.isfile(out_path) else 0.0
    if out_path and os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
        _register_saved_file(fname, title or fname, "Запись эфира (Глогер)", out_path)
    return json.dumps({"status": "ok", "filename": fname, "size_mb": sz_mb}, ensure_ascii=False)


@route("/api/gloger/stop_all", method="POST")
def api_gloger_stop_all_v1():
    response.content_type = "application/json; charset=utf-8"
    with _DL_LOCK:
        _DL_STATE["cancel"] = True
    with _REC_LOCK:
        _REC_STATE["stop_flag"] = True
    return json.dumps({"status": "ok"}, ensure_ascii=False)
