import os
import re
import collections

# Динамические пути
SDCARD = os.environ.get("EXTERNAL_STORAGE", "/storage/emulated/0")
# [FIX-YTM-EXO-ROOT] Корень памяти берём у самого Android: на разных телефонах он разный
# (/storage/emulated/0, другой пользователь, /sdcard-ссылка…). Папка плейлиста — <корень>/Music/exo.
try:
    from java import jclass
    SDCARD = str(jclass("android.os.Environment").getExternalStorageDirectory().getAbsolutePath())
except Exception:
    pass
DIR = os.path.join(SDCARD, "Music", "exo")
YTM_DATA_DIR = os.path.join(SDCARD, "Android", "data", "app.morphe.android.apps.youtube.music", "files", "offline")

os.makedirs(DIR, exist_ok=True)

# Файлы логов и статусов
LOG_FILE = os.path.join(DIR, "daemon_smart.txt")
RAW_LOG_FILE = os.path.join(DIR, "daemon_raw.txt")
SAVED_FILE = os.path.join(DIR, "saved.txt")
IGNORED_FILE = os.path.join(DIR, "ignored.txt")
TRACK_MAP_FILE = os.path.join(DIR, "track_map.json")

EXO_PATTERN = re.compile(r"^([^.]+)\.(\d+)\.\d+\.v\d+\.exo$")
ALBUM_SIGNATURE = "🅷🅰🅲🅺🅴🅳🐞🅱🆈 🅹🅴🅽🅽🆈"

# Состояние
saved_files = set()
ignored_files = set()
old_saved_files = set()
old_ignored_files = set()
DAEMON_WAIT_SECS = 2
session_tracks = [] 
track_mapping = {}
cached_streams_out = {}

KEYS_LIMIT = 6
NONCES_LIMIT = 40

# Буферы
raw_log_buffer = collections.deque(maxlen=2000)
daemon_logs = collections.deque(maxlen=100)
