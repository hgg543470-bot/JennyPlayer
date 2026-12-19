# [FIX-KILL-ALL-SAVE-V1] Кнопка «выключить все модули» в шапке: выгрузить всё, но ничего не потерять.
#
# Причина (сообщение пользователя 18.12.2026: «должны вырубаться даже скачивания, записи и всё вообще …
# выгружать их из памяти жёстко, но если идут закачки — ставить на паузу корректно и сохранять состояние»).
# Старый /api/sources/kill_all (player.py, api_sources_kill_all_v94):
#   — запись радио просто обрывал флагом, файл не собирался — записанное пропадало;
#   — торренты снимал с закачки (/kill_all демона), но в сохранённом списке они оставались «качаются»,
#     а сам демон и ядра поиска оставались в памяти;
#   — закачки YouTube обрывал с пометкой «❌ Ошибка».
# Теперь поверх старого:
#   1) идёт запись радио — сначала она штатно останавливается и сохраняется в файл (тот же путь, что кнопка ⏹);
#   2) торренты, которые качались, помечаются «на паузе» в сохранённом списке (Music/…/JENNY/Torrents),
#      затем старый kill_all снимает их с закачки, после чего демон торрентов и все ядра поиска выгружаются
#      из памяти. При следующем обращении к торрентам демон запускается заново и задачи возвращаются
#      в список на паузе (докачка — кнопкой, как обычно);
#   3) закачки YouTube останавливаются с пометкой «⏸ пауза», недокачанные куски остаются, «▶ Докачать» работает.
# Подключается из player.py одной строкой import (как exo_routes). Ничего из старого не удалено.

import json
import sys
import threading
import time

_STATE = {"need_rehydrate": False, "last": None}


def _pl():
    return sys.modules.get('player')


def _route_callback(pl, rule, method):
    try:
        for r in pl.bottle.default_app().routes:
            if r.rule == rule and r.method == method:
                return r.callback
    except Exception:
        pass
    return None


def _stop_radio_recording(pl, rep):
    rec = getattr(pl, '_RADIO_REC_V91', None)
    if not isinstance(rec, dict) or not rec.get("active"):
        return
    cb = _route_callback(pl, '/api/radio/record_stop', 'POST')
    if not cb:
        return
    try:
        raw = cb()
        d = json.loads(raw) if isinstance(raw, str) else {}
        if d.get("status") == "ok" and d.get("filename"):
            rep["radio_saved"] = d.get("filename")
        else:
            rep["radio_error"] = str(d.get("error") or "запись не сохранилась")[:120]
    except Exception as e:
        rep["radio_error"] = str(e)[:120]


def _pause_torrents_in_state(pl, rep):
    load = getattr(pl, '_load_persisted_dl_state_v143', None)
    save = getattr(pl, '_save_persisted_dl_state_v143', None)
    lock = getattr(pl, '_TORRENT_DL_LOCK_V143', None)
    if not (load and save):
        return
    paused = []

    def work():
        st = load() or {}
        changed = False
        for h, ent in list(st.items()):
            if not isinstance(ent, dict):
                continue
            try:
                exp = set(int(x) for x in (ent.get("explicit_files") or []))
                comp = set(int(x) for x in (ent.get("completed_files") or []))
            except Exception:
                continue
            if (exp - comp) and not ent.get("paused"):
                ent["paused"] = True
                ent["paused_by_kill_all"] = True
                ent["updated_ts"] = round(time.time(), 2)
                paused.append(ent.get("name") or h)
                changed = True
        if changed:
            save(st)

    try:
        if lock:
            with lock:
                work()
        else:
            work()
    except Exception as e:
        rep["torrent_error"] = str(e)[:120]
    rep["torrents_paused"] = paused


def _kill_proc(p):
    if not p:
        return False
    try:
        if p.poll() is not None:
            return False
    except Exception:
        pass
    try:
        p.terminate()
        try:
            p.wait(timeout=1.5)
        except Exception:
            p.kill()
        return True
    except Exception:
        try:
            p.kill()
            return True
        except Exception:
            return False


def _unload_torrent_processes(pl, rep):
    n = 0
    if _kill_proc(getattr(pl, '_JTORRENT_PROC_V96', None)):
        n += 1
        rep["torrent_engine_unloaded"] = True
    cores = 0
    try:
        pl._JTORRENT_PROC_V96 = None
    except Exception:
        pass
    st = getattr(pl, '_OMNI_CORES_STATE_V139', None)
    if isinstance(st, dict):
        procs = st.get("procs") or {}
        for cid in list(procs.keys()):
            if _kill_proc(procs.get(cid)):
                n += 1
                cores += 1
            procs.pop(cid, None)
    for name in ('_OMNI_PROC_V124', '_OMNI_PROC_V96'):
        if _kill_proc(getattr(pl, name, None)):
            n += 1
            cores += 1
        try:
            if hasattr(pl, name):
                setattr(pl, name, None)
        except Exception:
            pass
    rep["processes_unloaded"] = n
    rep["search_cores_unloaded"] = cores
    _STATE["need_rehydrate"] = True


def _mark_youtube_paused(pl):
    # Закачка YouTube прерывается исключением «Остановлено пользователем» и пишет «❌ Ошибка: …».
    # Через пару секунд переписываем подпись на «пауза»; сама задача и её куски остаются для «▶ Докачать».
    time.sleep(2.5)
    tasks = getattr(pl, '_YT_DOWNLOAD_TASKS_V259', None)
    lock = getattr(pl, '_YT_TASKS_LOCK_V259', None)
    if not isinstance(tasks, list) or lock is None:
        return
    try:
        with lock:
            hit = False
            for t in tasks:
                if isinstance(t, dict) and not t.get("active") and "Остановлено пользователем" in str(t.get("stage") or ""):
                    t["stage"] = "⏸ Пауза — модули выключены кнопкой в шапке"
                    t["encoder_info"] = "⏸ Остановлено кнопкой «выключить все модули». Недокачанное сохранено — «▶ Докачать» продолжит."
                    hit = True
            if hit:
                pl._save_yt_tasks_disk_v259(force=True)
    except Exception:
        pass


def _yt_was_active(pl):
    prog = getattr(pl, '_YT_DOWNLOAD_PROGRESS_V256', None)
    tasks = getattr(pl, '_YT_DOWNLOAD_TASKS_V259', None) or []
    try:
        return bool((isinstance(prog, dict) and prog.get("active")) or any(isinstance(t, dict) and t.get("active") for t in tasks))
    except Exception:
        return False


def _install():
    for _ in range(480):  # ждём, пока player.py догрузится целиком (до 4 минут)
        pl = _pl()
        if pl is not None and hasattr(pl, 'serve_media_v420') and hasattr(pl, '_override_bottle_route_v212') \
                and hasattr(pl, 'api_sources_kill_all_v94'):
            break
        time.sleep(0.5)
    else:
        return
    if getattr(pl, '_KILL_ALL_SAVE_V1', False):
        return
    pl._KILL_ALL_SAVE_V1 = True

    orig_kill = _route_callback(pl, '/api/sources/kill_all', 'POST') or pl.api_sources_kill_all_v94

    def api_sources_kill_all_save_v1():
        pl.response.content_type = 'application/json'
        rep = {}
        _stop_radio_recording(pl, rep)
        _pause_torrents_in_state(pl, rep)
        yt_active = _yt_was_active(pl)
        try:
            raw = orig_kill()
            d = json.loads(raw) if isinstance(raw, str) else {}
        except Exception as e:
            d = {"status": "error", "error": str(e)}
        _unload_torrent_processes(pl, rep)
        if yt_active:
            rep["youtube_paused"] = True
            threading.Thread(target=_mark_youtube_paused, args=(pl,), name='killall-yt-mark', daemon=True).start()
        d.update(rep)
        _STATE["last"] = rep
        return json.dumps(d, ensure_ascii=False)

    pl._override_bottle_route_v212('/api/sources/kill_all', 'POST', api_sources_kill_all_save_v1)

    def api_sources_kill_all_last_v1():
        pl.response.content_type = 'application/json'
        return json.dumps({"status": "ok", "report": _STATE["last"]}, ensure_ascii=False)

    pl._override_bottle_route_v212('/api/sources/kill_all_last', 'GET', api_sources_kill_all_last_v1)

    # Демон торрентов поднимается заново при первом обращении — после выгрузки возвращаем задачи в список
    # (на паузе, без докачки): тот же разбор сохранённого списка, что при запуске приложения, но без
    # проверки «автодокачки» — всё, что качалось, мы сами только что пометили паузой.
    orig_ensure = pl.ensure_jtorrent_daemon_v96

    def ensure_jtorrent_daemon_after_kill_v1(*a, **kw):
        ok = orig_ensure(*a, **kw)
        if ok and _STATE["need_rehydrate"]:
            _STATE["need_rehydrate"] = False
            fn = getattr(pl, '_ORIG_REHYDRATE_TORRENTS_V264', None) or getattr(pl, '_rehydrate_persisted_torrents_v242', None)
            if fn:
                threading.Thread(target=fn, name='killall-rehydrate', daemon=True).start()
        return ok

    ensure_jtorrent_daemon_after_kill_v1._kill_all_save_v1 = True
    pl.ensure_jtorrent_daemon_v96 = ensure_jtorrent_daemon_after_kill_v1


threading.Thread(target=_install, name='killall-save-install', daemon=True).start()
