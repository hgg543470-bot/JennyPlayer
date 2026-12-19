# [FIX-TOR-FILE-INFO-V1] Сведения о файле раздачи ДО скачивания (окно по долгому нажатию на файл в торренте).
#
# Просьба пользователя (19.12.2026): «получить информацию о файле с торрента до его скачивания при зажатии
# на 200 мс на названии, информация нужна всевозможная».
# GET /api/torrent/file_info?hash=…&file=N         — всё, что уже известно: движок торрентов (/status),
#     сохранённый список закачек, .torrent-файл (трекеры, дата, программа, комментарий, приватность),
#     сколько кусков этого файла уже есть.
# GET /api/torrent/file_probe?hash=…&file=N        — длительность, битрейт, дорожки, теги: ffmpeg читает
#     только начало файла через поток движка (для этого движок скачивает первые куски файла).
# Подключается из player.py одной строкой import (как exo_routes и killall_routes).

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request

from bottle import route, request, response


def _pl():
    return sys.modules.get('player')


def _port():
    pl = _pl()
    return str(getattr(pl, '_JTORRENT_PORT_V96', '18081')) if pl else '18081'


def _post_engine(path, payload):
    try:
        req = urllib.request.Request('http://127.0.0.1:' + _port() + path, data=json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
        return True
    except Exception:
        return False


def _engine_snapshot(h):
    # [FIX-TOR-PROBE-NO-DOWNLOAD-V1] что было до чтения начала файла: пауза и какие файлы отмечены к закачке
    for t in (_daemon_status().get('torrents') or []):
        if str(t.get('hash') or '').lower() == h:
            sel = [int(f.get('index')) for f in (t.get('all_files') or t.get('files') or [])
                   if f.get('selected') and f.get('index') is not None]
            return {'paused': bool(t.get('paused')), 'selected': sel}
    return None


def _engine_restore(h, fi, snap):
    # Движок на запрос /stream снимает паузу и отмечает файл к закачке целиком (как кнопка ▶).
    # Для «Медиа» нужно только начало файла, поэтому, если файл не был отмечен, возвращаем как было:
    # прежний выбор файлов → пауза (она же отменяет заказанные куски) → снять паузу, если её не было.
    if not snap or int(fi) in snap['selected']:
        return
    _post_engine('/download', {'hash': h, 'files': snap['selected']})
    _post_engine('/control', {'hash': h, 'action': 'pause'})
    if not snap['paused']:
        _post_engine('/control', {'hash': h, 'action': 'resume'})


def _dec(v):
    if isinstance(v, bytes):
        return v.decode('utf-8', 'replace')
    return v


def _daemon_status():
    try:
        with urllib.request.urlopen('http://127.0.0.1:' + _port() + '/status', timeout=3) as r:
            return json.loads(r.read().decode('utf-8', 'ignore'))
    except Exception:
        return {}


def _torrent_meta(pl, h, ent):
    out = {}
    paths = []
    if ent and ent.get('torrent_path'):
        paths.append(ent['torrent_path'])
    try:
        paths.append(os.path.join(pl.get_jenny_torrents_data_dir_v242(), h + '.torrent'))
    except Exception:
        pass
    known = getattr(pl, '_KNOWN_TORRENT_META_V143', {}) or {}
    if known.get(h, {}).get('torrent_path'):
        paths.append(known[h]['torrent_path'])
    for p in paths:
        if not p or not os.path.isfile(p):
            continue
        try:
            with open(p, 'rb') as f:
                raw = f.read()
            meta, _ = pl._bdecode_with_info_slice_v113(raw)
        except Exception:
            continue
        out['torrent_file'] = p
        trs = []
        if isinstance(meta.get(b'announce'), bytes):
            trs.append(_dec(meta[b'announce']))
        for tier in meta.get(b'announce-list') or []:
            if isinstance(tier, list):
                for it in tier:
                    u = _dec(it)
                    if isinstance(u, str) and u and u not in trs:
                        trs.append(u)
        out['trackers'] = trs
        cd = meta.get(b'creation date')
        if isinstance(cd, int) and cd > 0:
            out['created'] = time.strftime('%d.%m.%Y %H:%M', time.localtime(cd))
        for k, name in ((b'created by', 'created_by'), (b'comment', 'comment'), (b'encoding', 'encoding'), (b'publisher', 'publisher'), (b'publisher-url', 'publisher_url')):
            if isinstance(meta.get(k), bytes):
                out[name] = _dec(meta[k])
        info = meta.get(b'info') or {}
        if isinstance(info, dict):
            if info.get(b'private') == 1:
                out['private'] = True
            if isinstance(info.get(b'source'), bytes):
                out['source'] = _dec(info[b'source'])
            if isinstance(info.get(b'piece length'), int):
                out['piece_length'] = info[b'piece length']
        ws = meta.get(b'url-list')
        if isinstance(ws, bytes):
            out['web_seeds'] = [_dec(ws)]
        elif isinstance(ws, list):
            out['web_seeds'] = [_dec(x) for x in ws if isinstance(x, bytes)]
        break
    return out


@route('/api/torrent/file_info', method='GET')
def api_torrent_file_info_v1():
    response.content_type = 'application/json; charset=utf-8'
    pl = _pl()
    h = (request.query.get('hash') or '').strip().lower()
    try:
        fi = int(request.query.get('file') or -1)
    except Exception:
        fi = -1
    res = {'status': 'ok', 'hash': h, 'file': fi}
    if not pl or not h:
        res['status'] = 'error'
        return json.dumps(res, ensure_ascii=False)
    st = _daemon_status()
    res['engine_version'] = st.get('version')
    res['dht_nodes'] = st.get('dht_nodes')
    tor = next((t for t in (st.get('torrents') or []) if str(t.get('hash') or '').lower() == h), None)
    if tor:
        tinfo = {k: v for k, v in tor.items() if k not in ('files', 'all_files', 'pieces_map')}
        files = tor.get('all_files') or tor.get('files') or []
        tinfo['files_count'] = len(files)
        try:
            tinfo['total_size'] = sum(int(x.get('length') or x.get('size') or 0) for x in files)
        except Exception:
            pass
        res['torrent'] = tinfo
        f = next((x for x in files if int(x.get('index', -1)) == fi), None)
        if f:
            res['file_entry'] = f
            pm = tor.get('pieces_map') or ''
            try:
                b, e = int(f.get('begin_piece', 0)), int(f.get('end_piece', 0))
                seg = pm[b:e] if pm else ''
                # [FIX-TOR-FILE-INFO-V1] карта кусков движка (buildPiecesMapString): '4' готов, '3' частично,
                # '2' высокий приоритет, '1' в очереди, '0' не нужен. Раньше считалась '1' — выходило «0 готовых».
                res['file_pieces'] = {'begin': b, 'end': e, 'count': max(0, e - b),
                                      'complete': seg.count('4') if seg else None,
                                      'partial': seg.count('3') if seg else None}
            except Exception:
                pass
    try:
        ent = (pl._load_persisted_dl_state_v143() or {}).get(h)
    except Exception:
        ent = None
    if isinstance(ent, dict):
        res['saved'] = {k: ent.get(k) for k in ('name', 'magnet', 'paused', 'explicit_files', 'completed_files', 'updated_ts', 'paused_by_kill_all')}
    known = getattr(pl, '_KNOWN_TORRENT_META_V143', {}) or {}
    if known.get(h, {}).get('magnet') and not (res.get('saved') or {}).get('magnet'):
        res.setdefault('saved', {})['magnet'] = known[h]['magnet']
    res['meta'] = _torrent_meta(pl, h, ent)
    return json.dumps(res, ensure_ascii=False)


_PROBE_LOCK = threading.Lock()
_PROBE_CACHE = {}


@route('/api/torrent/file_probe', method='GET')
def api_torrent_file_probe_v1():
    response.content_type = 'application/json; charset=utf-8'
    pl = _pl()
    h = (request.query.get('hash') or '').strip().lower()
    fi = str(request.query.get('file') or '').strip()
    if not pl or not h or not fi.isdigit():
        return json.dumps({'status': 'error', 'error': 'нет hash/file'}, ensure_ascii=False)
    key = h + ':' + fi
    if key in _PROBE_CACHE:
        return json.dumps(_PROBE_CACHE[key], ensure_ascii=False)
    try:
        ff = pl.find_ffmpeg_binary()
    except Exception:
        ff = None
    if not ff:
        return json.dumps({'status': 'error', 'error': 'ffmpeg не найден'}, ensure_ascii=False)
    url = 'http://127.0.0.1:' + _port() + '/stream?hash=' + h + '&file=' + fi
    with _PROBE_LOCK:
        snap = _engine_snapshot(h)
        try:
            p = subprocess.run([ff, '-hide_banner', '-nostdin', '-rw_timeout', '20000000', '-probesize', '8M',
                                '-analyzeduration', '8M', '-i', url],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=35)
            txt = p.stderr.decode('utf-8', 'replace')
        except subprocess.TimeoutExpired:
            return json.dumps({'status': 'error', 'error': 'не дождался начала файла (35 с) — мало пиров?'}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({'status': 'error', 'error': str(e)[:120]}, ensure_ascii=False)
        finally:
            _engine_restore(h, fi, snap)
    lines = []
    for ln in txt.splitlines():
        s = ln.rstrip()
        if not s.strip():
            continue
        if 'At least one output file' in s:
            continue
        if re.search(r'^\s*(Input #|Duration:|Stream #|Metadata:|Chapters?:|Chapter #|\s{4,}\w)', s):
            lines.append(s.strip())
    m = re.search(r'Duration:\s*([0-9:.]+).*?bitrate:\s*([0-9]+\s*\S+)', txt)
    out = {'status': 'ok' if lines else 'error', 'lines': lines[:120]}
    if m:
        out['duration'] = m.group(1)
        out['bitrate'] = m.group(2)
    if not lines:
        out['error'] = (txt.strip().splitlines() or ['пустой ответ'])[-1][:160]
    else:
        _PROBE_CACHE[key] = out
    return json.dumps(out, ensure_ascii=False)
