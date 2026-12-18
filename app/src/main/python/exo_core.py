import os
import subprocess
import time
import datetime
import re
import sqlite3
import json
import urllib.request
from Crypto.Cipher import AES
from Crypto.Util import Counter
import exo_config as config 
# [FIX-YTM-EXO-SHIZUKU] Внутри JennyPlayer нет `rish` (он живёт в Termux) и нет `ffmpeg` по имени.
# Все команды `rish -c '...'` идут через Shizuku (exo_shell), ffmpeg — тот, что встроен в APK.
import sys
import exo_shell

def _ffmpeg_bin():
    pl = sys.modules.get('player')
    if pl is not None and hasattr(pl, 'find_ffmpeg_binary'):
        try: return pl.find_ffmpeg_binary()
        except Exception: pass
    return os.environ.get("FFMPEG_BINARY") or "ffmpeg"

def _copy_db_to(db_path):
    with open(db_path, "wb") as f_db:
        f_db.write(exo_shell.run('run-as app.morphe.android.apps.youtube.music cat databases/offline.S1ERuS6soTjENNDyc6iFUQ.db'))

try:
    import blackboxprotobuf
except ImportError:
    blackboxprotobuf = None

try:
    import base64
    from mutagen.mp4 import MP4, MP4Cover
    from mutagen.oggopus import OggOpus
    from mutagen.flac import Picture
    MUTAGEN_AVAILABLE = True
except ImportError:
    MUTAGEN_AVAILABLE = False

def load_history(filepath):
    history = set()
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    history.add(line.split(" | ")[0].strip())
    return history

def dprint(msg, write_log=True):
    import datetime
    out = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}"
    try: config.daemon_logs.append(out)
    except: pass
    if write_log:
        try:
            with open(config.LOG_FILE, "a", encoding="utf-8") as f_log:
                f_log.write(out + "\n")
        except: pass

def forget_files(filenames):
    changed = False
    for f in filenames:
        if f in config.saved_files: config.saved_files.discard(f); changed = True
        if f in config.ignored_files: config.ignored_files.discard(f); changed = True
            
    if changed:
        if os.path.exists(config.SAVED_FILE):
            valid = [line for line in open(config.SAVED_FILE) if line.split(" | ")[0].strip() not in filenames]
            with open(config.SAVED_FILE, "w", encoding="utf-8") as f: f.writelines(valid)
        if os.path.exists(config.IGNORED_FILE):
            valid = [line for line in open(config.IGNORED_FILE) if line.strip() not in filenames]
            with open(config.IGNORED_FILE, "w", encoding="utf-8") as f: f.writelines(valid)
        dprint("🧹 История очищена: трек пойдет на пересборку с чистого листа.", write_log=False)

def download_cover(video_id, out_path):
    headers = {'User-Agent': 'Mozilla/5.0'}
    for res in ['maxresdefault', 'hqdefault', 'mqdefault']:
        try:
            req = urllib.request.Request(f"https://i.ytimg.com/vi/{video_id}/{res}.jpg", headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = resp.read()
                    if len(data) > 2000:
                        with open(out_path, 'wb') as f: f.write(data)
                        return True
        except: continue
    return False

def apply_tags_and_cover(filepath, ext, title, artist, album, cover_path=None):
    if not MUTAGEN_AVAILABLE: return False
    try:
        if ext == "m4a":
            audio = MP4(filepath)
            audio['\xa9nam'], audio['\xa9ART'], audio['\xa9alb'] = [title], [artist], [album]
            if cover_path and os.path.exists(cover_path):
                with open(cover_path, 'rb') as f_img:
                    audio['covr'] = [MP4Cover(f_img.read(), imageformat=MP4Cover.FORMAT_JPEG)]
            audio.save()
            return True
        elif ext == "opus":
            audio = OggOpus(filepath)
            audio['title'], audio['artist'], audio['album'] = [title], [artist], [album]
            if cover_path and os.path.exists(cover_path):
                pic = Picture()
                with open(cover_path, 'rb') as f_img: pic.data = f_img.read()
                pic.type, pic.mime, pic.desc = 3, 'image/jpeg', 'Cover'
                audio['metadata_block_picture'] = [base64.b64encode(pic.write()).decode('ascii')]
            audio.save()
            return True
    except Exception as e:
        dprint(f"⚠️ Ошибка mutagen: {e}", write_log=False)
    return False

def load_exi_mapping(key):
    try:
        find_cmd = 'find ' + config.YTM_DATA_DIR + ' -name cached_content_index.exi 2>/dev/null | head -n 1'
        exi_path = exo_shell.run_text(find_cmd).strip()
        if not exi_path:
            return {}
        exi_bytes = exo_shell.run("cat '" + exi_path + "'")
        if len(exi_bytes) < 24:
            return {}
        import struct, io
        version, flags = struct.unpack('>II', exi_bytes[:8])
        if version != 2 or (flags & 1) == 0:
            return {}
        iv = exi_bytes[8:24]
        ciphertext = exi_bytes[24:]
        cipher = AES.new(key, AES.MODE_CBC, iv=iv)
        dec = cipher.decrypt(ciphertext)
        bio = io.BytesIO(dec)
        count = struct.unpack('>i', bio.read(4))[0]
        mapping = {}
        for _ in range(count):
            item_id = struct.unpack('>i', bio.read(4))[0]
            key_len = struct.unpack('>H', bio.read(2))[0]
            cache_key = bio.read(key_len).decode('utf-8', errors='ignore')
            meta_count = struct.unpack('>i', bio.read(4))[0]
            for _ in range(meta_count):
                m_name_len = struct.unpack('>H', bio.read(2))[0]
                bio.read(m_name_len)
                m_val_len = struct.unpack('>i', bio.read(4))[0]
                bio.read(m_val_len)
            mapping[item_id] = cache_key.split('.')[0]
        return mapping
    except Exception as e:
        dprint(f"⚠️ Ошибка чтения EXI индекса: {e}", write_log=False)
        return {}

def get_track_metadata_by_id(video_id):
    if not blackboxprotobuf:
        return video_id, 'Unknown Artist', 'Unknown Title'
    try:
        db_path = os.path.join(config.DIR, "offline_temp.db")
        if not os.path.exists(db_path):
            _copy_db_to(db_path)
        
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT offline_video_data_proto FROM videosV2 WHERE id = ?", (video_id,))
        blob_result = cursor.fetchone()
        
        if blob_result and blob_result[0]:
            message, _ = blackboxprotobuf.decode_message(blob_result[0])
            title = 'Unknown Title'
            for tag in ['4', '2', '1']:
                val = message.get(tag)
                if isinstance(val, bytes) and val.strip():
                    title = val.decode('utf-8', errors='ignore')
                    break
                elif isinstance(val, str) and val.strip():
                    title = val
                    break
            
            artist = 'Unknown Artist'
            if '14' in message and isinstance(message['14'], dict):
                for k, v in message['14'].items():
                    if isinstance(v, dict) and '3' in v and isinstance(v['3'], bytes):
                        artist = v['3'].decode('utf-8', errors='ignore')
                        break
            return video_id, artist, title
    except Exception:
        pass
    finally:
        if 'conn' in locals(): conn.close()
    return video_id, 'Unknown Artist', 'Unknown Title'

def get_track_metadata(total_size):
    if not blackboxprotobuf: return None, None, None
    try:
        db_path = os.path.join(config.DIR, "offline_temp.db")
        _copy_db_to(db_path)
        
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT video_id, bytes_transferred FROM streams")
        rows = cursor.fetchall()
        
        best_match = None
        min_diff = float('inf')
        
        for row in rows:
            vid, db_size = row[0], row[1]
            if db_size is None: continue
            diff = abs(db_size - total_size)
            if diff < 5120 and diff < min_diff:  
                min_diff = diff
                best_match = vid
                
        if not best_match: return None, None, None
        video_id = best_match
        
        cursor.execute("SELECT offline_video_data_proto FROM videosV2 WHERE id = ?", (video_id,))
        blob_result = cursor.fetchone()
        
        if blob_result and blob_result[0]:
            message, _ = blackboxprotobuf.decode_message(blob_result[0])
            title = message.get('4', b'Unknown Title').decode('utf-8', errors='ignore') if isinstance(message.get('4'), bytes) else 'Unknown Title'
            artist = 'Unknown Artist'
            if '14' in message and isinstance(message['14'], dict):
                for k, v in message['14'].items():
                    if isinstance(v, dict) and '3' in v and isinstance(v['3'], bytes):
                        artist = v['3'].decode('utf-8', errors='ignore')
                        break
            return video_id, artist, title
    except Exception as e:
        dprint(f"⚠️ Ошибка БД: {e}")
    finally:
        if 'conn' in locals(): conn.close()
    return None, None, None

def scan_directory(target_dir):
    cmd = 'find "' + target_dir + '" -type f -name "*.exo" -exec stat -c "%s %Y %n" {} \\; 2>/dev/null'
    try:
        paths_str = exo_shell.run_text(cmd).strip()
    except:
        return {}

    streams = {}
    for p_line in paths_str.split('\n'):
        if not p_line.strip(): continue
        parts = p_line.split(' ', 2)
        if len(parts) == 3:
            size, mtime, filepath = int(parts[0]), int(parts[1]), parts[2].strip()
            filename = os.path.basename(filepath)
            match = config.EXO_PATTERN.match(filename)
            if match:
                s_id, offset = match.group(1), int(match.group(2))
                if s_id not in streams:
                    streams[s_id] = {'total_size': 0, 'max_mtime': 0, 'chunks': []}
                streams[s_id]['total_size'] += size
                streams[s_id]['max_mtime'] = max(streams[s_id]['max_mtime'], mtime)
                streams[s_id]['chunks'].append({'offset': offset, 'path': filepath, 'filename': filename})
    return streams

def process_audio_stream(stream_id, data):
    try:
        # Сначала берем дампы прямо из ОЗУ (0 обращений к SSD)
        raw_data = "".join(config.raw_log_buffer) if hasattr(config, 'raw_log_buffer') and config.raw_log_buffer else ""
        if not raw_data and os.path.exists(config.RAW_LOG_FILE):
            with open(config.RAW_LOG_FILE, "r", encoding="utf-8") as raw_f:
                raw_data = raw_f.read()
        keys_raw = re.findall(r"EXO_KEY_DUMP:\s*(\[[^\]]+\])", raw_data)
        nonces_raw = re.findall(r"EXO_NONCE_DUMP:\s*(-?\d+)", raw_data)
        
        if not keys_raw or not nonces_raw:
            dprint(f"⏳ Нужных ключей пока нет в RAW-логе для [{stream_id}].")
            return False
            
        keys_limit = getattr(config, 'KEYS_LIMIT', 6)
        nonces_limit = getattr(config, 'NONCES_LIMIT', 40)
        unique_keys_str = list(dict.fromkeys(reversed(keys_raw)))[:keys_limit]
        parsed_keys = [bytes(x % 256 for x in eval(k)) for k in unique_keys_str]
        unique_nonces = list(dict.fromkeys(reversed(nonces_raw)))[:nonces_limit]

    except Exception as e:
        dprint(f"❌ Ошибка чтения RAW: {e}")
        return False

    temp_merged = os.path.join(config.DIR, f"merged_stream_{stream_id}.exo")
    sorted_chunks = sorted(data['chunks'], key=lambda x: x['offset'])
    
    try:
        open(temp_merged, "wb").close()
        with open(temp_merged, "r+b") as f_m:
            for chunk in sorted_chunks:
                chunk_data = exo_shell.run('cat "' + chunk['path'] + '"')
                f_m.seek(chunk['offset'])
                f_m.write(chunk_data)
            
        dprint(f"🧩 Монолит ({stream_id}) собран! Примеряю ключи...")
        correct_nonce, correct_key = None, None
        
        with open(temp_merged, "rb") as f_in:
            head_enc = f_in.read(1000)
        
        for TEST_KEY in parsed_keys:
            for test_nonce in unique_nonces:
                NONCE = int(test_nonce)
                initial_ctr = (NONCE & 0xFFFFFFFFFFFFFFFF) << 64
                ctr = Counter.new(128, initial_value=initial_ctr)
                cipher = AES.new(TEST_KEY, AES.MODE_CTR, counter=ctr)
                head_dec = cipher.decrypt(head_enc)
                if b'ftyp' in head_dec or b'webm' in head_dec or b'matroska' in head_dec or b'mp4' in head_dec:
                    correct_nonce, correct_key = test_nonce, TEST_KEY
                    break 
            if correct_nonce: break
 

        if correct_nonce:
            ext = "opus" if b'webm' in head_dec or b'matroska' in head_dec else "m4a"
            dprint(f"🔓 Ключ подошел! Формат: {ext.upper()}. Ищу метаданные...")
            
            f_in = open(temp_merged, "rb")
            initial_ctr = (int(correct_nonce) & 0xFFFFFFFFFFFFFFFF) << 64
            cipher = AES.new(correct_key, AES.MODE_CTR, counter=Counter.new(128, initial_value=initial_ctr))
            
            raw_file_out = os.path.join(config.DIR, f"raw_{stream_id}_{int(time.time())}.raw")
            with open(raw_file_out, "wb") as f_out:
                while chunk_enc := f_in.read(65536): f_out.write(cipher.decrypt(chunk_enc))
            f_in.close()
            
            # --- 1. ТОЧНЫЙ ПОИСК VIDEO_ID ЧЕРЕЗ EXI ИНДЕКС ---
            video_id = None
            try:
                numeric_id = int(stream_id)
                exi_map = load_exi_mapping(correct_key)
                if numeric_id in exi_map:
                    video_id = exi_map[numeric_id]
                    dprint(f"🎯 EXI-индекс: поток [{stream_id}] ➔ [{video_id}]")
            except Exception:
                pass

            # --- 2. ПОЛУЧЕНИЕ НАЗВАНИЯ И АВТОРА ---
            if video_id:
                _, artist, title = get_track_metadata_by_id(video_id)
            else:
                # Резервный парашют по размеру базы
                video_id, artist, title = get_track_metadata(data['total_size'])

            if not video_id:
                video_id = stream_id 
                artist = 'Unknown Artist'
                title = f"Unknown_{stream_id}"
                
            # --- 3. ФОЛБЭК НА СЕТЬ (YT-DLP + OEMBED) ---
            if artist == 'Unknown Artist' or artist is None or title == 'Unknown Title':
                if video_id and not str(video_id).startswith('Unknown_'):
                    dprint(f"⚠️ Фолбек на yt-dlp для ID [{video_id}]...")
                    try:
                        ytd_cmd = f'yt-dlp --dump-json --no-warnings "https://music.youtube.com/watch?v={video_id}"'
                        ytd_out = subprocess.check_output(ytd_cmd, shell=True, stderr=subprocess.DEVNULL).decode('utf-8')
                        info = json.loads(ytd_out)
                        if info.get('track') or info.get('title'): title = info.get('track') or info.get('title')
                        if info.get('artist') or info.get('uploader'):
                            yt_artist = info.get('artist') or info.get('uploader')
                            artist = yt_artist[:-8] if yt_artist.endswith(' - Topic') else yt_artist
                        dprint(f"🌐 yt-dlp спас: {artist} - {title}")
                    except Exception:
                        try:
                            oemb_url = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json"
                            req = urllib.request.Request(oemb_url, headers={'User-Agent': 'Mozilla/5.0'})
                            with urllib.request.urlopen(req, timeout=3) as resp:
                                o_data = json.loads(resp.read().decode('utf-8'))
                                if o_data.get('title') and title == 'Unknown Title':
                                    title = o_data['title']
                                if o_data.get('author_name') and artist == 'Unknown Artist':
                                    artist = o_data['author_name']
                                    # [FIX-YTM-EXO-TOPIC] у авто-каналов YouTube имя «Артист - Topic» — хвост убираем, как в ветке yt-dlp выше
                                    if artist.endswith(' - Topic'): artist = artist[:-8]
                                dprint(f"🌐 oEmbed спас: {artist} - {title}")
                        except Exception:
                            dprint(f"❌ yt-dlp и oEmbed не смогли. Оставляем базу.")

            # Убираем дублирование, если в названии трека уже написано имя артиста
            if artist and title and title.lower().startswith(artist.lower() + " - "):
                raw_name = title
            else:
                raw_name = f"{artist} - {title}"

            # Заменяем запрещенные символы файловой системы на их красивые визуальные копии
            char_map = {'|': '│', ':': '：', '/': '∕', '\\': '⧵', '?': '？', '*': '∗', '"': '″', '<': '＜', '>': '＞'}
            safe_name = "".join(char_map.get(c, c) for c in raw_name).strip()
            final_out = os.path.join(config.DIR, f"{safe_name}.{ext}")
            thumb_path = os.path.join(config.DIR, f"temp_cover_{video_id}.jpg")
            has_cover = download_cover(video_id, thumb_path)
            
            safe_art, safe_tit, safe_alb = artist.replace('"', '\\"'), title.replace('"', '\\"'), config.ALBUM_SIGNATURE.replace('"', '\\"')
            
            if has_cover and ext == "m4a" and not MUTAGEN_AVAILABLE:
                ff_cmd = f'"{_ffmpeg_bin()}" -y -i "{raw_file_out}" -i "{thumb_path}" -map 0:a -map 1:v -c:a copy -c:v copy -disposition:v:0 attached_pic -metadata title="{safe_tit}" -metadata artist="{safe_art}" -metadata album="{safe_alb}" "{final_out}" < /dev/null 2>/dev/null'
            else:
                ff_cmd = f'"{_ffmpeg_bin()}" -y -i "{raw_file_out}" -c copy -metadata title="{safe_tit}" -metadata artist="{safe_art}" -metadata album="{safe_alb}" "{final_out}" < /dev/null 2>/dev/null'
            
            os.system(ff_cmd)
            
            if os.path.exists(final_out) and os.path.getsize(final_out) > 0:
                os.remove(raw_file_out)
                if MUTAGEN_AVAILABLE:
                    apply_tags_and_cover(final_out, ext, title, artist, config.ALBUM_SIGNATURE, thumb_path if has_cover else None)
                dprint(f"✨ Сохранено: {safe_name}.{ext}")
            else:
                os.rename(raw_file_out, final_out)
            
            # --- ИЗМЕНЕНО: СОХРАНЯЕМ СПИСОК ФАЙЛОВ EXO ВМЕСТО ID ---
            final_filename = f"{safe_name}.{ext}"
            config.session_tracks.append(final_filename)
            
            exo_chunks = [chunk['filename'] for chunk in data['chunks']]
            config.track_mapping[final_filename] = exo_chunks
            
            try:
                with open(config.TRACK_MAP_FILE, "w", encoding="utf-8") as f_map:
                    json.dump(config.track_mapping, f_map, ensure_ascii=False)
            except Exception as e:
                dprint(f"⚠️ Ошибка сохранения реестра: {e}", write_log=False)
            # ---------------------------------------------------------
                
            if os.path.exists(thumb_path): os.remove(thumb_path)
            
            with open(config.SAVED_FILE, "a", encoding="utf-8") as f_sav:
                for chunk in data['chunks']:
                    f_sav.write(f"{chunk['filename']} | Nonce: {correct_nonce}\n")
                    config.saved_files.add(chunk['filename'])
            return True
                    
        if not correct_nonce:
            dprint(f"🗑️ Ключ не найден. Игнор: {stream_id}")
            with open(config.IGNORED_FILE, "a", encoding="utf-8") as f_ign:
                for chunk in data['chunks']:
                    f_ign.write(f"{chunk['filename']}\n")
                    config.ignored_files.add(chunk['filename'])
            return False
            
    except Exception as e:
        dprint(f"❌ Ошибка {stream_id}: {e}")
    finally:
        if os.path.exists(temp_merged): os.remove(temp_merged)
    return False
