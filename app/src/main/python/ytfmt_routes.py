# [FIX-YT-SAVE-FMT-V1] Сохранение трека YouTube в выбранном формате (из YouTube-плеера).
#
# Пользователь 21.12.2026: «кнопка экспорта в хфлак это мало. по умолчанию опус, он же первый в выпадающем
# списке … MP3 / M4A, xFLAC, Opus, любые форматы, которые в оригинале внутри трека в ютуб».
# Старый /api/youtube/save_xflac умеет xFLAC/FLAC/WAV, а «opus»/«m4a» там просто копируют то, что
# скачано для прослушивания (часто это m4a, а не opus), MP3 нет совсем. Здесь:
#   GET  /api/youtube/formats_v1?v=ID  — список: Opus, M4A, MP3, xFLAC + все исходные аудиодорожки ролика;
#   POST /api/youtube/save_fmt_v1      — {id, fmt, title?}; fmt = opus | m4a | mp3 | orig:<format_id>
#        (xFLAC страница сохраняет старым адресом /api/youtube/save_xflac).
# Исходные дорожки сохраняются без перекодирования (Opus из webm перекладывается в .opus, звук не меняется).
# Подключается из player.py одной строкой import (как torinfo_routes). Ничего из старого не удалено.

import json
import os
import re
import subprocess
import sys

from bottle import route, request, response


def _pl():
    return sys.modules.get('player')


def _meta(pl, vid):
    return pl._extract_yt_full_v252(vid)


def _label(f):
    ac = str(f.get('acodec') or '').split('.')[0]
    ext = str(f.get('ext') or '')
    abr = int(float(f.get('abr') or 0))
    sz = int(f.get('filesize') or 0)
    s = 'Оригинал: ' + (ac or ext) + (' ' + str(abr) + ' кбит/с' if abr else '') + ' (' + ext + ', ' + str(f.get('format_id') or '') + ')'
    if sz > 0:
        s += ' • ' + str(round(sz / 1048576.0, 1)) + ' МБ'
    return s


@route('/api/youtube/formats_v1', method='GET')
def api_youtube_formats_v1():
    response.content_type = 'application/json; charset=utf-8'
    pl = _pl()
    vid = pl._normalize_yt_video_id_v252(request.query.get('v') or '') if pl else ''
    if not vid:
        return json.dumps({'status': 'error', 'error': 'Нет ID ролика'}, ensure_ascii=False)
    items = [
        {'fmt': 'opus', 'label': '🎧 Opus (оригинал YouTube, без потерь качества)'},
        {'fmt': 'm4a', 'label': '🎵 M4A (AAC)'},
        {'fmt': 'mp3', 'label': '🎶 MP3 320 кбит/с'},
        {'fmt': 'xflac', 'label': '🧬 xFLAC'},
    ]
    try:
        for f in (_meta(pl, vid).get('audio_formats') or []):
            if f.get('format_id'):
                items.append({'fmt': 'orig:' + str(f.get('format_id')), 'label': _label(f)})
    except Exception as e:
        return json.dumps({'status': 'ok', 'items': items, 'warn': str(e)}, ensure_ascii=False)
    return json.dumps({'status': 'ok', 'items': items}, ensure_ascii=False)


def _out_dir(pl):
    d = pl.MUSIC_DIR
    if 'jennyvideo' in str(d).lower():
        d = pl.DEFAULT_MUSIC_DIR
    os.makedirs(d, exist_ok=True)
    return d


def _safe_name(meta, title, vid):
    ch = str(meta.get('channel') or '').strip()
    t = str(title or meta.get('title') or ('YouTube_' + vid)).strip()
    nm = (ch + ' - ' + t) if ch and ch.lower() not in t.lower() else t
    nm = re.sub(r'[\\/*?:"<>|]', '_', nm).strip()[:140]
    return nm or ('YouTube_' + vid)


def _pick(meta, fmt):
    af = meta.get('audio_formats') or []
    if fmt.startswith('orig:'):
        fid = fmt[5:]
        for f in af:
            if str(f.get('format_id')) == fid:
                return f
        return None
    if fmt == 'opus':
        for f in af:
            if 'opus' in str(f.get('acodec') or '').lower():
                return f
        return None
    if fmt == 'm4a':
        for f in af:
            if str(f.get('ext') or '') == 'm4a':
                return f
        return meta.get('best_m4a_audio')
    return meta.get('best_audio')


def _run(cmd, timeout=1800):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return p.returncode, (p.stderr or b'').decode('utf-8', 'replace')[-400:]


@route('/api/youtube/save_fmt_v1', method='POST')
def api_youtube_save_fmt_v1():
    response.content_type = 'application/json; charset=utf-8'
    pl = _pl()
    try:
        body = json.loads(request.body.read().decode('utf-8') or '{}')
    except Exception:
        body = {}
    vid = pl._normalize_yt_video_id_v252(str(body.get('id') or '')) if pl else ''
    fmt = str(body.get('fmt') or 'opus').strip().lower()
    if not vid:
        return json.dumps({'status': 'error', 'error': 'Нет ID ролика'}, ensure_ascii=False)
    try:
        meta = _meta(pl, vid)
        src = _pick(meta, fmt)
        need_opus_encode = False
        if src is None and fmt == 'opus':
            src = meta.get('best_audio')
            need_opus_encode = True
        if not src:
            return json.dumps({'status': 'error', 'error': 'У ролика нет такой дорожки'}, ensure_ascii=False)
        ff = pl.find_ffmpeg_binary()
        if not ff:
            return json.dumps({'status': 'error', 'error': 'FFmpeg не найден'}, ensure_ascii=False)
        cache = pl._get_yt_stream_cache_dir_v252()
        ext = str(src.get('ext') or 'bin')
        tmp = os.path.join(cache, 'ytfmt_' + vid + '_' + str(src.get('format_id') or 'x') + '.' + ext)
        if not (os.path.isfile(tmp) and os.path.getsize(tmp) > 4096):
            pl._download_yt_url_fast_v252(src, tmp, label_stage='Скачивание дорожки')
        if not (os.path.isfile(tmp) and os.path.getsize(tmp) > 4096):
            return json.dumps({'status': 'error', 'error': 'Дорожка не скачалась'}, ensure_ascii=False)
        name = _safe_name(meta, body.get('title'), vid)
        d = _out_dir(pl)
        acodec = str(src.get('acodec') or '').lower()
        if fmt == 'mp3':
            out = os.path.join(d, name + '.mp3')
            cmd = [ff, '-y', '-i', tmp, '-vn', '-c:a', 'libmp3lame', '-b:a', '320k', out]
        elif fmt == 'opus' and need_opus_encode:
            out = os.path.join(d, name + '.opus')
            cmd = [ff, '-y', '-i', tmp, '-vn', '-c:a', 'libopus', '-b:a', '192k', out]
        elif 'opus' in acodec:
            # Opus из webm — в .opus без перекодирования (тот же звук, понятный всем плеерам контейнер)
            out = os.path.join(d, name + '.opus')
            cmd = [ff, '-y', '-i', tmp, '-vn', '-c:a', 'copy', '-f', 'opus', out]
        elif ext == 'm4a' or 'mp4a' in acodec:
            out = os.path.join(d, name + '.m4a')
            cmd = [ff, '-y', '-i', tmp, '-vn', '-c:a', 'copy', out]
        else:
            out = os.path.join(d, name + '.' + ext)
            cmd = None
        if cmd:
            rc, err = _run(cmd)
            if rc != 0 or not os.path.isfile(out) or os.path.getsize(out) < 4096:
                return json.dumps({'status': 'error', 'error': 'FFmpeg: ' + err.strip().splitlines()[-1] if err.strip() else 'FFmpeg не смог'}, ensure_ascii=False)
        else:
            import shutil
            shutil.copyfile(tmp, out)
        return json.dumps({'status': 'ok', 'path': out, 'name': os.path.basename(out),
                           'size_mb': round(os.path.getsize(out) / 1048576.0, 2)}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({'status': 'error', 'error': str(e)}, ensure_ascii=False)
