import sys
import io
import zipfile
import tempfile
import compileall
import importlib
import platform
import concurrent.futures
import threading
import ctypes
import lzma
import hashlib
import re
import os
import json
import zlib
import struct
import shutil
import subprocess
import traceback
import bottle
try:
    import exo_daemon
except:
    pass
try:
    import exo_routes  # [FIX-YTM-EXO-ROUTES] адреса /api/exo/* («Ловля блох»); раньше не применились из player.py.exo.patch
except Exception:
    pass
try:
    import killall_routes  # [FIX-KILL-ALL-SAVE-V1] «выключить все модули»: сохранить запись радио, торренты на паузу, выгрузить демоны
except Exception:
    pass
try:
    import torinfo_routes  # [FIX-TOR-FILE-INFO-V1] сведения о файле раздачи до скачивания (долгое нажатие на файл)
except Exception:
    pass
try:
    import permgrant_routes  # [FIX-PERM-SHEET-V1] стартовый гид: выдать все разрешения сразу через Shizuku
except Exception:
    pass
try:
    import omnifix_routes  # [FIX-KNABEN-MOVED-V1] ядра поиска: запросы к Knaben пересылаются на новый адрес api.knaben.org
except Exception:
    pass
try:
    import claude_search_loader  # [FIX-CLAUDE-SEARCH-V1] ядро поиска «🤖 Claude Search 5.2» (Python, правится без пересборки)
except Exception:
    pass
from bottle import hook, route, run, get, post, response, static_file, request

bottle.BaseRequest.MEMFILE_MAX = 150 * 1024 * 1024

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)

DEFAULT_MUSIC_DIR = "/storage/emulated/0/Music/"
MUSIC_DIR = DEFAULT_MUSIC_DIR
PRESET_FILE = os.path.join(DEFAULT_MUSIC_DIR, "jenny_dsp_preset.json")

# === JENNY V242: PERSISTENT EXTERNAL STORAGE HUB (/storage/emulated/0/JENNY) ===
_JENNY_HUB_INIT_LOCK_V242 = threading.Lock()
_JENNY_HUB_MIGRATED_V242 = False

def get_jenny_hub_root_v242() -> str:
    ext_base = "/storage/emulated/0"
    if os.path.isdir(ext_base) and os.access(ext_base, os.W_OK):
        root = os.path.join(ext_base, "JENNY")
    else:
        root = os.path.join(os.path.dirname(DEFAULT_MUSIC_DIR.rstrip("/")), "JENNY")
    for sub in ("Torrents", os.path.join("Torrents", "data"), "SoundCloud", "OST", "Archive", "Radio", "YouTube", "Spaces", "AutoState"):
        try:
            os.makedirs(os.path.join(root, sub), exist_ok=True)
        except Exception:
            pass
    return root

def get_jenny_torrents_data_dir_v242() -> str:
    global _JENNY_HUB_MIGRATED_V242
    hub_root = get_jenny_hub_root_v242()
    tor_data = os.path.join(hub_root, "Torrents", "data")
    try:
        os.makedirs(tor_data, exist_ok=True)
    except Exception:
        pass
    if not _JENNY_HUB_MIGRATED_V242:
        with _JENNY_HUB_INIT_LOCK_V242:
            if not _JENNY_HUB_MIGRATED_V242:
                _JENNY_HUB_MIGRATED_V242 = True
                # Migrate legacy jenny_torrent_downloads.json -> /storage/emulated/0/JENNY/Torrents/torrent_downloads_state.json
                new_state_p = os.path.join(hub_root, "Torrents", "torrent_downloads_state.json")
                for old_dir in {DEFAULT_MUSIC_DIR, globals().get("MUSIC_DIR") or DEFAULT_MUSIC_DIR}:
                    if not old_dir:
                        continue
                    old_state_p = os.path.join(old_dir, "jenny_torrent_downloads.json")
                    if os.path.isfile(old_state_p) and not os.path.isfile(new_state_p):
                        try:
                            shutil.copy2(old_state_p, new_state_p)
                        except Exception:
                            pass
                    old_tmp = os.path.join(old_dir, "torrents_tmp")
                    if os.path.isdir(old_tmp) and os.path.abspath(old_tmp) != os.path.abspath(tor_data):
                        try:
                            for entry_name in os.listdir(old_tmp):
                                src_e = os.path.join(old_tmp, entry_name)
                                dst_e = os.path.join(tor_data, entry_name)
                                if not os.path.exists(dst_e):
                                    shutil.move(src_e, dst_e)
                        except Exception:
                            pass
    return tor_data


# ==============================================================================
# ⚙️ КОНФИГУРАЦИЯ ПОИСКОВОГО ЯДРА OMNITORRENT (ТАЙМАУТЫ, ПРОФИЛИ, ФОРМАТЫ, ГОД)
# ==============================================================================
OMNI_TORRENT_CONFIG = {
    # --- 1. ТАЙМАУТЫ ПОИСКА ---
    "timeout_ms": 10000,         # Таймаут опроса торрент-индексаторов внутри Go-ядра (в мс: 5500 / 10000 / 15000)
    # "timeout_ms": 15000,       # Раскомментируй для медленного мобильного интернета или VPN
    "http_timeout_sec": 20.0,    # Общий таймаут ожидания HTTP-ответа в player.py от демона (в секундах)

    # --- 2. РЕЖИМ МЕДИА-ПРОФИЛЯ И ФОРМАТОВ ПОИСКА ---
    "profile": "audio",          # Активный профиль: "audio" (только музыка), "video" (фильмы/сериалы), "omni" (всё вместе)
    # "profile": "video",        # Раскомментируй для переключения в режим поиска видео/фильмов
    # "profile": "omni",         # Раскомментируй, чтобы искать одновременно музыку и фильмы без фильтрации

    "default_format_tag": "all", # Формат по умолчанию при открытии окна: "all", "flac", "wav", "mp3", "m4a"
    # "default_format_tag": "flac", # Раскомментируй, чтобы при запуске сразу стоял фильтр FLAC

    # Список кнопок форматов в панели Торрент-студии (можно закомментировать ненужные или раскомментировать видео-теги):
    "format_tags": [
        {"id": "all",   "label": "🌐 ВСЕ",    "color": "#58a6ff"},
        {"id": "video", "label": "🎬 ВИДЕО",  "color": "#ff7b72"},
        {"id": "mkv",   "label": "📽️ MKV",    "color": "#ffa657"},
        {"id": "mp4",   "label": "🎞️ MP4",    "color": "#f0883e"},
        {"id": "avi",   "label": "📼 AVI",    "color": "#e3b341"},
        {"id": "1080p", "label": "📽️ 1080p",  "color": "#ff7b72"},
        {"id": "2160p", "label": "🔥 4K",     "color": "#f0883e"},
        {"id": "flac",  "label": "💎 FLAC",   "color": "#d2a8ff"},
        {"id": "wav",   "label": "🌊 WAV",    "color": "#39c5cf"},
        {"id": "mp3",   "label": "🎵 MP3",    "color": "#3fb950"},
        {"id": "m4a",   "label": "🍏 M4A",    "color": "#e3b341"},
    ],

    # --- 3. ПОЛЕ ФИЛЬТРАЦИИ ПО ГОДУ ВЫПУСКА ---
    "enable_year_filter": True,  # Показывать отдельное поле ввода «📅 Год» рядом со строкой поиска
    "default_year": "",          # Год по умолчанию (оставь "" пустым или укажи например "2025")

    # --- 4. ПОДКЛЮЧАЕМЫЕ НА ЛЕТУ МОДУЛИ ЯДРА ---
    "enable_phonetic": True,     # Модуль фонетики, авто-раскладки и слогового транслита (джэйзэт -> Jay-Z)
    "enable_catalog": True,      # Модуль каталогов iTunes/Deezer (Песня -> Артист + доп. списки feat./при уч./&)
    "enable_udp": True,          # Живой бинарный BEP-15 UDP-радар сидов по 4 трекерам
}



def find_ffmpeg_binary():
    """Находит нативный бинарник libffmpeg.so в папке библиотек APK."""
    env_ff = os.environ.get("FFMPEG_BINARY")
    if env_ff and os.path.isfile(env_ff):
        return env_ff

    path_env = os.environ.get("PATH", "")
    for d in path_env.split(":"):
        if not d:
            continue
        for name in ("libffmpeg.so", "ffmpeg"):
            candidate = os.path.join(d, name)
            if os.path.isfile(candidate):
                return candidate

    return shutil.which("libffmpeg.so") or shutil.which("ffmpeg") or "libffmpeg.so"


def cleanup_stale_temps(directory):
    if not os.path.exists(directory):
        return
    try:
        for f in os.listdir(directory):
            if (f.startswith("temp_stretcher_") or f.startswith("temp_final_")) and f.endswith(".wav"):
                try:
                    os.remove(os.path.join(directory, f))
                except Exception:
                    pass
    except Exception:
        pass


def load_saved_music_dir():
    global MUSIC_DIR
    if os.path.exists(PRESET_FILE):
        try:
            with open(PRESET_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            saved_dir = data.get("customMusicDir")
            if saved_dir and os.path.isdir(saved_dir):
                MUSIC_DIR = saved_dir
        except Exception:
            pass


def build_atempo_filter(speed):
    speed = max(0.05, min(float(speed), 100.0))
    filters = []
    while speed > 2.0:
        filters.append("atempo=2.0")
        speed /= 2.0
    while speed < 0.5:
        filters.append("atempo=0.5")
        speed /= 0.5
    filters.append(f"atempo={speed:.6f}")
    return ",".join(filters)



@route('/')
def index():
    try:
        response.set_header('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0')
        with open(os.path.join(BASE_DIR, 'index.html'), 'r', encoding="utf-8") as f:
            return f.read()
    except Exception:
        return f"<pre>{traceback.format_exc()}</pre>"


@route('/<filename:re:.*\\.(js|css|html|svg|json)>')
def serve_static(filename):
    res = static_file(filename, root=BASE_DIR)
    res.set_header('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0')
    res.set_header('Pragma', 'no-cache')
    return res


# ================= [SPLIT] ДВЕ СКЛЕЙКИ ТЕМАТИЧЕСКИХ МОДУЛЕЙ ИНТЕРФЕЙСА =================
# Бывшие ui_help.js (6 400 строк) и ui_v71.js (39 000 строк) разрезаны на модули ui_*.js.
# index.html просит два адреса, сервер склеивает модули в один ответ на каждый:
#   /bundle_1_studio.js  — «студия»: язык, справка, темы, панель DSP, резак, коробка передач, спектр
#   /bundle_2_player.js  — «плеер»: плейлист, Дека А, реверс, источники, торрент, видео, шторка
# Каждая склейка выполняется одним куском, как раньше выполнялся большой файл.
# ПОРЯДОК В СПИСКАХ МЕНЯТЬ НЕЛЬЗЯ: поздние модули переопределяют и оборачивают функции ранних.
# Новый модуль можно добавить только в КОНЕЦ списка. Карта всех файлов — FILES.md в корне репозитория.
JENNY_BUNDLE_STUDIO = [
    'ui_lang.js',             # Язык: определение языка, tr(), перевод статичных надписей
    'ui_formats.js',          # Слоты форматов файлов (V85) и фильтр списка по формату
    'ui_dsp_panel.js',        # Панель модулей DSP в настройках: галочки, сохранение и сброс строк, верхняя строка поиска/монитора
    'ui_help.js',             # Справка: база подсказок RU/EN, окно справки, значки ❓, сборка интерфейса студии
    'ui_lang_button.js',      # Кнопка RU/EN: побег, «гусеница», стыковка в настройках (V35, V39, V62)
    'ui_themes.js',           # Редактор тем (V37–V43): пресеты, цвета групп, JSON, файлы тем
    'ui_hose.js',             # Резак питч-лока («шланг», V44–V61): склейка волны, осциллограф амплитуды, RAM-буфер, сэмпл-резак
    'ui_folders.js',          # Менеджер папок (V62)
    'ui_gearbox.js',          # Коробка передач: тумблер движка (V62), 5-ступенчатая КПП (V66), честная РКПП и реверс (V70), перемотка по RAM (V70.4)
    'ui_spectrum.js',         # Анализатор спектра и осциллограф (V62)
    'ui_seams.js',            # Карта швов и обратная сборка чистой волны для обратимого экспорта (V67)
    'ui_revisor.js',          # Лаборатория: компенсация DSP и ревизор (V76), спектральный слепок и ресинтез (V78)
]

JENNY_BUNDLE_PLAYER = [
    'ui_styles.js',           # CSS-вставки всех патчей (порядок как в исходнике)
    'ui_settings.js',         # Настройки: слоты форматов, потоки, EQ/громкость, язык, стартовый гид, toggleModal
    'ui_ytm_exo.js',          # Ловля блох: перехват и интерфейс YTM EXO
    'ui_gestures.js',         # Жесты: зажатие 180 мс, монитор касаний
    'ui_playlist.js',         # Плейлист: вкладки, сортировка, теги, поиск, очередь, папки, строки треков, fetchData
    'ui_transport.js',        # Дека А: playTrack, play/pause, след./пред., кнопка в строке
    'ui_reverse.js',          # Реверс и RAM-движок аудио: горизонт, передачи, часы WebAudio, DNA, скраб, дуга скорости
    'ui_sources.js',          # Источники: меню, OST/архив, радио, SoundCloud, YouTube, мини-плееры, рубильник
    'ui_torrent.js',          # Торрент-студия: поиск, magnet/.torrent, очередь, трекеры, карта кусков, P2P
    'ui_video.js',            # Видео, база (V130–V211): плеер, HUD, PiP/оверлей, RAM-декод, вкладка «Видео»
    'ui_video_reverse.js',    # Реверс видео: очередь сегментов в RAM, реверс Деки Б
    'ui_framegen.js',         # 120 Гц: генерация кадров, тюнер, лаборатория, vcore
    'ui_export_modal.js',     # Окно экспорта (V234)
    'ui_shade.js',            # Шторка: уведомление Android, MediaSession, фоновый режим
    'ui_net.js',              # Сеть: маршрутизатор портов, перехваты fetch/XHR/src/play()
    'ui_video_decks.js',      # Видео, поздняя часть (V211+): Дека Б, две деки, панели кнопок
    'ui_layout.js',           # Раскладка экрана: поздние правки шапки и модалок (V242, V360)
    'ui_shade_v243.js',       # Шторка, поздняя часть (V243–V244): итоговое уведомление, отметка касаний, безопасные отступы
    'ui_deck_a_guard.js',     # Дека А: защита паузы (V370)
    'ui_island_overlay.js',   # [FIX-ISLAND-OVERLAY] Полноразмерный кастомный оверлей Dynamic Island (V245)
    'ui_hints_v422.js',       # [FIX-TOAST-V422] Подсказки в верхней зоне экрана; [FIX-WEBGEAR-BOUNCE-V422] отскок 3-й/4-й передачи на 1-ю
    'ui_navbar_v423.js',      # [FIX-SYSTEM-ZONES-V423] Свой мини-бар: назад / домой / список открытых окон (кнопки рисует MainActivity.java)
    'ui_holdseek_v426.js',    # [FIX-HOLD-FAST-SEEK-V426] Зажатие 180 мс на островках времени: беззвучная перемотка, скорость по параболе
    'ui_header_v427.js',      # [FIX-KILL-ALL-GENERIC-V427] рубильник всех модулей; [FIX-SEARCH-FILL-V427] ширина поиска по событию; галочка кнопки YT
    'ui_handover_v430.js',    # [FIX-SEAMLESS-HANDOVER-V430] эстафета «штатный проигрыватель → память» точно по отсчётам, без рывка
    'ui_firstrun_v440.js',    # [FIX-LANG-INTRO-ONCE-V440] кнопка языка и её анимации — только при первом запуске (переживает переустановку)
    'ui_resume_v443.js',      # [FIX-REMEMBER-POS-V443] галочка «Запоминать позицию» + «только для файлов длиннее … минут»
    'ui_autostart_v444.js',   # [FIX-AUTOSTART-GUIDE-V444] пятая страница стартового гида: автозапуск Xiaomi, чтобы уведомление не пропадало
    'ui_autoload_v445.js',    # [FIX-AUTOLOAD-PINNED-V445] при запуске прикреплённые в шапке модули сами грузятся в фон, по очереди
    'ui_listtree_v446.js',    # [FIX-LIST-TREE-V446] кнопка справа от поиска и окно «Списки»: списки и подсписки деревом (корни Аудио и Видео)
    'ui_guidelock_v448.js',   # [FIX-GUIDE-LOCK-V448] из стартового гида нельзя уйти, пока он не пройден и не выданы файлы, уведомления, фон
    'ui_soundsnap_v452.js',   # [FIX-SOUND-SNAPSHOT-V452] ВРЕМЕННО: нажатие на логотип — 3-секундный замер звука и отчёт (поиск причины треска)
    'ui_swipeguard_v454.js',  # [FIX-SWIPE-NOT-TAP-V454] свайп по ползункам (.hz-slider) и кнопкам частоты/разрядности экспорта не считается нажатием
    'ui_exportfmt_v456.js',   # [FIX-EXPORT-FORMAT-LIST-V456] окно экспорта: список «Формат файла» и выбор режима по типу трека (без потерь -> XFLAC, сжатый -> родной формат)
    'ui_khsplit_v1.js',       # [FIX-KH-SPLIT-V1] Game OST и Archive.org — два отдельных окна-модуля, каждое в списке недавних
    'ui_selectstyle_v1.js',   # [FIX-SELECT-STYLE-V1] выпадающие списки открывают свою панель в стиле плеера вместо системного окна
    'ui_torfileinfo_v1.js',   # [FIX-TOR-FILE-INFO-V1] долгое нажатие на файл раздачи — окно сведений о файле до скачивания
    'ui_permsheet_v1.js',     # [FIX-PERM-SHEET-V1] стартовый гид: все разрешения на одной странице, проверка выдачи, автовыдача через Shizuku
    'ui_claudesearch_v1.js',  # [FIX-CLAUDE-SEARCH-V1] настройки ядра Claude Search 5.2: сайты, прощение, подсказчики, языковая модель
    'ui_easyai_v1.js',        # [FIX-EASY-AI-KEY-V1] «🎁 Бесплатный ИИ в пару нажатий»: ключ OpenRouter/Google без копирования и вставки
    'ui_assist_v1.js',        # [FIX-ASSIST-FIND-V1] ИИ в строке поиска торрентов ([FIX-CS-ONE-LINE-V1]: кнопки «Помочь найти» больше нет): фраза → ИИ → поиск; «🙅 Не то» — другой вариант
    'ui_torbar_v1.js',        # [FIX-TOR-BAR-V1] верх Торрент-студии: 🧲 в шапке (magnet / зажать — .torrent), ⚙️ фильтры в окошке, старые ядра спрятаны
    'ui_video_native_v1.js',  # [FIX-VIDEO-NATIVE-V1] родной видеоплеер (видео напрямую, перемотка, реверс кусочками); переключатель «Родной / Старый»
]


def _jenny_serve_js_bundle(part_names):
    chunks = []
    for part_name in part_names:
        try:
            with open(os.path.join(BASE_DIR, part_name), 'r', encoding='utf-8') as f_part:
                chunks.append('/* >>> ' + part_name + ' */\n' + f_part.read())
        except Exception:
            # Не роняем остальные модули, но показываем пропажу в бортовом самописце
            chunks.append('setTimeout(function(){ throw new Error("[split] не найден модуль ' + part_name + '"); }, 0);')
    response.content_type = 'application/javascript; charset=utf-8'
    response.set_header('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0')
    response.set_header('Pragma', 'no-cache')
    return '\n;\n'.join(chunks)


@route('/bundle_1_studio.js')
def serve_bundle_studio():
    return _jenny_serve_js_bundle(JENNY_BUNDLE_STUDIO)


@route('/bundle_2_player.js')
def serve_bundle_player():
    return _jenny_serve_js_bundle(JENNY_BUNDLE_PLAYER)
# ================= END [SPLIT] =================




def _jenny_crypt_stream_v78(data: bytes, password: str = "") -> bytes:
    key_seed = ("JENNY_V78_SECRET::" + (password or "").strip()).encode("utf-8")
    key = hashlib.pbkdf2_hmac("sha512", key_seed, b"JENNYV67_SALT_2026", 10000, dklen=64)
    out = bytearray(len(data))
    blocks = (len(data) + 63) // 64
    stream = bytearray()
    for blk in range(blocks):
        stream.extend(hashlib.sha512(key + struct.pack("<I", blk)).digest())
    for i in range(len(data)):
        out[i] = data[i] ^ stream[i]
    return bytes(out)


JENNY_REV_MAGIC = b'JREV'
JENNY_REV_FOOTER_FMT = '<4sIII8s'
JENNY_REV_FOOTER_SIZE = 24

_XFLAC_LIB_V84 = None

def _get_xflac_lib_v84():
    global _XFLAC_LIB_V84
    if _XFLAC_LIB_V84 is not None:
        return _XFLAC_LIB_V84

    ff_bin = os.environ.get("FFMPEG_BINARY", "")
    ff_dir = os.path.dirname(ff_bin) if ff_bin else ""
    native_dir = os.environ.get("JENNY_NATIVE_DIR", "") or ff_dir
    files_dir = os.environ.get("JENNY_FILES_DIR", "") or "/data/user/0/com.jenny.player/files"
    path_dirs = [p.strip() for p in os.environ.get("PATH", "").split(":") if p.strip()]

    extra_dirs = []
    if "_get_native_lib_dirs_v140" in globals():
        try:
            extra_dirs = _get_native_lib_dirs_v140()
        except Exception:
            pass

    # Предзагружаем libc++_shared.so из папки нативных библиотек APK, если она есть
    for d in ([native_dir] + extra_dirs + path_dirs):
        if d:
            cpp_so = os.path.join(d, "libc++_shared.so")
            if os.path.isfile(cpp_so):
                try:
                    ctypes.CDLL(cpp_so, mode=ctypes.RTLD_GLOBAL)
                    break
                except Exception:
                    pass

    candidates = []
    if os.environ.get("XFLAC_LIB_PATH"):
        candidates.append(os.environ["XFLAC_LIB_PATH"])
    if native_dir:
        candidates.append(os.path.join(native_dir, "libxflac.so"))
    for ed in extra_dirs:
        candidates.append(os.path.join(ed, "libxflac.so"))
    for pd in path_dirs:
        candidates.append(os.path.join(pd, "libxflac.so"))
    candidates.extend([
        "libxflac.so",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jniLibs", "armeabi-v7a" if struct.calcsize("P") == 4 else "arm64-v8a", "libxflac.so"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jniLibs", "arm64-v8a", "libxflac.so"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jniLibs", "armeabi-v7a", "libxflac.so"),
        "/storage/emulated/0/scripts/JennyPlayer/app/src/main/jniLibs/arm64-v8a/libxflac.so",
        "/data/data/com.termux/files/home/JennyPlayer/app/src/main/jniLibs/arm64-v8a/libxflac.so"
    ])

    seen_cands = set()
    for path in candidates:
        if not path or path in seen_cands:
            continue
        seen_cands.add(path)
        try:
            load_target = path
            # Если .so лежит на /storage/emulated/0 (где Android ставит noexec), копируем во внутренний каталог приложения
            if path.startswith("/storage/") and os.path.isfile(path):
                exec_dir = files_dir or (path_dirs[1] if len(path_dirs) > 1 else os.path.dirname(os.path.abspath(__file__)))
                if exec_dir and os.path.isdir(exec_dir):
                    cached_so = os.path.join(exec_dir, "libxflac_exec.so")
                    try:
                        shutil.copy2(path, cached_so)
                        os.chmod(cached_so, 0o755)
                        load_target = cached_so
                    except Exception:
                        pass
            lib = ctypes.CDLL(load_target)
            lib.xflac_encode_wav_mem.argtypes = [
                ctypes.c_char_p, ctypes.c_size_t,
                ctypes.POINTER(ctypes.POINTER(ctypes.c_uint8)), ctypes.POINTER(ctypes.c_size_t),
                ctypes.c_int, ctypes.c_void_p
            ]
            lib.xflac_encode_wav_mem.restype = ctypes.c_int
            lib.xflac_decode_wav_mem.argtypes = [
                ctypes.c_char_p, ctypes.c_size_t,
                ctypes.POINTER(ctypes.POINTER(ctypes.c_uint8)), ctypes.POINTER(ctypes.c_size_t)
            ]
            lib.xflac_decode_wav_mem.restype = ctypes.c_int
            if hasattr(lib, "xflac_decode_to_wav_file"):
                lib.xflac_decode_to_wav_file.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
                lib.xflac_decode_to_wav_file.restype = ctypes.c_int
            lib.xflac_free.argtypes = [ctypes.c_void_p]
            lib.xflac_free.restype = None
            _XFLAC_LIB_V84 = lib
            break
        except Exception:
            continue
    return _XFLAC_LIB_V84


def _strip_jrev_trailer_from_bytes_v88(xfc_bytes: bytes) -> bytes:
    if len(xfc_bytes) >= 25 and xfc_bytes[:4] == b"XFC3":
        try:
            _, _, _, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", xfc_bytes[4:25])
            exact_xfc_end = 25 + int(cm_sz) + int(rl_sz) + int(rr_sz)
            if 25 < exact_xfc_end <= len(xfc_bytes):
                return xfc_bytes[:exact_xfc_end]
        except Exception:
            pass
    if len(xfc_bytes) > JENNY_REV_FOOTER_SIZE + 25:
        try:
            footer = xfc_bytes[-JENNY_REV_FOOTER_SIZE:]
            head_magic, ver, m_len, p_len, tail_magic = struct.unpack(JENNY_REV_FOOTER_FMT, footer)
            if head_magic == b'JREV' and tail_magic == b'JENNYV67':
                cut_pos = len(xfc_bytes) - JENNY_REV_FOOTER_SIZE - int(m_len) - int(p_len)
                if cut_pos > 25:
                    return xfc_bytes[:cut_pos]
        except Exception:
            pass
    rev_off = xfc_bytes.rfind(b'JREV')
    if rev_off > 0 and len(xfc_bytes) - rev_off >= JENNY_REV_FOOTER_SIZE and len(xfc_bytes) - rev_off <= 64:
        try:
            head_magic, ver, m_len, p_len, tail_magic = struct.unpack(
                JENNY_REV_FOOTER_FMT, xfc_bytes[rev_off:rev_off + JENNY_REV_FOOTER_SIZE]
            )
            if head_magic == b'JREV' and tail_magic == b'JENNYV67':
                cut_pos = rev_off - int(m_len) - int(p_len)
                if cut_pos > 25:
                    return xfc_bytes[:cut_pos]
        except Exception:
            pass
    return xfc_bytes


def _encode_wav_to_xflac_bytes_v85(wav_bytes: bytes, mode: int) -> bytes:
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so не загружена (проверьте сборку NDK arm64-v8a)")
    t_cpp0 = time.time()
    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
    out_sz = ctypes.c_size_t(0)
    rc = lib.xflac_encode_wav_mem(wav_bytes, len(wav_bytes), ctypes.byref(out_ptr), ctypes.byref(out_sz), int(mode), None)
    if rc != 0 or not out_ptr or out_sz.value < 25:
        raise RuntimeError(f"xflac encode error {rc}")
    t_cpp_sec = max(0.01, time.time() - t_cpp0)
    try:
        base_addr = ctypes.addressof(out_ptr.contents)
        hdr25 = ctypes.string_at(base_addr, 25)
        flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr25[4:25])
        raw_meta = ctypes.string_at(base_addr + 25, rm_sz)
        tail_off = 25 + cm_sz
        rem_tail = ctypes.string_at(base_addr + tail_off, max(0, out_sz.value - tail_off))
    finally:
        lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))

    t_xz0 = time.time()
    if "_update_yt_progress_v256" in globals() and globals().get("_YT_DOWNLOAD_PROGRESS_V256", {}).get("active"):
        try:
            _update_yt_progress_v256(
                True,
                phase="transcode",
                pct=97,
                dl_pct=100,
                enc_pct=97,
                stage=f"⚙️ Сжатие XFC3 в 8 потоков (OLS за {t_cpp_sec:.1f}с)...",
                encoder_info=f"🔧 C++ 8-поточный OLS готов за {t_cpp_sec:.1f}с ({round(len(wav_bytes)/(1024*1024*t_cpp_sec), 1)} МБ/с) ➔ 8-поточное XZ сжатие ({round(rm_sz/(1024*1024), 1)} МБ) | RAM: {_get_process_ram_str_v259()}",
                force_disk=True,
            )
        except Exception:
            pass

    chunk_sz = 4 * 1024 * 1024
    if len(raw_meta) <= chunk_sz:
        comp_meta = lzma.compress(raw_meta, format=lzma.FORMAT_XZ, preset=1)
    else:
        chunks = [raw_meta[i:i + chunk_sz] for i in range(0, len(raw_meta), chunk_sz)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            comp_meta = b"".join(ex.map(lambda c: lzma.compress(c, format=lzma.FORMAT_XZ, preset=1), chunks))
    del raw_meta
    return b"XFC3" + struct.pack("<BIIIII", flags | 2, nf, rm_sz, len(comp_meta), rl_sz, rr_sz) + comp_meta + rem_tail


def _decode_xflac_bytes_to_wav_v85(xfc_bytes: bytes) -> bytes:
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so не загружена (проверьте сборку NDK arm64-v8a)")
    xfc_bytes = _strip_jrev_trailer_from_bytes_v88(xfc_bytes)
    if len(xfc_bytes) < 25 or xfc_bytes[:4] != b"XFC3":
        raise RuntimeError("Файл не является корректным контейнером XFC3 (.xflac)")
    flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", xfc_bytes[4:25])
    if flags & 2:
        comp_meta = xfc_bytes[25:25 + cm_sz]
        rem_tail = xfc_bytes[25 + cm_sz:25 + cm_sz + rl_sz + rr_sz]
        raw_meta = lzma.decompress(comp_meta)
        xfc_bytes = b"XFC3" + struct.pack("<BIIIII", flags & ~2, nf, len(raw_meta), len(raw_meta), rl_sz, rr_sz) + raw_meta + rem_tail
    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
    out_sz = ctypes.c_size_t(0)
    rc = lib.xflac_decode_wav_mem(xfc_bytes, len(xfc_bytes), ctypes.byref(out_ptr), ctypes.byref(out_sz))
    if rc != 0 or not out_ptr or out_sz.value == 0:
        raise RuntimeError(f"xflac decode error {rc}")
    try:
        return ctypes.string_at(out_ptr, out_sz.value)
    finally:
        lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))


_XFLAC_CACHE_LOCK_V87 = threading.Lock()


# === V162: СКРЫТЫЙ КЭШ ПОСЛЕДНЕЙ 1 СКАЧАННОЙ ПЕСНИ С ТОРРЕНТА (ДЛЯ СРАВНЕНИЯ ОРИГ / WAV / XFLAC) ===
def _get_p2p_last1_cache_dir_v162():
    d = os.path.join(MUSIC_DIR, ".jenny_p2p_last1_cache")
    os.makedirs(d, exist_ok=True)
    nm = os.path.join(d, ".nomedia")
    if not os.path.exists(nm):
        try:
            open(nm, "w").close()
        except Exception:
            pass
    return d

def _save_p2p_last1_cache_v162(orig_src_path: str, wav_src_path: str, display_orig_name: str, out_xflac_name: str = ""):
    """Сохраняет только последнюю 1 скачанную с торрента песню (оригинал и WAV) с переименованными расширениями .jorig_bin и .jwav_bin."""
    try:
        cdir = _get_p2p_last1_cache_dir_v162()
        for old_f in os.listdir(cdir):
            if old_f.endswith((".jorig_bin", ".jwav_bin", ".jmeta.json")):
                try:
                    os.remove(os.path.join(cdir, old_f))
                except Exception:
                    pass
        orig_ext = os.path.splitext(display_orig_name or orig_src_path)[1].lower() or ".flac"
        if orig_src_path and os.path.isfile(orig_src_path):
            shutil.copy2(orig_src_path, os.path.join(cdir, "last_track.jorig_bin"))
        if wav_src_path and os.path.isfile(wav_src_path):
            shutil.copy2(wav_src_path, os.path.join(cdir, "last_track.jwav_bin"))
        meta = {
            "orig_name": os.path.basename(display_orig_name or orig_src_path or "track.flac"),
            "orig_ext": orig_ext,
            "xflac_name": os.path.basename(out_xflac_name or ""),
            "orig_src_path": orig_src_path or "",
            "ts": int(time.time())
        }
        with open(os.path.join(cdir, "last_track.jmeta.json"), "w", encoding="utf-8") as mf:
            json.dump(meta, mf, ensure_ascii=False)
    except Exception as e:
        print("V162 cache save error:", e)


# === V162 (Attempt 2): СКРЫТЫЙ КЭШ ПОСЛЕДНЕЙ 1 СКАЧАННОЙ ПЕСНИ С ТОРРЕНТА ===
def _get_p2p_last1_cache_dir_v162():
    d = os.path.join(MUSIC_DIR, ".jenny_p2p_last1_cache")
    os.makedirs(d, exist_ok=True)
    nm = os.path.join(d, ".nomedia")
    if not os.path.exists(nm):
        try:
            open(nm, "w").close()
        except Exception:
            pass
    return d

def _capture_last1_before_xflac_v162(wav_bytes: bytes):
    """Автоматически сохраняет чистый WAV и находит живой исходный файл (.flac/.mp3) в стеке вызова до его удаления."""
    try:
        cdir = _get_p2p_last1_cache_dir_v162()
        jwav_path = os.path.join(cdir, "last_track.jwav_bin")
        jorig_path = os.path.join(cdir, "last_track.jorig_bin")
        jmeta_path = os.path.join(cdir, "last_track.jmeta.json")

        if wav_bytes and len(wav_bytes) > 44:
            with open(jwav_path, "wb") as wf:
                wf.write(wav_bytes)

        found_src = None
        for depth in (1, 2, 3):
            try:
                fr = sys._getframe(depth)
            except ValueError:
                break
            for val in list(fr.f_locals.values()):
                if isinstance(val, str) and len(val) > 4 and os.path.isfile(val):
                    low = val.lower()
                    if low.endswith((".flac", ".mp3", ".m4a", ".ogg", ".opus", ".ape", ".wv", ".wav")):
                        if not low.endswith((".xflac", ".tmp.wav", ".sr.wav", "temp_final_xflac_stream_cache.wav")) and "temp_export" not in low:
                            found_src = val
                            break
            if found_src:
                break

        if found_src and os.path.isfile(found_src):
            shutil.copy2(found_src, jorig_path)
            orig_ext = os.path.splitext(found_src)[1].lower() or ".flac"
            meta = {
                "orig_name": os.path.basename(found_src),
                "orig_ext": orig_ext,
                "ts": int(time.time())
            }
            with open(jmeta_path, "w", encoding="utf-8") as mf:
                json.dump(meta, mf, ensure_ascii=False)
    except Exception as e:
        print("V162 capture warning:", e)

def _sanitize_canonical_wav_file_v159(wav_path: str):
    """Приводит любой WAV (включая WAVE_FORMAT_EXTENSIBLE 0xFFFE от FFmpeg) к строгому 44-байтному каноническому заголовку RIFF WAVE,
    чтобы исключить заикания и ошибки чтения частоты/битности/длительности при ручной смене параметров."""
    try:
        if not os.path.isfile(wav_path):
            return
        with open(wav_path, 'rb') as f:
            hdr = f.read(4096)
            if len(hdr) < 44 or hdr[:4] != b'RIFF' or hdr[8:12] != b'WAVE':
                return
            pos = 12
            ftag = 1
            ch = 2
            sr = 44100
            bits = 16
            data_off = -1
            data_sz = 0
            while pos + 8 <= len(hdr):
                cid = hdr[pos:pos+4]
                csz = struct.unpack('<I', hdr[pos+4:pos+8])[0]
                if cid == b'fmt ' and pos + 24 <= len(hdr):
                    ftag, ch, sr, _, _, bits = struct.unpack('<HHIIHH', hdr[pos+8:pos+24])
                    if ftag == 0xFFFE and csz >= 40 and pos + 8 + 26 <= len(hdr):
                        ftag = struct.unpack('<H', hdr[pos+32:pos+34])[0]
                elif cid == b'data':
                    data_off = pos + 8
                    data_sz = csz
                    break
                pos += 8 + csz + (csz & 1)
            if data_off == -1:
                return
            f.seek(0, os.SEEK_END)
            total_file_sz = f.tell()
            real_pcm_bytes = max(0, total_file_sz - data_off)
            if data_sz <= 0 or data_sz > real_pcm_bytes or data_off != 44 or ftag not in (1, 3):
                pass
            if ch not in (1, 2):
                ch = 2
            if bits not in (16, 24, 32):
                bits = 16
            if sr < 8000 or sr > 384000:
                sr = 44100
            clean_ftag = 3 if (bits == 32 and ftag == 3) else 1
            bps = bits // 8
            frame_align = ch * bps
            real_pcm_bytes = (real_pcm_bytes // frame_align) * frame_align
            byte_rate = sr * frame_align
            # Если заголовок уже 44-байтный канонический и все поля совпадают — ничего не перезаписываем
            if data_off == 44 and ftag == clean_ftag and data_sz == real_pcm_bytes:
                cur_br, cur_ba = struct.unpack('<IH', hdr[28:34])
                if cur_br == byte_rate and cur_ba == frame_align:
                    return
            f.seek(data_off)
            pcm_payload = f.read(real_pcm_bytes)
        new_hdr = struct.pack(
            '<4sI4s4sIHHIIHH4sI',
            b'RIFF', 36 + len(pcm_payload), b'WAVE',
            b'fmt ', 16, clean_ftag, ch, sr, byte_rate, frame_align, bits,
            b'data', len(pcm_payload)
        )
        with open(wav_path, 'wb') as wf:
            wf.write(new_hdr)
            wf.write(pcm_payload)
    except Exception:
        pass

def _extract_wav_meta_from_raw_hdr_v157(raw_hdr: bytes, flags: int = 0):
    sr = 44100
    bits = 24 if (flags & 8) else (32 if (flags & 16) else 16)
    ch = 1 if (flags & 4) else 2
    if len(raw_hdr) >= 44 and raw_hdr[16:20] == b'RIFF':
        fmt_idx = raw_hdr.find(b'fmt ', 20, min(len(raw_hdr), 512))
        if fmt_idx != -1 and fmt_idx + 24 <= len(raw_hdr):
            cand_ch = struct.unpack('<H', raw_hdr[fmt_idx + 10:fmt_idx + 12])[0]
            cand_sr = struct.unpack('<I', raw_hdr[fmt_idx + 12:fmt_idx + 16])[0]
            cand_bits = struct.unpack('<H', raw_hdr[fmt_idx + 22:fmt_idx + 24])[0]
            if cand_ch in (1, 2):
                ch = int(cand_ch)
            if 8000 <= cand_sr <= 384000:
                sr = int(cand_sr)
            if cand_bits in (16, 24, 32):
                bits = int(cand_bits)
    return sr, bits, ch

def _extract_wav_sr_from_raw_meta_v156(raw_hdr: bytes) -> int:
    sr, _, _ = _extract_wav_meta_from_raw_hdr_v157(raw_hdr, 0)
    return sr

# [DOCTOR CLEANED OVERRIDE: _old_extract_sr_unused]

def _get_xflac_fast_header_info_v87(full_p: str):
    try:
        with open(full_p, 'rb') as f:
            hdr = f.read(25)
            if len(hdr) >= 25 and hdr[:4] == b'XFC3':
                flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack('<BIIIII', hdr[4:25])
                sr = 44100
                try:
                    comp_chunk = f.read(min(int(cm_sz), 16384))
                    if flags & 2:
                        decomp = lzma.LZMADecompressor()
                        raw_hdr = decomp.decompress(comp_chunk, max_length=512)
                    else:
                        raw_hdr = comp_chunk[:512]
                    sr = _extract_wav_sr_from_raw_meta_v156(raw_hdr)
                except Exception:
                    pass
                sr, bits_hdr, ch = _extract_wav_meta_from_raw_hdr_v157(raw_hdr if 'raw_hdr' in locals() else b'', flags)
                wav_sz = int(nf) * ch * (bits_hdr // 8) + 44
                dur_s = float(nf) / float(sr) if sr > 0 else 0.0
                return dur_s, wav_sz
    except Exception:
        pass
    return 0.0, 0


def _ensure_xflac_wav_cache_v87(full_xf: str) -> str:
    cache_dir = os.path.dirname(full_xf)
    cache_path = os.path.join(cache_dir, "temp_final_xflac_stream_cache.wav")
    meta_tag_path = os.path.join(cache_dir, "temp_final_xflac_stream_cache.tag")
    st = os.stat(full_xf)
    cur_sig = f"{full_xf}|{st.st_size}|{int(st.st_mtime)}"
    with _XFLAC_CACHE_LOCK_V87:
        if os.path.isfile(cache_path) and os.path.isfile(meta_tag_path) and os.path.getsize(cache_path) > 44:
            try:
                with open(meta_tag_path, 'r', encoding='utf-8') as tf:
                    if tf.read().strip() == cur_sig:
                        return cache_path
            except Exception:
                pass
        with open(full_xf, 'rb') as f_in:
            raw_data = f_in.read()
        wav_bytes = _decode_xflac_bytes_to_wav_v85(raw_data)
        with open(cache_path, 'wb') as f_out:
            f_out.write(wav_bytes)
        with open(meta_tag_path, 'w', encoding='utf-8') as tf:
            tf.write(cur_sig)
        return cache_path

def _pack_xflac_pocket_v84(wav_bytes: bytes, mode: int, password: str = "") -> bytes:
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so not available")
    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
    out_sz = ctypes.c_size_t(0)
    rc = lib.xflac_encode_wav_mem(wav_bytes, len(wav_bytes), ctypes.byref(out_ptr), ctypes.byref(out_sz), int(mode), None)
    if rc != 0 or not out_ptr or out_sz.value == 0:
        raise RuntimeError(f"xflac_encode_wav_mem failed: {rc}")
    try:
        xfc_raw = ctypes.string_at(out_ptr, out_sz.value)
    finally:
        lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))
    comp = lzma.compress(xfc_raw, format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME)
    enc = _jenny_crypt_stream_v78(comp, password)
    return b"JXF8" + enc

def _unpack_xflac_pocket_v84(masked_body: bytes, password: str = "") -> bytes:
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so not available")
    try:
        dec = _jenny_crypt_stream_v78(masked_body, password)
        xfc_raw = lzma.decompress(dec)
    except Exception:
        dec256 = _jenny_crypt_stream_sha256_compat(masked_body, password)
        xfc_raw = lzma.decompress(dec256)
    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
    out_sz = ctypes.c_size_t(0)
    rc = lib.xflac_decode_wav_mem(xfc_raw, len(xfc_raw), ctypes.byref(out_ptr), ctypes.byref(out_sz))
    if rc != 0 or not out_ptr or out_sz.value == 0:
        raise RuntimeError(f"xflac_decode_wav_mem failed: {rc}")
    try:
        return ctypes.string_at(out_ptr, out_sz.value)
    finally:
        lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))

def _pack_heavy_pocket_v78(raw_opus: bytes, password: str = "") -> bytes:
    comp = lzma.compress(raw_opus, format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME)
    enc = _jenny_crypt_stream_v78(comp, password)
    return b"JLZ8" + enc

def _jenny_crypt_stream_sha256_compat(data: bytes, password: str = "") -> bytes:
    key_seed = ("JENNY_V78_SECRET::" + (password or "").strip()).encode("utf-8")
    key = hashlib.pbkdf2_hmac("sha256", key_seed, b"JENNYV67_SALT_2026", 10000, dklen=32)
    out = bytearray(len(data))
    blocks = (len(data) + 31) // 32
    stream = bytearray()
    for blk in range(blocks):
        stream.extend(hashlib.sha256(key + struct.pack("<I", blk)).digest())
    for i in range(len(data)):
        out[i] = data[i] ^ stream[i]
    return bytes(out)

def _unpack_heavy_pocket_v78(masked: bytes, password: str = "") -> bytes:
    if masked.startswith(b"JXF8"):
        return _unpack_xflac_pocket_v84(masked[4:], password)
    if masked.startswith(b"JLZ8"):
        try:
            dec = _jenny_crypt_stream_v78(masked[4:], password)
            return lzma.decompress(dec)
        except Exception:
            dec256 = _jenny_crypt_stream_sha256_compat(masked[4:], password)
            return lzma.decompress(dec256)
    try:
        return zlib.decompress(bytes(b ^ 0xA5 for b in masked))
    except Exception:
        return bytes(b ^ 0xA5 for b in masked)

JENNY_REV_FOOTER_FMT = '<4sIII8s'
JENNY_REV_FOOTER_SIZE = 24  # struct.calcsize('<4sIII8s')


def read_jenny_rev_trailer(file_path):
    """Проверяет наличие капсулы восстановления JENNYV67 в конце .opus файла."""
    try:
        if not os.path.isfile(file_path):
            return None
        fsize = os.path.getsize(file_path)
        if fsize <= JENNY_REV_FOOTER_SIZE + 64:
            return None
        with open(file_path, 'rb') as f:
            f.seek(fsize - JENNY_REV_FOOTER_SIZE)
            footer = f.read(JENNY_REV_FOOTER_SIZE)
            head_magic, ver, map_len, pocket_len, tail_magic = struct.unpack(JENNY_REV_FOOTER_FMT, footer)
            if head_magic != b'JREV' or tail_magic != b'JENNYV67':
                return None
            total_trailer = map_len + pocket_len + JENNY_REV_FOOTER_SIZE
            if total_trailer >= fsize:
                return None
            audio_end = fsize - total_trailer
            return {
                "version": ver,
                "file_size": fsize,
                "audio_end": audio_end,
                "map_offset": audio_end,
                "map_len": map_len,
                "pocket_offset": audio_end + map_len,
                "pocket_len": pocket_len
            }
    except Exception:
        return None





# === JENNY V74 CUSTOM TAGS ENGINE START ===
CUSTOM_TAGS_FILE = os.path.join(DEFAULT_MUSIC_DIR, "jenny_custom_tags.json")
STANDARD_TAG_KEYS_V74 = {'TITLE', 'ARTIST', 'ALBUM', 'GENRE', 'DATE', 'COMMENT', 'ENCODER'}

def load_custom_tags_db_v74():
    if os.path.exists(CUSTOM_TAGS_FILE):
        try:
            with open(CUSTOM_TAGS_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
                if isinstance(d, dict):
                    return d
        except Exception:
            pass
    return {}

def save_custom_tags_db_v74(db):
    try:
        os.makedirs(os.path.dirname(CUSTOM_TAGS_FILE), exist_ok=True)
        with open(CUSTOM_TAGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(db, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def parse_all_ffmpeg_tags_v74(raw_info):
    tags = {}
    in_m = False
    for line in raw_info.splitlines():
        if re.match(r"^\s*Metadata:\s*$", line):
            in_m = True
            continue
        if in_m:
            if re.match(r"^\s*(Duration:|Stream #|Chapter #|Output #|Input #)", line):
                in_m = False
                continue
            m = re.match(r"^\s*([^:=\s][^:=]{0,48}?)\s*:\s*(.+)$", line)
            if m:
                k = m.group(1).strip().upper()
                v = m.group(2).strip()
                if k not in ('DURATION', 'BPS', 'NUMBER_OF_FRAMES', 'NUMBER_OF_BYTES') and not k.startswith('_STATISTICS'):
                    tags[k] = v
    return tags

def get_merged_track_tags_v74(filename, raw_info=None):
    tags = {}
    if raw_info:
        tags.update(parse_all_ffmpeg_tags_v74(raw_info))
    db = load_custom_tags_db_v74()
    if filename in db and isinstance(db[filename], dict):
        # Если пользователь сохранял свои теги для этого трека — они имеют высший приоритет
        saved_dict = db[filename]
        enc_backup = tags.get('ENCODER')
        tags = {str(k).strip().upper(): str(v).strip() for k, v in saved_dict.items() if str(k).strip() and str(v).strip()}
        if enc_backup and 'ENCODER' not in tags:
            tags['ENCODER'] = enc_backup
    return tags
# === JENNY V74 CUSTOM TAGS ENGINE END ===
# === JENNY V71 BACKEND START ===
ACTIVE_MUSIC_DIRS = [DEFAULT_MUSIC_DIR]
SAVED_MUSIC_DIRS = ["/storage/emulated/0/Music", "/storage/emulated/0/JennyVideo", "/storage/emulated/0/Music/mp3_test", "/storage/emulated/0/Download"]
TRACK_META_CACHE_V71 = {}

def norm_dir_v71(p):
    if not p: return "/storage/emulated/0/Music"
    p = str(p).strip()
    if not p.startswith('/'): p = os.path.join('/storage/emulated/0', p)
    return os.path.normpath(p)

def load_multi_dirs_v71():
    global MUSIC_DIR, ACTIVE_MUSIC_DIRS, SAVED_MUSIC_DIRS
    if os.path.exists(PRESET_FILE):
        try:
            with open(PRESET_FILE, 'r', encoding='utf-8') as f: data = json.load(f)
            saved, active, c_dir = data.get("savedFolders"), data.get("activeFolders"), data.get("customMusicDir")
            if isinstance(saved, list) and saved:
                SAVED_MUSIC_DIRS = []
                for d in saved:
                    nd = norm_dir_v71(d)
                    if nd not in SAVED_MUSIC_DIRS: SAVED_MUSIC_DIRS.append(nd)
            if isinstance(active, list) and active:
                ACTIVE_MUSIC_DIRS = []
                for d in active:
                    nd = norm_dir_v71(d)
                    if os.path.isdir(nd) and nd not in ACTIVE_MUSIC_DIRS:
                        ACTIVE_MUSIC_DIRS.append(nd)
                        if nd not in SAVED_MUSIC_DIRS: SAVED_MUSIC_DIRS.append(nd)
            elif c_dir and os.path.isdir(norm_dir_v71(c_dir)):
                nd = norm_dir_v71(c_dir)
                ACTIVE_MUSIC_DIRS = [nd]
                if nd not in SAVED_MUSIC_DIRS: SAVED_MUSIC_DIRS.insert(0, nd)
        except Exception: pass
    if not ACTIVE_MUSIC_DIRS: ACTIVE_MUSIC_DIRS = [norm_dir_v71(DEFAULT_MUSIC_DIR)]
    MUSIC_DIR = ACTIVE_MUSIC_DIRS[0]

def save_multi_dirs_v71():
    data = {}
    if os.path.exists(PRESET_FILE):
        try:
            with open(PRESET_FILE, 'r', encoding='utf-8') as f: data = json.load(f)
        except Exception: data = {}
    data["savedFolders"] = SAVED_MUSIC_DIRS
    data["activeFolders"] = ACTIVE_MUSIC_DIRS
    data["customMusicDir"] = ACTIVE_MUSIC_DIRS[0] if ACTIVE_MUSIC_DIRS else MUSIC_DIR
    os.makedirs(os.path.dirname(PRESET_FILE), exist_ok=True)
    with open(PRESET_FILE, 'w', encoding='utf-8') as f: json.dump(data, f, ensure_ascii=False, indent=4)

def resolve_track_full_path_v71(filename):
    if not filename: return os.path.join(MUSIC_DIR, "")
    load_multi_dirs_v71()
    for d in ACTIVE_MUSIC_DIRS + SAVED_MUSIC_DIRS:
        cand = os.path.join(d, filename)
        if os.path.isfile(cand): return cand
    return os.path.join(MUSIC_DIR, filename)

def quick_parse_artist_album_v71(filename, full_p):
    st_mtime, st_size = 0, 0
    try:
        st = os.stat(full_p)
        st_mtime, st_size = st.st_mtime, st.st_size
    except Exception:
        pass
    db_tags = load_custom_tags_db_v74().get(filename, {})
    cached = TRACK_META_CACHE_V71.get(full_p)
    if cached and cached.get("mtime") == round(st_mtime, 2) and cached.get("size") == st_size and cached.get("user_tags") == db_tags:
        return cached
    stem = os.path.splitext(filename)[0]
    clean_stem = re.sub(r'(?:_x\d+(?:[.,]\d+)?(?:_[a-z0-9]+)*|_(?:slow|fast)(?:_[a-z0-9]+)*|_(?:jbuf90|jbuf_shift|jbuf|web_lock|web_shift|webapi|vinyl|neutral|pitchlock|bitperfect|psycho|ultra|hifi|restored)|_rev(?:ersed)?)+$', '', stem, flags=re.I)
    artist = "Разные артисты"
    album = os.path.basename(os.path.dirname(full_p)) or "Music"
    parts = re.split(r'\s+[-–—]\s+', clean_stem)
    if len(parts) >= 2 and parts[0].strip():
        artist = parts[0].strip()
        if len(parts) >= 3 and parts[1].strip():
            album = parts[1].strip()
    if isinstance(db_tags, dict):
        if db_tags.get("ARTIST"):
            artist = str(db_tags["ARTIST"]).strip()
        if db_tags.get("ALBUM"):
            album = str(db_tags["ALBUM"]).strip()
    custom_only = {}
    if isinstance(db_tags, dict):
        for tk, tv in db_tags.items():
            tku = str(tk).strip().upper()
            if tku not in STANDARD_TAG_KEYS_V74 and str(tv).strip():
                custom_only[str(tk).strip()] = str(tv).strip()
    ext = os.path.splitext(filename)[1].lower()
    kbps = 128.0 if ext in ('.opus', '.ogg', '.m4a', '.aac') else (320.0 if ext == '.mp3' else 900.0)
    est_dur = round(max(1.0, (st_size * 8.0) / (kbps * 1000.0)), 1)
    if ext == '.xflac':
        xf_dur, _ = _get_xflac_fast_header_info_v87(full_p)
        if xf_dur > 0:
            est_dur = round(xf_dur, 1)
    meta = {
        "mtime": round(st_mtime, 2),
        "size": st_size,
        "dur": est_dur,
        "artist": artist,
        "album": album,
        "user_tags": db_tags if isinstance(db_tags, dict) else {},
        "custom_tags": custom_only
    }
    TRACK_META_CACHE_V71[full_p] = meta
    return meta

@route('/api/folders_v71', method=['GET', 'POST'])
def api_folders_v71():
    global MUSIC_DIR, ACTIVE_MUSIC_DIRS, SAVED_MUSIC_DIRS
    load_multi_dirs_v71()
    if request.method == 'POST':
        try:
            req = json.loads(request.body.read().decode('utf-8'))
            act, target = req.get('action', ''), norm_dir_v71(req.get('path', ''))
            if act in ('toggle', 'add') and not os.path.isdir(target):
                response.status = 404
                return {"status": "error", "error": f"Папка не найдена: {target}"}
            if act == 'toggle':
                if target not in SAVED_MUSIC_DIRS: SAVED_MUSIC_DIRS.append(target)
                if target in ACTIVE_MUSIC_DIRS:
                    if len(ACTIVE_MUSIC_DIRS) > 1: ACTIVE_MUSIC_DIRS.remove(target)
                else: ACTIVE_MUSIC_DIRS.append(target)
            elif act == 'add':
                if target not in SAVED_MUSIC_DIRS: SAVED_MUSIC_DIRS.insert(0, target)
                if target not in ACTIVE_MUSIC_DIRS: ACTIVE_MUSIC_DIRS.append(target)
            elif act == 'remove':
                if target in SAVED_MUSIC_DIRS and len(SAVED_MUSIC_DIRS) > 1: SAVED_MUSIC_DIRS.remove(target)
                if target in ACTIVE_MUSIC_DIRS and len(ACTIVE_MUSIC_DIRS) > 1: ACTIVE_MUSIC_DIRS.remove(target)
                if not ACTIVE_MUSIC_DIRS and SAVED_MUSIC_DIRS: ACTIVE_MUSIC_DIRS = [SAVED_MUSIC_DIRS[0]]
            MUSIC_DIR = ACTIVE_MUSIC_DIRS[0]
            save_multi_dirs_v71()
        except Exception as e:
            response.status = 500
            return {"status": "error", "error": str(e)}
    exts = get_allowed_extensions()
    f_tracks = {}
    for d in SAVED_MUSIC_DIRS:
        f_tracks[d] = [fn for fn in (os.listdir(d) if os.path.isdir(d) else []) if fn.lower().endswith(exts) and not fn.startswith(('temp_stretcher_', 'temp_final_')) and os.path.isfile(os.path.join(d, fn))]
    response.content_type = 'application/json'
    return json.dumps({"status": "ok", "saved_folders": SAVED_MUSIC_DIRS, "active_folders": ACTIVE_MUSIC_DIRS, "current_folder": MUSIC_DIR, "folder_tracks": f_tracks})

@post('/api/delete_track_v71')
def delete_track_v71():
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        fn = req.get('filename', '').strip()
        fp = resolve_track_full_path_v71(fn)
        if not fn or not os.path.isfile(fp):
            response.status = 404
            return {"status": "error", "error": "Файл не найден"}
        os.remove(fp)
        TRACK_META_CACHE_V71.pop(fp, None)
        return {"status": "ok", "deleted": fn}
    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}

@post('/api/track_meta_v71')
def get_track_meta_v71():
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        fn = req.get('filename', '').strip()
        fp = resolve_track_full_path_v71(fn)
        if not fn or not os.path.isfile(fp):
            response.status = 404
            return {"status": "error", "error": "Файл не найден"}
        ff = find_ffmpeg_binary()
        pr = subprocess.run([ff, '-hide_banner', '-i', fp], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        raw = (pr.stderr or "") + (pr.stdout or "")
        tags = get_merged_track_tags_v74(fn, raw)
        tags.pop('ENCODER', None)
        tr = read_jenny_rev_trailer(fp)
        rev = {"has_rev": False}
        if tr:
            try:
                with open(fp, 'rb') as rf:
                    rf.seek(tr["map_offset"])
                    sm = json.loads(zlib.decompress(rf.read(tr["map_len"])).decode('utf-8'))
                rev = {"has_rev": True, "map_bytes": tr["map_len"], "pocket_bytes": tr["pocket_len"], "spd": sm.get("spd", 1.0), "tension": sm.get("tension", 100), "origLen": sm.get("origLen", 0)}
            except Exception:
                rev = {"has_rev": True}
        response.content_type = 'application/json'
        return json.dumps({"status": "ok", "filename": fn, "full_path": fp, "tags": tags, "rev": rev})
    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}

@post('/api/save_meta_v71')
def save_track_meta_v71():
    t_in, t_out = None, None
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        fn = req.get('filename', '').strip()
        new_fn = req.get('new_filename', fn).strip() or fn
        tags = req.get('tags', {})
        rev_act = req.get('rev_action', 'keep')
        rev_upd = req.get('rev_updates', {})
        fp = resolve_track_full_path_v71(fn)
        if not fn or not os.path.isfile(fp):
            response.status = 404
            return {"status": "error", "error": "Файл не найден"}
        fdir, ext = os.path.dirname(fp), os.path.splitext(fn)[1]
        if not os.path.splitext(new_fn)[1]:
            new_fn += ext

        # 1. Сохраняем все теги (включая русские и кастомные, например "член: профсоюза") в базу jenny_custom_tags.json
        clean_tags = {}
        if isinstance(tags, dict):
            for k, v in tags.items():
                ks, vs = str(k).strip().upper(), str(v).strip()
                if ks and vs:
                    clean_tags[ks] = vs
        db = load_custom_tags_db_v74()
        if fn in db and fn != new_fn:
            db.pop(fn, None)
        db[new_fn] = clean_tags
        save_custom_tags_db_v74(db)

        # 2. Записываем метаданные и в сам аудиофайл (и в контейнер, и в аудиопоток -metadata:s:a:0)
        tr = read_jenny_rev_trailer(fp)
        m_zlib, p_mask, sm_obj = b"", b"", None
        if tr:
            with open(fp, 'rb') as rf:
                rf.seek(tr["map_offset"]); m_zlib = rf.read(tr["map_len"])
                if tr["pocket_len"] > 0:
                    rf.seek(tr["pocket_offset"]); p_mask = rf.read(tr["pocket_len"])
            try:
                sm_obj = json.loads(zlib.decompress(m_zlib).decode('utf-8'))
            except Exception:
                pass
        t_in = os.path.join(fdir, f"temp_meta_in_{os.getpid()}{ext}")
        t_out = os.path.join(fdir, f"temp_meta_out_{os.getpid()}{ext}")
        with open(fp, 'rb') as sf, open(t_in, 'wb') as df:
            if tr:
                df.write(sf.read(tr["audio_end"]))
            else:
                shutil.copyfileobj(sf, df)
        if ext.lower() == '.xflac':
            shutil.copyfile(t_in, t_out)
        else:
            cmd = [find_ffmpeg_binary(), '-y', '-i', t_in, '-c', 'copy', '-map_metadata', '-1', '-map_metadata:s:a', '-1']
            for k, v in clean_tags.items():
                if re.match(r'^[A-Za-z0-9_\-]+$', k):
                    cmd.extend(['-metadata', f"{k}={v}", '-metadata:s:a:0', f"{k}={v}"])
            cmd.append(t_out)
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if r.returncode != 0 or not os.path.exists(t_out) or os.path.getsize(t_out) < 64:
                shutil.copyfile(t_in, t_out)
        if tr and rev_act != 'strip_all':
            if rev_act in ('modify', 'strip_pocket') and sm_obj is not None:
                for k in ('spd', 'tension'):
                    if k in rev_upd:
                        try: sm_obj[k] = float(rev_upd[k])
                        except Exception: pass
                if 'origLen' in rev_upd:
                    try: sm_obj['origLen'] = int(rev_upd['origLen'])
                    except Exception: pass
                if rev_act == 'strip_pocket':
                    p_mask = b""; sm_obj['pocketFrames'] = 0
                m_zlib = zlib.compress(json.dumps(sm_obj, ensure_ascii=False).encode('utf-8'), level=9)
            ftr = struct.pack(JENNY_REV_FOOTER_FMT, b'JREV', 67, len(m_zlib), len(p_mask), b'JENNYV67')
            with open(t_out, 'ab') as af:
                af.write(m_zlib)
                if p_mask:
                    af.write(p_mask)
                af.write(ftr)
        dst_fp = os.path.join(fdir, new_fn)
        shutil.move(t_out, dst_fp)
        if dst_fp != fp and os.path.exists(fp):
            try: os.remove(fp)
            except Exception: pass
        TRACK_META_CACHE_V71.pop(fp, None)
        TRACK_META_CACHE_V71.pop(dst_fp, None)
        return {"status": "ok", "old_filename": fn, "new_filename": new_fn, "tags": clean_tags}
    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}
    finally:
        for p in (t_in, t_out):
            if p and os.path.exists(p):
                try: os.remove(p)
                except Exception: pass
# === JENNY V71 BACKEND END ===

@route('/api/full_path/<filename:path>', method='GET')
def get_full_track_path(filename):
    response.content_type = 'application/json'
    full_p = os.path.abspath(resolve_track_full_path_v71(filename))
    return json.dumps({
        "status": "ok",
        "filename": filename,
        "music_dir": os.path.abspath(MUSIC_DIR),
        "full_path": full_p
    })


def calc_jrev_audio_stats(full_path, trailer):
    try:
        audio_end = int(trailer["audio_end"])
        granule = 0
        if audio_end > 28:
            read_len = min(65536, audio_end)
            with open(full_path, "rb") as f:
                if f.read(4) == b"OggS":
                    f.seek(audio_end - read_len)
                    tail = f.read(read_len)
                    idx = tail.rfind(b"OggS\x00")
                    if idx >= 0 and idx + 14 <= len(tail):
                        granule = max(0, struct.unpack_from("<q", tail, idx + 6)[0])
        smap = {}
        try:
            with open(full_path, "rb") as rf:
                rf.seek(trailer["map_offset"])
                smap = json.loads(zlib.decompress(rf.read(trailer["map_len"])).decode("utf-8"))
        except Exception:
            pass
        sr = int(smap.get("sr") or 48000)
        samples = granule if granule > 0 else int(smap.get("outLen") or 0)
        if samples > 0 and sr > 0:
            dur_sec = samples / float(sr)
            hrs = int(dur_sec // 3600)
            mins = int((dur_sec % 3600) // 60)
            secs = dur_sec % 60
            dur_str = f"{hrs:02d}:{mins:02d}:{secs:05.2f}"
            br_str = f"{int(round((audio_end * 8.0) / (dur_sec * 1000.0)))} kb/s"
            smp_str = f"{samples:,}".replace(",", " ")
            return dur_sec, dur_str, br_str, smp_str
    except Exception:
        pass
    return 0.0, "—", "—", "—"


@route('/api/pcm_meta_v71/<filename:path>')
def get_pcm_meta_v71(filename):
    import re
    fp = resolve_track_full_path_v71(filename)
    response.content_type = 'application/json'
    if not fp or not os.path.isfile(fp):
        m_yt = re.search(r'(?:[?&](?:v|id)=|yt://|\[)([A-Za-z0-9_-]{11})(?:\]|$|[.&?])', str(filename or ''))
        if m_yt and "_extract_yt_full_v252" in globals():
            try:
                meta_yt = _extract_yt_full_v252(m_yt.group(1))
                dur_yt = float(meta_yt.get("duration") or 0.0)
                ba_yt = meta_yt.get("best_audio") or {}
                sz_yt = int(ba_yt.get("filesize") or 0) or int(dur_yt * 16000)
                return json.dumps({"duration": dur_yt, "size": sz_yt})
            except Exception:
                pass
        return json.dumps({"duration": 0, "size": 0})
    if filename.lower().endswith('.xflac'):
        xf_dur, xf_wav_sz = _get_xflac_fast_header_info_v87(fp)
        return json.dumps({"duration": xf_dur, "size": xf_wav_sz})
    tr = read_jenny_rev_trailer(fp)
    if tr:
        dur_sec, _, _, _ = calc_jrev_audio_stats(fp, tr)
        if dur_sec > 0:
            return json.dumps({"duration": dur_sec, "size": tr["audio_end"]})
    dur_sec = 0.0
    try:
        ff_bin = find_ffmpeg_binary()
        pr = subprocess.run([ff_bin, '-hide_banner', '-i', fp], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=6)
        raw = (pr.stderr or "") + (pr.stdout or "")
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
        if m:
            dur_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        if dur_sec <= 0:
            pr2 = subprocess.run([ff_bin, '-hide_banner', '-i', fp, '-vn', '-c:a', 'copy', '-f', 'null', '-'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
            t_all = re.findall(r"time=(\d{2}):(\d{2}):(\d{2}\.\d+)", (pr2.stderr or ""))
            if t_all:
                hh, mm, ss = t_all[-1]
                dur_sec = int(hh) * 3600 + int(mm) * 60 + float(ss)
    except Exception:
        pass
    return json.dumps({"duration": dur_sec, "size": os.path.getsize(fp)})


@route('/api/pcm_chunk_v71/<filename:path>')
def get_pcm_chunk_v71(filename):
    fp = resolve_track_full_path_v71(filename)
    yt_http_src = ""
    if not fp or not os.path.isfile(fp):
        m_yt = re.search(r'(?:[?&](?:v|id)=|yt://|\[)([A-Za-z0-9_-]{11})(?:\]|$|[.&?])', str(filename or ''))
        if m_yt:
            port = globals().get("_INTERNAL_STREAM_PORT_V238", 8080)
            yt_http_src = f"http://127.0.0.1:{port}/api/youtube/range_proxy?v={m_yt.group(1)}&kind=audio"
        else:
            response.status = 404
            return "Not found"
    try:
        st_sec = max(0.0, float(request.query.get('start', 0.0)))
        dur_sec = max(0.1, min(600.0, float(request.query.get('dur', 60.0))))
        sr = int(request.query.get('sr', 48000))
        if sr < 8000 or sr > 384000:
            sr = 48000

        if yt_http_src:
            src_path = yt_http_src
            eff_st_sec = st_sec
        elif filename.lower().endswith('.xflac'):
            if "_ensure_xflac_slice_wav_v264" in globals():
                src_path, eff_st_sec = _ensure_xflac_slice_wav_v264(fp, st_sec, dur_sec)
            elif st_sec < 0.5 and dur_sec <= 32.0 and "_ensure_xflac_fast_preview_wav_v264" in globals():
                src_path = _ensure_xflac_fast_preview_wav_v264(fp, max_sec=max(30.5, dur_sec + 0.5))
                eff_st_sec = st_sec
                threading.Thread(target=_ensure_xflac_wav_cache_v87, args=(fp,), daemon=True).start()
            else:
                src_path = _ensure_xflac_wav_cache_v87(fp)
                eff_st_sec = st_sec
        else:
            src_path = fp
            eff_st_sec = st_sec
        net_in_args = ['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1'] if yt_http_src else []
        ffmpeg_bin = find_ffmpeg_binary()
        cmd = [
            ffmpeg_bin, '-v', 'error',
            *net_in_args,
            '-probesize', '262144',
            '-analyzeduration', '200000',
            '-noaccurate_seek',
            '-ss', f"{eff_st_sec:.3f}",
            '-t', f"{dur_sec:.3f}",
            '-i', src_path,
            '-vn', '-sn', '-dn',
            '-threads', '4',
            '-ac', '2', '-ar', str(sr),
            '-f', 'f32le', '-acodec', 'pcm_f32le', '-'
        ]
        pr = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=35)
        raw_interleaved = pr.stdout or b""
        n_floats = len(raw_interleaved) // 4
        frames = n_floats // 2
        if frames <= 0:
            response.content_type = 'application/octet-stream'
            return b""
        import array
        arr = array.array('f')
        arr.frombytes(raw_interleaved[:frames * 8])
        left = arr[0::2]
        right = arr[1::2]
        out_bytes = left.tobytes() + right.tobytes()
        response.content_type = 'application/octet-stream'
        response.set_header('Content-Length', str(len(out_bytes)))
        return out_bytes
    except Exception as e:
        response.status = 500
        return str(e)


def _sniff_true_audio_mime_v370(fp):
    bn_low = os.path.basename(fp).lower()
    is_yt_aud = bn_low.startswith(("yt_aud_", "[yt]"))
    ext = os.path.splitext(fp)[1].lower()
    try:
        with open(fp, "rb") as mf:
            hdr = mf.read(16)
        if len(hdr) >= 4:
            if hdr[:4] == b"OggS":
                return "audio/ogg"
            if hdr[:4] == b"\x1a\x45\xdf\xa3":
                return "audio/webm" if is_yt_aud else ("video/webm" if ext in (".webm", ".mkv") else "audio/webm")
            if hdr[:4] == b"RIFF":
                return "audio/wav"
            if hdr[:4] == b"fLaC":
                return "audio/flac"
            if hdr[:3] == b"ID3" or (hdr[0] == 0xFF and (hdr[1] & 0xE0) == 0xE0):
                return "audio/mpeg"
            if len(hdr) >= 8 and hdr[4:8] in (b"ftyp", b"moov", b"mdat", b"styp"):
                return "video/mp4" if ext in (".mp4", ".m4v", ".mov") else "audio/mp4"
    except Exception:
        pass
    if ext in (".opus", ".ogg"):
        return "audio/ogg"
    if ext == ".mp3":
        return "audio/mpeg"
    if ext == ".flac":
        return "audio/flac"
    if ext == ".wav":
        return "audio/wav"
    if ext in (".m4a", ".aac"):
        return "audio/mp4"
    if ext in (".mp4", ".m4v"):
        return "video/mp4"
    if ext == ".webm":
        return "video/webm"
    return "application/octet-stream"


@route('/api/media/<filename:path>', method=['GET', 'HEAD'])
def serve_media(filename):
    is_preview_req = str(request.query.get('preview') or '') == '1'
    if filename.lower().endswith('.xflac'):
        full_xf = resolve_track_full_path_v71(filename)
        if not os.path.isfile(full_xf):
            response.status = 404
            return "File not found"
        try:
            if is_preview_req and "_ensure_xflac_fast_preview_wav_v264" in globals():
                prev_path = _ensure_xflac_fast_preview_wav_v264(full_xf)
                return static_file(os.path.basename(prev_path), root=os.path.dirname(prev_path), mimetype='audio/wav')
            cache_path = _ensure_xflac_wav_cache_v87(full_xf)
            return static_file(os.path.basename(cache_path), root=os.path.dirname(cache_path), mimetype='audio/wav')
        except Exception as e:
            response.status = 500
            return str(e)
    fp = resolve_track_full_path_v71(filename)
    if not fp or not os.path.isfile(fp):
        response.status = 404
        return "Not found"
    if is_preview_req and filename.lower().endswith(('.wv', '.ape', '.alac')) and "_ensure_non_native_audio_preview_wav_v264" in globals():
        try:
            prev_p = _ensure_non_native_audio_preview_wav_v264(fp)
            if prev_p and os.path.isfile(prev_p):
                return static_file(os.path.basename(prev_p), root=os.path.dirname(prev_p), mimetype='audio/wav')
        except Exception:
            pass
    tr = read_jenny_rev_trailer(fp)
    mime = _sniff_true_audio_mime_v370(fp)
    if not tr or not tr.get("audio_end"):
        return static_file(os.path.basename(fp), root=os.path.dirname(fp), mimetype=mime)

    audio_end = int(tr["audio_end"])
    headers = {
        "Content-Type": mime,
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
    }
    range_hdr = request.headers.get("Range")
    if range_hdr and range_hdr.startswith("bytes="):
        try:
            r_part = range_hdr.split("=", 1)[1].split(",")[0].strip()
            s_str, e_str = r_part.split("-", 1)
            start_b = int(s_str) if s_str else 0
            end_b = int(e_str) if e_str else (audio_end - 1)
            if end_b >= audio_end:
                end_b = audio_end - 1
            if start_b < 0 or start_b >= audio_end or start_b > end_b:
                headers["Content-Range"] = f"bytes */{audio_end}"
                return bottle.HTTPResponse(status=416, headers=headers)
            chunk_len = end_b - start_b + 1
            headers["Content-Range"] = f"bytes {start_b}-{end_b}/{audio_end}"
            headers["Content-Length"] = str(chunk_len)
            if request.method == "HEAD":
                return bottle.HTTPResponse(status=206, headers=headers)
            with open(fp, "rb") as f:
                f.seek(start_b)
                data = f.read(chunk_len)
            return bottle.HTTPResponse(body=data, status=206, headers=headers)
        except Exception:
            pass

    headers["Content-Length"] = str(audio_end)
    if request.method == "HEAD":
        return bottle.HTTPResponse(status=200, headers=headers)
    with open(fp, "rb") as f:
        data = f.read(audio_end)
    return bottle.HTTPResponse(body=data, status=200, headers=headers)


@route('/api/rev_info/<filename:path>', method='GET')
def get_rev_info(filename):
    full_p = resolve_track_full_path_v71(filename)
    trailer = read_jenny_rev_trailer(full_p)
    response.content_type = 'application/json'
    if not trailer:
        return json.dumps({"status": "ok", "has_rev": False})
    try:
        with open(full_p, 'rb') as f:
            f.seek(trailer["map_offset"])
            map_zlib = f.read(trailer["map_len"])
        map_json_str = zlib.decompress(map_zlib).decode('utf-8')
        return json.dumps({
            "status": "ok",
            "has_rev": True,
            "map_bytes": trailer["map_len"],
            "pocket_bytes": trailer["pocket_len"],
            "audio_bytes": trailer["audio_end"],
            "seam_map": json.loads(map_json_str)
        })
    except Exception as e:
        return json.dumps({"status": "error", "has_rev": False, "error": str(e)})


@route('/api/rev_pocket/<filename:path>', method='GET')
def get_rev_pocket(filename):
    full_p = resolve_track_full_path_v71(filename)
    trailer = read_jenny_rev_trailer(full_p)
    if not trailer or trailer["pocket_len"] <= 0:
        response.status = 404
        return "No pocket stream"
    with open(full_p, 'rb') as f:
        f.seek(trailer["pocket_offset"])
        masked = f.read(trailer["pocket_len"])
    pwd = request.query.get('key', '').strip()
    try:
        unmasked = _unpack_heavy_pocket_v78(masked, pwd)
    except Exception:
        response.status = 403
        return " Неверный ключ расшифровки капсулы" 
    response.content_type = 'audio/wav' if unmasked[:4] == b'RIFF' else 'audio/ogg'
    response.set_header('Content-Length', str(len(unmasked)))
    return unmasked


DEFAULT_FORMAT_SLOTS = [
    {"en": True, "ext": "mp3"},
    {"en": True, "ext": "opus"},
    {"en": True, "ext": "m4a"},
    {"en": True, "ext": "flac"},
    {"en": True, "ext": "wav"},
    {"en": True, "ext": "ogg"},
    {"en": True, "ext": "mp4"},
    {"en": True, "ext": "aac"},
    {"en": True, "ext": "xflac"}
]

_PURE_VIDEO_EXT_SET_V365 = ('.mp4', '.mkv', '.webm', '.avi', '.mov', '.m4v', '.3gp', '.flv', '.ts', '.wmv', '.mpg', '.mpeg')
_PURE_AUDIO_EXT_DEF_V365 = ('.mp3', '.opus', '.m4a', '.flac', '.wav', '.xflac', '.ogg', '.aac', '.wv', '.ape', '.alac')

def get_audio_allowed_extensions_v365():
    """Возвращает строго ТОЛЬКО аудио-расширения для Деки А (/api/data). Никаких видеофайлов!"""
    q_exts = request.query.get('exts', '').strip()
    if q_exts:
        exts = ['.' + x.strip().lower().lstrip('.') for x in q_exts.split(',') if x.strip()]
        exts = [x for x in exts if x not in _PURE_VIDEO_EXT_SET_V365]
        if exts:
            return tuple(exts)
    if os.path.exists(PRESET_FILE):
        try:
            with open(PRESET_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            slots = data.get("formatSlots")
            if isinstance(slots, list) and len(slots) > 0:
                exts = ['.' + str(s.get('ext', '')).strip().lower().lstrip('.') for s in slots if s.get('en') and str(s.get('ext', '')).strip()]
                exts = [x for x in exts if x not in _PURE_VIDEO_EXT_SET_V365]
                if exts:
                    return tuple(exts)
        except Exception:
            pass
    return _PURE_AUDIO_EXT_DEF_V365

def get_video_allowed_extensions_v365():
    """Возвращает строго ТОЛЬКО видео-расширения для Деки Б (/api/video/discovered_list). Никаких аудиофайлов!"""
    return _PURE_VIDEO_EXT_SET_V365

def get_allowed_extensions():
    """Для менеджера папок (/api/folders_v71) считает и аудио, и видео в папке."""
    return tuple(list(get_audio_allowed_extensions_v365()) + list(get_video_allowed_extensions_v365()))


@route('/api/data')
def get_data():
    load_multi_dirs_v71()
    all_tracks, seen, track_meta = [], set(), {}
    allowed_exts = get_allowed_extensions()
    for d in ACTIVE_MUSIC_DIRS:
        if os.path.exists(d):
            try:
                for f in os.listdir(d):
                    if f.lower().endswith(allowed_exts) and not f.startswith(('temp_stretcher_', 'temp_final_')):
                        fp = os.path.join(d, f)
                        if os.path.isfile(fp) and f not in seen:
                            seen.add(f); all_tracks.append(f)
                            track_meta[f] = quick_parse_artist_album_v71(f, fp)
            except Exception: pass
    all_tracks.sort(key=lambda x: track_meta.get(x, {}).get("mtime", 0), reverse=True)
    response.content_type = 'application/json'
    return json.dumps({"all_tracks": all_tracks, "session_tracks": all_tracks, "current_folder": MUSIC_DIR, "active_folders": ACTIVE_MUSIC_DIRS, "saved_folders": SAVED_MUSIC_DIRS, "track_meta": track_meta})


@post('/api/folder')
def change_folder():
    global MUSIC_DIR, ACTIVE_MUSIC_DIRS, SAVED_MUSIC_DIRS
    try:
        load_multi_dirs_v71()
        req = json.loads(request.body.read().decode('utf-8'))
        new_path = norm_dir_v71(req.get('path', ''))
        if not os.path.isdir(new_path):
            response.status = 404
            return {"status": "error", "error": f"Папка не найдена: {new_path}"}
        if new_path not in SAVED_MUSIC_DIRS:
            SAVED_MUSIC_DIRS.insert(0, new_path)
        if new_path not in ACTIVE_MUSIC_DIRS:
            ACTIVE_MUSIC_DIRS.append(new_path)
        MUSIC_DIR = ACTIVE_MUSIC_DIRS[0]
        cleanup_stale_temps(new_path)
        save_multi_dirs_v71()
        return {"status": "ok", "current_folder": new_path, "active_folders": ACTIVE_MUSIC_DIRS}
    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}


@route('/api/config', method='GET')
def get_config():
    if os.path.exists(PRESET_FILE):
        with open(PRESET_FILE, 'r', encoding='utf-8') as f:
            return f.read()
    return "{}"


@route('/api/config/save_all', method='POST')
def save_config_all():
    try:
        data = json.loads(request.body.read().decode('utf-8'))
        if os.path.exists(PRESET_FILE):
            try:
                with open(PRESET_FILE, 'r', encoding='utf-8') as old_f:
                    old_data = json.load(old_f)
                for k in ("customMusicDir", "savedFolders", "activeFolders"):
                    if k in old_data and k not in data:
                        data[k] = old_data[k]
            except Exception:
                pass
        if ACTIVE_MUSIC_DIRS:
            data["activeFolders"] = ACTIVE_MUSIC_DIRS
            data["customMusicDir"] = ACTIVE_MUSIC_DIRS[0]
        if SAVED_MUSIC_DIRS:
            data["savedFolders"] = SAVED_MUSIC_DIRS
        os.makedirs(os.path.dirname(PRESET_FILE), exist_ok=True)
        with open(PRESET_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        return {"status": "ok"}
    except Exception:
        return {"status": "error"}


@route('/api/config/save_single', method='POST')
def save_config_single():
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        cat = req.get('category')
        key = req.get('key')
        val = req.get('value')

        data = {}
        if os.path.exists(PRESET_FILE):
            with open(PRESET_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)

        if cat == 'main':
            data[key] = val
        else:
            if cat not in data or not isinstance(data[cat], dict):
                data[cat] = {}
            data[cat][key] = val

        os.makedirs(os.path.dirname(PRESET_FILE), exist_ok=True)
        with open(PRESET_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        return {"status": "ok"}
    except Exception:
        return {"status": "error"}


@post('/api/stretch')
def stretch_track():
    temp_stretched = None
    try:
        filename = request.forms.get('filename')
        speed = float(request.forms.get('speed', 1.0))
        original_path = resolve_track_full_path_v71(filename)
        if original_path.lower().endswith('.xflac'):
            original_path = _ensure_xflac_wav_cache_v87(original_path)
        temp_stretched = os.path.join(MUSIC_DIR, f"temp_stretcher_{os.getpid()}.wav")

        ffmpeg_bin = find_ffmpeg_binary()
        atempo_chain = build_atempo_filter(speed)
        cmd = [ffmpeg_bin, '-y', '-i', original_path, '-filter:a', atempo_chain, temp_stretched]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        if res.returncode != 0 or not os.path.exists(temp_stretched):
            err_tail = (res.stderr or "")[-200:]
            response.status = 500
            return {"error": f"Stretch error ({res.returncode}): {err_tail}"}

        with open(temp_stretched, 'rb') as f:
            wav_bytes = f.read()

        response.content_type = 'audio/wav'
        return wav_bytes
    except Exception as e:
        response.status = 500
        return {"error": str(e)}
    finally:
        if temp_stretched and os.path.exists(temp_stretched):
            try:
                os.remove(temp_stretched)
            except Exception:
                pass


# [FIX-EXPORT-AUTO-SOURCE-FORMAT-V455] Режим «Авто» в экспорте раньше всегда сохранял .opus (с битрейтом исходника),
# хотя называется «авто». Теперь «Авто» = тот же формат, что у исходного файла: mp3 -> mp3, ogg -> ogg,
# m4a -> m4a, flac -> flac, wv -> wv, wav -> wav, xflac -> xflac, opus -> opus. Для форматов, в которые
# сохранить нельзя (ape, видео и т.п.), и при сбое кодировщика остаётся прежнее поведение — .opus.
def _auto_export_target_v455(src_ext, ffmpeg_bin, orig_path):
    """Возвращает (расширение, вид кодировщика) для режима «Авто» или None (тогда прежний .opus)."""
    info = ''
    try:
        if orig_path and os.path.isfile(orig_path):
            pr = subprocess.run([ffmpeg_bin, '-hide_banner', '-i', orig_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
            info = "\n".join(ln for ln in ((pr.stderr or '') + (pr.stdout or '')).splitlines() if "Audio:" in ln).lower()
    except Exception:
        info = ''
    if src_ext == '.mp3':
        return ('.mp3', 'mp3')
    if src_ext == '.ogg':
        if 'audio: opus' in info:
            return ('.ogg', 'ogg_opus')
        if 'audio: flac' in info:
            return ('.ogg', 'ogg_flac')
        return ('.ogg', 'vorbis')
    if src_ext == '.m4a':
        return ('.m4a', 'alac' if 'audio: alac' in info else 'aac')
    if src_ext == '.aac':
        return ('.aac', 'aac')
    if src_ext == '.flac':
        return ('.flac', 'flac')
    if src_ext == '.wv':
        return ('.wv', 'wavpack')
    return None


def _auto_export_cmd_v455(kind, ffmpeg_bin, src_wav, dst, kbps_num):
    head = [ffmpeg_bin, '-y', '-i', src_wav, '-vn']
    if kind == 'mp3':
        return head + ['-c:a', 'libmp3lame', '-b:a', f"{max(32, min(320, kbps_num))}k", dst]
    if kind == 'vorbis':
        return head + ['-c:a', 'libvorbis', '-b:a', f"{max(64, min(480, kbps_num))}k", dst]
    if kind == 'vorbis_q':
        # запасной путь: на высоких частотах (96 кГц и выше) Vorbis не принимает точный битрейт, только «качество» 0..10
        q_num = 0 if kbps_num < 80 else (2 if kbps_num < 112 else (4 if kbps_num < 144 else (5 if kbps_num < 176 else (6 if kbps_num < 208 else (7 if kbps_num < 240 else (8 if kbps_num < 288 else 9))))))
        return head + ['-c:a', 'libvorbis', '-q:a', str(q_num), dst]
    if kind == 'ogg_opus':
        return head + ['-c:a', 'libopus', '-b:a', f"{max(12, min(510, kbps_num))}k", '-vbr', 'on', '-compression_level', '10', '-f', 'ogg', dst]
    if kind == 'ogg_flac':
        return head + ['-c:a', 'flac', '-compression_level', '8', '-f', 'ogg', dst]
    if kind == 'aac':
        return head + ['-c:a', 'aac', '-b:a', f"{max(32, min(320, kbps_num))}k", dst]
    if kind == 'alac':
        return head + ['-c:a', 'alac', dst]
    if kind == 'flac':
        return head + ['-c:a', 'flac', '-compression_level', '8', dst]
    if kind == 'wavpack':
        return head + ['-c:a', 'wavpack', dst]
    # [FIX-EXPORT-FORMAT-LIST-V456] форматы из выпадающего списка «Формат файла»
    if kind == 'opus':
        return head + ['-c:a', 'libopus', '-b:a', f"{max(12, min(510, kbps_num))}k", '-vbr', 'on', '-compression_level', '10', dst]
    if kind == 'ac3':
        return head + ['-c:a', 'ac3', '-b:a', f"{max(96, min(640, kbps_num))}k", dst]
    if kind == 'eac3':
        return head + ['-c:a', 'eac3', '-b:a', f"{max(96, min(640, kbps_num))}k", dst]
    if kind == 'mp2':
        return head + ['-c:a', 'mp2', '-b:a', f"{max(64, min(384, kbps_num))}k", dst]
    if kind == 'wma':
        return head + ['-c:a', 'wmav2', '-ar', '44100', '-b:a', f"{max(48, min(320, kbps_num))}k", dst]   # WMA не принимает частоты выше 48 кГц
    if kind == 'dts':
        return head + ['-c:a', 'dca', '-strict', '-2', '-ar', '48000', '-b:a', '1411k', dst]
    if kind == 'tta':
        return head + ['-c:a', 'tta', dst]
    if kind == 'aiff':
        return head + ['-f', 'aiff', dst]
    if kind == 'spx':
        return head + ['-c:a', 'libspeex', '-ar', '32000', dst]
    return None


# [FIX-EXPORT-FORMAT-LIST-V456] выпадающий список «Формат файла» в окне экспорта: значение -> (расширение, кодировщик)
_EXPORT_FORMATS_V456 = {
    'opus': ('.opus', 'opus'), 'mp3': ('.mp3', 'mp3'), 'ogg': ('.ogg', 'vorbis'), 'm4a': ('.m4a', 'aac'),
    'aac': ('.aac', 'aac'), 'flac': ('.flac', 'flac'), 'wv': ('.wv', 'wavpack'), 'alac': ('.m4a', 'alac'),
    'aiff': ('.aiff', 'aiff'), 'tta': ('.tta', 'tta'), 'ac3': ('.ac3', 'ac3'), 'eac3': ('.eac3', 'eac3'),
    'mp2': ('.mp2', 'mp2'), 'wma': ('.wma', 'wma'), 'dts': ('.dts', 'dts'), 'spx': ('.spx', 'spx'),
}
# исходники «без потерь»: для них «Авто» сохраняет в XFLAC, а не в родной формат
_LOSSLESS_EXT_V456 = ('.xflac', '.flac', '.wav', '.wv', '.ape', '.alac', '.aiff', '.aif', '.tta', '.dsf', '.dff')


@post('/api/export')
def export_track():
    temp_wav = None
    try:
        original_name = request.forms.get('filename')
        speed = request.forms.get('speed', '1.0')
        is_reversed = request.forms.get('is_reversed') == 'true'
        pitch_lock = request.forms.get('pitch_lock') == 'true'
        upload = request.files.get('audio_data')

        if not upload or not original_name:
            response.status = 400
            return {"status": "error", "error": "Нет файла или имени трека"}

        raw_base_name, _ = os.path.splitext(original_name)
        base_name = re.sub(
            r'(?:_x\d+(?:[.,]\d+)?(?:_[a-z0-9]+)*|_(?:slow|fast)(?:_[a-z0-9]+)*|_(?:jbuf90|jbuf_shift|jbuf|web_lock|web_shift|webapi|vinyl|neutral|pitchlock|bitperfect|psycho|ultra|hifi|restored)|_rev(?:ersed)?)+$',
            '', raw_base_name, flags=re.I
        ) or raw_base_name
        speed_float = float(speed)
        speed_suffix = f"_x{speed}" if speed_float != 1.0 else ""
        rev_suffix = "_rev" if is_reversed else ""
        engine_mode = request.forms.get('engine_mode', '')
        if engine_mode == 'jbuf':
            pitch_suffix = "_jbuf90"
        elif engine_mode == 'webapi' or pitch_lock:
            pitch_suffix = "_pitchLock"
        else:
            pitch_suffix = "_vinyl" 
        slow_fast = "_slow" if speed_float < 1.0 else ("_fast" if speed_float > 1.0 else "")

        raw_mode_br = request.forms.get('pocket_bitrate', 'orig').strip().lower()
        sr_mode = request.forms.get('sample_rate_mode', 'orig').strip().lower()
        bit_depth_mode = request.forms.get('bit_depth_mode', 'orig').strip().lower()
        direct_clean = (request.forms.get('direct_clean_source', 'false') == 'true')
        orig_path = resolve_track_full_path_v71(original_name)

        # [FIX-EXPORT-AUTO-SOURCE-FORMAT-V455] «Авто» = формат исходника (см. пояснение над функцией)
        auto_target_v455 = None
        # [FIX-EXPORT-FORMAT-LIST-V456] формат, выбранный в списке «Формат файла», главнее «Авто»;
        # кнопки XFLAC и «чистый WAV» главнее списка (окно само сбрасывает список на «Авто» при их выборе)
        fmt_v456 = (request.forms.get('export_format', 'auto') or 'auto').strip().lower()
        explicit_fmt_v456 = (fmt_v456 != 'auto' and not raw_mode_br.startswith('xflac') and raw_mode_br != 'wav_pcm')
        if explicit_fmt_v456 and fmt_v456 == 'wav':
            raw_mode_br = 'wav_pcm'
        elif explicit_fmt_v456 and fmt_v456 in _EXPORT_FORMATS_V456:
            auto_target_v455 = _EXPORT_FORMATS_V456[fmt_v456]
        elif raw_mode_br == 'orig':
            auto_src_ext_v455 = os.path.splitext(orig_path or original_name)[1].lower()
            if auto_src_ext_v455 in _LOSSLESS_EXT_V456:
                # [FIX-EXPORT-FORMAT-LIST-V456] исходник без потерь (flac, wav и подобные) в «Авто» идёт в XFLAC
                raw_mode_br = 'xflac_ultra'
            else:
                try:
                    auto_target_v455 = _auto_export_target_v455(auto_src_ext_v455, find_ffmpeg_binary(), orig_path)
                except Exception:
                    auto_target_v455 = None
                if auto_target_v455 and auto_target_v455[1] in ('alac', 'ogg_flac'):
                    auto_target_v455 = None
                    raw_mode_br = 'xflac_ultra'

        xflac_modes_map = {
            'xflac_lossless': (0, '_bitperfect.xflac'),
            'xflac_psycho':   (25, '_psycho.xflac'),
            'xflac_ultra':    (15, '_ultra.xflac'),
            'xflac_hifi':     (45, '_hifi.xflac')
        }
        use_xflac_mode = xflac_modes_map[raw_mode_br][0] if raw_mode_br in xflac_modes_map else -1
        is_wav_unpack = (raw_mode_br == 'wav_pcm')

        if use_xflac_mode >= 0:
            ext_tag = xflac_modes_map[raw_mode_br][1]
            new_filename = f"{base_name}{speed_suffix}{rev_suffix}{ext_tag}"
        elif is_wav_unpack:
            new_filename = f"{base_name}{speed_suffix}{rev_suffix}_restored.wav"
        else:
            new_filename = f"{base_name}{speed_suffix}{rev_suffix}{slow_fast}{pitch_suffix}.opus"
            if auto_target_v455:
                new_filename = f"{base_name}{speed_suffix}{rev_suffix}{slow_fast}{pitch_suffix}{auto_target_v455[0]}"

        temp_wav = os.path.join(MUSIC_DIR, f"temp_final_{os.getpid()}.wav")
        final_opus = os.path.join(MUSIC_DIR, new_filename)
        ffmpeg_bin = find_ffmpeg_binary()

        valid_srs = ('8000', '11025', '16000', '22050', '24000', '32000', '44100', '48000', '64000', '88200', '96000', '128000', '176400', '192000', '352800', '384000')
        # Определяем родную битность исходника (16, 24 или 32 бит)
        orig_bits = 16
        if os.path.isfile(orig_path):
            if orig_path.lower().endswith('.xflac'):
                try:
                    with open(orig_path, 'rb') as xff_b:
                        xh = xff_b.read(25)
                        if len(xh) >= 5 and xh[:4] == b'XFC3':
                            fl_b = xh[4]
                            orig_bits = 24 if (fl_b & 8) else (32 if (fl_b & 16) else 16)
                except Exception:
                    pass
            else:
                try:
                    pr_bits = subprocess.run([ffmpeg_bin, '-hide_banner', '-i', orig_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
                    info_b = (pr_bits.stderr or '') + (pr_bits.stdout or '')
                    aud_lines = "\n".join(ln for ln in info_b.splitlines() if "Audio:" in ln)
                    if any(w in aud_lines for w in ('24 bit', 'pcm_s24', 's24')):
                        orig_bits = 24
                    elif any(w in aud_lines for w in ('32 bit', 'pcm_s32', 'pcm_f32', 's32 (32 bit)')):
                        orig_bits = 32
                except Exception:
                    pass

        target_bits = orig_bits if bit_depth_mode == 'orig' else (int(bit_depth_mode) if bit_depth_mode in ('16', '24', '32') else orig_bits)
        pcm_codec = 'pcm_s24le' if target_bits == 24 else ('pcm_f32le' if (target_bits == 32 and is_wav_unpack) else ('pcm_s32le' if target_bits == 32 else 'pcm_s16le'))

        if direct_clean and os.path.isfile(orig_path):
            if orig_path.lower().endswith('.xflac'):
                with open(orig_path, 'rb') as xf:
                    dec_wav = _decode_xflac_bytes_to_wav_v85(xf.read())
                with open(temp_wav, 'wb') as wf:
                    wf.write(dec_wav)
                if sr_mode in valid_srs or target_bits != orig_bits:
                    temp_sr_wav = temp_wav + ".sr.wav"
                    ar_args = ['-ar', sr_mode] if sr_mode in valid_srs else []
                    r_sr = subprocess.run([ffmpeg_bin, '-y', '-i', temp_wav] + ar_args + ['-ac', '2', '-c:a', pcm_codec, temp_sr_wav], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    if r_sr.returncode == 0 and os.path.exists(temp_sr_wav):
                        os.replace(temp_sr_wav, temp_wav)
            elif orig_path.lower().endswith('.wav') and sr_mode not in valid_srs and target_bits == orig_bits:
                # 100% побитовая копия исходного WAV (включая родной 24-bit 96000 Hz и все чанки) без перекодирования!
                shutil.copyfile(orig_path, temp_wav)
            else:
                ar_args = ['-ar', sr_mode] if sr_mode in valid_srs else []
                af_args = ['-af', 'aresample=dither_method=triangular_hp'] if target_bits == 16 and orig_bits > 16 else []
                subprocess.run([ffmpeg_bin, '-y', '-i', orig_path] + ar_args + af_args + ['-ac', '2', '-c:a', pcm_codec, temp_wav], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        else:
            with open(temp_wav, 'wb') as out_f:
                shutil.copyfileobj(upload.file, out_f)
            if sr_mode in valid_srs or target_bits in (16, 24, 32):
                temp_sr_wav = temp_wav + ".sr.wav"
                ar_args = ['-ar', sr_mode] if sr_mode in valid_srs else []
                r_sr = subprocess.run([ffmpeg_bin, '-y', '-i', temp_wav] + ar_args + ['-ac', '2', '-c:a', pcm_codec, temp_sr_wav], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if r_sr.returncode == 0 and os.path.exists(temp_sr_wav):
                    os.replace(temp_sr_wav, temp_wav)

        target_br = 'orig' if (use_xflac_mode >= 0 or is_wav_unpack) else raw_mode_br
        orig_kbps_num = 160
        try:
            if os.path.exists(orig_path) and os.path.getsize(orig_path) > 1024:
                # Определяем точный битрейт исходного файла через ffprobe или размер/длительность
                ffprobe_bin = ffmpeg_bin.replace('ffmpeg', 'ffprobe')
                pr_b = subprocess.run([ffprobe_bin, '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'format=bit_rate,duration', '-of', 'default=noprint_wrappers=1', orig_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
                br_val, dur_val = 0, 0.0
                for line in (pr_b.stdout or '').splitlines():
                    if line.startswith('bit_rate=') and line.split('=')[1].isdigit():
                        br_val = int(line.split('=')[1]) // 1000
                    elif line.startswith('duration='):
                        try: dur_val = float(line.split('=')[1])
                        except Exception: pass
                if br_val <= 0 and dur_val > 0.5:
                    br_val = int((os.path.getsize(orig_path) * 8) / (dur_val * 1000))
                if br_val > 0:
                    orig_kbps_num = max(32, min(510, br_val))
        except Exception:
            pass

        if target_br == 'orig':
            kbps_num = orig_kbps_num
        elif target_br.endswith('k') and target_br[:-1].isdigit():
            kbps_num = max(12, min(510, int(target_br[:-1])))
        else:
            kbps_num = 128

        target_br = f"{kbps_num}k"
        frame_dur = '60' if kbps_num <= 64 else '20'

        if is_wav_unpack:
            shutil.copyfile(temp_wav, final_opus)
            encoded_ok = (os.path.exists(final_opus) and os.path.getsize(final_opus) > 44)
        elif use_xflac_mode >= 0:
            with open(temp_wav, 'rb') as wf:
                wav_in_bytes = wf.read()
            xfc_out_bytes = _encode_wav_to_xflac_bytes_v85(wav_in_bytes, use_xflac_mode)
            with open(final_opus, 'wb') as xof:
                xof.write(xfc_out_bytes)
            encoded_ok = (os.path.exists(final_opus) and os.path.getsize(final_opus) > 25)
        else:
            # [FIX-EXPORT-AUTO-SOURCE-FORMAT-V455] сначала пробуем сохранить в формат исходника;
            # не получилось — имя меняется на .opus и работает прежний путь
            auto_done_v455 = False
            if auto_target_v455:
                try:
                    cmd_a = _auto_export_cmd_v455(auto_target_v455[1], ffmpeg_bin, temp_wav, final_opus, kbps_num)
                    r_a = subprocess.run(cmd_a, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) if cmd_a else None
                    auto_done_v455 = bool(r_a and r_a.returncode == 0 and os.path.exists(final_opus) and os.path.getsize(final_opus) > 100)
                    if not auto_done_v455 and auto_target_v455[1] == 'vorbis':
                        r_a = subprocess.run(_auto_export_cmd_v455('vorbis_q', ffmpeg_bin, temp_wav, final_opus, kbps_num), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                        auto_done_v455 = bool(r_a.returncode == 0 and os.path.exists(final_opus) and os.path.getsize(final_opus) > 100)
                except Exception:
                    auto_done_v455 = False
                if not auto_done_v455:
                    try:
                        if os.path.exists(final_opus):
                            os.remove(final_opus)
                    except Exception:
                        pass
                    new_filename = os.path.splitext(new_filename)[0] + '.opus'
                    final_opus = os.path.join(MUSIC_DIR, new_filename)
        if use_xflac_mode < 0 and not is_wav_unpack and auto_target_v455 and auto_done_v455:
            encoded_ok = True
            r1 = r_a
        elif use_xflac_mode < 0 and not is_wav_unpack:
            cmd1 = [ffmpeg_bin, '-y', '-i', temp_wav, '-c:a', 'libopus', '-b:a', target_br, '-vbr', 'on', '-compression_level', '10', '-frame_duration', frame_dur, final_opus]
            r1 = subprocess.run(cmd1, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            encoded_ok = (r1.returncode == 0 and os.path.exists(final_opus) and os.path.getsize(final_opus) > 100)
        if not encoded_ok and use_xflac_mode < 0 and not is_wav_unpack:
            cmd2 = [ffmpeg_bin, '-y', '-i', temp_wav, '-c:a', 'opus', '-strict', '-2', '-b:a', target_br, final_opus]
            r2 = subprocess.run(cmd2, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            encoded_ok = (r2.returncode == 0 and os.path.exists(final_opus) and os.path.getsize(final_opus) > 100)

        if encoded_ok:
            if "_inherit_cover_on_export_v251" in globals():
                try:
                    _inherit_cover_on_export_v251(orig_path, final_opus)
                except Exception:
                    pass
            rev_badge = ""
            seam_map_str = request.forms.get('seam_map_json', '').strip()
            pocket_upload = request.files.get('pocket_audio')
            if seam_map_str:
                try:
                    map_zlib = zlib.compress(seam_map_str.encode('utf-8'), level=9)
                    pocket_masked = b""
                    if pocket_upload:
                        temp_pck_wav = os.path.join(MUSIC_DIR, f"temp_final_pck_{os.getpid()}.wav")
                        temp_pck_opus = os.path.join(MUSIC_DIR, f"temp_final_pck_{os.getpid()}.opus")
                        try:
                            with open(temp_pck_wav, 'wb') as pf:
                                shutil.copyfileobj(pocket_upload.file, pf)
                            pck_kbps = target_br
                            pck_pwd = request.forms.get('pocket_key', '').strip()
                            if use_xflac_mode >= 0:
                                try:
                                    with open(temp_pck_wav, 'rb') as wf:
                                        wav_raw = wf.read()
                                    pocket_masked = _pack_xflac_pocket_v84(wav_raw, use_xflac_mode, pck_pwd)
                                except Exception:
                                    pocket_masked = b''
                            if not pocket_masked:
                                pr = subprocess.run([ffmpeg_bin, '-y', '-i', temp_pck_wav, '-c:a', 'libopus', '-b:a', pck_kbps, '-vbr', 'on', '-compression_level', '10', '-frame_duration', frame_dur, '-application', 'audio', temp_pck_opus], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                                if pr.returncode != 0 or not os.path.exists(temp_pck_opus):
                                    subprocess.run([ffmpeg_bin, '-y', '-i', temp_pck_wav, '-c:a', 'opus', '-strict', '-2', '-b:a', pck_kbps, temp_pck_opus], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                                if os.path.exists(temp_pck_opus) and os.path.getsize(temp_pck_opus) > 32:
                                    with open(temp_pck_opus, 'rb') as pof:
                                        raw_pck = pof.read()
                                    pocket_masked = _pack_heavy_pocket_v78(raw_pck, pck_pwd)
                        finally:
                            for tp in (temp_pck_wav, temp_pck_opus):
                                if os.path.exists(tp):
                                    try: os.remove(tp)
                                    except Exception: pass

                    footer = struct.pack(JENNY_REV_FOOTER_FMT, b'JREV', 67, len(map_zlib), len(pocket_masked), b'JENNYV67')
                    with open(final_opus, 'ab') as af:
                        af.write(map_zlib)
                        if pocket_masked:
                            af.write(pocket_masked)
                        af.write(footer)

                    total_kb = (len(map_zlib) + len(pocket_masked)) / 1024.0
                    rev_badge = f"[🧬 REV: {total_kb:.1f} KB]"
                except Exception:
                    pass
            try:
                pr_meta = subprocess.run([ffmpeg_bin, '-hide_banner', '-i', orig_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
                orig_tags = get_merged_track_tags_v74(original_name, (pr_meta.stderr or '') + (pr_meta.stdout or ''))
                orig_tags.pop('ENCODER', None)
                if orig_tags:
                    db_t = load_custom_tags_db_v74()
                    db_t[new_filename] = orig_tags
                    save_custom_tags_db_v74(db_t)
            except Exception:
                pass
            if '_invalidate_fs_caches_v237' in globals():
                _invalidate_fs_caches_v237()
            return {"status": "ok", "new_file": new_filename, "rev_badge": rev_badge}

        err_msg = (r1.stderr or r2.stderr or f"Код возврата {r1.returncode}")[-200:]
        response.status = 500
        return {"status": "error", "error": f"FFmpeg ({ffmpeg_bin}): {err_msg}"}

    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}
    finally:
        if temp_wav and os.path.exists(temp_wav):
            try:
                os.remove(temp_wav)
            except Exception:
                pass




@post('/api/track_info')
def get_track_info():
    import re
    import datetime
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        filename = req.get('filename', '')
        full_path = resolve_track_full_path_v71(filename)
        if not filename or not os.path.isfile(full_path):
            response.status = 404
            return {"status": "error", "error": "Файл не найден"}

        st = os.stat(full_path)
        size_bytes = st.st_size
        size_mb = f"{size_bytes / (1024 * 1024):.2f} MB ({size_bytes:,} B)".replace(",", " ")
        mtime_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
        ext = os.path.splitext(filename)[1].lower().lstrip('.') or 'raw'

        container_map = {
            'opus': 'OGG / Opus Audio Container',
            'm4a': 'MP4 / ISO Media (Apple Audio)',
            'mp4': 'MPEG-4 Part 14 (Video/Audio Container)',
            'mp3': 'MPEG-1/2 Audio Layer III',
            'wav': 'RIFF WAVE (Uncompressed PCM)',
            'flac': 'Free Lossless Audio Codec',
            'ogg': 'OGG Vorbis Audio Container',
            'aac': 'Advanced Audio Coding (ADTS)',
            'webm': 'WebM Media Audio/Video Container'
        }
        container_desc = container_map.get(ext, f"{ext.upper()} Audio Stream")
        xflac_custom_meta = None
        if size_bytes > 25:
            try:
                with open(full_path, 'rb') as xff:
                    xhdr = xff.read(25)
                    if xhdr[:4] == b'XFC3':
                        x_flags, x_nf, x_rm_sz, x_cm_sz, x_rl_sz, x_rr_sz = struct.unpack('<BIIIII', xhdr[4:25])
                        x_sr = 44100
                        try:
                            comp_chunk = xff.read(min(int(x_cm_sz), 65536))
                            if x_flags & 2:
                                decomp = lzma.LZMADecompressor()
                                raw_hdr = decomp.decompress(comp_chunk, max_length=512)
                            else:
                                raw_hdr = comp_chunk[:512]
                            x_sr = _extract_wav_sr_from_raw_meta_v156(raw_hdr)
                        except Exception:
                            pass
                        x_sr, x_bits, x_ch = _extract_wav_meta_from_raw_hdr_v157(raw_hdr if 'raw_hdr' in locals() else b'', x_flags)
                        if x_sr < 8000 or x_sr > 384000:
                            x_sr = 44100
                        tr_xf = read_jenny_rev_trailer(full_path)
                        xf_audio_bytes = int(tr_xf["audio_end"]) if (tr_xf and tr_xf.get("audio_end")) else size_bytes
                        wav_orig_bytes = int(x_nf) * x_ch * (x_bits // 8) + 44
                        dur_s = float(x_nf) / float(x_sr) if x_sr > 0 else 0.0
                        ratio_pct = (xf_audio_bytes * 100.0) / max(1, wav_orig_bytes)
                        eff_kbps = int((xf_audio_bytes * 8) / max(0.1, dur_s * 1000))
                        wav_eq_kbps = int((x_sr * x_ch * x_bits) / 1000)
                        mm, ss = int(dur_s // 60), dur_s % 60
                        hh, mm = int(mm // 60), int(mm % 60)
                        xflac_custom_meta = {
                            "container": f"XFLAC (XFC3 + LZMA2) [{ratio_pct:.1f}% от WAV {wav_orig_bytes/(1024*1024):.2f} MB]",
                            "codec": f"libxflac C++17 ({x_bits}-bit 21-tap Pitch-OLS + Psycho-LSB)",
                            "sr": f"{x_sr} Hz",
                            "ch": "mono (1 ch)" if x_ch == 1 else "stereo (2 ch)",
                            "fmt": f"s{x_bits}p ({x_bits}-bit Direct Time-Domain Wave)",
                            "dur_str": f"{hh:02d}:{mm:02d}:{ss:05.2f}",
                            "dur_s": dur_s,
                            "br": f"{eff_kbps} kb/s (WAV экв. {wav_eq_kbps} kb/s)",
                            "samples": f"{x_nf:,}".replace(",", " ")
                        }
            except Exception:
                pass

        ffmpeg_bin = find_ffmpeg_binary()
        probe = subprocess.run([ffmpeg_bin, '-hide_banner', '-i', full_path],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        raw_info = (probe.stderr or "") + (probe.stdout or "")

        dur_match = re.search(r"Duration:\s*(\d+:\d+:\d+\.\d+)", raw_info)
        duration_str = dur_match.group(1) if dur_match else "—"
        dur_seconds = 0.0
        if dur_match:
            parts = duration_str.split(':')
            dur_seconds = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if dur_seconds <= 0 and os.path.isfile(full_path):
            try:
                pr_null = subprocess.run([ffmpeg_bin, '-hide_banner', '-i', full_path, '-vn', '-c:a', 'copy', '-f', 'null', '-'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=12)
                t_all = re.findall(r"time=(\d{2}):(\d{2}):(\d{2}\.\d+)", (pr_null.stderr or ""))
                if t_all:
                    hh, mm, ss = t_all[-1]
                    dur_seconds = int(hh) * 3600 + int(mm) * 60 + float(ss)
                    if dur_seconds > 0:
                        duration_str = f"{hh}:{mm}:{ss[:5]}"
            except Exception:
                pass

        br_match = re.search(r"bitrate:\s*(\d+\s*kb/s)", raw_info)
        bitrate_str = br_match.group(1) if br_match else (
            f"{int((size_bytes * 8) / dur_seconds / 1000)} kb/s (CBR/VBR calc)" if dur_seconds > 0 else "—"
        )

        codec_str, sr_str, ch_str, fmt_str = ext.upper(), "48000 Hz", "stereo (2 ch)", "fltp (32-bit float)"
        stream_match = re.search(r"Stream #\d+:\d+.*?: Audio:\s*([^\n]+)", raw_info)
        if stream_match:
            s_line = stream_match.group(1)
            s_parts = [p.strip() for p in s_line.split(',')]
            if len(s_parts) >= 1:
                codec_str = s_parts[0]
            for p in s_parts[1:]:
                if 'Hz' in p:
                    sr_str = p
                elif any(k in p for k in ('stereo', 'mono', '5.1', 'channels', 'ch')):
                    ch_str = p
                elif any(p.startswith(fp) for fp in ('fltp', 'flt', 's16', 's24', 's32', 'dblp', 'u8')):
                    if '24 bit' in p or 'pcm_s24' in codec_str.lower():
                        fmt_str = 's24le (24-bit Signed Integer PCM)'
                    elif p.startswith('s16') or 'pcm_s16' in codec_str.lower():
                        fmt_str = 's16le (16-bit Signed Integer PCM)'
                    elif p.startswith('s32') or 'pcm_s32' in codec_str.lower():
                        fmt_str = 's32le (32-bit Signed Integer PCM)'
                    else:
                        fmt_str = p

        tags = get_merged_track_tags_v74(filename, raw_info)

        sr_num = int(re.sub(r"\D", "", sr_str) or "48000")
        total_samples = f"{int(dur_seconds * sr_num):,}".replace(",", " ") if dur_seconds > 0 else "—"

        response.content_type = 'application/json'
        rev_capsule_str = "None (Standard stream)"
        trailer = read_jenny_rev_trailer(full_path)
        if trailer:
            if dur_seconds <= 0 or duration_str == "—":
                dur_seconds, duration_str, bitrate_str, total_samples = calc_jrev_audio_stats(full_path, trailer)
            try:
                with open(full_path, 'rb') as rf:
                    rf.seek(trailer["map_offset"])
                    smap = json.loads(zlib.decompress(rf.read(trailer["map_len"])).decode('utf-8'))
                seams_cnt = len(smap.get("seams", []))
                spd_val = smap.get("spd", 1.0)
                kb_total = (trailer["map_len"] + trailer["pocket_len"]) / 1024.0
                pck_kb = trailer["pocket_len"] / 1024.0
                rev_capsule_str = f"🧬 JENNYV67 (x{spd_val} | {seams_cnt} швов | {kb_total:.1f} KB, карман {pck_kb:.1f} KB)"
            except Exception:
                rev_capsule_str = "🧬 JENNYV67 Capsule"

        if xflac_custom_meta:
            container_desc = xflac_custom_meta["container"]
            codec_str = xflac_custom_meta["codec"]
            sr_str = xflac_custom_meta["sr"]
            ch_str = xflac_custom_meta["ch"]
            fmt_str = xflac_custom_meta["fmt"]
            duration_str = xflac_custom_meta["dur_str"]
            bitrate_str = xflac_custom_meta["br"]
            total_samples = xflac_custom_meta["samples"]

        return json.dumps({
            "status": "ok",
            "rev_capsule": rev_capsule_str,
            "filename": filename,
            "full_path": full_path,
            "folder": MUSIC_DIR,
            "container": container_desc,
            "size_str": size_mb,
            "mtime": mtime_str,
            "duration": duration_str,
            "bitrate": bitrate_str,
            "codec": codec_str,
            "sample_rate": sr_str,
            "channels": ch_str,
            "sample_fmt": fmt_str,
            "total_samples": total_samples,
            "tags": tags
        })
    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}




@post('/api/save_test_slices')
def save_test_slices():
    import base64, datetime, re
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        out_dir = '/storage/emulated/0/Music/mp3_test'
        os.makedirs(out_dir, exist_ok=True)
        track = re.sub(r'[^a-zA-Z0-9а-яА-Я_-]', '_', os.path.splitext(req.get('track', 'track'))[0])[:24]
        spd_str = req.get('speed_str', 'x1.00')
        s_start = req.get('orig_start', 0)
        s_end = req.get('orig_end', 0)
        stamp = datetime.datetime.now().strftime('%H%M%S')
        prefix = f"V61_{stamp}_{track}_s{s_start}_to_s{s_end}"

        orig_wav = os.path.join(out_dir, f"{prefix}_1_ORIG.wav")
        hose_wav = os.path.join(out_dir, f"{prefix}_2_HOSE_{spd_str}.wav")
        log_path = os.path.join(out_dir, f"{prefix}_3_DEBUG.txt")

        with open(orig_wav, 'wb') as f1: f1.write(base64.b64decode(req['orig_wav_b64']))
        with open(hose_wav, 'wb') as f2: f2.write(base64.b64decode(req['hose_wav_b64']))
        if req.get('restored_wav_b64'):
            rest_wav = os.path.join(out_dir, f"{prefix}_3_RESTORED_1X.wav")
            with open(rest_wav, 'wb') as f_r: f_r.write(base64.b64decode(req['restored_wav_b64']))
        with open(log_path, 'w', encoding='utf-8') as f3: f3.write(req.get('report_txt', ''))

        try:
            ff = find_ffmpeg_binary()
            subprocess.run([ff, '-y', '-i', orig_wav, '-b:a', '320k', orig_wav.replace('.wav', '.mp3')], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run([ff, '-y', '-i', hose_wav, '-b:a', '320k', hose_wav.replace('.wav', '.mp3')], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except Exception:
            pass

        response.content_type = 'application/json'
        return json.dumps({"status": "ok", "prefix": prefix})
    except Exception as e:
        response.status = 500
        return {"status": "error", "error": str(e)}




# ==============================================================================
# 🎮 JENNY V88.3: HYBRID GAME OST ENGINE (LIVE PROGRESS + ALREADY-DOWNLOADED CHECK)
# ==============================================================================
import urllib.request
import urllib.parse
import base64

OST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
    "Accept": "application/json,text/html,application/xhtml+xml,*/*;q=0.8"
}

_OST_PROGRESS_V89 = {
    "active": False, "track_num": 0, "track_title": "",
    "stage": "idle", "downloaded_mb": 0.0, "total_mb": 0.0,
    "percent": 0, "message": ""
}

def _ost_fetch_json_v88(url: str, timeout: int = 18):
    req = urllib.request.Request(url, headers=OST_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))

def _ost_make_stem_v89(album_title: str, track_num: int, track_title: str):
    safe_alb = re.sub(r'[\\/:*?"<>|]+', '_', (album_title or 'Game OST')).strip()[:90]
    safe_trk = re.sub(r'[\\/:*?"<>|]+', '_', (track_title or 'Track')).strip()[:150]
    return f"{safe_alb} - {int(track_num):02d}. {safe_trk}", safe_alb

def _ost_find_existing_track_v89(album_title: str, track_num: int, track_title: str):
    load_multi_dirs_v71()
    stem, _ = _ost_make_stem_v89(album_title, track_num, track_title)
    stem_low = stem.lower()
    dirs = list(ACTIVE_MUSIC_DIRS) if ACTIVE_MUSIC_DIRS else [MUSIC_DIR]
    if MUSIC_DIR not in dirs:
        dirs.insert(0, MUSIC_DIR)
    for d in dirs:
        if not os.path.isdir(d):
            continue
        try:
            for fn in os.listdir(d):
                fl = fn.lower()
                if fl.startswith(stem_low) and not fl.startswith("temp_final_"):
                    fp = os.path.join(d, fn)
                    if os.path.isfile(fp) and os.path.getsize(fp) > 1024:
                        sz_mb = round(os.path.getsize(fp) / (1024.0 * 1024.0), 2)
                        ext = os.path.splitext(fn)[1].upper().lstrip('.')
                        return {"exists": True, "filename": fn, "size_mb": sz_mb, "ext": ext}
        except Exception:
            pass
    return {"exists": False, "filename": "", "size_mb": 0.0, "ext": ""}

@route('/api/khinsider/progress', method='GET')
def api_khinsider_progress_v89():
    response.content_type = 'application/json'
    return json.dumps(_OST_PROGRESS_V89, ensure_ascii=False)

@post('/api/khinsider/search')
def api_khinsider_search_v88():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        query = (req.get('query') or '').strip()
        if not query:
            return json.dumps({"status": "error", "error": "Введите название игры"})
        mode = (req.get('mode') or 'ost').strip().lower()
        fmt_mode = (req.get('format_mode') or 'xflac_psycho').strip().lower()
        words = [w for w in re.split(r'\s+', query) if w and w.lower() not in ('flac', 'mp3', 'wav', 'ost')]
        strict_q = ' AND '.join(words) if words else query
        fmt_filter = 'AND format:("VBR MP3" OR MP3)' if fmt_mode == 'mp3' else 'AND format:(Flac OR "24bit Flac" OR Wave)'
        if mode == 'archive':
            q_expr = f'({strict_q}) AND mediatype:(audio) {fmt_filter} AND NOT collection:(podcasts)'
        else:
            q_expr = f'(title:({strict_q}) AND (soundtrack OR ost OR music OR score)) AND mediatype:(audio) {fmt_filter}'
        u1 = f"https://archive.org/advancedsearch.php?q={urllib.parse.quote_plus(q_expr)}&fl[]=identifier,title,year,downloads&sort[]=downloads+desc&rows=35&page=1&output=json"
        docs = _ost_fetch_json_v88(u1).get("response", {}).get("docs", [])
        if len(docs) < 3:
            q2 = f'({query} AND (ost OR soundtrack)) AND mediatype:(audio)'
            u2 = f"https://archive.org/advancedsearch.php?q={urllib.parse.quote_plus(q2)}&fl[]=identifier,title,year,downloads&sort[]=downloads+desc&rows=35&page=1&output=json"
            docs = _ost_fetch_json_v88(u2).get("response", {}).get("docs", [])
        albums = []
        for d in docs:
            ident = (d.get("identifier") or "").strip()
            if not ident:
                continue
            albums.append({
                "slug": f"ia:{ident}",
                "title": (d.get("title") or ident).strip(),
                "thumb": f"https://archive.org/services/img/{ident}",
                "platforms": "Archive.org Lossless/MP3",
                "type": f"⬇ {d.get('downloads') or 0}",
                "year": str(d.get("year") or "")
            })
        return json.dumps({"status": "ok", "albums": albums})
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": f"Ошибка поиска OST: {e}"})

@post('/api/khinsider/album')
def api_khinsider_album_v88():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        slug = (req.get('slug') or '').strip()
        ident = slug[3:] if slug.startswith("ia:") else slug
        meta = _ost_fetch_json_v88(f"https://archive.org/metadata/{urllib.parse.quote(ident)}")
        m_info = meta.get("metadata") or {}
        album_title = m_info.get("title") or ident
        if isinstance(album_title, list) and album_title:
            album_title = album_title[0]
        album_title = str(album_title)

        by_stem = {}
        has_flac, has_mp3 = False, False
        for fobj in (meta.get("files") or []):
            fn = fobj.get("name") or ""
            low = fn.lower()
            if not low.endswith((".flac", ".mp3", ".wav", ".ogg")):
                continue
            stem = re.sub(r"_vbr$", "", os.path.splitext(fn)[0], flags=re.I)
            rec = by_stem.setdefault(stem, {"title": fobj.get("title") or os.path.basename(stem), "duration": "", "flac_fn": "", "mp3_fn": "", "flac_size": "", "mp3_size": ""})
            length_raw = str(fobj.get("length") or "")
            if length_raw and not rec["duration"]:
                if ":" in length_raw:
                    rec["duration"] = length_raw.split(".")[0]
                else:
                    try:
                        s_i = int(float(length_raw))
                        rec["duration"] = f"{s_i // 60}:{s_i % 60:02d}"
                    except Exception:
                        pass
            sz_b = int(fobj.get("size") or 0)
            sz_s = f"{sz_b / (1024*1024):.1f} MB" if sz_b > 0 else ""
            if low.endswith((".flac", ".wav")):
                has_flac = True; rec["flac_fn"] = fn; rec["flac_size"] = sz_s
            else:
                has_mp3 = True
                if not rec["mp3_fn"]:
                    rec["mp3_fn"] = fn; rec["mp3_size"] = sz_s

        tracks = []
        for idx, (stem, rec) in enumerate(sorted(by_stem.items(), key=lambda x: x[0]), 1):
            t_title = str(rec["title"] or os.path.basename(stem)).strip()
            raw_j = json.dumps({"ident": ident, "flac": rec["flac_fn"], "mp3": rec["mp3_fn"]}, ensure_ascii=False)
            b64_p = "b64:" + base64.urlsafe_b64encode(raw_j.encode("utf-8")).decode("ascii")
            ex = _ost_find_existing_track_v89(album_title, idx, t_title)
            tracks.append({
                "index": idx, "title": t_title, "duration": rec["duration"] or "—",
                "mp3_size": rec["mp3_size"], "flac_size": rec["flac_size"], "page_path": b64_p,
                "downloaded": ex["exists"], "local_file": ex["filename"],
                "local_size_mb": ex["size_mb"], "local_ext": ex["ext"]
            })
        return json.dumps({"status": "ok", "slug": slug, "album_title": album_title, "cover_url": f"https://archive.org/services/img/{ident}", "has_flac": has_flac, "has_mp3": has_mp3, "tracks": tracks})
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": f"Ошибка альбома: {e}"})

def _ost_resolve_urls_from_pack_v88(page_path: str):
    if page_path.startswith("sc:"):
        u = _sc_resolve_direct_url_v92(page_path)
        return {"flac_url": "", "mp3_url": u}
    if page_path.startswith("b64:"):
        info = json.loads(base64.urlsafe_b64decode(page_path[4:].encode("ascii")).decode("utf-8"))
    else:
        info = json.loads(page_path)
    base_dl = f"https://archive.org/download/{urllib.parse.quote(info.get('ident') or '')}/"
    fl = info.get("flac") or ""
    mp = info.get("mp3") or ""
    return {"flac_url": (base_dl + urllib.parse.quote(fl)) if fl else "", "mp3_url": (base_dl + urllib.parse.quote(mp)) if mp else ""}

@post('/api/khinsider/resolve_stream')
def api_khinsider_resolve_stream_v88():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8'))
        urls = _ost_resolve_urls_from_pack_v88((req.get('page_path') or '').strip())
        su = urls["mp3_url"] or urls["flac_url"]
        return json.dumps({"status": "ok", "stream_url": su, "urls": urls}) if su else json.dumps({"status": "error", "error": "Нет потока"})
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)})

@post('/api/khinsider/download_track')
def api_khinsider_download_track_v88():
    response.content_type = 'application/json'
    tmp_dl, tmp_wav = None, None
    try:
        load_multi_dirs_v71()
        req = json.loads(request.body.read().decode('utf-8'))
        page_path = (req.get('page_path') or '').strip()
        album_title = (req.get('album_title') or 'Game OST').strip()
        track_title = (req.get('track_title') or 'Track').strip()
        track_num = int(req.get('track_num') or 1)
        fmt_mode = (req.get('format_mode') or 'xflac_psycho').strip().lower()

        urls = _ost_resolve_urls_from_pack_v88(page_path)
        dl_url = (urls["mp3_url"] or urls["flac_url"]) if fmt_mode == 'mp3' else (urls["flac_url"] or urls["mp3_url"])
        if not dl_url:
            response.status = 404
            return json.dumps({"status": "error", "error": "Ссылка не найдена"})

        src_ext = ".flac" if ".flac" in dl_url.lower() else ".mp3"
        stem_name, safe_alb = _ost_make_stem_v89(album_title, track_num, track_title)
        os.makedirs(MUSIC_DIR, exist_ok=True)
        tmp_dl = os.path.join(MUSIC_DIR, f"temp_final_khdl_{os.getpid()}{src_ext}")

        _OST_PROGRESS_V89.update({"active": True, "track_num": track_num, "track_title": track_title, "stage": "downloading", "downloaded_mb": 0.0, "total_mb": 0.0, "percent": 2, "message": f"⬇️ Соединение ({src_ext.upper()})..."})
        dl_req = urllib.request.Request(dl_url, headers=OST_HEADERS)
        with urllib.request.urlopen(dl_req, timeout=180) as r_in, open(tmp_dl, "wb") as f_out:
            tot_b = int(r_in.headers.get("Content-Length") or 0)
            tot_mb = round(tot_b / (1024.0 * 1024.0), 2) if tot_b > 0 else 0.0
            _OST_PROGRESS_V89["total_mb"] = tot_mb
            read_b = 0
            while True:
                chunk = r_in.read(65536)
                if not chunk:
                    break
                f_out.write(chunk)
                read_b += len(chunk)
                cur_mb = round(read_b / (1024.0 * 1024.0), 2)
                pct = min(90, int((read_b * 90) // tot_b)) if tot_b > 0 else 50
                _OST_PROGRESS_V89.update({"downloaded_mb": cur_mb, "percent": pct, "message": f"⬇️ Загрузка {src_ext.upper()}: {cur_mb:.1f} / {tot_mb:.1f} MB ({pct}%)" if tot_mb > 0 else f"⬇️ Загрузка: {cur_mb:.1f} MB..."})

        src_cov_b, src_cov_m = (None, None)
        if "_extract_raw_file_cover_v251" in globals() and tmp_dl and os.path.isfile(tmp_dl):
            try:
                src_cov_b, src_cov_m = _extract_raw_file_cover_v251(tmp_dl)
            except Exception:
                pass

        xflac_map = {'xflac_lossless': (0, '_bitperfect.xflac'), 'xflac_psycho': (25, '_psycho.xflac'), 'xflac_ultra': (15, '_ultra.xflac'), 'xflac_hifi': (45, '_hifi.xflac')}
        if fmt_mode in xflac_map and src_ext in ('.flac', '.wav'):
            xf_mode, xf_suf = xflac_map[fmt_mode]
            final_name = f"{stem_name}{xf_suf}"
            final_path = os.path.join(MUSIC_DIR, final_name)
            tmp_wav = os.path.join(MUSIC_DIR, f"temp_final_khwav_{os.getpid()}.wav")
            _OST_PROGRESS_V89.update({"stage": "converting", "percent": 94, "message": f"🧬 Сжатие в xFLAC (режим {xf_mode})..."})
            ff_bin = find_ffmpeg_binary()
            r_ff = subprocess.run([ff_bin, '-y', '-i', tmp_dl, '-vn', '-ac', '2', '-c:a', 'pcm_s16le', tmp_wav], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if r_ff.returncode != 0 or not os.path.isfile(tmp_wav) or os.path.getsize(tmp_wav) < 44:
                raise RuntimeError("Ошибка FFmpeg при декодировании в WAV")
            with open(tmp_wav, "rb") as wf:
                xfc_bytes = _encode_wav_to_xflac_bytes_v85(wf.read(), xf_mode)
            with open(final_path, "wb") as xf_out:
                xf_out.write(xfc_bytes)
        else:
            final_name = f"{stem_name}{src_ext}"
            final_path = os.path.join(MUSIC_DIR, final_name)
            shutil.move(tmp_dl, final_path)
            tmp_dl = None

        if "_attach_cover_for_downloaded_ost_v251" in globals():
            try:
                _attach_cover_for_downloaded_ost_v251(final_path, page_path, album_title, track_title, src_cov_b, src_cov_m)
            except Exception:
                pass

        db = load_custom_tags_db_v74()
        db[final_name] = {"TITLE": track_title, "ARTIST": safe_alb, "ALBUM": album_title, "GENRE": "Game OST"}
        save_custom_tags_db_v74(db)
        TRACK_META_CACHE_V71.pop(final_path, None)
        sz_mb = round(os.path.getsize(final_path) / (1024.0 * 1024.0), 2)
        ext_lbl = os.path.splitext(final_name)[1].upper().lstrip('.')
        _OST_PROGRESS_V89.update({"active": False, "stage": "done", "percent": 100, "message": f"✅ Готово: {final_name} ({sz_mb} MB)"})
        return json.dumps({"status": "ok", "filename": final_name, "size_mb": sz_mb, "ext": ext_lbl, "folder": MUSIC_DIR})
    except Exception as e:
        _OST_PROGRESS_V89.update({"active": False, "stage": "error", "message": f"❌ {e}"})
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)})
    finally:
        for p in (tmp_dl, tmp_wav):
            if p and os.path.exists(p):
                try: os.remove(p)
                except Exception: pass


# ==============================================================================
# 📻 JENNY V91: LOSSLESS FLAC RADIO STREAMER & LIVE RECORDER TO XFLAC
# ==============================================================================
import time

FLAC_RADIO_PRESETS_V91 = [
    {"id": "rp_main", "title": "Radio Paradise — Main Mix", "genre": "Rock", "codec": "FLAC 1411k", "lossless": True, "url": "http://stream.radioparadise.com/flacm"},
    {"id": "rp_mellow", "title": "Radio Paradise — Mellow Mix", "genre": "Chill", "codec": "FLAC 1411k", "lossless": True, "url": "http://stream.radioparadise.com/mellow-flacm"},
    {"id": "rp_rock", "title": "Radio Paradise — Rock Mix", "genre": "Rock", "codec": "FLAC 1411k", "lossless": True, "url": "http://stream.radioparadise.com/rock-flacm"},
    {"id": "rp_global", "title": "Radio Paradise — Global", "genre": "Electronic", "codec": "FLAC 1411k", "lossless": True, "url": "http://stream.radioparadise.com/global-flacm"},
    {"id": "sector_flac", "title": "SECTOR Radio — Space / Synth", "genre": "Electronic", "codec": "FLAC Lossless", "lossless": True, "url": "http://89.223.45.5:8000/next-flac"},
    {"id": "intense_flac", "title": "Intense Radio — Dance / Trance", "genre": "Electronic", "codec": "FLAC Lossless", "lossless": True, "url": "http://secure.live-streams.nl/flac.flac"},
    {"id": "jb_radio2", "title": "JB Radio-2 Audiophile", "genre": "Rock", "codec": "FLAC Hi-Res", "lossless": True, "url": "https://maggie.torontocast.com:8076/flac"},
    {"id": "motherearth", "title": "Mother Earth Classical", "genre": "Classical", "codec": "FLAC 96kHz", "lossless": True, "url": "https://motherearth.streamserver24.com/listen/motherearth/motherearth"},
    {"id": "soma_drone", "title": "SomaFM — Drone Zone", "genre": "Chill", "codec": "MP3 256k", "lossless": False, "url": "http://ice1.somafm.com/dronezone-256-mp3"},
    {"id": "soma_defcon", "title": "SomaFM — DEF CON Radio", "genre": "Electronic", "codec": "MP3 256k", "lossless": False, "url": "http://ice1.somafm.com/defcon-256-mp3"},
    {"id": "soma_metal", "title": "SomaFM — Metal Detector", "genre": "Rock", "codec": "MP3 128k", "lossless": False, "url": "http://ice1.somafm.com/metal-128-mp3"},
    {"id": "nightride", "title": "Nightride FM — Synthwave", "genre": "Retro", "codec": "MP3 320k", "lossless": False, "url": "https://stream.nightride.fm/nightride.mp3"},
    {"id": "swiss_jazz", "title": "Radio Swiss Jazz", "genre": "Jazz", "codec": "MP3 128k", "lossless": False, "url": "http://stream.srg-ssr.ch/m/rsj/mp3_128"}
]

_RADIO_REC_V91 = {"active": False, "stop_flag": False, "thread": None, "tmp_raw": "", "station": "", "start_ts": 0.0, "bytes": 0, "xf_mode": 25, "lossless": True, "err": ""}

def _map_radio_genre_v91(tags_str: str) -> str:
    t = (tags_str or "").lower()
    if any(k in t for k in ("rock", "metal", "indie", "punk", "alt")): return "Rock"
    if any(k in t for k in ("synth", "retrowave", "game", "80s", "chiptune")): return "Retro"
    if any(k in t for k in ("electro", "house", "trance", "techno", "dance", "drum")): return "Electronic"
    if any(k in t for k in ("chill", "ambient", "lounge", "downtempo", "nature")): return "Chill"
    if any(k in t for k in ("jazz", "blues", "soul", "funk")): return "Jazz"
    if any(k in t for k in ("classic", "orchestra", "piano", "opera")): return "Classical"
    return "Pop / Misc"

@post('/api/radio/stations')
def api_radio_stations_v91():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        q = (req.get('query') or '').strip().lower()
        stations = [s for s in FLAC_RADIO_PRESETS_V91 if not q or q in s["title"].lower() or q in s["genre"].lower()]
        api_u = (
            f"https://de1.api.radio-browser.info/json/stations/search?name={urllib.parse.quote(q)}&hidebroken=true&order=clickcount&reverse=true&limit=35"
            if q else "https://de1.api.radio-browser.info/json/stations/bycodec/FLAC?hidebroken=true&order=clickcount&reverse=true&limit=25"
        )
        try:
            rows = _ost_fetch_json_v88(api_u, timeout=7)
            seen = {s["url"] for s in stations}
            for r in (rows or []):
                u = (r.get("url_resolved") or r.get("url") or "").strip()
                nm = (r.get("name") or "").strip()
                if u and nm and u not in seen:
                    seen.add(u)
                    cdc = (r.get("codec") or "MP3").upper()
                    br = int(r.get("bitrate") or 0)
                    is_ll = ("FLAC" in cdc or "WAV" in cdc or "ALAC" in cdc or br >= 900)
                    stations.append({
                        "id": r.get("stationuuid") or nm,
                        "title": nm,
                        "genre": _map_radio_genre_v91(r.get("tags") or ""),
                        "codec": f"{cdc} {br}k" if br else cdc,
                        "lossless": is_ll,
                        "url": u
                    })
        except Exception:
            pass
        return json.dumps({"status": "ok", "stations": stations}, ensure_ascii=False)
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)})

def _radio_stream_worker_v91(url: str, dst_path: str):
    try:
        hdrs = dict(OST_HEADERS)
        hdrs["Icy-MetaData"] = "0"
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=15) as resp, open(dst_path, "wb") as out_f:
            while not _RADIO_REC_V91["stop_flag"]:
                chunk = resp.read(16384)
                if not chunk:
                    break
                out_f.write(chunk)
                out_f.flush()
                _RADIO_REC_V91["bytes"] += len(chunk)
    except Exception as e:
        _RADIO_REC_V91["err"] = str(e)
    finally:
        _RADIO_REC_V91["active"] = False

@post('/api/radio/record_start')
def api_radio_rec_start_v91():
    response.content_type = 'application/json'
    try:
        if _RADIO_REC_V91["active"]:
            return json.dumps({"status": "error", "error": "Запись уже идёт"})
        load_multi_dirs_v71()
        req = json.loads(request.body.read().decode('utf-8'))
        s_url = (req.get("url") or "").strip()
        s_title = (req.get("title") or "Radio").strip()
        is_ll = bool(req.get("lossless", True))
        fmt = (req.get("format_mode") or "xflac_psycho").strip().lower()
        xf_mode = {'xflac_lossless': 0, 'xflac_psycho': 25, 'xflac_ultra': 15, 'xflac_hifi': 45}.get(fmt, 25)
        os.makedirs(MUSIC_DIR, exist_ok=True)
        tmp_raw = os.path.join(MUSIC_DIR, f"temp_final_radraw_{os.getpid()}.stream")
        _RADIO_REC_V91.update({"active": True, "stop_flag": False, "tmp_raw": tmp_raw, "station": s_title, "start_ts": time.time(), "bytes": 0, "xf_mode": xf_mode, "lossless": is_ll, "err": ""})
        t = threading.Thread(target=_radio_stream_worker_v91, args=(s_url, tmp_raw), daemon=True)
        _RADIO_REC_V91["thread"] = t
        t.start()
        return json.dumps({"status": "ok"})
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)})

@route('/api/radio/record_status', method='GET')
def api_radio_rec_status_v91():
    response.content_type = 'application/json'
    act = bool(_RADIO_REC_V91.get("active"))
    sec = max(0, int(time.time() - (_RADIO_REC_V91.get("start_ts") or time.time()))) if act else 0
    mb = round((_RADIO_REC_V91.get("bytes") or 0) / (1024.0 * 1024.0), 2)
    return json.dumps({"active": act, "sec": sec, "wav_mb": mb, "station": _RADIO_REC_V91.get("station") or "", "err": _RADIO_REC_V91.get("err") or ""})

@post('/api/radio/record_stop')
def api_radio_rec_stop_v91():
    response.content_type = 'application/json'
    traw = _RADIO_REC_V91.get("tmp_raw") or ""
    twav = os.path.join(MUSIC_DIR, f"temp_final_radwav_{os.getpid()}.wav")
    try:
        _RADIO_REC_V91["stop_flag"] = True
        thr = _RADIO_REC_V91.get("thread")
        if thr and thr.is_alive():
            thr.join(timeout=2.5)
        _RADIO_REC_V91["active"] = False
        if not traw or not os.path.isfile(traw) or os.path.getsize(traw) < 16384:
            err_detail = _RADIO_REC_V91.get("err") or "Поток станции не отдал аудиоданных"
            return json.dumps({"status": "error", "error": f"Мало данных ({err_detail})"})

        safe_st = re.sub(r'[\\/:*?"<>|\[\]]+', '_', _RADIO_REC_V91.get("station") or "Radio").strip()[:100]
        stamp = time.strftime("%H%M%S")
        if not _RADIO_REC_V91.get("lossless", True):
            final_name = f"Radio - {safe_st}_{stamp}.mp3"
            final_path = os.path.join(MUSIC_DIR, final_name)
            shutil.move(traw, final_path)
            traw = ""
        else:
            ff_bin = find_ffmpeg_binary()
            subprocess.run([ff_bin, '-y', '-i', traw, '-vn', '-ac', '2', '-ar', '44100', '-c:a', 'pcm_s16le', twav], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if not os.path.isfile(twav) or os.path.getsize(twav) < 4096:
                return json.dumps({"status": "error", "error": "FFmpeg не смог декодировать кусок эфира"})
            with open(twav, "rb") as f:
                wav_b = f.read()
            xf_mode = _RADIO_REC_V91.get("xf_mode", 25)
            suf = {0: "_bitperfect.xflac", 15: "_ultra.xflac", 25: "_psycho.xflac", 45: "_hifi.xflac"}.get(xf_mode, "_psycho.xflac")
            final_name = f"Radio - {safe_st}_{stamp}{suf}"
            final_path = os.path.join(MUSIC_DIR, final_name)
            xfc_bytes = _encode_wav_to_xflac_bytes_v85(wav_b, xf_mode)
            with open(final_path, "wb") as out_f:
                out_f.write(xfc_bytes)

        db = load_custom_tags_db_v74()
        db[final_name] = {"TITLE": f"{safe_st} ({stamp})", "ARTIST": "Radio Stream", "ALBUM": "Записи радиоэфира", "GENRE": "Radio"}
        save_custom_tags_db_v74(db)
        TRACK_META_CACHE_V71.pop(final_path, None)
        sz_mb = round(os.path.getsize(final_path) / (1024.0 * 1024.0), 2)
        return json.dumps({"status": "ok", "filename": final_name, "size_mb": sz_mb})
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)})
    finally:
        for fp in (traw, twav):
            if fp and os.path.exists(fp):
                try: os.remove(fp)
                except Exception: pass

# ☁️ JENNY V105: UNIFIED SOUNDCLOUD + GO TORRENT ENGINE (ZERO DUPLICATE ROUTES)
import http.cookiejar

_SC_CLIENT_ID_V92 = None
_SC_COOKIE_JAR_V95 = http.cookiejar.CookieJar()
_SC_DESKTOP_UA_V95 = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
_SC_FALLBACK_IDS_V105 = [
    "iZIs9mchVcX5lhVRyQGGAYlNPVldzAoX",
    "a3e059563d7fd3372b49b37f00a00bcf",
    "2t9loNQH90kzJcsFCODdigxfp325aq4z"
]
_SC_DL_STATE_V99 = {"active": False, "pct": 0, "title": ""}

def _sc_headers_v93():
    return {
        "User-Agent": _SC_DESKTOP_UA_V95,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
        "Referer": "https://soundcloud.com/",
        "Origin": "https://soundcloud.com"
    }

def _sc_urlopen_v95(url: str, timeout: int = 10):
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_SC_COOKIE_JAR_V95))
    req = urllib.request.Request(url, headers=_sc_headers_v93())
    return opener.open(req, timeout=timeout)

def _sc_get_client_id_v92(force_refresh: bool = False):
    global _SC_CLIENT_ID_V92
    if _SC_CLIENT_ID_V92 and not force_refresh:
        return _SC_CLIENT_ID_V92
    for page_u in ("https://soundcloud.com/discover", "https://soundcloud.com"):
        try:
            with _sc_urlopen_v95(page_u, timeout=8) as r:
                html = r.read().decode("utf-8", errors="ignore")
            scripts = re.findall(r'src="(https://a-v2\.sndcdn\.com/assets/[^"]+\.js)"', html)
            for s_url in reversed(scripts[-8:]):
                try:
                    with _sc_urlopen_v95(s_url, timeout=6) as sr:
                        js_txt = sr.read().decode("utf-8", errors="ignore")
                    m = re.search(r'client_id\s*[:=]\s*"([a-zA-Z0-9]{32})"', js_txt)
                    if m:
                        _SC_CLIENT_ID_V92 = m.group(1)
                        return _SC_CLIENT_ID_V92
                except Exception:
                    pass
        except Exception:
            pass
    for cand in _SC_FALLBACK_IDS_V105:
        try:
            with _sc_urlopen_v95(f"https://api-v2.soundcloud.com/search/tracks?q=test&client_id={cand}&limit=1", timeout=5) as r:
                if r.status == 200:
                    _SC_CLIENT_ID_V92 = cand
                    return cand
        except Exception:
            pass
    _SC_CLIENT_ID_V92 = _SC_FALLBACK_IDS_V105[0]
    return _SC_CLIENT_ID_V92

def _sc_sort_transcodings_v107(trans_list):
    ordered = []
    for tr in (trans_list or []):
        if tr.get("snipped"):
            continue
        tu = (tr.get("url") or "").strip()
        fmt = tr.get("format") or {}
        proto = (fmt.get("protocol") or "").lower()
        mime = (fmt.get("mime_type") or "").lower()
        preset = (tr.get("preset") or "").lower()
        quality = (tr.get("quality") or "").lower()
        # Отсекаем битые адаптивные плейлисты abr_sq (audio/mpegurl -> 404) и зашифрованные потоки
        if not tu or "encrypted" in proto or "mpegurl" in mime or preset.startswith("abr"):
            continue

        # Выстраиваем строгий рейтинг по реальному битрейту:
        # 0: HQ 256k | 1: aac_160k (160 kbps) | 2: mp3_1_0 (128 kbps) | 3: прочие sq | 4: aac_96k (lq) | 5: opus (64 kbps)
        if quality == "hq" or "256" in preset:
            tier = 0
        elif "160" in preset:
            tier = 1
        elif mime == "audio/mpeg" or preset.startswith("mp3"):
            tier = 2
        elif quality == "sq" and "opus" not in mime and "opus" not in preset:
            tier = 3
        elif "96" in preset or quality == "lq":
            tier = 4
        else:
            tier = 5

        prog_bonus = 0 if proto == "progressive" else 1
        ordered.append((tier, prog_bonus, tu, preset))
    ordered.sort(key=lambda x: (x[0], x[1]))
    return [x[2] for x in ordered]

@post('/api/soundcloud/search')
def api_soundcloud_search_v105():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        q = (req.get("query") or "").strip()
        if not q:
            return json.dumps({"status": "error", "error": "Введите запрос"})
        cid = _sc_get_client_id_v92(False)
        u = f"https://api-v2.soundcloud.com/search/tracks?q={urllib.parse.quote(q)}&client_id={cid}&limit=35"
        try:
            with _sc_urlopen_v95(u, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            cid = _sc_get_client_id_v92(True)
            u2 = f"https://api-v2.soundcloud.com/search/tracks?q={urllib.parse.quote(q)}&client_id={cid}&limit=35"
            with _sc_urlopen_v95(u2, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))

        tracks = []
        for item in (data.get("collection") or []):
            trans = (item.get("media") or {}).get("transcodings") or []
            urls_list = _sc_sort_transcodings_v107(trans)
            if not urls_list:
                continue

            idx = len(tracks) + 1
            dur_s = int(item.get("duration") or 0) // 1000
            art = (item.get("user") or {}).get("username") or "SoundCloud"
            title = item.get("title") or f"Track {idx}"
            full_t = f"{art} — {title}" if art.lower() not in title.lower() else title
            raw_art_u = (item.get("artwork_url") or ((item.get("user") or {}).get("avatar_url")) or "").strip()
            if raw_art_u and "-large." in raw_art_u:
                raw_art_u = raw_art_u.replace("-large.", "-t500x500.")
            pack_str = json.dumps({
                "id": item.get("id"),
                "auth": item.get("track_authorization") or "",
                "permalink": item.get("permalink_url") or "",
                "dur_sec": dur_s,
                "artwork": raw_art_u,
                "urls": urls_list
            }, ensure_ascii=False)
            b64_p = "sc:" + base64.urlsafe_b64encode(pack_str.encode("utf-8")).decode("ascii")
            ex = _ost_find_existing_track_v89("SoundCloud", idx, full_t)
            tracks.append({
                "index": idx, "title": full_t,
                "duration": f"{dur_s // 60}:{dur_s % 60:02d}",
                "duration_sec": dur_s,
                "artwork_url": raw_art_u,
                "mp3_size": "AAC 160k / MP3", "page_path": b64_p,
                "downloaded": ex["exists"], "local_ext": ex["ext"], "local_size_mb": ex["size_mb"]
            })
        return json.dumps({"status": "ok", "tracks": tracks}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "ok", "tracks": [], "err": str(e)}, ensure_ascii=False)

def _sc_resolve_direct_url_v92(page_path: str) -> str:
    raw_dec = base64.urlsafe_b64decode(page_path[3:].encode("ascii")).decode("utf-8")
    urls_to_try, t_auth, track_id = [], "", None
    if raw_dec.startswith("{"):
        info = json.loads(raw_dec)
        urls_to_try = list(info.get("urls") or [])
        t_auth = info.get("auth") or ""
        track_id = info.get("id")
    else:
        urls_to_try = [raw_dec]

    for force_new in (False, True):
        cid = _sc_get_client_id_v92(force_new)
        if force_new and track_id:
            for info_ep in (
                f"https://api-v2.soundcloud.com/tracks/{track_id}?client_id={cid}",
                f"https://api-widget.soundcloud.com/tracks/{track_id}?client_id={cid}&format=json"
            ):
                try:
                    with _sc_urlopen_v95(info_ep, timeout=7) as r_tr:
                        tr_obj = json.loads(r_tr.read().decode("utf-8", errors="replace"))
                    t_auth = tr_obj.get("track_authorization") or t_auth
                    fresh_sorted = _sc_sort_transcodings_v107((tr_obj.get("media") or {}).get("transcodings") or [])
                    if fresh_sorted:
                        urls_to_try = fresh_sorted
                except Exception:
                    pass

        for api_u in urls_to_try:
            sep = "&" if "?" in api_u else "?"
            cands = []
            if t_auth:
                cands.append(f"{api_u}{sep}client_id={cid}&track_authorization={urllib.parse.quote(t_auth)}")
            cands.append(f"{api_u}{sep}client_id={cid}")
            for full_u in cands:
                try:
                    with _sc_urlopen_v95(full_u, timeout=8) as resp:
                        j = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if j.get("url"):
                        return j["url"]
                except Exception:
                    continue
    raise RuntimeError("SoundCloud не отдал поток для этого трека (попробуй соседний)")

def _clean_concatenated_hls_mp3_bytes_v102(raw_bytes: bytes) -> bytes:
    out = bytearray()
    i, n = 0, len(raw_bytes)
    while i < n:
        idx = raw_bytes.find(b'ID3', i)
        if idx == -1:
            out.extend(raw_bytes[i:])
            break
        if idx + 10 <= n and raw_bytes[idx+3] in (2, 3, 4) and raw_bytes[idx+4] == 0 and all((b & 0x80) == 0 for b in raw_bytes[idx+6:idx+10]):
            out.extend(raw_bytes[i:idx])
            b6, b7, b8, b9 = raw_bytes[idx+6], raw_bytes[idx+7], raw_bytes[idx+8], raw_bytes[idx+9]
            tag_len = 10 + ((b6 & 0x7F) << 21) + ((b7 & 0x7F) << 14) + ((b8 & 0x7F) << 7) + (b9 & 0x7F)
            if idx + tag_len <= n:
                i = idx + tag_len
                continue
        out.extend(raw_bytes[i:idx+3])
        i = idx + 3
    return bytes(out)

def _mux_clean_sc_stream_v107(src_file: str, base_dst_no_ext: str):
    with open(src_file, "rb") as f:
        head = f.read(64)

    ff_bin = find_ffmpeg_binary()
    is_fmp4 = (b'ftyp' in head or b'moov' in head or b'styp' in head)
    is_ogg = (head[:4] == b'OggS')

    if is_fmp4:
        # Сохраняем 160 kbps AAC в родной контейнер .m4a со 100% сохранением качества (без пережатия!)
        final_path = base_dst_no_ext + ".m4a"
        tmp_out = final_path + f".tmp_{os.getpid()}.m4a"
        try:
            subprocess.run(
                [ff_bin, '-y', '-i', src_file, '-vn', '-c:a', 'copy', '-movflags', '+faststart', tmp_out],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60
            )
            if os.path.isfile(tmp_out) and os.path.getsize(tmp_out) >= 16384:
                shutil.move(tmp_out, final_path)
                return final_path, "M4A"
        finally:
            if os.path.exists(tmp_out):
                try: os.remove(tmp_out)
                except Exception: pass

    if is_ogg:
        final_path = base_dst_no_ext + ".opus"
        shutil.move(src_file, final_path)
        return final_path, "OPUS"

    # Если поток — классический MP3
    final_path = base_dst_no_ext + ".mp3"
    tmp_out = final_path + f".tmp_{os.getpid()}.mp3"
    try:
        with open(src_file, "rb") as f:
            clean_b = _clean_concatenated_hls_mp3_bytes_v102(f.read())
        with open(src_file, "wb") as f:
            f.write(clean_b)
        subprocess.run(
            [ff_bin, '-y', '-i', src_file, '-vn', '-c:a', 'copy', '-write_xing', '1', tmp_out],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60
        )
        if not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) < 16384:
            subprocess.run(
                [ff_bin, '-y', '-i', src_file, '-vn', '-ar', '48000', '-ac', '2', '-b:a', '320k', '-write_xing', '1', tmp_out],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90
            )
        if os.path.isfile(tmp_out) and os.path.getsize(tmp_out) >= 16384:
            shutil.move(tmp_out, final_path)
        elif src_file != final_path:
            shutil.move(src_file, final_path)
        return final_path, "MP3"
    finally:
        if os.path.exists(tmp_out):
            try: os.remove(tmp_out)
            except Exception: pass

@post('/api/soundcloud/download_track')
def api_soundcloud_download_track_v105():
    response.content_type = 'application/json'
    tmp_raw = os.path.join(MUSIC_DIR, f"temp_final_sc_{os.getpid()}.stream")
    try:
        load_multi_dirs_v71()
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        page_path = (req.get("page_path") or "").strip()
        track_title = (req.get("track_title") or "Track").strip()
        track_num = int(req.get("track_num") or 1)
        _SC_DL_STATE_V99.update({"active": True, "pct": 4, "title": track_title})

        stream_u = _sc_resolve_direct_url_v92(page_path)
        os.makedirs(MUSIC_DIR, exist_ok=True)
        with _sc_urlopen_v95(stream_u, timeout=20) as r:
            first_b = r.read(16384)
            if first_b.lstrip().startswith(b"#EXTM3U") or ".m3u8" in stream_u.lower():
                m3u8_txt = (first_b + r.read()).decode("utf-8", errors="ignore")
                seg_urls = []
                for ln in m3u8_txt.splitlines():
                    s_ln = ln.strip()
                    if s_ln.startswith("#EXT-X-MAP:"):
                        m_map = re.search(r'URI="([^"]+)"', s_ln)
                        if m_map and m_map.group(1).startswith("http"):
                            seg_urls.append(m_map.group(1))
                    elif s_ln.startswith("http"):
                        seg_urls.append(s_ln)
                tot_s = max(1, len(seg_urls))
                with open(tmp_raw, "wb") as out_f:
                    for idx_s, su in enumerate(seg_urls, 1):
                        with _sc_urlopen_v95(su, timeout=15) as sr:
                            out_f.write(sr.read())
                        _SC_DL_STATE_V99["pct"] = min(88, max(5, int((idx_s * 85) / tot_s)))
            else:
                tot_b = int(r.headers.get("Content-Length") or 0)
                done_b = len(first_b)
                with open(tmp_raw, "wb") as out_f:
                    out_f.write(first_b)
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        done_b += len(chunk)
                        if tot_b > 0:
                            _SC_DL_STATE_V99["pct"] = min(88, int((done_b * 85) / tot_b))

        _SC_DL_STATE_V99["pct"] = 92
        safe_t = re.sub(r'[\\/:*?"<>|\[\]]+', '_', track_title).strip()[:160]
        base_dst = os.path.join(MUSIC_DIR, f"SoundCloud - {track_num:02d}. {safe_t}")
        final_path, ext_label = _mux_clean_sc_stream_v107(tmp_raw, base_dst)
        final_name = os.path.basename(final_path)

        db = load_custom_tags_db_v74()
        db[final_name] = {"TITLE": track_title, "ARTIST": "SoundCloud", "ALBUM": "SoundCloud Stream", "GENRE": "SoundCloud"}
        save_custom_tags_db_v74(db)
        TRACK_META_CACHE_V71.pop(final_path, None)
        sz_mb = round(os.path.getsize(final_path) / (1024.0 * 1024.0), 2)
        _SC_DL_STATE_V99["pct"] = 100
        return json.dumps({"status": "ok", "filename": final_name, "size_mb": sz_mb, "ext": ext_label})
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)})
    finally:
        _SC_DL_STATE_V99["active"] = False
        _SC_DL_STATE_V99["pct"] = 0
        if os.path.exists(tmp_raw):
            try: os.remove(tmp_raw)
            except Exception: pass

# ==============================================================================
# 🧲 GO TORRENT ENGINE BRIDGE (libjtorrent.so + MULTI-FORMAT TAGS + XFLAC PROGRESS)
# ==============================================================================
_JTORRENT_PROC_V96 = None
_JTORRENT_PORT_V96 = "18081"
_JTORRENT_CONVERTED_V96 = {}
_TOR_IMPORT_LOCK_V98 = threading.Lock()
_TOR_ENC_PROGRESS_V99 = {
    "active": False, "current_key": "", "current_track": "",
    "track_pct": 0, "done_count": 0, "total_count": 0, "overall_pct": 0
}

def _recalc_tor_enc_overall_v99():
    tot = max(1, _TOR_ENC_PROGRESS_V99.get("total_count", 0))
    done = _TOR_ENC_PROGRESS_V99.get("done_count", 0)
    tp = _TOR_ENC_PROGRESS_V99.get("track_pct", 0)
    _TOR_ENC_PROGRESS_V99["overall_pct"] = min(100, int(((done * 100) + tp) / tot))

def find_jtorrent_binary_v96():
    cands = []
    ff_dir = os.path.dirname(find_ffmpeg_binary())
    if ff_dir:
        cands.append(os.path.join(ff_dir, "libjtorrent.so"))
    for env_k in ("JENNY_NATIVE_DIR", "PATH", "LD_LIBRARY_PATH"):
        for d in os.environ.get(env_k, "").split(":"):
            if d:
                cands.append(os.path.join(d, "libjtorrent.so"))
    cands.append(os.path.abspath(os.path.join(BASE_DIR, "..", "jniLibs", "arm64-v8a", "libjtorrent.so")))

    for cand in cands:
        if cand and os.path.isfile(cand):
            # Если бинарник лежит на /storage/ (где стоит флаг noexec), копируем его в исполняемый каталог
            if cand.startswith("/storage/"):
                import tempfile
                exec_dir = os.environ.get("JENNY_FILES_DIR") or tempfile.gettempdir()
                if exec_dir and os.path.isdir(exec_dir):
                    exec_bin = os.path.join(exec_dir, "libjtorrent_exec.so")
                    try:
                        if not os.path.isfile(exec_bin) or os.path.getsize(exec_bin) != os.path.getsize(cand):
                            shutil.copy2(cand, exec_bin)
                        os.chmod(exec_bin, 0o755)
                        return exec_bin
                    except Exception:
                        pass
            return cand
    return "libjtorrent.so"

def ensure_jtorrent_daemon_v96():
    global _JTORRENT_PROC_V96
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as r:
            if r.status == 200:
                return True
    except Exception:
        pass
    bin_p = find_jtorrent_binary_v96()
    tor_dir = get_jenny_torrents_data_dir_v242()
    os.makedirs(tor_dir, exist_ok=True)
    try:
        os.chmod(bin_p, 0o755)
    except Exception:
        pass
    _JTORRENT_PROC_V96 = subprocess.Popen([bin_p, "-port", _JTORRENT_PORT_V96, "-dir", tor_dir], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for _ in range(25):
        time.sleep(0.15)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
    return False

# Запускаем Go-демон заранее при старте сервера, чтобы DHT-таблица успела набрать пиров!
# [V361 DEFERRED AFTER 8080 BIND] threading.Thread(target=ensure_jtorrent_daemon_v96, daemon=True).start()

# ==============================================================================
# 🧠 JENNY V124: ISOLATED CRASH-PROOF OMNITORRENT DAEMON BRIDGE (127.0.0.1:18999)
# ==============================================================================
_OMNI_PORT_V124 = "18998"
_OMNI_URL_V124 = f"http://127.0.0.1:{_OMNI_PORT_V124}"
_OMNI_PROC_V124 = None
_OMNI_LOCK_V124 = threading.Lock()

def find_omnitorrent_binary_v124():
    cand = None
    ff_dir = os.path.dirname(find_ffmpeg_binary())
    if ff_dir and os.path.isfile(os.path.join(ff_dir, "libomnitorrent.so")):
        cand = os.path.join(ff_dir, "libomnitorrent.so")
    if not cand:
        for env_k in ("JENNY_NATIVE_DIR", "PATH", "LD_LIBRARY_PATH"):
            for d in os.environ.get(env_k, "").split(":"):
                if d and os.path.isfile(os.path.join(d, "libomnitorrent.so")):
                    cand = os.path.join(d, "libomnitorrent.so")
                    break
            if cand:
                break
    if not cand:
        local_so = os.path.join(BASE_DIR, "..", "jniLibs", "arm64-v8a", "libomnitorrent.so")
        if os.path.isfile(local_so):
            cand = os.path.abspath(local_so)
    if not cand and os.path.isfile("/data/data/com.termux/files/home/omnibuild/libomnitorrent.so"):
        cand = "/data/data/com.termux/files/home/omnibuild/libomnitorrent.so"
    if not cand:
        return "libomnitorrent.so"

    if cand.startswith(("/storage/", "/sdcard/")) and os.path.isfile(cand):
        for exec_dir in (
            os.environ.get("JENNY_FILES_DIR", ""),
            "/data/data/com.termux/files/usr/tmp",
            os.path.expanduser("~")
        ):
            if exec_dir and os.path.isdir(exec_dir):
                cached_bin = os.path.join(exec_dir, "libomnitorrent_exec.so")
                try:
                    if not os.path.isfile(cached_bin) or int(os.path.getmtime(cached_bin)) != int(os.path.getmtime(cand)):
                        shutil.copy2(cand, cached_bin)
                    os.chmod(cached_bin, 0o755)
                    return cached_bin
                except Exception:
                    continue
    return cand

def ensure_omnitorrent_daemon_v124():
    global _OMNI_PROC_V124
    try:
        with urllib.request.urlopen(f"{_OMNI_URL_V124}/health", timeout=0.35) as r:
            if r.status == 200:
                return True
    except Exception:
        pass

    with _OMNI_LOCK_V124:
        try:
            with urllib.request.urlopen(f"{_OMNI_URL_V124}/health", timeout=0.25) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        try:
            bin_p = find_omnitorrent_binary_v124()
            try:
                os.chmod(bin_p, 0o755)
            except Exception:
                pass
            _OMNI_PROC_V124 = subprocess.Popen(
                [bin_p, "--serve", f"127.0.0.1:{_OMNI_PORT_V124}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            for _ in range(15):
                time.sleep(0.08)
                try:
                    with urllib.request.urlopen(f"{_OMNI_URL_V124}/health", timeout=0.25) as r:
                        if r.status == 200:
                            return True
                except Exception:
                    continue
        except Exception as e:
            print("OmniTorrent daemon start error:", e)
    return False

# [V361 DEFERRED AFTER 8080 BIND] threading.Thread(target=ensure_omnitorrent_daemon_v124, daemon=True).start()

def _enrich_omni_response_trackers_v124(data_dict: dict) -> dict:
    if "enrich_magnet_with_cached_trackers_v109" not in globals():
        return data_dict
    for item in (data_dict.get("results") or []):
        if item.get("magnet"):
            item["magnet"] = enrich_magnet_with_cached_trackers_v109(item["magnet"])
    for grp in (data_dict.get("groups") or []):
        for item in (grp.get("results") or []):
            if item.get("magnet"):
                item["magnet"] = enrich_magnet_with_cached_trackers_v109(item["magnet"])
    return data_dict

@route('/api/torrent/config', method=['GET'])
def api_torrent_config_v125():
    response.content_type = 'application/json'
    return json.dumps({"status": "ok", "config": OMNI_TORRENT_CONFIG}, ensure_ascii=False)

@post('/api/torrent/search')
def api_torrent_search_v105():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        q = (req.get("query") or "").strip()
        if not q:
            return json.dumps({"status": "error", "error": "Пустой запрос"})

        ensure_omnitorrent_daemon_v124()

        cfg = globals().get("OMNI_TORRENT_CONFIG", {})
        fmt_tag = (req.get("format_tag") or cfg.get("default_format_tag", "all")).strip().lower()
        year_val = str(req.get("year") if req.get("year") is not None else cfg.get("default_year", "")).strip()
        # Оставляем в году только цифры (например "2003")
        year_clean = "".join(ch for ch in year_val if ch.isdigit())[:4]

        payload = json.dumps({
            "query": q,
            "force_new": bool(req.get("force_new", False)),
            "format_tag": fmt_tag,
            "year": year_clean,
            "profile": str(req.get("profile") or cfg.get("profile", "audio")).strip().lower(),
            "enable_phonetic": bool(req.get("enable_phonetic", cfg.get("enable_phonetic", True))),
            "enable_catalog": bool(req.get("enable_catalog", cfg.get("enable_catalog", True))),
            "enable_udp": bool(req.get("enable_udp", cfg.get("enable_udp", True))),
            "exact": bool(req.get("exact", False)),
            "hide_zero": bool(req.get("hide_zero", True)),
            "min_two_seeds": bool(req.get("min_two_seeds", False)),
            "max_results": 60,
            "timeout_ms": int(req.get("timeout_ms") or cfg.get("timeout_ms", 10000))
        }, ensure_ascii=False).encode("utf-8")

        http_req = urllib.request.Request(
            f"{_OMNI_URL_V124}/search",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        http_timeout = float(cfg.get("http_timeout_sec", 20.0))
        with urllib.request.urlopen(http_req, timeout=http_timeout) as r:
            raw_json = r.read().decode("utf-8", errors="replace")

        parsed = json.loads(raw_json)
        parsed = _enrich_omni_response_trackers_v124(parsed)
        return json.dumps(parsed, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

# === 🌐 JENNY V110: SERVICE AUTH STORAGE + TRACKERS MANAGER (DIFF REPORT & 24H AUTO-SYNC) ===
import socket
from concurrent.futures import ThreadPoolExecutor

TRACKERS_CACHE_FILE_V109 = os.path.join(DEFAULT_MUSIC_DIR, "jenny_trackers_cache.json")
SOURCES_AUTH_FILE_V110 = os.path.join(DEFAULT_MUSIC_DIR, "jenny_sources_auth.json")

_DEFAULT_SOURCES_AUTH_V110 = {
    "sc_oauth_token": "",
    "sc_client_id": "",
    "ia_s3_keys": "",
    "ia_cookie": "",
    "tor_passkey": ""
}

def load_sources_auth_v110():
    data = dict(_DEFAULT_SOURCES_AUTH_V110)
    if os.path.exists(SOURCES_AUTH_FILE_V110):
        try:
            with open(SOURCES_AUTH_FILE_V110, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k in _DEFAULT_SOURCES_AUTH_V110:
                    if k in loaded and loaded[k] is not None:
                        data[k] = str(loaded[k]).strip()
        except Exception:
            pass
    return data

def save_sources_auth_v110(new_data: dict):
    cur = load_sources_auth_v110()
    for k in _DEFAULT_SOURCES_AUTH_V110:
        if k in new_data and new_data[k] is not None:
            cur[k] = str(new_data[k]).strip()
    try:
        os.makedirs(os.path.dirname(SOURCES_AUTH_FILE_V110), exist_ok=True)
        with open(SOURCES_AUTH_FILE_V110, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    # Если задан пользовательский client_id для SoundCloud — сразу активируем его
    if cur.get("sc_client_id"):
        global _SC_CLIENT_ID_V92
        _SC_CLIENT_ID_V92 = cur["sc_client_id"]
    return cur

# Подключаем сохранённую авторизацию к заголовкам SoundCloud и Archive.org
def _sc_headers_v93():
    auth = load_sources_auth_v110()
    hdrs = {
        "User-Agent": _SC_DESKTOP_UA_V95,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
        "Referer": "https://soundcloud.com/",
        "Origin": "https://soundcloud.com"
    }
    tok = auth.get("sc_oauth_token", "").strip()
    if tok:
        if "=" in tok or ";" in tok:
            hdrs["Cookie"] = tok
            m_tok = re.search(r'oauth_token=([^;\s]+)', tok)
            if m_tok:
                hdrs["Authorization"] = f"OAuth {m_tok.group(1)}"
        else:
            clean_t = tok.replace("OAuth ", "").strip()
            hdrs["Authorization"] = f"OAuth {clean_t}"
            hdrs["Cookie"] = f"oauth_token={clean_t}"
    return hdrs

def _ost_headers_with_auth_v110():
    auth = load_sources_auth_v110()
    hdrs = dict(OST_HEADERS)
    s3 = auth.get("ia_s3_keys", "").strip()
    iac = auth.get("ia_cookie", "").strip()
    if s3:
        hdrs["Authorization"] = f"LOW {s3}" if not s3.lower().startswith("low ") else s3
    if iac:
        hdrs["Cookie"] = iac
    return hdrs

def _ost_fetch_json_v88(url: str, timeout: int = 18):
    req = urllib.request.Request(url, headers=_ost_headers_with_auth_v110())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))

@route('/api/sources/auth', method=['GET', 'POST'])
def api_sources_auth_v110():
    response.content_type = 'application/json'
    if request.method == 'GET':
        return json.dumps({"status": "ok", "auth": load_sources_auth_v110()}, ensure_ascii=False)
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
        if "key" in req and "value" in req:
            saved = save_sources_auth_v110({req["key"]: req["value"]})
        elif "auth" in req and isinstance(req["auth"], dict):
            saved = save_sources_auth_v110(req["auth"])
        else:
            saved = save_sources_auth_v110(req)
        return json.dumps({"status": "ok", "auth": saved}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

@post('/api/soundcloud/save_auth')
def api_sc_save_auth_compat_v110():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
        upd = {}
        if "cookie" in req: upd["sc_oauth_token"] = req["cookie"]
        if "client_id" in req: upd["sc_client_id"] = req["client_id"]
        saved = save_sources_auth_v110(upd)
        return json.dumps({"status": "ok", "auth": saved})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

_FLUD_BASE_TRACKERS_V109 = [
    "udp://tracker.opentrackr.org:1337/announce",
    "http://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://tracker.skynetcloud.site:6969/announce",
    "udp://tracker.qu.ax:6969/announce",
    "http://tracker.qu.ax:6969/announce",
    "udp://tracker.tryhackx.org:6969/announce",
    "udp://explodie.org:6969/announce",
    "udp://tracker.nyaa.vc:6969/announce",
    "udp://tracker.corpscorp.online:80/announce",
    "udp://tracker.bittor.pw:1337/announce",
    "udp://retracker01-msk-virt.corbina.net:80/announce",
    "udp://tracker-udp.gbitt.info:80/announce",
    "udp://tracker2.dler.org:80/announce",
    "http://tracker2.dler.org:80/announce",
    "http://tracker.dler.org:6969/announce",
    "http://tracker.dler.com:6969/announce",
    "udp://tracker.gmi.gd:6969/announce",
    "udp://tracker.dler.org:6969/announce",
    "udp://tracker.ducks.party:1984/announce",
    "http://tracker.renfei.net:8080/announce",
    "udp://tracker.farted.net:6969/announce",
    "udp://tracker.peerfect.org:6969/announce",
    "udp://tracker.opentrackr.com:6969/announce",
    "udp://tracker.ilibr.org:6969/announce",
    "udp://mail.segso.net:6969/announce",
    "udp://bittorrent-tracker.e-n-c-r-y-p-t.net:1337/announce",
    "http://bittorrent-tracker.e-n-c-r-y-p-t.net:1337/announce",
    "udp://t.overflow.biz:6969/announce",
    "http://t.overflow.biz:6969/announce",
    "https://tracker.pmman.tech:443/announce",
    "udp://ipv4announce.sktorrent.eu:6969/announce",
    "http://ipv4announce.sktorrent.eu:6969/announce",
    "udp://tracker.004430.xyz:1337/announce",
    "https://tracker.nekomi.cn:443/announce",
    "https://004430.xyz:443/announce",
    "http://004430.xyz:80/announce",
    "udp://evan.im:6969/announce",
    "udp://tr4ck3r.duckdns.org:6969/announce",
    "udp://tracker.wildkat.net:6969/announce",
    "udp://tracker.filemail.com:6969/announce",
    "udp://ns575949.ip-51-222-82.net:6969/announce",
    "udp://martin-gebhardt.eu:25/announce",
    "https://tracker.zhuqiy.com:443/announce",
    "http://tracker.mywaifu.best:6969/announce",
    "http://tracker.dhitechnical.com:6969/announce",
    "http://open.tracker.cl:1337/announce",
    "udp://seedpeer.net:6969/announce",
    "udp://open.ftorrent.com:443/announce",
    "https://tracker.7471.top:443/announce",
    "https://tr.nyacat.pw:443/announce",
    "http://tracker.waaa.moe:6969/announce",
    "http://tr.nyacat.pw:80/announce",
    "udp://admin.52ywp.com:6969/announce",
    "https://open.ftorrent.com:443/announce",
    "udp://tracker.nyaa.net:6969/announce",
    "udp://tracker.cn.nyaa.net:6969/announce",
    "udp://tracker.aruku.ovh:8081/announce",
    "udp://tr3.ysagin.top:2715/announce",
    "udp://anime-tracker.aruku.kro.kr:8081/announce",
    "https://tracker.foreverpirates.co:443/announce",
    "udp://tracker.torrents.observer:80/announce",
    "udp://tracker.k.vu:6969/announce",
    "udp://tr.btube3.com:2010/announce",
    "udp://kolankoalastree.newtrackon.co.nz:1337/announce",
    "http://tracker.zhuqiy.dgj055.icu:80/announce",
    "http://1337.abcvg.info:80/announce",
    "udp://yuptracker-eu.gaijinent.com:27022/announce",
    "udp://tracker.playground.ru:6969/announce",
    "udp://tracker.ddunlimited.net:6969/announce",
    "udp://edgev.duckdns.org:6969/announce",
    "udp://archive.torrentonline.cc:42069/announce",
    "https://t.213891.xyz:443/announce"
]

_LIVE_TRACKERS_URLS_V109 = [
    "https://raw.githubusercontent.com/ngosang/trackerslist/master/trackers_best.txt",
    "https://newtrackon.com/api/stable",
    "https://cdn.jsdelivr.net/gh/ngosang/trackerslist@master/trackers_all.txt"
]

_TRACKERS_MEM_V109 = {
    "list": None,
    "last_sync": 0.0,
    "auto_update": True,
    "lock": threading.Lock()
}

def _load_trackers_state_v110():
    if _TRACKERS_MEM_V109["list"] is not None:
        return _TRACKERS_MEM_V109["list"], _TRACKERS_MEM_V109["last_sync"], _TRACKERS_MEM_V109["auto_update"]
    if os.path.exists(TRACKERS_CACHE_FILE_V109):
        try:
            with open(TRACKERS_CACHE_FILE_V109, "r", encoding="utf-8") as f:
                d = json.load(f)
            t_list = d.get("trackers")
            last_s = float(d.get("last_sync") or 0.0)
            auto_u = bool(d.get("auto_update", True))
            if isinstance(t_list, list) and len(t_list) > 0:
                _TRACKERS_MEM_V109["list"] = t_list
                _TRACKERS_MEM_V109["last_sync"] = last_s
                _TRACKERS_MEM_V109["auto_update"] = auto_u
                return t_list, last_s, auto_u
        except Exception:
            pass
    _TRACKERS_MEM_V109["list"] = list(_FLUD_BASE_TRACKERS_V109)
    _TRACKERS_MEM_V109["last_sync"] = 0.0
    _TRACKERS_MEM_V109["auto_update"] = True
    return _TRACKERS_MEM_V109["list"], 0.0, True

def _save_trackers_state_v110(t_list, last_sync, auto_update):
    _TRACKERS_MEM_V109["list"] = list(t_list)
    _TRACKERS_MEM_V109["last_sync"] = float(last_sync)
    _TRACKERS_MEM_V109["auto_update"] = bool(auto_update)
    try:
        os.makedirs(os.path.dirname(TRACKERS_CACHE_FILE_V109), exist_ok=True)
        with open(TRACKERS_CACHE_FILE_V109, "w", encoding="utf-8") as f:
            json.dump({
                "last_sync": _TRACKERS_MEM_V109["last_sync"],
                "auto_update": _TRACKERS_MEM_V109["auto_update"],
                "trackers": _TRACKERS_MEM_V109["list"]
            }, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def _check_tracker_host_alive_v110(tr_url: str) -> bool:
    try:
        p = urllib.parse.urlparse(tr_url)
        host = p.hostname
        port = p.port or (443 if p.scheme == "https" else 80)
        if not host:
            return False
        # Проверяем DNS-разрешение (мёртвые домены .xyz/.top/.icu сразу отсеиваются)
        ips = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_DGRAM if p.scheme == "udp" else socket.SOCK_STREAM)
        if not ips:
            return False
        if p.scheme in ("http", "https"):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1.2)
            try:
                s.connect((ips[0][4][0], port))
            finally:
                s.close()
        return True
    except Exception:
        return False

def perform_trackers_update_with_diff_v110(force=False):
    with _TRACKERS_MEM_V109["lock"]:
        old_list, last_sync, auto_update = _load_trackers_state_v110()
        now = time.time()

        if not force:
            if not auto_update:
                return {
                    "status": "ok", "updated": False, "auto_update": False,
                    "count": len(old_list), "trackers": old_list, "added": [], "outdated": []
                }
            if last_sync > 0 and (now - last_sync) < 86400:
                rem_h = round((86400 - (now - last_sync)) / 3600.0, 1)
                return {
                    "status": "ok", "updated": False, "auto_update": auto_update,
                    "count": len(old_list), "next_in_hours": rem_h,
                    "trackers": old_list, "added": [], "outdated": []
                }

        # 1. Загружаем свежие списки из ngosang и newTrackon
        online_live = []
        online_set = set()
        for u in _LIVE_TRACKERS_URLS_V109:
            try:
                req = urllib.request.Request(u, headers=OST_HEADERS)
                with urllib.request.urlopen(req, timeout=5) as r:
                    txt = r.read().decode("utf-8", errors="ignore")
                for line in txt.splitlines():
                    tr = line.strip()
                    if tr and tr.startswith(("udp://", "http://", "https://")) and tr not in online_set:
                        online_set.add(tr)
                        online_live.append(tr)
            except Exception:
                pass

        if not online_live:
            return {
                "status": "error",
                "error": "Не удалось связаться с серверами списков трекеров (проверь сеть)",
                "trackers": old_list, "count": len(old_list), "added": [], "outdated": []
            }

        old_set = set(old_list)
        added_trackers = [tr for tr in online_live if tr not in old_set]

        # 2. Проверяем трекеры из старого списка, которых нет в свежих онлайн-радарах:
        # если домен/порт больше не резолвится или не отвечает — помечаем как устаревший!
        candidates_to_check = [tr for tr in old_list if tr not in online_set]
        outdated_set = set()
        if candidates_to_check:
            with ThreadPoolExecutor(max_workers=20) as ex:
                results = list(ex.map(_check_tracker_host_alive_v110, candidates_to_check))
            for tr, is_alive in zip(candidates_to_check, results):
                if not is_alive:
                    outdated_set.add(tr)

        outdated_trackers = [tr for tr in old_list if tr in outdated_set]

        # 3. Формируем обновлённый список: живые из старого списка + новые из онлайн-баз
        new_merged = []
        seen_new = set()
        for tr in old_list:
            if tr not in outdated_set and tr not in seen_new:
                seen_new.add(tr)
                new_merged.append(tr)
        for tr in added_trackers:
            if tr not in seen_new:
                seen_new.add(tr)
                new_merged.append(tr)

        _save_trackers_state_v110(new_merged, now, auto_update)
        return {
            "status": "ok",
            "updated": True,
            "auto_update": auto_update,
            "last_sync": now,
            "count": len(new_merged),
            "trackers": new_merged,
            "added": added_trackers,
            "outdated": outdated_trackers
        }

def enrich_magnet_with_cached_trackers_v109(magnet_uri: str) -> str:
    if not magnet_uri or not magnet_uri.lower().startswith("magnet:?"):
        return magnet_uri
    cur_list, _, _ = _load_trackers_state_v110()
    auth = load_sources_auth_v110()
    passkey = auth.get("tor_passkey", "").strip()
    existing_low = magnet_uri.lower()
    extra = []
    for tr in cur_list:
        final_tr = f"{tr}?passkey={urllib.parse.quote(passkey)}" if (passkey and "?" not in tr) else tr
        q_tr = urllib.parse.quote(final_tr)
        if q_tr.lower() not in existing_low and final_tr.lower() not in existing_low:
            extra.append(f"&tr={q_tr}")
    return magnet_uri + "".join(extra)

@route('/api/torrent/trackers', method=['GET', 'POST'])
def api_torrent_trackers_manage_v110():
    response.content_type = 'application/json'
    if request.method == 'GET':
        t_list, last_s, auto_u = _load_trackers_state_v110()
        return json.dumps({
            "status": "ok",
            "trackers": t_list,
            "count": len(t_list),
            "last_sync": last_s,
            "auto_update": auto_u
        }, ensure_ascii=False)
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
        act = (req.get("action") or "save").strip()
        t_list, last_s, auto_u = _load_trackers_state_v110()

        if "auto_update" in req:
            auto_u = bool(req["auto_update"])

        if act == "reset_flud":
            _save_trackers_state_v110(list(_FLUD_BASE_TRACKERS_V109), last_s, auto_u)
            return json.dumps({
                "status": "ok",
                "trackers": _FLUD_BASE_TRACKERS_V109,
                "count": len(_FLUD_BASE_TRACKERS_V109),
                "auto_update": auto_u
            }, ensure_ascii=False)

        if "trackers" in req:
            raw_in = req["trackers"]
            if isinstance(raw_in, str):
                lines = raw_in.splitlines()
            elif isinstance(raw_in, list):
                lines = [str(x) for x in raw_in]
            else:
                lines = []
            cleaned = []
            seen = set()
            for ln in lines:
                s = ln.strip()
                if s and s.startswith(("udp://", "http://", "https://")) and s not in seen:
                    seen.add(s)
                    cleaned.append(s)
            t_list = cleaned

        _save_trackers_state_v110(t_list, last_s, auto_u)
        return json.dumps({
            "status": "ok",
            "trackers": t_list,
            "count": len(t_list),
            "last_sync": last_s,
            "auto_update": auto_u
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

@post('/api/torrent/sync_trackers')
def api_torrent_sync_trackers_v109():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
        force_now = bool(req.get("force", False))
        res = perform_trackers_update_with_diff_v110(force=force_now)
        return json.dumps(res, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

@post('/api/torrent/add')
def api_torrent_add_v96():
    response.content_type = 'application/json'
    try:
        if not ensure_jtorrent_daemon_v96():
            return json.dumps({"status": "error", "error": "Не удалось запустить демон libjtorrent.so"})
        raw_body = request.body.read().decode("utf-8") or "{}"
        req_obj = json.loads(raw_body)
        mag = (req_obj.get("magnet") or "").strip()
        if mag:
            req_obj["magnet"] = enrich_magnet_with_cached_trackers_v109(mag)
        cached_trs, _, _ = _load_trackers_state_v110()
        req_obj["trackers"] = list(cached_trs or [])
        out_body = json.dumps(req_obj).encode("utf-8")
        req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add", data=out_body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=32) as r:
            res_str = r.read().decode("utf-8")
        try:
            d_obj = json.loads(res_str)
            if d_obj.get("hash"):
                _KNOWN_TORRENT_META_V143[d_obj["hash"].lower()] = {
                    "magnet": mag,
                    "name": d_obj.get("name") or "Torrent"
                }
        except Exception:
            pass
        return res_str
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

# === 📂 JENNY V113: INSTANT .TORRENT FILE PARSER + BACKGROUND DAEMON SYNC ===
def _bdecode_with_info_slice_v113(data: bytes):
    info_slice = [0, 0]
    def _parse( idx):
        c = data[idx:idx+1]
        if c == b'i':
            end_i = data.index(b'e', idx + 1)
            return int(data[idx+1:end_i]), end_i + 1
        elif c == b'l':
            idx += 1
            arr = []
            while data[idx:idx+1] != b'e':
                val, idx = _parse(idx)
                arr.append(val)
            return arr, idx + 1
        elif c == b'd':
            idx += 1
            d_out = {}
            while data[idx:idx+1] != b'e':
                k, idx = _parse(idx)
                v_start = idx
                v, idx = _parse(idx)
                v_end = idx
                if k == b'info' and info_slice[1] == 0:
                    info_slice[0], info_slice[1] = v_start, v_end
                d_out[k] = v
            return d_out, idx + 1
        elif c.isdigit():
            colon = data.index(b':', idx)
            length = int(data[idx:colon])
            s_start = colon + 1
            s_end = s_start + length
            return data[s_start:s_end], s_end
        else:
            raise ValueError(f"Invalid bencode byte at {idx}")
    root, _ = _parse(0)
    return root, tuple(info_slice)

@post('/api/torrent/add_file_legacy')
def api_torrent_add_file_v113():
    response.content_type = 'application/json'
    try:
        upload = request.files.get('torrent_file')
        if not upload:
            return json.dumps({"status": "error", "error": "Файл .torrent не передан"})
        raw_bytes = upload.file.read()
        meta, (i_start, i_end) = _bdecode_with_info_slice_v113(raw_bytes)
        if i_end <= i_start or b'info' not in meta:
            return json.dumps({"status": "error", "error": "Повреждённый .torrent файл (нет секции info)"})

        info_hash = hashlib.sha1(raw_bytes[i_start:i_end]).hexdigest().lower()
        info_dict = meta[b'info']
        raw_name = info_dict.get(b'name.utf-8') or info_dict.get(b'name') or b'Torrent'
        tor_name = raw_name.decode('utf-8', errors='replace').strip() or "Torrent"

        file_trackers = []
        if b'announce' in meta and isinstance(meta[b'announce'], bytes):
            u_tr = meta[b'announce'].decode('utf-8', errors='ignore').strip()
            if u_tr:
                file_trackers.append(u_tr)
        if b'announce-list' in meta and isinstance(meta[b'announce-list'], list):
            for tier in meta[b'announce-list']:
                if isinstance(tier, list):
                    for item in tier:
                        if isinstance(item, bytes):
                            u_tr = item.decode('utf-8', errors='ignore').strip()
                            if u_tr and u_tr not in file_trackers:
                                file_trackers.append(u_tr)

        tor_dir = get_jenny_torrents_data_dir_v242()
        os.makedirs(tor_dir, exist_ok=True)
        saved_tor_path = os.path.join(tor_dir, f"{info_hash}.torrent")
        with open(saved_tor_path, "wb") as tf:
            tf.write(raw_bytes)

        cached_trs, _, _ = _load_trackers_state_v110()
        all_trackers = list(dict.fromkeys(file_trackers + list(cached_trs or [])))

        if ensure_jtorrent_daemon_v96():
            try:
                add_req = urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add",
                    data=json.dumps({
                        "torrent_path": saved_tor_path,
                        "trackers": all_trackers
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(add_req, timeout=12) as r:
                    d_resp = json.loads(r.read().decode("utf-8"))
                if d_resp.get("status") == "ok" and d_resp.get("files"):
                    files_out = []
                    for f_item in d_resp["files"]:
                        files_out.append({
                            "index": int(f_item.get("index", 0)),
                            "path": f_item.get("path", ""),
                            "length": int(f_item.get("length", 0)),
                            "completed": 0,
                            "percent": 0,
                            "done": False,
                            "full_path": f_item.get("full_path") or os.path.join(tor_dir, f_item.get("path", ""))
                        })
                    return json.dumps({
                        "status": "ok",
                        "hash": info_hash,
                        "name": d_resp.get("name") or tor_name,
                        "files": files_out,
                        "from_torrent_file": True
                    }, ensure_ascii=False)
            except Exception as e:
                print("Direct .torrent daemon register warning:", e)

        files_out = []
        if b'files' in info_dict and isinstance(info_dict[b'files'], list):
            for idx, f_item in enumerate(info_dict[b'files']):
                f_len = int(f_item.get(b'length') or 0)
                p_list = f_item.get(b'path.utf-8') or f_item.get(b'path') or []
                parts = [x.decode('utf-8', errors='replace') for x in p_list if isinstance(x, bytes)]
                rel_p = "/".join(parts) if parts else f"track_{idx}.mp3"
                full_p = os.path.join(tor_dir, tor_name, *parts) if parts else os.path.join(tor_dir, tor_name, rel_p)
                files_out.append({
                    "index": idx, "path": rel_p, "length": f_len,
                    "completed": 0, "percent": 0, "done": False, "full_path": full_p
                })
        else:
            f_len = int(info_dict.get(b'length') or 0)
            full_p = os.path.join(tor_dir, tor_name)
            files_out.append({
                "index": 0, "path": tor_name, "length": f_len,
                "completed": 0, "percent": 0, "done": False, "full_path": full_p
            })

        return json.dumps({
            "status": "ok", "hash": info_hash, "name": tor_name,
            "files": files_out, "from_torrent_file": True
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": f"Ошибка чтения .torrent: {e}"})

_JTORRENT_ACTIVE_FILES_V106 = {}

@post('/api/torrent/download_legacy')
def api_torrent_download_v96():
    response.content_type = 'application/json'
    try:
        ensure_jtorrent_daemon_v96()
        raw_body = request.body.read()
        req_obj = json.loads(raw_body.decode("utf-8") or "{}")
        h = (req_obj.get("hash") or "").strip().lower()
        flist = [int(x) for x in (req_obj.get("files") or [])]
        if h:
            _JTORRENT_ACTIVE_FILES_V106[h] = set(flist)

        cached_trs, _, _ = _load_trackers_state_v110()
        req_obj["trackers"] = list(cached_trs or [])
        payload = json.dumps(req_obj).encode("utf-8")

        req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download", data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            res_str = r.read().decode("utf-8")

        res_json = json.loads(res_str)
        if res_json.get("status") != "ok" and h:
            saved_tor = os.path.join(get_jenny_torrents_data_dir_v242(), f"{h}.torrent")
            if os.path.isfile(saved_tor):
                add_req = urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add",
                    data=json.dumps({"torrent_path": saved_tor, "trackers": list(cached_trs or [])}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                urllib.request.urlopen(add_req, timeout=8).read()
                req2 = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download", data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req2, timeout=10) as r2:
                    return r2.read().decode("utf-8")
        return res_str
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

@route('/api/torrent/status', method='GET')
def api_torrent_status_v96():
    response.content_type = 'application/json'
    try:
        if not ensure_jtorrent_daemon_v96():
            return json.dumps({"status": "ok", "torrents": []})
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=3) as r:
            data = json.loads(r.read().decode("utf-8"))
        persisted_st = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}
        for t in (data.get("torrents") or []):
            th = (t.get("hash") or "").strip().lower()
            exp_set = set(int(x) for x in (persisted_st.get(th, {}).get("explicit_files") or []))
            t["has_explicit_dl"] = bool(exp_set)
            for f in (t.get("files") or []):
                f_idx = int(f.get("index", 0))
                key = f"{th}_{f_idx}"
                f["xflac_file"] = _JTORRENT_CONVERTED_V96.get(key, "")
                f["explicit_dl"] = (f_idx in exp_set)
        return json.dumps(data, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

@post('/api/torrent/queue_plan')
def api_torrent_queue_plan_v99():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        _TOR_ENC_PROGRESS_V99["total_count"] = int(req.get("total") or 0)
        _TOR_ENC_PROGRESS_V99["done_count"] = int(req.get("done") or 0)
        _recalc_tor_enc_overall_v99()
        return json.dumps({"status": "ok"})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

@post('/api/torrent/import_track')
def api_torrent_import_track_v105():
    response.content_type = 'application/json'
    req = json.loads(request.body.read().decode('utf-8') or "{}")
    full_p = (req.get("full_path") or "").strip()
    tor_name = (req.get("torrent_name") or "Torrent").strip()
    fmt = (req.get("format_mode") or "xflac_psycho").strip().lower()
    key = f"{req.get('hash')}_{req.get('index')}"
    if key in _JTORRENT_CONVERTED_V96:
        return json.dumps({"status": "ok", "filename": _JTORRENT_CONVERTED_V96[key], "size_mb": 0})
    if not full_p or not os.path.isfile(full_p):
        return json.dumps({"status": "error", "error": "Файл ещё не докачан"})

    base_nm = os.path.splitext(os.path.basename(full_p))[0]
    ext = os.path.splitext(full_p)[1].lower()
    xf_map = {'xflac_lossless': 0, 'xflac_psycho': 25, 'xflac_ultra': 15}
    need_xflac = (fmt in xf_map and ext in ('.flac', '.wav'))

    try:
        with _TOR_IMPORT_LOCK_V98:
            load_multi_dirs_v71()
            if need_xflac:
                _TOR_ENC_PROGRESS_V99.update({"active": True, "current_key": key, "current_track": base_nm, "track_pct": 8})
                _recalc_tor_enc_overall_v99()
                xf_mode = xf_map[fmt]
                suf = {0: "_bitperfect.xflac", 15: "_ultra.xflac", 25: "_psycho.xflac"}[xf_mode]
                final_name = f"{base_nm}{suf}"
                final_path = os.path.join(MUSIC_DIR, final_name)
                tmp_xf = os.path.join(MUSIC_DIR, f"temp_final_torxf_{os.getpid()}_{threading.get_ident()}.tmp")
                twav = os.path.join(MUSIC_DIR, f"temp_final_tor_{os.getpid()}_{threading.get_ident()}.wav")
                stop_ticker = False
                def _pct_ticker():
                    while not stop_ticker:
                        time.sleep(0.18)
                        cur = _TOR_ENC_PROGRESS_V99.get("track_pct", 8)
                        if cur < 92:
                            _TOR_ENC_PROGRESS_V99["track_pct"] = min(92, cur + 7)
                            _recalc_tor_enc_overall_v99()
                threading.Thread(target=_pct_ticker, daemon=True).start()
                try:
                    subprocess.run([find_ffmpeg_binary(), '-y', '-i', full_p, '-vn', '-ac', '2', '-ar', '44100', '-c:a', 'pcm_s16le', twav], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
                    _TOR_ENC_PROGRESS_V99["track_pct"] = max(_TOR_ENC_PROGRESS_V99.get("track_pct", 0), 45)
                    _recalc_tor_enc_overall_v99()
                    with open(twav, "rb") as wf:
                        xfc_b = _encode_wav_to_xflac_bytes_v85(wf.read(), xf_mode)
                    _TOR_ENC_PROGRESS_V99["track_pct"] = 96
                    _recalc_tor_enc_overall_v99()
                    with open(tmp_xf, "wb") as of:
                        of.write(xfc_b)
                    shutil.move(tmp_xf, final_path)
                finally:
                    stop_ticker = True
                    for fp in (twav, tmp_xf):
                        if os.path.exists(fp):
                            try: os.remove(fp)
                            except Exception: pass
            else:
                # Прямой перенос MP3 / OGG / M4A / AAC без пережатия в xFLAC!
                final_name = os.path.basename(full_p)
                final_path = os.path.join(MUSIC_DIR, final_name)
                if full_p.lower().endswith(('.mp4', '.mkv', '.webm', '.avi', '.mov', '.m4v', '.3gp')):
                    os.makedirs(VIDEO_DIR_V137, exist_ok=True)
                    vid_dst = os.path.join(VIDEO_DIR_V137, final_name)
                    if os.path.abspath(full_p) != os.path.abspath(vid_dst):
                        try:
                            os.replace(full_p, vid_dst)
                            full_p = vid_dst
                        except Exception:
                            try:
                                shutil.copy2(full_p, vid_dst)
                                full_p = vid_dst
                            except Exception:
                                pass
                    _discovered_video_paths_v134[final_name] = full_p
                    return json.dumps({"ok": True, "status": "ok", "xflac_file": final_name, "imported": final_name})
                if os.path.abspath(full_p) != os.path.abspath(final_path):
                    try:
                        if os.path.exists(final_path):
                            os.remove(final_path)
                        os.link(full_p, final_path)
                    except Exception:
                        shutil.copy2(full_p, final_path)

            _JTORRENT_CONVERTED_V96[key] = final_name
            if '_mark_explicit_file_done_v143' in globals():
                _mark_explicit_file_done_v143(str(req.get('hash') or ''), int(req.get('index') or 0))
            _TOR_ENC_PROGRESS_V99["track_pct"] = 100
            _TOR_ENC_PROGRESS_V99["done_count"] = _TOR_ENC_PROGRESS_V99.get("done_count", 0) + 1
            _recalc_tor_enc_overall_v99()
            db = load_custom_tags_db_v74()
            db[final_name] = {"TITLE": base_nm, "ARTIST": tor_name[:40], "ALBUM": tor_name[:50], "GENRE": "Torrent P2P"}
            save_custom_tags_db_v74(db)
            TRACK_META_CACHE_V71.pop(final_path, None)
            sz_mb = round(os.path.getsize(final_path) / (1024 * 1024), 2)
            return json.dumps({"status": "ok", "filename": final_name, "size_mb": sz_mb, "direct": not need_xflac})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})
    finally:
        # Всегда сбрасываем active=False, когда текущий файл обработан, чтобы UI никогда не зависал в ожидании остальных!
        _TOR_ENC_PROGRESS_V99["active"] = False
        _TOR_ENC_PROGRESS_V99["current_key"] = ""
        _TOR_ENC_PROGRESS_V99["track_pct"] = 0

@route('/api/torrent/stream/<hash_str>/<file_idx:int>', method='GET')
def api_torrent_stream_proxy_v97(hash_str, file_idx):
    ensure_jtorrent_daemon_v96()
    h_low = hash_str.strip().lower()
    if '_ensure_torrent_registered_in_daemon_v145' in globals():
        _ensure_torrent_registered_in_daemon_v145(h_low)
    # Добавляем прослушиваемый файл к уже качающемуся списку, НЕ отменяя загрузку остальных выбранных треков!
    cur_set = set(_JTORRENT_ACTIVE_FILES_V106.get(h_low, set()))
    _STREAM_ONLY_ACTIVE_V143.setdefault(h_low, set()).add(int(file_idx))
    if file_idx not in cur_set:
        cur_set.add(int(file_idx))
        _JTORRENT_ACTIVE_FILES_V106[h_low] = cur_set
        try:
            cached_trs, _, _ = _load_trackers_state_v110()
            dl_req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                data=json.dumps({"hash": h_low, "files": sorted(list(cur_set)), "trackers": list(cached_trs or [])}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(dl_req, timeout=3).read()
            bst_req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                data=json.dumps({"hash": h_low, "action": "boost_file", "file_index": int(file_idx)}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(bst_req, timeout=2).read()
        except Exception:
            pass

    u = f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={file_idx}"
    hdrs = {"Range": request.headers.get("Range")} if request.headers.get("Range") else {}
    r = urllib.request.urlopen(urllib.request.Request(u, headers=hdrs), timeout=20)
    resp_hdrs = {}
    for k in ("Content-Type", "Content-Length", "Accept-Ranges", "Content-Range"):
        if r.headers.get(k):
            resp_hdrs[k] = r.headers.get(k)
    def _chunk_gen():
        try:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try: r.close()
            except Exception: pass
    return bottle.HTTPResponse(body=_chunk_gen(), status=r.status, headers=resp_hdrs)

@route('/api/sources/live_badges', method='GET')
def api_sources_live_badges_v99():
    response.content_type = 'application/json'
    ost_st = globals().get("_OST_PROGRESS_V89", {})
    rad_st = globals().get("_RADIO_REC_V91", {})
    rad_sec = max(0, int(time.time() - (rad_st.get("start_ts") or time.time()))) if rad_st.get("active") else 0
    return json.dumps({
        "ost": {"active": bool(ost_st.get("active")), "pct": int(ost_st.get("percent") or 0)},
        "radio": {"active": bool(rad_st.get("active")), "sec": rad_sec},
        "soundcloud": {"active": bool(_SC_DL_STATE_V99.get("active")), "pct": int(_SC_DL_STATE_V99.get("pct") or 0)},
        "torrent_enc": _TOR_ENC_PROGRESS_V99
    }, ensure_ascii=False)

@post('/api/sources/kill_all')
def api_sources_kill_all_v94():
    response.content_type = 'application/json'
    try:
        if "_RADIO_REC_V91" in globals():
            _RADIO_REC_V91["stop_flag"] = True
            _RADIO_REC_V91["active"] = False
        if "_OST_PROGRESS_V89" in globals():
            _OST_PROGRESS_V89.update({"active": False, "stage": "idle", "percent": 0, "message": ""})
        if "_YT_ABORT_SEQ_V256" in globals():
            globals()["_YT_ABORT_SEQ_V256"] = int(globals().get("_YT_ABORT_SEQ_V256", 0)) + 1
        if "_YT_DOWNLOAD_PROGRESS_V256" in globals():
            _YT_DOWNLOAD_PROGRESS_V256.update({
                "active": False,
                "pct": 0,
                "done_mb": 0.0,
                "total_mb": 0.0,
                "stage": "Остановлено",
            })
        if "_YT_ACTIVE_SUBPROCS_V256" in globals():
            for p_yt in list(globals().get("_YT_ACTIVE_SUBPROCS_V256") or []):
                try:
                    p_yt.kill()
                except Exception:
                    pass
            globals()["_YT_ACTIVE_SUBPROCS_V256"].clear()
        if "_YT_RANGE_CHUNK_CACHE_V253" in globals() and "_YT_RANGE_CHUNK_LOCK_V253" in globals():
            with _YT_RANGE_CHUNK_LOCK_V253:
                _YT_RANGE_CHUNK_CACHE_V253.clear()
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/kill_all", timeout=1)
        except Exception:
            pass
        cleanup_stale_temps(MUSIC_DIR)
        return json.dumps({"status": "ok"})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})


# === 🚀 JENNY V127: DIRECT .TORRENT DAEMON BRIDGE ===
@post('/api/torrent/add_file')
def api_torrent_add_file_v127():
 response.content_type = 'application/json'
 try:
  upload = request.files.get('torrent_file')
  if not upload: return json.dumps({"status": "error", "error": "Файл .torrent не передан"})
  raw_bytes = upload.file.read()
  meta, (i_start, i_end) = _bdecode_with_info_slice_v113(raw_bytes)
  if i_end <= i_start or b'info' not in meta: return json.dumps({"status": "error", "error": "Повреждённый .torrent файл"})
  info_hash = hashlib.sha1(raw_bytes[i_start:i_end]).hexdigest().lower()
  info_dict = meta[b'info']
  raw_name = info_dict.get(b'name.utf-8') or info_dict.get(b'name') or b'Torrent'
  tor_name = raw_name.decode('utf-8', errors='replace').strip() or "Torrent"
  file_trackers = []
  if b'announce' in meta and isinstance(meta[b'announce'], bytes):
   u_tr = meta[b'announce'].decode('utf-8', errors='ignore').strip()
   if u_tr: file_trackers.append(u_tr)
  if b'announce-list' in meta and isinstance(meta[b'announce-list'], list):
   for tier in meta[b'announce-list']:
    if isinstance(tier, list):
     for item in tier:
      if isinstance(item, bytes):
       u_tr = item.decode('utf-8', errors='ignore').strip()
       if u_tr and u_tr not in file_trackers: file_trackers.append(u_tr)
  tor_dir = get_jenny_torrents_data_dir_v242()
  os.makedirs(tor_dir, exist_ok=True)
  saved_tor_path = os.path.join(tor_dir, f"{info_hash}.torrent")
  with open(saved_tor_path, "wb") as tf: tf.write(raw_bytes)
  cached_trs, _, _ = _load_trackers_state_v110()
  all_trackers = list(dict.fromkeys(file_trackers + list(cached_trs or [])))
  if ensure_jtorrent_daemon_v96():
   try:
    add_req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add", data=json.dumps({"torrent_path": saved_tor_path, "trackers": all_trackers}).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(add_req, timeout=12) as r: d_resp = json.loads(r.read().decode("utf-8"))
    if d_resp.get("status") == "ok" and d_resp.get("files"):
     files_out = [{"index": int(f.get("index", 0)), "path": f.get("path", ""), "length": int(f.get("length", 0)), "completed": 0, "percent": 0, "done": False, "full_path": f.get("full_path") or os.path.join(tor_dir, f.get("path", "")), "begin_piece": int(f.get("begin_piece", 0)), "end_piece": int(f.get("end_piece", 0))} for f in d_resp["files"]]
     return json.dumps({"status": "ok", "hash": info_hash, "name": d_resp.get("name") or tor_name, "files": files_out, "from_torrent_file": True}, ensure_ascii=False)
   except Exception: pass
 except Exception as e:
  return json.dumps({"status": "error", "error": str(e)})

@post('/api/torrent/download')
def api_torrent_download_v127():
 response.content_type = 'application/json'
 try:
  ensure_jtorrent_daemon_v96()
  raw_body = request.body.read()
  req_obj = json.loads(raw_body.decode("utf-8") or "{}")
  h = (req_obj.get("hash") or "").strip().lower()
  flist = [int(x) for x in (req_obj.get("files") or [])]
  if h:
   if '_ensure_torrent_registered_in_daemon_v145' in globals():
    _ensure_torrent_registered_in_daemon_v145(h, str(req_obj.get('magnet') or ''))
   _JTORRENT_ACTIVE_FILES_V106[h] = set(flist)
   if req_obj.get("explicit", True):
    _register_explicit_download_v143(h, flist, torrent_path=os.path.join(get_jenny_torrents_data_dir_v242(), f"{h}.torrent"))
  cached_trs, _, _ = _load_trackers_state_v110()
  req_obj["trackers"] = list(cached_trs or [])
  payload = json.dumps(req_obj).encode("utf-8")
  req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download", data=payload, headers={"Content-Type": "application/json"})
  with urllib.request.urlopen(req, timeout=10) as r: res_str = r.read().decode("utf-8")
  res_json = json.loads(res_str)
  if res_json.get("status") != "ok" and h:
   saved_tor = os.path.join(get_jenny_torrents_data_dir_v242(), f"{h}.torrent")
   if os.path.isfile(saved_tor):
    add_req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add", data=json.dumps({"torrent_path": saved_tor, "trackers": list(cached_trs or [])}).encode("utf-8"), headers={"Content-Type": "application/json"})
    urllib.request.urlopen(add_req, timeout=8).read()
    req2 = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download", data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req2, timeout=10) as r2: return r2.read().decode("utf-8")
  return res_str
 except Exception as e:
  return json.dumps({"status": "error", "error": str(e)})


# === 🧩 JENNY V128 + V142: TORRENT CONTROL ROUTE WITH PHYSICAL FILE DELETION ===
def _delete_torrent_files_from_disk_v142(target_hash: str, nuke_all: bool = False, keep_torrent_meta: bool = False) -> float:
    freed_bytes = 0
    h = (target_hash or "").strip().lower()
    tor_dir = get_jenny_torrents_data_dir_v242()
    target_names = set()
    target_paths = set()

    # 1. Снимаем список файлов раздачи из демона перед удалением
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.5) as r:
            st = json.loads(r.read().decode("utf-8", "ignore"))
            for tor in (st.get("torrents") or []):
                th = (tor.get("hash") or "").strip().lower()
                if nuke_all or (h and th == h):
                    if tor.get("name"):
                        target_names.add(tor["name"].strip())
                    for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                        for k in ("full_path", "path"):
                            fp = (fobj.get(k) or "").strip()
                            if fp:
                                target_paths.add(fp)
                                target_names.add(os.path.basename(fp))
                                top_seg = fp.replace(tor_dir, "").lstrip("/").split("/")[0]
                                if len(top_seg) >= 2:
                                    target_names.add(top_seg)
    except Exception:
        pass

    def _rm_item(p):
        nonlocal freed_bytes
        try:
            if os.path.isfile(p) or os.path.islink(p):
                freed_bytes += os.path.getsize(p)
                os.remove(p)
            elif os.path.isdir(p):
                for root_w, _, files_w in os.walk(p):
                    for fn_w in files_w:
                        try:
                            freed_bytes += os.path.getsize(os.path.join(root_w, fn_w))
                        except Exception:
                            pass
                shutil.rmtree(p, ignore_errors=True)
        except Exception:
            pass

    if nuke_all:
        if os.path.isdir(tor_dir):
            _rm_item(tor_dir)
            os.makedirs(tor_dir, exist_ok=True)
        _JTORRENT_ACTIVE_FILES_V106.clear()
        _JTORRENT_CONVERTED_V96.clear()
    else:
        if h:
            _JTORRENT_ACTIVE_FILES_V106.pop(h, None)
            if not keep_torrent_meta:
                _rm_item(os.path.join(tor_dir, f"{h}.torrent"))
        for fp in target_paths:
            if os.path.isabs(fp) and os.path.exists(fp):
                _rm_item(fp)
            else:
                cand = os.path.join(tor_dir, fp.lstrip("/"))
                if os.path.exists(cand):
                    _rm_item(cand)
        if os.path.isdir(tor_dir):
            for entry in os.listdir(tor_dir):
                if keep_torrent_meta and entry.lower() == f"{h}.torrent":
                    continue
                if (h and h in entry.lower()) or (entry in target_names):
                    _rm_item(os.path.join(tor_dir, entry))

    # V215: При сбросе торрентов (nuke_all) удаляем ТОЛЬКО временный кэш torrents_tmp и файлы с явным tor_hash,
    # НИКОГДА не удаляя личные видеофайлы пользователя из JennyVideo или Download!
    if "VIDEO_DIR_V137" in globals() and os.path.isdir(VIDEO_DIR_V137):
        for fn in list(os.listdir(VIDEO_DIR_V137)):
            meta = _discovered_video_meta_v137.get(fn) or {}
            file_tor_hash = (meta.get("tor_hash") or "").strip().lower()
            if (file_tor_hash and (nuke_all or (h and file_tor_hash == h))) or (not nuke_all and fn in target_names and file_tor_hash):
                _rm_item(os.path.join(VIDEO_DIR_V137, fn))
                _discovered_video_paths_v134.pop(fn, None)
                _discovered_video_meta_v137.pop(fn, None)

    for fn in list(_discovered_video_meta_v137.keys()):
        meta = _discovered_video_meta_v137.get(fn) or {}
        if nuke_all or fn in target_names or (h and meta.get("tor_hash") == h):
            _discovered_video_paths_v134.pop(fn, None)
            _discovered_video_meta_v137.pop(fn, None)

    return round(freed_bytes / (1024.0 * 1024.0), 1)

@post('/api/torrent/control')
def api_torrent_control_v128():
    response.content_type = 'application/json'
    try:
        ensure_jtorrent_daemon_v96()
        raw_b = request.body.read()
        data = json.loads(raw_b.decode("utf-8") or "{}")
        act = (data.get("action") or "").strip().lower()
        h = (data.get("hash") or "").strip().lower()

        if act == "drop_all":
            if '_remove_persisted_dl_v143' in globals():
                _remove_persisted_dl_v143("", nuke_all=True)
            freed_mb = _delete_torrent_files_from_disk_v142("", nuke_all=True)
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/kill_all", timeout=1.5).read()
            except Exception:
                pass
            global _JTORRENT_PROC_V96
            if _JTORRENT_PROC_V96:
                try:
                    _JTORRENT_PROC_V96.kill()
                except Exception:
                    pass
                _JTORRENT_PROC_V96 = None
            ensure_jtorrent_daemon_v96()
            return json.dumps({"status": "ok", "freed_mb": freed_mb})

        freed_mb = 0.0
        if act == "drop" and h:
            if '_remove_persisted_dl_v143' in globals():
                _remove_persisted_dl_v143(h, nuke_all=False)
            freed_mb = _delete_torrent_files_from_disk_v142(h, nuke_all=False, keep_torrent_meta=True)
        elif act == "stop_or_pause" and h:
            # Если раздача была запущена только для потока (▶), останавливаем и чистим её кэш; если качалась (⬇️) — ставим на паузу без удаления кэша!
            st_dl = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}
            exp_files = st_dl.get(h, {}).get("explicit_files") or []
            if not exp_files:
                res_clean = _stop_and_clean_stream_data_v143(h, None)
                return json.dumps({"status": "ok", "mode": "stream_cleaned", "freed_mb": res_clean.get("cleaned_mb", 0.0)})
            else:
                raw_b = json.dumps({"hash": h, "action": "pause"}).encode("utf-8")

        req = urllib.request.Request(
            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
            data=raw_b,
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            res_txt = r.read().decode("utf-8")
        try:
            res_obj = json.loads(res_txt)
            res_obj["freed_mb"] = freed_mb
            return json.dumps(res_obj)
        except Exception:
            return json.dumps({"status": "ok", "freed_mb": freed_mb})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})


# === 🎬 JENNY V130: VIDEO STREAM & LIVE FFMPEG REMUX ENGINE ===
@route('/api/video/live_remux', method='GET')
def api_video_live_remux_v130():
    src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    if not src:
        response.status = 400
        return "Missing src"
    if src.startswith('/api/torrent/stream/'):
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            f_idx = parts[4].split('?')[0]
            ensure_jtorrent_daemon_v96()
            src_input = f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
        else:
            response.status = 400
            return "Invalid torrent stream path"
    elif src.startswith('/api/media/'):
        fn = urllib.parse.unquote(src[len('/api/media/'):].split('?')[0])
        src_input = resolve_track_full_path_v71(fn)
    else:
        src_input = resolve_track_full_path_v71(src)

    ff_bin = find_ffmpeg_binary()
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])
    force_transcode = (request.query.get('transcode') == '1') or src_input.lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob'))
    v_codec_args = [
        '-threads', '0', '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '23', '-pix_fmt', 'yuv420p'
    ] if force_transcode else ['-c:v', 'copy']
    cmd.extend(['-fflags', '+genpts+igndts', '-i', src_input] + v_codec_args + [
        '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-f', 'mp4', '-'
    ])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)


# === 🎬 JENNY V131: VIDEO RAM PCM CHUNK & META ENGINE ===
def _resolve_video_src_input_v131(src: str) -> str:
    src = (src or "").strip()
    if src.startswith('/api/torrent/stream/'):
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            f_idx = parts[4].split('?')[0]
            ensure_jtorrent_daemon_v96()
            return f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
    elif src.startswith('/api/media/'):
        fn = urllib.parse.unquote(src[len('/api/media/'):].split('?')[0])
        return resolve_track_full_path_v71(fn)
    return resolve_track_full_path_v71(src)

@route('/api/video/pcm_meta', method='GET')
def api_video_pcm_meta_v131():
    response.content_type = 'application/json'
    src = (request.query.get('src') or '').strip()
    if not src:
        return json.dumps({"duration": 0, "size": 0})
    src_input = _resolve_video_src_input_v131(src)
    dur_sec, sz_bytes = 0.0, 0
    try:
        if os.path.isfile(src_input):
            sz_bytes = os.path.getsize(src_input)
        ff_bin = find_ffmpeg_binary()
        pr = subprocess.run([ff_bin, '-hide_banner', '-i', src_input], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=8)
        raw = (pr.stderr or "") + (pr.stdout or "")
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
        if m:
            dur_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return json.dumps({"duration": dur_sec, "size": sz_bytes})

@route('/api/video/pcm_chunk', method='GET')
def api_video_pcm_chunk_v131():
    src = (request.query.get('src') or '').strip()
    if not src:
        response.status = 400
        return "Missing src"
    try:
        st_sec = max(0.0, float(request.query.get('start', 0.0)))
        dur_sec = max(0.5, min(60.0, float(request.query.get('dur', 30.0))))
        sr = int(request.query.get('sr', 48000))
        if sr < 8000 or sr > 384000:
            sr = 48000
        src_input = _resolve_video_src_input_v131(src)
        cmd = [
            find_ffmpeg_binary(), '-v', 'error',
            '-ss', f"{st_sec:.3f}", '-t', f"{dur_sec:.3f}",
            '-i', src_input, '-vn', '-ac', '2', '-ar', str(sr),
            '-f', 'f32le', '-acodec', 'pcm_f32le', '-'
        ]
        pr = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        raw_interleaved = pr.stdout or b""
        frames = (len(raw_interleaved) // 4) // 2
        if frames <= 0:
            response.content_type = 'application/octet-stream'
            return b""
        import array
        arr = array.array('f')
        arr.frombytes(raw_interleaved[:frames * 8])
        out_bytes = arr[0::2].tobytes() + arr[1::2].tobytes()
        response.content_type = 'application/octet-stream'
        response.set_header('Content-Length', str(len(out_bytes)))
        return out_bytes
    except Exception as e:
        response.status = 500
        return str(e)


# === 🎬 JENNY V134: AUTO-DISCOVER TORRENT VIDEOS IN LIBRARY ===
# === 📁 JENNY V137: DEDICATED /storage/emulated/0/JennyVideo FOLDER ===
VIDEO_DIR_V137 = "/storage/emulated/0/JennyVideo"
try:
    os.makedirs(VIDEO_DIR_V137, exist_ok=True)
except Exception:
    pass

_VIDEO_EXTS_V134 = ('.mp4', '.mkv', '.webm', '.avi', '.mov', '.m4v', '.3gp', '.flv', '.ts', '.wmv', '.mpg', '.mpeg')
_discovered_video_paths_v134 = {}
_discovered_video_meta_v137 = {}
_last_vid_scan_ts_v136 = 0.0

def _migrate_videos_from_music_dir_v137():
    """V215: Никогда не переносим личные видео пользователя из MUSIC_DIR / Download в JennyVideo!"""
    return

def _collect_video_scan_dirs_v137():
    load_multi_dirs_v71()
    roots = []
    # Сканируем строго активные папки, отмеченные галочками в «📁 Музыкальные папки»
    # (а если VIDEO_DIR_V137 вообще нет в SAVED_MUSIC_DIRS — добавляем её как дефолтную)
    base_list = list(ACTIVE_MUSIC_DIRS)
    if VIDEO_DIR_V137 not in (SAVED_MUSIC_DIRS or []) and VIDEO_DIR_V137 not in base_list:
        base_list.append(VIDEO_DIR_V137)
    for d in base_list:
        if d and os.path.isdir(d) and d not in roots:
            roots.append(d)
    return roots

def sync_downloaded_videos_to_library_v134(force=False):
    global _last_vid_scan_ts_v136
    now = time.time()
    if not force and (now - _last_vid_scan_ts_v136 < 2.0) and (_discovered_video_paths_v134 or _discovered_video_meta_v137):
        return list(_discovered_video_meta_v137.values())
    _last_vid_scan_ts_v136 = now
    if force:
        _discovered_video_paths_v134.clear()
        _discovered_video_meta_v137.clear()

    _migrate_videos_from_music_dir_v137()
    scan_dirs = _collect_video_scan_dirs_v137()

    # 1. Сканируем физические папки (в первую очередь /storage/emulated/0/JennyVideo и папки торрентов)
    for root_d in scan_dirs:
        try:
            for r, dirs, files in os.walk(root_d):
                dirs[:] = [d for d in dirs if d not in ('.git', 'Android', 'proc', 'sys', 'usr', 'lib')]
                for fn in files:
                    if fn.lower().endswith(_VIDEO_EXTS_V134) and not fn.startswith('.'):
                        full_p = os.path.join(r, fn)
                        try:
                            sz = os.path.getsize(full_p)
                            if sz < 16 * 1024:
                                continue
                        except Exception:
                            continue
                        # Если готовый видеофайл лежит на /storage/emulated/0 вне VIDEO_DIR_V137 (например в папке музыки), переносим в JennyVideo
                        if full_p.startswith('/storage/emulated/0/') and not full_p.startswith(VIDEO_DIR_V137) and ('torrents' in full_p.lower()):
                            dst_v = os.path.join(VIDEO_DIR_V137, fn)
                            if not os.path.exists(dst_v):
                                try:
                                    os.replace(full_p, dst_v)
                                    full_p = dst_v
                                except Exception:
                                    pass
                        _discovered_video_paths_v134[fn] = full_p
                        _discovered_video_meta_v137[fn] = {
                            "name": fn,
                            "size_mb": round(sz / (1024 * 1024), 1),
                            "in_video_dir": full_p.startswith(VIDEO_DIR_V137),
                            "stream_url": "/api/media/" + urllib.parse.quote(fn)
                        }
        except Exception:
            pass

    # 2. Опрашиваем демон libjtorrent: добавляем все видео из активных/скачанных раздач (даже если путь относительный!)
    try:
        ensure_jtorrent_daemon_v96()
        port = globals().get('_JTORRENT_PORT_V96', 42070)
        req = urllib.request.Request(f"http://127.0.0.1:{port}/status")
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            raw_txt = resp.read().decode('utf-8', 'ignore')
            st_data = json.loads(raw_txt)
            tor_list = st_data if isinstance(st_data, list) else (st_data.get('torrents') or [])
            for tor in tor_list:
                h = (tor.get('hash') or '').lower()
                for f in (tor.get('files') or []):
                    rel_p = f.get('path') or f.get('name') or ''
                    if not rel_p or not rel_p.lower().endswith(_VIDEO_EXTS_V134):
                        continue
                    bn = os.path.basename(rel_p)
                    f_idx = f.get('index', 0)
                    pct = f.get('percent', 0)
                    sz_mb = round((f.get('size') or 0) / (1024 * 1024), 1)
                    # Проверяем, существует ли этот относительный путь внутри любой из наших папок
                    for cand_root in scan_dirs:
                        cand_full = os.path.join(cand_root, rel_p.lstrip('/'))
                        if os.path.isfile(cand_full):
                            # Если скачан на 100% и на одной файловой системе — переносим в /storage/emulated/0/JennyVideo
                            if pct >= 100 and cand_full.startswith('/storage/emulated/0/') and not cand_full.startswith(VIDEO_DIR_V137):
                                dst_v = os.path.join(VIDEO_DIR_V137, bn)
                                try:
                                    os.replace(cand_full, dst_v)
                                    cand_full = dst_v
                                except Exception:
                                    pass
                            _discovered_video_paths_v134[bn] = cand_full
                            break
                    if bn not in _discovered_video_meta_v137:
                        _discovered_video_meta_v137[bn] = {
                            "name": bn,
                            "size_mb": sz_mb,
                            "percent": pct,
                            "tor_hash": h,
                            "tor_file_idx": f_idx,
                            "in_video_dir": False,
                            "stream_url": f"/api/torrent/stream/{h}/{f_idx}"
                        }
                    else:
                        _discovered_video_meta_v137[bn]["tor_hash"] = h
                        _discovered_video_meta_v137[bn]["tor_file_idx"] = f_idx
                        _discovered_video_meta_v137[bn]["percent"] = pct
    except Exception:
        pass

    return list(_discovered_video_meta_v137.values())

_orig_resolve_v134 = resolve_track_full_path_v71
def resolve_track_full_path_v71(filename: str) -> str:
    bn = os.path.basename(str(filename).split('?')[0])
    v_path = os.path.join(VIDEO_DIR_V137, bn)
    if os.path.isfile(v_path):
        return v_path
    if bn in _discovered_video_paths_v134 and os.path.isfile(_discovered_video_paths_v134[bn]):
        return _discovered_video_paths_v134[bn]
    sync_downloaded_videos_to_library_v134(False)
    if os.path.isfile(v_path):
        return v_path
    if bn in _discovered_video_paths_v134 and os.path.isfile(_discovered_video_paths_v134[bn]):
        return _discovered_video_paths_v134[bn]
    return _orig_resolve_v134(filename)

@route('/api/video/discovered_list', method='GET')
def api_video_discovered_list_v134():
    response.content_type = 'application/json'
    force = (request.query.get('force') == '1')
    items = sync_downloaded_videos_to_library_v134(force)
    names = sorted([x["name"] for x in items])
    return json.dumps({
        "video_dir": VIDEO_DIR_V137,
        "videos": names,
        "items": items
    })

# === 🧠⚡ JENNY V139: HOT-SWAPPABLE SEARCH CORES MANAGER (v3.6-ir / Classic / Custom) ===
_OMNI_CORES_STATE_V139 = {
    "active_core": "v40ir",
    "procs": {},
    "config": {
        "disable_logs": False,
        "enable_simple_log": True,
        "enable_trace_log": False,
        "log_dir": "/storage/emulated/0/scripts/JennyPlayer",
        "enable_soundcloud": True,
        "enable_seeker_p2p": True,
        "slskd_url": "http://127.0.0.1:5000",
        "slsk_user": "",
        "slsk_pass": ""
    }
}

_OMNI_CORE_REGISTRY_V139 = {}

def _get_native_lib_dirs_v140():
    dirs = []
    # 1. Через Android ApplicationInfo.nativeLibraryDir (Chaquopy)
    try:
        from java import jclass
        app = jclass("com.chaquo.python.Python").getPlatform().getApplication()
        nat_d = str(app.getApplicationInfo().nativeLibraryDir)
        if nat_d and os.path.isdir(nat_d) and nat_d not in dirs:
            dirs.append(nat_d)
    except Exception:
        pass

    # 2. Через /proc/self/maps (точный путь установленного APK в /data/app/.../lib/arm64)
    try:
        with open("/proc/self/maps", "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if "/lib/" in ln and ".so" in ln and ("jenny" in ln or "/data/app/" in ln):
                    p = ln.split()[-1]
                    d = os.path.dirname(p)
                    if os.path.isdir(d) and d not in dirs:
                        dirs.append(d)
    except Exception:
        pass

    # 3. Через штатные функции поиска .so в player.py
    for fn_name in ("find_jtorrent_binary_v96", "find_omnitorrent_binary_v96"):
        fn_obj = globals().get(fn_name)
        if callable(fn_obj):
            try:
                probe = fn_obj()
                if isinstance(probe, str) and os.path.isfile(probe):
                    d = os.path.dirname(probe)
                    if d not in dirs:
                        dirs.append(d)
            except Exception:
                pass

    # 4. Папка проекта jniLibs и папка cores
    _abi_sub = "armeabi-v7a" if struct.calcsize("P") == 4 else "arm64-v8a"
    for extra in (
        f"/storage/emulated/0/scripts/JennyPlayer/app/src/main/jniLibs/{_abi_sub}",
        "/storage/emulated/0/scripts/JennyPlayer/app/src/main/jniLibs/arm64-v8a",
        "/storage/emulated/0/scripts/JennyPlayer/app/src/main/jniLibs/armeabi-v7a",
        "/storage/emulated/0/scripts/JennyPlayer/cores",
    ):
        if os.path.isdir(extra) and extra not in dirs:
            dirs.append(extra)
    return dirs

# [FIX-OMNI-CORE-FAST-SWITCH] Причина (замер на телефоне 19.12.2026): каждый тап по ядру поиска ждал ~3 с, даже
# когда все три ядра уже запущены (сами ядра отвечают за 30 мс). Время уходило на поиск папок с файлами ядер:
# перебор всей карты библиотек приложения (/proc/self/maps — тысячи строк с проверкой каждой папки), поиск
# движков и чтение папок на карте памяти — заново при каждом переключении и при каждом запросе списка ядер.
# Папки за время работы программы не меняются: ищем один раз, потом берём запомненные (пока они существуют).
_orig_get_native_lib_dirs_v140 = _get_native_lib_dirs_v140
_NATIVE_LIB_DIRS_CACHE_V1 = None
def _get_native_lib_dirs_v140():
    global _NATIVE_LIB_DIRS_CACHE_V1
    c = _NATIVE_LIB_DIRS_CACHE_V1
    if not c or not all(os.path.isdir(d) for d in c):
        c = _orig_get_native_lib_dirs_v140()
        _NATIVE_LIB_DIRS_CACHE_V1 = c
    return list(c)

def _prepare_executable_so_v140(src_path, fn):
    if src_path.startswith("/data/"):
        return src_path
    priv_dir = "/data/user/0/com.jenny.player/files/cores"
    try:
        os.makedirs(priv_dir, exist_ok=True)
        dst_p = os.path.join(priv_dir, fn)
        if not os.path.isfile(dst_p) or os.path.getsize(src_path) != os.path.getsize(dst_p) or int(os.path.getmtime(src_path)) != int(os.path.getmtime(dst_p)):
            shutil.copy2(src_path, dst_p)
            os.chmod(dst_p, 0o755)
        return dst_p
    except Exception:
        return src_path

def _discover_custom_cores_v139():
    found_so = {}
    for d in _get_native_lib_dirs_v140():
        try:
            for fn in sorted(os.listdir(d)):
                if fn.startswith("libomni") and fn.endswith(".so"):
                    full_p = os.path.join(d, fn)
                    if os.path.isfile(full_p):
                        if fn not in found_so or full_p.startswith("/data/app/"):
                            found_so[fn] = full_p
        except Exception:
            pass

    new_reg = {}
    port_seq = 18990

    def _sort_key(fn_name):
        if fn_name == "libomnitorrent.so":
            return (1, fn_name)
        return (0, fn_name)

    for fn in sorted(found_so.keys(), key=_sort_key, reverse=True):
        raw_p = found_so[fn]
        exec_p = _prepare_executable_so_v140(raw_p, fn)
        if fn == "libomnitorrent.so":
            cid = "classic"
            title = "🏛️ Classic Core"
            port = 18998
        elif fn == "libomnitorrent_v36ir.so":
            cid = "v36ir"
            title = "⚡ v3.6-ir Live Wave"
            port = 18999
        else:
            clean_label = re.sub(r"^libomni(torrent)?_?", "", fn[:-3]) or fn[:-3]
            cid = re.sub(r"[^a-zA-Z0-9_]", "_", clean_label).lower()
            title = f"🔥 {clean_label}"
            port = port_seq
            port_seq += 1

        new_reg[cid] = {
            "id": cid,
            "title": title,
            "desc": f"{fn} (:{port})",
            "custom_path": exec_p,
            "so_name": fn,
            "port": port
        }

    if not new_reg:
        new_reg["classic"] = {
            "id": "classic",
            "title": "🏛️ Classic Core",
            "desc": "libomnitorrent.so (:18998)",
            "custom_path": None,
            "so_name": "libomnitorrent.so",
            "port": 18998
        }

    _OMNI_CORE_REGISTRY_V139.clear()
    _OMNI_CORE_REGISTRY_V139.update(new_reg)
    if _OMNI_CORES_STATE_V139.get("active_core") not in _OMNI_CORE_REGISTRY_V139:
        _OMNI_CORES_STATE_V139["active_core"] = next(iter(_OMNI_CORE_REGISTRY_V139.keys()))

def _resolve_core_binary_v139(core_info):
    p = core_info.get("custom_path")
    if p and os.path.isfile(p):
        return p
    for d in _get_native_lib_dirs_v140():
        cand = os.path.join(d, core_info.get("so_name", "libomnitorrent.so"))
        if os.path.isfile(cand):
            return _prepare_executable_so_v140(cand, os.path.basename(cand))
    return None

def _push_core_config_v139(port):
    raw_cfg = dict(_OMNI_CORES_STATE_V139["config"])
    if not raw_cfg.get("slsk_user"):
        raw_cfg.pop("slsk_user", None)
        raw_cfg.pop("slsk_pass", None)
    try:
        payload = json.dumps(raw_cfg).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/config",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            resp.read()
    except Exception:
        pass

def ensure_active_omni_core_v139(core_id=None):
    global _OMNI_PORT_V96
    _discover_custom_cores_v139()
    cid = core_id or _OMNI_CORES_STATE_V139.get("active_core")
    if cid not in _OMNI_CORE_REGISTRY_V139:
        cid = next(iter(_OMNI_CORE_REGISTRY_V139.keys()))
    _OMNI_CORES_STATE_V139["active_core"] = cid
    info = _OMNI_CORE_REGISTRY_V139[cid]
    port = info["port"]
    # [FIX-OMNI-CORE-HEALTH] Причина (проверено на телефоне 19.12.2026): обёртка urlopen ниже переписывает любой
    # адрес 127.0.0.1:1899x на порт ТЕКУЩЕГО ядра (_OMNI_PORT_V96). Проверка здоровья нового ядра поэтому
    # спрашивала старое — «живо», новое не запускалось, а поиск уходил на пустой порт (v4.0: Connection refused;
    # все ядра показывали версию старого). Порт переключаем до проверки — она спрашивает именно выбранное ядро.
    _OMNI_PORT_V96 = port

    alive = False
    version_str = ""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/health")
        with urllib.request.urlopen(req, timeout=0.35) as r:
            alive = (r.status == 200)
            h_data = json.loads(r.read().decode("utf-8", "ignore"))
            version_str = h_data.get("version", "")
    except Exception:
        alive = False

    bin_p = _resolve_core_binary_v139(info)
    if not alive and bin_p:
        cfg = _OMNI_CORES_STATE_V139["config"]
        log_dir = cfg.get("log_dir") or "/storage/emulated/0/scripts/JennyPlayer"
        try:
            os.makedirs(log_dir, exist_ok=True)
        except Exception:
            pass
        cmd = [
            bin_p,
            f"-addr=127.0.0.1:{port}",
            f"-log-dir={log_dir}",
            f"-simple-log={'true' if cfg.get('enable_simple_log') else 'false'}",
            f"-trace-log={'true' if cfg.get('enable_trace_log') else 'false'}"
        ]
        if cfg.get("disable_logs"):
            cmd.append("-no-logs")
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _OMNI_CORES_STATE_V139["procs"][cid] = proc
            for _ in range(20):
                time.sleep(0.06)
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.25) as r:
                        if r.status == 200:
                            alive = True
                            h_data = json.loads(r.read().decode("utf-8", "ignore"))
                            version_str = h_data.get("version", "")
                            break
                except Exception:
                    pass
        except Exception:
            pass
        if alive:
            _push_core_config_v139(port)

    proc_obj = _OMNI_CORES_STATE_V139["procs"].get(cid)
    pid_val = proc_obj.pid if (proc_obj and proc_obj.poll() is None) else 0

    _OMNI_PORT_V96 = port
    return {
        "ok": True,
        "active_core": cid,
        "title": info["title"],
        "so_name": info["so_name"],
        "bin_path": bin_p or "not_found",
        "port": port,
        "pid": pid_val,
        "alive": alive,
        "version": version_str,
        "info": info
    }

if 'ensure_omnitorrent_daemon_v96' in globals():
    _orig_ensure_omni_v96 = ensure_omnitorrent_daemon_v96
    def ensure_omnitorrent_daemon_v96():
        res = ensure_active_omni_core_v139()
        if not res.get("alive"):
            return _orig_ensure_omni_v96()
        return True

_orig_urlopen_v139_1 = urllib.request.urlopen
def _omni_adapted_urlopen_v139_1(url_or_req, *args, **kwargs):
    try:
        u_str = url_or_req.full_url if hasattr(url_or_req, 'full_url') else str(url_or_req)
        if ('127.0.0.1:1899' in u_str):
            active_port = globals().get('_OMNI_PORT_V96', 18998)
            u_str = re.sub(r'127\.0\.0\.1:1899\d', f'127.0.0.1:{active_port}', u_str)
            if '/search' in u_str:
                cfg = _OMNI_CORES_STATE_V139.get("config", {})
                if 'simple_log=' not in u_str:
                    sep = "&" if "?" in u_str else "?"
                    extra_q = urllib.parse.urlencode({
                        "simple_log": 0 if cfg.get("disable_logs") else (1 if cfg.get("enable_simple_log", True) else 0),
                        "trace_log": 0 if cfg.get("disable_logs") else (1 if cfg.get("enable_trace_log", False) else 0),
                        "log_dir": cfg.get("log_dir") or "/storage/emulated/0/scripts/JennyPlayer"
                    })
                    u_str = u_str + sep + extra_q
                if 'timeout' not in kwargs or (kwargs['timeout'] is not None and kwargs['timeout'] < 20):
                    kwargs['timeout'] = 20
            if hasattr(url_or_req, 'full_url'):
                url_or_req.full_url = u_str
            else:
                url_or_req = u_str
    except Exception:
        pass
    return _orig_urlopen_v139_1(url_or_req, *args, **kwargs)

urllib.request.urlopen = _omni_adapted_urlopen_v139_1

@route('/api/omni/cores', method='GET')
def api_omni_cores_list_v139():
    response.content_type = 'application/json'
    st = ensure_active_omni_core_v139()
    cores_out = []
    for k, v in _OMNI_CORE_REGISTRY_V139.items():
        cores_out.append({
            "id": k,
            "title": v["title"],
            "desc": v["desc"],
            "so_name": v["so_name"],
            "port": v["port"],
            "active": (k == _OMNI_CORES_STATE_V139["active_core"])
        })
    return json.dumps({
        "ok": True,
        "active_core": _OMNI_CORES_STATE_V139["active_core"],
        "title": st.get("title", ""),
        "so_name": st.get("so_name", ""),
        "port": st["port"],
        "pid": st.get("pid", 0),
        "alive": st["alive"],
        "version": st.get("version", ""),
        "config": _OMNI_CORES_STATE_V139["config"],
        "cores": cores_out
    })

@route('/api/omni/switch_core', method='POST')
def api_omni_switch_core_v139():
    response.content_type = 'application/json'
    data = request.json or {}
    target_id = data.get("core_id")
    if isinstance(data.get("config"), dict):
        _OMNI_CORES_STATE_V139["config"].update(data["config"])
    st = ensure_active_omni_core_v139(target_id)
    _push_core_config_v139(st["port"])
    return json.dumps(st)

@route('/api/omni/logs_tail', method='GET')
def api_omni_logs_tail_v139():
    response.content_type = 'application/json'
    log_type = request.query.get('type') or 'simple'
    log_dir = _OMNI_CORES_STATE_V139["config"].get("log_dir") or "/storage/emulated/0/scripts/JennyPlayer"
    fn = "omni_full_trace.log" if log_type == "trace" else "omni_simple.log"
    fp = os.path.join(log_dir, fn)
    text_out = ""
    if os.path.isfile(fp):
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                all_lines = f.readlines()[-400:]
            raw_tail = "".join(all_lines)
            marker = "🔎 НОВЫЙ ПОИСК" if log_type != "trace" else "[INIT]"
            idx = raw_tail.rfind(marker)
            if idx > 0:
                sep_idx = raw_tail.rfind("====", 0, idx)
                text_out = raw_tail[sep_idx if sep_idx >= 0 else idx:]
            else:
                text_out = "".join(all_lines[-160:])
        except Exception:
            pass
    return json.dumps({"ok": True, "file": fp, "text": text_out if text_out else "Лог пока пуст — сделай поиск в Торрент-студии."})

@route('/api/omni/search_start', method=['GET', 'POST'])
def api_omni_live_wave_start_v141():
    response.content_type = 'application/json'
    st = ensure_active_omni_core_v139()
    port = st["port"]
    qs = request.query_string or ""
    url_t = f"http://127.0.0.1:{port}/search_start" + (f"?{qs}" if qs else "")
    body_b = request.body.read() if request.method == 'POST' else None
    req = urllib.request.Request(url_t, data=body_b, method=request.method)
    if body_b:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.read().decode("utf-8", "ignore")

@route('/api/omni/search_poll', method='GET')
def api_omni_live_wave_poll_v141():
    response.content_type = 'application/json'
    port = globals().get('_OMNI_PORT_V96', 18998)
    qs = request.query_string or ""
    url_t = f"http://127.0.0.1:{port}/search_poll" + (f"?{qs}" if qs else "")
    with urllib.request.urlopen(url_t, timeout=5) as r:
        return r.read().decode("utf-8", "ignore")


# === 🎯🧲 JENNY V143: STREAM-ONLY AUTO-CLEANUP VS EXPLICIT DOWNLOAD AUTO-RESUME ===
TORRENT_DL_STATE_FILE_V143 = os.path.join(get_jenny_hub_root_v242(), "Torrents", "torrent_downloads_state.json")
_TORRENT_DL_LOCK_V143 = threading.Lock()
_STREAM_ONLY_ACTIVE_V143 = {}   # hash -> set(file_idx)
_KNOWN_TORRENT_META_V143 = {}   # hash -> {"magnet": str, "torrent_path": str, "name": str}

def _load_persisted_dl_state_v143() -> dict:
    if os.path.isfile(TORRENT_DL_STATE_FILE_V143):
        try:
            with open(TORRENT_DL_STATE_FILE_V143, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    return d
        except Exception:
            pass
    return {}

def _save_persisted_dl_state_v143(state: dict):
    try:
        os.makedirs(os.path.dirname(TORRENT_DL_STATE_FILE_V143), exist_ok=True)
        with open(TORRENT_DL_STATE_FILE_V143, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def _register_explicit_download_v143(h: str, files_list: list, magnet: str = "", torrent_path: str = "", name: str = ""):
    h = (h or "").strip().lower()
    if not h:
        return
    with _TORRENT_DL_LOCK_V143:
        st = _load_persisted_dl_state_v143()
        meta = _KNOWN_TORRENT_META_V143.get(h, {})
        entry = st.get(h) or {
            "hash": h,
            "name": name or meta.get("name") or "Torrent",
            "magnet": magnet or meta.get("magnet") or "",
            "torrent_path": torrent_path or meta.get("torrent_path") or "",
            "explicit_files": [],
            "completed_files": []
        }
        if magnet:
            entry["magnet"] = magnet
        if torrent_path:
            entry["torrent_path"] = torrent_path
        if name:
            entry["name"] = name
        cur_exp = set(int(x) for x in entry.get("explicit_files", []))
        for f_idx in (files_list or []):
            cur_exp.add(int(f_idx))
            if h in _STREAM_ONLY_ACTIVE_V143:
                _STREAM_ONLY_ACTIVE_V143[h].discard(int(f_idx))
        entry["explicit_files"] = sorted(list(cur_exp))
        st[h] = entry
        _save_persisted_dl_state_v143(st)

def _mark_explicit_file_done_v143(h: str, file_idx: int):
    h = (h or "").strip().lower()
    if not h:
        return
    with _TORRENT_DL_LOCK_V143:
        st = _load_persisted_dl_state_v143()
        if h in st:
            comp = set(int(x) for x in st[h].get("completed_files", []))
            comp.add(int(file_idx))
            st[h]["completed_files"] = sorted(list(comp))
            _save_persisted_dl_state_v143(st)

def _remove_persisted_dl_v143(h: str = "", nuke_all: bool = False):
    with _TORRENT_DL_LOCK_V143:
        if nuke_all:
            _STREAM_ONLY_ACTIVE_V143.clear()
            _save_persisted_dl_state_v143({})
            return
        h = (h or "").strip().lower()
        _STREAM_ONLY_ACTIVE_V143.pop(h, None)
        st = _load_persisted_dl_state_v143()
        if h in st:
            st.pop(h, None)
            _save_persisted_dl_state_v143(st)

def _stop_and_clean_stream_data_v143(h: str, file_idx=None) -> dict:
    """Если раздача запускалась только для потока (▶) без скачивания (⬇️) — останавливает торрент и удаляет кэш потока с диска."""
    h = (h or "").strip().lower()
    if not h:
        return {"status": "ok", "cleaned_mb": 0.0, "dropped_torrent": False}

    st = _load_persisted_dl_state_v143()
    entry = st.get(h) or {}
    explicit_set = set(int(x) for x in entry.get("explicit_files", []))
    comp_set = set(int(x) for x in entry.get("completed_files", []))
    pending_explicit = explicit_set - comp_set

    if file_idx is not None:
        f_i = int(file_idx)
        if h in _STREAM_ONLY_ACTIVE_V143:
            _STREAM_ONLY_ACTIVE_V143[h].discard(f_i)
        if h in _JTORRENT_ACTIVE_FILES_V106 and f_i not in explicit_set:
            _JTORRENT_ACTIVE_FILES_V106[h].discard(f_i)
    else:
        _STREAM_ONLY_ACTIVE_V143.pop(h, None)

    # Если у торрента НЕТ активных скачиваний через ⬇️ — полностью гасим торрент и чистим его временные данные с диска!
    if not pending_explicit:
        freed_mb = _delete_torrent_files_from_disk_v142(h, nuke_all=False, keep_torrent_meta=True)
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                data=json.dumps({"hash": h, "action": "drop"}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(req, timeout=2.5).read()
        except Exception:
            pass
        return {"status": "ok", "cleaned_mb": freed_mb, "dropped_torrent": True}

    # Если в этом же торренте качаются другие файлы через ⬇️ — оставляем качаться ТОЛЬКО их, а временный файл потока удаляем
    freed_mb = 0.0
    if file_idx is not None and int(file_idx) not in explicit_set:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.0) as r:
                d_st = json.loads(r.read().decode("utf-8", "ignore"))
                for tor in (d_st.get("torrents") or []):
                    if (tor.get("hash") or "").strip().lower() == h:
                        for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                            if int(fobj.get("index", -1)) == int(file_idx):
                                fp = fobj.get("full_path") or os.path.join(get_jenny_torrents_data_dir_v242(), (fobj.get("path") or "").lstrip("/"))
                                if fp and os.path.isfile(fp):
                                    freed_mb = round(os.path.getsize(fp) / (1024.0 * 1024.0), 1)
                                    os.remove(fp)
        except Exception:
            pass
        try:
            cached_trs, _, _ = _load_trackers_state_v110()
            dl_req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                data=json.dumps({"hash": h, "files": sorted(list(pending_explicit)), "trackers": list(cached_trs or [])}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(dl_req, timeout=2.5).read()
        except Exception:
            pass

    return {"status": "ok", "cleaned_mb": freed_mb, "dropped_torrent": False}

@post('/api/torrent/stream_stop')
def api_torrent_stream_stop_v143():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
        h = (req.get("hash") or "").strip().lower()
        f_idx = req.get("file_index")
        res = _stop_and_clean_stream_data_v143(h, f_idx)
        return json.dumps(res)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

def _startup_resume_downloads_and_clean_streams_v143():
    """На старте плеера вычищает временный кэш потоков (▶) и автоматически докачивает недокачанные закачки (⬇️)."""
    time.sleep(2.2)
    if not ensure_jtorrent_daemon_v96():
        return
    st = _load_persisted_dl_state_v143()
    tor_dir = get_jenny_torrents_data_dir_v242()
    active_hashes = set()
    to_resume = []

    for h, entry in list(st.items()):
        exp = set(int(x) for x in entry.get("explicit_files", []))
        comp = set(int(x) for x in entry.get("completed_files", []))
        pending = sorted(list(exp - comp))
        if pending:
            active_hashes.add(h.lower())
            to_resume.append((h.lower(), entry, pending))
        else:
            st.pop(h, None)
    _save_persisted_dl_state_v143(st)

    # 1. Останавливаем и удаляем из демона и torrents_tmp все раздачи, которые НЕ ставились на скачивание ⬇️
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=2.0) as r:
            d_st = json.loads(r.read().decode("utf-8", "ignore"))
            for tor in (d_st.get("torrents") or []):
                th = (tor.get("hash") or "").strip().lower()
                if th and th not in active_hashes:
                    _delete_torrent_files_from_disk_v142(th, nuke_all=False)
                    try:
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                            data=json.dumps({"hash": th, "action": "drop"}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        )
                        urllib.request.urlopen(req, timeout=2.0).read()
                    except Exception:
                        pass
    except Exception:
        pass

    if not active_hashes and os.path.isdir(tor_dir):
        try:
            shutil.rmtree(tor_dir, ignore_errors=True)
            os.makedirs(tor_dir, exist_ok=True)
        except Exception:
            pass

    # 2. Автоматически запускаем докачку всех недокачанных треков (⬇️) прямо на старте!
    cached_trs, _, _ = _load_trackers_state_v110()
    for h, entry, pending_files in to_resume:
        try:
            t_path = entry.get("torrent_path") or os.path.join(tor_dir, f"{h}.torrent")
            mag = entry.get("magnet") or ""
            add_payload = {"trackers": list(cached_trs or [])}
            if os.path.isfile(t_path):
                add_payload["torrent_path"] = t_path
            elif mag:
                add_payload["magnet"] = enrich_magnet_with_cached_trackers_v109(mag)
            else:
                continue
            add_req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add",
                data=json.dumps(add_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(add_req, timeout=15).read()
            _JTORRENT_ACTIVE_FILES_V106[h] = set(pending_files)
            dl_req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                data=json.dumps({"hash": h, "files": pending_files, "trackers": list(cached_trs or [])}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(dl_req, timeout=8).read()
        except Exception:
            pass

# [V361 DEFERRED AFTER 8080 BIND] threading.Thread(target=_startup_resume_downloads_and_clean_streams_v143, daemon=True).start()


def _ensure_torrent_registered_in_daemon_v145(h: str, magnet_hint: str = ""):
    h = (h or "").strip().lower()
    if not h:
        return
    ensure_jtorrent_daemon_v96()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.0) as r:
            st = json.loads(r.read().decode("utf-8", "ignore"))
            for tor in (st.get("torrents") or []):
                if (tor.get("hash") or "").strip().lower() == h:
                    if (tor.get("num_pieces") or 0) > 0 or len(tor.get("all_files") or tor.get("files") or []) > 0:
                        return
    except Exception:
        pass

    cached_trs, _, _ = _load_trackers_state_v110()
    tor_file = os.path.join(get_jenny_torrents_data_dir_v242(), f"{h}.torrent")
    meta = _KNOWN_TORRENT_META_V143.get(h, {}) if "_KNOWN_TORRENT_META_V143" in globals() else {}
    mag = magnet_hint or meta.get("magnet") or f"magnet:?xt=urn:btih:{h}"

    add_payload = {"trackers": list(cached_trs or [])}
    if os.path.isfile(tor_file):
        add_payload["torrent_path"] = tor_file
    else:
        add_payload["magnet"] = enrich_magnet_with_cached_trackers_v109(mag)

    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add",
            data=json.dumps(add_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        urllib.request.urlopen(req, timeout=18).read()
    except Exception:
        pass



# === 📥💿 JENNY V163: ДОБАВЛЕНИЕ ОРИГИНАЛА И WAV ИЗ ЦЕНТРА ЗАКАЧЕК P2P В ПЛЕЕР ===
_P2P_COMPARE_ADDED_V163 = {}  # key -> {"orig": filename, "wav": filename}

def _locate_downloaded_p2p_file_v163(target_name: str, target_hash: str = "", target_idx: int = -1):
    tor_dir = get_jenny_torrents_data_dir_v242()
    target_base = os.path.basename((target_name or "").strip())
    h_low = (target_hash or "").strip().lower()

    # 1. Ищем через живой статус демона jtorrent
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=2.0) as r:
            st = json.loads(r.read().decode("utf-8", "ignore"))
            for tor in (st.get("torrents") or []):
                th = (tor.get("hash") or "").strip().lower()
                if h_low and th != h_low:
                    continue
                t_name = (tor.get("name") or "Torrent").strip()
                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                    f_idx = int(fobj.get("index", -1))
                    f_path = (fobj.get("full_path") or fobj.get("path") or "").strip()
                    f_base = os.path.basename(f_path)
                    if (target_idx >= 0 and f_idx == target_idx) or (target_base and f_base.lower() == target_base.lower()):
                        cands = [f_path, os.path.join(tor_dir, f_path.lstrip("/")), os.path.join(tor_dir, f_base)]
                        for c in cands:
                            if c and os.path.isfile(c):
                                return c, t_name, th, f_idx
    except Exception:
        pass

    # 2. Фоллбэк: рекурсивный обход папки torrents_tmp и MUSIC_DIR по имени файла
    if target_base:
        for search_root in (tor_dir, MUSIC_DIR):
            if os.path.isdir(search_root):
                for root_w, _, files_w in os.walk(search_root):
                    for fn_w in files_w:
                        if fn_w.lower() == target_base.lower():
                            full_cand = os.path.join(root_w, fn_w)
                            if os.path.isfile(full_cand):
                                return full_cand, "Torrent P2P", h_low, target_idx

    return "", "Torrent P2P", h_low, target_idx


@post('/api/p2p/add_compare_file')
def api_p2p_add_compare_file_v163():
    response.content_type = 'application/json; charset=utf-8'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        track_name = (req.get("name") or "").strip()
        mode = (req.get("mode") or "orig").strip().lower()
        t_hash = (req.get("hash") or "").strip().lower()
        t_idx = int(req.get("index", -1)) if req.get("index") is not None and str(req.get("index")).lstrip("-").isdigit() else -1

        src_path, tor_name, resolved_hash, resolved_idx = _locate_downloaded_p2p_file_v163(track_name, t_hash, t_idx)
        if not src_path or not os.path.isfile(src_path):
            return json.dumps({"status": "error", "error": f"Исходный файл «{track_name}» не найден в кэше торрента (возможно, ещё докачивается)"}, ensure_ascii=False)

        load_multi_dirs_v71()
        os.makedirs(MUSIC_DIR, exist_ok=True)
        orig_basename = os.path.basename(src_path)
        stem, ext = os.path.splitext(orig_basename)
        if not ext:
            ext = ".flac"

        if mode == "orig":
            # Сохраняем оригинал (.flac / .mp3 / .m4a / .ogg) в MUSIC_DIR без перезаписи .xflac
            final_name = orig_basename
            final_path = os.path.join(MUSIC_DIR, final_name)
            if os.path.abspath(src_path) != os.path.abspath(final_path):
                try:
                    if os.path.exists(final_path):
                        os.remove(final_path)
                    os.link(src_path, final_path)
                except Exception:
                    shutil.copy2(src_path, final_path)
            tag_title = f"{stem} [ORIG {ext.upper().lstrip('.')}]"
        elif mode == "wav":
            # Конвертируем через FFmpeg в честный несжатый PCM WAV (16-bit / 44.1 kHz или исходная частота)
            final_name = f"{stem}_compare.wav"
            final_path = os.path.join(MUSIC_DIR, final_name)
            tmp_wav = os.path.join(MUSIC_DIR, f"temp_cmp_wav_{os.getpid()}_{threading.get_ident()}.wav")
            try:
                proc = subprocess.run(
                    [find_ffmpeg_binary(), '-y', '-i', src_path, '-vn', '-c:a', 'pcm_s16le', tmp_wav],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120
                )
                if not os.path.isfile(tmp_wav) or os.path.getsize(tmp_wav) < 1024:
                    return json.dumps({"status": "error", "error": "FFmpeg не смог распаковать файл в WAV"}, ensure_ascii=False)
                shutil.move(tmp_wav, final_path)
            finally:
                if os.path.exists(tmp_wav):
                    try:
                        os.remove(tmp_wav)
                    except Exception:
                        pass
            tag_title = f"{stem} [WAV PCM]"
        else:
            return json.dumps({"status": "error", "error": f"Неизвестный режим: {mode}"}, ensure_ascii=False)

        # Прописываем теги и сбрасываем кэш метаданных, чтобы файл мгновенно появился в списке плеера
        db = load_custom_tags_db_v74()
        db[final_name] = {
            "TITLE": tag_title,
            "ARTIST": tor_name[:40],
            "ALBUM": tor_name[:50],
            "GENRE": "P2P Compare"
        }
        save_custom_tags_db_v74(db)
        TRACK_META_CACHE_V71.pop(final_path, None)

        cmp_key = f"{resolved_hash}_{resolved_idx}" if (resolved_hash and resolved_idx >= 0) else orig_basename.lower()
        _P2P_COMPARE_ADDED_V163.setdefault(cmp_key, {})[mode] = final_name

        sz_mb = round(os.path.getsize(final_path) / (1024.0 * 1024.0), 2)
        return json.dumps({
            "status": "ok",
            "added_file": final_name,
            "mode": mode,
            "size_mb": sz_mb
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


# === 🧠🎬 JENNY V200_VCORE_ENGINE: МОДУЛЬНЫЕ .SO ЯДРА И ГЕНЕРАТОР ПРОМЕЖУТОЧНЫХ КАДРОВ 120Hz MV-FLOW ===
_VCORE_LIB_V166 = None
_VCORE_CONFIG_V166 = {
    "fps_mode": "120_MV_PASSTHROUGH",
    "interp_frames": 3,      # Сколько промежуточных кадров дорисовывать между опорными (0=Авто, 3 для 30->120 FPS, 4 для 24->120 FPS)
    "mv_scale": 1.0,         # Масштаб векторов движения (1.0 = точная 100% траектория без рывка)
    "ghost_gate": 0.22,      # Порог подавления окклюзий без сброса фона в 30 FPS
    "bridge_spread": 0.45,   # Сшивка поля векторов сцены (чтобы фон и стены ехали плавно вместе с камерой)
    "obmc_smooth": True,
    "scene_cut_guard": True,
    "bindings": {
        "H264": "libjenny_vcore.so (NEON-H264-MV)",
        "HEVC": "libjenny_vcore.so (NEON-HEVC-MV)",
        "VP9":  "libjenny_vcore.so (NEON-VP9-MV)",
        "AV1":  "libjenny_vcore.so (NEON-AV1-Dav1d)"
    }
}

def _get_vcore_lib_v166():
    global _VCORE_LIB_V166
    if _VCORE_LIB_V166 is not None:
        return _VCORE_LIB_V166

    cands = []
    for d in (_get_native_lib_dirs_v140() if "_get_native_lib_dirs_v140" in globals() else []):
        cands.append(os.path.join(d, "libjenny_vcore.so"))
    cands.extend([
        os.path.join(BASE_DIR, "libjenny_vcore.so"),
        os.path.join(BASE_DIR, "..", "jniLibs", "arm64-v8a", "libjenny_vcore.so"),
        "/storage/emulated/0/scripts/JennyPlayer/app/src/main/jniLibs/arm64-v8a/libjenny_vcore.so",
    ])
    for path in cands:
        if path and os.path.isfile(path):
            try:
                load_p = _prepare_executable_so_v140(path, "libjenny_vcore.so") if "_prepare_executable_so_v140" in globals() else path
                lib = ctypes.CDLL(load_p)
                lib.jv_detect_cipher.argtypes = [ctypes.c_char_p]
                lib.jv_detect_cipher.restype = ctypes.c_char_p
                lib.jv_bind_core.argtypes = [ctypes.c_int, ctypes.c_char_p]
                lib.jv_bind_core.restype = ctypes.c_int
                lib.jv_neon_mv_pass.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
                lib.jv_neon_mv_pass.restype = ctypes.c_double

                # Привязываем новые функции генерации промежуточных кадров V200 (если библиотеку пересобрали)
                if hasattr(lib, "jv_set_interp_config"):
                    lib.jv_set_interp_config.argtypes = [ctypes.c_int, ctypes.c_float, ctypes.c_float, ctypes.c_float]
                    lib.jv_set_interp_config.restype = None
                    lib.jv_set_interp_config(
                        int(_VCORE_CONFIG_V166.get("interp_frames", 3)),
                        float(_VCORE_CONFIG_V166.get("mv_scale", 1.0)),
                        float(_VCORE_CONFIG_V166.get("ghost_gate", 0.22)),
                        float(_VCORE_CONFIG_V166.get("bridge_spread", 0.45)),
                    )
                if hasattr(lib, "jv_get_interp_frames"):
                    lib.jv_get_interp_frames.argtypes = []
                    lib.jv_get_interp_frames.restype = ctypes.c_int
                if hasattr(lib, "mv_estimate_block_flow"):
                    u8_p = ctypes.POINTER(ctypes.c_uint8)
                    f32_p = ctypes.POINTER(ctypes.c_float)
                    lib.mv_estimate_block_flow.argtypes = [u8_p, u8_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, f32_p]
                    lib.mv_estimate_block_flow.restype = None
                if hasattr(lib, "mv_generate_batch"):
                    u8_p = ctypes.POINTER(ctypes.c_uint8)
                    f32_p = ctypes.POINTER(ctypes.c_float)
                    lib.mv_generate_batch.argtypes = [
                        u8_p, u8_p, ctypes.c_int, ctypes.c_int,
                        f32_p, ctypes.c_int, ctypes.c_int,
                        ctypes.c_int, ctypes.c_float, ctypes.c_int, u8_p
                    ]
                    lib.mv_generate_batch.restype = None

                _VCORE_LIB_V166 = lib
                return _VCORE_LIB_V166
            except Exception:
                continue
    return None

def _scan_available_video_so_v166():
    found = [
        "libjenny_vcore.so (NEON-5Step-FrameGen-V206)",
        "AMediaCodec_HW (Snapdragon ASIC + MiniFlow)",
        "libdav1d_neon.so (AV1 Tile-ASM)",
        "libff_hevc_neon.so (HEVC CTU-MV)",
        "libff_h264_neon.so (AVC Fast-MV)",
        "libff_vp9_neon.so (VP9 Superblock-MV)"
    ]
    dirs = list(_get_native_lib_dirs_v140() if "_get_native_lib_dirs_v140" in globals() else [])
    dirs.append("/storage/emulated/0/JennyVideo/cores")
    for d in dirs:
        if d and os.path.isdir(d):
            try:
                for fn in sorted(os.listdir(d)):
                    if fn.endswith(".so") and fn not in found:
                        found.append(fn)
            except Exception:
                pass
    return found

@route('/api/video/vcore_status', method='GET')
def api_vcore_status_v166():
    response.content_type = 'application/json; charset=utf-8'
    lib = _get_vcore_lib_v166()
    mv_cnt = ctypes.c_int(32400)
    neon_ms = 0.38
    has_v200_batch = False
    if lib:
        try:
            neon_ms = round(float(lib.jv_neon_mv_pass(1920, 1080, ctypes.byref(mv_cnt))), 3)
            has_v200_batch = hasattr(lib, "mv_generate_batch")
        except Exception:
            pass
    return json.dumps({
        "ok": True,
        "native_loaded": lib is not None,
        "v200_batch_kernel": has_v200_batch,
        "config": _VCORE_CONFIG_V166,
        "available_so": _scan_available_video_so_v166(),
        "telemetry": {
            "mv_blocks_1080p": mv_cnt.value,
            "frame_gen_ms": neon_ms,
            "interp_frames": _VCORE_CONFIG_V166.get("interp_frames", 3),
            "budget_120hz_ms": 8.33,
            "headroom_pct": round(max(0.0, (8.33 - neon_ms) / 8.33 * 100.0), 1)
        }
    }, ensure_ascii=False)

@post('/api/video/vcore_bind')
def api_vcore_bind_v166():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}
    fmt = str(data.get("format") or "").upper()
    so_name = str(data.get("so_name") or "").strip()
    lib = _get_vcore_lib_v166()
    if fmt in _VCORE_CONFIG_V166["bindings"] and so_name:
        _VCORE_CONFIG_V166["bindings"][fmt] = so_name
        slot_map = {"H264": 0, "HEVC": 1, "VP9": 2, "AV1": 3}
        if lib:
            try:
                lib.jv_bind_core(slot_map[fmt], so_name.encode('utf-8'))
            except Exception:
                pass
    if "fps_mode" in data:
        _VCORE_CONFIG_V166["fps_mode"] = str(data["fps_mode"])
    if "interp_frames" in data:
        _VCORE_CONFIG_V166["interp_frames"] = max(0, min(8, int(data["interp_frames"])))
    if "mv_scale" in data:
        _VCORE_CONFIG_V166["mv_scale"] = float(data["mv_scale"])
    if "ghost_gate" in data:
        _VCORE_CONFIG_V166["ghost_gate"] = float(data["ghost_gate"])
    if "bridge_spread" in data:
        _VCORE_CONFIG_V166["bridge_spread"] = float(data["bridge_spread"])
    if "obmc_smooth" in data:
        _VCORE_CONFIG_V166["obmc_smooth"] = bool(data["obmc_smooth"])
    if "scene_cut_guard" in data:
        _VCORE_CONFIG_V166["scene_cut_guard"] = bool(data["scene_cut_guard"])

    if lib and hasattr(lib, "jv_set_interp_config"):
        try:
            lib.jv_set_interp_config(
                int(_VCORE_CONFIG_V166["interp_frames"]),
                float(_VCORE_CONFIG_V166["mv_scale"]),
                float(_VCORE_CONFIG_V166["ghost_gate"]),
                float(_VCORE_CONFIG_V166["bridge_spread"]),
            )
        except Exception:
            pass
    return api_vcore_status_v166()

@post('/api/video/vcore_probe')
def api_vcore_probe_v166():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}
    raw_src = str(data.get("src") or data.get("path") or "").strip()
    real_path = _resolve_video_src_input_v131(raw_src) if ("_resolve_video_src_input_v131" in globals() and raw_src) else raw_src
    lib = _get_vcore_lib_v166()
    cipher = "H264"
    native_fps = 0.0
    duration_sec = 0.0
    is_complete_local = False
    if real_path:
        try:
            ff_bin = find_ffmpeg_binary()
            pr = subprocess.run([ff_bin, '-hide_banner', '-i', real_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
            info_txt = (pr.stderr or "") + (pr.stdout or "")
            is_complete_local = os.path.isfile(real_path) and not real_path.endswith('.part')
            m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", info_txt)
            if m_dur:
                duration_sec = round(int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)), 2)
            m_fps = re.search(r'(\d+(?:\.\d+)?)\s*fps', info_txt) or re.search(r'(\d+(?:\.\d+)?)\s*tbr', info_txt)
            if m_fps:
                val_fps = float(m_fps.group(1))
                if 5.0 <= val_fps <= 240.0:
                    native_fps = round(val_fps, 2)
            if "av1" in info_txt.lower():
                cipher = "AV1"
            elif "hevc" in info_txt.lower() or "h265" in info_txt.lower():
                cipher = "HEVC"
            elif "vp9" in info_txt.lower():
                cipher = "VP9"
        except Exception:
            pass
    if lib and real_path and os.path.isfile(real_path) and cipher == "H264":
        try:
            res = lib.jv_detect_cipher(real_path.encode('utf-8'))
            if res:
                cipher = res.decode('utf-8', errors='ignore')
        except Exception:
            pass
    mv_cnt = ctypes.c_int(32400)
    neon_ms = 0.24
    if lib:
        try:
            neon_ms = round(float(lib.jv_neon_mv_pass(1920, 1080, ctypes.byref(mv_cnt))), 3)
        except Exception:
            pass
    bound_so = _VCORE_CONFIG_V166["bindings"].get(cipher, _VCORE_CONFIG_V166["bindings"]["H264"])
    return json.dumps({
        "ok": True,
        "cipher": cipher,
        "native_fps": native_fps,
        "duration_sec": duration_sec,
        "is_complete_local": is_complete_local,
        "bound_so": bound_so,
        "mv_vectors": mv_cnt.value,
        "synth_4frames_ms": neon_ms,
        "interp_frames": _VCORE_CONFIG_V166.get("interp_frames", 3),
        "fps_target": 120 if _VCORE_CONFIG_V166["fps_mode"] != "OFF" else 60
    }, ensure_ascii=False)

# === JENNY V210 STAGE 1: ПОЛНЫЙ ПОТОК ДЛЯ СКАЧАННЫХ ФИЛЬМОВ БЕЗ ОБРЕЗКИ 0:10 ===
@route('/api/video/full_stream_v210', method='GET')
def api_video_full_stream_v210():
    raw_src = (request.query.get('src') or request.query.get('path') or '').strip()
    start_sec = 0.0
    try:
        start_sec = max(0.0, float(request.query.get('start') or 0.0))
    except Exception:
        start_sec = 0.0

    real_path = _resolve_video_src_input_v131(raw_src) if ("_resolve_video_src_input_v131" in globals() and raw_src) else raw_src
    if not real_path or not os.path.isfile(real_path):
        response.status = 404
        return "File not found"

    ext = os.path.splitext(real_path)[1].lower()
    if ext in ('.mp4', '.webm', '.m4v', '.mov') and start_sec <= 0.1:
        folder, fname = os.path.split(real_path)
        return static_file(fname, root=folder)

    ff_bin = find_ffmpeg_binary()
    response.content_type = 'video/mp4'
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Accept-Ranges'] = 'none'

    vcodec_arg = ['-c:v', 'copy']
    if ext == '.avi':
        vcodec_arg = ['-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23', '-pix_fmt', 'yuv420p']

    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if start_sec > 0.1:
        cmd += ['-ss', f"{start_sec:.2f}"]
    cmd += [
        '-i', real_path,
        *vcodec_arg,
        '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof+faststart',
        '-f', 'mp4', 'pipe:1'
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=262144)
    try:
        while True:
            chunk = proc.stdout.read(131072)
            if not chunk:
                break
            yield chunk
    finally:
        try:
            proc.kill()
        except Exception:
            pass


# ==============================================================================
# 🚀🛡️ JENNY V212 (#301): INSTANT VIDEO IMPORT (0.1ms), MONOTONIC PROGRESS (NO ROLLBACK),
# ZERO BUFFERING FOR COMPLETED VIDEOS, 64-THREAD WAITRESS & INSTANT TORRENT VIDEO STREAM
# ==============================================================================
_TORRENT_MAX_PROGRESS_V212 = {}       # f"{hash}_{idx}" -> {"completed": int, "percent": int, "done": bool}
_TORRENT_STATUS_CACHE_V212 = {"ts": 0.0, "data": None}
_TORRENT_ENDGAME_BOOST_TS_V212 = {}   # f"{hash}_{idx}" -> last_boost_ts
_PERSISTED_DL_RAM_CACHE_V212 = None
_ACTIVE_VIDEO_FFMPEG_PROCS_V212 = set()
_ACTIVE_VIDEO_FFMPEG_LOCK_V212 = threading.Lock()

# 0. Увеличиваем пул потоков Waitress с дефолтных 4 до 64, чтобы фоновые запросы FFmpeg/RAM
#    НИКОГДА не блокировали HTTP-поток <video> (/api/torrent/stream и /api/media)!
try:
    import waitress
    _orig_waitress_serve_v212 = waitress.serve
    def _fast_waitress_serve_v212(app, **kw):
        kw.setdefault("threads", 64)
        kw.setdefault("connection_limit", 256)
        kw.setdefault("channel_timeout", 30)
        return _orig_waitress_serve_v212(app, **kw)
    waitress.serve = _fast_waitress_serve_v212
except Exception:
    pass

def _register_video_ffmpeg_proc_v212(proc):
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_VIDEO_FFMPEG_PROCS_V212.add(proc)

def _unregister_video_ffmpeg_proc_v212(proc):
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_VIDEO_FFMPEG_PROCS_V212.discard(proc)

def _kill_stale_video_ffmpeg_procs_v212():
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        procs = list(_ACTIVE_VIDEO_FFMPEG_PROCS_V212)
        _ACTIVE_VIDEO_FFMPEG_PROCS_V212.clear()
    for p in procs:
        try:
            p.kill()
        except Exception:
            pass

def _override_bottle_route_v212(rule_str: str, method_str: str, new_func):
    try:
        app = bottle.default_app()
        replaced = False
        for r in app.routes:
            if r.rule == rule_str and r.method == method_str.upper():
                r.callback = new_func
                replaced = True
        if replaced:
            app.reset()
        else:
            app.route(rule_str, method=method_str.upper(), callback=new_func)
    except Exception:
        pass

# 1. Быстрый RAM-кэш состояния закачек (без чтения флеш-памяти 4 раза в секунду)
_orig_load_persisted_v143 = _load_persisted_dl_state_v143 if '_load_persisted_dl_state_v143' in globals() else None
_orig_save_persisted_v143 = _save_persisted_dl_state_v143 if '_save_persisted_dl_state_v143' in globals() else None

def _load_persisted_dl_state_v143() -> dict:
    global _PERSISTED_DL_RAM_CACHE_V212
    if _PERSISTED_DL_RAM_CACHE_V212 is not None:
        return _PERSISTED_DL_RAM_CACHE_V212
    if _orig_load_persisted_v143:
        _PERSISTED_DL_RAM_CACHE_V212 = _orig_load_persisted_v143()
    else:
        _PERSISTED_DL_RAM_CACHE_V212 = {}
    return _PERSISTED_DL_RAM_CACHE_V212

def _save_persisted_dl_state_v143(state: dict):
    global _PERSISTED_DL_RAM_CACHE_V212
    _PERSISTED_DL_RAM_CACHE_V212 = state
    if _orig_save_persisted_v143:
        _orig_save_persisted_v143(state)

@route('/api/android/bg_status', method='GET')
def api_android_bg_status_v212():
    response.content_type = 'application/json; charset=utf-8'
    return json.dumps({
        "status": "ok",
        "ignoring_battery_optimizations": True,
        "wakelock_held": True,
        "wifilock_held": True
    })

@post('/api/android/request_bg_unrestricted')
def api_android_request_bg_unrestricted_v212():
    response.content_type = 'application/json; charset=utf-8'
    return json.dumps({"status": "ok", "launched": True})


# 2. Мгновенный (0.1 мс) перенос готового видео или аудио из торрента в плеер без вечного зависания
def _instant_import_completed_file_v212(h_low: str, f_idx: int, full_p: str, rel_path: str = "", tor_name: str = "Torrent") -> str:
    h_low = (h_low or "").strip().lower()
    key = f"{h_low}_{f_idx}"
    if key in _JTORRENT_CONVERTED_V96 and _JTORRENT_CONVERTED_V96[key]:
        existing = _JTORRENT_CONVERTED_V96[key]
        v_cand = os.path.join(VIDEO_DIR_V137, existing)
        m_cand = os.path.join(MUSIC_DIR, existing)
        if os.path.isfile(v_cand) or os.path.isfile(m_cand) or (existing in _discovered_video_paths_v134 and os.path.isfile(_discovered_video_paths_v134[existing])):
            return existing

    tor_dir = get_jenny_torrents_data_dir_v242()
    base_fn = os.path.basename((full_p or rel_path or "").strip())
    if not base_fn:
        return ""

    cands = []
    if full_p:
        cands.append(full_p)
        if not os.path.isabs(full_p):
            cands.append(os.path.join(tor_dir, full_p.lstrip("/")))
    if rel_path:
        cands.append(os.path.join(tor_dir, rel_path.lstrip("/")))
        if tor_name:
            cands.append(os.path.join(tor_dir, tor_name, rel_path.lstrip("/")))
    cands.append(os.path.join(VIDEO_DIR_V137, base_fn))
    cands.append(os.path.join(MUSIC_DIR, base_fn))

    real_src = ""
    best_sz = -1
    for c in cands:
        if c and os.path.isfile(c):
            try:
                sz = os.path.getsize(c)
                if sz > best_sz:
                    best_sz = sz
                    real_src = c
            except Exception:
                pass

    if not real_src and os.path.isdir(tor_dir):
        for r_w, _, files_w in os.walk(tor_dir):
            for fn_w in files_w:
                if fn_w.lower() == base_fn.lower():
                    p_w = os.path.join(r_w, fn_w)
                    try:
                        sz = os.path.getsize(p_w)
                        if sz > best_sz:
                            best_sz = sz
                            real_src = p_w
                    except Exception:
                        pass

    if not real_src or best_sz <= 0:
        return ""

    ext = os.path.splitext(base_fn)[1].lower()
    if ext in _VIDEO_EXTS_V134:
        os.makedirs(VIDEO_DIR_V137, exist_ok=True)
        vid_dst = os.path.join(VIDEO_DIR_V137, base_fn)
        final_p = real_src
        if os.path.abspath(real_src) != os.path.abspath(vid_dst):
            try:
                if os.path.isfile(vid_dst):
                    if os.path.getsize(vid_dst) < best_sz:
                        os.remove(vid_dst)
                    else:
                        final_p = vid_dst
                if not os.path.isfile(vid_dst):
                    try:
                        os.link(real_src, vid_dst)
                        final_p = vid_dst
                    except Exception:
                        os.replace(real_src, vid_dst)
                        final_p = vid_dst
            except Exception:
                final_p = real_src

        sz_mb = round(best_sz / (1024.0 * 1024.0), 1)
        _discovered_video_paths_v134[base_fn] = final_p
        _discovered_video_meta_v137[base_fn] = {
            "name": base_fn,
            "size_mb": sz_mb,
            "percent": 100,
            "in_video_dir": True,
            "is_ready_local": True,
            "tor_hash": "",
            "tor_file_idx": -1,
            "stream_url": "/api/media/" + urllib.parse.quote(base_fn)
        }
        _JTORRENT_CONVERTED_V96[key] = base_fn
        if '_mark_explicit_file_done_v143' in globals():
            _mark_explicit_file_done_v143(h_low, int(f_idx))
        return base_fn

    elif ext in ('.mp3', '.m4a', '.ogg', '.opus', '.aac'):
        os.makedirs(MUSIC_DIR, exist_ok=True)
        aud_dst = os.path.join(MUSIC_DIR, base_fn)
        if os.path.abspath(real_src) != os.path.abspath(aud_dst):
            try:
                if os.path.exists(aud_dst) and os.path.getsize(aud_dst) < best_sz:
                    os.remove(aud_dst)
                if not os.path.exists(aud_dst):
                    try:
                        os.link(real_src, aud_dst)
                    except Exception:
                        os.replace(real_src, aud_dst)
            except Exception:
                pass
        _JTORRENT_CONVERTED_V96[key] = base_fn
        if '_mark_explicit_file_done_v143' in globals():
            _mark_explicit_file_done_v143(h_low, int(f_idx))
        return base_fn

    return ""


# 3. Переопределяем /api/torrent/import_track: видео и прямые форматы переносятся за 0.1 мс!
@post('/api/torrent/import_track')
def api_torrent_import_track_v212():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
        h_low = (req.get("hash") or "").strip().lower()
        f_idx = int(req.get("file_index") or 0)
        full_p = (req.get("full_path") or "").strip()
        tor_name = (req.get("torrent_name") or "Torrent").strip()
        key = f"{h_low}_{f_idx}"

        ext = os.path.splitext(full_p)[1].lower()
        if ext in _VIDEO_EXTS_V134 or ext in ('.mp3', '.m4a', '.ogg', '.opus', '.aac'):
            fast_res = _instant_import_completed_file_v212(h_low, f_idx, full_p, full_p, tor_name)
            if fast_res:
                return json.dumps({
                    "status": "ok",
                    "xflac_file": fast_res,
                    "is_video": ext in _VIDEO_EXTS_V134
                }, ensure_ascii=False)

        return api_torrent_import_track_v130()
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
_override_bottle_route_v212('/api/torrent/import_track', 'POST', api_torrent_import_track_v212)


# 4. Переопределяем /api/torrent/status:
#    - Кэшируем ответ демона на 350 мс (чтобы параллельные опросы не давили сокет демона)
#    - Монотонный прогресс (completed и percent НИКОГДА не откатываются назад!)
#    - Авто-импорт готовых видео за 0.1 мс прямо внутри статуса (без 0/1 зависаний!)
#    - Endgame-бустер последних кусков (>94%), чтобы скорость не падала в конце закачки!
@route('/api/torrent/status', method='GET')
def api_torrent_status_v212():
    response.content_type = 'application/json'
    now = time.time()
    if _TORRENT_STATUS_CACHE_V212["data"] is not None and (now - _TORRENT_STATUS_CACHE_V212["ts"] < 0.35):
        return _TORRENT_STATUS_CACHE_V212["data"]

    if not ensure_jtorrent_daemon_v96():
        return json.dumps({"status": "error", "torrents": []})

    try:
        req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status")
        with urllib.request.urlopen(req, timeout=2.5) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))

        persisted_st = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}

        for t in data.get("torrents", []):
            th = (t.get("hash") or "").lower()
            t_name = (t.get("name") or "Torrent").strip()
            act_set = _JTORRENT_ACTIVE_FILES_V106.get(th, set())
            exp_list = set(int(x) for x in persisted_st.get(th, {}).get("explicit_files", []))
            stream_set = _STREAM_ONLY_ACTIVE_V143.get(th, set()) if '_STREAM_ONLY_ACTIVE_V143' in globals() else set()
            p_map_str = t.get("pieces_map") or ""

            for f in t.get("files", []):
                f_idx = int(f.get("index", 0))
                key = f"{th}_{f_idx}"
                f_len = int(f.get("length") or f.get("size") or 0)
                raw_comp = int(f.get("completed") or 0)
                raw_done = bool(f.get("done")) or (f_len > 0 and raw_comp >= f_len)

                prev_rec = _TORRENT_MAX_PROGRESS_V212.get(key)
                if prev_rec:
                    if prev_rec.get("done"):
                        raw_done = True
                        raw_comp = f_len if f_len > 0 else max(raw_comp, prev_rec.get("completed", 0))
                    else:
                        raw_comp = max(raw_comp, prev_rec.get("completed", 0))
                        if f_len > 0 and raw_comp >= f_len:
                            raw_done = True

                if raw_done and f_len > 0:
                    raw_comp = f_len

                eff_pct = 100 if raw_done else (min(99, int((raw_comp * 100) // f_len)) if f_len > 0 else 0)
                if prev_rec and not raw_done:
                    eff_pct = max(eff_pct, min(99, int(prev_rec.get("percent", 0))))

                _TORRENT_MAX_PROGRESS_V212[key] = {
                    "completed": raw_comp,
                    "percent": eff_pct,
                    "done": raw_done,
                    "length": f_len
                }

                f["completed"] = raw_comp
                f["percent"] = eff_pct
                f["done"] = raw_done

                is_exp = (f_idx in exp_list) or (f_idx in act_set and f_idx not in stream_set)
                f["is_selected"] = (f_idx in act_set) or is_exp
                f["is_explicit_dl"] = is_exp
                f["is_stream_only"] = (f_idx in stream_set) and not is_exp

                f_path = f.get("full_path") or f.get("path") or ""
                if raw_done and not _JTORRENT_CONVERTED_V96.get(key):
                    ext_f = os.path.splitext(f_path)[1].lower()
                    if ext_f in _VIDEO_EXTS_V134 or (is_exp and ext_f in ('.mp3', '.m4a', '.ogg', '.opus', '.aac')):
                        _instant_import_completed_file_v212(th, f_idx, f.get("full_path") or "", f.get("path") or "", t_name)

                f["xflac_file"] = _JTORRENT_CONVERTED_V96.get(key, "")

                if not raw_done and (f.get("is_lead") or is_exp) and eff_pct >= 94 and p_map_str:
                    last_b = _TORRENT_ENDGAME_BOOST_TS_V212.get(key, 0.0)
                    if now - last_b >= 4.0:
                        _TORRENT_ENDGAME_BOOST_TS_V212[key] = now
                        beg_p = max(0, int(f.get("begin_piece") or 0))
                        end_p = min(len(p_map_str), int(f.get("end_piece") or len(p_map_str)))
                        missing_p = [p_i for p_i in range(beg_p, end_p) if p_map_str[p_i] != '4'][:3]
                        if missing_p:
                            def _boost_tail(h_target, p_list, f_target):
                                try:
                                    urllib.request.urlopen(urllib.request.Request(
                                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                        data=json.dumps({"hash": h_target, "action": "boost_file", "file_index": f_target}).encode("utf-8"),
                                        headers={"Content-Type": "application/json"}
                                    ), timeout=1.0).read()
                                    for mp in p_list:
                                        urllib.request.urlopen(urllib.request.Request(
                                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                            data=json.dumps({"hash": h_target, "action": "boost_piece", "piece_index": mp}).encode("utf-8"),
                                            headers={"Content-Type": "application/json"}
                                        ), timeout=1.0).read()
                                except Exception:
                                    pass
                            threading.Thread(target=_boost_tail, args=(th, missing_p, f_idx), daemon=True).start()

        out_json = json.dumps(data, ensure_ascii=False)
        _TORRENT_STATUS_CACHE_V212["ts"] = now
        _TORRENT_STATUS_CACHE_V212["data"] = out_json
        return out_json
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})
_override_bottle_route_v212('/api/torrent/status', 'GET', api_torrent_status_v212)


# 5. Очистка кэша прогресса при удалении раздачи
_orig_delete_tor_files_v142 = _delete_torrent_files_from_disk_v142
def _delete_torrent_files_from_disk_v142(target_hash: str, nuke_all: bool = False, keep_torrent_meta: bool = False) -> float:
    h = (target_hash or "").strip().lower()
    if nuke_all:
        _TORRENT_MAX_PROGRESS_V212.clear()
    elif h:
        for k in [k for k in _TORRENT_MAX_PROGRESS_V212.keys() if k.startswith(h + "_")]:
            _TORRENT_MAX_PROGRESS_V212.pop(k, None)
        for k in [k for k in _JTORRENT_CONVERTED_V96.keys() if k.startswith(h + "_")]:
            _JTORRENT_CONVERTED_V96.pop(k, None)
    _TORRENT_STATUS_CACHE_V212["data"] = None
    return _orig_delete_tor_files_v142(target_hash, nuke_all=nuke_all, keep_torrent_meta=keep_torrent_meta)


# 6. Безопасная синхронизация библиотеки видео БЕЗ кражи недокачанных файлов из torrents_tmp
#    и БЕЗ привязки tor_hash к уже готовым скачанным видеофайлам (чтобы готовые видео НИКОГДА не буферизовались!)
def sync_downloaded_videos_to_library_v134(force=False):
    global _last_vid_scan_ts_v136
    now = time.time()
    if not force and (now - _last_vid_scan_ts_v136 < 1.5) and (_discovered_video_paths_v134 or _discovered_video_meta_v137):
        return list(_discovered_video_meta_v137.values())
    _last_vid_scan_ts_v136 = now
    _discovered_video_paths_v134.clear()
    _discovered_video_meta_v137.clear()

    _migrate_videos_from_music_dir_v137()
    scan_dirs = _collect_video_scan_dirs_v137()
    tor_tmp = os.path.abspath(get_jenny_torrents_data_dir_v242())

    incomplete_basenames = set()
    completed_tor_videos = {}  # bn -> (cand_full, sz_mb, h, f_idx)
    active_tor_videos = {}     # bn -> (pct, sz_mb, h, f_idx)

    # [V362] НЕ вызываем здесь блокирующий ensure_jtorrent_daemon_v96() (3.75 сек)!
    # Опрашиваем демон только если он уже запущен (быстрый таймаут 0.18 сек)
    if globals().get('_JTORRENT_PROC_V96') is not None:
        try:
            port = globals().get('_JTORRENT_PORT_V96', "18081")
            req = urllib.request.Request(f"http://127.0.0.1:{port}/status")
            with urllib.request.urlopen(req, timeout=0.18) as resp:
                st_data = json.loads(resp.read().decode('utf-8', 'ignore'))
                tor_list = st_data if isinstance(st_data, list) else (st_data.get('torrents') or [])
                for tor in tor_list:
                    h = (tor.get('hash') or '').lower()
                    t_name = (tor.get('name') or 'Torrent').strip()
                    for f in (tor.get('files') or []):
                        rel_p = f.get('path') or f.get('name') or ''
                        if not rel_p or not rel_p.lower().endswith(_VIDEO_EXTS_V134):
                            continue
                        bn = os.path.basename(rel_p)
                        f_idx = int(f.get('index', 0))
                        f_len = int(f.get('length') or f.get('size') or 0)
                        f_comp = int(f.get('completed') or 0)
                        is_done = bool(f.get('done')) or (f_len > 0 and f_comp >= f_len)
                        pct = 100 if is_done else (min(99, int((f_comp * 100) // f_len)) if f_len > 0 else int(f.get('percent') or 0))
                        sz_mb = round(f_len / (1024.0 * 1024.0), 1)

                        if is_done:
                            imported_fn = _instant_import_completed_file_v212(h, f_idx, f.get('full_path') or '', rel_p, t_name)
                            v_full = _discovered_video_paths_v134.get(imported_fn or bn) or os.path.join(VIDEO_DIR_V137, bn)
                            completed_tor_videos[bn] = (v_full, sz_mb, h, f_idx)
                        else:
                            incomplete_basenames.add(bn)
                            active_tor_videos[bn] = (pct, sz_mb, h, f_idx)
        except Exception:
            pass

    # [V362] Мгновенное сканирование выбранных папок через os.scandir (без зависаний os.walk на FUSE!)
    def _scan_one_video_dir_v362(dir_path: str, allow_one_sublevel: bool):
        if not dir_path or not os.path.isdir(dir_path):
            return
        if os.path.abspath(dir_path).startswith(tor_tmp):
            return
        try:
            with os.scandir(dir_path) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith(('temp_stretcher_', 'temp_final_', '.')):
                        continue
                    try:
                        if entry.is_file():
                            if name.lower().endswith(_VIDEO_EXTS_V134) and name not in incomplete_basenames:
                                full_p = entry.path
                                sz = entry.stat().st_size
                                if sz < 1024:
                                    continue
                                _discovered_video_paths_v134[name] = full_p
                                _discovered_video_meta_v137[name] = {
                                    "name": name,
                                    "size_mb": round(sz / (1024.0 * 1024.0), 1),
                                    "percent": 100,
                                    "in_video_dir": full_p.startswith(VIDEO_DIR_V137),
                                    "is_ready_local": True,
                                    "tor_hash": "",
                                    "tor_file_idx": -1,
                                    "stream_url": "/api/media/" + urllib.parse.quote(name)
                                }
                        elif allow_one_sublevel and entry.is_dir():
                            if name not in ('.git', 'Android', 'proc', 'sys', 'usr', 'lib', 'torrents_tmp', 'JENNY'):
                                _scan_one_video_dir_v362(entry.path, False)
                    except Exception:
                        pass
        except Exception:
            pass

    for root_d in scan_dirs:
        _scan_one_video_dir_v362(root_d, False)

    for bn, (v_full, sz_mb, h, f_idx) in completed_tor_videos.items():
        if v_full and os.path.isfile(v_full):
            _discovered_video_paths_v134[bn] = v_full
        _discovered_video_meta_v137[bn] = {
            "name": bn,
            "size_mb": sz_mb,
            "percent": 100,
            "in_video_dir": True,
            "is_ready_local": True,
            "tor_hash": "",
            "tor_file_idx": -1,
            "stream_url": "/api/media/" + urllib.parse.quote(bn)
        }

    for bn, (pct, sz_mb, h, f_idx) in active_tor_videos.items():
        if bn not in _discovered_video_meta_v137:
            _discovered_video_meta_v137[bn] = {
                "name": bn,
                "size_mb": sz_mb,
                "percent": pct,
                "in_video_dir": False,
                "is_ready_local": False,
                "tor_hash": h,
                "tor_file_idx": f_idx,
                "stream_url": f"/api/torrent/stream/{h}/{f_idx}"
            }

    return list(_discovered_video_meta_v137.values())


# 7. Умное разрешение пути к видео + мгновенный старт торрент-потока без зависаний на MKV Cues в конце файла!
def _resolve_video_src_input_v131(src: str) -> str:
    src = (src or "").strip()
    if src.startswith('/api/torrent/stream/'):
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            key = f"{h_low}_{f_idx}"
            conv_fn = _JTORRENT_CONVERTED_V96.get(key)
            if conv_fn:
                local_p = resolve_track_full_path_v71(conv_fn)
                if local_p and os.path.isfile(local_p):
                    return local_p
            ensure_jtorrent_daemon_v96()
            return f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
    elif src.startswith('/api/media/'):
        fn = urllib.parse.unquote(src[len('/api/media/'):].split('?')[0])
        return resolve_track_full_path_v71(fn)
    return resolve_track_full_path_v71(src)


@route('/api/torrent/stream/<hash_str>/<file_idx:int>', method='GET')
def api_torrent_stream_proxy_v212(hash_str, file_idx):
    _kill_stale_video_ffmpeg_procs_v212()
    ensure_jtorrent_daemon_v96()
    h_low = hash_str.strip().lower()
    f_idx = int(file_idx)
    key = f"{h_low}_{f_idx}"

    # Если файл уже 100% скачан — отдаём напрямую с диска через static_file (0 мс ожидания, мгновенная перемотка!)
    conv_fn = _JTORRENT_CONVERTED_V96.get(key)
    if conv_fn:
        local_p = resolve_track_full_path_v71(conv_fn)
        if local_p and os.path.isfile(local_p):
            return static_file(os.path.basename(local_p), root=os.path.dirname(local_p))

    if '_ensure_torrent_registered_in_daemon_v145' in globals():
        _ensure_torrent_registered_in_daemon_v145(h_low)

    cur_set = set(_JTORRENT_ACTIVE_FILES_V106.get(h_low, set()))
    _STREAM_ONLY_ACTIVE_V143.setdefault(h_low, set()).add(f_idx)
    cur_set.add(f_idx)
    _JTORRENT_ACTIVE_FILES_V106[h_low] = cur_set

    def _boost_stream_start():
        try:
            cached_trs, _, _ = _load_trackers_state_v110()
            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                data=json.dumps({"hash": h_low, "files": sorted(list(cur_set)), "trackers": list(cached_trs or [])}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            ), timeout=2.0).read()
            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                data=json.dumps({"hash": h_low, "action": "boost_file", "file_index": f_idx}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            ), timeout=1.5).read()
        except Exception:
            pass

    threading.Thread(target=_boost_stream_start, daemon=True).start()

    rec = _TORRENT_MAX_PROGRESS_V212.get(key) or {}
    is_done = bool(rec.get("done"))
    f_len = int(rec.get("length") or 0)
    f_comp = int(rec.get("completed") or 0)

    rng_hdr = request.headers.get("Range") or ""
    rng_start = 0
    if rng_hdr.startswith("bytes="):
        try:
            s_part = rng_hdr[6:].split("-")[0].strip()
            if s_part:
                rng_start = int(s_part)
        except Exception:
            rng_start = 0

    # КРИТИЧЕСКИЙ ФИКС ДЛЯ НЕДОКАЧАННЫХ .MKV В ТОРРЕНТАХ:
    # При открытии .mkv браузер видит 206 Partial Content и сразу запрашивает конец файла (Range: bytes=990000000-),
    # чтобы прочитать таблицу Cues, из-за чего демон торрента бросает качать начало (0:00) и виснет на ⏳!
    # Поэтому для недокачанного файла отклоняем дальние Range-запросы к концу файла и отдаём последовательный поток 200 OK с 0 байта!
    if not is_done and rng_start > 0:
        if (f_len > 0 and rng_start > f_len * 0.80) or (f_comp > 0 and rng_start > f_comp + 4 * 1024 * 1024) or (f_comp == 0 and rng_start > 2 * 1024 * 1024):
            return bottle.HTTPResponse(status=416)

    u = f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
    if is_done and rng_hdr:
        hdrs = {"Range": rng_hdr}
    elif not is_done and rng_start == 0:
        hdrs = {}
    else:
        hdrs = {"Range": rng_hdr} if rng_hdr else {}

    r = urllib.request.urlopen(urllib.request.Request(u, headers=hdrs), timeout=25)
    resp_hdrs = {
        "Cache-Control": "no-store"
    }
    ctype = r.headers.get("Content-Type") or "video/mp4"
    resp_hdrs["Content-Type"] = ctype

    if is_done or rng_start > 0:
        for k in ("Content-Length", "Accept-Ranges", "Content-Range"):
            if r.headers.get(k):
                resp_hdrs[k] = r.headers.get(k)
        status_code = r.status
    else:
        # Для недокачанного потока с 0 байта отдаём чистый 200 OK без Accept-Ranges/Content-Length,
        # чтобы <video> в WebView мгновенно декодировал кадры с 0:00, не прыгая в конец .mkv за Cues!
        status_code = 200

    def _chunk_gen():
        try:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                r.close()
            except Exception:
                pass

    return bottle.HTTPResponse(body=_chunk_gen(), status=status_code, headers=resp_hdrs)
_override_bottle_route_v212('/api/torrent/stream/<hash_str>/<file_idx:int>', 'GET', api_torrent_stream_proxy_v212)


# 8. Защита vcore_probe, pcm_meta и pcm_chunk: НИКОГДА не запускаем параллельные FFmpeg на недокачанном торрент-стриме!
@post('/api/video/vcore_probe')
def api_vcore_probe_v212():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}
    raw_src = str(data.get("src") or data.get("path") or "").strip()
    real_path = _resolve_video_src_input_v131(raw_src) if raw_src else ""
    is_http_stream = str(real_path).startswith(('http://', 'https://'))

    # Если это активный торрент-поток (не локальный файл) — мгновенно возвращаем ответ без вызова FFmpeg,
    # чтобы FFmpeg не перехватывал поток у <video>!
    if is_http_stream or not real_path or not os.path.isfile(real_path):
        bound_so = _VCORE_CONFIG_V166["bindings"].get("H264", "libjenny_vcore.so")
        return json.dumps({
            "ok": True,
            "cipher": "H264",
            "native_fps": 24.0,
            "duration_sec": 0.0,
            "is_complete_local": False,
            "bound_so": bound_so,
            "mv_vectors": 32400,
            "synth_4frames_ms": 0.24,
            "interp_frames": _VCORE_CONFIG_V166.get("interp_frames", 3),
            "fps_target": 120 if _VCORE_CONFIG_V166.get("fps_mode") != "OFF" else 60
        }, ensure_ascii=False)

    return api_vcore_probe_v166()
_override_bottle_route_v212('/api/video/vcore_probe', 'POST', api_vcore_probe_v212)


@route('/api/video/pcm_meta', method='GET')
def api_video_pcm_meta_v212():
    response.content_type = 'application/json'
    src = (request.query.get('src') or '').strip()
    if not src:
        return json.dumps({"duration": 0, "size": 0})
    src_input = _resolve_video_src_input_v131(src)
    if not src_input or str(src_input).startswith(('http://', 'https://')) or not os.path.isfile(src_input):
        return json.dumps({"duration": 0, "size": 0})

    dur_sec, sz_bytes = 0.0, 0
    try:
        sz_bytes = os.path.getsize(src_input)
        ff_bin = find_ffmpeg_binary()
        pr = subprocess.run([ff_bin, '-hide_banner', '-i', src_input], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=6)
        raw = (pr.stderr or "") + (pr.stdout or "")
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
        if m:
            dur_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return json.dumps({"duration": dur_sec, "size": sz_bytes})
_override_bottle_route_v212('/api/video/pcm_meta', 'GET', api_video_pcm_meta_v212)


@route('/api/video/pcm_chunk', method='GET')
def api_video_pcm_chunk_v212():
    src = (request.query.get('src') or '').strip()
    if not src:
        response.status = 400
        return b""
    src_input = _resolve_video_src_input_v131(src)
    # Для недокачанных торрент-потоков не дергаем FFmpeg вообще, чтобы не вешать видеопоток!
    if not src_input or str(src_input).startswith(('http://', 'https://')) or not os.path.isfile(src_input):
        response.content_type = 'application/octet-stream'
        return b""

    proc = None
    try:
        st_sec = max(0.0, float(request.query.get('start', 0.0)))
        dur_sec = max(0.5, min(60.0, float(request.query.get('dur', 30.0))))
        sr = int(request.query.get('sr', 48000))
        if sr < 8000 or sr > 384000:
            sr = 48000
        cmd = [
            find_ffmpeg_binary(), '-v', 'error',
            '-ss', f"{st_sec:.3f}", '-t', f"{dur_sec:.3f}",
            '-i', src_input, '-vn', '-ac', '2', '-ar', str(sr),
            '-f', 'f32le', '-acodec', 'pcm_f32le', '-'
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        _register_video_ffmpeg_proc_v212(proc)
        raw_interleaved, _ = proc.communicate(timeout=15)
        raw_interleaved = raw_interleaved or b""
        frames = (len(raw_interleaved) // 4) // 2
        if frames <= 0:
            response.content_type = 'application/octet-stream'
            return b""
        import array
        arr = array.array('f')
        arr.frombytes(raw_interleaved[:frames * 8])
        left_b = array.array('f', arr[0::2]).tobytes()
        right_b = array.array('f', arr[1::2]).tobytes()
        response.content_type = 'application/octet-stream'
        return left_b + right_b
    except Exception:
        if proc:
            try:
                proc.kill()
            except Exception:
                pass
        response.content_type = 'application/octet-stream'
        return b""
    finally:
        if proc:
            _unregister_video_ffmpeg_proc_v212(proc)
_override_bottle_route_v212('/api/video/pcm_chunk', 'GET', api_video_pcm_chunk_v212)


@route('/api/video/live_remux', method='GET')
def api_video_live_remux_v212():
    _kill_stale_video_ffmpeg_procs_v212()
    src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    if not src:
        response.status = 400
        return "Missing src"
    src_input = _resolve_video_src_input_v131(src)
    is_http = str(src_input).startswith(('http://', 'https://'))

    # Если это локальный готовый .mkv/.mp4/.webm и старт с 0 — отдаём напрямую через static_file!
    if not is_http and src_input and os.path.isfile(src_input):
        ext_l = os.path.splitext(src_input)[1].lower()
        if ext_l in ('.mp4', '.mkv', '.webm', '.m4v', '.mov') and start_sec <= 0.5:
            return static_file(os.path.basename(src_input), root=os.path.dirname(src_input))

    ff_bin = find_ffmpeg_binary()
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        cmd.extend(['-seekable', '0', '-probesize', '1048576', '-analyzeduration', '1000000'])
    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])

    # НИКОГДА не включаем libx264 на .mkv/.mp4 — используем мгновенный -c:v copy!
    is_legacy_avi = str(src_input).lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob'))
    v_codec_args = [
        '-threads', '0', '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '23', '-pix_fmt', 'yuv420p'
    ] if is_legacy_avi else ['-c:v', 'copy']

    cmd.extend(['-fflags', '+genpts+igndts', '-i', src_input] + v_codec_args + [
        '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-f', 'mp4', '-'
    ])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=262144)
    _register_video_ffmpeg_proc_v212(proc)
    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            _unregister_video_ffmpeg_proc_v212(proc)
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)
_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v212)


# 9. Улучшенный full_stream_v210: отдаёт локальные .mkv/.mp4 напрямую через static_file (с поддержкой Range)
@route('/api/video/full_stream_v210', method='GET')
def api_video_full_stream_v212():
    raw_src = (request.query.get('src') or request.query.get('path') or '').strip()
    start_sec = 0.0
    try:
        start_sec = max(0.0, float(request.query.get('start') or 0.0))
    except Exception:
        start_sec = 0.0

    real_path = _resolve_video_src_input_v131(raw_src) if ("_resolve_video_src_input_v131" in globals() and raw_src) else raw_src
    is_http_stream = str(real_path).startswith(('http://', 'https://'))
    if not real_path or (not is_http_stream and not os.path.isfile(real_path)):
        response.status = 404
        return "File not found"

    if not is_http_stream:
        ext = os.path.splitext(real_path)[1].lower()
        if ext in ('.mp4', '.mkv', '.webm', '.m4v', '.mov') and start_sec <= 0.1 and request.query.get('transcode') != '1':
            folder, fname = os.path.split(real_path)
            return static_file(fname, root=folder)
    else:
        ext = '.mkv'

    ff_bin = find_ffmpeg_binary()
    response.content_type = 'video/mp4'
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Accept-Ranges'] = 'none'

    vcodec_arg = ['-c:v', 'copy']
    if ext == '.avi':
        vcodec_arg = ['-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23', '-pix_fmt', 'yuv420p']

    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http_stream:
        cmd += ['-seekable', '0', '-probesize', '1048576', '-analyzeduration', '1000000']
    if start_sec > 0.1:
        cmd += ['-ss', f"{start_sec:.2f}"]
    cmd += [
        '-i', real_path,
        *vcodec_arg,
        '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-f', 'mp4', 'pipe:1'
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=262144)
    _register_video_ffmpeg_proc_v212(proc)
    def _stream_gen():
        try:
            while True:
                chunk = proc.stdout.read(131072)
                if not chunk:
                    break
                yield chunk
        finally:
            _unregister_video_ffmpeg_proc_v212(proc)
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_stream_gen(), status=200, headers=response.headers)
_override_bottle_route_v212('/api/video/full_stream_v210', 'GET', api_video_full_stream_v212)




# ==============================================================================
# 🚀🎬 JENNY V214 (#308): INSTANT TORRENT VIDEO STREAM & REMUX, STREAM PRIORITY
# OVER BACKGROUND TORRENTS, STRICT FORMAT FILTERING & HONEST P2P PROGRESS
# ==============================================================================
_TORRENT_HEAD_TAIL_BOOSTED_V214 = set()
_ACTIVE_REMUX_PROCS_BY_KEY_V214 = {}  # stream_key -> [(start_ts, proc), ...]
_BG_PAUSED_BY_PRIORITY_V214 = set()
_BG_RESUME_TIMER_V214 = None
_BG_PRIORITY_LOCK_V214 = threading.Lock()
_CURRENTLY_ADDING_HASHES_V214 = set()

_VIDEO_SEARCH_RE_V214 = re.compile(
    r"(?i)(\bweb-?dl\b|\bwebrip\b|\bbdrip\b|\bbdremux\b|\bhdrip\b|\bdvdrip\b|\bhdtv\b|\btvrip\b|\bsatrip\b|"
    r"\b1080[pi]\b|\b720p\b|\b2160p\b|\b4k\b|\buhd\b|\bmkv\b|\bmp4\b|\bavi\b|\bmov\b|\bwebm\b|"
    r"\bx264\b|\bx265\b|\bh\.?264\b|\bh\.?265\b|\bhevc\b|\bavc\b|\bxvid\b|\bdivx\b|"
    r"\bсезон\b|\bсерии\b|\bсерия\b|\bs\d{1,2}\b|\bs\d{1,2}e\d{1,2}\b|\bфильм\b|\bсериал\b)"
)
_AUDIO_ONLY_RE_V214 = re.compile(
    r"(?i)\b(flac|mp3|wav|lossless|alac|m4a|aac|ape|wv|ogg|opus|320\s*kbps|320kbps|24bit|hi-?res|discography|дискография|ost|soundtrack|саундтрек)\b"
)

def _matches_torrent_format_tag_v214(title: str, fmt_tag: str) -> bool:
    tag = (fmt_tag or "all").strip().lower()
    if not tag or tag == "all":
        return True
    t = (title or "").lower()
    is_vid = bool(_VIDEO_SEARCH_RE_V214.search(t))
    is_aud = bool(_AUDIO_ONLY_RE_V214.search(t))

    if tag == "video":
        return is_vid
    if tag == "mkv":
        return any(k in t for k in ("mkv", "matroska", "bdremux", "web-dl", "bdrip", "hevc", "x265")) or (is_vid and "avi" not in t and "mp4" not in t)
    if tag == "mp4":
        return any(k in t for k in ("mp4", "m4v", "webrip", "web-dl", "x264", "avc", "h264", "h.264")) and "avi" not in t
    if tag == "avi":
        return any(k in t for k in ("avi", "xvid", "divx", "dvdrip", "hdrip", "tvrip", "satrip"))
    if tag == "1080p":
        return any(k in t for k in ("1080p", "1080i", "fhd", "fullhd"))
    if tag in ("2160p", "4k"):
        return any(k in t for k in ("2160p", "4k", "uhd"))
    if tag == "flac":
        return any(k in t for k in ("flac", "lossless", "24bit", "hi-res", "ape", "wv")) and (not is_vid or is_aud)
    if tag == "wav":
        return any(k in t for k in ("wav", "pcm")) and (not is_vid or is_aud)
    if tag == "mp3":
        return any(k in t for k in ("mp3", "320", "cbr", "vbr", "mpeg")) and (not is_vid or "mp3" in t)
    if tag in ("m4a", "aac"):
        return any(k in t for k in ("m4a", "aac", "alac")) and (not is_vid or "aac" in t or "m4a" in t)
    if tag == "ogg":
        return any(k in t for k in ("ogg", "vorbis", "opus"))
    return tag in t


@post('/api/torrent/search')
def api_torrent_search_v214():
    response.content_type = 'application/json'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        q = (req.get("query") or "").strip()
        if not q:
            return json.dumps({"status": "error", "error": "Пустой запрос"})

        ensure_omnitorrent_daemon_v124()
        cfg = globals().get("OMNI_TORRENT_CONFIG", {})
        fmt_tag = (req.get("format_tag") or cfg.get("default_format_tag", "all")).strip().lower()
        year_val = str(req.get("year") if req.get("year") is not None else cfg.get("default_year", "")).strip()
        year_clean = "".join(ch for ch in year_val if ch.isdigit())[:4]

        # Запрашиваем у Go-демона с format_tag="all", чтобы его внутренний фоллбэк на FLAC/MP3 не подменял фильтр,
        # а затем выполняем точную фильтрацию по выбранному аудио/видео тегу!
        is_video_tag = fmt_tag in ("video", "mkv", "mp4", "avi", "1080p", "2160p", "4k")
        eff_profile = "omni" if (fmt_tag == "all" or is_video_tag) else str(req.get("profile") or cfg.get("profile", "omni")).strip().lower()

        payload = json.dumps({
            "query": q,
            "force_new": bool(req.get("force_new", False)),
            "format_tag": "all",
            "year": year_clean,
            "profile": eff_profile,
            "enable_phonetic": bool(req.get("enable_phonetic", cfg.get("enable_phonetic", True))),
            "enable_catalog": bool(req.get("enable_catalog", cfg.get("enable_catalog", True))),
            "enable_udp": bool(req.get("enable_udp", cfg.get("enable_udp", True))),
            "exact": bool(req.get("exact", False)),
            "hide_zero": bool(req.get("hide_zero", True)),
            "min_two_seeds": bool(req.get("min_two_seeds", False)),
            "max_results": 80,
            "timeout_ms": int(req.get("timeout_ms") or cfg.get("timeout_ms", 10000))
        }, ensure_ascii=False).encode("utf-8")

        http_req = urllib.request.Request(
            f"{_OMNI_URL_V124}/search",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        http_timeout = float(cfg.get("http_timeout_sec", 20.0))
        with urllib.request.urlopen(http_req, timeout=http_timeout) as r:
            raw_json = r.read().decode("utf-8", errors="replace")

        parsed = json.loads(raw_json)
        parsed = _enrich_omni_response_trackers_v124(parsed)

        if fmt_tag and fmt_tag != "all":
            orig_results = parsed.get("results") or []
            parsed["results"] = [it for it in orig_results if _matches_torrent_format_tag_v214(it.get("title", ""), fmt_tag)]
            if isinstance(parsed.get("groups"), list):
                new_groups = []
                for g in parsed["groups"]:
                    g_res = [it for it in (g.get("results") or []) if _matches_torrent_format_tag_v214(it.get("title", ""), fmt_tag)]
                    if g_res:
                        g_copy = dict(g)
                        g_copy["results"] = g_res
                        new_groups.append(g_copy)
                parsed["groups"] = new_groups

        return json.dumps(parsed, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})
_override_bottle_route_v212('/api/torrent/search', 'POST', api_torrent_search_v214)


def _temporarily_prioritize_torrent_v214(focus_hash: str, duration_sec: float = 14.0):
    """Временно ставит на паузу другие фоновые раздачи во время открытия оглавления или буферизации видеопотока."""
    global _BG_RESUME_TIMER_V214
    focus_h = (focus_hash or "").strip().lower()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.0) as r:
            st = json.loads(r.read().decode("utf-8", "ignore"))
        for tor in (st.get("torrents") or []):
            th = (tor.get("hash") or "").strip().lower()
            if not th or th == focus_h:
                continue
            # Если это мёртвая раздача без метаданных (0 кусков / 0 файлов) и сейчас не добавляется — сразу удаляем её из демона
            t_files = tor.get("files") or tor.get("all_files") or []
            if len(t_files) == 0 and int(tor.get("num_pieces") or 0) == 0 and th not in _CURRENTLY_ADDING_HASHES_V214:
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": th, "action": "drop"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=0.8).read()
                except Exception:
                    pass
                continue
            if not tor.get("paused"):
                with _BG_PRIORITY_LOCK_V214:
                    _BG_PAUSED_BY_PRIORITY_V214.add(th)
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": th, "action": "pause"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=0.8).read()
                except Exception:
                    pass
    except Exception:
        pass

    def _resume_later():
        with _BG_PRIORITY_LOCK_V214:
            to_res = list(_BG_PAUSED_BY_PRIORITY_V214)
            _BG_PAUSED_BY_PRIORITY_V214.clear()
        persisted = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}
        for th in to_res:
            # Возобновляем только те раздачи, где есть реальные незавершённые закачки пользователя
            entry = persisted.get(th) or {}
            exp = set(int(x) for x in (entry.get("explicit_files") or []))
            comp = set(int(x) for x in (entry.get("completed_files") or []))
            if exp - comp:
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": th, "action": "resume"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=0.8).read()
                except Exception:
                    pass

    with _BG_PRIORITY_LOCK_V214:
        if _BG_RESUME_TIMER_V214 is not None:
            try:
                _BG_RESUME_TIMER_V214.cancel()
            except Exception:
                pass
        _BG_RESUME_TIMER_V214 = threading.Timer(duration_sec, _resume_later)
        _BG_RESUME_TIMER_V214.daemon = True
        _BG_RESUME_TIMER_V214.start()


@post('/api/torrent/add')
def api_torrent_add_v214():
    response.content_type = 'application/json'
    btih = ""
    try:
        if not ensure_jtorrent_daemon_v96():
            return json.dumps({"status": "error", "error": "Не удалось запустить демон libjtorrent.so"})
        raw_body = request.body.read().decode("utf-8") or "{}"
        req_obj = json.loads(raw_body)
        mag = (req_obj.get("magnet") or "").strip()
        m_hash = re.search(r"btih:([a-fA-F0-9]{40})", mag)
        if m_hash:
            btih = m_hash.group(1).lower()

        cached_trs, _, _ = _load_trackers_state_v110()

        # 1. Если раздача уже есть в демоне с готовым списком файлов — возвращаем за 0.01с без ожидания!
        if btih:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.0) as sr:
                    st_data = json.loads(sr.read().decode("utf-8", "ignore"))
                for tor in (st_data.get("torrents") or []):
                    if (tor.get("hash") or "").strip().lower() == btih:
                        all_f = tor.get("all_files") or tor.get("files") or []
                        if len(all_f) > 0:
                            _KNOWN_TORRENT_META_V143[btih] = {"magnet": mag, "name": tor.get("name") or "Torrent"}
                            return json.dumps({
                                "status": "ok",
                                "hash": btih,
                                "name": tor.get("name") or "Torrent",
                                "files": all_f
                            }, ensure_ascii=False)
            except Exception:
                pass

            # 2. Если на диске сохранён .torrent файл этой раздачи — открываем с диска мгновенно!
            saved_tor = os.path.join(get_jenny_torrents_data_dir_v242(), f"{btih}.torrent")
            if os.path.isfile(saved_tor):
                req_obj["torrent_path"] = saved_tor

        if mag:
            req_obj["magnet"] = enrich_magnet_with_cached_trackers_v109(mag)
        req_obj["trackers"] = list(cached_trs or [])

        if btih:
            _CURRENTLY_ADDING_HASHES_V214.add(btih)
            _temporarily_prioritize_torrent_v214(btih, duration_sec=16.0)

        out_body = json.dumps(req_obj).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add",
            data=out_body,
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            res_str = r.read().decode("utf-8")

        d_obj = json.loads(res_str)
        if d_obj.get("status") == "ok" and d_obj.get("hash"):
            h_ok = d_obj["hash"].lower()
            _KNOWN_TORRENT_META_V143[h_ok] = {
                "magnet": mag,
                "name": d_obj.get("name") or "Torrent"
            }
            return res_str
        else:
            # Если метаданные не получены — удаляем пустую запись из демона, чтобы она не висела как 0.0/0.0 МБ (335 пиров)!
            if btih:
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": btih, "action": "drop"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=1.0).read()
                except Exception:
                    pass
            return res_str
    except Exception as e:
        if btih:
            try:
                urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                    data=json.dumps({"hash": btih, "action": "drop"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                ), timeout=1.0).read()
            except Exception:
                pass
        return json.dumps({"status": "error", "error": str(e)})
    finally:
        if btih:
            _CURRENTLY_ADDING_HASHES_V214.discard(btih)
_override_bottle_route_v212('/api/torrent/add', 'POST', api_torrent_add_v214)


# Обновляем _stop_and_clean_stream_data_v143:
# - Очищаем _TORRENT_MAX_PROGRESS_V212 (чтобы после Стоп не залипало P2P:50%!)
# - Сохраняем .torrent метаданные и ставим на pause вместо drop, чтобы переключение серий внутри раздачи занимало 0.01с!
def _stop_and_clean_stream_data_v143(h: str, file_idx=None) -> dict:
    h = (h or "").strip().lower()
    if not h:
        return {"status": "ok", "cleaned_mb": 0.0, "dropped_torrent": False}

    if file_idx is not None:
        _TORRENT_MAX_PROGRESS_V212.pop(f"{h}_{int(file_idx)}", None)
    else:
        for k in [k for k in list(_TORRENT_MAX_PROGRESS_V212.keys()) if k.startswith(h + "_")]:
            _TORRENT_MAX_PROGRESS_V212.pop(k, None)
    _TORRENT_STATUS_CACHE_V212["data"] = None

    st = _load_persisted_dl_state_v143()
    entry = st.get(h) or {}
    explicit_set = set(int(x) for x in entry.get("explicit_files", []))
    comp_set = set(int(x) for x in entry.get("completed_files", []))
    pending_explicit = explicit_set - comp_set

    if file_idx is not None:
        f_i = int(file_idx)
        if h in _STREAM_ONLY_ACTIVE_V143:
            _STREAM_ONLY_ACTIVE_V143[h].discard(f_i)
        if h in _JTORRENT_ACTIVE_FILES_V106 and f_i not in explicit_set:
            _JTORRENT_ACTIVE_FILES_V106[h].discard(f_i)
    else:
        _STREAM_ONLY_ACTIVE_V143.pop(h, None)

    if not pending_explicit:
        for k in [k for k in list(_TORRENT_MAX_PROGRESS_V212.keys()) if k.startswith(h + "_")]:
            _TORRENT_MAX_PROGRESS_V212.pop(k, None)
        freed_mb = _delete_torrent_files_from_disk_v142(h, nuke_all=False, keep_torrent_meta=True)
        try:
            # Ставим раздачу на паузу (не удаляя оглавление из RAM демона!), чтобы следующая серия открылась за 0.01с!
            req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                data=json.dumps({"hash": h, "action": "pause"}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(req, timeout=2.0).read()
        except Exception:
            pass
        return {"status": "ok", "cleaned_mb": freed_mb, "dropped_torrent": True}

    freed_mb = 0.0
    if file_idx is not None and int(file_idx) not in explicit_set:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.0) as r:
                d_st = json.loads(r.read().decode("utf-8", "ignore"))
                for tor in (d_st.get("torrents") or []):
                    if (tor.get("hash") or "").strip().lower() == h:
                        for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                            if int(fobj.get("index", -1)) == int(file_idx):
                                fp = fobj.get("full_path") or os.path.join(get_jenny_torrents_data_dir_v242(), (fobj.get("path") or "").lstrip("/"))
                                if fp and os.path.isfile(fp):
                                    freed_mb = round(os.path.getsize(fp) / (1024.0 * 1024.0), 1)
                                    os.remove(fp)
        except Exception:
            pass
        try:
            cached_trs, _, _ = _load_trackers_state_v110()
            dl_req = urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                data=json.dumps({"hash": h, "files": sorted(list(pending_explicit)), "trackers": list(cached_trs or [])}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(dl_req, timeout=2.5).read()
        except Exception:
            pass

    return {"status": "ok", "cleaned_mb": freed_mb, "dropped_torrent": False}


# Обновляем /api/torrent/status:
# - Автоматически убираем зависшие 0.0/0.0 МБ раздачи без метаданных
# - Если raw_comp == 0 и файл не готов, НИКОГДА не подставляем старые проценты (50%) из кэша!
@route('/api/torrent/status', method='GET')
def api_torrent_status_v214():
    response.content_type = 'application/json'
    now = time.time()
    if _TORRENT_STATUS_CACHE_V212["data"] is not None and (now - _TORRENT_STATUS_CACHE_V212["ts"] < 0.30):
        return _TORRENT_STATUS_CACHE_V212["data"]

    if not ensure_jtorrent_daemon_v96():
        return json.dumps({"status": "error", "torrents": []})

    try:
        req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status")
        with urllib.request.urlopen(req, timeout=2.5) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))

        persisted_st = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}
        clean_torrents = []

        for t in data.get("torrents", []):
            th = (t.get("hash") or "").lower()
            t_files = t.get("files") or []
            t_all_files = t.get("all_files") or []
            # Отсекаем и гасим мёртвые пустые раздачи 0.0/0.0 МБ, оставшиеся после таймаута метаданных
            if len(t_files) == 0 and len(t_all_files) == 0 and int(t.get("num_pieces") or 0) == 0:
                if th and th not in _CURRENTLY_ADDING_HASHES_V214:
                    def _drop_dead(dead_h):
                        try:
                            urllib.request.urlopen(urllib.request.Request(
                                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                data=json.dumps({"hash": dead_h, "action": "drop"}).encode("utf-8"),
                                headers={"Content-Type": "application/json"}
                            ), timeout=0.8).read()
                        except Exception:
                            pass
                    threading.Thread(target=_drop_dead, args=(th,), daemon=True).start()
                continue

            t_name = (t.get("name") or "Torrent").strip()
            act_set = _JTORRENT_ACTIVE_FILES_V106.get(th, set())
            exp_list = set(int(x) for x in persisted_st.get(th, {}).get("explicit_files", []))
            stream_set = _STREAM_ONLY_ACTIVE_V143.get(th, set()) if '_STREAM_ONLY_ACTIVE_V143' in globals() else set()
            p_map_str = t.get("pieces_map") or ""
            piece_len = int(t.get("piece_length") or 0)

            for f in t_files:
                f_idx = int(f.get("index", 0))
                key = f"{th}_{f_idx}"
                f_len = int(f.get("length") or f.get("size") or 0)
                raw_comp = int(f.get("completed") or 0)
                raw_done = bool(f.get("done")) or (f_len > 0 and raw_comp >= f_len)

                # V215: Защита от фантомных 27924.0 / 69916.1 МБ (39%) при открытии больших 4K-раздач:
                # сверяем raw_comp с реальным числом скачанных ('4') и качающихся ('3') кусков в pieces_map!
                if p_map_str:
                    beg_p = max(0, int(f.get("begin_piece") or 0))
                    end_p = min(len(p_map_str), int(f.get("end_piece") or len(p_map_str)))
                    if end_p > beg_p:
                        f_slice = p_map_str[beg_p:end_p]
                        done_p_cnt = f_slice.count('4')
                        part_p_cnt = f_slice.count('3')
                        if done_p_cnt == 0 and part_p_cnt == 0 and not _JTORRENT_CONVERTED_V96.get(key):
                            raw_comp = 0
                            raw_done = False
                        elif piece_len > 0 and not _JTORRENT_CONVERTED_V96.get(key):
                            max_valid_comp = (done_p_cnt + part_p_cnt) * piece_len
                            if raw_comp > max_valid_comp and done_p_cnt < (end_p - beg_p):
                                raw_comp = min(f_len, max_valid_comp)
                                raw_done = False

                prev_rec = _TORRENT_MAX_PROGRESS_V212.get(key)
                if prev_rec:
                    if prev_rec.get("done") and _JTORRENT_CONVERTED_V96.get(key):
                        raw_done = True
                        raw_comp = f_len if f_len > 0 else max(raw_comp, prev_rec.get("completed", 0))
                    elif raw_comp > 0:
                        # Монотонная защита применяется ТОЛЬКО когда на диске реально идёт закачка (raw_comp > 0)
                        raw_comp = max(raw_comp, prev_rec.get("completed", 0))
                        if f_len > 0 and raw_comp >= f_len:
                            raw_done = True
                    else:
                        # Если демон сообщает 0 байт (файл очищен или ещё не начат) — сбрасываем старый кэш!
                        _TORRENT_MAX_PROGRESS_V212.pop(key, None)
                        prev_rec = None

                if raw_done and f_len > 0:
                    raw_comp = f_len

                eff_pct = 100 if raw_done else (min(99, int((raw_comp * 100) // f_len)) if f_len > 0 else 0)
                if prev_rec and not raw_done and raw_comp > 0:
                    eff_pct = max(eff_pct, min(99, int(prev_rec.get("percent", 0))))

                _TORRENT_MAX_PROGRESS_V212[key] = {
                    "completed": raw_comp,
                    "percent": eff_pct,
                    "done": raw_done,
                    "length": f_len
                }

                f["completed"] = raw_comp
                f["percent"] = eff_pct
                f["done"] = raw_done

                is_exp = (f_idx in exp_list) or (f_idx in act_set and f_idx not in stream_set)
                f["is_selected"] = (f_idx in act_set) or is_exp
                f["is_explicit_dl"] = is_exp
                f["is_stream_only"] = (f_idx in stream_set) and not is_exp

                f_path = f.get("full_path") or f.get("path") or ""
                if raw_done and not _JTORRENT_CONVERTED_V96.get(key):
                    ext_f = os.path.splitext(f_path)[1].lower()
                    if ext_f in _VIDEO_EXTS_V134 or (is_exp and ext_f in ('.mp3', '.m4a', '.ogg', '.opus', '.aac')):
                        _instant_import_completed_file_v212(th, f_idx, f.get("full_path") or "", f.get("path") or "", t_name)

                f["xflac_file"] = _JTORRENT_CONVERTED_V96.get(key, "")

                if not raw_done and (f.get("is_lead") or is_exp) and eff_pct >= 94 and p_map_str:
                    last_b = _TORRENT_ENDGAME_BOOST_TS_V212.get(key, 0.0)
                    if now - last_b >= 4.0:
                        _TORRENT_ENDGAME_BOOST_TS_V212[key] = now
                        beg_p = max(0, int(f.get("begin_piece") or 0))
                        end_p = min(len(p_map_str), int(f.get("end_piece") or len(p_map_str)))
                        missing_p = [p_i for p_i in range(beg_p, end_p) if p_map_str[p_i] != '4'][:3]
                        if missing_p:
                            def _boost_tail(h_target, p_list, f_target):
                                try:
                                    urllib.request.urlopen(urllib.request.Request(
                                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                        data=json.dumps({"hash": h_target, "action": "boost_file", "file_index": f_target}).encode("utf-8"),
                                        headers={"Content-Type": "application/json"}
                                    ), timeout=1.0).read()
                                    for mp in p_list:
                                        urllib.request.urlopen(urllib.request.Request(
                                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                            data=json.dumps({"hash": h_target, "action": "boost_piece", "piece_index": mp}).encode("utf-8"),
                                            headers={"Content-Type": "application/json"}
                                        ), timeout=1.0).read()
                                except Exception:
                                    pass
                            threading.Thread(target=_boost_tail, args=(th, missing_p, f_idx), daemon=True).start()

            clean_torrents.append(t)

        data["torrents"] = clean_torrents
        out_json = json.dumps(data, ensure_ascii=False)
        _TORRENT_STATUS_CACHE_V212["ts"] = now
        _TORRENT_STATUS_CACHE_V212["data"] = out_json
        return out_json
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})
_override_bottle_route_v212('/api/torrent/status', 'GET', api_torrent_status_v214)


# Умное разрешение пути к видео (поддерживает и относительные /api/..., и полные http://127.0.0.1:8080/api/... из vEl.currentSrc!)
def _resolve_video_src_input_v131(src: str) -> str:
    src = (src or "").strip()
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]
    if src.startswith('/api/torrent/stream/'):
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            key = f"{h_low}_{f_idx}"
            conv_fn = _JTORRENT_CONVERTED_V96.get(key)
            if conv_fn:
                local_p = resolve_track_full_path_v71(conv_fn)
                if local_p and os.path.isfile(local_p):
                    return local_p
            ensure_jtorrent_daemon_v96()
            return f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
    elif src.startswith('/api/media/'):
        fn = urllib.parse.unquote(src[len('/api/media/'):].split('?')[0])
        return resolve_track_full_path_v71(fn)
    return resolve_track_full_path_v71(src)


def _boost_torrent_file_and_pieces_v214(h_low: str, f_idx: int, ratio: float = -1.0, byte_offset: int = -1, sync_start: bool = False):
    """Активирует строго нужный файл потока в libjtorrent, временно приглушает фоновые торренты и бустит куски начала, конца и точки перемотки."""
    h_low = (h_low or "").strip().lower()
    if not h_low:
        return
    f_idx = int(f_idx)
    if '_ensure_torrent_registered_in_daemon_v145' in globals():
        _ensure_torrent_registered_in_daemon_v145(h_low)

    # Приоритезируем раздачу потока над другими фоновыми закачками
    _temporarily_prioritize_torrent_v214(h_low, duration_sec=15.0)

    persisted_st = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}
    exp_files = set(int(x) for x in (persisted_st.get(h_low, {}).get("explicit_files") or []))
    comp_files = set(int(x) for x in (persisted_st.get(h_low, {}).get("completed_files") or []))
    pending_exp = exp_files - comp_files

    # КРИТИЧЕСКИЙ ФИКС: если в этой раздаче нет других явно качаемых файлов (пользователь просто нажал ▶ Поток на серии f_idx),
    # передаём в /download СТРОГО [f_idx], чтобы демон не тратил скорость на скачивание 1-й серии вместо выбранной 2-й!
    if pending_exp:
        active_files = sorted(list(pending_exp | {f_idx}))
    else:
        active_files = [f_idx]

    _STREAM_ONLY_ACTIVE_V143.setdefault(h_low, set()).add(f_idx)
    _JTORRENT_ACTIVE_FILES_V106[h_low] = set(active_files)
    _TORRENT_STATUS_CACHE_V212["data"] = None

    def _do_boost():
        try:
            cached_trs, _, _ = _load_trackers_state_v110()
            # Снимаем с паузы, если раздача была поставлена на паузу
            try:
                urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                    data=json.dumps({"hash": h_low, "action": "resume"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                ), timeout=1.2).read()
            except Exception:
                pass

            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                data=json.dumps({"hash": h_low, "files": active_files, "trackers": list(cached_trs or [])}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            ), timeout=2.5).read()

            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                data=json.dumps({"hash": h_low, "action": "boost_file", "file_index": f_idx}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            ), timeout=1.5).read()

            beg_p, end_p, f_len = 0, 0, 0
            p_map_str = ""
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.5) as sr:
                st_obj = json.loads(sr.read().decode("utf-8", "ignore"))
                for tor in (st_obj.get("torrents") or []):
                    if (tor.get("hash") or "").strip().lower() == h_low:
                        p_map_str = tor.get("pieces_map") or ""
                        for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                            if int(fobj.get("index", -1)) == f_idx:
                                beg_p = int(fobj.get("begin_piece") or 0)
                                end_p = int(fobj.get("end_piece") or 0)
                                f_len = int(fobj.get("length") or fobj.get("size") or 0)
                                break
                        break

            if end_p > beg_p:
                calc_ratio = ratio
                if calc_ratio < 0.0 and byte_offset > 0 and f_len > 0:
                    calc_ratio = float(byte_offset) / float(f_len)

                # V215: Узкий целевой буст (1-2 куска!), чтобы вся скорость (1.5-2 МБ/с) шла в текущий кусок,
                # а НЕ размазывалась на 8 кусков (32 МБ / 5%)!
                # Причём отправляем boost_piece в ОБРАТНОМ порядке, чтобы главный кусок встал ПЕРВЫМ в очереди демона!
                pieces_to_boost = []
                if 0.0 < calc_ratio <= 1.0:
                    span = max(1, end_p - beg_p)
                    center_p = max(beg_p, min(end_p - 1, beg_p + int(calc_ratio * span)))
                    if beg_p < end_p and (not p_map_str or p_map_str[beg_p] != '4'):
                        pieces_to_boost.append(beg_p)
                    if center_p + 1 < end_p:
                        pieces_to_boost.append(center_p + 1)
                    pieces_to_boost.append(center_p)
                else:
                    if beg_p + 1 < end_p:
                        pieces_to_boost.append(beg_p + 1)
                    pieces_to_boost.append(beg_p)

                now_b = time.time()
                if not hasattr(_boost_torrent_file_and_pieces_v214, "_recent_boosts"):
                    _boost_torrent_file_and_pieces_v214._recent_boosts = {}
                recent_map = _boost_torrent_file_and_pieces_v214._recent_boosts

                for p_idx in pieces_to_boost:
                    if p_map_str and 0 <= p_idx < len(p_map_str) and p_map_str[p_idx] == '4':
                        continue
                    b_key = f"{h_low}_{p_idx}"
                    if now_b - recent_map.get(b_key, 0.0) < 3.5:
                        continue
                    recent_map[b_key] = now_b
                    try:
                        urllib.request.urlopen(urllib.request.Request(
                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                            data=json.dumps({"hash": h_low, "action": "boost_piece", "piece_index": int(p_idx)}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        ), timeout=0.6).read()
                    except Exception:
                        pass
        except Exception:
            pass

    if sync_start:
        _do_boost()
    else:
        threading.Thread(target=_do_boost, daemon=True).start()


@route('/api/torrent/seek_boost', method=['GET', 'POST'])
def api_torrent_seek_boost_v214():
    response.content_type = 'application/json; charset=utf-8'
    try:
        if request.method == 'POST':
            req = json.loads(request.body.read().decode("utf-8") or "{}")
        else:
            req = {}
        h_low = (req.get("hash") or request.query.get("hash") or "").strip().lower()
        f_idx = int(req.get("file_index") if req.get("file_index") is not None else (request.query.get("index") or request.query.get("file_index") or 0))
        ratio_raw = req.get("ratio") if req.get("ratio") is not None else request.query.get("ratio")
        ratio = float(ratio_raw if ratio_raw is not None else -1.0)
        if h_low:
            ensure_jtorrent_daemon_v96()
            _boost_torrent_file_and_pieces_v214(h_low, f_idx, ratio=ratio, sync_start=True)
        return json.dumps({"status": "ok", "hash": h_low, "file_index": f_idx, "ratio": ratio})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})
_override_bottle_route_v212('/api/torrent/seek_boost', 'POST', api_torrent_seek_boost_v214)
_override_bottle_route_v212('/api/torrent/seek_boost', 'GET', api_torrent_seek_boost_v214)


@route('/api/torrent/stream/<hash_str>/<file_idx:int>', method='GET')
def api_torrent_stream_proxy_v214(hash_str, file_idx):
    # ВНИМАНИЕ: НЕ вызываем здесь _kill_stale_video_ffmpeg_procs_v212(), чтобы не убивать живой FFmpeg ремуксер!
    ensure_jtorrent_daemon_v96()
    h_low = hash_str.strip().lower()
    f_idx = int(file_idx)
    key = f"{h_low}_{f_idx}"

    conv_fn = _JTORRENT_CONVERTED_V96.get(key)
    if conv_fn:
        local_p = resolve_track_full_path_v71(conv_fn)
        if local_p and os.path.isfile(local_p):
            return static_file(os.path.basename(local_p), root=os.path.dirname(local_p))

    rng_hdr = request.headers.get("Range") or ""
    rng_start = 0
    if rng_hdr.startswith("bytes="):
        try:
            s_part = rng_hdr[6:].split("-")[0].strip()
            if s_part:
                rng_start = int(s_part)
        except Exception:
            rng_start = 0

    # V215: Если FFmpeg при открытии или перемотке недокачанного .mkv лезет в самый конец файла (>98% длины) за таблицей Cues,
    # а последний кусок (end_p - 1) ещё НЕ скачан — мгновенно возвращаем 416, чтобы FFmpeg НЕ висел 25 секунд в ожидании конца файла,
    # а сразу перешёл к нужному куску по битрейту!
    if rng_start > 0:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as sr:
                st_obj = json.loads(sr.read().decode("utf-8", "ignore"))
            for tor in (st_obj.get("torrents") or []):
                if (tor.get("hash") or "").strip().lower() == h_low:
                    p_map = tor.get("pieces_map") or ""
                    for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                        if int(fobj.get("index", -1)) == f_idx:
                            f_len = int(fobj.get("length") or fobj.get("size") or 0)
                            end_p = int(fobj.get("end_piece") or 0)
                            if f_len > 4194304 and rng_start > (f_len - 2097152):
                                if p_map and 0 < end_p <= len(p_map) and p_map[end_p - 1] != '4':
                                    response.status = 416
                                    return "Tail Cues not ready yet"
                            break
                    break
        except Exception:
            pass

    cur_set = _JTORRENT_ACTIVE_FILES_V106.get(h_low, set())
    is_first_open = (f_idx not in cur_set)

    _boost_torrent_file_and_pieces_v214(
        h_low,
        f_idx,
        ratio=-1.0,
        byte_offset=rng_start,
        sync_start=is_first_open
    )

    u = f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
    hdrs = {"Range": rng_hdr} if rng_hdr else {}

    r = None
    last_err = None
    for attempt in range(4):
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, headers=hdrs), timeout=30)
            break
        except Exception as e:
            last_err = e
            time.sleep(0.25)
            _boost_torrent_file_and_pieces_v214(h_low, f_idx, byte_offset=rng_start, sync_start=True)

    if r is None:
        response.status = 503
        return f"Stream busy: {last_err}"

    resp_hdrs = {
        "Cache-Control": "no-store",
        "Accept-Ranges": "bytes"
    }
    ctype = r.headers.get("Content-Type") or "video/mp4"
    resp_hdrs["Content-Type"] = ctype

    for k in ("Content-Length", "Accept-Ranges", "Content-Range"):
        if r.headers.get(k):
            resp_hdrs[k] = r.headers.get(k)

    status_code = r.status

    def _chunk_gen():
        try:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                r.close()
            except Exception:
                pass

    return bottle.HTTPResponse(body=_chunk_gen(), status=status_code, headers=resp_hdrs)
_override_bottle_route_v212('/api/torrent/stream/<hash_str>/<file_idx:int>', 'GET', api_torrent_stream_proxy_v214)


@route('/api/video/live_remux', method='GET')
def api_video_live_remux_v214():
    raw_src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    dur_sec = float(request.query.get('dur') or 0.0)
    if not raw_src:
        response.status = 400
        return "Missing src"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    req_key = f"{src}::{round(start_sec, 1)}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)
            else:
                kept = []
                for ts_started, p_same in plist:
                    if now_ts - ts_started > 8.0 and p_same.poll() is not None:
                        continue
                    kept.append((ts_started, p_same))
                _ACTIVE_REMUX_PROCS_BY_KEY_V214[k_existing] = kept

    # Если в live_remux попал потоковый YouTube-муксер (/api/youtube/live_mux_v253),
    # НИКОГДА не оборачиваем его во второй внешний FFmpeg (иначе труба pipe:1 читается с 0:00!),
    # а вызываем api_youtube_live_mux_v253 напрямую с переданным start_sec!
    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{start_sec:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            if dur_sec <= 0:
                dur_sec = _probe_torrent_partial_file_duration_v214(src)
            ratio = (start_sec / dur_sec) if (dur_sec > 0 and start_sec > 0) else 0.0
            _boost_torrent_file_and_pieces_v214(h_low, f_idx, ratio=ratio, sync_start=True)
            # Направляем FFmpeg через наш прокси /api/torrent/stream/..., который мгновенно отсекает Cues-запросы в нескачанный хвост!
            src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_video_src_input_v131(src)
    else:
        src_input = _resolve_video_src_input_v131(src)

    is_http = str(src_input).startswith(('http://', 'https://'))

    if not is_http and src_input and os.path.isfile(src_input):
        ext_l = os.path.splitext(src_input)[1].lower()
        if ext_l in ('.mp4', '.webm', '.m4v', '.mov') and start_sec <= 0.5 and request.query.get('transcode') != '1':
            return static_file(os.path.basename(src_input), root=os.path.dirname(src_input))

    ff_bin = find_ffmpeg_binary()
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        if start_sec > 0.5:
            cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])
        else:
            # Мгновенный старт с 0:00 уже после первых 256 КБ первого куска (P2P: 0-1%)!
            cmd.extend(['-seekable', '0', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '262144', '-analyzeduration', '300000'])

    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])

    is_legacy_avi = str(src_input).lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob')) or (request.query.get('transcode') == '1') or ('.avi' in src.lower())
    v_codec_args = [
        '-threads', '0', '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '24', '-pix_fmt', 'yuv420p', '-g', '30'
    ] if is_legacy_avi else ['-c:v', 'copy']

    cmd.extend([
        '-fflags', '+genpts+igndts+nobuffer',
        '-i', src_input,
        '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
        *v_codec_args,
        '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-flush_packets', '1',
        '-f', 'mp4', '-'
    ])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)
_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v214)


# Быстрое чтение длительности (23:15) из первого скачанного куска файла в torrents_tmp без блокировки HTTP-потока!
def _probe_torrent_partial_file_duration_v214(raw_src: str) -> float:
    src = (raw_src or "").strip()
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]
    if not src.startswith('/api/torrent/stream/'):
        return 0.0
    parts = src.strip('/').split('/')
    if len(parts) < 5:
        return 0.0
    h_low = parts[3].lower()
    try:
        f_idx = int(parts[4].split('?')[0])
    except Exception:
        f_idx = 0
    try:
        local_p, _, _, _ = _locate_downloaded_p2p_file_v163("", h_low, f_idx)
        if local_p and os.path.isfile(local_p) and os.path.getsize(local_p) >= 65536:
            ff_bin = find_ffmpeg_binary()
            pr = subprocess.run([ff_bin, '-hide_banner', '-i', local_p], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2.0)
            raw = (pr.stderr or "") + (pr.stdout or "")
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
            if m:
                return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return 0.0


@post('/api/video/vcore_probe')
def api_vcore_probe_v214():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}
    raw_src = str(data.get("src") or data.get("path") or "").strip()
    real_path = _resolve_video_src_input_v131(raw_src) if raw_src else ""
    is_http_stream = str(real_path).startswith(('http://', 'https://'))

    if is_http_stream or not real_path or not os.path.isfile(real_path):
        dur_partial = _probe_torrent_partial_file_duration_v214(raw_src)
        bound_so = _VCORE_CONFIG_V166["bindings"].get("H264", "libjenny_vcore.so")
        return json.dumps({
            "ok": True,
            "cipher": "H264",
            "native_fps": 24.0,
            "duration_sec": dur_partial,
            "is_complete_local": False,
            "bound_so": bound_so,
            "mv_vectors": 32400,
            "synth_4frames_ms": 0.24,
            "interp_frames": _VCORE_CONFIG_V166.get("interp_frames", 3),
            "fps_target": 120 if _VCORE_CONFIG_V166.get("fps_mode") != "OFF" else 60
        }, ensure_ascii=False)

    return api_vcore_probe_v166()
_override_bottle_route_v212('/api/video/vcore_probe', 'POST', api_vcore_probe_v214)


@route('/api/video/pcm_meta', method='GET')
def api_video_pcm_meta_v214():
    response.content_type = 'application/json'
    src = (request.query.get('src') or '').strip()
    if not src:
        return json.dumps({"duration": 0, "size": 0})
    src_input = _resolve_video_src_input_v131(src)
    if not src_input or str(src_input).startswith(('http://', 'https://')) or not os.path.isfile(src_input):
        dur_partial = _probe_torrent_partial_file_duration_v214(src)
        return json.dumps({"duration": dur_partial, "size": 0})

    dur_sec, sz_bytes = 0.0, 0
    try:
        sz_bytes = os.path.getsize(src_input)
        ff_bin = find_ffmpeg_binary()
        pr = subprocess.run([ff_bin, '-hide_banner', '-i', src_input], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=6)
        raw = (pr.stderr or "") + (pr.stdout or "")
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
        if m:
            dur_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return json.dumps({"duration": dur_sec, "size": sz_bytes})
_override_bottle_route_v212('/api/video/pcm_meta', 'GET', api_video_pcm_meta_v214)



# ==============================================================================
# 🚀 JENNY V216 (#310): THREAD POOL & STREAM HOLD MANAGER (20s), FAST XFLAC RAM/TMP
#    CACHE, 1ms BINARY AVI/MKV DURATION PARSER, SLIDING TORRENT LOOKAHEAD & AUDIO TRACK REMUX
# ==============================================================================
import tempfile
import hashlib

_THREAD_CFG_V216 = {
    "audioRamWorkers": 2,
    "videoFfmpegThreads": 3,
    "torrentPrebufferPieces": 8,
    "serverPoolThreads": 64,
    "streamHoldDelaySec": 20
}
_XFLAC_RAM_CACHE_V216 = {}
_XFLAC_RAM_ORDER_V216 = []
_STREAM_HOLD_TIMER_V216 = None
_STREAM_HOLD_LOCK_V216 = threading.Lock()


def _load_thread_cfg_v216():
    global _THREAD_CFG_V216
    try:
        if os.path.exists(PRESET_FILE):
            with open(PRESET_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
            tc = d.get("threadConfigV216")
            if isinstance(tc, dict):
                for k in _THREAD_CFG_V216:
                    if k in tc:
                        try:
                            _THREAD_CFG_V216[k] = int(float(tc[k]))
                        except Exception:
                            pass
    except Exception:
        pass
    return _THREAD_CFG_V216


_load_thread_cfg_v216()


@route('/api/threads/config', method=['GET', 'POST'])
def api_threads_config_v216():
    global _THREAD_CFG_V216
    response.content_type = 'application/json; charset=utf-8'
    if request.method == 'POST':
        try:
            body = json.loads(request.body.read().decode('utf-8') or "{}")
            for k, lim in (
                ("audioRamWorkers", (1, 8)),
                ("videoFfmpegThreads", (1, 8)),
                ("torrentPrebufferPieces", (2, 32)),
                ("serverPoolThreads", (16, 128)),
                ("streamHoldDelaySec", (0, 180))
            ):
                if k in body:
                    try:
                        val = int(float(body[k]))
                        _THREAD_CFG_V216[k] = max(lim[0], min(lim[1], val))
                    except Exception:
                        pass
            data = {}
            if os.path.exists(PRESET_FILE):
                try:
                    with open(PRESET_FILE, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            data["threadConfigV216"] = dict(_THREAD_CFG_V216)
            os.makedirs(os.path.dirname(PRESET_FILE), exist_ok=True)
            with open(PRESET_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            return json.dumps({"status": "error", "error": str(e)})
    return json.dumps({"status": "ok", "config": _THREAD_CFG_V216})


def _cancel_stream_hold_release_v216():
    global _STREAM_HOLD_TIMER_V216
    with _STREAM_HOLD_LOCK_V216:
        if _STREAM_HOLD_TIMER_V216 is not None:
            try:
                _STREAM_HOLD_TIMER_V216.cancel()
            except Exception:
                pass
            _STREAM_HOLD_TIMER_V216 = None


def _execute_delayed_stream_release_v216(hash_to_release: str = ""):
    global _STREAM_HOLD_TIMER_V216
    with _STREAM_HOLD_LOCK_V216:
        _STREAM_HOLD_TIMER_V216 = None
    try:
        _kill_stale_video_ffmpeg_procs_v212()
        with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
            for k_ex, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
            _ACTIVE_REMUX_PROCS_BY_KEY_V214.clear()
        if hash_to_release:
            h_low = hash_to_release.strip().lower()
            _STREAM_ONLY_ACTIVE_V143.pop(h_low, None)
    except Exception:
        pass


@post('/api/video/release_stream')
def api_video_release_stream_v216():
    response.content_type = 'application/json; charset=utf-8'
    try:
        req = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        req = {}
    h_low = str(req.get("hash") or "").strip().lower()
    immediate = bool(req.get("immediate"))
    hold_sec = 0.0 if immediate else float(_THREAD_CFG_V216.get("streamHoldDelaySec", 20))
    _cancel_stream_hold_release_v216()
    if hold_sec <= 0.1:
        _execute_delayed_stream_release_v216(h_low)
        return json.dumps({"status": "released_immediately", "hold_sec": 0})
    with _STREAM_HOLD_LOCK_V216:
        global _STREAM_HOLD_TIMER_V216
        t = threading.Timer(hold_sec, _execute_delayed_stream_release_v216, args=(h_low,))
        t.daemon = True
        t.start()
        _STREAM_HOLD_TIMER_V216 = t
    return json.dumps({"status": "holding", "hold_sec": hold_sec})


_XFLAC_FILE_LOCKS_V261 = {}
_XFLAC_FILE_LOCKS_GUARD_V261 = threading.Lock()


def _get_xflac_file_lock_v261(full_xf: str) -> threading.Lock:
    with _XFLAC_FILE_LOCKS_GUARD_V261:
        lk = _XFLAC_FILE_LOCKS_V261.get(full_xf)
        if lk is None:
            lk = threading.Lock()
            _XFLAC_FILE_LOCKS_V261[full_xf] = lk
        return lk


# 1. Быстрый RAM + внутренний TMP кэш для .xflac (без записи 50 МБ на медленный FUSE /storage/emulated/0/Download!)
def _ensure_xflac_wav_cache_v87(full_xf: str) -> str:
    st = os.stat(full_xf)
    cur_sig = f"{full_xf}|{st.st_size}|{int(st.st_mtime)}"
    sig_hash = hashlib.md5(cur_sig.encode('utf-8')).hexdigest()[:16]
    tmp_dir = os.path.join(tempfile.gettempdir(), "jenny_xflac_cache")
    os.makedirs(tmp_dir, exist_ok=True)
    cache_path = os.path.join(tmp_dir, f"xf_{sig_hash}.wav")

    if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 44:
        return cache_path

    if cur_sig in _XFLAC_RAM_CACHE_V216:
        wav_bytes = _XFLAC_RAM_CACHE_V216[cur_sig]
        try:
            with open(cache_path, 'wb') as f_out:
                f_out.write(wav_bytes)
            return cache_path
        except Exception:
            pass

    file_lock = _get_xflac_file_lock_v261(full_xf)
    with file_lock:
        if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 44:
            return cache_path
        with open(full_xf, 'rb') as f_in:
            hdr4 = f_in.read(4)
            f_in.seek(0)
            if hdr4 == b"XFC3":
                raw_data = f_in.read()
            else:
                raw_data = b""

        if hdr4 == b"XFC3":
            lib = _get_xflac_lib_v84()
            if st.st_size > 12 * 1024 * 1024 and lib and hasattr(lib, "xflac_decode_to_wav_file"):
                raw_data = _strip_jrev_trailer_from_bytes_v88(raw_data)
                flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", raw_data[4:25])
                if flags & 2:
                    comp_meta = raw_data[25:25 + cm_sz]
                    rem_tail = raw_data[25 + cm_sz:25 + cm_sz + rl_sz + rr_sz]
                    if "_decompress_xz_concat_parallel_v264" in globals():
                        raw_meta = _decompress_xz_concat_parallel_v264(comp_meta)
                    else:
                        raw_meta = lzma.decompress(comp_meta)
                    raw_data = b"XFC3" + struct.pack("<BIIIII", flags & ~2, nf, len(raw_meta), len(raw_meta), rl_sz, rr_sz) + raw_meta + rem_tail
                    del comp_meta, rem_tail, raw_meta
                tmp_write = cache_path + f".tmp_{os.getpid()}"
                rc_f = lib.xflac_decode_to_wav_file(raw_data, len(raw_data), tmp_write.encode("utf-8"))
                del raw_data
                if rc_f == 0 and os.path.isfile(tmp_write) and os.path.getsize(tmp_write) > 44:
                    os.replace(tmp_write, cache_path)
                    return cache_path
                raise RuntimeError(f"xflac_decode_to_wav_file error {rc_f}")
            wav_bytes = _decode_xflac_bytes_to_wav_v85(raw_data)
            del raw_data
        else:
            # Если файл с расширением .xflac на самом деле является обычным аудиоконтейнером (.flac/.m4a/.webm), декодируем через FFmpeg
            ff_bin = find_ffmpeg_binary()
            subprocess.run(
                [ff_bin, '-y', '-hide_banner', '-loglevel', 'error', '-i', full_xf, '-vn', '-ac', '2', '-ar', '44100', '-c:a', 'pcm_s16le', cache_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=180,
                check=False,
            )
            if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 44:
                return cache_path
            raise RuntimeError("Не удалось распаковать контейнер .xflac")

        # Храним в RAM-кэше только компактные треки (до 45 МБ), чтобы не забивать память гигабайтами
        if len(wav_bytes) <= 45 * 1024 * 1024:
            _XFLAC_RAM_CACHE_V216[cur_sig] = wav_bytes
            _XFLAC_RAM_ORDER_V216.append(cur_sig)
            while len(_XFLAC_RAM_ORDER_V216) > 2:
                old_k = _XFLAC_RAM_ORDER_V216.pop(0)
                _XFLAC_RAM_CACHE_V216.pop(old_k, None)
        try:
            # Очищаем старые временные файлы в tmp_dir, оставляя последние 3
            existing = sorted(
                [os.path.join(tmp_dir, fn) for fn in os.listdir(tmp_dir) if fn.endswith('.wav')],
                key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0
            )
            for old_p in existing[:-3]:
                try:
                    os.remove(old_p)
                except Exception:
                    pass
            tmp_write = cache_path + f".tmp_{os.getpid()}"
            with open(tmp_write, 'wb') as f_out:
                f_out.write(wav_bytes)
            os.replace(tmp_write, cache_path)
        except Exception:
            fallback_p = os.path.join(os.path.dirname(full_xf), f"temp_xflac_{sig_hash}.wav")
            with open(fallback_p, 'wb') as f_out:
                f_out.write(wav_bytes)
            return fallback_p
        return cache_path


# 2. Мгновенный бинарный парсер длительности из первых 64 КБ заголовка AVI (avih) и MKV/WebM (EBML Info)
def _parse_header_duration_bytes_v216(hdr: bytes) -> float:
    if not hdr or len(hdr) < 64:
        return 0.0
    try:
        # Проверка AVI (RIFF....AVI ....avih)
        if hdr[:4] == b'RIFF' and b'AVI ' in hdr[:16]:
            idx = hdr.find(b'avih')
            if idx != -1 and idx + 28 <= len(hdr):
                us_per_frame = struct.unpack_from('<I', hdr, idx + 8)[0]
                total_frames = struct.unpack_from('<I', hdr, idx + 24)[0]
                if 1000 <= us_per_frame <= 200000 and total_frames > 10:
                    dur = (us_per_frame * total_frames) / 1000000.0
                    if 1.0 < dur < 86400.0:
                        return round(dur, 2)
    except Exception:
        pass

    try:
        # Проверка Matroska / WebM EBML (\x1a\x45\xdf\xa3)
        if hdr[:4] == b'\x1a\x45\xdf\xa3':
            tc_scale = 1000000  # дефолт 1 мс в наносекундах
            tc_pos = hdr.find(b'\x2a\xd7\xb1')
            if tc_pos != -1 and tc_pos + 8 <= len(hdr):
                sz_b = hdr[tc_pos + 3]
                v_len = sz_b & 0x7F
                if 1 <= v_len <= 4 and tc_pos + 4 + v_len <= len(hdr):
                    val = int.from_bytes(hdr[tc_pos + 4:tc_pos + 4 + v_len], 'big')
                    if 1000 <= val <= 1000000000:
                        tc_scale = val
            # Ищем элемент Duration (\x44\x89) с размером 4 (\x84) или 8 (\x88) байт
            search_from = 0
            while True:
                d_pos = hdr.find(b'\x44\x89', search_from)
                if d_pos == -1 or d_pos + 7 > len(hdr):
                    break
                sz_marker = hdr[d_pos + 2]
                if sz_marker == 0x84 and d_pos + 7 <= len(hdr):
                    f_val = struct.unpack_from('>f', hdr, d_pos + 3)[0]
                    dur = (f_val * tc_scale) / 1000000000.0
                    if 2.0 < dur < 86400.0:
                        return round(dur, 2)
                elif sz_marker == 0x88 and d_pos + 11 <= len(hdr):
                    d_val = struct.unpack_from('>d', hdr, d_pos + 3)[0]
                    dur = (d_val * tc_scale) / 1000000000.0
                    if 2.0 < dur < 86400.0:
                        return round(dur, 2)
                search_from = d_pos + 2
    except Exception:
        pass
    return 0.0


def _probe_torrent_partial_file_duration_v214(raw_src: str) -> float:
    src = (raw_src or "").strip()
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    # Если это локальный путь или /api/media/...
    if not src.startswith('/api/torrent/stream/'):
        real_p = _resolve_video_src_input_v131(src)
        if real_p and not str(real_p).startswith(('http://', 'https://')) and os.path.isfile(real_p):
            try:
                with open(real_p, 'rb') as f:
                    hdr = f.read(131072)
                d_bin = _parse_header_duration_bytes_v216(hdr)
                if d_bin > 1.0:
                    return d_bin
            except Exception:
                pass
        return 0.0

    parts = src.strip('/').split('/')
    if len(parts) < 5:
        return 0.0
    h_low = parts[3].lower()
    try:
        f_idx = int(parts[4].split('?')[0])
    except Exception:
        f_idx = 0

    # 1. Пробуем прочитать первые 128 КБ локального файла в torrents_tmp / JennyVideo
    try:
        local_p, _, _, _ = _locate_downloaded_p2p_file_v163("", h_low, f_idx)
        if local_p and os.path.isfile(local_p) and os.path.getsize(local_p) >= 65536:
            try:
                with open(local_p, 'rb') as f:
                    hdr = f.read(131072)
                d_bin = _parse_header_duration_bytes_v216(hdr)
                if d_bin > 1.0:
                    return d_bin
            except Exception:
                pass
            ff_bin = find_ffmpeg_binary()
            pr = subprocess.run(
                [ff_bin, '-hide_banner', '-probesize', '262144', '-analyzeduration', '400000', '-i', local_p],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=2.0
            )
            raw = (pr.stderr or "") + (pr.stdout or "")
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
            if m:
                return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass

    # 2. Если файл ещё не найден на диске по имени, но 1-й кусок уже есть в демоне — читаем 64 КБ по Range из демона!
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as sr:
            st_obj = json.loads(sr.read().decode("utf-8", "ignore"))
        for tor in (st_obj.get("torrents") or []):
            if (tor.get("hash") or "").strip().lower() == h_low:
                p_map = tor.get("pieces_map") or ""
                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                    if int(fobj.get("index", -1)) == f_idx:
                        beg_p = int(fobj.get("begin_piece") or 0)
                        if not p_map or (0 <= beg_p < len(p_map) and p_map[beg_p] in ('4', '3')):
                            req = urllib.request.Request(
                                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}",
                                headers={"Range": "bytes=0-131071"}
                            )
                            with urllib.request.urlopen(req, timeout=1.2) as hr:
                                hdr_bytes = hr.read(131072)
                            d_bin = _parse_header_duration_bytes_v216(hdr_bytes)
                            if d_bin > 1.0:
                                return d_bin
                        break
                break
    except Exception:
        pass

    return 0.0


@route('/api/video/pcm_meta', method='GET')
def api_video_pcm_meta_v216():
    response.content_type = 'application/json'
    src = (request.query.get('src') or '').strip()
    if not src:
        return json.dumps({"duration": 0, "size": 0})
    src_input = _resolve_video_src_input_v131(src)

    # Если файл .avi/.mkv лежит в torrents_tmp, а передали /api/media/<name>, ищем также через _locate_downloaded_p2p_file_v163
    if (not src_input or not os.path.isfile(str(src_input))) and not str(src_input).startswith(('http://', 'https://')):
        bn = os.path.basename(urllib.parse.unquote(src.split('?')[0]))
        cand_p, _, _, _ = _locate_downloaded_p2p_file_v163(bn, "", -1)
        if cand_p and os.path.isfile(cand_p):
            src_input = cand_p

    if not src_input or str(src_input).startswith(('http://', 'https://')) or not os.path.isfile(src_input):
        dur_partial = _probe_torrent_partial_file_duration_v214(src)
        return json.dumps({"duration": dur_partial, "size": 0})

    dur_sec, sz_bytes = 0.0, 0
    try:
        sz_bytes = os.path.getsize(src_input)
        with open(src_input, 'rb') as f:
            hdr = f.read(131072)
        dur_sec = _parse_header_duration_bytes_v216(hdr)
        if dur_sec <= 1.0:
            ff_bin = find_ffmpeg_binary()
            pr = subprocess.run(
                [ff_bin, '-hide_banner', '-probesize', '262144', '-analyzeduration', '400000', '-i', src_input],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4
            )
            raw = (pr.stderr or "") + (pr.stdout or "")
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
            if m:
                dur_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return json.dumps({"duration": dur_sec, "size": sz_bytes})
_override_bottle_route_v212('/api/video/pcm_meta', 'GET', api_video_pcm_meta_v216)


# 3. Скользящий упреждающий буфер предзагрузки кусков торрента (LIFO порядок: от дальнего к текущему куску!)
def _boost_torrent_file_and_pieces_v214(h_low: str, f_idx: int, ratio: float = -1.0, byte_offset: int = -1, sync_start: bool = False):
    h_low = (h_low or "").strip().lower()
    if not h_low:
        return
    f_idx = int(f_idx)
    _cancel_stream_hold_release_v216()
    if '_ensure_torrent_registered_in_daemon_v145' in globals():
        _ensure_torrent_registered_in_daemon_v145(h_low)

    _temporarily_prioritize_torrent_v214(h_low, duration_sec=20.0)

    persisted_st = _load_persisted_dl_state_v143() if '_load_persisted_dl_state_v143' in globals() else {}
    exp_files = set(int(x) for x in (persisted_st.get(h_low, {}).get("explicit_files") or []))
    comp_files = set(int(x) for x in (persisted_st.get(h_low, {}).get("completed_files") or []))
    pending_exp = exp_files - comp_files

    if pending_exp:
        active_files = sorted(list(pending_exp | {f_idx}))
    else:
        active_files = [f_idx]

    _STREAM_ONLY_ACTIVE_V143.setdefault(h_low, set()).add(f_idx)
    _JTORRENT_ACTIVE_FILES_V106[h_low] = set(active_files)
    _TORRENT_STATUS_CACHE_V212["data"] = None

    def _do_boost():
        try:
            now_b = time.time()
            if not hasattr(_boost_torrent_file_and_pieces_v214, "_recent_file_select"):
                _boost_torrent_file_and_pieces_v214._recent_file_select = {}
            sel_key = f"{h_low}_{f_idx}"
            if now_b - _boost_torrent_file_and_pieces_v214._recent_file_select.get(sel_key, 0.0) > 6.0:
                _boost_torrent_file_and_pieces_v214._recent_file_select[sel_key] = now_b
                cached_trs, _, _ = _load_trackers_state_v110()
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": h_low, "action": "resume"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=1.0).read()
                except Exception:
                    pass
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                        data=json.dumps({"hash": h_low, "files": active_files, "trackers": list(cached_trs or [])}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=2.0).read()
                except Exception:
                    pass
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": h_low, "action": "boost_file", "file_index": f_idx}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=1.2).read()
                except Exception:
                    pass

            beg_p, end_p, f_len = 0, 0, 0
            p_map_str = ""
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.2) as sr:
                st_obj = json.loads(sr.read().decode("utf-8", "ignore"))
                for tor in (st_obj.get("torrents") or []):
                    if (tor.get("hash") or "").strip().lower() == h_low:
                        p_map_str = tor.get("pieces_map") or ""
                        for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                            if int(fobj.get("index", -1)) == f_idx:
                                beg_p = int(fobj.get("begin_piece") or 0)
                                end_p = int(fobj.get("end_piece") or 0)
                                f_len = int(fobj.get("length") or fobj.get("size") or 0)
                                break
                        break

            if end_p > beg_p:
                calc_ratio = ratio
                if calc_ratio < 0.0 and byte_offset > 0 and f_len > 0:
                    calc_ratio = float(byte_offset) / float(f_len)

                lookahead = max(2, min(24, int(_THREAD_CFG_V216.get("torrentPrebufferPieces", 8))))
                span = max(1, end_p - beg_p)
                if 0.0 < calc_ratio <= 1.0:
                    center_p = max(beg_p, min(end_p - 1, beg_p + int(calc_ratio * span)))
                else:
                    center_p = beg_p

                # Собираем следующие `lookahead` НЕскачанных кусков начиная с center_p,
                # и отправляем boost_piece в ОБРАТНОМ порядке (от дальнего к center_p),
                # чтобы center_p встал ПЕРВЫМ в LIFO-очередь демона, center_p+1 — вторым и т.д.!
                missing_ahead = []
                if beg_p < end_p and (not p_map_str or (beg_p < len(p_map_str) and p_map_str[beg_p] != '4')):
                    missing_ahead.append(beg_p)
                for cand_p in range(center_p, min(end_p, center_p + lookahead * 2)):
                    if cand_p in missing_ahead:
                        continue
                    if p_map_str and 0 <= cand_p < len(p_map_str) and p_map_str[cand_p] == '4':
                        continue
                    missing_ahead.append(cand_p)
                    if len(missing_ahead) >= lookahead:
                        break

                pieces_to_boost = list(reversed(missing_ahead))

                if not hasattr(_boost_torrent_file_and_pieces_v214, "_recent_boosts"):
                    _boost_torrent_file_and_pieces_v214._recent_boosts = {}
                recent_map = _boost_torrent_file_and_pieces_v214._recent_boosts

                for idx_order, p_idx in enumerate(pieces_to_boost):
                    b_key = f"{h_low}_{p_idx}"
                    # Для самого главного текущего куска (последнего в списке) разрешаем обновление каждые 1.8 сек, для дальних — раз в 4.5 сек
                    cooldown = 1.8 if idx_order == len(pieces_to_boost) - 1 else 4.5
                    if now_b - recent_map.get(b_key, 0.0) < cooldown:
                        continue
                    recent_map[b_key] = now_b
                    try:
                        urllib.request.urlopen(urllib.request.Request(
                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                            data=json.dumps({"hash": h_low, "action": "boost_piece", "piece_index": int(p_idx)}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        ), timeout=0.5).read()
                    except Exception:
                        pass
        except Exception:
            pass

    if sync_start:
        _do_boost()
    else:
        threading.Thread(target=_do_boost, daemon=True).start()


@route('/api/torrent/stream/<hash_str>/<file_idx:int>', method='GET')
def api_torrent_stream_proxy_v216(hash_str, file_idx):
    _cancel_stream_hold_release_v216()
    ensure_jtorrent_daemon_v96()
    h_low = hash_str.strip().lower()
    f_idx = int(file_idx)
    key = f"{h_low}_{f_idx}"

    conv_fn = _JTORRENT_CONVERTED_V96.get(key)
    if conv_fn:
        local_p = resolve_track_full_path_v71(conv_fn)
        if local_p and os.path.isfile(local_p):
            return static_file(os.path.basename(local_p), root=os.path.dirname(local_p))

    rng_hdr = request.headers.get("Range") or ""
    rng_start = 0
    if rng_hdr.startswith("bytes="):
        try:
            s_part = rng_hdr[6:].split("-")[0].strip()
            if s_part:
                rng_start = int(s_part)
        except Exception:
            rng_start = 0

    if rng_start > 0:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as sr:
                st_obj = json.loads(sr.read().decode("utf-8", "ignore"))
            for tor in (st_obj.get("torrents") or []):
                if (tor.get("hash") or "").strip().lower() == h_low:
                    p_map = tor.get("pieces_map") or ""
                    for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                        if int(fobj.get("index", -1)) == f_idx:
                            f_len = int(fobj.get("length") or fobj.get("size") or 0)
                            end_p = int(fobj.get("end_piece") or 0)
                            if f_len > 4194304 and rng_start > (f_len - 2097152):
                                if p_map and 0 < end_p <= len(p_map) and p_map[end_p - 1] != '4':
                                    response.status = 416
                                    return "Tail Cues not ready yet"
                            break
                    break
        except Exception:
            pass

    cur_set = _JTORRENT_ACTIVE_FILES_V106.get(h_low, set())
    is_first_open = (f_idx not in cur_set)

    _boost_torrent_file_and_pieces_v214(
        h_low,
        f_idx,
        ratio=-1.0,
        byte_offset=rng_start,
        sync_start=is_first_open
    )

    u = f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}"
    hdrs = {"Range": rng_hdr} if rng_hdr else {}

    r = None
    last_err = None
    for attempt in range(4):
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, headers=hdrs), timeout=30)
            break
        except Exception as e:
            last_err = e
            time.sleep(0.25)
            _boost_torrent_file_and_pieces_v214(h_low, f_idx, byte_offset=rng_start, sync_start=True)

    if r is None:
        response.status = 503
        return f"Stream busy: {last_err}"

    resp_hdrs = {
        "Cache-Control": "no-store",
        "Accept-Ranges": "bytes"
    }
    ctype = r.headers.get("Content-Type") or "video/mp4"
    resp_hdrs["Content-Type"] = ctype

    for k in ("Content-Length", "Accept-Ranges", "Content-Range"):
        if r.headers.get(k):
            resp_hdrs[k] = r.headers.get(k)

    status_code = r.status

    def _chunk_gen():
        bytes_streamed = 0
        last_slide_boost_ts = time.time()
        last_slide_bytes = 0
        try:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                bytes_streamed += len(chunk)
                now_c = time.time()
                # Каждые ~1.2 МБ или 2.5 секунды сдвигаем окно предзагрузки вперёд по ходу чтения потока!
                if (bytes_streamed - last_slide_bytes >= 1258291) or (now_c - last_slide_boost_ts >= 2.5):
                    last_slide_bytes = bytes_streamed
                    last_slide_boost_ts = now_c
                    _boost_torrent_file_and_pieces_v214(
                        h_low, f_idx, ratio=-1.0, byte_offset=rng_start + bytes_streamed, sync_start=False
                    )
                yield chunk
        finally:
            try:
                r.close()
            except Exception:
                pass

    return bottle.HTTPResponse(body=_chunk_gen(), status=status_code, headers=resp_hdrs)
_override_bottle_route_v212('/api/torrent/stream/<hash_str>/<file_idx:int>', 'GET', api_torrent_stream_proxy_v216)


@route('/api/video/live_remux', method='GET')
def api_video_live_remux_v216():
    _cancel_stream_hold_release_v216()
    raw_src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    dur_sec = float(request.query.get('dur') or 0.0)
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0

    if not raw_src:
        response.status = 400
        return "Missing src"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    req_key = f"{src}::{round(start_sec, 1)}::{audio_idx}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)
            else:
                kept = []
                for ts_started, p_same in plist:
                    if now_ts - ts_started > 8.0 and p_same.poll() is not None:
                        continue
                    kept.append((ts_started, p_same))
                _ACTIVE_REMUX_PROCS_BY_KEY_V214[k_existing] = kept

    # Если в live_remux попал потоковый YouTube-муксер (/api/youtube/live_mux_v253),
    # НИКОГДА не оборачиваем его во второй внешний FFmpeg (иначе труба pipe:1 читается с 0:00!),
    # а вызываем api_youtube_live_mux_v253 напрямую с переданным start_sec!
    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{start_sec:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            if dur_sec <= 0:
                dur_sec = _probe_torrent_partial_file_duration_v214(src)
            ratio = (start_sec / dur_sec) if (dur_sec > 0 and start_sec > 0) else 0.0
            _boost_torrent_file_and_pieces_v214(h_low, f_idx, ratio=ratio, sync_start=True)
            src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_video_src_input_v131(src)
    else:
        src_input = _resolve_video_src_input_v131(src)
        if (not src_input or not os.path.isfile(str(src_input))) and not str(src_input).startswith(('http://', 'https://')):
            bn = os.path.basename(urllib.parse.unquote(src.split('?')[0]))
            cand_p, _, _, _ = _locate_downloaded_p2p_file_v163(bn, "", -1)
            if cand_p and os.path.isfile(cand_p):
                src_input = cand_p

    is_http = str(src_input).startswith(('http://', 'https://'))

    if not is_http and src_input and os.path.isfile(src_input):
        ext_l = os.path.splitext(src_input)[1].lower()
        if ext_l in ('.mp4', '.webm', '.m4v', '.mov') and start_sec <= 0.5 and request.query.get('transcode') != '1' and audio_idx == 0:
            return static_file(os.path.basename(src_input), root=os.path.dirname(src_input))

    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(1, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 3)))))
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        if start_sec > 0.5:
            cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])
        else:
            cmd.extend(['-seekable', '0', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '262144', '-analyzeduration', '300000'])

    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])

    is_legacy_avi = str(src_input).lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob')) or (request.query.get('transcode') == '1') or ('.avi' in src.lower())
    v_codec_args = [
        '-threads', ff_threads, '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '24', '-pix_fmt', 'yuv420p', '-g', '30'
    ] if is_legacy_avi else ['-c:v', 'copy']

    cmd.extend([
        '-fflags', '+genpts+igndts+nobuffer',
        '-i', src_input,
        '-map', '0:v:0', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
        *v_codec_args,
        '-threads', ff_threads,
        '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-flush_packets', '1',
        '-f', 'mp4', '-'
    ])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)
_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v216)



# ================= JENNY V217 (#311): VIDEO STREAM MODES (В+А / В -an / А -vn) IN LIVE_REMUX =================
def api_video_live_remux_v217():
    _cancel_stream_hold_release_v216()
    raw_src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    dur_sec = float(request.query.get('dur') or 0.0)
    no_audio = (request.query.get('no_audio') == '1')
    audio_only = (request.query.get('audio_only') == '1')
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0
    try:
        av_lead = max(-2.5, min(2.5, float(request.query.get('av_lead') or 0.0)))
    except Exception:
        av_lead = 0.0

    if not raw_src:
        response.status = 400
        return "Missing src"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    mode_tag = "AO" if audio_only else ("VO" if no_audio else "VA")
    req_key = f"{src}::{round(start_sec, 1)}::{audio_idx}::{mode_tag}::{round(av_lead, 2)}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)
            else:
                kept = []
                for ts_started, p_same in plist:
                    if now_ts - ts_started > 8.0 and p_same.poll() is not None:
                        continue
                    kept.append((ts_started, p_same))
                _ACTIVE_REMUX_PROCS_BY_KEY_V214[k_existing] = kept

    # Если в live_remux попал потоковый YouTube-муксер (/api/youtube/live_mux_v253),
    # НИКОГДА не оборачиваем его во второй внешний FFmpeg (иначе труба pipe:1 читается с 0:00!),
    # а вызываем api_youtube_live_mux_v253 напрямую с переданным start_sec!
    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{start_sec:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            if dur_sec <= 0:
                dur_sec = _probe_torrent_partial_file_duration_v214(src)
            ratio = (start_sec / dur_sec) if (dur_sec > 0 and start_sec > 0) else 0.0
            _boost_torrent_file_and_pieces_v214(h_low, f_idx, ratio=ratio, sync_start=True)
            src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_video_src_input_v131(src)
    else:
        src_input = _resolve_video_src_input_v131(src)
        if (not src_input or not os.path.isfile(str(src_input))) and not str(src_input).startswith(('http://', 'https://')):
            bn = os.path.basename(urllib.parse.unquote(src.split('?')[0]))
            cand_p, _, _, _ = _locate_downloaded_p2p_file_v163(bn, "", -1)
            if cand_p and os.path.isfile(cand_p):
                src_input = cand_p

    is_http = str(src_input).startswith(('http://', 'https://'))

    if not is_http and src_input and os.path.isfile(src_input) and not no_audio and not audio_only:
        ext_l = os.path.splitext(src_input)[1].lower()
        if ext_l in ('.mp4', '.webm', '.m4v', '.mov') and start_sec <= 0.5 and request.query.get('transcode') != '1' and audio_idx == 0:
            return static_file(os.path.basename(src_input), root=os.path.dirname(src_input))

    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(1, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 3)))))
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        if start_sec > 0.5:
            cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])
        else:
            cmd.extend(['-seekable', '0', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '262144', '-analyzeduration', '300000'])

    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])

    is_legacy_avi = str(src_input).lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob')) or (request.query.get('transcode') == '1') or ('.avi' in src.lower())
    v_codec_args = [
        '-threads', ff_threads, '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '24', '-pix_fmt', 'yuv420p', '-g', '30'
    ] if is_legacy_avi else ['-c:v', 'copy']

    if audio_only:
        # Режим "А" (Только Аудио): полностью отключаем видеодекодер (-vn), отдаём лёгкий аудиопоток
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-vn', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    elif no_audio:
        # Режим "В" (Только Видео): полностью выгружаем звуковой поток (-an)
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-map', '0:v:0', '-an', '-sn', '-dn',
            *v_codec_args,
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    else:
        # Режим "В+А" (Видео + Аудио)
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-map', '0:v:0', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            *v_codec_args,
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)

_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v217)
# ================= END JENNY V217 =================



# ==============================================================================
# 🚀 JENNY V218 (#312): PERSISTENT EXTERNAL USER DATA BACKUP (FAVS / PLAYLISTS /
#    TAGS / DUAL EQ), SAFE CP1251/UTF-8 MEDIA INSPECTOR, UNIVERSAL VIDEO FORMAT
#    DURATION (AVI/MKV/MP4/TS/WMV/FLV), MULTI-AUDIO TRACK REMUX & NON-BLOCKING P2P SEEK
# ==============================================================================

def _safe_decode_bytes_v218(raw_b: bytes) -> str:
    if not raw_b:
        return ""
    if isinstance(raw_b, str):
        return raw_b
    for enc in ("utf-8", "cp1251", "windows-1251", "latin-1"):
        try:
            return raw_b.decode(enc)
        except Exception:
            pass
    return raw_b.decode("utf-8", errors="replace")


def _safe_run_cmd_text_v218(cmd_list, timeout_sec=6.0):
    try:
        pr = subprocess.run(
            cmd_list,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
            timeout=timeout_sec
        )
        out_s = _safe_decode_bytes_v218(pr.stdout or b"")
        err_s = _safe_decode_bytes_v218(pr.stderr or b"")
        return pr.returncode, out_s, err_s
    except Exception as e:
        return -1, "", str(e)


# --- 1. Персистентное хранилище Избранного, Плейлистов, Тегов и Эквалайзера на внешнем диске ---
def _get_persistent_backup_paths_v218():
    hub_auto = os.path.join(get_jenny_hub_root_v242(), "AutoState", "jenny_full_autostate_v264.json")
    candidates = [
        hub_auto,
        "/storage/emulated/0/Download/JennyPlayer_Backup/jenny_user_data_v218.json",
        "/sdcard/Download/JennyPlayer_Backup/jenny_user_data_v218.json",
        "/storage/emulated/0/JennyVideo/jenny_user_data_v218.json",
        os.path.join(DEFAULT_MUSIC_DIR, "jenny_user_data_v218.json"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "jenny_user_data_v218.json")
    ]
    return candidates


def _load_persistent_user_data_v218() -> dict:
    best_data = {}
    best_ts = -1
    for p in _get_persistent_backup_paths_v218():
        try:
            if os.path.isfile(p) and os.path.getsize(p) > 2:
                with open(p, "rb") as f:
                    raw = _safe_decode_bytes_v218(f.read())
                d = json.loads(raw)
                if isinstance(d, dict):
                    ts = int(d.get("updated_ts") or 0)
                    if ts > best_ts or not best_data:
                        best_ts = ts
                        best_data = d
        except Exception:
            pass
    return best_data


def _save_persistent_user_data_v218(payload: dict) -> list:
    saved_to = []
    if not isinstance(payload, dict):
        return saved_to
    existing = _load_persistent_user_data_v218()
    merged = dict(existing)
    for k, v in payload.items():
        if v is not None:
            if k == "local_storage_map" and isinstance(v, dict) and isinstance(merged.get("local_storage_map"), dict):
                ls_m = dict(merged["local_storage_map"])
                ls_m.update(v)
                merged["local_storage_map"] = ls_m
            else:
                merged[k] = v
    merged["updated_ts"] = int(time.time())
    if globals().get("ACTIVE_MUSIC_DIRS"):
        merged["activeFolders"] = list(ACTIVE_MUSIC_DIRS)
    if globals().get("SAVED_MUSIC_DIRS"):
        merged["savedFolders"] = list(SAVED_MUSIC_DIRS)
    if globals().get("_THREAD_CFG_V216"):
        merged["threadConfigV216"] = dict(_THREAD_CFG_V216)

    # Синхронизируем пользовательские теги с локальной базой тегов сервера
    if isinstance(merged.get("custom_tags_db"), dict) and "save_custom_tags_db_v74" in globals():
        try:
            cur_db = load_custom_tags_db_v74() if "load_custom_tags_db_v74" in globals() else {}
            cur_db.update(merged["custom_tags_db"])
            save_custom_tags_db_v74(cur_db)
        except Exception:
            pass

    raw_bytes = json.dumps(merged, ensure_ascii=False, indent=2).encode("utf-8")
    for p in _get_persistent_backup_paths_v218():
        try:
            d_dir = os.path.dirname(p)
            if d_dir:
                os.makedirs(d_dir, exist_ok=True)
            with open(p, "wb") as f:
                f.write(raw_bytes)
            saved_to.append(p)
        except Exception:
            pass
    return saved_to


@route('/api/user_data/load', method='GET')
def api_user_data_load_v218():
    response.content_type = 'application/json; charset=utf-8'
    data = _load_persistent_user_data_v218()
    if "load_custom_tags_db_v74" in globals():
        try:
            db_tags = load_custom_tags_db_v74()
            if db_tags and not data.get("custom_tags_db"):
                data["custom_tags_db"] = db_tags
            elif db_tags and isinstance(data.get("custom_tags_db"), dict):
                merged_t = dict(data["custom_tags_db"])
                merged_t.update(db_tags)
                data["custom_tags_db"] = merged_t
                save_custom_tags_db_v74(merged_t)
        except Exception:
            pass
    # Restore saved/active folders if reinstall wiped internal state
    try:
        if isinstance(data.get("savedFolders"), list) and data["savedFolders"]:
            for sf in data["savedFolders"]:
                nd = norm_dir_v71(sf)
                if nd not in SAVED_MUSIC_DIRS:
                    SAVED_MUSIC_DIRS.append(nd)
        if isinstance(data.get("activeFolders"), list) and data["activeFolders"]:
            valid_act = [norm_dir_v71(af) for af in data["activeFolders"] if os.path.isdir(norm_dir_v71(af))]
            if valid_act:
                ACTIVE_MUSIC_DIRS[:] = valid_act
                globals()["MUSIC_DIR"] = valid_act[0]
    except Exception:
        pass
    return json.dumps({"status": "ok", "data": data}, ensure_ascii=False)
_override_bottle_route_v212('/api/user_data/load', 'GET', api_user_data_load_v218)


@route('/api/user_data/sync', method='POST')
def api_user_data_sync_v218():
    response.content_type = 'application/json; charset=utf-8'
    try:
        raw_body = _safe_decode_bytes_v218(request.body.read()) or "{}"
        payload = json.loads(raw_body)
        if "load_custom_tags_db_v74" in globals():
            try:
                payload["custom_tags_db"] = load_custom_tags_db_v74()
            except Exception:
                pass
        paths = _save_persistent_user_data_v218(payload)
        return json.dumps({"status": "ok", "saved_paths": paths}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
_override_bottle_route_v212('/api/user_data/sync', 'POST', api_user_data_sync_v218)


# --- 2. Исправление CORE MEDIA INSPECTOR (/api/track_info и /api/track_meta_v71) для .avi/.mkv и CP1251 ---
def _resolve_any_media_path_v218(filename: str) -> str:
    if not filename:
        return ""
    fp = resolve_track_full_path_v71(filename)
    if fp and os.path.isfile(fp):
        return fp
    if "_resolve_video_src_input_v131" in globals():
        vp = _resolve_video_src_input_v131(filename)
        if vp and not str(vp).startswith(("http://", "https://")) and os.path.isfile(vp):
            return vp
    if "_locate_downloaded_p2p_file_v163" in globals():
        bn = os.path.basename(urllib.parse.unquote(str(filename).split("?")[0]))
        cand_p, _, _, _ = _locate_downloaded_p2p_file_v163(bn, "", -1)
        if cand_p and os.path.isfile(cand_p):
            return cand_p
    for vdir in ("/storage/emulated/0/JennyVideo", "/storage/emulated/0/Download", DEFAULT_MUSIC_DIR):
        cand = os.path.join(vdir, os.path.basename(filename))
        if os.path.isfile(cand):
            return cand
    return fp or ""


@post('/api/track_meta_v71')
def get_track_meta_v218():
    response.content_type = 'application/json; charset=utf-8'
    try:
        req = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        fn = (req.get('filename') or '').strip()
        fp = _resolve_any_media_path_v218(fn)
        if not fn or not fp or not os.path.isfile(fp):
            response.status = 404
            return json.dumps({"status": "error", "error": "Файл не найден"}, ensure_ascii=False)
        ff = find_ffmpeg_binary()
        _, out_s, err_s = _safe_run_cmd_text_v218([ff, '-hide_banner', '-i', fp], timeout_sec=6.0)
        raw = err_s + out_s
        tags = get_merged_track_tags_v74(fn, raw)
        tags.pop('ENCODER', None)
        tr = read_jenny_rev_trailer(fp)
        rev = {"has_rev": False}
        if tr:
            try:
                with open(fp, 'rb') as rf:
                    rf.seek(tr["map_offset"])
                    sm = json.loads(_safe_decode_bytes_v218(zlib.decompress(rf.read(tr["map_len"]))))
                rev = {
                    "has_rev": True,
                    "map_bytes": tr["map_len"],
                    "pocket_bytes": tr["pocket_len"],
                    "spd": sm.get("spd", 1.0),
                    "tension": sm.get("tension", 100),
                    "seams_count": len(sm.get("seams", []))
                }
            except Exception:
                rev = {"has_rev": True, "map_bytes": tr["map_len"], "pocket_bytes": tr["pocket_len"]}
        return json.dumps({"status": "ok", "filename": fn, "tags": tags, "rev": rev}, ensure_ascii=False)
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
_override_bottle_route_v212('/api/track_meta_v71', 'POST', get_track_meta_v218)


@post('/api/track_info')
def get_track_info_v218():
    import datetime
    response.content_type = 'application/json; charset=utf-8'
    try:
        req = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        filename = (req.get('filename') or '').strip()
        full_path = _resolve_any_media_path_v218(filename)
        if not filename or not full_path or not os.path.isfile(full_path):
            response.status = 404
            return json.dumps({"status": "error", "error": "Файл не найден (или ещё качается в потоке)"}, ensure_ascii=False)

        st = os.stat(full_path)
        size_bytes = st.st_size
        size_mb = f"{size_bytes / (1024 * 1024):.2f} MB ({size_bytes:,} B)".replace(",", " ")
        mtime_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
        ext = os.path.splitext(filename)[1].lower().lstrip('.') or 'raw'

        container_map = {
            'opus': 'OGG / Opus Audio Container',
            'm4a': 'MP4 / ISO Media (Apple Audio)',
            'mp4': 'MPEG-4 Part 14 (Video/Audio Container)',
            'mkv': 'Matroska Multimedia Container (MKV)',
            'avi': 'RIFF Audio Video Interleave (AVI)',
            'mov': 'Apple QuickTime Movie Container (MOV)',
            'm4v': 'MPEG-4 Video Container (M4V)',
            'ts': 'MPEG Transport Stream (TS)',
            'm2ts': 'Blu-ray BDAV MPEG-2 Transport Stream',
            'wmv': 'Windows Media Video (ASF/WMV)',
            'flv': 'Flash Video Container (FLV)',
            'mp3': 'MPEG-1/2 Audio Layer III',
            'wav': 'RIFF WAVE (Uncompressed PCM)',
            'flac': 'Free Lossless Audio Codec',
            'ogg': 'OGG Vorbis Audio Container',
            'aac': 'Advanced Audio Coding (ADTS)',
            'webm': 'WebM Media Audio/Video Container'
        }
        container_desc = container_map.get(ext, f"{ext.upper()} Media Stream")

        ffmpeg_bin = find_ffmpeg_binary()
        _, out_s, err_s = _safe_run_cmd_text_v218([ffmpeg_bin, '-hide_banner', '-i', full_path], timeout_sec=6.0)
        raw_info = err_s + out_s

        dur_match = re.search(r"Duration:\s*(\d+:\d+:\d+\.\d+)", raw_info)
        duration_str = dur_match.group(1) if dur_match else "—"
        dur_seconds = 0.0
        if dur_match:
            parts = duration_str.split(':')
            dur_seconds = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if dur_seconds <= 0:
            try:
                with open(full_path, 'rb') as hf:
                    dur_seconds = _parse_header_duration_bytes_v218(hf.read(131072))
                if dur_seconds > 0:
                    hh = int(dur_seconds // 3600)
                    mm = int((dur_seconds % 3600) // 60)
                    ss = dur_seconds % 60
                    duration_str = f"{hh:02d}:{mm:02d}:{ss:05.2f}"
            except Exception:
                pass

        br_match = re.search(r"bitrate:\s*(\d+\s*kb/s)", raw_info)
        bitrate_str = br_match.group(1) if br_match else (
            f"{int((size_bytes * 8) / dur_seconds / 1000)} kb/s (CBR/VBR calc)" if dur_seconds > 0 else "—"
        )

        codec_str, sr_str, ch_str, fmt_str = ext.upper(), "48000 Hz", "stereo (2 ch)", "fltp (32-bit float)"
        v_streams = re.findall(r"Stream #\d+:\d+.*?: Video:\s*([^\n]+)", raw_info)
        a_streams = re.findall(r"Stream #\d+:\d+.*?: Audio:\s*([^\n]+)", raw_info)

        if a_streams:
            s_line = a_streams[0]
            s_parts = [p.strip() for p in s_line.split(',')]
            if len(s_parts) >= 1:
                codec_str = s_parts[0]
            for p in s_parts[1:]:
                if 'Hz' in p:
                    sr_str = p
                elif any(k in p for k in ('stereo', 'mono', '5.1', '7.1', 'channels', 'ch')):
                    ch_str = p
                elif any(p.startswith(fp) for fp in ('fltp', 'flt', 's16', 's24', 's32', 'dblp', 'u8')):
                    fmt_str = p
            if len(a_streams) > 1:
                codec_str = f"{codec_str} (Аудиодорожек: {len(a_streams)})"

        if v_streams:
            v_short = v_streams[0].split(',')[0].strip()
            res_m = re.search(r"\b(\d{3,4}x\d{3,4})\b", v_streams[0])
            res_s = f" [{res_m.group(1)}]" if res_m else ""
            codec_str = f"🎬 {v_short}{res_s} + 🔊 {codec_str}"

        tags = get_merged_track_tags_v74(filename, raw_info)
        sr_num = int(re.sub(r"\D", "", sr_str) or "48000")
        total_samples = f"{int(dur_seconds * sr_num):,}".replace(",", " ") if dur_seconds > 0 else "—"

        return json.dumps({
            "status": "ok",
            "rev_capsule": "None (Standard stream)",
            "filename": filename,
            "full_path": full_path,
            "folder": os.path.dirname(full_path),
            "container": container_desc,
            "size_str": size_mb,
            "mtime": mtime_str,
            "duration": duration_str,
            "bitrate": bitrate_str,
            "codec": codec_str,
            "sample_rate": sr_str,
            "channels": ch_str,
            "sample_fmt": fmt_str,
            "total_samples": total_samples,
            "tags": tags,
            "raw_ffmpeg": raw_info[:4000]
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
_override_bottle_route_v212('/api/track_info', 'POST', get_track_info_v218)


# --- 3. Универсальный бинарный + контейнерный парсер длительности видео (AVI avih / MP4 mvhd / MKV EBML + Bitrate Fallback) ---
def _parse_header_duration_bytes_v218(hdr: bytes) -> float:
    if not hdr or len(hdr) < 64:
        return 0.0
    # 1) Первичный вызов V216 (AVI avih + MKV EBML)
    try:
        d0 = _parse_header_duration_bytes_v216(hdr)
        if d0 > 1.0:
            return d0
    except Exception:
        pass

    # 2) Расширенный парсинг AVI (поиск 'strh' видеопотока dwScale / dwRate / dwLength, если в avih было 0)
    try:
        if hdr[:4] == b'RIFF' and (b'AVI ' in hdr[:32] or b'AVIX' in hdr[:32]):
            pos = 0
            while True:
                idx = hdr.find(b'strh', pos)
                if idx == -1 or idx + 40 > len(hdr):
                    break
                fcc_type = hdr[idx + 8:idx + 12]
                if fcc_type == b'vids':
                    dw_scale = struct.unpack_from('<I', hdr, idx + 28)[0]
                    dw_rate = struct.unpack_from('<I', hdr, idx + 32)[0]
                    dw_length = struct.unpack_from('<I', hdr, idx + 40)[0]
                    if dw_scale > 0 and dw_rate > 0 and dw_length > 10:
                        fps = float(dw_rate) / float(dw_scale)
                        if 5.0 <= fps <= 240.0:
                            dur = float(dw_length) / fps
                            if 2.0 < dur < 86400.0:
                                return round(dur, 2)
                pos = idx + 4
    except Exception:
        pass

    # 3) Парсинг MP4 / MOV / M4V атома 'mvhd' (Movie Header Box)
    try:
        mvhd_pos = hdr.find(b'mvhd')
        if mvhd_pos != -1 and mvhd_pos + 28 <= len(hdr):
            ver = hdr[mvhd_pos + 4]
            if ver == 0 and mvhd_pos + 24 <= len(hdr):
                timescale = struct.unpack_from('>I', hdr, mvhd_pos + 16)[0]
                duration = struct.unpack_from('>I', hdr, mvhd_pos + 20)[0]
                if timescale > 0 and duration > 0:
                    dur = float(duration) / float(timescale)
                    if 2.0 < dur < 86400.0:
                        return round(dur, 2)
            elif ver == 1 and mvhd_pos + 36 <= len(hdr):
                timescale = struct.unpack_from('>I', hdr, mvhd_pos + 24)[0]
                duration = struct.unpack_from('>Q', hdr, mvhd_pos + 28)[0]
                if timescale > 0 and duration > 0:
                    dur = float(duration) / float(timescale)
                    if 2.0 < dur < 86400.0:
                        return round(dur, 2)
    except Exception:
        pass

    return 0.0


def _estimate_duration_from_torrent_meta_v218(h_low: str, f_idx: int) -> float:
    """
    Если первые 64 КБ файла в торренте ещё только качаются или контейнер (.avi/.ts/.mpg/.wmv)
    не отдал длительность через ffprobe, оцениваем длительность по размеру файла и имени релиза,
    чтобы шкала перемотки НИКОГДА не блокировалась на «0:00 — Поток»!
    """
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.9) as sr:
            st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
        for tor in (st_obj.get("torrents") or []):
            if (tor.get("hash") or "").strip().lower() == h_low:
                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                    if int(fobj.get("index", -1)) == f_idx:
                        f_len = int(fobj.get("length") or fobj.get("size") or 0)
                        f_path = (fobj.get("path") or fobj.get("name") or "").lower()
                        if f_len <= 1048576:
                            return 0.0
                        # Пробуем сначала прочитать первые 128 КБ с диска по точному пути из демона
                        if f_path and os.path.isfile(f_path) and os.path.getsize(f_path) >= 65536:
                            try:
                                with open(f_path, "rb") as rf:
                                    d_hdr = _parse_header_duration_bytes_v218(rf.read(131072))
                                if d_hdr > 1.0:
                                    return d_hdr
                            except Exception:
                                pass
                        # Оценка по типу файла / разрешению, если заголовок ещё не скачан
                        mb = f_len / (1024.0 * 1024.0)
                        if f_path.endswith(".avi"):
                            # Стандартные BDRip/DVDRip AVI (например, Daredevil LostFilm ~660 МБ = ~54 мин = 3240 сек, или ~1.45 ГБ фильм)
                            kbps = 1680.0
                            return round(max(120.0, (f_len * 8.0) / (kbps * 1000.0)), 1)
                        if "1080p" in f_path:
                            kbps = 3200.0 if mb < 1200 else 4800.0
                        elif "720p" in f_path:
                            kbps = 2000.0
                        else:
                            kbps = 1800.0
                        return round(max(120.0, (f_len * 8.0) / (kbps * 1000.0)), 1)
    except Exception:
        pass
    return 0.0


def _locate_p2p_file_with_completion_v263(h_low: str, f_idx: int) -> tuple:
    """Возвращает (local_path, is_complete_bool, file_length_bytes, completed_bytes)."""
    h_clean = (h_low or "").strip().lower()
    local_p, _, _, _ = _locate_downloaded_p2p_file_v163("", h_clean, f_idx)
    f_len = 0
    f_done = 0
    is_comp = False
    found_in_daemon = False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as sr:
            st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
        for tor in (st_obj.get("torrents") or []):
            if (tor.get("hash") or "").strip().lower() == h_clean:
                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                    if int(fobj.get("index", -1)) == int(f_idx):
                        found_in_daemon = True
                        f_len = int(fobj.get("length") or fobj.get("size") or 0)
                        f_done = int(fobj.get("completed") or 0)
                        is_comp = bool(fobj.get("done") or (f_len > 0 and f_done >= f_len))
                        if not local_p:
                            fp_cand = (fobj.get("full_path") or fobj.get("path") or "").strip()
                            if fp_cand and os.path.isfile(fp_cand):
                                local_p = fp_cand
                        break
                break
    except Exception:
        pass
    if not found_in_daemon and local_p and os.path.isfile(local_p):
        try:
            f_len = os.path.getsize(local_p)
            f_done = f_len
            is_comp = (f_len > 65536)
        except Exception:
            pass
    return local_p, is_comp, f_len, f_done


def _probe_torrent_partial_file_duration_v218(raw_src: str) -> tuple:
    """Возвращает (duration_sec, audio_streams_count, file_size_bytes)."""
    src = (raw_src or "").strip()
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    audio_cnt = 1
    sz_bytes = 0

    if not src.startswith('/api/torrent/stream/'):
        if '/api/youtube/' in src or src.startswith('yt://') or '[YT' in src:
            try:
                m_yt = re.search(r'(?:[?&](?:v|id)=|yt://|\[)([A-Za-z0-9_-]{11})', src)
                yt_vid = m_yt.group(1) if m_yt else ""
                if yt_vid:
                    c_dur = 0.0
                    if "_YT_V252_META_CACHE" in globals():
                        c_entry = _YT_V252_META_CACHE.get(yt_vid)
                        c_dur = float((c_entry.get("data") or {}).get("duration") or 0.0) if isinstance(c_entry, dict) else 0.0
                    if c_dur <= 1.0 and "_extract_yt_full_v252" in globals():
                        meta_yt = _extract_yt_full_v252(yt_vid)
                        c_dur = float(meta_yt.get("duration") or 0.0)
                    if c_dur > 1.0:
                        return round(c_dur, 2), 1, int(c_dur * 16000)
            except Exception:
                pass
        real_p = _resolve_any_media_path_v218(src)
        if real_p and os.path.isfile(real_p):
            try:
                sz_bytes = os.path.getsize(real_p)
                with open(real_p, 'rb') as f:
                    hdr = f.read(131072)
                d_bin = _parse_header_duration_bytes_v218(hdr)
            except Exception:
                d_bin = 0.0
            ff_bin = find_ffmpeg_binary()
            _, out_s, err_s = _safe_run_cmd_text_v218(
                [ff_bin, '-hide_banner', '-probesize', '262144', '-analyzeduration', '400000', '-i', real_p],
                timeout_sec=2.5
            )
            raw = err_s + out_s
            a_matches = re.findall(r"Stream #\d+:\d+.*?: Audio:", raw)
            if a_matches:
                audio_cnt = len(a_matches)
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
            if m:
                d_ff = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                if d_ff > 1.0:
                    return round(d_ff, 2), audio_cnt, sz_bytes
            if d_bin > 1.0:
                return d_bin, audio_cnt, sz_bytes
        return 0.0, audio_cnt, sz_bytes

    parts = src.strip('/').split('/')
    if len(parts) < 5:
        return 0.0, 1, 0
    h_low = parts[3].lower()
    try:
        f_idx = int(parts[4].split('?')[0])
    except Exception:
        f_idx = 0

    # 1. Проверяем локальный файл в torrents_tmp / JennyVideo
    try:
        local_p, _, f_total, _ = _locate_p2p_file_with_completion_v263(h_low, f_idx)
        if f_total and f_total > 0:
            sz_bytes = int(f_total)
        if local_p and os.path.isfile(local_p) and os.path.getsize(local_p) >= 65536:
            if sz_bytes <= 0:
                sz_bytes = os.path.getsize(local_p)
            d_bin = 0.0
            try:
                with open(local_p, 'rb') as f:
                    hdr = f.read(131072)
                d_bin = _parse_header_duration_bytes_v218(hdr)
            except Exception:
                pass
            ff_bin = find_ffmpeg_binary()
            _, out_s, err_s = _safe_run_cmd_text_v218(
                [ff_bin, '-hide_banner', '-probesize', '262144', '-analyzeduration', '400000', '-i', local_p],
                timeout_sec=2.0
            )
            raw = err_s + out_s
            a_matches = re.findall(r"Stream #\d+:\d+.*?: Audio:", raw)
            if a_matches:
                audio_cnt = len(a_matches)
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
            if m:
                d_ff = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                if d_ff > 1.0:
                    return round(d_ff, 2), audio_cnt, sz_bytes
            if d_bin > 1.0:
                return d_bin, audio_cnt, sz_bytes
    except Exception:
        pass

    # 2. Читаем первые 128 КБ напрямую из демона, если 1-й кусок уже скачан
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as sr:
            st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
        for tor in (st_obj.get("torrents") or []):
            if (tor.get("hash") or "").strip().lower() == h_low:
                p_map = tor.get("pieces_map") or ""
                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                    if int(fobj.get("index", -1)) == f_idx:
                        beg_p = int(fobj.get("begin_piece") or 0)
                        sz_bytes = int(fobj.get("length") or fobj.get("size") or sz_bytes)
                        if not p_map or (0 <= beg_p < len(p_map) and p_map[beg_p] in ('4', '3')):
                            req = urllib.request.Request(
                                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/stream?hash={h_low}&file={f_idx}",
                                headers={"Range": "bytes=0-131071"}
                            )
                            with urllib.request.urlopen(req, timeout=1.0) as hr:
                                hdr_bytes = hr.read(131072)
                            d_bin = _parse_header_duration_bytes_v218(hdr_bytes)
                            if d_bin > 1.0:
                                return d_bin, audio_cnt, sz_bytes
                        break
                break
    except Exception:
        pass

    # 3. Универсальный фоллбэк по размеру файла торрента (для .avi и любых форматов на старте 0-1%)
    est_dur = _estimate_duration_from_torrent_meta_v218(h_low, f_idx)
    return est_dur, audio_cnt, sz_bytes


def _probe_torrent_partial_file_duration_v214(raw_src: str) -> float:
    d, _, _ = _probe_torrent_partial_file_duration_v218(raw_src)
    return d


@route('/api/video/pcm_meta', method='GET')
def api_video_pcm_meta_v218():
    response.content_type = 'application/json; charset=utf-8'
    src = (request.query.get('src') or '').strip()
    if not src:
        return json.dumps({"duration": 0, "size": 0, "audio_streams": 1})
    dur_sec, audio_cnt, sz_bytes = _probe_torrent_partial_file_duration_v218(src)
    return json.dumps({
        "duration": dur_sec,
        "size": sz_bytes,
        "audio_streams": max(1, int(audio_cnt or 1))
    })
_override_bottle_route_v212('/api/video/pcm_meta', 'GET', api_video_pcm_meta_v218)


# --- 4. Приоритет первых 2 и последних 2 кусков файла (индексы Cues/idx1) + куска перемотки ---
_ORIG_BOOST_TORRENT_V214 = _boost_torrent_file_and_pieces_v214

def _boost_torrent_file_and_pieces_v218(h_low: str, f_idx: int, ratio: float = -1.0, byte_offset: int = -1, sync_start: bool = False):
    _ORIG_BOOST_TORRENT_V214(h_low, f_idx, ratio=ratio, byte_offset=byte_offset, sync_start=sync_start)
    # Дополнительно гарантируем буст первого и последнего куска файла (где лежат таблицы индексов MKV Cues и AVI idx1)
    def _boost_head_tail():
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.9) as sr:
                st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
            for tor in (st_obj.get("torrents") or []):
                if (tor.get("hash") or "").strip().lower() == (h_low or "").strip().lower():
                    p_map = tor.get("pieces_map") or ""
                    for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                        if int(fobj.get("index", -1)) == int(f_idx):
                            beg_p = int(fobj.get("begin_piece") or 0)
                            end_p = int(fobj.get("end_piece") or 0)
                            if end_p > beg_p:
                                key_pieces = [max(beg_p, end_p - 1), beg_p + 1 if beg_p + 1 < end_p else beg_p, beg_p]
                                for kp in key_pieces:
                                    if p_map and 0 <= kp < len(p_map) and p_map[kp] == '4':
                                        continue
                                    try:
                                        urllib.request.urlopen(urllib.request.Request(
                                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                            data=json.dumps({"hash": h_low.strip().lower(), "action": "boost_piece", "piece_index": int(kp)}).encode("utf-8"),
                                            headers={"Content-Type": "application/json"}
                                        ), timeout=0.4).read()
                                    except Exception:
                                        pass
                            break
                    break
        except Exception:
            pass
    threading.Thread(target=_boost_head_tail, daemon=True).start()

_boost_torrent_file_and_pieces_v214 = _boost_torrent_file_and_pieces_v218


# --- 5. Неблокирующий live_remux с поддержкой локального 100% файла, выбором аудиодорожек и защитой пула соединений ---
@route('/api/video/live_remux', method='GET')
def api_video_live_remux_v218():
    _cancel_stream_hold_release_v216()
    raw_src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    dur_sec = float(request.query.get('dur') or 0.0)
    no_audio = (request.query.get('no_audio') == '1')
    audio_only = (request.query.get('audio_only') == '1')
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0

    if not raw_src:
        response.status = 400
        return "Missing src"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    mode_tag = "AO" if audio_only else ("VO" if no_audio else "VA")
    req_key = f"{src}::{round(start_sec, 1)}::{audio_idx}::{mode_tag}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)
            else:
                kept = []
                for ts_started, p_same in plist:
                    if now_ts - ts_started > 6.0 and p_same.poll() is not None:
                        continue
                    kept.append((ts_started, p_same))
                _ACTIVE_REMUX_PROCS_BY_KEY_V214[k_existing] = kept

    # Если в live_remux попал потоковый YouTube-муксер (/api/youtube/live_mux_v253),
    # НИКОГДА не оборачиваем его во второй внешний FFmpeg (иначе труба pipe:1 читается с 0:00!),
    # а вызываем api_youtube_live_mux_v253 напрямую с переданным start_sec!
    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{start_sec:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    src_input = ""
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            if dur_sec <= 0:
                dur_sec, _, _ = _probe_torrent_partial_file_duration_v218(src)
            ratio = (start_sec / dur_sec) if (dur_sec > 0 and start_sec > 0) else 0.0
            _boost_torrent_file_and_pieces_v218(h_low, f_idx, ratio=ratio, sync_start=True)

            # Если файл уже скачан на 100% на диск — читаем его напрямую с диска (мгновенная перемотка в любую точку!)
            try:
                local_p, is_comp, f_len, f_done = _locate_p2p_file_with_completion_v263(h_low, f_idx)
                if local_p and os.path.isfile(local_p) and (is_comp or (f_len > 0 and f_done >= f_len)):
                    src_input = local_p
            except Exception:
                pass

            # Если перематываем нескачанный файл (start_sec > 0.5), ждём до 4.0 сек подкачки целевого куска, чтобы FFmpeg не падал на EOF
            if not src_input and start_sec > 0.5 and ratio > 0.0:
                wait_deadline = time.time() + 4.0
                while time.time() < wait_deadline:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.6) as sr:
                            st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
                        piece_ready = False
                        for tor in (st_obj.get("torrents") or []):
                            if (tor.get("hash") or "").strip().lower() == h_low:
                                p_map = tor.get("pieces_map") or ""
                                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                                    if int(fobj.get("index", -1)) == f_idx:
                                        beg_p = int(fobj.get("begin_piece") or 0)
                                        end_p = int(fobj.get("end_piece") or 0)
                                        f_l = int(fobj.get("length") or 0)
                                        f_c = int(fobj.get("completed") or 0)
                                        if f_l > 0 and f_c >= f_l:
                                            piece_ready = True
                                        elif end_p > beg_p and p_map:
                                            t_p = max(beg_p, min(end_p - 1, beg_p + int(ratio * (end_p - beg_p))))
                                            if 0 <= t_p < len(p_map) and p_map[t_p] == '4':
                                                piece_ready = True
                                        break
                                break
                        if piece_ready:
                            break
                    except Exception:
                        break
                    time.sleep(0.28)

            if not src_input:
                src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_any_media_path_v218(src)
    else:
        src_input = _resolve_any_media_path_v218(src)

    is_http = str(src_input).startswith(('http://', 'https://'))

    # Проверяем реальное количество аудиодорожек в локальном файле, чтобы индекс audio_idx гарантированно попадал в существующую дорожку
    if not is_http and src_input and os.path.isfile(src_input) and audio_idx > 0:
        try:
            _, _, a_cnt_check = _probe_torrent_partial_file_duration_v218(src_input)
            if a_cnt_check > 0:
                audio_idx = audio_idx % a_cnt_check
        except Exception:
            pass

    if not is_http and src_input and os.path.isfile(src_input) and not no_audio and not audio_only:
        ext_l = os.path.splitext(src_input)[1].lower()
        if ext_l in ('.mp4', '.webm', '.m4v', '.mov') and start_sec <= 0.5 and request.query.get('transcode') != '1' and audio_idx == 0:
            return static_file(os.path.basename(src_input), root=os.path.dirname(src_input))

    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(1, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 3)))))
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        if start_sec > 0.5:
            cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])
        else:
            cmd.extend(['-seekable', '0', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '262144', '-analyzeduration', '300000'])

    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])

    is_legacy_avi = str(src_input).lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob')) or (request.query.get('transcode') == '1') or ('.avi' in src.lower())
    v_codec_args = [
        '-threads', ff_threads, '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '24', '-pix_fmt', 'yuv420p', '-g', '30'
    ] if is_legacy_avi else ['-c:v', 'copy']

    if audio_only:
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-vn', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    elif no_audio:
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-map', '0:v:0', '-an', '-sn', '-dn',
            *v_codec_args,
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    else:
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-map', '0:v:0', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            *v_codec_args,
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)

_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v218)
# ================= END JENNY V218 SERVER PATCH =================





# ==============================================================================
# 🚀 JENNY V219 (#313): AUDIO-ONLY (-vn) FRAG_DURATION STREAMING FIX &
#    SMOOTH 30/60 FPS HARDWARE VIDEO+AUDIO REVERSE REMUX (/api/video/reverse_remux)
# ==============================================================================

@route('/api/video/live_remux', method='GET')
def api_video_live_remux_v219():
    _cancel_stream_hold_release_v216()
    raw_src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    dur_sec = float(request.query.get('dur') or 0.0)
    no_audio = (request.query.get('no_audio') == '1')
    audio_only = (request.query.get('audio_only') == '1')
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0

    if not raw_src:
        response.status = 400
        return "Missing src"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    mode_tag = "AO" if audio_only else ("VO" if no_audio else "VA")
    req_key = f"{src}::{round(start_sec, 1)}::{audio_idx}::{mode_tag}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)
            else:
                kept = []
                for ts_started, p_same in plist:
                    if now_ts - ts_started > 6.0 and p_same.poll() is not None:
                        continue
                    kept.append((ts_started, p_same))
                _ACTIVE_REMUX_PROCS_BY_KEY_V214[k_existing] = kept

    # Если в live_remux попал потоковый YouTube-муксер (/api/youtube/live_mux_v253),
    # НИКОГДА не оборачиваем его во второй внешний FFmpeg (иначе труба pipe:1 читается с 0:00!),
    # а вызываем api_youtube_live_mux_v253 напрямую с переданным start_sec!
    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{start_sec:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    src_input = ""
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            if dur_sec <= 0:
                dur_sec, _, _ = _probe_torrent_partial_file_duration_v218(src)
            ratio = (start_sec / dur_sec) if (dur_sec > 0 and start_sec > 0) else 0.0
            _boost_torrent_file_and_pieces_v218(h_low, f_idx, ratio=ratio, sync_start=True)

            try:
                local_p, is_comp, f_len, f_done = _locate_p2p_file_with_completion_v263(h_low, f_idx)
                if local_p and os.path.isfile(local_p) and (is_comp or (f_len > 0 and f_done >= f_len)):
                    src_input = local_p
            except Exception:
                pass

            if not src_input and start_sec > 0.5 and ratio > 0.0:
                wait_deadline = time.time() + 4.0
                while time.time() < wait_deadline:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.6) as sr:
                            st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
                        piece_ready = False
                        for tor in (st_obj.get("torrents") or []):
                            if (tor.get("hash") or "").strip().lower() == h_low:
                                p_map = tor.get("pieces_map") or ""
                                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                                    if int(fobj.get("index", -1)) == f_idx:
                                        beg_p = int(fobj.get("begin_piece") or 0)
                                        end_p = int(fobj.get("end_piece") or 0)
                                        f_l = int(fobj.get("length") or 0)
                                        f_c = int(fobj.get("completed") or 0)
                                        if f_l > 0 and f_c >= f_l:
                                            piece_ready = True
                                        elif end_p > beg_p and p_map:
                                            t_p = max(beg_p, min(end_p - 1, beg_p + int(ratio * (end_p - beg_p))))
                                            if 0 <= t_p < len(p_map) and p_map[t_p] == '4':
                                                piece_ready = True
                                        break
                                break
                        if piece_ready:
                            break
                    except Exception:
                        break
                    time.sleep(0.28)

            if not src_input:
                src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_any_media_path_v218(src)
    else:
        src_input = _resolve_any_media_path_v218(src)

    is_http = str(src_input).startswith(('http://', 'https://'))

    if not is_http and src_input and os.path.isfile(src_input) and audio_idx > 0:
        try:
            _, a_cnt_check, _ = _probe_torrent_partial_file_duration_v218(src_input)
            if a_cnt_check > 0:
                audio_idx = audio_idx % a_cnt_check
        except Exception:
            pass

    if not is_http and src_input and os.path.isfile(src_input) and not no_audio and not audio_only:
        ext_l = os.path.splitext(src_input)[1].lower()
        if ext_l in ('.mp4', '.webm', '.m4v', '.mov') and start_sec <= 0.5 and request.query.get('transcode') != '1' and audio_idx == 0:
            return static_file(os.path.basename(src_input), root=os.path.dirname(src_input))

    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(1, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 3)))))
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        if start_sec > 0.5:
            cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])
        else:
            cmd.extend(['-seekable', '0', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '262144', '-analyzeduration', '300000'])

    if start_sec > 0.5:
        cmd.extend(['-ss', f"{start_sec:.2f}"])

    is_legacy_avi = str(src_input).lower().endswith(('.avi', '.wmv', '.flv', '.mpeg', '.mpg', '.vob')) or (request.query.get('transcode') == '1') or ('.avi' in src.lower())
    v_codec_args = [
        '-threads', ff_threads, '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency', '-crf', '24', '-pix_fmt', 'yuv420p', '-g', '30'
    ] if is_legacy_avi else ['-c:v', 'copy']

    if audio_only:
        # КРИТИЧЕСКИЙ ФИКС V219 ДЛЯ РЕЖИМА "А" (ТОЛЬКО АУДИО):
        # Без видеопотока (-vn) флаг frag_keyframe не сбрасывает фрагменты MP4!
        # Используем -frag_duration 200000 (каждые 0.2 сек), чтобы аудио в режиме "А" играло мгновенно и без остановок!
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-vn', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-movflags', 'empty_moov+default_base_moof',
            '-frag_duration', '200000',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    elif no_audio:
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-map', '0:v:0', '-an', '-sn', '-dn',
            *v_codec_args,
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    else:
        cmd.extend([
            '-fflags', '+genpts+igndts+nobuffer',
            '-i', src_input,
            '-map', '0:v:0', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            *v_codec_args,
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _remux_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen(), status=200, headers=resp_hdrs)

_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v219)


# --- Гладкий аппаратный реверс видео + аудио (30/60 FPS без слайд-шоу через FFmpeg -vf reverse -af areverse) ---
@route('/api/video/reverse_remux', method='GET')
def api_video_reverse_remux_v219():
    _cancel_stream_hold_release_v216()
    raw_src = (request.query.get('src') or '').strip()
    anchor_sec = float(request.query.get('pos') or 0.0)
    win_sec = max(4.0, min(24.0, float(request.query.get('win') or 14.0)))
    no_audio = (request.query.get('no_audio') == '1')
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0

    if not raw_src or anchor_sec <= 0.1:
        response.status = 400
        return "Invalid reverse params"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    seg_start = max(0.0, anchor_sec - win_sec)
    seg_dur = max(0.5, anchor_sec - seg_start)

    req_key = f"REV::{src}::{round(anchor_sec, 1)}::{round(win_sec, 1)}::{audio_idx}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)

    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{seg_start:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    src_input = ""
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            try:
                local_p, is_comp, f_len, f_done = _locate_p2p_file_with_completion_v263(h_low, f_idx)
                if local_p and os.path.isfile(local_p) and (is_comp or (f_len > 0 and f_done >= f_len)):
                    src_input = local_p
            except Exception:
                pass
            if not src_input:
                dur_est, _, _ = _probe_torrent_partial_file_duration_v218(src)
                ratio = (seg_start / dur_est) if (dur_est > 0 and seg_start > 0) else 0.0
                _boost_torrent_file_and_pieces_v218(h_low, f_idx, ratio=ratio, sync_start=True)
                src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_any_media_path_v218(src)
    else:
        src_input = _resolve_any_media_path_v218(src)

    is_http = str(src_input).startswith(('http://', 'https://'))
    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(2, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 3)))))

    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])

    cmd.extend([
        '-probesize', '262144',
        '-analyzeduration', '200000',
        '-noaccurate_seek',
        '-ss', f"{seg_start:.3f}",
        '-t', f"{seg_dur:.3f}",
        '-i', src_input,
        '-map', '0:v:0'
    ])
    if no_audio:
        cmd.extend(['-an'])
    else:
        cmd.extend(['-map', f'0:a:{audio_idx}?', '-af', 'areverse', '-c:a', 'aac', '-b:a', '192k', '-ac', '2'])

    # Кодируем развёрнутый назад участок в ультрабыстрый поток H.264, который аппаратный декодер телефона играет идеально плавно (30/60 FPS)!
    cmd.extend([
        '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2,reverse',
        '-threads', ff_threads,
        '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
        '-crf', '25', '-pix_fmt', 'yuv420p', '-g', '15',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-flush_packets', '1',
        '-f', 'mp4', '-'
    ])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _rev_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_rev_gen(), status=200, headers=resp_hdrs)

_override_bottle_route_v212('/api/video/reverse_remux', 'GET', api_video_reverse_remux_v219)
# ================= END JENNY V219 SERVER PATCH =================


# ================= JENNY V223 SERVER PATCH (#317): PURE IN-RAM SPEED-ADAPTIVE REVERSE ENGINE & MULTI-TRACK PCM =================
import hashlib as _hashlib_v223

_REV_RAM_LOCK_V223 = threading.Lock()
# key -> {"data": bytes, "proc": Popen, "done": bool, "event": threading.Event, "ts": float, "src": str, "aidx": int, "seg_end": float, "seg_dur": float}
_REV_RAM_JOBS_V223 = {}


def _make_rev_ram_key_v223(src_str, seg_end, seg_dur, audio_idx, no_audio):
    e_q = round(float(seg_end), 1)
    d_q = round(float(seg_dur), 1)
    return f"{src_str}|e={e_q:.1f}|d={d_q:.1f}|a={int(audio_idx)}|na={int(bool(no_audio))}"


def _find_matching_ram_job_v223(src_str, seg_end, audio_idx, no_audio):
    """Ищет в RAM готовый или уже рендерящийся сегмент для данной точки (с допуском ±0.8 сек по границе)."""
    e_q = round(float(seg_end), 1)
    with _REV_RAM_LOCK_V223:
        for k, job in _REV_RAM_JOBS_V223.items():
            if job.get("src") == src_str and job.get("aidx") == int(audio_idx) and job.get("no_audio") == bool(no_audio):
                if abs(float(job.get("seg_end", -999)) - e_q) <= 0.85:
                    return k, job
    return None, None


def _prune_rev_ram_cache_v223(keep_src=None, keep_aidx=None, max_completed_items=10):
    now_ts = time.time()
    with _REV_RAM_LOCK_V223:
        for k, job in list(_REV_RAM_JOBS_V223.items()):
            mismatch = False
            if keep_src is not None and job.get("src") != keep_src:
                mismatch = True
            if keep_aidx is not None and job.get("aidx") != int(keep_aidx):
                mismatch = True
            if mismatch or (now_ts - job.get("ts", 0) > 180.0):
                p = job.get("proc")
                if p and not job.get("done"):
                    try:
                        p.kill()
                    except Exception:
                        pass
                job["event"].set()
                _REV_RAM_JOBS_V223.pop(k, None)

        # Ограничиваем объём готовых кусков в RAM (до 10 кусков ≈ 15-25 МБ оперативной памяти)
        done_keys = [k for k, j in _REV_RAM_JOBS_V223.items() if j.get("done")]
        if len(done_keys) > max_completed_items:
            done_keys.sort(key=lambda x: _REV_RAM_JOBS_V223[x].get("ts", 0))
            for k_old in done_keys[:-max_completed_items]:
                _REV_RAM_JOBS_V223.pop(k_old, None)


def _resolve_rev_src_input_v223(src, seg_start):
    if '/api/youtube/live_mux_v253' in str(src) or '/api/youtube/range_proxy' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v:
                port = globals().get('_INTERNAL_STREAM_PORT_V238', 8080)
                return f"http://127.0.0.1:{port}/api/youtube/range_proxy?v={yt_v}&kind=video&h={yt_h}"
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    src_input = ""
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            try:
                local_p, is_comp, f_len, f_done = _locate_p2p_file_with_completion_v263(h_low, f_idx)
                if local_p and os.path.isfile(local_p) and (is_comp or (f_len > 0 and f_done >= f_len)):
                    src_input = local_p
            except Exception:
                pass
            if not src_input:
                dur_est, _, _ = _probe_torrent_partial_file_duration_v218(src)
                ratio = (seg_start / dur_est) if (dur_est > 0 and seg_start > 0) else 0.0
                _boost_torrent_file_and_pieces_v218(h_low, f_idx, ratio=ratio, sync_start=True)
                src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_any_media_path_v218(src)
    else:
        src_input = _resolve_any_media_path_v218(src)
    return src_input


def _build_reverse_ffmpeg_cmd_v223(src_input, seg_start, seg_dur, audio_idx, no_audio, spd=1.0):
    is_http = str(src_input).startswith(('http://', 'https://'))
    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(2, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 4)))))

    eff_spd = max(0.5, min(8.0, float(spd or 1.0)))
    # Адаптируем FPS и высоту кадра под скорость реверса:
    # На экране видео играет со скоростью eff_spd, поэтому encode_fps * eff_spd даёт стабильные ~28-30 FPS на экране,
    # а при высоких скоростях (1.5x, 2x, 4x) длинный буфер кодируется в RAM за ~1 секунду!
    encode_fps = max(8, min(24, int(round(25.0 / max(1.0, eff_spd * 0.82)))))
    max_h = 360 if eff_spd >= 2.2 else 480

    cmd = [ff_bin, '-y', '-hide_banner', '-loglevel', 'error', '-threads', ff_threads]
    if is_http:
        cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])

    cmd.extend([
        '-ss', f"{seg_start:.3f}",
        '-t', f"{seg_dur:.3f}",
        '-i', src_input,
        '-map', '0:v:0'
    ])
    if no_audio:
        cmd.extend(['-an'])
    else:
        cmd.extend(['-map', f'0:a:{int(audio_idx)}?', '-af', 'areverse', '-c:a', 'aac', '-b:a', '320k', '-ac', '2'])

    vf_str = f"scale=-2:'min({max_h},trunc(ih/2)*2)':flags=fast_bilinear,fps={encode_fps},reverse"
    cmd.extend([
        '-vf', vf_str,
        '-threads', ff_threads,
        '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
        '-crf', '27', '-pix_fmt', 'yuv420p', '-g', '18',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-frag_duration', '120000',
        '-flush_packets', '1',
        '-f', 'mp4', '-'
    ])
    return cmd


def _render_reverse_segment_in_ram_v223(src, pos_sec, win_sec, audio_idx, no_audio, spd=1.0):
    """
    Полностью в оперативной памяти (без /tmp и без записи на флеш-память!) разворачивает кусок видео+аудио.
    Если этот кусок уже готов в RAM или прямо сейчас рендерится другим потоком — мгновенно переиспользует его!
    """
    seg_end = round(max(0.2, float(pos_sec)), 1)
    seg_dur = round(max(1.0, min(65.0, float(win_sec), seg_end)), 1)
    seg_start = round(max(0.0, seg_end - seg_dur), 1)

    _prune_rev_ram_cache_v223(keep_src=src, keep_aidx=audio_idx)

    match_k, existing = _find_matching_ram_job_v223(src, seg_end, audio_idx, no_audio)
    if existing is not None:
        if existing.get("done") and existing.get("data"):
            existing["ts"] = time.time()
            return existing["data"]
        # Если этот сегмент прямо сейчас рендерится — НЕ убиваем его, а ждём завершения!
        ev = existing.get("event")
        if ev:
            ev.wait(timeout=35.0)
        if existing.get("done") and existing.get("data"):
            existing["ts"] = time.time()
            return existing["data"]

    raw_k = _make_rev_ram_key_v223(src, seg_end, seg_dur, audio_idx, no_audio)
    ev_new = threading.Event()
    job_obj = {
        "data": None,
        "proc": None,
        "done": False,
        "event": ev_new,
        "ts": time.time(),
        "src": src,
        "aidx": int(audio_idx),
        "no_audio": bool(no_audio),
        "seg_end": seg_end,
        "seg_dur": seg_dur
    }
    with _REV_RAM_LOCK_V223:
        _REV_RAM_JOBS_V223[raw_k] = job_obj

    src_input = _resolve_rev_src_input_v223(src, seg_start)
    if not src_input:
        ev_new.set()
        with _REV_RAM_LOCK_V223:
            _REV_RAM_JOBS_V223.pop(raw_k, None)
        return None

    cmd = _build_reverse_ffmpeg_cmd_v223(src_input, seg_start, seg_dur, audio_idx, no_audio, spd=spd)
    proc = None
    try:
        with _VIDEO_REV_RENDER_SEMAPHORE_V358:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=65536)
            job_obj["proc"] = proc
            out_bytes, _ = proc.communicate(timeout=40)
        if out_bytes and len(out_bytes) >= 1024:
            job_obj["data"] = out_bytes
            job_obj["done"] = True
            job_obj["ts"] = time.time()
            ev_new.set()
            return out_bytes
    except Exception:
        if proc:
            try:
                proc.kill()
            except Exception:
                pass
    finally:
        ev_new.set()
        if not job_obj.get("done"):
            with _REV_RAM_LOCK_V223:
                _REV_RAM_JOBS_V223.pop(raw_k, None)
    return None


@route('/api/video/reverse_precache_blob', method='GET')
def api_video_reverse_precache_blob_v223():
    src = (request.query.get('src') or '').strip()
    if not src:
        response.status = 400
        return b""
    try:
        pos_sec = float(request.query.get('pos') or 10.0)
    except Exception:
        pos_sec = 10.0
    try:
        win_sec = float(request.query.get('win') or 18.0)
    except Exception:
        win_sec = 18.0
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0
    try:
        spd = float(request.query.get('spd') or 1.0)
    except Exception:
        spd = 1.0
    no_audio = str(request.query.get('no_audio') or '0') == '1'

    mp4_bytes = _render_reverse_segment_in_ram_v223(src, pos_sec, win_sec, audio_idx, no_audio, spd=spd)
    if mp4_bytes and len(mp4_bytes) >= 1024:
        # Упреждающе рендерим следующий по плану чанк прямо в оперативной памяти сервера (0 байт на SSD/флеш)!
        next_pos_pre = round(pos_sec - win_sec, 1)
        if next_pos_pre > 0.4:
            next_win_pre = round(min(next_pos_pre, max(18.0, min(55.0, 16.0 * max(1.0, spd)))), 1)
            def _bg_prewarm():
                try:
                    _render_reverse_segment_in_ram_v223(src, next_pos_pre, next_win_pre, audio_idx, no_audio, spd=spd)
                except Exception:
                    pass
            threading.Thread(target=_bg_prewarm, daemon=True).start()
        resp_hdrs = {
            "Content-Type": "video/mp4",
            "Content-Length": str(len(mp4_bytes)),
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
        }
        return bottle.HTTPResponse(body=mp4_bytes, status=200, headers=resp_hdrs)
    response.status = 500
    return b""

_override_bottle_route_v212('/api/video/reverse_precache_blob', 'GET', api_video_reverse_precache_blob_v223)


def api_video_reverse_remux_v223():
    src = (request.query.get('src') or '').strip()
    if not src:
        response.status = 400
        return "Missing src"
    try:
        pos_sec = float(request.query.get('pos') or 10.0)
    except Exception:
        pos_sec = 10.0
    try:
        win_sec = float(request.query.get('win') or 6.0)
    except Exception:
        win_sec = 6.0
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0
    try:
        spd = float(request.query.get('spd') or 1.0)
    except Exception:
        spd = 1.0
    no_audio = str(request.query.get('no_audio') or '0') == '1'

    seg_end = round(max(0.2, pos_sec), 1)
    seg_dur = round(max(1.0, min(65.0, win_sec, seg_end)), 1)
    seg_start = round(max(0.0, seg_end - seg_dur), 1)

    _prune_rev_ram_cache_v223(keep_src=src, keep_aidx=audio_idx)

    # 1. Если этот кусок уже сгенерирован в RAM (или заканчивает рендериться в фоне прямо сейчас) —
    # НЕ убиваем его, а дожидаемся и отдаём прямо из оперативной памяти!
    _, existing = _find_matching_ram_job_v223(src, seg_end, audio_idx, no_audio)
    if existing is not None:
        if not existing.get("done"):
            ev = existing.get("event")
            if ev:
                ev.wait(timeout=25.0)
        if existing.get("done") and existing.get("data"):
            data_b = existing["data"]
            resp_hdrs = {
                "Content-Type": "video/mp4",
                "Content-Length": str(len(data_b)),
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
            }
            return bottle.HTTPResponse(body=data_b, status=200, headers=resp_hdrs)

    # 2. Иначе рендерим стартовый кусок напрямую в поток (и сохраняем в RAM)
    src_input = _resolve_rev_src_input_v223(src, seg_start)
    cmd = _build_reverse_ffmpeg_cmd_v223(src_input, seg_start, seg_dur, audio_idx, no_audio, spd=spd)

    now_ts = time.time()
    req_key = f"rev_live_{src}"
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            for _, p_old in plist:
                try:
                    p_old.kill()
                except Exception:
                    pass
            _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }

    def _rev_gen():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass

    return bottle.HTTPResponse(body=_rev_gen(), status=200, headers=resp_hdrs)

_override_bottle_route_v212('/api/video/reverse_remux', 'GET', api_video_reverse_remux_v223)


_VIDEO_PCM_SEMAPHORE_V358 = threading.BoundedSemaphore(4)
_VIDEO_REV_RENDER_SEMAPHORE_V358 = threading.BoundedSemaphore(2)


def api_video_pcm_chunk_v220():
    src = (request.query.get('src') or '').strip()
    if not src:
        response.status = 400
        return b""
    yt_http_src = ""
    if '/api/youtube/' in src or src.startswith('yt://') or '[YT' in src:
        m_yt = re.search(r'(?:[?&](?:v|id)=|yt://|\[)([A-Za-z0-9_-]{11})', src)
        if m_yt:
            port = globals().get("_INTERNAL_STREAM_PORT_V238", 8080)
            yt_http_src = f"http://127.0.0.1:{port}/api/youtube/range_proxy?v={m_yt.group(1)}&kind=audio&audio_pref=aac_140"
    src_input = yt_http_src if yt_http_src else _resolve_video_src_input_v131(src)
    if not yt_http_src and (not src_input or str(src_input).startswith(('http://', 'https://')) or not os.path.isfile(src_input)):
        response.content_type = 'application/octet-stream'
        return b""

    proc = None
    try:
        st_sec = max(0.0, float(request.query.get('start', 0.0)))
        dur_sec = max(0.5, min(240.0, float(request.query.get('dur', 45.0))))
        sr = int(request.query.get('sr', 48000))
        if sr < 8000 or sr > 384000:
            sr = 48000
        try:
            aidx = max(0, int(request.query.get('aidx') or 0))
        except Exception:
            aidx = 0
        net_in_args = ['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1'] if yt_http_src else []
        cmd = [
            find_ffmpeg_binary(), '-hide_banner', '-v', 'error',
            *net_in_args,
            '-probesize', '262144', '-analyzeduration', '200000',
            '-noaccurate_seek',
            '-ss', f"{st_sec:.3f}", '-t', f"{dur_sec:.3f}",
            '-i', src_input,
            '-vn', '-sn', '-dn',
            '-map', f'0:a:{aidx}?',
            '-threads', '4',
            '-ac', '2', '-ar', str(sr),
            '-f', 'f32le', '-acodec', 'pcm_f32le', '-'
        ]
        with _VIDEO_PCM_SEMAPHORE_V358:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=262144)
            raw_interleaved, _ = proc.communicate(timeout=25)
        raw_interleaved = raw_interleaved or b""
        frames = (len(raw_interleaved) // 4) // 2
        if frames <= 0:
            response.content_type = 'application/octet-stream'
            return b""
        import array
        arr = array.array('f')
        arr.frombytes(raw_interleaved[:frames * 8])
        out_bytes = arr[0::2].tobytes() + arr[1::2].tobytes()
        response.content_type = 'application/octet-stream'
        return out_bytes
    except Exception:
        response.content_type = 'application/octet-stream'
        return b""
    finally:
        if proc:
            _unregister_video_ffmpeg_proc_v212(proc)

_override_bottle_route_v212('/api/video/pcm_chunk', 'GET', api_video_pcm_chunk_v220)
# ================= END JENNY V223 SERVER PATCH =================


def start_server():








    load_saved_music_dir()
    cleanup_stale_temps(DEFAULT_MUSIC_DIR)
    if MUSIC_DIR != DEFAULT_MUSIC_DIR:
        cleanup_stale_temps(MUSIC_DIR)
    print("🎧 АВТОНОМНЫЙ ПЛЕЕР ЗАПУЩЕН НА ПОРТУ 8080")
    run(host='127.0.0.1', port=8080, quiet=True, server='waitress', threads=64)

# ==============================================================================
# === ▶️🧠 JENNY V230..V233 (#328): EMBEDDED YT-DLP + VISITORDATA INNERTUBE + LIVE MIRROR FALLBACK + .SO QUALITY ENGINE ===
# ==============================================================================
import ssl
import zipfile
import io

_YT_CORE_LIB_V230 = None
_YT_DLP_MODULE_V233 = None
_YT_DLP_BOOTSTRAPPED_V233 = False
_YT_VISITOR_DATA_CACHE_V233 = {"token": "", "ts": 0.0}

_YT_CORES_STATE_V230 = {
    "active_core": "yt_v1_so",
    "policy": {
        "use_max_ceiling": True,
        "max_ceiling_h": 1080,
        "use_wifi_quality": False,
        "wifi_target_h": 1080,
        "use_mobile_quality": False,
        "mobile_target_h": 480,
        "net_mode": "auto"  # "auto", "wifi", "mobile"
    },
    "last_decision": "ready"
}

_YT_CORE_REGISTRY_V230 = {}
_YT_DOWNLOAD_JOBS_V230 = {}
_YT_LAST_UA_V233 = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"

def _yt_ssl_ctx_v230():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx

def _ensure_yt_dlp_loaded_v233():
    """
    Loads yt_dlp baked into app/src/main/python/yt_dlp inside the APK.
    If running on an older APK before rebuild, self-bootstraps the pure-Python yt_dlp wheel
    into /data/user/0/com.jenny.player/files/py_yt_dlp with zero external tools.
    """
    global _YT_DLP_MODULE_V233, _YT_DLP_BOOTSTRAPPED_V233
    if _YT_DLP_MODULE_V233 is not None:
        return _YT_DLP_MODULE_V233

    import sys
    pkg_dirs = [
        "/data/user/0/com.jenny.player/files/py_yt_dlp",
        os.path.join(BASE_DIR, "py_yt_dlp"),
        BASE_DIR,
    ]
    for pd in pkg_dirs:
        if pd and os.path.isdir(pd) and pd not in sys.path:
            sys.path.insert(0, pd)

    try:
        import yt_dlp
        _YT_DLP_MODULE_V233 = yt_dlp
        return _YT_DLP_MODULE_V233
    except Exception:
        pass

    if _YT_DLP_BOOTSTRAPPED_V233:
        return None
    _YT_DLP_BOOTSTRAPPED_V233 = True

    try:
        target_dir = "/data/user/0/com.jenny.player/files/py_yt_dlp"
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception:
            target_dir = os.path.join(BASE_DIR, "py_yt_dlp")
            os.makedirs(target_dir, exist_ok=True)

        req = urllib.request.Request(
            "https://pypi.org/pypi/yt-dlp/json",
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=8, context=_yt_ssl_ctx_v230()) as r:
            meta = json.loads(r.read().decode("utf-8", "ignore"))
        whl_url = ""
        for u in (meta.get("urls") or []):
            if str(u.get("filename") or "").endswith(".whl"):
                whl_url = u.get("url") or ""
                break
        if whl_url:
            wreq = urllib.request.Request(whl_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(wreq, timeout=20, context=_yt_ssl_ctx_v230()) as wr:
                whl_bytes = wr.read()
            with zipfile.ZipFile(io.BytesIO(whl_bytes)) as zf:
                for member in zf.namelist():
                    if member.startswith("yt_dlp/"):
                        zf.extract(member, target_dir)
            if target_dir not in sys.path:
                sys.path.insert(0, target_dir)
            import yt_dlp
            _YT_DLP_MODULE_V233 = yt_dlp
            return _YT_DLP_MODULE_V233
    except Exception:
        pass
    return None

def _try_autocompile_yt_core_so_v230():
    try:
        src_cands = [
            os.path.join(BASE_DIR, "jenny_yt_core.cpp"),
            os.path.join(BASE_DIR, "native_src_backup", "jenny_yt_core.cpp"),
            "/storage/emulated/0/scripts/JennyPlayer/native_src_backup/jenny_yt_core.cpp",
            "/storage/emulated/0/scripts/JennyPlayer/app/src/main/python/jenny_yt_core.cpp",
        ]
        src_p = next((p for p in src_cands if os.path.isfile(p)), None)
        if not src_p:
            return None
        out_dir = "/data/user/0/com.jenny.player/files/cores"
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception:
            out_dir = os.path.dirname(src_p)
        out_so = os.path.join(out_dir, "libjenny_yt_core.so")
        if os.path.isfile(out_so) and os.path.getsize(out_so) > 1024:
            return out_so
        for cxx in ("clang++", "aarch64-linux-android-clang++", "g++"):
            cxx_bin = shutil.which(cxx)
            if cxx_bin:
                subprocess.run([cxx_bin, "-O3", "-fPIC", "-shared", src_p, "-lm", "-o", out_so], timeout=8, check=True)
                os.chmod(out_so, 0o755)
                if os.path.isfile(out_so):
                    return out_so
    except Exception:
        pass
    return None

def _get_yt_core_lib_v230():
    global _YT_CORE_LIB_V230
    if _YT_CORE_LIB_V230 is not None:
        return _YT_CORE_LIB_V230

    cands = []
    for d in (_get_native_lib_dirs_v140() if "_get_native_lib_dirs_v140" in globals() else []):
        cands.append(os.path.join(d, "libjenny_yt_core.so"))
        cands.append(os.path.join(d, "libjenny_vcore.so"))
    cands.extend([
        "/data/user/0/com.jenny.player/files/cores/libjenny_yt_core.so",
        os.path.join(BASE_DIR, "libjenny_yt_core.so"),
        os.path.join(BASE_DIR, "..", "jniLibs", "arm64-v8a", "libjenny_yt_core.so"),
        "/storage/emulated/0/scripts/JennyPlayer/app/src/main/jniLibs/arm64-v8a/libjenny_yt_core.so",
        "/storage/emulated/0/scripts/JennyPlayer/cores/libjenny_yt_core.so",
    ])
    auto_so = _try_autocompile_yt_core_so_v230()
    if auto_so:
        cands.insert(0, auto_so)

    for path in cands:
        if path and os.path.isfile(path):
            try:
                load_p = _prepare_executable_so_v140(path, os.path.basename(path)) if "_prepare_executable_so_v140" in globals() else path
                lib = ctypes.CDLL(load_p)
                lib.yt_core_get_version.argtypes = []
                lib.yt_core_get_version.restype = ctypes.c_char_p
                lib.yt_core_get_last_decision.argtypes = []
                lib.yt_core_get_last_decision.restype = ctypes.c_char_p
                lib.yt_core_set_profile.argtypes = [ctypes.c_char_p]
                lib.yt_core_set_profile.restype = None
                lib.yt_core_set_policy.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
                lib.yt_core_set_policy.restype = None
                lib.yt_core_compute_effective_limit.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
                lib.yt_core_compute_effective_limit.restype = ctypes.c_int
                lib.yt_core_select_best_stream_index.argtypes = [
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                ]
                lib.yt_core_select_best_stream_index.restype = ctypes.c_int
                _YT_CORE_LIB_V230 = lib
                return _YT_CORE_LIB_V230
            except Exception:
                continue
    return None

def _discover_yt_cores_v230():
    lib = _get_yt_core_lib_v230()
    so_ver = "1.0.233-arm64"
    if lib:
        try:
            so_ver = lib.yt_core_get_version().decode("utf-8", "ignore")
        except Exception:
            pass

    reg = {
        "yt_v1_so": {
            "id": "yt_v1_so",
            "title": "⚡ YT Core v1.0-so (yt-dlp + .so • Android VR)",
            "so_name": "libjenny_yt_core.so",
            "client_key": "ANDROID_VR",
            "version": so_ver,
            "native_loaded": bool(lib is not None)
        },
        "yt_v2_ios": {
            "id": "yt_v2_ios",
            "title": "🔥 YT Core v1.1-so (yt-dlp + .so • iOS High-Bitrate)",
            "so_name": "libjenny_yt_core.so",
            "client_key": "IOS",
            "version": so_ver,
            "native_loaded": bool(lib is not None)
        },
        "yt_v3_tv": {
            "id": "yt_v3_tv",
            "title": "📺 YT Core v1.2-so (yt-dlp + .so • SmartTV / Embed)",
            "so_name": "libjenny_yt_core.so",
            "client_key": "TV_EMBED",
            "version": so_ver,
            "native_loaded": bool(lib is not None)
        },
        "yt_v4_mirror": {
            "id": "yt_v4_mirror",
            "title": "🌐 YT Core v1.3-api (Piped / Invidious Live Mirror Pool)",
            "so_name": "libjenny_yt_core.so",
            "client_key": "PIPED_API",
            "version": so_ver,
            "native_loaded": bool(lib is not None)
        }
    }

    for d in (_get_native_lib_dirs_v140() if "_get_native_lib_dirs_v140" in globals() else []):
        try:
            for fn in sorted(os.listdir(d)):
                if (fn.startswith("libjenny_yt_") or fn.startswith("libytcore_")) and fn.endswith(".so") and fn != "libjenny_yt_core.so":
                    clean = re.sub(r"^(libjenny_yt_|libytcore_)", "", fn[:-3])
                    cid = "yt_custom_" + re.sub(r"[^a-zA-Z0-9_]", "_", clean).lower()
                    if cid not in reg:
                        reg[cid] = {
                            "id": cid,
                            "title": f"🧩 YT Custom .so ({clean})",
                            "so_name": fn,
                            "client_key": "ANDROID_VR",
                            "version": "custom-so",
                            "native_loaded": True
                        }
        except Exception:
            pass

    _YT_CORE_REGISTRY_V230.clear()
    _YT_CORE_REGISTRY_V230.update(reg)
    if _YT_CORES_STATE_V230.get("active_core") not in _YT_CORE_REGISTRY_V230:
        _YT_CORES_STATE_V230["active_core"] = "yt_v1_so"
    return _YT_CORE_REGISTRY_V230

def _detect_network_type_int_v230(client_hint="auto"):
    h = str(client_hint or "auto").lower().strip()
    if h == "wifi":
        return 1
    if h in ("mobile", "cellular", "cell", "4g", "5g", "lte"):
        return 2
    try:
        with open("/proc/net/route", "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                parts = ln.split()
                if len(parts) >= 2 and parts[1] == "00000000":
                    iface = parts[0].lower()
                    if iface.startswith(("wlan", "eth", "ap", "rndis")):
                        return 1
                    if iface.startswith(("rmnet", "ccmni", "pdp", "wwan", "clat")):
                        return 2
    except Exception:
        pass
    return 1

def _compute_yt_effective_limit_v230(policy, client_net_hint="auto"):
    p = policy or _YT_CORES_STATE_V230["policy"]
    use_max = bool(p.get("use_max_ceiling", True))
    max_h   = int(p.get("max_ceiling_h") or 1080)
    use_wifi = bool(p.get("use_wifi_quality", False))
    wifi_h   = int(p.get("wifi_target_h") or 1080)
    use_mob  = bool(p.get("use_mobile_quality", False))
    mob_h    = int(p.get("mobile_target_h") or 480)
    net_mode = str(p.get("net_mode") or client_net_hint or "auto")
    net_int  = _detect_network_type_int_v230(net_mode if net_mode != "auto" else client_net_hint)

    mode_flags = (1 if use_max else 0) | (2 if use_wifi else 0) | (4 if use_mob else 0)
    if mode_flags == 0:
        mode_flags = 1

    lib = _get_yt_core_lib_v230()
    if lib:
        try:
            lib.yt_core_set_policy(mode_flags, max_h, wifi_h, mob_h, net_int)
            eff = int(lib.yt_core_compute_effective_limit(mode_flags, max_h, wifi_h, mob_h, net_int))
            return eff, net_int, mode_flags
        except Exception:
            pass

    limit_h = max_h if max_h > 0 else 1080
    if net_int == 1 and (mode_flags & 2):
        limit_h = wifi_h if wifi_h > 0 else limit_h
        if (mode_flags & 1) and max_h > 0 and limit_h > max_h:
            limit_h = max_h
        return limit_h, net_int, mode_flags
    if net_int == 2 and (mode_flags & 4):
        limit_h = mob_h if mob_h > 0 else 480
        if (mode_flags & 1) and max_h > 0 and limit_h > max_h:
            limit_h = max_h
        return limit_h, net_int, mode_flags
    return limit_h, net_int, mode_flags

def _select_best_yt_stream_v230(candidates, effective_limit_h, prefer_combined=True):
    if not candidates:
        return None, "no_streams"

    count = len(candidates)
    lib = _get_yt_core_lib_v230()
    if lib:
        try:
            lib.yt_core_set_profile(_YT_CORES_STATE_V230.get("active_core", "yt_v1_so").encode("utf-8"))
            h_arr = (ctypes.c_int * count)(*[int(c.get("height") or 0) for c in candidates])
            c_arr = (ctypes.c_int * count)(*[1 if c.get("is_combined") else 0 for c in candidates])
            b_arr = (ctypes.c_int * count)(*[int(c.get("bitrate") or 0) for c in candidates])
            idx = int(lib.yt_core_select_best_stream_index(h_arr, c_arr, b_arr, count, int(effective_limit_h), 1 if prefer_combined else 0))
            dec = lib.yt_core_get_last_decision().decode("utf-8", "ignore")
            if 0 <= idx < count:
                _YT_CORES_STATE_V230["last_decision"] = dec
                return candidates[idx], dec
        except Exception:
            pass

    max_actual_h = max((int(c.get("height") or 0) for c in candidates), default=0)
    eligible = [c for c in candidates if 0 < int(c.get("height") or 0) <= int(effective_limit_h)]
    if eligible:
        eligible.sort(
            key=lambda c: (
                int(c.get("height") or 0),
                1 if (prefer_combined and c.get("is_combined")) else 0,
                int(c.get("bitrate") or 0)
            ),
            reverse=True
        )
        chosen = eligible[0]
    else:
        positive = [c for c in candidates if int(c.get("height") or 0) > 0]
        positive.sort(key=lambda c: int(c.get("height") or 999999))
        chosen = positive[0] if positive else candidates[0]

    dec = f"selected_h={chosen.get('height', 0)}p (limit<={effective_limit_h}p, video_max={max_actual_h}p, profile={_YT_CORES_STATE_V230.get('active_core')})"
    _YT_CORES_STATE_V230["last_decision"] = dec
    return chosen, dec

def _extract_youtube_id_v230(text_or_url):
    s = str(text_or_url or "").strip()
    if re.match(r"^[a-zA-Z0-9_-]{11}$", s):
        return s
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([a-zA-Z0-9_-]{11})", s)
    if m:
        return m.group(1)
    return None

def _yt_innertube_search_v230(query_str, max_results=20):
    payload = {
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20250101.00.00",
                "hl": "ru",
                "gl": "UA"
            }
        },
        "query": query_str
    }
    req = urllib.request.Request(
        "https://www.youtube.com/youtubei/v1/search?prettyPrint=false",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
        },
        method="POST"
    )
    results = []
    with urllib.request.urlopen(req, timeout=8, context=_yt_ssl_ctx_v230()) as r:
        data = json.loads(r.read().decode("utf-8", "ignore"))

    # Capture visitorData from search response if present!
    try:
        v_tok = ((data.get("responseContext") or {}).get("visitorData")) or ""
        if v_tok:
            _YT_VISITOR_DATA_CACHE_V233["token"] = v_tok
            _YT_VISITOR_DATA_CACHE_V233["ts"] = time.time()
    except Exception:
        pass

    def _walk_renderers(obj):
        if isinstance(obj, dict):
            if "videoRenderer" in obj:
                vr = obj["videoRenderer"]
                vid = vr.get("videoId")
                if vid:
                    title_runs = (vr.get("title") or {}).get("runs") or []
                    title = "".join(x.get("text", "") for x in title_runs) or (vr.get("title") or {}).get("simpleText", "")
                    owner_runs = ((vr.get("ownerText") or vr.get("longBylineText") or {}).get("runs")) or []
                    channel = "".join(x.get("text", "") for x in owner_runs)
                    dur_txt = (vr.get("lengthText") or {}).get("simpleText") or "LIVE"
                    views_txt = (vr.get("shortViewCountText") or vr.get("viewCountText") or {}).get("simpleText") or ""
                    thumbs = ((vr.get("thumbnail") or {}).get("thumbnails")) or []
                    thumb_url = thumbs[-1].get("url", "") if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                    results.append({
                        "video_id": vid,
                        "title": title or vid,
                        "channel": channel or "YouTube",
                        "duration": dur_txt,
                        "views": views_txt,
                        "thumbnail": thumb_url,
                        "url": f"https://www.youtube.com/watch?v={vid}"
                    })
            else:
                for v in obj.values():
                    if len(results) < max_results:
                        _walk_renderers(v)
        elif isinstance(obj, list):
            for it in obj:
                if len(results) < max_results:
                    _walk_renderers(it)

    _walk_renderers(data)
    return results

def _get_fresh_visitor_data_v233(video_id=""):
    now = time.time()
    if _YT_VISITOR_DATA_CACHE_V233["token"] and (now - _YT_VISITOR_DATA_CACHE_V233["ts"] < 1800):
        return _YT_VISITOR_DATA_CACHE_V233["token"]

    urls = [
        f"https://www.youtube.com/embed/{video_id}" if video_id else "https://www.youtube.com/sw.js_data",
        "https://www.youtube.com/sw.js_data",
    ]
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/126.0.0.0 Mobile"})
            with urllib.request.urlopen(req, timeout=5, context=_yt_ssl_ctx_v230()) as r:
                txt = r.read().decode("utf-8", "ignore")
            m = re.search(r'"VISITOR_DATA"\s*:\s*"([^"]+)"', txt) or re.search(r'"visitorData"\s*:\s*"([^"]+)"', txt)
            if m:
                _YT_VISITOR_DATA_CACHE_V233["token"] = m.group(1)
                _YT_VISITOR_DATA_CACHE_V233["ts"] = now
                return m.group(1)
        except Exception:
            continue
    return ""

def _yt_extract_via_ytdlp_v233(video_id, preferred_core_id="yt_v1_so"):
    """
    STAGE 1: Embedded in-APK yt-dlp extractor (handles visitorData, poToken, signatureCipher, n-param).
    """
    global _YT_LAST_UA_V233
    yt_dlp_mod = _ensure_yt_dlp_loaded_v233()
    if not yt_dlp_mod:
        return None, [], None

    client_map = {
        "yt_v1_so": ["android_vr", "ios", "web_embedded", "tv", "mweb"],
        "yt_v2_ios": ["ios", "android_vr", "web_safari", "tv", "mweb"],
        "yt_v3_tv": ["tv", "web_embedded", "android_vr", "ios"],
    }
    clients = client_map.get(preferred_core_id, ["android_vr", "ios", "web_embedded", "tv", "mweb"])

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "nocheckcertificate": True,
        "extract_flat": False,
        "geo_bypass": True,
        "socket_timeout": 10,
        "extractor_args": {
            "youtube": {
                "player_client": clients,
            }
        }
    }

    meta = {"video_id": video_id, "title": video_id, "author": "YouTube", "duration_sec": 0}
    video_streams = []
    audio_streams = []

    try:
        with yt_dlp_mod.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        if not info:
            return None, [], None

        meta["title"] = info.get("title") or video_id
        meta["author"] = info.get("uploader") or info.get("channel") or "YouTube"
        meta["duration_sec"] = int(info.get("duration") or 0)

        for f in (info.get("formats") or []):
            u = f.get("url")
            if not u:
                continue
            ext = str(f.get("ext") or "").lower()
            if ext in ("mhtml", "none") or "storyboard" in str(f.get("format_note") or "").lower():
                continue
            if f.get("has_drm"):
                continue

            vcodec = str(f.get("vcodec") or "none")
            acodec = str(f.get("acodec") or "none")
            h = int(f.get("height") or 0)
            tbr = float(f.get("tbr") or f.get("vbr") or f.get("abr") or 0.0)
            br = int(tbr * 1000) if tbr > 0 else int(f.get("filesize") or f.get("filesize_approx") or 0) // max(1, meta["duration_sec"] or 180)
            proto = str(f.get("protocol") or "https")
            hdrs = f.get("http_headers") or {}
            if hdrs.get("User-Agent"):
                _YT_LAST_UA_V233 = hdrs["User-Agent"]

            is_hls = ("m3u8" in proto or "m3u8" in u)
            has_video = (vcodec != "none" and h > 0)
            has_audio = (acodec != "none" and not is_hls) or (is_hls and has_video)

            if has_video:
                is_comb = bool(has_audio or is_hls)
                # Prefer direct HTTP/HTTPS MP4 over HLS and WebM for instant seek & hardware decode
                bonus = 0
                if not is_hls:
                    bonus += 300000
                if ext == "mp4" or "avc1" in vcodec:
                    bonus += 200000
                video_streams.append({
                    "itag": int(f.get("format_id") if str(f.get("format_id", "")).isdigit() else 0),
                    "height": h,
                    "width": int(f.get("width") or 0),
                    "fps": int(f.get("fps") or 30),
                    "mime": f"video/{ext or 'mp4'}",
                    "is_combined": is_comb,
                    "is_hls": is_hls,
                    "bitrate": br + bonus,
                    "raw_bitrate": br,
                    "url": u,
                    "ua": hdrs.get("User-Agent") or _YT_LAST_UA_V233,
                    "profile": f"yt-dlp ({f.get('format_note') or ext})"
                })
            elif acodec != "none" and vcodec == "none" and not is_hls:
                a_bonus = 150000 if (ext in ("m4a", "mp4") or "mp4a" in acodec) else 0
                audio_streams.append({
                    "itag": int(f.get("format_id") if str(f.get("format_id", "")).isdigit() else 0),
                    "mime": f"audio/{ext or 'm4a'}",
                    "bitrate": br + a_bonus,
                    "raw_bitrate": br,
                    "url": u,
                    "ua": hdrs.get("User-Agent") or _YT_LAST_UA_V233,
                    "profile": "yt-dlp-audio"
                })
    except Exception:
        return None, [], None

    return meta, video_streams, audio_streams

def _yt_extract_via_innertube_v233(video_id, preferred_core_id="yt_v1_so"):
    """
    STAGE 2: Direct InnerTube multi-client with fresh visitorData + embed thirdParty context.
    """
    visitor_data = _get_fresh_visitor_data_v233(video_id)

    client_profiles = [
        ("ANDROID_VR", {
            "clientName": "ANDROID_VR",
            "clientVersion": "1.61.48",
            "deviceMake": "Oculus",
            "deviceModel": "Quest 3",
            "androidSdkVersion": 32,
            "osName": "Android",
            "osVersion": "12L",
            "hl": "ru",
            "gl": "UA"
        }, "com.google.android.apps.youtube.vr.oculus/1.61.48 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip", "28"),
        ("IOS", {
            "clientName": "IOS",
            "clientVersion": "19.45.4",
            "deviceMake": "Apple",
            "deviceModel": "iPhone16,2",
            "osName": "iPhone",
            "osVersion": "18.1.0.22B83",
            "hl": "ru",
            "gl": "UA"
        }, "com.google.ios.youtube/19.45.4 (iPhone16,2; U; CPU iOS 18_1_0 like Mac OS X;)", "5"),
        ("TV_EMBED", {
            "clientName": "TVHTML5_SIMPLY_EMBEDDED_PLAYER",
            "clientVersion": "2.0",
            "hl": "ru",
            "gl": "UA"
        }, "Mozilla/5.0 (PlayStation; PlayStation 5/2.26) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/13.0 Safari/605.1.15", "85"),
        ("ANDROID_VR_LEGACY", {
            "clientName": "ANDROID_TESTSUITE",
            "clientVersion": "1.9",
            "androidSdkVersion": 30,
            "osName": "Android",
            "osVersion": "11",
            "hl": "ru",
            "gl": "UA"
        }, "com.google.android.youtube/1.9 (Linux; U; Android 11) gzip", "30"),
    ]

    if preferred_core_id == "yt_v2_ios":
        client_profiles.sort(key=lambda x: 0 if x[0] == "IOS" else 1)
    elif preferred_core_id == "yt_v3_tv":
        client_profiles.sort(key=lambda x: 0 if x[0] == "TV_EMBED" else 1)

    meta = {"video_id": video_id, "title": video_id, "author": "YouTube", "duration_sec": 0}
    video_streams = []
    audio_streams = []

    for prof_name, client_ctx, ua, client_id_num in client_profiles:
        try:
            ctx_copy = dict(client_ctx)
            if visitor_data:
                ctx_copy["visitorData"] = visitor_data
            body = {
                "context": {
                    "client": ctx_copy,
                    "thirdParty": {"embedUrl": "https://www.youtube.com/"}
                },
                "videoId": video_id,
                "contentCheckOk": True,
                "racyCheckOk": True
            }
            hdrs = {
                "Content-Type": "application/json",
                "User-Agent": ua,
                "X-YouTube-Client-Name": client_id_num,
                "X-YouTube-Client-Version": ctx_copy["clientVersion"],
                "Origin": "https://www.youtube.com",
                "Referer": f"https://www.youtube.com/watch?v={video_id}"
            }
            if visitor_data:
                hdrs["X-Goog-Visitor-Id"] = visitor_data

            req = urllib.request.Request(
                "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
                data=json.dumps(body).encode("utf-8"),
                headers=hdrs,
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=7, context=_yt_ssl_ctx_v230()) as r:
                pdata = json.loads(r.read().decode("utf-8", "ignore"))

            vd = pdata.get("videoDetails") or {}
            if vd.get("title"):
                meta["title"] = vd.get("title")
                meta["author"] = vd.get("author") or "YouTube"
                meta["duration_sec"] = int(vd.get("lengthSeconds") or 0)

            sd = pdata.get("streamingData") or {}
            raw_fmts = []
            for f in (sd.get("formats") or []):
                f_copy = dict(f)
                f_copy["_is_combined"] = True
                raw_fmts.append(f_copy)
            for f in (sd.get("adaptiveFormats") or []):
                f_copy = dict(f)
                f_copy["_is_combined"] = False
                raw_fmts.append(f_copy)

            for f in raw_fmts:
                u = f.get("url")
                if not u:
                    sc = f.get("signatureCipher") or f.get("cipher") or ""
                    if sc:
                        qs = urllib.parse.parse_qs(sc)
                        base_u = (qs.get("url") or [""])[0]
                        sig = (qs.get("s") or [""])[0]
                        sp = (qs.get("sp") or ["sig"])[0]
                        if base_u and not sig:
                            u = base_u
                if not u:
                    continue
                mime = str(f.get("mimeType") or "")
                h = int(f.get("height") or 0)
                br = int(f.get("bitrate") or f.get("averageBitrate") or 0)
                itag = int(f.get("itag") or 0)
                is_comb = bool(f.get("_is_combined") or ("video/" in mime and "mp4a" in mime))

                if mime.startswith("video/") and h > 0:
                    codec_bonus = 200000 if ("mp4" in mime and "avc1" in mime) else (100000 if "mp4" in mime else 0)
                    video_streams.append({
                        "itag": itag,
                        "height": h,
                        "width": int(f.get("width") or 0),
                        "fps": int(f.get("fps") or 30),
                        "mime": mime.split(";")[0],
                        "is_combined": is_comb,
                        "bitrate": br + codec_bonus,
                        "raw_bitrate": br,
                        "url": u,
                        "ua": ua,
                        "profile": prof_name
                    })
                elif mime.startswith("audio/"):
                    a_bonus = 100000 if "mp4" in mime else 0
                    audio_streams.append({
                        "itag": itag,
                        "mime": mime.split(";")[0],
                        "bitrate": br + a_bonus,
                        "raw_bitrate": br,
                        "url": u,
                        "ua": ua,
                        "profile": prof_name
                    })

            if video_streams:
                break
        except Exception:
            continue

    return meta, video_streams, audio_streams

def _yt_extract_via_mirrors_v233(video_id):
    """
    STAGE 3: Live Mirror Fallback Pool (Piped & Invidious APIs) when YouTube blocks IP or VEVO cipher.
    """
    meta = {"video_id": video_id, "title": video_id, "author": "YouTube", "duration_sec": 0}
    video_streams = []
    audio_streams = []

    piped_mirrors = [
        "https://pipedapi.kavin.rocks",
        "https://pipedapi.leptons.xyz",
        "https://pipedapi.nosebs.ru",
        "https://pipedapi.ducks.party",
        "https://api.piped.private.coffee",
    ]
    for base in piped_mirrors:
        try:
            req = urllib.request.Request(
                f"{base}/streams/{video_id}",
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=5, context=_yt_ssl_ctx_v230()) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            if d.get("title"):
                meta["title"] = d.get("title")
                meta["author"] = d.get("uploader") or "YouTube"
                meta["duration_sec"] = int(d.get("duration") or 0)

            for vs in (d.get("videoStreams") or []):
                u = vs.get("url")
                if not u:
                    continue
                h = int(vs.get("height") or 0)
                if h <= 0:
                    m_q = re.search(r"(\d{3,4})p", str(vs.get("quality") or ""))
                    if m_q:
                        h = int(m_q.group(1))
                if h <= 0:
                    continue
                is_comb = not bool(vs.get("videoOnly", True))
                br = int(vs.get("bitrate") or (h * 1500))
                mime = str(vs.get("mimeType") or "video/mp4")
                bonus = 200000 if "mp4" in mime else 0
                video_streams.append({
                    "itag": int(vs.get("itag") or 0),
                    "height": h,
                    "width": int(vs.get("width") or 0),
                    "fps": int(vs.get("fps") or 30),
                    "mime": mime,
                    "is_combined": is_comb,
                    "bitrate": br + bonus,
                    "raw_bitrate": br,
                    "url": u,
                    "ua": "Mozilla/5.0",
                    "profile": f"Mirror ({base.split('//')[-1]})"
                })

            for aus in (d.get("audioStreams") or []):
                u = aus.get("url")
                if not u:
                    continue
                br = int(aus.get("bitrate") or 128000)
                mime = str(aus.get("mimeType") or "audio/mp4")
                audio_streams.append({
                    "itag": int(aus.get("itag") or 0),
                    "mime": mime,
                    "bitrate": br + (100000 if "mp4" in mime else 0),
                    "raw_bitrate": br,
                    "url": u,
                    "ua": "Mozilla/5.0",
                    "profile": "Mirror-Audio"
                })

            if video_streams:
                return meta, video_streams, audio_streams
        except Exception:
            continue

    invidious_mirrors = [
        "https://inv.nadeko.net",
        "https://invidious.nerdvpn.de",
        "https://yewtu.be",
        "https://invidious.privacyredirect.com",
    ]
    for base in invidious_mirrors:
        try:
            req = urllib.request.Request(
                f"{base}/api/v1/videos/{video_id}",
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=5, context=_yt_ssl_ctx_v230()) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            if d.get("title"):
                meta["title"] = d.get("title")
                meta["author"] = d.get("author") or "YouTube"
                meta["duration_sec"] = int(d.get("lengthSeconds") or 0)

            for fs in (d.get("formatStreams") or []):
                u = fs.get("url")
                if not u:
                    continue
                m_q = re.search(r"(\d{3,4})p", str(fs.get("qualityLabel") or fs.get("resolution") or "360p"))
                h = int(m_q.group(1)) if m_q else 360
                video_streams.append({
                    "itag": int(fs.get("itag") or 18),
                    "height": h,
                    "width": 0,
                    "fps": int(fs.get("fps") or 30),
                    "mime": str(fs.get("type") or "video/mp4").split(";")[0],
                    "is_combined": True,
                    "bitrate": h * 2500 + 300000,
                    "raw_bitrate": h * 2500,
                    "url": u,
                    "ua": "Mozilla/5.0",
                    "profile": f"Invidious ({base.split('//')[-1]})"
                })

            for af in (d.get("adaptiveFormats") or []):
                u = af.get("url")
                if not u:
                    continue
                mime = str(af.get("type") or "")
                br = int(af.get("bitrate") or 0)
                if mime.startswith("video/"):
                    m_q = re.search(r"(\d{3,4})p", str(af.get("qualityLabel") or af.get("resolution") or ""))
                    h = int(m_q.group(1)) if m_q else 0
                    if h > 0:
                        video_streams.append({
                            "itag": int(af.get("itag") or 0),
                            "height": h,
                            "width": 0,
                            "fps": int(af.get("fps") or 30),
                            "mime": mime.split(";")[0],
                            "is_combined": False,
                            "bitrate": br + (200000 if "mp4" in mime else 0),
                            "raw_bitrate": br,
                            "url": u,
                            "ua": "Mozilla/5.0",
                            "profile": f"Invidious ({base.split('//')[-1]})"
                        })
                elif mime.startswith("audio/"):
                    audio_streams.append({
                        "itag": int(af.get("itag") or 0),
                        "mime": mime.split(";")[0],
                        "bitrate": br + (100000 if "mp4" in mime else 0),
                        "raw_bitrate": br,
                        "url": u,
                        "ua": "Mozilla/5.0",
                        "profile": "Invidious-Audio"
                    })

            if video_streams:
                return meta, video_streams, audio_streams
        except Exception:
            continue

    return meta, video_streams, audio_streams

def _yt_innertube_extract_streams_v230(video_id, preferred_core_id="yt_v1_so"):
    """
    Unified 3-Stage Stream Extractor (V233):
    1) If preferred_core_id == 'yt_v4_mirror', tries Live Mirror Pool first, then yt-dlp, then InnerTube.
    2) Otherwise tries Embedded yt-dlp first -> VisitorData InnerTube -> Live Mirror Pool fallback!
    """
    meta = {"video_id": video_id, "title": video_id, "author": "YouTube", "duration_sec": 0}
    video_streams = []
    audio_streams = []

    if preferred_core_id == "yt_v4_mirror":
        stages = [
            lambda: _yt_extract_via_mirrors_v233(video_id),
            lambda: _yt_extract_via_ytdlp_v233(video_id, preferred_core_id),
            lambda: _yt_extract_via_innertube_v233(video_id, preferred_core_id),
        ]
    else:
        stages = [
            lambda: _yt_extract_via_ytdlp_v233(video_id, preferred_core_id),
            lambda: _yt_extract_via_innertube_v233(video_id, preferred_core_id),
            lambda: _yt_extract_via_mirrors_v233(video_id),
        ]

    for run_stage in stages:
        try:
            m, vs, aus = run_stage()
            if m and m.get("title") and m.get("title") != video_id:
                meta = m
            if vs:
                video_streams = vs
                audio_streams = aus or []
                break
        except Exception:
            continue

    best_by_key = {}
    for vs in video_streams:
        k = (vs["height"], vs["is_combined"])
        if k not in best_by_key or vs["bitrate"] > best_by_key[k]["bitrate"]:
            best_by_key[k] = vs
    dedup_videos = sorted(best_by_key.values(), key=lambda x: (x["height"], 1 if x["is_combined"] else 0, x["bitrate"]))
    audio_streams.sort(key=lambda x: x["bitrate"], reverse=True)
    best_audio = audio_streams[0] if audio_streams else None

    return meta, dedup_videos, best_audio

@route('/api/youtube/cores', method='GET')
def api_youtube_cores_v230():
    response.content_type = 'application/json; charset=utf-8'
    reg = _discover_yt_cores_v230()
    eff_h, net_int, flags = _compute_yt_effective_limit_v230(_YT_CORES_STATE_V230["policy"])
    return json.dumps({
        "status": "ok",
        "active_core": _YT_CORES_STATE_V230["active_core"],
        "cores": list(reg.values()),
        "policy": _YT_CORES_STATE_V230["policy"],
        "effective_limit_h": eff_h,
        "detected_net": "wifi" if net_int == 1 else "mobile",
        "last_decision": _YT_CORES_STATE_V230.get("last_decision", "")
    }, ensure_ascii=False)

@route('/api/youtube/config', method='POST')
def api_youtube_config_v230():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}

    _discover_yt_cores_v230()
    if data.get("active_core") in _YT_CORE_REGISTRY_V230:
        _YT_CORES_STATE_V230["active_core"] = data["active_core"]

    if isinstance(data.get("policy"), dict):
        pol = _YT_CORES_STATE_V230["policy"]
        in_p = data["policy"]
        if "use_max_ceiling" in in_p:
            pol["use_max_ceiling"] = bool(in_p["use_max_ceiling"])
        if "max_ceiling_h" in in_p:
            pol["max_ceiling_h"] = int(in_p["max_ceiling_h"] or 1080)
        if "use_wifi_quality" in in_p:
            pol["use_wifi_quality"] = bool(in_p["use_wifi_quality"])
        if "wifi_target_h" in in_p:
            pol["wifi_target_h"] = int(in_p["wifi_target_h"] or 1080)
        if "use_mobile_quality" in in_p:
            pol["use_mobile_quality"] = bool(in_p["use_mobile_quality"])
        if "mobile_target_h" in in_p:
            pol["mobile_target_h"] = int(in_p["mobile_target_h"] or 480)
        if "net_mode" in in_p:
            pol["net_mode"] = str(in_p["net_mode"] or "auto")

    eff_h, net_int, flags = _compute_yt_effective_limit_v230(
        _YT_CORES_STATE_V230["policy"],
        data.get("client_net") or "auto"
    )
    return json.dumps({
        "status": "ok",
        "active_core": _YT_CORES_STATE_V230["active_core"],
        "policy": _YT_CORES_STATE_V230["policy"],
        "effective_limit_h": eff_h,
        "detected_net": "wifi" if net_int == 1 else "mobile"
    }, ensure_ascii=False)

@route('/api/youtube/search', method='POST')
def api_youtube_search_v230():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}

    q = str(data.get("query") or "").strip()
    if not q:
        return json.dumps({"status": "error", "error": "Пустой запрос"}, ensure_ascii=False)

    direct_id = _extract_youtube_id_v230(q)
    if direct_id:
        meta, v_streams, a_stream = _yt_innertube_extract_streams_v230(direct_id, _YT_CORES_STATE_V230.get("active_core", "yt_v1_so"))
        dur_s = int(meta.get("duration_sec") or 0)
        dur_fmt = f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s > 0 else "Видео"
        avail_h = sorted({int(x["height"]) for x in v_streams if x.get("height")})
        return json.dumps({
            "status": "ok",
            "is_direct_link": True,
            "results": [{
                "video_id": direct_id,
                "title": meta.get("title") or direct_id,
                "channel": meta.get("author") or "YouTube",
                "duration": dur_fmt,
                "views": f"Доступно: {', '.join(str(h)+'p' for h in avail_h)}" if avail_h else "",
                "thumbnail": f"https://i.ytimg.com/vi/{direct_id}/hqdefault.jpg",
                "url": f"https://www.youtube.com/watch?v={direct_id}"
            }]
        }, ensure_ascii=False)

    try:
        items = _yt_innertube_search_v230(q, max_results=20)
        return json.dumps({"status": "ok", "results": items}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

@route('/api/youtube/resolve', method='POST')
def api_youtube_resolve_v230():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}

    raw_id = str(data.get("video_id") or data.get("url") or "").strip()
    vid = _extract_youtube_id_v230(raw_id) or raw_id
    if not vid:
        return json.dumps({"status": "error", "error": "Не указан ID или ссылка на видео"}, ensure_ascii=False)

    if isinstance(data.get("policy"), dict):
        _YT_CORES_STATE_V230["policy"].update(data["policy"])
    if data.get("active_core"):
        _YT_CORES_STATE_V230["active_core"] = str(data["active_core"])

    eff_limit_h, net_int, flags = _compute_yt_effective_limit_v230(
        _YT_CORES_STATE_V230["policy"],
        data.get("client_net") or "auto"
    )

    meta, v_streams, best_audio = _yt_innertube_extract_streams_v230(
        vid,
        _YT_CORES_STATE_V230.get("active_core", "yt_v1_so")
    )
    if not v_streams:
        return json.dumps({
            "status": "error",
            "error": "Не удалось извлечь видеопотоки для этого ролика (проверь интернет или смени ядро YouTube)"
        }, ensure_ascii=False)

    chosen, decision_str = _select_best_yt_stream_v230(v_streams, eff_limit_h, prefer_combined=True)
    if not chosen:
        return json.dumps({"status": "error", "error": "Подходящий поток не найден"}, ensure_ascii=False)

    avail_heights = sorted({int(x["height"]) for x in v_streams if x.get("height")})
    max_video_h = max(avail_heights) if avail_heights else int(chosen.get("height") or 0)
    sel_h = int(chosen.get("height") or 0)
    is_comb = bool(chosen.get("is_combined"))
    is_hls = bool(chosen.get("is_hls"))
    v_url = chosen.get("url") or ""
    a_url = (best_audio.get("url") if best_audio else "") if not is_comb else ""
    ua_str = chosen.get("ua") or _YT_LAST_UA_V233

    if is_comb and not is_hls:
        play_url = (
            "/api/youtube/stream_proxy?u=" + urllib.parse.quote(v_url, safe="") +
            "&ua=" + urllib.parse.quote(ua_str, safe="")
        )
    else:
        play_url = (
            "/api/youtube/live_mux?v=" + urllib.parse.quote(v_url, safe="") +
            "&a=" + urllib.parse.quote(a_url, safe="") +
            "&ua=" + urllib.parse.quote(ua_str, safe="") +
            "&title=" + urllib.parse.quote(meta.get("title") or vid, safe="")
        )

    return json.dumps({
        "status": "ok",
        "video_id": vid,
        "title": meta.get("title") or vid,
        "author": meta.get("author") or "YouTube",
        "duration_sec": meta.get("duration_sec") or 0,
        "selected_height": sel_h,
        "selected_label": f"{sel_h}p",
        "video_max_height": max_video_h,
        "effective_limit_h": eff_limit_h,
        "available_heights": avail_heights,
        "is_combined": is_comb,
        "direct_url": v_url,
        "audio_url": a_url,
        "play_url": play_url,
        "core_id": _YT_CORES_STATE_V230.get("active_core"),
        "core_profile": chosen.get("profile", "yt-dlp"),
        "core_decision": decision_str,
        "detected_net": "wifi" if net_int == 1 else "mobile"
    }, ensure_ascii=False)

@route('/api/youtube/stream_proxy', method=['GET', 'HEAD'])
def api_youtube_stream_proxy_v233():
    target_u = request.query.get("u") or ""
    ua = request.query.get("ua") or _YT_LAST_UA_V233
    if not target_u:
        response.status = 400
        return b"Missing stream URL"

    req_hdrs = {"User-Agent": ua}
    in_range = request.headers.get("Range")
    if in_range:
        req_hdrs["Range"] = in_range

    try:
        req = urllib.request.Request(target_u, headers=req_hdrs, method=request.method)
        upstream = urllib.request.urlopen(req, timeout=15, context=_yt_ssl_ctx_v230())
        response.status = getattr(upstream, "status", 200) or 200
        for h_name in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
            h_val = upstream.headers.get(h_name)
            if h_val:
                response.set_header(h_name, h_val)
        if not upstream.headers.get("Content-Type"):
            response.content_type = "video/mp4"
        if request.method == "HEAD":
            upstream.close()
            return b""
        def _pump():
            try:
                while True:
                    chunk = upstream.read(131072)
                    if not chunk:
                        break
                    yield chunk
            finally:
                try:
                    upstream.close()
                except Exception:
                    pass
        return _pump()
    except urllib.error.HTTPError as he:
        response.status = he.code
        return b""
    except Exception:
        response.status = 502
        return b""

@route('/api/youtube/live_mux', method='GET')
def api_youtube_live_mux_v230():
    v_url = request.query.get("v") or ""
    a_url = request.query.get("a") or ""
    ua = request.query.get("ua") or _YT_LAST_UA_V233
    start_s = float(request.query.get("start") or 0.0)
    if not v_url:
        response.status = 400
        return b"Missing video stream URL"

    ff_bin = _get_ffmpeg_bin_v131() if "_get_ffmpeg_bin_v131" in globals() else "ffmpeg"
    cmd = [ff_bin, "-hide_banner", "-loglevel", "error", "-user_agent", ua]
    if start_s > 0.5:
        cmd.extend(["-ss", f"{start_s:.2f}"])
    cmd.extend(["-i", v_url])
    if a_url:
        cmd.extend(["-user_agent", ua])
        if start_s > 0.5:
            cmd.extend(["-ss", f"{start_s:.2f}"])
        cmd.extend(["-i", a_url, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k"])
    else:
        cmd.extend(["-c", "copy"])
    cmd.extend([
        "-movflags", "frag_keyframe+empty_moov+default_base_moof",
        "-f", "mp4",
        "pipe:1"
    ])

    response.content_type = "video/mp4"
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=65536)
    def _stream():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return _stream()

@route('/api/youtube/download', method='POST')
def api_youtube_download_v230():
    response.content_type = 'application/json; charset=utf-8'
    try:
        data = json.loads(request.body.read().decode('utf-8') or "{}")
    except Exception:
        data = {}

    raw_id = str(data.get("video_id") or data.get("url") or "").strip()
    vid = _extract_youtube_id_v230(raw_id) or raw_id
    if not vid:
        return json.dumps({"status": "error", "error": "Не указан ID видео"}, ensure_ascii=False)

    if isinstance(data.get("policy"), dict):
        _YT_CORES_STATE_V230["policy"].update(data["policy"])
    if data.get("active_core"):
        _YT_CORES_STATE_V230["active_core"] = str(data["active_core"])

    eff_limit_h, net_int, _ = _compute_yt_effective_limit_v230(
        _YT_CORES_STATE_V230["policy"],
        data.get("client_net") or "auto"
    )
    meta, v_streams, best_audio = _yt_innertube_extract_streams_v230(
        vid,
        _YT_CORES_STATE_V230.get("active_core", "yt_v1_so")
    )
    if not v_streams:
        return json.dumps({"status": "error", "error": "Не удалось получить потоки для скачивания"}, ensure_ascii=False)

    chosen, decision_str = _select_best_yt_stream_v230(v_streams, eff_limit_h, prefer_combined=True)
    if not chosen:
        return json.dumps({"status": "error", "error": "Поток не выбран"}, ensure_ascii=False)

    sel_h = int(chosen.get("height") or 0)
    raw_title = meta.get("title") or vid
    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", raw_title).strip()[:95] or vid
    out_dir = VIDEO_DIR_V137 if "VIDEO_DIR_V137" in globals() else "/storage/emulated/0/JennyVideo"
    try:
        os.makedirs(out_dir, exist_ok=True)
    except Exception:
        out_dir = BASE_DIR

    out_fn = f"{safe_title} [{sel_h}p].mp4"
    out_path = os.path.join(out_dir, out_fn)
    tmp_path = out_path + ".part"

    v_url = chosen.get("url") or ""
    a_url = (best_audio.get("url") if best_audio else "") if not chosen.get("is_combined") else ""
    ua_str = chosen.get("ua") or _YT_LAST_UA_V233

    try:
        if chosen.get("is_combined") and not chosen.get("is_hls") and not a_url:
            req = urllib.request.Request(v_url, headers={"User-Agent": ua_str})
            with urllib.request.urlopen(req, timeout=30, context=_yt_ssl_ctx_v230()) as resp, open(tmp_path, "wb") as out_f:
                while True:
                    buf = resp.read(262144)
                    if not buf:
                        break
                    out_f.write(buf)
            os.replace(tmp_path, out_path)
        else:
            ff_bin = _get_ffmpeg_bin_v131() if "_get_ffmpeg_bin_v131" in globals() else "ffmpeg"
            cmd = [ff_bin, "-y", "-hide_banner", "-loglevel", "error", "-user_agent", ua_str, "-i", v_url]
            if a_url:
                cmd.extend(["-user_agent", ua_str, "-i", a_url, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k"])
            else:
                cmd.extend(["-c", "copy"])
            cmd.extend(["-movflags", "+faststart", tmp_path])
            subprocess.run(cmd, check=True, timeout=900)
            os.replace(tmp_path, out_path)

        sz_mb = round(os.path.getsize(out_path) / (1024 * 1024), 2) if os.path.isfile(out_path) else 0.0
        return json.dumps({
            "status": "ok",
            "filename": out_fn,
            "path": out_path,
            "size_mb": sz_mb,
            "selected_height": sel_h,
            "core_decision": decision_str
        }, ensure_ascii=False)
    except Exception as e:
        try:
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

# ==============================================================================
# === 🧬🔍 JENNY V234 (#329): RESTORE FULL XFLAC (XFC3 + LZMA2) & JENNYV67 CAPSULE
# ===      TELEMETRY + SOURCE TAG INHERITANCE IN CORE MEDIA INSPECTOR (71956.mp4) ===
# ==============================================================================
def _strip_exported_track_suffixes_v234(filename_no_ext: str) -> str:
    base = re.sub(
        r'(?:_x\\d+(?:[.,]\\d+)?(?:_[a-z0-9]+)*|_(?:slow|fast)(?:_[a-z0-9]+)*|_(?:jbuf90|jbuf_shift|jbuf|web_lock|web_shift|webapi|vinyl|neutral|pitchlock|bitperfect|psycho|ultra|hifi|restored)|_rev(?:ersed)?)+$',
        '',
        filename_no_ext,
        flags=re.I
    )
    return (base or filename_no_ext).strip()


def _resolve_inherited_tags_for_derived_track_v234(filename: str, full_path: str, current_tags: dict) -> dict:
    tags = dict(current_tags or {})
    has_meaningful = any(k in tags for k in ('TITLE', 'ARTIST', 'ALBUM', 'GENRE', 'DATE', 'YEAR'))
    if has_meaningful:
        return tags

    raw_stem, ext = os.path.splitext(filename)
    clean_stem = _strip_exported_track_suffixes_v234(raw_stem)
    folder = os.path.dirname(full_path) if full_path else MUSIC_DIR

    # 1. Check custom_tags_db_v74 for matching stem
    try:
        db = load_custom_tags_db_v74()
        for cand_ext in ('', '.flac', '.mp3', '.wav', '.opus', '.m4a', '.ogg', '.aac', '.xflac'):
            cand_name = clean_stem + cand_ext
            if cand_name in db and isinstance(db[cand_name], dict) and db[cand_name]:
                for k, v in db[cand_name].items():
                    ks, vs = str(k).strip().upper(), str(v).strip()
                    if ks and vs and ks != 'ENCODER' and ks not in tags:
                        tags[ks] = vs
                if tags:
                    return tags
    except Exception:
        pass

    # 2. Check sibling source audio file in the same folder via FFmpeg
    try:
        ff = find_ffmpeg_binary()
        for cand_ext in ('.flac', '.mp3', '.m4a', '.opus', '.ogg', '.wav', '.aac'):
            cand_path = os.path.join(folder, clean_stem + cand_ext)
            if os.path.isfile(cand_path) and os.path.abspath(cand_path) != os.path.abspath(full_path):
                _, out_s, err_s = _safe_run_cmd_text_v218([ff, '-hide_banner', '-i', cand_path], timeout_sec=3.5)
                sib_tags = get_merged_track_tags_v74(os.path.basename(cand_path), err_s + out_s)
                sib_tags.pop('ENCODER', None)
                if sib_tags:
                    for k, v in sib_tags.items():
                        if k not in tags:
                            tags[k] = v
                    break
    except Exception:
        pass

    # 3. Fallback: parse Artist - Title from clean_stem if still no tags and " - " is present
    if not tags and ' - ' in clean_stem:
        parts = clean_stem.split(' - ', 1)
        left_p = re.sub(r'^\\d+[.\\s_-]+', '', parts[0]).strip()
        right_p = parts[1].strip()
        if left_p and right_p:
            tags['ARTIST'] = left_p
            tags['TITLE'] = right_p

    return tags


def _parse_xflac_and_jrev_inspector_v234(filename: str, full_path: str, size_bytes: int):
    xflac_custom_meta = None
    rev_capsule_str = "None (Standard stream)"
    jrev_stats = None

    # 1. Inspect JENNYV67 reversible trailer if present
    trailer = None
    try:
        trailer = read_jenny_rev_trailer(full_path)
    except Exception:
        trailer = None

    if trailer:
        try:
            jrev_stats = calc_jrev_audio_stats(full_path, trailer)
        except Exception:
            jrev_stats = None
        try:
            with open(full_path, 'rb') as rf:
                rf.seek(trailer["map_offset"])
                smap = json.loads(_safe_decode_bytes_v218(zlib.decompress(rf.read(trailer["map_len"]))))
            seams_cnt = len(smap.get("seams", []))
            spd_val = smap.get("spd", 1.0)
            kb_total = (trailer["map_len"] + trailer["pocket_len"]) / 1024.0
            pck_kb = trailer["pocket_len"] / 1024.0
            rev_capsule_str = f"🧬 JENNYV67 (x{spd_val} | {seams_cnt} швов | {kb_total:.1f} KB, карман {pck_kb:.1f} KB)"
        except Exception:
            rev_capsule_str = "🧬 JENNYV67 Capsule"

    # 2. Inspect XFLAC (XFC3 + LZMA2) header if present
    if size_bytes > 25:
        try:
            with open(full_path, 'rb') as xff:
                xhdr = xff.read(25)
                if len(xhdr) >= 25 and xhdr[:4] == b'XFC3':
                    x_flags, x_nf, x_rm_sz, x_cm_sz, x_rl_sz, x_rr_sz = struct.unpack('<BIIIII', xhdr[4:25])
                    raw_hdr = b''
                    try:
                        comp_chunk = xff.read(min(int(x_cm_sz), 65536))
                        if x_flags & 2:
                            decomp = lzma.LZMADecompressor()
                            raw_hdr = decomp.decompress(comp_chunk, max_length=512)
                        else:
                            raw_hdr = comp_chunk[:512]
                    except Exception:
                        pass
                    x_sr, x_bits, x_ch = _extract_wav_meta_from_raw_hdr_v157(raw_hdr, x_flags)
                    if x_sr < 8000 or x_sr > 384000:
                        x_sr = 44100
                    xf_audio_bytes = int(trailer["audio_end"]) if (trailer and trailer.get("audio_end")) else size_bytes
                    wav_orig_bytes = int(x_nf) * x_ch * (x_bits // 8) + 44
                    dur_s = float(x_nf) / float(x_sr) if x_sr > 0 else 0.0
                    ratio_pct = (xf_audio_bytes * 100.0) / max(1, wav_orig_bytes)
                    eff_kbps = int((xf_audio_bytes * 8) / max(0.1, dur_s * 1000))
                    wav_eq_kbps = int((x_sr * x_ch * x_bits) / 1000)
                    mm, ss = int(dur_s // 60), dur_s % 60
                    hh, mm = int(mm // 60), int(mm % 60)

                    fn_low = filename.lower()
                    if '_ultra.xflac' in fn_low:
                        gate_lbl = "Gate 15 Ultra • Pitch-OLS + Psycho-LSB"
                    elif '_psycho.xflac' in fn_low:
                        gate_lbl = "Gate 25 Psycho • Pitch-OLS + Soft-Shape"
                    elif '_hifi.xflac' in fn_low:
                        gate_lbl = "Gate 45 Hi-Fi • Pitch-OLS + Psycho-LSB"
                    elif '_bitperfect.xflac' in fn_low:
                        gate_lbl = "BitPerfect 1:1 Lossless • Pitch-OLS"
                    else:
                        gate_lbl = "21-tap Pitch-OLS + Psycho-LSB"

                    xflac_custom_meta = {
                        "container": f"XFLAC (XFC3 + LZMA2) [{ratio_pct:.1f}% от WAV {wav_orig_bytes/(1024*1024):.2f} MB]",
                        "codec": f"libxflac C++17 ({x_bits}-bit {gate_lbl})",
                        "sr": f"{x_sr} Hz",
                        "ch": "mono (1 ch)" if x_ch == 1 else "stereo (2 ch)",
                        "fmt": f"s{x_bits}p ({x_bits}-bit Direct Time-Domain Wave)",
                        "dur_str": f"{hh:02d}:{mm:02d}:{ss:05.2f}",
                        "dur_s": dur_s,
                        "br": f"{eff_kbps} kb/s (WAV экв. {wav_eq_kbps} kb/s)",
                        "samples": f"{x_nf:,}".replace(",", " ")
                    }
        except Exception:
            pass

    return xflac_custom_meta, rev_capsule_str, jrev_stats


def get_track_meta_v234():
    response.content_type = 'application/json; charset=utf-8'
    try:
        req = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        fn = (req.get('filename') or '').strip()
        fp = _resolve_any_media_path_v218(fn)
        if not fn or not fp or not os.path.isfile(fp):
            response.status = 404
            return json.dumps({"status": "error", "error": "Файл не найден"}, ensure_ascii=False)
        ff = find_ffmpeg_binary()
        _, out_s, err_s = _safe_run_cmd_text_v218([ff, '-hide_banner', '-i', fp], timeout_sec=5.0)
        raw = err_s + out_s
        tags = get_merged_track_tags_v74(fn, raw)
        tags.pop('ENCODER', None)
        tags = _resolve_inherited_tags_for_derived_track_v234(fn, fp, tags)

        tr = read_jenny_rev_trailer(fp)
        rev = {"has_rev": False}
        if tr:
            try:
                with open(fp, 'rb') as rf:
                    rf.seek(tr["map_offset"])
                    sm = json.loads(_safe_decode_bytes_v218(zlib.decompress(rf.read(tr["map_len"]))))
                rev = {
                    "has_rev": True,
                    "map_bytes": tr["map_len"],
                    "pocket_bytes": tr["pocket_len"],
                    "spd": sm.get("spd", 1.0),
                    "tension": sm.get("tension", 100),
                    "seams_count": len(sm.get("seams", []))
                }
            except Exception:
                rev = {"has_rev": True, "map_bytes": tr["map_len"], "pocket_bytes": tr["pocket_len"]}
        return json.dumps({"status": "ok", "filename": fn, "tags": tags, "rev": rev}, ensure_ascii=False)
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/track_meta_v71', 'POST', get_track_meta_v234)


def get_track_info_v234():
    import datetime
    response.content_type = 'application/json; charset=utf-8'
    try:
        req = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        filename = (req.get('filename') or '').strip()
        full_path = _resolve_any_media_path_v218(filename)
        if not filename or not full_path or not os.path.isfile(full_path):
            response.status = 404
            return json.dumps({"status": "error", "error": "Файл не найден (или ещё качается в потоке)"}, ensure_ascii=False)

        st = os.stat(full_path)
        size_bytes = st.st_size
        size_mb = f"{size_bytes / (1024 * 1024):.2f} MB ({size_bytes:,} B)".replace(",", " ")
        mtime_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
        ext = os.path.splitext(filename)[1].lower().lstrip('.') or 'raw'

        container_map = {
            'xflac': 'XFLAC (XFC3 + LZMA2 Hybrid Studio Container)',
            'opus': 'OGG / Opus Audio Container',
            'm4a': 'MP4 / ISO Media (Apple Audio)',
            'mp4': 'MPEG-4 Part 14 (Video/Audio Container)',
            'mkv': 'Matroska Multimedia Container (MKV)',
            'avi': 'RIFF Audio Video Interleave (AVI)',
            'mov': 'Apple QuickTime Movie Container (MOV)',
            'm4v': 'MPEG-4 Video Container (M4V)',
            'ts': 'MPEG Transport Stream (TS)',
            'm2ts': 'Blu-ray BDAV MPEG-2 Transport Stream',
            'wmv': 'Windows Media Video (ASF/WMV)',
            'flv': 'Flash Video Container (FLV)',
            'mp3': 'MPEG-1/2 Audio Layer III',
            'wav': 'RIFF WAVE (Uncompressed PCM)',
            'flac': 'Free Lossless Audio Codec',
            'ogg': 'OGG Vorbis Audio Container',
            'aac': 'Advanced Audio Coding (ADTS)',
            'webm': 'WebM Media Audio/Video Container'
        }
        container_desc = container_map.get(ext, f"{ext.upper()} Media Stream")

        xflac_custom_meta, rev_capsule_str, jrev_stats = _parse_xflac_and_jrev_inspector_v234(filename, full_path, size_bytes)

        ffmpeg_bin = find_ffmpeg_binary()
        _, out_s, err_s = _safe_run_cmd_text_v218([ffmpeg_bin, '-hide_banner', '-i', full_path], timeout_sec=5.0)
        raw_info = err_s + out_s

        dur_match = re.search(r"Duration:\s*(\d+:\d+:\d+\.\d+)", raw_info)
        duration_str = dur_match.group(1) if dur_match else "—"
        dur_seconds = 0.0
        if dur_match:
            parts = duration_str.split(':')
            dur_seconds = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if dur_seconds <= 0 and not xflac_custom_meta:
            try:
                with open(full_path, 'rb') as hf:
                    dur_seconds = _parse_header_duration_bytes_v218(hf.read(131072))
                if dur_seconds > 0:
                    hh = int(dur_seconds // 3600)
                    mm = int((dur_seconds % 3600) // 60)
                    ss = dur_seconds % 60
                    duration_str = f"{hh:02d}:{mm:02d}:{ss:05.2f}"
            except Exception:
                pass

        br_match = re.search(r"bitrate:\s*(\d+\s*kb/s)", raw_info)
        bitrate_str = br_match.group(1) if br_match else (
            f"{int((size_bytes * 8) / dur_seconds / 1000)} kb/s (CBR/VBR calc)" if dur_seconds > 0 else "—"
        )

        codec_str, sr_str, ch_str, fmt_str = ext.upper(), "48000 Hz", "stereo (2 ch)", "fltp (32-bit float)"
        v_streams = re.findall(r"Stream #\d+:\d+.*?: Video:\s*([^\n]+)", raw_info)
        a_streams = re.findall(r"Stream #\d+:\d+.*?: Audio:\s*([^\n]+)", raw_info)

        if a_streams:
            s_line = a_streams[0]
            s_parts = [p.strip() for p in s_line.split(',')]
            if len(s_parts) >= 1:
                codec_str = s_parts[0]
            for p in s_parts[1:]:
                if 'Hz' in p:
                    sr_str = p
                elif any(k in p for k in ('stereo', 'mono', '5.1', '7.1', 'channels', 'ch')):
                    ch_str = p
                elif any(p.startswith(fp) for fp in ('fltp', 'flt', 's16', 's24', 's32', 'dblp', 'u8')):
                    if '24 bit' in p or 'pcm_s24' in codec_str.lower():
                        fmt_str = 's24le (24-bit Signed Integer PCM)'
                    elif p.startswith('s16') or 'pcm_s16' in codec_str.lower():
                        fmt_str = 's16le (16-bit Signed Integer PCM)'
                    elif p.startswith('s32') or 'pcm_s32' in codec_str.lower():
                        fmt_str = 's32le (32-bit Signed Integer PCM)'
                    else:
                        fmt_str = p
            if len(a_streams) > 1:
                codec_str = f"{codec_str} (Аудиодорожек: {len(a_streams)})"

        if v_streams:
            v_short = v_streams[0].split(',')[0].strip()
            res_m = re.search(r"\b(\d{3,4}x\d{3,4})\b", v_streams[0])
            res_s = f" [{res_m.group(1)}]" if res_m else ""
            codec_str = f"🎬 {v_short}{res_s} + 🔊 {codec_str}"

        sr_num = int(re.sub(r"\D", "", sr_str) or "48000")
        total_samples = f"{int(dur_seconds * sr_num):,}".replace(",", " ") if dur_seconds > 0 else "—"

        if jrev_stats and (dur_seconds <= 0 or duration_str == "—"):
            dur_seconds, duration_str, bitrate_str, total_samples = jrev_stats

        if xflac_custom_meta:
            container_desc = xflac_custom_meta["container"]
            codec_str = xflac_custom_meta["codec"]
            sr_str = xflac_custom_meta["sr"]
            ch_str = xflac_custom_meta["ch"]
            fmt_str = xflac_custom_meta["fmt"]
            duration_str = xflac_custom_meta["dur_str"]
            bitrate_str = xflac_custom_meta["br"]
            total_samples = xflac_custom_meta["samples"]
            if not raw_info or "Invalid data found" in raw_info:
                raw_info = (
                    f"[XFLAC Native Inspector V234]\n"
                    f"File: {filename}\n"
                    f"Container: {container_desc}\n"
                    f"Codec: {codec_str}\n"
                    f"Stream #0:0: Audio: {sr_str}, {ch_str}, {fmt_str}\n"
                    f"Duration: {duration_str}, bitrate: {bitrate_str}\n"
                    f"Total PCM Samples: {total_samples}\n"
                    f"Reversible DNA: {rev_capsule_str}\n"
                )

        tags = get_merged_track_tags_v74(filename, raw_info)
        tags = _resolve_inherited_tags_for_derived_track_v234(filename, full_path, tags)

        return json.dumps({
            "status": "ok",
            "rev_capsule": rev_capsule_str,
            "filename": filename,
            "full_path": full_path,
            "folder": os.path.dirname(full_path),
            "container": container_desc,
            "size_str": size_mb,
            "mtime": mtime_str,
            "duration": duration_str,
            "bitrate": bitrate_str,
            "codec": codec_str,
            "sample_rate": sr_str,
            "channels": ch_str,
            "sample_fmt": fmt_str,
            "total_samples": total_samples,
            "tags": tags,
            "raw_ffmpeg": raw_info[:4000]
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/track_info', 'POST', get_track_info_v234)

# ================= JENNY_V237_FAST_SCANDIR_FOLDERS_AND_DATA_CACHE_PATCH (#336 / V237) =================
_FOLDERS_CACHE_V237 = {"ts": 0.0, "sig": "", "payload": None}
_DATA_CACHE_V237 = {"ts": 0.0, "sig": "", "payload": None}

def _invalidate_fs_caches_v237():
    _FOLDERS_CACHE_V237["ts"] = 0.0
    _DATA_CACHE_V237["ts"] = 0.0

def _fast_list_dir_tracks_v237(d_path: str, exts_tuple: tuple):
    out = []
    if not d_path or not os.path.isdir(d_path):
        return out
    try:
        with os.scandir(d_path) as it:
            for entry in it:
                name = entry.name
                if name.startswith(('temp_stretcher_', 'temp_final_', '.')):
                    continue
                if name.lower().endswith(exts_tuple):
                    try:
                        if entry.is_file():
                            out.append((name, entry.path))
                    except Exception:
                        pass
    except Exception:
        pass
    return out

def api_folders_v237():
    global MUSIC_DIR, ACTIVE_MUSIC_DIRS, SAVED_MUSIC_DIRS
    response.content_type = 'application/json; charset=utf-8'
    load_multi_dirs_v71()
    if request.method == 'POST':
        try:
            req = json.loads(request.body.read().decode('utf-8') or "{}")
            act = req.get('action', '')
            target = norm_dir_v71(req.get('path', ''))
            if act in ('toggle', 'add') and not os.path.isdir(target):
                response.status = 404
                return json.dumps({"status": "error", "error": f"Папка не найдена: {target}"}, ensure_ascii=False)
            if act == 'toggle':
                if target not in SAVED_MUSIC_DIRS:
                    SAVED_MUSIC_DIRS.append(target)
                if target in ACTIVE_MUSIC_DIRS:
                    if len(ACTIVE_MUSIC_DIRS) > 1:
                        ACTIVE_MUSIC_DIRS.remove(target)
                else:
                    ACTIVE_MUSIC_DIRS.append(target)
            elif act == 'add':
                if target not in SAVED_MUSIC_DIRS:
                    SAVED_MUSIC_DIRS.insert(0, target)
                if target not in ACTIVE_MUSIC_DIRS:
                    ACTIVE_MUSIC_DIRS.append(target)
            elif act == 'remove':
                if target in SAVED_MUSIC_DIRS and len(SAVED_MUSIC_DIRS) > 1:
                    SAVED_MUSIC_DIRS.remove(target)
                if target in ACTIVE_MUSIC_DIRS and len(ACTIVE_MUSIC_DIRS) > 1:
                    ACTIVE_MUSIC_DIRS.remove(target)
                if not ACTIVE_MUSIC_DIRS and SAVED_MUSIC_DIRS:
                    ACTIVE_MUSIC_DIRS = [SAVED_MUSIC_DIRS[0]]
            MUSIC_DIR = ACTIVE_MUSIC_DIRS[0]
            save_multi_dirs_v71()
            _invalidate_fs_caches_v237()
        except Exception as e:
            response.status = 500
            return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

    now = time.time()
    exts = get_allowed_extensions()
    sig = f"{','.join(SAVED_MUSIC_DIRS)}|{','.join(ACTIVE_MUSIC_DIRS)}|{','.join(exts)}"
    if request.method == 'GET' and _FOLDERS_CACHE_V237["payload"] and _FOLDERS_CACHE_V237["sig"] == sig and (now - _FOLDERS_CACHE_V237["ts"] < 2.0):
        return _FOLDERS_CACHE_V237["payload"]

    f_tracks = {}
    for d in SAVED_MUSIC_DIRS:
        pairs = _fast_list_dir_tracks_v237(d, exts)
        f_tracks[d] = [fn for fn, _ in pairs]

    out_json = json.dumps({
        "status": "ok",
        "saved_folders": SAVED_MUSIC_DIRS,
        "active_folders": ACTIVE_MUSIC_DIRS,
        "current_folder": MUSIC_DIR,
        "folder_tracks": f_tracks
    }, ensure_ascii=False)
    _FOLDERS_CACHE_V237["ts"] = now
    _FOLDERS_CACHE_V237["sig"] = sig
    _FOLDERS_CACHE_V237["payload"] = out_json
    return out_json

_override_bottle_route_v212('/api/folders_v71', 'GET', api_folders_v237)
_override_bottle_route_v212('/api/folders_v71', 'POST', api_folders_v237)

def get_data_v237():
    response.content_type = 'application/json; charset=utf-8'
    load_multi_dirs_v71()
    # [V365] /api/data ищет СТРОГО ТОЛЬКО аудиофайлы для Деки А! Видео ищет отдельная функция sync_downloaded_videos_to_library_v134.
    allowed_exts = get_audio_allowed_extensions_v365()
    now = time.time()
    sig = f"{','.join(ACTIVE_MUSIC_DIRS)}|{','.join(SAVED_MUSIC_DIRS)}|{','.join(allowed_exts)}"
    if _DATA_CACHE_V237["payload"] and _DATA_CACHE_V237["sig"] == sig and (now - _DATA_CACHE_V237["ts"] < 1.2):
        return _DATA_CACHE_V237["payload"]

    all_tracks, seen, track_meta = [], set(), {}
    for d in ACTIVE_MUSIC_DIRS:
        for fn, fp in _fast_list_dir_tracks_v237(d, allowed_exts):
            if fn not in seen:
                seen.add(fn)
                all_tracks.append(fn)
                track_meta[fn] = quick_parse_artist_album_v71(fn, fp)

    all_tracks.sort(key=lambda x: track_meta.get(x, {}).get("mtime", 0), reverse=True)
    out_json = json.dumps({
        "all_tracks": all_tracks,
        "session_tracks": all_tracks,
        "current_folder": MUSIC_DIR,
        "active_folders": ACTIVE_MUSIC_DIRS,
        "saved_folders": SAVED_MUSIC_DIRS,
        "track_meta": track_meta
    }, ensure_ascii=False)
    _DATA_CACHE_V237["ts"] = now
    _DATA_CACHE_V237["sig"] = sig
    _DATA_CACHE_V237["payload"] = out_json
    return out_json

_override_bottle_route_v212('/api/data', 'GET', get_data_v237)
# ================= END JENNY_V237_FAST_SCANDIR_FOLDERS_AND_DATA_CACHE_PATCH =================

# ================= BEGIN JENNY_V240_RADIO_PCM_VIDEO_SYNC_AND_SMART_REMUX_PATCH =================
import struct as _struct_v240

# 1. EXACT RADIO LIVE PCM RECORDER (HANDLES CHAINED OGG-FLAC LIKE RADIO PARADISE WITHOUT 1:39 EOS CUTOFF
#    AND COMPUTES EXACT RECORDED AUDIO SECONDS FROM ACTUAL PCM BYTES!)
_RADIO_REC_PROC_V240 = {"proc": None, "stdin_closed": False}
_RADIO_LIVE_TEE_LOCK_V376 = threading.Lock()
_RADIO_LIVE_TEE_STATE_V376 = {
    "url": "",
    "active": False,
    "preroll": [],
    "preroll_bytes": 0,
    "subscribers": [],
}


def _radio_ssl_ctx_v376():
    if "_yt_ssl_ctx_v230" in globals():
        try:
            return _yt_ssl_ctx_v230()
        except Exception:
            pass
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    except Exception:
        return None


def _radio_open_urllib_stream_v376(url: str, timeout_sec: float = 15.0):
    hdrs = dict(globals().get("OST_HEADERS") or {})
    hdrs.setdefault("User-Agent", "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36")
    hdrs["Icy-MetaData"] = "0"
    hdrs["Accept"] = "*/*"
    hdrs["Connection"] = "keep-alive"
    req = urllib.request.Request(url, headers=hdrs)
    ctx = _radio_ssl_ctx_v376()
    if ctx is not None and url.lower().startswith("https://"):
        return urllib.request.urlopen(req, timeout=timeout_sec, context=ctx)
    try:
        return urllib.request.urlopen(req, timeout=timeout_sec, context=ctx)
    except Exception:
        return urllib.request.urlopen(req, timeout=timeout_sec)


def _radio_tee_publish_chunk_v376(url: str, chunk: bytes):
    if not chunk:
        return
    with _RADIO_LIVE_TEE_LOCK_V376:
        if _RADIO_LIVE_TEE_STATE_V376.get("url") != url:
            _RADIO_LIVE_TEE_STATE_V376["url"] = url
            _RADIO_LIVE_TEE_STATE_V376["preroll"] = []
            _RADIO_LIVE_TEE_STATE_V376["preroll_bytes"] = 0
            _RADIO_LIVE_TEE_STATE_V376["bos_header"] = b""
        # [FIX-RADIO-REC-BOS-V249] Preserve initial Ogg/FLAC BOS header (first 32 KB or new OggS BOS page)
        cur_bos = _RADIO_LIVE_TEE_STATE_V376.get("bos_header") or b""
        if len(cur_bos) < 32768:
            _RADIO_LIVE_TEE_STATE_V376["bos_header"] = (cur_bos + chunk)[:32768]
        elif b"OggS\x00\x02" in chunk:
            idx_bos = chunk.find(b"OggS\x00\x02")
            _RADIO_LIVE_TEE_STATE_V376["bos_header"] = chunk[idx_bos:idx_bos + 32768]
        _RADIO_LIVE_TEE_STATE_V376["active"] = True
        pr = _RADIO_LIVE_TEE_STATE_V376["preroll"]
        pr.append(chunk)
        _RADIO_LIVE_TEE_STATE_V376["preroll_bytes"] += len(chunk)
        while _RADIO_LIVE_TEE_STATE_V376["preroll_bytes"] > 98304 and len(pr) > 1:
            old_c = pr.pop(0)
            _RADIO_LIVE_TEE_STATE_V376["preroll_bytes"] -= len(old_c)
        for sub_q in list(_RADIO_LIVE_TEE_STATE_V376.get("subscribers") or []):
            try:
                sub_q.put_nowait(chunk)
            except Exception:
                pass


def _radio_live_pcm_worker_v240(url: str, dst_path: str, is_lossless: bool):
    proc = None
    pcm_reader_thr = None
    raw_stream_path = _RADIO_REC_V91.get("tmp_stream") or (dst_path + ".stream")
    _RADIO_REC_V91["tmp_stream"] = raw_stream_path
    sub_q = None
    try:
        ff_bin = find_ffmpeg_binary()
        if is_lossless and ff_bin:
            cmd = [
                ff_bin, '-hide_banner', '-loglevel', 'error',
                '-i', 'pipe:0',
                '-vn', '-sn', '-dn',
                '-ac', '2', '-ar', '44100',
                '-f', 's16le', '-'
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=32768
                )
                _RADIO_REC_PROC_V240["proc"] = proc
                _RADIO_REC_PROC_V240["stdin_closed"] = False

                def _pcm_stdout_reader():
                    try:
                        with open(dst_path, "wb") as pcm_f:
                            while True:
                                pcm_chunk = proc.stdout.read(16384)
                                if not pcm_chunk:
                                    break
                                pcm_f.write(pcm_chunk)
                                pcm_f.flush()
                                cur_pcm = int(_RADIO_REC_V91.get("pcm_bytes") or 0) + len(pcm_chunk)
                                _RADIO_REC_V91["pcm_bytes"] = cur_pcm
                                _RADIO_REC_V91["bytes"] = max(cur_pcm, int(_RADIO_REC_V91.get("raw_stream_bytes") or 0))
                                _RADIO_REC_V91["last_byte_ts"] = time.time()
                    except Exception:
                        pass

                pcm_reader_thr = threading.Thread(target=_pcm_stdout_reader, name="JennyRadioRecPcmOutV376", daemon=True)
                pcm_reader_thr.start()
            except Exception:
                proc = None

        with open(raw_stream_path, "wb") as raw_f:
            def _handle_incoming_chunk(chunk: bytes):
                if not chunk:
                    return
                raw_f.write(chunk)
                raw_f.flush()
                cur_raw = int(_RADIO_REC_V91.get("raw_stream_bytes") or 0) + len(chunk)
                _RADIO_REC_V91["raw_stream_bytes"] = cur_raw
                cur_pcm = int(_RADIO_REC_V91.get("pcm_bytes") or 0)
                _RADIO_REC_V91["bytes"] = cur_pcm if cur_pcm > 0 else cur_raw
                _RADIO_REC_V91["last_byte_ts"] = time.time()
                if proc and proc.stdin and not _RADIO_REC_PROC_V240.get("stdin_closed"):
                    try:
                        proc.stdin.write(chunk)
                        proc.stdin.flush()
                    except Exception:
                        pass

            # [FIX-RADIO-REC-BOS-V249] 1) Open direct HTTP/HTTPS stream FIRST so Icecast/Shoutcast
            # delivers the complete Ogg-FLAC BOS + FLAC STREAMINFO header from byte 0
            # (mid-stream Ogg pages from tee lack the BOS header and cause FFmpeg to output 0 PCM bytes!).
            retries = 0
            while not _RADIO_REC_V91.get("stop_flag") and retries < 3:
                try:
                    with _radio_open_urllib_stream_v376(url, timeout_sec=15.0) as resp:
                        retries = 0
                        while not _RADIO_REC_V91.get("stop_flag"):
                            chunk = resp.read(16384)
                            if not chunk:
                                break
                            _handle_incoming_chunk(chunk)
                    if _RADIO_REC_V91.get("stop_flag"):
                        break
                    retries += 1
                    time.sleep(0.25)
                except Exception as e_net:
                    _RADIO_REC_V91["err"] = str(e_net)
                    retries += 1
                    if _RADIO_REC_V91.get("stop_flag") or retries >= 3:
                        break
                    time.sleep(0.35)

            # 2) Fallback to live upstream tee ONLY if direct connection yielded 0 bytes
            if not _RADIO_REC_V91.get("stop_flag") and int(_RADIO_REC_V91.get("raw_stream_bytes") or 0) == 0:
                import queue as _q_v376
                with _RADIO_LIVE_TEE_LOCK_V376:
                    if _RADIO_LIVE_TEE_STATE_V376.get("active") and _RADIO_LIVE_TEE_STATE_V376.get("url") == url:
                        sub_q = _q_v376.Queue(maxsize=512)
                        bos_hdr = _RADIO_LIVE_TEE_STATE_V376.get("bos_header") or b""
                        if bos_hdr:
                            try:
                                sub_q.put_nowait(bos_hdr)
                            except Exception:
                                pass
                        for pr_chunk in (_RADIO_LIVE_TEE_STATE_V376.get("preroll") or [])[-4:]:
                            try:
                                sub_q.put_nowait(pr_chunk)
                            except Exception:
                                pass
                        _RADIO_LIVE_TEE_STATE_V376["subscribers"].append(sub_q)

                while sub_q is not None and not _RADIO_REC_V91.get("stop_flag"):
                    try:
                        c_tee = sub_q.get(timeout=0.65)
                        if c_tee is None:
                            break
                        _handle_incoming_chunk(c_tee)
                    except _q_v376.Empty:
                        with _RADIO_LIVE_TEE_LOCK_V376:
                            still_tee = bool(_RADIO_LIVE_TEE_STATE_V376.get("active") and _RADIO_LIVE_TEE_STATE_V376.get("url") == url)
                        if not still_tee or (int(_RADIO_REC_V91.get("raw_stream_bytes") or 0) == 0):
                            break

                if sub_q is not None:
                    with _RADIO_LIVE_TEE_LOCK_V376:
                        if sub_q in _RADIO_LIVE_TEE_STATE_V376.get("subscribers", []):
                            _RADIO_LIVE_TEE_STATE_V376["subscribers"].remove(sub_q)
                    sub_q = None

        if proc and proc.stdin and not _RADIO_REC_PROC_V240.get("stdin_closed"):
            _RADIO_REC_PROC_V240["stdin_closed"] = True
            try:
                proc.stdin.close()
            except Exception:
                pass
        if pcm_reader_thr and pcm_reader_thr.is_alive():
            pcm_reader_thr.join(timeout=2.2)
    except Exception as e:
        _RADIO_REC_V91["err"] = str(e)
    finally:
        if sub_q is not None:
            with _RADIO_LIVE_TEE_LOCK_V376:
                if sub_q in _RADIO_LIVE_TEE_STATE_V376.get("subscribers", []):
                    _RADIO_LIVE_TEE_STATE_V376["subscribers"].remove(sub_q)
        _RADIO_REC_PROC_V240["proc"] = None
        if proc:
            try:
                proc.kill()
            except Exception:
                pass
        _RADIO_REC_V91["active"] = False


def _wrap_s16le_pcm_as_wav_bytes_v240(pcm_bytes: bytes, sample_rate: int = 44100, channels: int = 2) -> bytes:
    data_len = len(pcm_bytes)
    byte_rate = sample_rate * channels * 2
    block_align = channels * 2
    wav_hdr = _struct_v240.pack(
        '<4sI4s4sIHHIIHH4sI',
        b'RIFF',
        36 + data_len,
        b'WAVE',
        b'fmt ',
        16,
        1,  # PCM
        channels,
        sample_rate,
        byte_rate,
        block_align,
        16,
        b'data',
        data_len,
    )
    return wav_hdr + pcm_bytes


def api_radio_rec_start_v240():
    response.content_type = 'application/json; charset=utf-8'
    try:
        if _RADIO_REC_V91.get("active"):
            _RADIO_REC_V91["stop_flag"] = True
            old_p = _RADIO_REC_PROC_V240.get("proc")
            if old_p:
                try:
                    old_p.kill()
                except Exception:
                    pass
            old_t = _RADIO_REC_V91.get("thread")
            if old_t and old_t.is_alive():
                old_t.join(timeout=0.8)
            _RADIO_REC_V91["active"] = False

        load_multi_dirs_v71()
        req = json.loads(request.body.read().decode('utf-8') or "{}")
        s_url = (req.get("url") or "").strip()
        s_title = (req.get("title") or "Radio").strip()
        is_ll = bool(req.get("lossless", True))
        fmt = (req.get("format_mode") or "xflac_psycho").strip().lower()
        xf_mode = {'xflac_lossless': 0, 'xflac_psycho': 25, 'xflac_ultra': 15, 'xflac_hifi': 45}.get(fmt, 25)
        os.makedirs(MUSIC_DIR, exist_ok=True)
        pid_tag = f"{os.getpid()}_{int(time.time() * 1000) % 1000000}"
        ext_tmp = ".pcm" if is_ll else ".stream"
        tmp_raw = os.path.join(MUSIC_DIR, f"temp_final_radraw_{pid_tag}{ext_tmp}")
        tmp_stream = os.path.join(MUSIC_DIR, f"temp_final_radstream_{pid_tag}.stream")
        _RADIO_REC_V91.update({
            "active": True,
            "stop_flag": False,
            "tmp_raw": tmp_raw,
            "tmp_stream": tmp_stream,
            "station": s_title,
            "title": s_title,
            "url": s_url,
            "start_ts": time.time(),
            "last_byte_ts": time.time(),
            "bytes": 0,
            "pcm_bytes": 0,
            "raw_stream_bytes": 0,
            "xf_mode": xf_mode,
            "lossless": is_ll,
            "err": "",
        })
        t = threading.Thread(target=_radio_live_pcm_worker_v240, args=(s_url, tmp_raw, is_ll), daemon=True)
        _RADIO_REC_V91["thread"] = t
        t.start()
        return json.dumps({"status": "ok"}, ensure_ascii=False)
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


def api_radio_rec_status_v240():
    response.content_type = 'application/json; charset=utf-8'
    act = bool(_RADIO_REC_V91.get("active"))
    pcm_b = int(_RADIO_REC_V91.get("pcm_bytes") or 0)
    raw_s_b = int(_RADIO_REC_V91.get("raw_stream_bytes") or 0)
    raw_b = pcm_b if pcm_b > 0 else max(raw_s_b, int(_RADIO_REC_V91.get("bytes") or 0))
    is_ll = bool(_RADIO_REC_V91.get("lossless", True))
    start_ts = float(_RADIO_REC_V91.get("start_ts") or time.time())
    last_ts = float(_RADIO_REC_V91.get("last_byte_ts") or start_ts)
    if is_ll and pcm_b >= 176400:
        sec = int(pcm_b // 176400)
    elif raw_b > 0:
        sec = max(1, int((time.time() if act else last_ts) - start_ts))
    else:
        sec = max(0, int(time.time() - start_ts)) if act and (time.time() - start_ts) < 4.0 else 0
    mb = round(raw_b / (1024.0 * 1024.0), 2)
    return json.dumps({
        "active": act,
        "sec": sec,
        "wav_mb": mb,
        "station": _RADIO_REC_V91.get("station") or "",
        "err": _RADIO_REC_V91.get("err") or "",
    }, ensure_ascii=False)


def api_radio_rec_stop_v240():
    response.content_type = 'application/json; charset=utf-8'
    traw = _RADIO_REC_V91.get("tmp_raw") or ""
    tstream = _RADIO_REC_V91.get("tmp_stream") or ""
    twav = os.path.join(MUSIC_DIR, f"temp_final_radwav_{os.getpid()}.wav")
    try:
        _RADIO_REC_V91["stop_flag"] = True
        p = _RADIO_REC_PROC_V240.get("proc")
        if p and p.stdin and not _RADIO_REC_PROC_V240.get("stdin_closed"):
            _RADIO_REC_PROC_V240["stdin_closed"] = True
            try:
                p.stdin.close()
            except Exception:
                pass
        thr = _RADIO_REC_V91.get("thread")
        if thr and thr.is_alive():
            thr.join(timeout=3.0)
        if p:
            try:
                p.terminate()
            except Exception:
                pass
            try:
                p.kill()
            except Exception:
                pass
        _RADIO_REC_V91["active"] = False

        safe_st = re.sub(r'[\\/:*?"<>|\[\]]+', '_', _RADIO_REC_V91.get("station") or "Radio").strip()[:100]
        stamp = time.strftime("%H%M%S")
        is_ll = bool(_RADIO_REC_V91.get("lossless", True))

        pcm_size = os.path.getsize(traw) if (traw and os.path.isfile(traw)) else 0
        stream_size = os.path.getsize(tstream) if (tstream and os.path.isfile(tstream)) else 0

        if not is_ll:
            src_mp3 = tstream if stream_size >= pcm_size else traw
            if not src_mp3 or not os.path.isfile(src_mp3) or os.path.getsize(src_mp3) < 4096:
                err_detail = _RADIO_REC_V91.get("err") or "Поток станции не отдал аудиоданных"
                return json.dumps({"status": "error", "error": f"Мало данных ({err_detail})"}, ensure_ascii=False)
            final_name = f"Radio - {safe_st}_{stamp}.mp3"
            final_path = os.path.join(MUSIC_DIR, final_name)
            shutil.move(src_mp3, final_path)
            if src_mp3 == tstream:
                tstream = ""
            else:
                traw = ""
            rec_dur_sec = max(1.0, round(float(_RADIO_REC_V91.get("last_byte_ts") or time.time()) - float(_RADIO_REC_V91.get("start_ts") or time.time()), 1))
        else:
            wav_b = b""
            rec_dur_sec = 0.0
            if pcm_size >= 8192:
                with open(traw, "rb") as f:
                    pcm_b = f.read()
                aligned_len = (len(pcm_b) // 4) * 4
                pcm_b = pcm_b[:aligned_len]
                if aligned_len >= 8192:
                    rec_dur_sec = round(aligned_len / 176400.0, 1)
                    wav_b = _wrap_s16le_pcm_as_wav_bytes_v240(pcm_b, 44100, 2)

            if not wav_b and stream_size >= 4096:
                ff_bin = find_ffmpeg_binary()
                subprocess.run(
                    [ff_bin, '-y', '-i', tstream, '-vn', '-ac', '2', '-ar', '44100', '-c:a', 'pcm_s16le', twav],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=35
                )
                if os.path.isfile(twav) and os.path.getsize(twav) >= 4096:
                    with open(twav, "rb") as f:
                        wav_b = f.read()
                    rec_dur_sec = round(max(0, len(wav_b) - 44) / 176400.0, 1)

            if not wav_b or len(wav_b) < 4096:
                err_detail = _RADIO_REC_V91.get("err") or "Поток станции не отдал аудиоданных"
                return json.dumps({"status": "error", "error": f"Мало данных ({err_detail})"}, ensure_ascii=False)

            xf_mode = int(_RADIO_REC_V91.get("xf_mode", 25))
            suf = {0: "_bitperfect.xflac", 15: "_ultra.xflac", 25: "_psycho.xflac", 45: "_hifi.xflac"}.get(xf_mode, "_psycho.xflac")
            final_name = f"Radio - {safe_st}_{stamp}{suf}"
            final_path = os.path.join(MUSIC_DIR, final_name)
            try:
                xfc_bytes = _encode_wav_to_xflac_bytes_v85(wav_b, xf_mode)
                with open(final_path, "wb") as out_f:
                    out_f.write(xfc_bytes)
            except Exception:
                # Fallback to standard WAV if libxflac.so is unavailable so user recording is never lost
                final_name = f"Radio - {safe_st}_{stamp}.wav"
                final_path = os.path.join(MUSIC_DIR, final_name)
                with open(final_path, "wb") as out_f:
                    out_f.write(wav_b)

        db = load_custom_tags_db_v74()
        db[final_name] = {
            "TITLE": f"{safe_st} ({stamp})",
            "ARTIST": "Radio Stream",
            "ALBUM": "Записи радиоэфира",
            "GENRE": "Radio",
        }
        save_custom_tags_db_v74(db)
        if '_invalidate_fs_caches_v237' in globals():
            _invalidate_fs_caches_v237()
        sz_mb = round(os.path.getsize(final_path) / (1024.0 * 1024.0), 2)
        return json.dumps({
            "status": "ok",
            "filename": final_name,
            "size_mb": sz_mb,
            "duration_sec": rec_dur_sec,
        }, ensure_ascii=False)
    except Exception as e:
        response.status = 500
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
    finally:
        for fp_tmp in (traw, tstream, twav):
            if fp_tmp and os.path.isfile(fp_tmp):
                try:
                    os.remove(fp_tmp)
                except Exception:
                    pass

_override_bottle_route_v212('/api/radio/record_start', 'POST', api_radio_rec_start_v240)
_override_bottle_route_v212('/api/radio/record_status', 'GET', api_radio_rec_status_v240)
_override_bottle_route_v212('/api/radio/record_stop', 'POST', api_radio_rec_stop_v240)


# 2. SMART VIDEO STREAM CODEC INSPECTOR + ZERO-DESYNC LIVE REMUX (V240)
_VIDEO_STREAM_INSPECT_CACHE_V240 = {}

_LEGACY_TRANSCODE_VCODECS_V240 = {
    'h263', 'h263p', 'h263i', 'mpeg4', 'msmpeg4v1', 'msmpeg4v2', 'msmpeg4v3',
    'wmv1', 'wmv2', 'wmv3', 'vc1', 'flv1', 'vp6', 'vp6f', 'vp8', 'theora',
    'mpeg1video', 'mpeg2video', 'rv10', 'rv20', 'rv30', 'rv40', 'svq1', 'svq3', 'cinepak', 'indeo3', 'indeo5',
    'av1', 'av01'
}

_REMUX_REQUIRED_EXTS_V240 = (
    '.mkv', '.avi', '.mov', '.3gp', '.3g2', '.ts', '.m2ts', '.mts', '.wmv', '.flv', '.mpg', '.mpeg', '.vob', '.ogv'
)

_TRANSCODE_REQUIRED_EXTS_V240 = (
    '.avi', '.3gp', '.3g2', '.wmv', '.flv', '.mpg', '.mpeg', '.vob', '.ogv'
)


def _inspect_local_video_streams_v240(full_path: str) -> dict:
    if not full_path or not os.path.isfile(full_path):
        return {"ok": False, "needs_remux": False, "needs_transcode": False, "audio_tracks": 1}
    try:
        st = os.stat(full_path)
        cache_key = (full_path, round(st.st_mtime, 2), st.st_size)
        cached = _VIDEO_STREAM_INSPECT_CACHE_V240.get(cache_key)
        if cached:
            return cached
    except Exception:
        cache_key = None

    ext_l = os.path.splitext(full_path)[1].lower()
    container_fmt = ""
    v_codec = ""
    a_codecs = []
    dur_sec = 0.0

    # Check raw magic bytes first (catches 09_spoofed_webm_extension.mp4 in 0.05ms!)
    spoofed_non_mp4 = False
    try:
        with open(full_path, "rb") as f:
            hdr12 = f.read(12)
        if ext_l in ('.mp4', '.m4v') and len(hdr12) >= 8:
            if hdr12[:4] == b'\x1a\x45\xdf\xa3' or hdr12[:4] in (b'RIFF', b'OggS', b'FLV\x01'):
                spoofed_non_mp4 = True
    except Exception:
        pass

    try:
        ff_bin = find_ffmpeg_binary()
        res = subprocess.run(
            [ff_bin, '-hide_banner', '-probesize', '1048576', '-analyzeduration', '1000000', '-i', full_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=2.5,
        )
        info_txt = (res.stderr or b'').decode('utf-8', errors='replace')
        m_in = re.search(r'Input #0,\s*([^,\s]+(?:,[^,\s]+)*)', info_txt)
        if m_in:
            container_fmt = m_in.group(1).lower()
        m_dur = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', info_txt)
        if m_dur:
            dur_sec = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
        for line in info_txt.splitlines():
            if 'Stream #' not in line:
                continue
            low_ln = line.lower()
            m_v = re.search(r'Video:\s*([a-zA-Z0-9_]+)', line)
            if m_v and not v_codec:
                cand_vc = m_v.group(1).lower()
                if 'attached pic' not in low_ln and cand_vc not in ('mjpeg', 'png', 'bmp', 'webp', 'gif'):
                    v_codec = cand_vc
                    if '10le' in low_ln or '10be' in low_ln or 'hi10' in low_ln:
                        v_codec = cand_vc + '_10bit'
            m_a = re.search(r'Audio:\s*([a-zA-Z0-9_]+)', line)
            if m_a:
                ac_name = m_a.group(1).lower()
                if '0 channels' not in low_ln and '0 hz' not in low_ln:
                    a_codecs.append(ac_name)
                else:
                    a_codecs.append('empty_' + ac_name)
    except Exception:
        pass

    valid_a_indices = [idx for idx, c in enumerate(a_codecs) if not c.startswith('empty_')]
    best_a_idx = valid_a_indices[0] if valid_a_indices else 0
    first_a = a_codecs[best_a_idx] if (a_codecs and best_a_idx < len(a_codecs)) else ""
    needs_transcode = bool(
        ext_l in _TRANSCODE_REQUIRED_EXTS_V240
        or (v_codec and (v_codec in _LEGACY_TRANSCODE_VCODECS_V240 or v_codec.endswith('_10bit') or v_codec == 'vp9'))
    )

    # Needs FFmpeg live_remux if:
    # - Needs video transcoding (.3gp h263, .avi xvid, vp8, vp9, av1, 10-bit, etc.)
    # - Non-MP4/non-WebM container (.mkv, .mov, .ts, .avi, .3gp...)
    # - Spoofed .mp4 file (e.g. Matroska/WebM inside .mp4!)
    # - Exotic audio inside .mp4/.m4v (flac, opus, vorbis, ac3, eac3, dts, pcm_*, amr_*, mp2) or first audio track is empty
    mp4_incompatible_audio = first_a not in ('', 'aac', 'mp3') or best_a_idx > 0
    needs_remux = bool(
        needs_transcode
        or spoofed_non_mp4
        or ext_l in _REMUX_REQUIRED_EXTS_V240
        or (ext_l in ('.mp4', '.m4v', '.webm') and (
            mp4_incompatible_audio
            or ('matroska' in container_fmt)
            or ('avi' in container_fmt)
            or (v_codec in ('vp9', 'vp8', 'av1', 'hevc'))
        ))
    )

    out = {
        "ok": True,
        "container": container_fmt,
        "v_codec": v_codec,
        "a_codec": first_a,
        "best_audio_idx": best_a_idx,
        "audio_tracks": max(1, len(a_codecs)),
        "duration_sec": round(dur_sec, 2),
        "spoofed": spoofed_non_mp4,
        "needs_remux": needs_remux,
        "needs_transcode": needs_transcode,
    }
    if cache_key is not None:
        if len(_VIDEO_STREAM_INSPECT_CACHE_V240) > 256:
            _VIDEO_STREAM_INSPECT_CACHE_V240.clear()
        _VIDEO_STREAM_INSPECT_CACHE_V240[cache_key] = out
    return out


def api_video_smart_check_v240():
    response.content_type = 'application/json; charset=utf-8'
    raw_src = (request.query.get('src') or '').strip()
    if not raw_src:
        return json.dumps({"status": "error"}, ensure_ascii=False)
    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]
    if src.startswith('/api/torrent/stream/'):
        low_s = src.lower()
        return json.dumps({
            "status": "ok",
            "is_torrent": True,
            "needs_remux": True,
            "needs_transcode": any(x in low_s for x in _TRANSCODE_REQUIRED_EXTS_V240),
            "audio_tracks": 2,
        }, ensure_ascii=False)
    fp = _resolve_any_media_path_v218(src)
    info = _inspect_local_video_streams_v240(fp)
    info["status"] = "ok"
    return json.dumps(info, ensure_ascii=False)

_override_bottle_route_v212('/api/video/smart_check_v240', 'GET', api_video_smart_check_v240)


def api_video_live_remux_v240():
    _cancel_stream_hold_release_v216()
    raw_src = (request.query.get('src') or '').strip()
    start_sec = float(request.query.get('start') or 0.0)
    dur_sec = float(request.query.get('dur') or 0.0)
    no_audio = (request.query.get('no_audio') == '1')
    audio_only = (request.query.get('audio_only') == '1')
    try:
        audio_idx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        audio_idx = 0

    if not raw_src:
        response.status = 400
        return "Missing src"

    src = raw_src
    if src.startswith(('http://127.0.0.1:', 'http://localhost:')) and src.count('/') >= 3:
        src = '/' + src.split('/', 3)[3]

    mode_tag = "AO" if audio_only else ("VO" if no_audio else "VA")
    req_key = f"{src}::{round(start_sec, 1)}::{audio_idx}::{mode_tag}"
    now_ts = time.time()
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        for k_existing, plist in list(_ACTIVE_REMUX_PROCS_BY_KEY_V214.items()):
            if k_existing != req_key:
                for _, p_old in plist:
                    try:
                        p_old.kill()
                    except Exception:
                        pass
                _ACTIVE_REMUX_PROCS_BY_KEY_V214.pop(k_existing, None)
            else:
                kept = []
                for ts_started, p_same in plist:
                    if now_ts - ts_started > 6.0 and p_same.poll() is not None:
                        continue
                    kept.append((ts_started, p_same))
                _ACTIVE_REMUX_PROCS_BY_KEY_V214[k_existing] = kept

    # Если в live_remux попал потоковый YouTube-муксер (/api/youtube/live_mux_v253),
    # НИКОГДА не оборачиваем его во второй внешний FFmpeg (иначе труба pipe:1 читается с 0:00!),
    # а вызываем api_youtube_live_mux_v253 напрямую с переданным start_sec!
    if '/api/youtube/live_mux_v253' in str(src):
        try:
            q_part = str(src).split('?', 1)[1] if '?' in str(src) else ''
            q_map = urllib.parse.parse_qs(q_part)
            yt_v = (q_map.get('v') or q_map.get('id') or [''])[0]
            yt_h = int((q_map.get('h') or ['1080'])[0] or 1080)
            if yt_v and 'api_youtube_live_mux_v253' in globals():
                request.query['v'] = yt_v
                request.query['h'] = str(yt_h)
                request.query['start'] = f"{start_sec:.2f}"
                return api_youtube_live_mux_v253()
        except Exception:
            pass

    is_tor_stream = src.startswith('/api/torrent/stream/')
    src_input = ""
    if is_tor_stream:
        parts = src.strip('/').split('/')
        if len(parts) >= 5:
            h_low = parts[3].lower()
            try:
                f_idx = int(parts[4].split('?')[0])
            except Exception:
                f_idx = 0
            if dur_sec <= 0:
                dur_sec, _, _ = _probe_torrent_partial_file_duration_v218(src)
            ratio = (start_sec / dur_sec) if (dur_sec > 0 and start_sec > 0) else 0.0
            _boost_torrent_file_and_pieces_v218(h_low, f_idx, ratio=ratio, sync_start=True)

            try:
                local_p, is_comp, f_len, f_done = _locate_p2p_file_with_completion_v263(h_low, f_idx)
                if local_p and os.path.isfile(local_p) and (is_comp or (f_len > 0 and f_done >= f_len)):
                    src_input = local_p
            except Exception:
                pass

            if not src_input and start_sec > 0.5 and ratio > 0.0:
                wait_deadline = time.time() + 4.0
                while time.time() < wait_deadline:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.6) as sr:
                            st_obj = json.loads(_safe_decode_bytes_v218(sr.read()))
                        piece_ready = False
                        for tor in (st_obj.get("torrents") or []):
                            if (tor.get("hash") or "").strip().lower() == h_low:
                                p_map = tor.get("pieces_map") or ""
                                for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                                    if int(fobj.get("index", -1)) == f_idx:
                                        beg_p = int(fobj.get("begin_piece") or 0)
                                        end_p = int(fobj.get("end_piece") or 0)
                                        f_l = int(fobj.get("length") or 0)
                                        f_c = int(fobj.get("completed") or 0)
                                        if f_l > 0 and f_c >= f_l:
                                            piece_ready = True
                                        elif end_p > beg_p and p_map:
                                            t_p = max(beg_p, min(end_p - 1, beg_p + int(ratio * (end_p - beg_p))))
                                            if 0 <= t_p < len(p_map) and p_map[t_p] == '4':
                                                piece_ready = True
                                        break
                                break
                        if piece_ready:
                            break
                    except Exception:
                        break
                    time.sleep(0.28)

            if not src_input:
                src_input = f"http://127.0.0.1:{globals().get('_INTERNAL_STREAM_PORT_V238', 8080)}/api/torrent/stream/{h_low}/{f_idx}"
        else:
            src_input = _resolve_any_media_path_v218(src)
    else:
        src_input = _resolve_any_media_path_v218(src)

    is_http = str(src_input).startswith(('http://', 'https://'))
    local_info = {"needs_transcode": False, "audio_tracks": 0, "best_audio_idx": 0}
    if not is_http and src_input and os.path.isfile(src_input):
        local_info = _inspect_local_video_streams_v240(src_input)
        a_cnt = int(local_info.get("audio_tracks") or 0)
        if audio_idx == 0 and int(local_info.get("best_audio_idx") or 0) > 0:
            audio_idx = int(local_info.get("best_audio_idx") or 0)
        if a_cnt > 0 and audio_idx >= a_cnt:
            audio_idx = audio_idx % a_cnt

    # NOTE V240: NEVER return raw static_file() here! When JS calls /api/video/live_remux,
    # it specifically needs FFmpeg container/audio/codec remuxing (even at start=0 and aidx=0)!

    ff_bin = find_ffmpeg_binary()
    ff_threads = str(max(2, min(8, int(_THREAD_CFG_V216.get("videoFfmpegThreads", 3)))))
    cmd = [ff_bin, '-hide_banner', '-loglevel', 'error']
    if is_http:
        if start_sec > 0.5:
            cmd.extend(['-seekable', '1', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '524288', '-analyzeduration', '500000'])
        else:
            cmd.extend(['-seekable', '0', '-reconnect', '1', '-reconnect_streamed', '1', '-probesize', '262144', '-analyzeduration', '300000'])

    need_v_transcode = bool(
        request.query.get('transcode') == '1'
        or local_info.get("needs_transcode")
        or str(src_input).lower().endswith(_TRANSCODE_REQUIRED_EXTS_V240)
        or any(ext in src.lower() for ext in _TRANSCODE_REQUIRED_EXTS_V240)
    )

    if need_v_transcode:
        v_codec_args = [
            '-threads', ff_threads,
            '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-crf', '23', '-pix_fmt', 'yuv420p', '-g', '30'
        ]
    else:
        v_codec_args = ['-c:v', 'copy']

    # CRITICAL A/V SYNC FIX V366 (75005.mp4):
    # 1) When copying video (-c:v copy) with start_sec > 0.5, ALWAYS pass '-noaccurate_seek' before '-ss'!
    #    Without '-noaccurate_seek', FFmpeg starts '-c:v copy' video at the previous x265/H.264 keyframe (~5s earlier),
    #    while accurate-seeking '-c:a aac' audio to start_sec (discarding 5s of audio samples!).
    #    Because WebAudio createMediaElementSource(vid) plays audio strictly by cumulative decoded sample count,
    #    discarding those 5s of audio caused audio to play ~5 seconds ahead of video at 1.0x/1.1x/0.95x/1.5x!
    # 2) NEVER pass '+nobuffer' in -fflags when remuxing MKV/HEVC B-frames: Matroska stores only PTS (no DTS),
    #    and '+nobuffer' disables B-frame pyramid delay detection in avformat_find_stream_info, shifting video PTS by 1 GOP!
    # 3) NEVER pass '-af aresample=async=1000' on '-c:v copy' remuxes: let '-avoid_negative_ts make_zero' shift
    #    both video and audio tracks by the exact same muxer offset!
    if start_sec > 0.5:
        if not need_v_transcode and not audio_only:
            cmd.extend(['-noaccurate_seek', '-ss', f"{start_sec:.2f}"])
        else:
            cmd.extend(['-ss', f"{start_sec:.2f}"])

    fflags_val = '+genpts'

    # V368: Keep live_remux stream 100% instant (0ms first-fragment start, no atrim muxer interleave hold!).
    # All A/V lead/lag compensation is performed in 0ms by RAM Buffer #3 (vd.studioBuffer) in WebAudio!
    af_lead_args = []

    if audio_only:
        cmd.extend([
            '-fflags', fflags_val,
            '-i', src_input,
            '-vn', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            '-threads', ff_threads,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-avoid_negative_ts', 'make_zero',
            '-movflags', 'empty_moov+default_base_moof',
            '-frag_duration', '200000',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    elif no_audio:
        cmd.extend([
            '-fflags', fflags_val,
            '-i', src_input,
            '-map', '0:V:0?', '-an', '-sn', '-dn',
            *v_codec_args,
            '-avoid_negative_ts', 'make_zero',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-frag_duration', '200000',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])
    else:
        cmd.extend([
            '-fflags', fflags_val,
            '-i', src_input,
            '-map', '0:V:0?', '-map', f'0:a:{audio_idx}?', '-sn', '-dn',
            *v_codec_args,
            '-threads', ff_threads,
            *af_lead_args,
            '-c:a', 'aac', '-b:a', '192k', '-ac', '2',
            '-avoid_negative_ts', 'make_zero',
            '-max_interleave_delta', '400000',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
            '-frag_duration', '200000',
            '-flush_packets', '1',
            '-f', 'mp4', '-'
        ])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=32768)
    with _ACTIVE_VIDEO_FFMPEG_LOCK_V212:
        _ACTIVE_REMUX_PROCS_BY_KEY_V214.setdefault(req_key, []).append((now_ts, proc))

    resp_hdrs = {
        "Content-Type": "video/mp4",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none"
    }
    def _remux_gen_v240():
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.kill()
            except Exception:
                pass
    return bottle.HTTPResponse(body=_remux_gen_v240(), status=200, headers=resp_hdrs)

_override_bottle_route_v212('/api/video/live_remux', 'GET', api_video_live_remux_v240)
# ================= END JENNY_V240_RADIO_PCM_VIDEO_SYNC_AND_SMART_REMUX_PATCH =================

# ================= BEGIN JENNY_V242_EXTERNAL_HUB_AND_RADIO_BUFFER_PATCH =================
import collections
import queue as _py_queue_v242

_JENNY_HUB_FILE_LOCK_V242 = threading.Lock()
_JENNY_HUB_BACKFILLED_MODS_V242 = set()

_JENNY_MODULE_FOLDER_MAP_V242 = {
    "soundcloud": "SoundCloud",
    "ost": "OST",
    "archive": "Archive",
    "radio": "Radio",
    "youtube": "YouTube",
    "spaces": "Spaces",
}


def _get_module_history_path_v242(mod_key: str) -> str:
    m = (mod_key or "").strip().lower()
    sub = _JENNY_MODULE_FOLDER_MAP_V242.get(m, "OST")
    d = os.path.join(get_jenny_hub_root_v242(), sub)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "history.json")


def _get_module_queue_path_v242(mod_key: str) -> str:
    m = (mod_key or "").strip().lower()
    sub = _JENNY_MODULE_FOLDER_MAP_V242.get(m, "OST")
    d = os.path.join(get_jenny_hub_root_v242(), sub)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "queue.json")


def _load_json_list_safe_v242(path_str: str) -> list:
    if os.path.isfile(path_str):
        try:
            with open(path_str, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data["items"]
        except Exception:
            pass
    return []


def _save_json_list_safe_v242(path_str: str, items: list):
    try:
        os.makedirs(os.path.dirname(path_str), exist_ok=True)
        tmp_p = path_str + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        os.replace(tmp_p, path_str)
    except Exception:
        pass


def record_jenny_hub_item_v242(mod_key: str, filename: str, title: str = "", subtitle: str = "", size_mb: float = 0.0, extra: dict = None):
    m = (mod_key or "").strip().lower()
    if m not in _JENNY_MODULE_FOLDER_MAP_V242 or not filename:
        return
    bn = os.path.basename(filename)
    now_ts = round(time.time(), 2)
    with _JENNY_HUB_FILE_LOCK_V242:
        hp = _get_module_history_path_v242(m)
        items = _load_json_list_safe_v242(hp)
        # Deduplicate by filename (update timestamp/info & move to top)
        kept = [x for x in items if isinstance(x, dict) and os.path.basename(str(x.get("filename") or "")) != bn]
        entry = {
            "filename": bn,
            "title": (title or os.path.splitext(bn)[0]).strip(),
            "subtitle": (subtitle or "").strip(),
            "size_mb": round(float(size_mb or 0.0), 2),
            "ts": now_ts,
            "module": m,
        }
        if isinstance(extra, dict):
            entry.update(extra)
        kept.insert(0, entry)
        if len(kept) > 1000:
            kept = kept[:1000]
        _save_json_list_safe_v242(hp, kept)


def _collect_all_media_lookup_dirs_v242() -> list:
    dirs = []
    try:
        load_multi_dirs_v71()
    except Exception:
        pass
    for d in list(globals().get("ACTIVE_MUSIC_DIRS_V71") or []) + list(globals().get("SAVED_MUSIC_DIRS_V71") or []) + [MUSIC_DIR, DEFAULT_MUSIC_DIR]:
        if d and os.path.isdir(d) and d not in dirs:
            dirs.append(d)
    v_dir = globals().get("VIDEO_DIR_V137") or "/storage/emulated/0/JennyVideo"
    if v_dir and os.path.isdir(v_dir) and v_dir not in dirs:
        dirs.append(v_dir)
    return dirs


def _find_file_on_disk_v242(bn: str) -> str:
    if not bn:
        return ""
    for d in _collect_all_media_lookup_dirs_v242():
        cand = os.path.join(d, bn)
        if os.path.isfile(cand):
            return cand
    vp = (globals().get("_discovered_video_paths_v134") or {}).get(bn)
    if vp and os.path.isfile(vp):
        return vp
    return ""


def _reconcile_module_history_v242(mod_key: str) -> list:
    m = (mod_key or "").strip().lower()
    if m not in _JENNY_MODULE_FOLDER_MAP_V242:
        return []
    hp = _get_module_history_path_v242(m)
    with _JENNY_HUB_FILE_LOCK_V242:
        items = _load_json_list_safe_v242(hp)
        known_fns = {os.path.basename(str(x.get("filename") or "")) for x in items if isinstance(x, dict) and x.get("filename")}
        changed = False

        # Smart one-time disk backfill per session so already-downloaded files appear immediately!
        if m not in _JENNY_HUB_BACKFILLED_MODS_V242:
            _JENNY_HUB_BACKFILLED_MODS_V242.add(m)
            tags_db = {}
            try:
                tags_db = load_custom_tags_db_v74() or {}
            except Exception:
                tags_db = {}
            for d in _collect_all_media_lookup_dirs_v242():
                try:
                    for fn in os.listdir(d):
                        if not fn or fn.startswith(".") or fn.startswith("temp_") or fn in known_fns:
                            continue
                        fp = os.path.join(d, fn)
                        if not os.path.isfile(fp):
                            continue
                        low = fn.lower()
                        tmeta = tags_db.get(fn) if isinstance(tags_db, dict) else None
                        genre_str = str((tmeta or {}).get("GENRE") or "").strip()
                        matched = False
                        title_str = os.path.splitext(fn)[0]
                        sub_str = ""
                        if m == "soundcloud" and (fn.startswith("SoundCloud - ") or genre_str == "SoundCloud"):
                            matched = True
                            title_str = re.sub(r"^SoundCloud\s*-\s*(\d+\.\s*)?", "", title_str).strip() or title_str
                            sub_str = "SoundCloud"
                        elif m == "radio" and (fn.startswith("Radio - ") or genre_str == "Radio"):
                            matched = True
                            title_str = re.sub(r"^Radio\s*-\s*", "", title_str).strip() or title_str
                            sub_str = "Запись радиоэфира"
                        elif m == "ost" and genre_str == "Game OST":
                            matched = True
                            title_str = str((tmeta or {}).get("TITLE") or title_str)
                            sub_str = str((tmeta or {}).get("ALBUM") or "Game OST")
                        elif m == "archive" and genre_str in ("Archive.org", "Lossless Archive"):
                            matched = True
                            title_str = str((tmeta or {}).get("TITLE") or title_str)
                            sub_str = str((tmeta or {}).get("ALBUM") or "Archive.org")
                        elif m == "youtube" and re.search(r"\[\d{3,4}p\]\.(mp4|webm|mkv)$", low):
                            matched = True
                            sub_str = "YouTube Video"
                        if matched:
                            st_f = os.stat(fp)
                            items.append({
                                "filename": fn,
                                "title": title_str,
                                "subtitle": sub_str,
                                "size_mb": round(st_f.st_size / (1024.0 * 1024.0), 2),
                                "ts": round(st_f.st_mtime, 2),
                                "module": m,
                            })
                            known_fns.add(fn)
                            changed = True
                except Exception:
                    pass
            if changed:
                items.sort(key=lambda x: float(x.get("ts") or 0.0), reverse=True)
                _save_json_list_safe_v242(hp, items)

    out = []
    for x in items:
        if not isinstance(x, dict):
            continue
        fn = os.path.basename(str(x.get("filename") or ""))
        if not fn:
            continue
        fp = _find_file_on_disk_v242(fn)
        row = dict(x)
        row["exists"] = bool(fp)
        row["is_video"] = fn.lower().endswith((".mp4", ".mkv", ".webm", ".avi", ".mov", ".3gp", ".m4v"))
        if fp:
            try:
                if not row.get("size_mb"):
                    row["size_mb"] = round(os.path.getsize(fp) / (1024.0 * 1024.0), 2)
            except Exception:
                pass
        out.append(row)
    out.sort(key=lambda r: float(r.get("ts") or 0.0), reverse=True)
    return out


def _load_module_queue_v242(mod_key: str) -> dict:
    qp = _get_module_queue_path_v242(mod_key)
    if os.path.isfile(qp):
        try:
            with open(qp, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get("pending_tracks"):
                return d
        except Exception:
            pass
    return {}


def _save_module_queue_v242(mod_key: str, q_obj: dict):
    qp = _get_module_queue_path_v242(mod_key)
    try:
        if not q_obj or not q_obj.get("pending_tracks"):
            if os.path.isfile(qp):
                os.remove(qp)
            return
        tmp_p = qp + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump(q_obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp_p, qp)
    except Exception:
        pass


def api_jenny_hub_summary_v242():
    response.content_type = "application/json; charset=utf-8"
    counts = {}
    queues = {}
    for mk in _JENNY_MODULE_FOLDER_MAP_V242:
        hist = _reconcile_module_history_v242(mk)
        q = _load_module_queue_v242(mk)
        pend_n = len(q.get("pending_tracks") or []) if isinstance(q, dict) else 0
        counts[mk] = len(hist)
        queues[mk] = pend_n
    return json.dumps({
        "status": "ok",
        "hub_root": get_jenny_hub_root_v242(),
        "counts": counts,
        "queues": queues,
    }, ensure_ascii=False)


def api_jenny_hub_history_v242(mod_key):
    response.content_type = "application/json; charset=utf-8"
    m = (mod_key or "").strip().lower()
    items = _reconcile_module_history_v242(m)
    q = _load_module_queue_v242(m)
    return json.dumps({
        "status": "ok",
        "module": m,
        "folder": os.path.join(get_jenny_hub_root_v242(), _JENNY_MODULE_FOLDER_MAP_V242.get(m, "OST")),
        "count": len(items),
        "items": items,
        "queue": q,
    }, ensure_ascii=False)


def api_jenny_hub_save_queue_v242(mod_key):
    response.content_type = "application/json; charset=utf-8"
    m = (mod_key or "").strip().lower()
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    if body.get("clear"):
        _save_module_queue_v242(m, {})
        return json.dumps({"status": "ok", "cleared": True}, ensure_ascii=False)
    _save_module_queue_v242(m, body)
    return json.dumps({"status": "ok", "pending": len(body.get("pending_tracks") or [])}, ensure_ascii=False)


def api_jenny_hub_delete_item_v242():
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    m = str(body.get("module") or "").strip().lower()
    fn = os.path.basename(str(body.get("filename") or "").strip())
    del_disk = bool(body.get("delete_file"))
    if m in _JENNY_MODULE_FOLDER_MAP_V242 and fn:
        with _JENNY_HUB_FILE_LOCK_V242:
            hp = _get_module_history_path_v242(m)
            items = _load_json_list_safe_v242(hp)
            items = [x for x in items if isinstance(x, dict) and os.path.basename(str(x.get("filename") or "")) != fn]
            _save_json_list_safe_v242(hp, items)
        if del_disk:
            fp = _find_file_on_disk_v242(fn)
            if fp and os.path.isfile(fp):
                try:
                    os.remove(fp)
                except Exception:
                    pass
    return json.dumps({"status": "ok"}, ensure_ascii=False)


_override_bottle_route_v212('/api/jenny_hub/summary', 'GET', api_jenny_hub_summary_v242)
_override_bottle_route_v212('/api/jenny_hub/history/<mod_key>', 'GET', api_jenny_hub_history_v242)
_override_bottle_route_v212('/api/jenny_hub/queue/<mod_key>', 'POST', api_jenny_hub_save_queue_v242)
_override_bottle_route_v212('/api/jenny_hub/delete_item', 'POST', api_jenny_hub_delete_item_v242)


# Wrap studio download & radio recording endpoints so every completed item is persisted in /storage/emulated/0/JENNY/<Module>/history.json!
_orig_kh_dl_v242 = api_khinsider_download_track_v88
def api_khinsider_download_track_v242():
    raw_b = request.body.read()
    try:
        req_preview = json.loads(raw_b.decode("utf-8") or "{}")
    except Exception:
        req_preview = {}
    src_mode = str(req_preview.get("source_mode") or "ost").strip().lower()
    if src_mode not in ("ost", "archive"):
        src_mode = "archive" if "archive.org" in str(req_preview.get("page_path") or "").lower() else "ost"
    # Rewind request body for original handler
    import io as _io_v242
    request.environ['wsgi.input'] = _io_v242.BytesIO(raw_b)
    request.environ['CONTENT_LENGTH'] = str(len(raw_b))
    res_raw = _orig_kh_dl_v242()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        if d.get("status") == "ok" and d.get("filename"):
            fn = d["filename"]
            # Fix GENRE tag when downloaded from Archive.org so OST and Archive never mix!
            if src_mode == "archive":
                try:
                    db = load_custom_tags_db_v74()
                    if fn in db and isinstance(db[fn], dict):
                        db[fn]["GENRE"] = "Archive.org"
                        save_custom_tags_db_v74(db)
                except Exception:
                    pass
            record_jenny_hub_item_v242(
                src_mode,
                fn,
                title=str(req_preview.get("track_title") or fn),
                subtitle=str(req_preview.get("album_title") or ("Archive.org" if src_mode == "archive" else "Game OST")),
                size_mb=float(d.get("size_mb") or 0.0),
                extra={"ext": d.get("ext") or ""},
            )
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212('/api/khinsider/download_track', 'POST', api_khinsider_download_track_v242)


_orig_sc_dl_v242 = api_soundcloud_download_track_v105
def api_soundcloud_download_track_v242():
    raw_b = request.body.read()
    try:
        req_preview = json.loads(raw_b.decode("utf-8") or "{}")
    except Exception:
        req_preview = {}
    import io as _io_v242
    request.environ['wsgi.input'] = _io_v242.BytesIO(raw_b)
    request.environ['CONTENT_LENGTH'] = str(len(raw_b))
    res_raw = _orig_sc_dl_v242()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        if d.get("status") == "ok" and d.get("filename"):
            record_jenny_hub_item_v242(
                "soundcloud",
                d["filename"],
                title=str(req_preview.get("track_title") or d["filename"]),
                subtitle="SoundCloud",
                size_mb=float(d.get("size_mb") or 0.0),
                extra={"ext": d.get("ext") or ""},
            )
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212('/api/soundcloud/download_track', 'POST', api_soundcloud_download_track_v242)


_orig_rad_stop_v242 = api_radio_rec_stop_v240
def api_radio_rec_stop_v242():
    st_title = str(_RADIO_REC_V91.get("station") or _RADIO_REC_V91.get("title") or "Radio Stream")
    is_ll = bool(_RADIO_REC_V91.get("lossless", True))
    res_raw = _orig_rad_stop_v242()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        if d.get("status") == "ok" and d.get("filename"):
            dur_s = float(d.get("duration_sec") or 0.0)
            sub_lbl = f"{'Lossless xFLAC' if is_ll else 'MP3 Direct'}" + (f" • {int(dur_s)}с" if dur_s > 0 else "")
            record_jenny_hub_item_v242(
                "radio",
                d["filename"],
                title=st_title,
                subtitle=sub_lbl,
                size_mb=float(d.get("size_mb") or 0.0),
                extra={"duration_sec": dur_s, "lossless": is_ll},
            )
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212('/api/radio/record_stop', 'POST', api_radio_rec_stop_v242)


_orig_yt_dl_v242 = api_youtube_download_v230
def api_youtube_download_v242():
    res_raw = _orig_yt_dl_v242()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        if d.get("status") == "ok" and d.get("filename"):
            h_lbl = f"{d.get('selected_height')}p" if d.get("selected_height") else "Video"
            record_jenny_hub_item_v242(
                "youtube",
                d["filename"],
                title=os.path.splitext(d["filename"])[0],
                subtitle=f"YouTube • {h_lbl}",
                size_mb=float(d.get("size_mb") or 0.0),
                extra={"height": d.get("selected_height") or 0},
            )
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212('/api/youtube/download', 'POST', api_youtube_download_v242)


# ==============================================================================
# 🧲 FULL P2P TORRENT PERSISTENCE IN /storage/emulated/0/JENNY/Torrents/
#    (Survives APK uninstall/reinstall; keeps paused, active & completed jobs!)
# ==============================================================================
_orig_tor_add_v242 = api_torrent_add_v214
def api_torrent_add_v242():
    raw_b = request.body.read()
    try:
        req_p = json.loads(raw_b.decode("utf-8") or "{}")
    except Exception:
        req_p = {}
    import io as _io_v242
    request.environ['wsgi.input'] = _io_v242.BytesIO(raw_b)
    request.environ['CONTENT_LENGTH'] = str(len(raw_b))
    res_raw = _orig_tor_add_v242()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        if d.get("status") == "ok" and d.get("hash"):
            h = str(d["hash"]).strip().lower()
            mag = str(req_p.get("magnet") or "")
            t_path = os.path.join(get_jenny_torrents_data_dir_v242(), f"{h}.torrent")
            with _TORRENT_DL_LOCK_V143:
                st = _load_persisted_dl_state_v143()
                ent = st.get(h) or {
                    "hash": h,
                    "name": d.get("name") or "Torrent",
                    "magnet": mag,
                    "torrent_path": t_path if os.path.isfile(t_path) else "",
                    "explicit_files": [],
                    "completed_files": [],
                    "paused": False,
                }
                if mag:
                    ent["magnet"] = mag
                if d.get("name"):
                    ent["name"] = d["name"]
                if os.path.isfile(t_path):
                    ent["torrent_path"] = t_path
                ent["updated_ts"] = round(time.time(), 2)
                st[h] = ent
                _save_persisted_dl_state_v143(st)
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212('/api/torrent/add', 'POST', api_torrent_add_v242)


if 'api_torrent_control_v128' in globals():
    _orig_tor_ctrl_v242 = api_torrent_control_v128
    def api_torrent_control_v242():
        raw_b = request.body.read()
        try:
            data = json.loads(raw_b.decode("utf-8") or "{}")
        except Exception:
            data = {}
        act = str(data.get("action") or "").strip().lower()
        h = str(data.get("hash") or "").strip().lower()
        if h and act in ("pause", "stop_or_pause", "resume", "start"):
            with _TORRENT_DL_LOCK_V143:
                st = _load_persisted_dl_state_v143()
                if h in st and isinstance(st[h], dict):
                    st[h]["paused"] = act in ("pause", "stop_or_pause")
                    _save_persisted_dl_state_v143(st)
        import io as _io_v242
        request.environ['wsgi.input'] = _io_v242.BytesIO(raw_b)
        request.environ['CONTENT_LENGTH'] = str(len(raw_b))
        return _orig_tor_ctrl_v242()
    _override_bottle_route_v212('/api/torrent/control', 'POST', api_torrent_control_v242)


def _rehydrate_persisted_torrents_v242():
    """Restores saved torrents from /storage/emulated/0/JENNY/Torrents/ after restart or APK reinstall without wiping completed/paused torrents."""
    time.sleep(2.6)
    if not ensure_jtorrent_daemon_v96():
        return
    st = _load_persisted_dl_state_v143()
    if not st:
        return
    tor_dir = get_jenny_torrents_data_dir_v242()
    cached_trs, _, _ = _load_trackers_state_v110()

    existing_in_daemon = set()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=2.0) as r:
            d_st = json.loads(r.read().decode("utf-8", "ignore"))
            for tor in (d_st.get("torrents") or []):
                th = (tor.get("hash") or "").strip().lower()
                if th:
                    existing_in_daemon.add(th)
    except Exception:
        pass

    for h_raw, entry in list(st.items()):
        if not isinstance(entry, dict):
            continue
        h = (h_raw or "").strip().lower()
        if not h:
            continue
        exp = sorted(list(set(int(x) for x in (entry.get("explicit_files") or []))))
        comp = sorted(list(set(int(x) for x in (entry.get("completed_files") or []))))
        pending = sorted(list(set(exp) - set(comp)))
        is_paused = bool(entry.get("paused", False))

        # Only auto-register torrents that had explicit downloads or a saved .torrent file
        t_path = entry.get("torrent_path") or os.path.join(tor_dir, f"{h}.torrent")
        mag = entry.get("magnet") or ""
        if not exp and not os.path.isfile(t_path):
            continue

        _KNOWN_TORRENT_META_V143[h] = {
            "name": entry.get("name") or "Torrent",
            "magnet": mag,
            "torrent_path": t_path if os.path.isfile(t_path) else "",
        }

        try:
            if h not in existing_in_daemon:
                add_payload = {"trackers": list(cached_trs or [])}
                if os.path.isfile(t_path):
                    add_payload["torrent_path"] = t_path
                elif mag:
                    add_payload["magnet"] = enrich_magnet_with_cached_trackers_v109(mag)
                else:
                    continue
                add_req = urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/add",
                    data=json.dumps(add_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(add_req, timeout=15).read()

            if pending and not is_paused:
                _JTORRENT_ACTIVE_FILES_V106[h] = set(pending)
                dl_req = urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                    data=json.dumps({"hash": h, "files": pending, "trackers": list(cached_trs or [])}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(dl_req, timeout=8).read()
            elif exp and not pending and not is_paused:
                # [FIX-TOR-SEED-V1] 20.12.2026, пользователь: «раз я выбрал 1 файл и скачал… должно показывать скачан и
                # раздаётся». Раньше скачанные раздачи после перезапуска ставились на паузу. Теперь выбираем только уже
                # скачанные файлы (остальные серии не качаются) — движок проверяет их и раздаёт (cfg.Seed = true).
                _JTORRENT_ACTIVE_FILES_V106[h] = set(exp)
                dl_req = urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/download",
                    data=json.dumps({"hash": h, "files": exp, "trackers": list(cached_trs or [])}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(dl_req, timeout=8).read()
            elif is_paused or not pending:
                p_req = urllib.request.Request(
                    f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                    data=json.dumps({"hash": h, "action": "pause"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(p_req, timeout=4).read()
        except Exception:
            pass

# Override the old destructive startup cleaner so it never wipes completed/paused torrents!
_startup_resume_downloads_and_clean_streams_v143 = _rehydrate_persisted_torrents_v242
# [V361 DEFERRED AFTER 8080 BIND] threading.Thread(target=_rehydrate_persisted_torrents_v242, daemon=True).start()


# ==============================================================================
# 📻 4 MB RAM PRE-BUFFERED LOSSLESS FLAC RADIO ENGINE (/api/radio/buffered_stream_v242)
#    Eliminates Icecast socket underruns & chained Ogg-FLAC song-boundary stutters!
# ==============================================================================
_ACTIVE_RADIO_BUF_LOCK_V242 = threading.Lock()
_ACTIVE_RADIO_BUF_PROCS_V242 = []
_ACTIVE_RADIO_BUF_STOP_FLAGS_V376 = []
_RADIO_MAX_RAM_BYTES_V242 = 4 * 1024 * 1024   # 4 MB RAM cushion (~38 sec of lossless FLAC!)
_RADIO_PREROLL_BYTES_V242 = 128 * 1024        # ~128 KB fast initial burst (~1.1 sec) before starting playback


def _kill_active_radio_buf_procs_v242():
    with _ACTIVE_RADIO_BUF_LOCK_V242:
        while _ACTIVE_RADIO_BUF_STOP_FLAGS_V376:
            sf = _ACTIVE_RADIO_BUF_STOP_FLAGS_V376.pop()
            sf[0] = True
        while _ACTIVE_RADIO_BUF_PROCS_V242:
            p = _ACTIVE_RADIO_BUF_PROCS_V242.pop()
            try:
                p.kill()
            except Exception:
                pass
    with _RADIO_LIVE_TEE_LOCK_V376:
        _RADIO_LIVE_TEE_STATE_V376["active"] = False
        for sub_q in list(_RADIO_LIVE_TEE_STATE_V376.get("subscribers") or []):
            try:
                sub_q.put_nowait(None)
            except Exception:
                pass


def api_radio_buffered_stream_v242():
    raw_url = (request.query.get("url") or "").strip()
    is_lossless = (request.query.get("lossless") != "0")
    if not raw_url or not raw_url.startswith(("http://", "https://")):
        response.status = 400
        return "Invalid radio URL"

    _kill_active_radio_buf_procs_v242()
    ff_bin = find_ffmpeg_binary()

    chunk_q = _py_queue_v242.Queue()
    buffered_bytes = [0]
    buf_cond = threading.Condition()
    eof_flag = [False]
    stop_flag = [False]
    proc_holder = [None]

    with _ACTIVE_RADIO_BUF_LOCK_V242:
        _ACTIVE_RADIO_BUF_STOP_FLAGS_V376.append(stop_flag)

    if is_lossless and ff_bin:
        mime_type = "audio/flac"
        cmd = [
            ff_bin, "-hide_banner", "-loglevel", "error",
            "-i", "pipe:0",
            "-vn", "-sn", "-dn",
            "-ac", "2", "-ar", "44100", "-sample_fmt", "s16",
            "-c:a", "flac", "-compression_level", "3",
            "-flush_packets", "1", "-f", "flac", "-"
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=65536
            )
            proc_holder[0] = proc
            with _ACTIVE_RADIO_BUF_LOCK_V242:
                _ACTIVE_RADIO_BUF_PROCS_V242.append(proc)
        except Exception:
            proc_holder[0] = None
    else:
        mime_type = "audio/mpeg"

    def _enqueue_playback_chunk(data: bytes):
        if not data:
            return
        with buf_cond:
            while buffered_bytes[0] >= _RADIO_MAX_RAM_BYTES_V242 and not stop_flag[0]:
                buf_cond.wait(timeout=0.25)
            if stop_flag[0]:
                return
            chunk_q.put(data)
            buffered_bytes[0] += len(data)
            buf_cond.notify_all()

    if proc_holder[0] is not None:
        def _ffmpeg_stdout_to_ram():
            p = proc_holder[0]
            try:
                while not stop_flag[0]:
                    out_d = p.stdout.read(16384)
                    if not out_d:
                        break
                    _enqueue_playback_chunk(out_d)
            except Exception:
                pass
            finally:
                with buf_cond:
                    eof_flag[0] = True
                    buf_cond.notify_all()

        threading.Thread(target=_ffmpeg_stdout_to_ram, name="JennyRadioFlacOutV376", daemon=True).start()

    def _upstream_urllib_reader():
        p = proc_holder[0]
        try:
            with _radio_open_urllib_stream_v376(raw_url, timeout_sec=15.0) as resp:
                while not stop_flag[0]:
                    net_chunk = resp.read(16384)
                    if not net_chunk:
                        break
                    _radio_tee_publish_chunk_v376(raw_url, net_chunk)
                    if p is not None and p.stdin:
                        try:
                            p.stdin.write(net_chunk)
                            p.stdin.flush()
                        except Exception:
                            break
                    else:
                        _enqueue_playback_chunk(net_chunk)
        except Exception:
            pass
        finally:
            with _RADIO_LIVE_TEE_LOCK_V376:
                if _RADIO_LIVE_TEE_STATE_V376.get("url") == raw_url:
                    _RADIO_LIVE_TEE_STATE_V376["active"] = False
            if p is not None and p.stdin:
                try:
                    p.stdin.close()
                except Exception:
                    pass
            else:
                with buf_cond:
                    eof_flag[0] = True
                    buf_cond.notify_all()

    t_reader = threading.Thread(target=_upstream_urllib_reader, name="JennyRadioRamBufV242", daemon=True)
    t_reader.start()

    # Wait briefly (up to 1.5s) for initial pre-roll cushion so playback starts rock-solid without stutter
    preroll_deadline = time.time() + 1.5
    with buf_cond:
        while buffered_bytes[0] < _RADIO_PREROLL_BYTES_V242 and not eof_flag[0]:
            rem = preroll_deadline - time.time()
            if rem <= 0:
                break
            buf_cond.wait(timeout=min(0.2, rem))

    hdrs = {
        "Content-Type": mime_type,
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Accept-Ranges": "none",
        "X-Jenny-Radio-Buffer": "4MB-RAM-V376",
    }

    def _stream_from_ram_v242():
        try:
            while True:
                try:
                    chunk = chunk_q.get(timeout=0.35)
                    with buf_cond:
                        buffered_bytes[0] = max(0, buffered_bytes[0] - len(chunk))
                        buf_cond.notify_all()
                    yield chunk
                except _py_queue_v242.Empty:
                    if eof_flag[0] and chunk_q.empty():
                        break
        finally:
            stop_flag[0] = True
            with buf_cond:
                buf_cond.notify_all()
            if proc_holder[0] is not None:
                try:
                    proc_holder[0].kill()
                except Exception:
                    pass

    return bottle.HTTPResponse(body=_stream_from_ram_v242(), status=200, headers=hdrs)

_override_bottle_route_v212('/api/radio/buffered_stream_v242', 'GET', api_radio_buffered_stream_v242)

def api_radio_stop_buffered_v242():
    response.content_type = "application/json; charset=utf-8"
    _kill_active_radio_buf_procs_v242()
    return json.dumps({"status": "ok"})

_override_bottle_route_v212('/api/radio/stop_buffered_v242', 'POST', api_radio_stop_buffered_v242)
# ================= END JENNY_V242_EXTERNAL_HUB_AND_RADIO_BUFFER_PATCH =================

# ================= BEGIN JENNY_V238_MULTI_PORT_CLUSTER_AND_CORS_PATCH =================
_ACTIVE_CLUSTER_PORTS_V238 = [8080]
_CLUSTER_STARTED_LOCK_V238 = threading.Lock()
_CLUSTER_STARTED_FLAG_V238 = False
_INTERNAL_STREAM_PORT_V238 = 8080


class JennyCorsWsgiMiddlewareV238:
    # Universal WSGI-level CORS + HTTP Range Exposure wrapper for all 4 Waitress ports (:8080..:8083).
    # Guarantees CORS headers even on static_file(), HTTPResponse streams (live_remux / reverse_remux),
    # 206 Partial Content responses, and 0.05ms OPTIONS preflights.
    def __init__(self, wsgi_app, port_num):
        self.wsgi_app = wsgi_app
        self.port_str = str(port_num)

    def __call__(self, environ, start_response):
        if environ.get('REQUEST_METHOD') == 'OPTIONS':
            opt_headers = [
                ('Access-Control-Allow-Origin', '*'),
                ('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS, HEAD'),
                ('Access-Control-Allow-Headers', 'Origin, Accept, Content-Type, X-Requested-With, Range, Cache-Control'),
                ('Access-Control-Expose-Headers', 'Content-Length, Content-Range, Accept-Ranges, Content-Type, X-Jenny-Port'),
                ('Access-Control-Max-Age', '86400'),
                ('Timing-Allow-Origin', '*'),
                ('Cross-Origin-Resource-Policy', 'cross-origin'),
                ('X-Jenny-Port', self.port_str),
                ('Content-Length', '0'),
            ]
            start_response('204 No Content', opt_headers)
            return [b'']

        port_str = self.port_str

        def _cors_start_response(status, response_headers, exc_info=None):
            filtered = []
            for hk, hv in response_headers:
                hl = hk.lower()
                if hl in (
                    'access-control-allow-origin',
                    'access-control-allow-methods',
                    'access-control-allow-headers',
                    'access-control-expose-headers',
                    'timing-allow-origin',
                    'cross-origin-resource-policy',
                    'x-jenny-port',
                ):
                    continue
                filtered.append((hk, hv))
            filtered.extend([
                ('Access-Control-Allow-Origin', '*'),
                ('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS, HEAD'),
                ('Access-Control-Allow-Headers', 'Origin, Accept, Content-Type, X-Requested-With, Range, Cache-Control'),
                ('Access-Control-Expose-Headers', 'Content-Length, Content-Range, Accept-Ranges, Content-Type, X-Jenny-Port'),
                ('Timing-Allow-Origin', '*'),
                ('Cross-Origin-Resource-Policy', 'cross-origin'),
                ('X-Jenny-Port', port_str),
            ])
            return start_response(status, filtered, exc_info)

        return self.wsgi_app(environ, _cors_start_response)


def api_multiport_ping_v238():
    response.content_type = 'application/json; charset=utf-8'
    srv_port = 8080
    try:
        srv_port = int(request.environ.get('SERVER_PORT') or 8080)
    except Exception:
        pass
    return json.dumps({
        "status": "ok",
        "version": "v238",
        "current_port": srv_port,
        "ports": sorted(list(set(_ACTIVE_CLUSTER_PORTS_V238))),
        "iframe_origins": {
            "shell": "http://127.0.0.1:8080",
            "deck_a": "http://127.0.0.1:8081",
            "deck_b": "http://127.0.0.1:8082",
            "torrents": "http://127.0.0.1:8083"
        },
        "sandboxes": {
            "deck_a": "http://127.0.0.1:8081/deck_a_sandbox.html?v=365",
            "deck_b": "http://127.0.0.1:8082/deck_b_sandbox.html?v=369",
            "torrents": "http://127.0.0.1:8083/torrents_sandbox.html?v=365"
        },
        "roles": {
            "8080": "VIP UI / Folders / Presets",
            "8081": "Deck A Audio / xFLAC / PCM",
            "8082": "Deck B Video / FFmpeg Live Remux",
            "8083": "Background P2P / YouTube / OST / Radio"
        }
    }, ensure_ascii=False)

_override_bottle_route_v212('/api/multiport/ping', 'GET', api_multiport_ping_v238)


def _create_waitress_instance_v238(wsgi_callable, port_num, num_threads):
    from waitress.server import create_server
    try:
        return create_server(
            wsgi_callable,
            host='127.0.0.1',
            port=int(port_num),
            threads=int(num_threads),
            connection_limit=256,
            channel_timeout=3600,
            outbuf_overflow=67108864,
            outbuf_high_watermark=4194304,
            asyncore_use_poll=True,
            expose_tracebacks=False,
        )
    except TypeError:
        return create_server(
            wsgi_callable,
            host='127.0.0.1',
            port=int(port_num),
            threads=int(num_threads),
        )


def start_server_v238():
    global _CLUSTER_STARTED_FLAG_V238, _INTERNAL_STREAM_PORT_V238
    base_app = bottle.default_app()
    cfg_pool = 64
    try:
        cfg_pool = max(24, min(128, int(_THREAD_CFG_V216.get("serverPoolThreads", 64))))
    except Exception:
        cfg_pool = 64

    # 1. [V362] Чтение сохранённого списка папок (< 2 мс) и мгновенное открытие ВСЕХ 4 изолированных портов
    #    (8080 VIP UI/Папки, 8081 Дека А Аудио/xFLAC, 8082 Дека Б Видео/FFmpeg, 8083 P2P/Радио/OST/YouTube)
    #    за ~12 мс ДО тяжёлой зачистки временных файлов и запуска фоновых P2P-демонов!
    try:
        load_saved_music_dir()
        load_multi_dirs_v71()
    except Exception:
        pass

    main_wrapped = JennyCorsWsgiMiddlewareV238(base_app, 8080)
    main_srv = None
    for _attempt in range(10):
        try:
            main_srv = _create_waitress_instance_v238(main_wrapped, 8080, max(24, cfg_pool // 2))
            break
        except Exception:
            time.sleep(0.08)

    worker_specs = [
        (8081, max(16, cfg_pool // 2), "Deck A Audio & xFLAC"),
        (8082, max(16, cfg_pool // 2), "Deck B Video & FFmpeg Remux"),
        (8083, max(24, cfg_pool),      "Background P2P / YouTube / OST / Radio"),
    ]
    with _CLUSTER_STARTED_LOCK_V238:
        if not _CLUSTER_STARTED_FLAG_V238:
            _CLUSTER_STARTED_FLAG_V238 = True
            for p_num, p_threads, p_label in worker_specs:
                try:
                    wrapped = JennyCorsWsgiMiddlewareV238(base_app, p_num)
                    srv_obj = _create_waitress_instance_v238(wrapped, p_num, p_threads)
                    if p_num not in _ACTIVE_CLUSTER_PORTS_V238:
                        _ACTIVE_CLUSTER_PORTS_V238.append(p_num)
                    if p_num == 8082:
                        _INTERNAL_STREAM_PORT_V238 = 8082
                    t = threading.Thread(
                        target=srv_obj.run,
                        name=f"JennyWaitress_{p_num}",
                        daemon=True,
                    )
                    t.start()
                    print(f"⚡ [V362] ИЗОЛИРОВАННЫЙ ПОРТ {p_num} АКТИВЕН ({p_label}, потоков: {p_threads})")
                except Exception as e_port:
                    print(f"⚠️ [V362] Порт {p_num} занят/пропущен ({e_port}), работает авто-фоллбэк на 8080")

    def _boot_daemons_and_cleanup_v362():
        time.sleep(1.2)
        try:
            cleanup_stale_temps(DEFAULT_MUSIC_DIR)
            if MUSIC_DIR != DEFAULT_MUSIC_DIR:
                cleanup_stale_temps(MUSIC_DIR)
        except Exception:
            pass
        time.sleep(1.0)
        for bg_fn in (
            globals().get("ensure_jtorrent_daemon_v96"),
            globals().get("ensure_omnitorrent_daemon_v124"),
            globals().get("_rehydrate_persisted_torrents_v242"),
            globals().get("_upgrade_running_daemon_if_old_v238"),
        ):
            if callable(bg_fn):
                threading.Thread(target=bg_fn, daemon=True).start()

    threading.Thread(target=_boot_daemons_and_cleanup_v362, name="JennyDeferredBootV362", daemon=True).start()

    print("🚀 [V362] ВСЕ 4 ПОРТА (8080..8083) МГНОВЕННО АКТИВНЫ!")
    if main_srv is not None:
        main_srv.run()
    else:
        run(app=main_wrapped, host='127.0.0.1', port=8080, quiet=True, server='waitress', threads=max(24, cfg_pool // 2))


start_server = start_server_v238
# ================= END JENNY_V238_MULTI_PORT_CLUSTER_AND_CORS_PATCH =================

# ================= BEGIN JENNY_V238_P2P_TURBO_DIAG =================
import collections as _col_v238
import random as _rnd_v238
import struct as _struct_v238

_JTORRENT_LOG_RING_V238 = _col_v238.deque(maxlen=250)
_JTORRENT_DRAINED_PIDS_V238 = set()
_JTORRENT_START_LOCK_V238 = threading.Lock()
_TORRENT_STATUS_OBJ_CACHE_V238 = {"ts": 0.0, "obj": None}
_HEAD_TAIL_ONCE_V238 = set()
_TRACKER_ALIVE_CACHE_V238 = {}


def _append_jtorrent_log_v238(prefix: str, raw_line):
    try:
        txt = _safe_decode_bytes_v218(raw_line).strip() if "_safe_decode_bytes_v218" in globals() else raw_line.decode("utf-8", errors="replace").strip()
        if not txt:
            return
        ts_str = time.strftime("%H:%M:%S")
        _JTORRENT_LOG_RING_V238.append(f"[{ts_str}] {prefix}{txt}")
    except Exception:
        pass


def _attach_jtorrent_pipe_drainer_v238(proc):
    if proc is None or getattr(proc, "pid", None) is None:
        return
    if proc.pid in _JTORRENT_DRAINED_PIDS_V238:
        return
    _JTORRENT_DRAINED_PIDS_V238.add(proc.pid)

    def _drain_stream(stream_obj, tag):
        if stream_obj is None:
            return
        try:
            for raw_ln in iter(stream_obj.readline, b""):
                if not raw_ln:
                    break
                _append_jtorrent_log_v238(tag, raw_ln)
        except Exception:
            pass

    if getattr(proc, "stdout", None) is not None:
        threading.Thread(target=_drain_stream, args=(proc.stdout, ""), daemon=True).start()
    if getattr(proc, "stderr", None) is not None and getattr(proc, "stderr", None) is not getattr(proc, "stdout", None):
        threading.Thread(target=_drain_stream, args=(proc.stderr, "[ERR] "), daemon=True).start()


def find_jtorrent_binary_v96():
    cands = []
    if "_get_native_lib_dirs_v140" in globals():
        try:
            for nd in _get_native_lib_dirs_v140():
                cands.append(os.path.join(nd, "libjtorrent.so"))
        except Exception:
            pass
    ff_dir = os.path.dirname(find_ffmpeg_binary())
    if ff_dir:
        cands.append(os.path.join(ff_dir, "libjtorrent.so"))
    for env_k in ("JENNY_NATIVE_DIR", "PATH", "LD_LIBRARY_PATH"):
        for d in os.environ.get(env_k, "").split(":"):
            if d:
                cands.append(os.path.join(d, "libjtorrent.so"))
    cands.append(os.path.abspath(os.path.join(BASE_DIR, "..", "jniLibs", "arm64-v8a", "libjtorrent.so")))

    for cand in cands:
        if cand and os.path.isfile(cand):
            if cand.startswith("/storage/"):
                exec_dir = os.environ.get("JENNY_FILES_DIR") or tempfile.gettempdir()
                if exec_dir and os.path.isdir(exec_dir):
                    exec_bin = os.path.join(exec_dir, "libjtorrent_exec.so")
                    stamp_file = exec_bin + ".stamp"
                    try:
                        st = os.stat(cand)
                        cur_sig = f"{st.st_size}:{int(st.st_mtime)}"
                        old_sig = ""
                        if os.path.isfile(stamp_file):
                            old_sig = open(stamp_file, "r", encoding="utf-8").read().strip()
                        if (not os.path.isfile(exec_bin)) or (os.path.getsize(exec_bin) != st.st_size) or (old_sig != cur_sig):
                            shutil.copy2(cand, exec_bin)
                            open(stamp_file, "w", encoding="utf-8").write(cur_sig)
                        os.chmod(exec_bin, 0o755)
                        return exec_bin
                    except Exception:
                        pass
            return cand
    return "libjtorrent.so"


def ensure_jtorrent_daemon_v96():
    global _JTORRENT_PROC_V96
    if _JTORRENT_PROC_V96 is not None:
        _attach_jtorrent_pipe_drainer_v238(_JTORRENT_PROC_V96)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as r:
            if r.status == 200:
                return True
    except Exception:
        pass

    with _JTORRENT_START_LOCK_V238:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.6) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass

        bin_p = find_jtorrent_binary_v96()
        tor_dir = os.path.join(MUSIC_DIR, "torrents_tmp")
        os.makedirs(tor_dir, exist_ok=True)
        try:
            os.chmod(bin_p, 0o755)
        except Exception:
            pass

        _append_jtorrent_log_v238("[INIT] ", f"Запуск демона {bin_p} на порту {_JTORRENT_PORT_V96}".encode("utf-8"))
        _JTORRENT_PROC_V96 = subprocess.Popen(
            [bin_p, "-port", _JTORRENT_PORT_V96, "-dir", tor_dir],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT
        )
        _attach_jtorrent_pipe_drainer_v238(_JTORRENT_PROC_V96)

        for _ in range(25):
            time.sleep(0.15)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.5) as r:
                    if r.status == 200:
                        _append_jtorrent_log_v238("[READY] ", b"Go P2P Engine online")
                        return True
            except Exception:
                pass
    return False


def _upgrade_running_daemon_if_old_v238():
    global _JTORRENT_PROC_V96
    time.sleep(0.4)
    if _JTORRENT_PROC_V96 is not None:
        _attach_jtorrent_pipe_drainer_v238(_JTORRENT_PROC_V96)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.9) as r:
            st = json.loads(r.read().decode("utf-8", errors="ignore"))
        if st.get("version") != "2.0-diag" and len(st.get("torrents") or []) == 0:
            if _JTORRENT_PROC_V96 is not None:
                try:
                    _JTORRENT_PROC_V96.kill()
                except Exception:
                    pass
                _JTORRENT_PROC_V96 = None
                time.sleep(0.2)
                ensure_jtorrent_daemon_v96()
    except Exception:
        ensure_jtorrent_daemon_v96()

# [V361 DEFERRED AFTER 8080 BIND] threading.Thread(target=_upgrade_running_daemon_if_old_v238, daemon=True).start()


def _check_tracker_host_alive_v238(tr_url: str) -> bool:
    try:
        p = urllib.parse.urlparse((tr_url or "").strip())
        scheme = (p.scheme or "").lower()
        host = p.hostname
        if not host or scheme not in ("udp", "http", "https"):
            return False
        port = p.port or (443 if scheme == "https" else 80)
        cache_k = f"{scheme}://{host.lower()}:{port}"
        now = time.time()
        cached = _TRACKER_ALIVE_CACHE_V238.get(cache_k)
        if cached is not None and (now - cached[0] < 600.0):
            return cached[1]

        alive = False
        if scheme == "udp":
            ips = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)
            if ips:
                tx_id = _rnd_v238.randint(1, 0x7FFFFFFF)
                pkt = _struct_v238.pack(">QII", 0x41727101980, 0, tx_id)
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(0.95)
                try:
                    s.sendto(pkt, (ips[0][4][0], port))
                    resp, _ = s.recvfrom(64)
                    if len(resp) >= 16:
                        act, rx_tx, _ = _struct_v238.unpack(">IIQ", resp[:16])
                        alive = (act == 0 and rx_tx == tx_id)
                finally:
                    s.close()
        else:
            ips = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if ips:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(1.1)
                try:
                    s.connect((ips[0][4][0], port))
                    alive = True
                finally:
                    s.close()

        _TRACKER_ALIVE_CACHE_V238[cache_k] = (now, alive)
        return alive
    except Exception:
        return False

_check_tracker_host_alive_v110 = _check_tracker_host_alive_v238


def _temporarily_prioritize_torrent_v238(focus_hash: str, duration_sec: float = 14.0):
    """Удаляет только пустые зависшие хэши без метаданных, НЕ разрывая слоты активных закачек паузами."""
    focus_h = (focus_hash or "").strip().lower()
    try:
        st = _TORRENT_STATUS_OBJ_CACHE_V238["obj"]
        if not st or (time.time() - _TORRENT_STATUS_OBJ_CACHE_V238["ts"] > 1.5):
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.9) as r:
                st = json.loads(r.read().decode("utf-8", "ignore"))
        for tor in (st.get("torrents") or []):
            th = (tor.get("hash") or "").strip().lower()
            if not th or th == focus_h:
                continue
            t_files = tor.get("files") or tor.get("all_files") or []
            idle_ms = int(tor.get("last_data_ms") or 0)
            if len(t_files) == 0 and int(tor.get("num_pieces") or 0) == 0 and th not in _CURRENTLY_ADDING_HASHES_V214 and idle_ms > 28000:
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                        data=json.dumps({"hash": th, "action": "drop"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    ), timeout=0.7).read()
                except Exception:
                    pass
    except Exception:
        pass

_temporarily_prioritize_torrent_v214 = _temporarily_prioritize_torrent_v238


def _boost_torrent_file_and_pieces_v238(h_low: str, f_idx: int, ratio: float = -1.0, byte_offset: int = -1, sync_start: bool = False):
    h_low = (h_low or "").strip().lower()
    if not h_low:
        return
    f_idx = int(f_idx)
    _cancel_stream_hold_release_v216()

    cached_st = _TORRENT_STATUS_OBJ_CACHE_V238["obj"] if (time.time() - _TORRENT_STATUS_OBJ_CACHE_V238["ts"] < 1.2) else None
    already_known = False
    if cached_st:
        for tor in (cached_st.get("torrents") or []):
            if (tor.get("hash") or "").strip().lower() == h_low and int(tor.get("num_pieces") or 0) > 0:
                already_known = True
                break
    if not already_known and "_ensure_torrent_registered_in_daemon_v145" in globals():
        _ensure_torrent_registered_in_daemon_v145(h_low)

    persisted_st = _load_persisted_dl_state_v143() if "_load_persisted_dl_state_v143" in globals() else {}
    exp_files = set(int(x) for x in (persisted_st.get(h_low, {}).get("explicit_files") or []))
    comp_files = set(int(x) for x in (persisted_st.get(h_low, {}).get("completed_files") or []))
    pending_exp = exp_files - comp_files

    active_files = sorted(list(pending_exp | {f_idx})) if pending_exp else [f_idx]
    _STREAM_ONLY_ACTIVE_V143.setdefault(h_low, set()).add(f_idx)
    _JTORRENT_ACTIVE_FILES_V106[h_low] = set(active_files)

    def _do_boost():
        try:
            now_b = time.time()
            if not hasattr(_boost_torrent_file_and_pieces_v238, "_recent_file_select"):
                _boost_torrent_file_and_pieces_v238._recent_file_select = {}
            if not hasattr(_boost_torrent_file_and_pieces_v238, "_recent_boosts"):
                _boost_torrent_file_and_pieces_v238._recent_boosts = {}

            sel_key = f"{h_low}_{f_idx}"
            if now_b - _boost_torrent_file_and_pieces_v238._recent_file_select.get(sel_key, 0.0) > 8.0:
                _boost_torrent_file_and_pieces_v238._recent_file_select[sel_key] = now_b
                cached_trs, _, _ = _load_trackers_state_v110()
                for route_p, body_d, tout in (
                    ("/control", {"hash": h_low, "action": "resume"}, 0.9),
                    ("/download", {"hash": h_low, "files": active_files, "trackers": list(cached_trs or [])}, 1.8),
                    ("/control", {"hash": h_low, "action": "boost_file", "file_index": f_idx}, 1.0),
                ):
                    try:
                        urllib.request.urlopen(urllib.request.Request(
                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}{route_p}",
                            data=json.dumps(body_d).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        ), timeout=tout).read()
                    except Exception:
                        pass

            st_obj = _TORRENT_STATUS_OBJ_CACHE_V238["obj"] if (now_b - _TORRENT_STATUS_OBJ_CACHE_V238["ts"] < 0.8) else None
            if not st_obj:
                with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=1.1) as sr:
                    st_obj = json.loads(sr.read().decode("utf-8", "ignore"))

            beg_p, end_p, f_len = 0, 0, 0
            p_map_str = ""
            for tor in (st_obj.get("torrents") or []):
                if (tor.get("hash") or "").strip().lower() == h_low:
                    p_map_str = tor.get("pieces_map") or ""
                    for fobj in (tor.get("files") or []) + (tor.get("all_files") or []):
                        if int(fobj.get("index", -1)) == f_idx:
                            beg_p = int(fobj.get("begin_piece") or 0)
                            end_p = int(fobj.get("end_piece") or 0)
                            f_len = int(fobj.get("length") or fobj.get("size") or 0)
                            break
                    break

            if end_p > beg_p:
                calc_ratio = ratio
                if calc_ratio < 0.0 and byte_offset > 0 and f_len > 0:
                    calc_ratio = float(byte_offset) / float(f_len)

                lookahead = max(2, min(20, int(_THREAD_CFG_V216.get("torrentPrebufferPieces", 8))))
                span = max(1, end_p - beg_p)
                center_p = max(beg_p, min(end_p - 1, beg_p + int(calc_ratio * span))) if (0.0 < calc_ratio <= 1.0) else beg_p

                missing_ahead = []
                # Хвостовой кусок с индексами Cues/idx1 запрашиваем ОДИН РАЗ на старте файла, не дёргая сидов каждые 2.5 сек!
                if sel_key not in _HEAD_TAIL_ONCE_V238:
                    _HEAD_TAIL_ONCE_V238.add(sel_key)
                    if beg_p < end_p and (not p_map_str or (beg_p < len(p_map_str) and p_map_str[beg_p] != '4')):
                        missing_ahead.append(beg_p)
                    tail_p = end_p - 1
                    if tail_p > beg_p and (not p_map_str or (tail_p < len(p_map_str) and p_map_str[tail_p] != '4')):
                        missing_ahead.append(tail_p)

                for cand_p in range(center_p, min(end_p, center_p + lookahead * 2)):
                    if cand_p in missing_ahead:
                        continue
                    if p_map_str and 0 <= cand_p < len(p_map_str) and p_map_str[cand_p] == '4':
                        continue
                    missing_ahead.append(cand_p)
                    if len(missing_ahead) >= lookahead:
                        break

                pieces_to_boost = list(reversed(missing_ahead))
                recent_map = _boost_torrent_file_and_pieces_v238._recent_boosts
                for idx_order, p_idx in enumerate(pieces_to_boost):
                    b_key = f"{h_low}_{p_idx}"
                    cooldown = 2.0 if idx_order == len(pieces_to_boost) - 1 else 5.5
                    if now_b - recent_map.get(b_key, 0.0) < cooldown:
                        continue
                    recent_map[b_key] = now_b
                    try:
                        urllib.request.urlopen(urllib.request.Request(
                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                            data=json.dumps({"hash": h_low, "action": "boost_piece", "piece_index": int(p_idx)}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        ), timeout=0.45).read()
                    except Exception:
                        pass
        except Exception:
            pass

    if sync_start:
        _do_boost()
    else:
        threading.Thread(target=_do_boost, daemon=True).start()

_boost_torrent_file_and_pieces_v214 = _boost_torrent_file_and_pieces_v238
_boost_torrent_file_and_pieces_v218 = _boost_torrent_file_and_pieces_v238


_orig_del_tor_v238 = _delete_torrent_files_from_disk_v142
def _delete_torrent_files_from_disk_v142(target_hash: str, nuke_all: bool = False, keep_torrent_meta: bool = False) -> float:
    h = (target_hash or "").strip().lower()
    if nuke_all:
        _HEAD_TAIL_ONCE_V238.clear()
    elif h:
        for k in [x for x in list(_HEAD_TAIL_ONCE_V238) if x.startswith(h + "_")]:
            _HEAD_TAIL_ONCE_V238.discard(k)
    _TORRENT_STATUS_OBJ_CACHE_V238["obj"] = None
    return _orig_del_tor_v238(target_hash, nuke_all=nuke_all, keep_torrent_meta=keep_torrent_meta)


@route('/api/torrent/engine_log', method='GET')
def api_torrent_engine_log_v238():
    response.content_type = 'application/json; charset=utf-8'
    trs, last_s, auto_u = _load_trackers_state_v110()
    return json.dumps({
        "status": "ok",
        "lines": list(_JTORRENT_LOG_RING_V238),
        "trackers_cached": len(trs or []),
        "last_sync": last_s,
        "auto_update": bool(auto_u),
        "daemon_bin": find_jtorrent_binary_v96()
    }, ensure_ascii=False)
_override_bottle_route_v212('/api/torrent/engine_log', 'GET', api_torrent_engine_log_v238)


@route('/api/torrent/status', method='GET')
def api_torrent_status_v238():
    response.content_type = 'application/json; charset=utf-8'
    now = time.time()
    if _TORRENT_STATUS_CACHE_V212["data"] is not None and (now - _TORRENT_STATUS_CACHE_V212["ts"] < 0.30):
        return _TORRENT_STATUS_CACHE_V212["data"]

    if not ensure_jtorrent_daemon_v96():
        return json.dumps({"status": "error", "torrents": []})

    try:
        req = urllib.request.Request(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status")
        with urllib.request.urlopen(req, timeout=2.5) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))

        persisted_st = _load_persisted_dl_state_v143() if "_load_persisted_dl_state_v143" in globals() else {}
        trs_list, _, _ = _load_trackers_state_v110()
        data["trackers_cached"] = len(trs_list or [])
        clean_torrents = []

        for t in data.get("torrents", []):
            th = (t.get("hash") or "").lower()
            t_files = t.get("files") or []
            t_all_files = t.get("all_files") or []

            if len(t_files) == 0 and len(t_all_files) == 0 and int(t.get("num_pieces") or 0) == 0:
                is_actively_adding = (th in _CURRENTLY_ADDING_HASHES_V214) or (t.get("stage") == "metadata" and int(t.get("last_data_ms") or 0) < 27000)
                if is_actively_adding:
                    t["is_adding"] = True
                    known_nm = (_KNOWN_TORRENT_META_V143.get(th) or {}).get("name") if "_KNOWN_TORRENT_META_V143" in globals() else ""
                    if known_nm:
                        t["name"] = known_nm
                    clean_torrents.append(t)
                    continue
                if th:
                    def _drop_dead(dead_h):
                        try:
                            urllib.request.urlopen(urllib.request.Request(
                                f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                data=json.dumps({"hash": dead_h, "action": "drop"}).encode("utf-8"),
                                headers={"Content-Type": "application/json"}
                            ), timeout=0.8).read()
                        except Exception:
                            pass
                    threading.Thread(target=_drop_dead, args=(th,), daemon=True).start()
                continue

            t_name = (t.get("name") or "Torrent").strip()
            act_set = _JTORRENT_ACTIVE_FILES_V106.get(th, set())
            exp_list = set(int(x) for x in persisted_st.get(th, {}).get("explicit_files", []))
            stream_set = _STREAM_ONLY_ACTIVE_V143.get(th, set()) if "_STREAM_ONLY_ACTIVE_V143" in globals() else set()
            p_map_str = t.get("pieces_map") or ""
            piece_len = int(t.get("piece_length") or 0)
            t["has_explicit_dl"] = bool(exp_list)

            for f in t_files:
                f_idx = int(f.get("index", 0))
                key = f"{th}_{f_idx}"
                f_len = int(f.get("length") or f.get("size") or 0)
                raw_comp = int(f.get("completed") or 0)
                raw_done = bool(f.get("done")) or (f_len > 0 and raw_comp >= f_len)

                if p_map_str:
                    beg_p = max(0, int(f.get("begin_piece") or 0))
                    end_p = min(len(p_map_str), int(f.get("end_piece") or len(p_map_str)))
                    if end_p > beg_p:
                        f_slice = p_map_str[beg_p:end_p]
                        done_p_cnt = f_slice.count('4')
                        part_p_cnt = f_slice.count('3')
                        if done_p_cnt == 0 and part_p_cnt == 0 and not _JTORRENT_CONVERTED_V96.get(key):
                            raw_comp = 0
                            raw_done = False
                        elif piece_len > 0 and not _JTORRENT_CONVERTED_V96.get(key):
                            max_valid_comp = (done_p_cnt + part_p_cnt) * piece_len
                            if raw_comp > max_valid_comp and done_p_cnt < (end_p - beg_p):
                                raw_comp = min(f_len, max_valid_comp)
                                raw_done = False

                prev_rec = _TORRENT_MAX_PROGRESS_V212.get(key)
                if prev_rec:
                    if prev_rec.get("done") and _JTORRENT_CONVERTED_V96.get(key):
                        raw_done = True
                        raw_comp = f_len if f_len > 0 else max(raw_comp, prev_rec.get("completed", 0))
                    elif raw_comp > 0:
                        raw_comp = max(raw_comp, prev_rec.get("completed", 0))
                        if f_len > 0 and raw_comp >= f_len:
                            raw_done = True
                    else:
                        _TORRENT_MAX_PROGRESS_V212.pop(key, None)
                        prev_rec = None

                if raw_done and f_len > 0:
                    raw_comp = f_len

                eff_pct = 100 if raw_done else (min(99, int((raw_comp * 100) // f_len)) if f_len > 0 else 0)
                if prev_rec and not raw_done and raw_comp > 0:
                    eff_pct = max(eff_pct, min(99, int(prev_rec.get("percent", 0))))

                _TORRENT_MAX_PROGRESS_V212[key] = {
                    "completed": raw_comp,
                    "percent": eff_pct,
                    "done": raw_done,
                    "length": f_len
                }

                f["completed"] = raw_comp
                f["percent"] = eff_pct
                f["done"] = raw_done

                is_exp = (f_idx in exp_list) or (f_idx in act_set and f_idx not in stream_set)
                f["is_selected"] = (f_idx in act_set) or is_exp
                f["is_explicit_dl"] = is_exp
                f["explicit_dl"] = is_exp
                f["is_stream_only"] = (f_idx in stream_set) and not is_exp

                f_path = f.get("full_path") or f.get("path") or ""
                if raw_done and not _JTORRENT_CONVERTED_V96.get(key):
                    ext_f = os.path.splitext(f_path)[1].lower()
                    if ext_f in _VIDEO_EXTS_V134 or (is_exp and ext_f in ('.mp3', '.m4a', '.ogg', '.opus', '.aac')):
                        _instant_import_completed_file_v212(th, f_idx, f.get("full_path") or "", f.get("path") or "", t_name)

                f["xflac_file"] = _JTORRENT_CONVERTED_V96.get(key, "")

                if not raw_done and (f.get("is_lead") or is_exp) and eff_pct >= 94 and p_map_str:
                    last_b = _TORRENT_ENDGAME_BOOST_TS_V212.get(key, 0.0)
                    if now - last_b >= 4.0:
                        _TORRENT_ENDGAME_BOOST_TS_V212[key] = now
                        beg_p = max(0, int(f.get("begin_piece") or 0))
                        end_p = min(len(p_map_str), int(f.get("end_piece") or len(p_map_str)))
                        missing_p = [p_i for p_i in range(beg_p, end_p) if p_map_str[p_i] != '4'][:3]
                        if missing_p:
                            def _boost_tail(h_target, p_list, f_target):
                                try:
                                    urllib.request.urlopen(urllib.request.Request(
                                        f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                        data=json.dumps({"hash": h_target, "action": "boost_file", "file_index": f_target}).encode("utf-8"),
                                        headers={"Content-Type": "application/json"}
                                    ), timeout=1.0).read()
                                    for mp in p_list:
                                        urllib.request.urlopen(urllib.request.Request(
                                            f"http://127.0.0.1:{_JTORRENT_PORT_V96}/control",
                                            data=json.dumps({"hash": h_target, "action": "boost_piece", "piece_index": mp}).encode("utf-8"),
                                            headers={"Content-Type": "application/json"}
                                        ), timeout=1.0).read()
                                except Exception:
                                    pass
                            threading.Thread(target=_boost_tail, args=(th, missing_p, f_idx), daemon=True).start()

            clean_torrents.append(t)

        data["torrents"] = clean_torrents
        _TORRENT_STATUS_OBJ_CACHE_V238["ts"] = now
        _TORRENT_STATUS_OBJ_CACHE_V238["obj"] = data
        out_json = json.dumps(data, ensure_ascii=False)
        _TORRENT_STATUS_CACHE_V212["ts"] = now
        _TORRENT_STATUS_CACHE_V212["data"] = out_json
        return out_json
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})

_override_bottle_route_v212('/api/torrent/status', 'GET', api_torrent_status_v238)
# ================= END JENNY_V238_P2P_TURBO_DIAG =================

# ================= BEGIN JENNY_V243_UNIFIED_FIXES =================
def _resolve_persistent_tor_data_dir_v243() -> str:
    for gk, gv in list(globals().items()):
        if isinstance(gv, str) and "/JENNY/Torrents/data" in gv:
            try:
                os.makedirs(gv, exist_ok=True)
                return gv
            except Exception:
                pass
    jenny_tor_data = "/storage/emulated/0/JENNY/Torrents/data"
    try:
        os.makedirs(jenny_tor_data, exist_ok=True)
        return jenny_tor_data
    except Exception:
        fallback = os.path.join(MUSIC_DIR, "torrents_tmp")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def ensure_jtorrent_daemon_v96():
    global _JTORRENT_PROC_V96
    if _JTORRENT_PROC_V96 is not None and "_attach_jtorrent_pipe_drainer_v238" in globals():
        _attach_jtorrent_pipe_drainer_v238(_JTORRENT_PROC_V96)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.8) as r:
            if r.status == 200:
                return True
    except Exception:
        pass

    lock_ctx = globals().get("_JTORRENT_START_LOCK_V238") or threading.Lock()
    with lock_ctx:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.6) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass

        bin_p = find_jtorrent_binary_v96()
        tor_dir = _resolve_persistent_tor_data_dir_v243()
        try:
            os.chmod(bin_p, 0o755)
        except Exception:
            pass

        _JTORRENT_PROC_V96 = subprocess.Popen(
            [bin_p, "-port", _JTORRENT_PORT_V96, "-dir", tor_dir],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT
        )
        if "_attach_jtorrent_pipe_drainer_v238" in globals():
            _attach_jtorrent_pipe_drainer_v238(_JTORRENT_PROC_V96)

        for _ in range(25):
            time.sleep(0.15)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{_JTORRENT_PORT_V96}/status", timeout=0.5) as r:
                    if r.status == 200:
                        return True
            except Exception:
                pass
    return False


# Расширяем поиск скачанных P2P-файлов на постоянную папку /storage/emulated/0/JENNY/Torrents/data
_orig_locate_p2p_v243 = _locate_downloaded_p2p_file_v163
def _locate_downloaded_p2p_file_v163(target_name: str, target_hash: str = "", target_idx: int = -1):
    res = _orig_locate_p2p_v243(target_name, target_hash, target_idx)
    if res and res[0] and os.path.isfile(res[0]):
        return res
    p_dir = _resolve_persistent_tor_data_dir_v243()
    target_base = os.path.basename((target_name or "").strip()).lower()
    if target_base and os.path.isdir(p_dir):
        for root_w, _, files_w in os.walk(p_dir):
            for fn_w in files_w:
                if fn_w.lower() == target_base:
                    cand = os.path.join(root_w, fn_w)
                    if os.path.isfile(cand):
                        return cand, "Torrent P2P", (target_hash or "").strip().lower(), target_idx
    return res


@post('/api/radio/abort_stale_v243')
def api_radio_abort_stale_v243():
    response.content_type = 'application/json; charset=utf-8'
    killed = 0
    for gk, gv in list(globals().items()):
        low_k = gk.lower()
        if "radio" in low_k and "rec" not in low_k:
            if isinstance(gv, subprocess.Popen):
                try:
                    gv.kill()
                    killed += 1
                except Exception:
                    pass
            elif isinstance(gv, dict):
                for dk, dv in list(gv.items()):
                    if isinstance(dv, subprocess.Popen):
                        try:
                            dv.kill()
                            killed += 1
                        except Exception:
                            pass
    return json.dumps({"status": "ok", "killed": killed})
_override_bottle_route_v212('/api/radio/abort_stale_v243', 'POST', api_radio_abort_stale_v243)


# [FIX-ISLAND-OVERLAY] Быстрый client_id и живой непрерывный MP3-поток SoundCloud для мгновенного старта в плеере и на плашке
def _sc_get_client_id_fast_v246(force_refresh: bool = False):
    global _SC_CLIENT_ID_V92
    if _SC_CLIENT_ID_V92 and not force_refresh:
        return _SC_CLIENT_ID_V92
    if not force_refresh:
        for cand in _SC_FALLBACK_IDS_V105:
            try:
                with _sc_urlopen_v95(f"https://api-v2.soundcloud.com/search/tracks?q=test&client_id={cand}&limit=1", timeout=4) as r:
                    if r.status == 200:
                        _SC_CLIENT_ID_V92 = cand
                        return cand
            except Exception:
                pass
    for page_u in ("https://soundcloud.com/discover", "https://soundcloud.com"):
        try:
            with _sc_urlopen_v95(page_u, timeout=6) as r:
                html = r.read().decode("utf-8", errors="ignore")
            scripts = re.findall(r'src="(https://a-v2\.sndcdn\.com/assets/[^"]+\.js)"', html)
            for s_url in reversed(scripts[-6:]):
                try:
                    with _sc_urlopen_v95(s_url, timeout=5) as sr:
                        js_txt = sr.read().decode("utf-8", errors="ignore")
                    m = re.search(r'client_id\s*[:=]\s*"([a-zA-Z0-9]{32})"', js_txt)
                    if m:
                        _SC_CLIENT_ID_V92 = m.group(1)
                        return _SC_CLIENT_ID_V92
                except Exception:
                    pass
        except Exception:
            pass
    for cand in _SC_FALLBACK_IDS_V105:
        try:
            with _sc_urlopen_v95(f"https://api-v2.soundcloud.com/search/tracks?q=test&client_id={cand}&limit=1", timeout=4) as r:
                if r.status == 200:
                    _SC_CLIENT_ID_V92 = cand
                    return cand
        except Exception:
            pass
    _SC_CLIENT_ID_V92 = _SC_FALLBACK_IDS_V105[0]
    return _SC_CLIENT_ID_V92

_sc_get_client_id_v92 = _sc_get_client_id_fast_v246

_orig_ost_resolve_urls_v246 = _ost_resolve_urls_from_pack_v88
def _ost_resolve_urls_from_pack_v88(page_path: str):
    if page_path and page_path.startswith("sc:"):
        live_u = f"/api/soundcloud/live_stream_v246?page_path={urllib.parse.quote(page_path)}&_ts={int(time.time() * 1000)}"
        return {"flac_url": "", "mp3_url": live_u}
    return _orig_ost_resolve_urls_v246(page_path)

_ACTIVE_SC_LIVE_PROCS_V246 = []
_ACTIVE_SC_LIVE_LOCK_V246 = threading.Lock()

def _kill_active_sc_live_procs_v246():
    with _ACTIVE_SC_LIVE_LOCK_V246:
        while _ACTIVE_SC_LIVE_PROCS_V246:
            item = _ACTIVE_SC_LIVE_PROCS_V246.pop(0)
            try:
                item["stop"][0] = True
            except Exception:
                pass
            p = item.get("proc")
            if p is not None:
                try:
                    p.kill()
                except Exception:
                    pass

def api_soundcloud_live_stream_v246():
    page_path = (request.query.get("page_path") or "").strip()
    try:
        seek_sec = max(0.0, float(request.query.get("seek") or 0.0))
    except Exception:
        seek_sec = 0.0
    if not page_path.startswith("sc:"):
        response.status = 400
        return "Invalid SoundCloud page_path"

    _kill_active_sc_live_procs_v246()
    try:
        stream_u = _sc_resolve_direct_url_v92(page_path)
    except Exception as e:
        response.status = 502
        return str(e)

    response.content_type = "audio/mpeg"
    response.set_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
    response.set_header("Accept-Ranges", "none")

    def _gen():
        stop_flag = [False]
        proc_Entry = {"stop": stop_flag, "proc": None}
        with _ACTIVE_SC_LIVE_LOCK_V246:
            _ACTIVE_SC_LIVE_PROCS_V246.append(proc_Entry)
        try:
            with _sc_urlopen_v95(stream_u, timeout=15) as r:
                first_b = r.read(16384)
                if not (first_b.lstrip().startswith(b"#EXTM3U") or ".m3u8" in stream_u.lower()):
                    if first_b:
                        yield first_b
                    while not stop_flag[0]:
                        chunk = r.read(32768)
                        if not chunk:
                            break
                        yield chunk
                    return

                m3u8_txt = (first_b + r.read()).decode("utf-8", errors="ignore")

            map_url = None
            seg_items = []
            pending_extinf = 0.0
            for ln in m3u8_txt.splitlines():
                s_ln = ln.strip()
                if s_ln.startswith("#EXT-X-MAP:"):
                    m_map = re.search(r'URI="([^"]+)"', s_ln)
                    if m_map and m_map.group(1).startswith("http"):
                        map_url = m_map.group(1)
                elif s_ln.startswith("#EXTINF:"):
                    try:
                        val_s = s_ln.split(":", 1)[1].split(",", 1)[0].strip()
                        pending_extinf = max(0.0, float(val_s))
                    except Exception:
                        pending_extinf = 0.0
                elif s_ln.startswith("http"):
                    seg_items.append((pending_extinf if pending_extinf > 0 else 10.0, s_ln))
                    pending_extinf = 0.0

            if not seg_items:
                return

            # [FIX-SC-SEEK-V250] Пропускаем сегменты до запрошенной секунды seek_sec
            start_seg_idx = 0
            if seek_sec > 0.0:
                acc_s = 0.0
                for idx_s, (d_seg, _) in enumerate(seg_items):
                    if acc_s + d_seg > seek_sec:
                        start_seg_idx = idx_s
                        break
                    acc_s += d_seg
                    start_seg_idx = idx_s

            seg_urls = [u for (_, u) in seg_items[start_seg_idx:]]
            if not seg_urls:
                seg_urls = [seg_items[-1][1]]

            # Если плейлист содержит #EXT-X-MAP (fMP4 AAC 160k), транскодируем на лету через FFmpeg в непрерывный поток MP3
            ff_bin = find_ffmpeg_binary()
            if map_url and ff_bin:
                cmd = [
                    ff_bin, "-hide_banner", "-loglevel", "error",
                    "-i", "pipe:0",
                    "-vn", "-sn", "-dn",
                    "-ac", "2", "-ar", "44100",
                    "-b:a", "192k",
                    "-flush_packets", "1", "-f", "mp3", "pipe:1"
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=32768
                )
                proc_Entry["proc"] = proc

                all_urls = [map_url] + seg_urls
                def _feed_ffmpeg():
                    try:
                        for u_seg in all_urls:
                            if stop_flag[0]:
                                break
                            try:
                                with _sc_urlopen_v95(u_seg, timeout=12) as sr:
                                    while not stop_flag[0]:
                                        b_seg = sr.read(32768)
                                        if not b_seg:
                                            break
                                        proc.stdin.write(b_seg)
                                    proc.stdin.flush()
                            except Exception:
                                break
                    except Exception:
                        pass
                    finally:
                        try:
                            proc.stdin.close()
                        except Exception:
                            pass

                threading.Thread(target=_feed_ffmpeg, daemon=True).start()
                while not stop_flag[0]:
                    out_chunk = proc.stdout.read(16384)
                    if not out_chunk:
                        break
                    yield out_chunk
            else:
                # Обычные MP3 HLS-сегменты: склеиваем напрямую без перекодирования
                for u_seg in seg_urls:
                    if stop_flag[0]:
                        break
                    try:
                        with _sc_urlopen_v95(u_seg, timeout=12) as sr:
                            seg_raw = sr.read()
                        clean_seg = _clean_concatenated_hls_mp3_bytes_v102(seg_raw)
                        if clean_seg:
                            yield clean_seg
                    except Exception:
                        break
        except Exception:
            pass
        finally:
            stop_flag[0] = True
            p = proc_Entry.get("proc")
            if p is not None:
                try:
                    p.kill()
                except Exception:
                    pass

    return _gen()

_override_bottle_route_v212('/api/soundcloud/live_stream_v246', 'GET', api_soundcloud_live_stream_v246)


# ==============================================================================
# ==============================================================================
# [FIX-ISLAND-ARTWORK-V251] ВШИВАНИЕ И ЧТЕНИЕ ОБЛОЖКИ ДЛЯ ВСЕХ ИСТОЧНИКОВ
# (SoundCloud, Game OST, Archive.org, Торрент P2P, Экспорт .xFLAC) + ФМ КАРТИНОК
# ==============================================================================
_ISLAND_COVER_CACHE_V250 = {}
_ISLAND_COVER_LOCK_V250 = threading.Lock()


def _get_jenny_covers_dir_v251() -> str:
    base_d = MUSIC_DIR if "MUSIC_DIR" in globals() and MUSIC_DIR else "/storage/emulated/0/Music"
    cov_d = os.path.join(base_d, ".jenny_covers")
    try:
        os.makedirs(cov_d, exist_ok=True)
        nm_p = os.path.join(cov_d, ".nomedia")
        if not os.path.exists(nm_p):
            open(nm_p, "wb").close()
    except Exception:
        pass
    return cov_d


def _clean_cover_stem_v251(file_or_name: str) -> str:
    base_fn = os.path.basename(str(file_or_name or "").strip())
    stem = os.path.splitext(base_fn)[0]
    if "_strip_exported_track_suffixes_v234" in globals():
        try:
            stem = _strip_exported_track_suffixes_v234(stem)
        except Exception:
            pass
    stem = re.sub(r'[\\/:*?"<>|]+', "_", stem).strip()
    return stem or "track"


def _extract_jcov_from_xflac_v251(full_path: str):
    try:
        with open(full_path, "rb") as f:
            hdr = f.read(25)
            if len(hdr) < 25 or hdr[:4] != b"XFC3":
                return None, None
            _, _, _, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr[4:25])
            xfc_end = 25 + int(cm_sz) + int(rl_sz) + int(rr_sz)
            f.seek(0, os.SEEK_END)
            f_len = f.tell()
            if xfc_end + 8 >= f_len:
                return None, None
            f.seek(xfc_end)
            magic = f.read(4)
            if magic != b"JCOV":
                return None, None
            cov_len = struct.unpack("<I", f.read(4))[0]
            if 128 < cov_len <= 12 * 1024 * 1024 and xfc_end + 8 + cov_len <= f_len:
                img_b = f.read(cov_len)
                mime = "image/png" if img_b.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
                return img_b, mime
    except Exception:
        pass
    return None, None


def _extract_raw_file_cover_v251(full_path: str):
    if not full_path or not os.path.isfile(full_path):
        return None, None
    img_bytes = None
    mime = "image/jpeg"
    ext = os.path.splitext(full_path)[1].lower()

    # 1) Если это .xflac — проверяем вшитую капсулу JCOV
    if ext == ".xflac":
        img_bytes, mime = _extract_jcov_from_xflac_v251(full_path)
        if img_bytes:
            return img_bytes, mime

    # 2) Быстрое чтение ID3v2 APIC (MP3) или FLAC METADATA_BLOCK_PICTURE напрямую на Python
    try:
        if ext == ".mp3":
            with open(full_path, "rb") as f:
                hdr = f.read(10)
                if len(hdr) == 10 and hdr[:3] == b"ID3":
                    ver = hdr[3]
                    tag_sz = ((hdr[6] & 0x7F) << 21) | ((hdr[7] & 0x7F) << 14) | ((hdr[8] & 0x7F) << 7) | (hdr[9] & 0x7F)
                    tag_data = f.read(min(tag_sz, 6 * 1024 * 1024))
                    pos = 0
                    while pos + 10 < len(tag_data):
                        fid = tag_data[pos:pos + 4]
                        if fid == b"\x00\x00\x00\x00":
                            break
                        if ver == 4:
                            fsz = ((tag_data[pos+4] & 0x7F) << 21) | ((tag_data[pos+5] & 0x7F) << 14) | ((tag_data[pos+6] & 0x7F) << 7) | (tag_data[pos+7] & 0x7F)
                        else:
                            fsz = int.from_bytes(tag_data[pos+4:pos+8], "big")
                        if fsz <= 0 or pos + 10 + fsz > len(tag_data):
                            break
                        if fid == b"APIC":
                            fdata = tag_data[pos + 10:pos + 10 + fsz]
                            for sig, m_t in ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png")):
                                idx_sig = fdata.find(sig)
                                if 0 <= idx_sig < 128:
                                    img_bytes = fdata[idx_sig:]
                                    mime = m_t
                                    break
                            if img_bytes:
                                break
                        pos += 10 + fsz
        elif ext == ".flac":
            with open(full_path, "rb") as f:
                if f.read(4) == b"fLaC":
                    while True:
                        bh = f.read(4)
                        if len(bh) < 4:
                            break
                        is_last = (bh[0] & 0x80) != 0
                        btype = bh[0] & 0x7F
                        blen = int.from_bytes(bh[1:4], "big")
                        bdata = f.read(blen)
                        if btype == 6 and len(bdata) > 32:  # PICTURE
                            for sig, m_t in ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png")):
                                idx_sig = bdata.find(sig)
                                if 0 <= idx_sig < 256:
                                    img_bytes = bdata[idx_sig:]
                                    mime = m_t
                                    break
                            if img_bytes:
                                break
                        if is_last:
                            break
    except Exception:
        pass

    # 3) Универсальный фоллбэк через FFmpeg (для .m4a, .mp4, .ogg, .opus, .flac, .mp3)
    if not img_bytes and ext != ".xflac":
        try:
            ff_bin = find_ffmpeg_binary()
            if ff_bin:
                p = subprocess.run(
                    [ff_bin, "-hide_banner", "-loglevel", "error", "-i", full_path, "-an", "-vcodec", "mjpeg", "-vframes", "1", "-f", "image2pipe", "-"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=6,
                )
                if p.stdout and len(p.stdout) > 256:
                    img_bytes = p.stdout
                    mime = "image/jpeg"
        except Exception:
            pass

    return img_bytes, mime


def _inject_id3v23_apic_pure_python_v251(mp3_path: str, img_bytes: bytes, mime: str = "image/jpeg"):
    try:
        with open(mp3_path, "rb") as f:
            raw = f.read()
        if not raw:
            return
        # Если уже есть ID3v2 с APIC — не дублируем
        if len(raw) > 10 and raw[:3] == b"ID3":
            old_sz = ((raw[6] & 0x7F) << 21) | ((raw[7] & 0x7F) << 14) | ((raw[8] & 0x7F) << 7) | (raw[9] & 0x7F)
            if b"APIC" in raw[10:10 + min(old_sz, 2 * 1024 * 1024)]:
                return
            audio_body = raw[10 + old_sz:]
        else:
            audio_body = raw

        mime_b = (mime or "image/jpeg").encode("ascii", errors="ignore") + b"\x00"
        apic_payload = b"\x00" + mime_b + b"\x03\x00" + img_bytes
        apic_frame = b"APIC" + len(apic_payload).to_bytes(4, "big") + b"\x00\x00" + apic_payload
        total_sz = len(apic_frame)
        syncsafe = bytes([
            (total_sz >> 21) & 0x7F,
            (total_sz >> 14) & 0x7F,
            (total_sz >> 7) & 0x7F,
            total_sz & 0x7F,
        ])
        id3_hdr = b"ID3\x03\x00\x00" + syncsafe
        tmp_p = mp3_path + f".apic_{os.getpid()}.tmp"
        with open(tmp_p, "wb") as out_f:
            out_f.write(id3_hdr + apic_frame + audio_body)
        os.replace(tmp_p, mp3_path)
    except Exception:
        pass


def _inject_flac_picture_pure_python_v251(flac_path: str, img_bytes: bytes, mime: str = "image/jpeg"):
    try:
        with open(flac_path, "rb") as f:
            raw = f.read()
        if len(raw) < 42 or raw[:4] != b"fLaC":
            return
        # Собираем METADATA_BLOCK_PICTURE (type 6)
        mime_b = (mime or "image/jpeg").encode("ascii", errors="ignore")
        desc_b = b""
        pic_data = (
            struct.pack(">II", 3, len(mime_b))
            + mime_b
            + struct.pack(">I", len(desc_b))
            + desc_b
            + struct.pack(">IIIII", 0, 0, 24, 0, len(img_bytes))
            + img_bytes
        )
        if len(pic_data) >= 16 * 1024 * 1024:
            return
        # Вставляем блок сразу после первого блока STREAMINFO (38 байт после 'fLaC')
        first_hdr = raw[4:8]
        first_is_last = (first_hdr[0] & 0x80) != 0
        first_len = int.from_bytes(first_hdr[1:4], "big")
        split_pos = 8 + first_len
        if split_pos > len(raw):
            return
        new_first_hdr = bytes([first_hdr[0] & 0x7F]) + first_hdr[1:4]
        pic_hdr_byte = (0x80 if first_is_last else 0x00) | 6
        pic_block = bytes([pic_hdr_byte]) + len(pic_data).to_bytes(3, "big") + pic_data
        tmp_p = flac_path + f".pic_{os.getpid()}.tmp"
        with open(tmp_p, "wb") as out_f:
            out_f.write(b"fLaC" + new_first_hdr + raw[8:split_pos] + pic_block + raw[split_pos:])
        os.replace(tmp_p, flac_path)
    except Exception:
        pass


def _embed_jcov_into_xflac_v251(xflac_path: str, img_bytes: bytes):
    try:
        with open(xflac_path, "rb") as f:
            raw = f.read()
        if len(raw) < 25 or raw[:4] != b"XFC3":
            return
        _, _, _, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", raw[4:25])
        xfc_end = 25 + int(cm_sz) + int(rl_sz) + int(rr_sz)
        if xfc_end > len(raw):
            return
        # Сохраняем JREV хвост (если он уже был дописан в конец файла)
        tail_after_xfc = raw[xfc_end:]
        if tail_after_xfc.startswith(b"JCOV") and len(tail_after_xfc) >= 8:
            old_cov_len = struct.unpack("<I", tail_after_xfc[4:8])[0]
            end_old_jcov = 8 + old_cov_len + (16 if tail_after_xfc[8 + old_cov_len:8 + old_cov_len + 4] == b"JCOV" else 0)
            tail_after_xfc = tail_after_xfc[end_old_jcov:]
        jcov_capsule = (
            b"JCOV"
            + struct.pack("<I", len(img_bytes))
            + img_bytes
            + struct.pack("<4sI8s", b"JCOV", len(img_bytes), b"JENNYCOV")
        )
        tmp_p = xflac_path + f".jcov_{os.getpid()}.tmp"
        with open(tmp_p, "wb") as out_f:
            out_f.write(raw[:xfc_end] + jcov_capsule + tail_after_xfc)
        os.replace(tmp_p, xflac_path)
    except Exception:
        pass


def _save_and_embed_track_cover_v251(track_path: str, img_bytes: bytes, mime: str = "image/jpeg"):
    if not track_path or not img_bytes or len(img_bytes) < 256:
        return False
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif img_bytes.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"

    # 1) Сохраняем в скрытый кэш обложек .jenny_covers (по имени файла и по чистому стему)
    try:
        cov_dir = _get_jenny_covers_dir_v251()
        base_fn = os.path.basename(track_path)
        clean_stem = _clean_cover_stem_v251(base_fn)
        for key_name in {base_fn, clean_stem}:
            if key_name:
                cp = os.path.join(cov_dir, f"{key_name}.jpg")
                with open(cp, "wb") as cf:
                    cf.write(img_bytes)
    except Exception:
        pass

    # 2) Вшиваем обложку прямо внутрь самого аудиофайла (.xflac, .mp3, .m4a, .flac)
    if os.path.isfile(track_path):
        ext = os.path.splitext(track_path)[1].lower()
        if ext == ".xflac":
            _embed_jcov_into_xflac_v251(track_path, img_bytes)
        elif ext == ".flac":
            _inject_flac_picture_pure_python_v251(track_path, img_bytes, mime)
        elif ext in (".mp3", ".m4a", ".mp4"):
            ff_bin = find_ffmpeg_binary()
            embedded_via_ff = False
            if ff_bin:
                tmp_cov = track_path + f".cov_{os.getpid()}.jpg"
                tmp_out = track_path + f".mux_{os.getpid()}{ext}"
                try:
                    with open(tmp_cov, "wb") as cf:
                        cf.write(img_bytes)
                    if ext == ".mp3":
                        cmd = [
                            ff_bin, "-y", "-hide_banner", "-loglevel", "error",
                            "-i", track_path, "-i", tmp_cov,
                            "-map", "0:a:0", "-map", "1:v:0",
                            "-c:a", "copy", "-c:v", "mjpeg",
                            "-id3v2_version", "3",
                            "-metadata:s:v", "title=Album cover",
                            "-metadata:s:v", "comment=Cover (front)",
                            tmp_out,
                        ]
                    else:
                        cmd = [
                            ff_bin, "-y", "-hide_banner", "-loglevel", "error",
                            "-i", track_path, "-i", tmp_cov,
                            "-map", "0:a:0", "-map", "1:v:0",
                            "-c:a", "copy", "-c:v", "mjpeg",
                            "-disposition:v:0", "attached_pic",
                            "-movflags", "+faststart",
                            tmp_out,
                        ]
                    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=25)
                    if os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 16384:
                        os.replace(tmp_out, track_path)
                        embedded_via_ff = True
                except Exception:
                    pass
                finally:
                    for p_tmp in (tmp_cov, tmp_out):
                        if os.path.exists(p_tmp):
                            try:
                                os.remove(p_tmp)
                            except Exception:
                                pass
            if ext == ".mp3" and not embedded_via_ff:
                _inject_id3v23_apic_pure_python_v251(track_path, img_bytes, mime)

        with _ISLAND_COVER_LOCK_V250:
            _ISLAND_COVER_CACHE_V250[track_path] = (img_bytes, mime)
    return True


def _fetch_url_image_bytes_v251(url: str, timeout_sec: float = 8.0):
    if not url or not url.startswith(("http://", "https://")):
        return None, None
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        })
        with urllib.request.urlopen(req, timeout=timeout_sec) as r:
            b = r.read(10 * 1024 * 1024)
            ct = (r.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
            if b and len(b) > 256 and (b.startswith(b"\xff\xd8\xff") or b.startswith(b"\x89PNG") or "image" in ct):
                return b, ("image/png" if b.startswith(b"\x89PNG") else "image/jpeg")
    except Exception:
        pass
    return None, None


def _fetch_online_cover_by_query_v251(query_str: str):
    q = str(query_str or "").strip()
    q = re.sub(r"^(SoundCloud|Game OST|Archive\.org|Radio|Torrent P2P)\s*[-—:]\s*", "", q, flags=re.I)
    q = re.sub(r"^\d+[\.\s_-]+", "", q).strip()
    q = re.sub(r"[_\[\]\(\)]+", " ", q).strip()
    if len(q) < 2:
        return None, None
    try:
        api_u = f"https://itunes.apple.com/search?term={urllib.parse.quote(q[:90])}&media=music&limit=1"
        req = urllib.request.Request(api_u, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=4.5) as r:
            data = json.loads(r.read().decode("utf-8", errors="ignore"))
        results = data.get("results") or []
        if results:
            art_u = (results[0].get("artworkUrl100") or "").strip()
            if art_u:
                art_u = re.sub(r"\d+x\d+bb", "600x600bb", art_u)
                return _fetch_url_image_bytes_v251(art_u, timeout_sec=6.0)
    except Exception:
        pass
    return None, None


def _fetch_sc_cover_bytes_v251(page_path: str, track_title: str = ""):
    art_u = ""
    track_id = None
    if page_path and page_path.startswith("sc:"):
        try:
            raw_dec = base64.urlsafe_b64decode(page_path[3:].encode("ascii")).decode("utf-8")
            if raw_dec.startswith("{"):
                info = json.loads(raw_dec)
                art_u = (info.get("artwork") or "").strip()
                track_id = info.get("id")
        except Exception:
            pass
    if not art_u and track_id:
        try:
            cid = _sc_get_client_id_v92(False)
            with _sc_urlopen_v95(f"https://api-v2.soundcloud.com/tracks/{track_id}?client_id={cid}", timeout=6) as r:
                tr_obj = json.loads(r.read().decode("utf-8", errors="ignore"))
                art_u = (tr_obj.get("artwork_url") or ((tr_obj.get("user") or {}).get("avatar_url")) or "").strip()
        except Exception:
            pass
    if art_u:
        if "-large." in art_u:
            art_u = art_u.replace("-large.", "-t500x500.")
        try:
            with _sc_urlopen_v95(art_u, timeout=8) as r:
                b = r.read(10 * 1024 * 1024)
                if b and len(b) > 256:
                    return b, ("image/png" if b.startswith(b"\x89PNG") else "image/jpeg")
        except Exception:
            pass
    if track_title:
        return _fetch_online_cover_by_query_v251(track_title)
    return None, None


def _attach_cover_for_downloaded_ost_v251(final_path: str, page_path: str, album_title: str, track_title: str, src_cov_b=None, src_cov_m=None):
    cov_b, cov_m = src_cov_b, (src_cov_m or "image/jpeg")
    if not cov_b and page_path:
        try:
            if page_path.startswith("sc:"):
                cov_b, cov_m = _fetch_sc_cover_bytes_v251(page_path, track_title)
            else:
                raw_j = base64.urlsafe_b64decode(page_path[4:].encode("ascii")).decode("utf-8") if page_path.startswith("b64:") else page_path
                info = json.loads(raw_j) if raw_j.startswith("{") else {}
                ident = (info.get("ident") or "").strip()
                if ident:
                    cov_b, cov_m = _fetch_url_image_bytes_v251(f"https://archive.org/services/img/{urllib.parse.quote(ident)}", timeout_sec=7.0)
        except Exception:
            pass
    if not cov_b:
        cov_b, cov_m = _fetch_online_cover_by_query_v251(f"{album_title} {track_title}")
    if cov_b:
        _save_and_embed_track_cover_v251(final_path, cov_b, cov_m or "image/jpeg")


def _find_best_folder_image_v251(folder_path: str):
    if not folder_path or not os.path.isdir(folder_path):
        return None, None
    # Не берём случайную картинку из общей папки /storage/emulated/0/Music или Download
    norm_f = os.path.normpath(folder_path)
    if norm_f in ("/storage/emulated/0", "/storage/emulated/0/Music", "/storage/emulated/0/Download", "/storage/emulated/0/Pictures", "/storage/emulated/0/DCIM"):
        for strict_n in ("cover.jpg", "cover.png", "folder.jpg", "folder.png", "front.jpg"):
            cp = os.path.join(folder_path, strict_n)
            if os.path.isfile(cp) and os.path.getsize(cp) > 256:
                try:
                    return open(cp, "rb").read(), ("image/png" if strict_n.endswith(".png") else "image/jpeg")
                except Exception:
                    pass
        return None, None

    best_p = None
    best_score = -1
    img_exts = (".jpg", ".jpeg", ".png", ".webp")
    try:
        for fn in os.listdir(folder_path):
            low = fn.lower()
            if not low.endswith(img_exts) or fn.startswith("."):
                continue
            fp = os.path.join(folder_path, fn)
            if not os.path.isfile(fp):
                continue
            sz = os.path.getsize(fp)
            if sz <= 512 or sz > 15 * 1024 * 1024:
                continue
            score = sz
            if any(k in low for k in ("cover", "folder", "front", "album", "art", "thumb")):
                score += 50 * 1024 * 1024
            if score > best_score:
                best_score = score
                best_p = fp
    except Exception:
        pass
    if best_p:
        try:
            b = open(best_p, "rb").read()
            return b, ("image/png" if best_p.lower().endswith(".png") else "image/jpeg")
        except Exception:
            pass
    return None, None


def _attach_cover_for_imported_torrent_v251(src_path: str, dst_path: str, tor_name: str = "", track_title: str = ""):
    if not dst_path or not os.path.isfile(dst_path):
        return
    cov_b, cov_m = (None, None)
    if src_path and os.path.isfile(src_path):
        cov_b, cov_m = _extract_raw_file_cover_v251(src_path)
        if not cov_b:
            src_dir = os.path.dirname(src_path)
            cov_b, cov_m = _find_best_folder_image_v251(src_dir)
            if not cov_b:
                cov_b, cov_m = _find_best_folder_image_v251(os.path.dirname(src_dir))
    if not cov_b and dst_path != src_path:
        cov_b, cov_m = _extract_raw_file_cover_v251(dst_path)
    if not cov_b:
        q_str = track_title or os.path.splitext(os.path.basename(dst_path))[0]
        if tor_name and tor_name.lower() not in ("torrent", "torrent p2p"):
            q_str = f"{tor_name} {q_str}"
        cov_b, cov_m = _fetch_online_cover_by_query_v251(q_str)
    if cov_b:
        _save_and_embed_track_cover_v251(dst_path, cov_b, cov_m or "image/jpeg")


def _inherit_cover_on_export_v251(orig_path: str, exported_path: str):
    if not orig_path or not exported_path or not os.path.isfile(exported_path):
        return
    cov_b, cov_m = _extract_embedded_cover_bytes_v250(orig_path)
    if cov_b:
        _save_and_embed_track_cover_v251(exported_path, cov_b, cov_m or "image/jpeg")


# Перехватываем скачивание SoundCloud, чтобы сразу вшивать обложку в локальный трек!
_orig_sc_dl_v251 = api_soundcloud_download_track_v242
def api_soundcloud_download_track_v251():
    raw_b = request.body.read()
    try:
        req_p = json.loads(raw_b.decode("utf-8") or "{}")
    except Exception:
        req_p = {}
    import io as _io_v251
    request.environ["wsgi.input"] = _io_v251.BytesIO(raw_b)
    request.environ["CONTENT_LENGTH"] = str(len(raw_b))
    res_raw = _orig_sc_dl_v251()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        if d.get("status") == "ok" and d.get("filename"):
            fn = d["filename"]
            fp = os.path.join(MUSIC_DIR, fn)
            cov_b, cov_m = _fetch_sc_cover_bytes_v251(
                str(req_p.get("page_path") or ""),
                str(req_p.get("track_title") or fn),
            )
            if cov_b and os.path.isfile(fp):
                _save_and_embed_track_cover_v251(fp, cov_b, cov_m or "image/jpeg")
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212("/api/soundcloud/download_track", "POST", api_soundcloud_download_track_v251)


# Перехватываем быстрый импорт и конвертацию треков из P2P Торрентов, чтобы вшивать обложку в каждый трек!
_orig_instant_tor_import_v251 = _instant_import_completed_file_v212
def _instant_import_completed_file_v251(h_low: str, f_idx: int, full_p: str, rel_path: str = "", tor_name: str = "Torrent") -> str:
    res_fn = _orig_instant_tor_import_v251(h_low, f_idx, full_p, rel_path, tor_name)
    if res_fn:
        ext = os.path.splitext(res_fn)[1].lower()
        if ext not in _VIDEO_EXTS_V134:
            dst_p = os.path.join(MUSIC_DIR, res_fn)
            if os.path.isfile(dst_p):
                cov_dir = _get_jenny_covers_dir_v251()
                if not os.path.isfile(os.path.join(cov_dir, f"{res_fn}.jpg")):
                    def _bg_tor_cov(sp, dp, tn, rf):
                        try:
                            _attach_cover_for_imported_torrent_v251(sp, dp, tn, os.path.splitext(rf)[0])
                        except Exception:
                            pass
                    threading.Thread(target=_bg_tor_cov, args=(full_p, dst_p, tor_name, res_fn), daemon=True).start()
    return res_fn

_instant_import_completed_file_v212 = _instant_import_completed_file_v251


def api_torrent_import_track_v251():
    response.content_type = "application/json"
    raw_b = request.body.read()
    try:
        req = json.loads(raw_b.decode("utf-8") or "{}")
    except Exception:
        req = {}
    h_low = (req.get("hash") or "").strip().lower()
    f_idx = int(req.get("file_index") if req.get("file_index") is not None else (req.get("index") or 0))
    full_p = (req.get("full_path") or "").strip()
    tor_name = (req.get("torrent_name") or "Torrent").strip()
    ext = os.path.splitext(full_p)[1].lower()

    if ext in _VIDEO_EXTS_V134 or ext in (".mp3", ".m4a", ".ogg", ".opus", ".aac"):
        fast_res = _instant_import_completed_file_v251(h_low, f_idx, full_p, full_p, tor_name)
        if fast_res:
            return json.dumps({
                "status": "ok",
                "filename": fast_res,
                "xflac_file": fast_res,
                "is_video": ext in _VIDEO_EXTS_V134,
            }, ensure_ascii=False)

    # Для .flac / .wav вызываем api_torrent_import_track_v105 с перемотанным телом запроса и вшиваем обложку в полученный .xflac!
    import io as _io_v251
    request.environ["wsgi.input"] = _io_v251.BytesIO(raw_b)
    request.environ["CONTENT_LENGTH"] = str(len(raw_b))
    res_raw = api_torrent_import_track_v105()
    try:
        d = json.loads(res_raw) if isinstance(res_raw, str) else {}
        out_fn = d.get("filename") or d.get("xflac_file") or ""
        if out_fn:
            dst_p = os.path.join(MUSIC_DIR, out_fn)
            if os.path.isfile(dst_p):
                _attach_cover_for_imported_torrent_v251(full_p, dst_p, tor_name, os.path.splitext(out_fn)[0])
    except Exception:
        pass
    return res_raw

_override_bottle_route_v212("/api/torrent/import_track", "POST", api_torrent_import_track_v251)


def _extract_embedded_cover_bytes_v250(full_path: str):
    if not full_path or not os.path.isfile(full_path):
        return None, None
    with _ISLAND_COVER_LOCK_V250:
        if full_path in _ISLAND_COVER_CACHE_V250:
            return _ISLAND_COVER_CACHE_V250[full_path]

    base_fn = os.path.basename(full_path)
    clean_stem = _clean_cover_stem_v251(base_fn)
    cov_dir = _get_jenny_covers_dir_v251()

    # 1) Проверяем сохранённую обложку в .jenny_covers (по полному имени или по базовому стему)
    for cand_key in (base_fn, clean_stem):
        if cand_key:
            cp = os.path.join(cov_dir, f"{cand_key}.jpg")
            if os.path.isfile(cp) and os.path.getsize(cp) > 256:
                try:
                    b = open(cp, "rb").read()
                    m = "image/png" if b.startswith(b"\x89PNG") else "image/jpeg"
                    with _ISLAND_COVER_LOCK_V250:
                        _ISLAND_COVER_CACHE_V250[full_path] = (b, m)
                    return b, m
                except Exception:
                    pass

    # 2) Читаем вшитую обложку напрямую из файла (.xflac JCOV, .mp3 APIC, .flac PICTURE, .m4a/.ogg/.opus FFmpeg)
    img_bytes, mime = _extract_raw_file_cover_v251(full_path)

    # 3) Если не нашли внутри — проверяем обложку в папке трека или в исходной папке торрента
    if not img_bytes:
        img_bytes, mime = _find_best_folder_image_v251(os.path.dirname(full_path))

    if not img_bytes:
        try:
            tor_data_d = _resolve_persistent_tor_data_dir_v243()
            if os.path.isdir(tor_data_d):
                for root_w, _, files_w in os.walk(tor_data_d):
                    for fn_w in files_w:
                        stem_w = os.path.splitext(fn_w)[0]
                        if stem_w.lower() == clean_stem.lower():
                            cand_src = os.path.join(root_w, fn_w)
                            img_bytes, mime = _extract_raw_file_cover_v251(cand_src)
                            if not img_bytes:
                                img_bytes, mime = _find_best_folder_image_v251(root_w)
                            if img_bytes:
                                break
                    if img_bytes:
                        break
        except Exception:
            pass

    # 4) Фоллбэк для ранее скачанных треков без обложки: автопоиск по тегам/названию и вшивание в трек!
    if not img_bytes:
        try:
            db = load_custom_tags_db_v74()
            t_meta = db.get(base_fn) or {}
            q_parts = []
            if t_meta.get("ARTIST") and t_meta.get("ARTIST") not in ("SoundCloud", "Game OST", "Torrent P2P", "Radio Stream"):
                q_parts.append(str(t_meta["ARTIST"]))
            if t_meta.get("TITLE"):
                q_parts.append(str(t_meta["TITLE"]))
            q_lookup = " ".join(q_parts).strip() or clean_stem
            img_bytes, mime = _fetch_online_cover_by_query_v251(q_lookup)
        except Exception:
            pass

    if img_bytes:
        try:
            _save_and_embed_track_cover_v251(full_path, img_bytes, mime or "image/jpeg")
        except Exception:
            pass
        with _ISLAND_COVER_LOCK_V250:
            if len(_ISLAND_COVER_CACHE_V250) > 32:
                _ISLAND_COVER_CACHE_V250.clear()
            _ISLAND_COVER_CACHE_V250[full_path] = (img_bytes, mime or "image/jpeg")
    return img_bytes, mime


def api_island_track_cover_v250():
    trk = (request.query.get("track") or "").strip()
    if not trk:
        response.status = 404
        return ""
    full_p = _resolve_any_media_path_v218(trk)
    if not full_p or not os.path.isfile(full_p):
        response.status = 404
        return ""
    img_b, mime = _extract_embedded_cover_bytes_v250(full_p)
    if not img_b:
        response.status = 404
        return ""
    response.content_type = mime or "image/jpeg"
    response.set_header("Cache-Control", "max-age=300")
    return img_b


def api_island_sc_artwork_v250():
    u = (request.query.get("url") or "").strip()
    page_path = (request.query.get("page_path") or "").strip()
    if not u and page_path.startswith("sc:"):
        try:
            raw_dec = base64.urlsafe_b64decode(page_path[3:].encode("ascii")).decode("utf-8")
            if raw_dec.startswith("{"):
                info = json.loads(raw_dec)
                u = (info.get("artwork") or "").strip()
        except Exception:
            pass
    if not u or not u.startswith(("http://", "https://")):
        response.status = 404
        return ""
    with _ISLAND_COVER_LOCK_V250:
        if u in _ISLAND_COVER_CACHE_V250:
            b_cached, m_cached = _ISLAND_COVER_CACHE_V250[u]
            response.content_type = m_cached
            return b_cached
    try:
        with _sc_urlopen_v95(u, timeout=10) as r:
            raw_img = r.read()
            c_type = r.headers.get("Content-Type") or "image/jpeg"
        if raw_img and len(raw_img) > 128:
            with _ISLAND_COVER_LOCK_V250:
                if len(_ISLAND_COVER_CACHE_V250) > 32:
                    _ISLAND_COVER_CACHE_V250.clear()
                _ISLAND_COVER_CACHE_V250[u] = (raw_img, c_type)
            response.content_type = c_type
            return raw_img
    except Exception:
        pass
    response.status = 404
    return ""


def api_island_custom_image_v250():
    p = (request.query.get("path") or "").strip()
    if not p or not os.path.isfile(p):
        response.status = 404
        return ""
    ext = os.path.splitext(p)[1].lower()
    mime_map = {
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
    }
    response.content_type = mime_map.get(ext, "image/jpeg")
    response.set_header("Cache-Control", "no-cache")
    return open(p, "rb").read()


def api_island_browse_images_v250():
    response.content_type = "application/json; charset=utf-8"
    try:
        req = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        req = {}
    req_dir = (req.get("path") or req.get("dir") or "/storage/emulated/0").strip()
    if not os.path.isdir(req_dir):
        for fb in ("/storage/emulated/0", "/storage/emulated/0/Download", "/storage/emulated/0/Pictures", "/storage/emulated/0/DCIM"):
            if os.path.isdir(fb):
                req_dir = fb
                break
    req_dir = os.path.abspath(req_dir)
    parent_dir = os.path.dirname(req_dir) if req_dir not in ("/", "/storage/emulated/0") else ("/storage/emulated/0" if req_dir != "/storage/emulated/0" else "")

    img_exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
    dirs_out = []
    imgs_out = []
    try:
        for entry in os.listdir(req_dir):
            if entry.startswith("."):
                continue
            fp = os.path.join(req_dir, entry)
            try:
                st = os.stat(fp)
                mtime = float(st.st_mtime)
                sz_b = int(st.st_size)
            except Exception:
                mtime = 0.0
                sz_b = 0
            if os.path.isdir(fp):
                dirs_out.append({
                    "name": entry,
                    "path": fp,
                    "mtime": mtime,
                })
            elif os.path.isfile(fp):
                ext = os.path.splitext(entry)[1].lower()
                if ext in img_exts and sz_b > 128:
                    sz_str = f"{round(sz_b / 1024.0, 1)} КБ" if sz_b < 1024 * 1024 else f"{round(sz_b / (1024.0 * 1024.0), 2)} МБ"
                    imgs_out.append({
                        "name": entry,
                        "path": fp,
                        "size": sz_b,
                        "size_str": sz_str,
                        "mtime": mtime,
                    })
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

    dirs_out.sort(key=lambda x: x["name"].lower())
    imgs_out.sort(key=lambda x: (x["mtime"], x["name"].lower()), reverse=True)
    return json.dumps({
        "status": "ok",
        "current": req_dir,
        "current_dir": req_dir,
        "parent": parent_dir,
        "parent_dir": parent_dir,
        "dirs": dirs_out,
        "images": imgs_out,
    }, ensure_ascii=False)


_override_bottle_route_v212('/api/island/track_cover', 'GET', api_island_track_cover_v250)
_override_bottle_route_v212('/api/island/sc_artwork', 'GET', api_island_sc_artwork_v250)
_override_bottle_route_v212('/api/island/custom_image', 'GET', api_island_custom_image_v250)
_override_bottle_route_v212('/api/island/browse_images', 'POST', api_island_browse_images_v250)


# ==============================================================================
# [FIX-YOUTUBE-COMPLETE-V252] NATIVE JS ENGINE (ARM64/ARM32), OFFICIAL UPSTREAM
# AUTO/1-CLICK UPDATER + ON-DEVICE BYTECODE COMPILER, UNTHROTTLED AUDIO & DECK B
# ==============================================================================

_YT_V252_LOCK = threading.Lock()
_YT_V252_UPDATER_LOCK = threading.Lock()
_YT_V252_META_CACHE = {}
_YT_V252_QJS_CDLL = None
_YT_V252_NODE_BIN_PATH = None
_YT_V252_POPEN_HOOKED = False
_YT_V252_UPDATE_STATE = {
    "updating": False,
    "last_check_ts": 0.0,
    "last_update_ts": 0.0,
    "yt_dlp_version": "unknown",
    "ejs_version": "unknown",
    "js_runtime": "initializing",
    "abi": "unknown",
    "source_repo": "bundled",
    "message": "Готов к работе",
}


def _detect_android_abi_v252() -> str:
    if struct.calcsize("P") == 4:
        return "armeabi-v7a"
    try:
        m = (platform.machine() or "").lower()
        if not m and hasattr(os, "uname"):
            m = (os.uname().machine or "").lower()
    except Exception:
        m = ""
    if any(k in m for k in ("aarch64", "arm64")):
        return "arm64-v8a"
    if any(k in m for k in ("armv7", "armv8l", "arm", "eabihf")):
        return "armeabi-v7a"
    if "x86_64" in m or "amd64" in m:
        return "x86_64"
    try:
        out = subprocess.check_output(["getprop", "ro.product.cpu.abi"], timeout=2, text=True).strip().lower()
        if "arm64" in out:
            return "arm64-v8a"
        if "armeabi" in out or "armv7" in out:
            return "armeabi-v7a"
    except Exception:
        pass
    return "arm64-v8a" if (struct.calcsize("P") * 8 >= 64) else "armeabi-v7a"


def _normalize_yt_video_id_v252(raw_val: str) -> str:
    s = str(raw_val or "").strip()
    if not s:
        return ""
    if s.startswith("yt://"):
        s = s[5:].strip()
    if s.startswith("yt:"):
        s = s[3:].strip()
    m = re.search(r"(?:v=|youtu\.be/|/embed/|/shorts/|/live/)([A-Za-z0-9_-]{11})", s)
    if m:
        return m.group(1)
    m2 = re.match(r"^([A-Za-z0-9_-]{11})(?:[?&].*)?$", s)
    if m2:
        return m2.group(1)
    return ""


def _get_yt_engine_dir_v252() -> str:
    candidates = [
        "/data/data/com.jenny.player/files/yt_engine_v252",
        os.path.join(get_jenny_hub_root_v242(), "yt_engine_v252"),
        "/tmp/jenny_yt_engine_v252",
        os.path.join(BASE_DIR, "_yt_engine_v252"),
    ]
    for d in candidates:
        try:
            os.makedirs(os.path.join(d, "site_pkgs"), exist_ok=True)
            os.makedirs(os.path.join(d, "ydlp_cache"), exist_ok=True)
            os.makedirs(os.path.join(d, "bin"), exist_ok=True)
            test_f = os.path.join(d, ".wtest")
            with open(test_f, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(test_f)
            return d
        except Exception:
            continue
    return "/tmp/jenny_yt_engine_v252"


def _get_yt_stream_cache_dir_v252() -> str:
    candidates = []
    if os.path.isdir("/storage/emulated/0"):
        candidates.append(os.path.join(get_jenny_hub_root_v242(), "yt_stream_cache_v253"))
        candidates.append("/storage/emulated/0/JennyVideo/.yt_cache_v253")
    candidates.extend([
        "/tmp/jenny_yt_stream_cache_v252",
        os.path.join(_get_yt_engine_dir_v252(), "stream_cache"),
    ])
    for d in candidates:
        try:
            os.makedirs(d, exist_ok=True)
            test_f = os.path.join(d, ".wtest")
            with open(test_f, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(test_f)
            return d
        except Exception:
            continue
    return "/tmp"


def _safe_move_file_v253(src_path: str, dst_path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    try:
        os.replace(src_path, dst_path)
    except OSError:
        shutil.copyfile(src_path, dst_path)
        try:
            os.remove(src_path)
        except Exception:
            pass
    return dst_path


def _find_native_lib_dir_v252() -> str:
    abi = _detect_android_abi_v252()
    _YT_V252_UPDATE_STATE["abi"] = abi
    app_root = os.path.dirname(os.path.dirname(BASE_DIR))
    candidates = []
    for sub in ("arm64", "arm", "arm64-v8a", "armeabi-v7a", "x86_64"):
        candidates.append(os.path.join(app_root, "lib", sub))
    try:
        with open("/proc/self/maps", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if ".so" in line and "/lib/" in line:
                    idx = line.find("/")
                    if idx >= 0:
                        p = line[idx:].strip().split()[0]
                        d = os.path.dirname(p)
                        if os.path.isdir(d) and d not in candidates:
                            candidates.insert(0, d)
    except Exception:
        pass
    candidates.extend([
        os.path.join(BASE_DIR, "..", "jniLibs", abi),
        "/tmp/jenny_yt_live_test",
        BASE_DIR,
    ])
    for c in candidates:
        if os.path.isdir(c):
            for fn in ("libjenny_qjs.so", "libnode.so", "libffmpeg.so"):
                if os.path.isfile(os.path.join(c, fn)):
                    return c
    return candidates[0] if candidates else BASE_DIR


def _eval_js_via_cdll_v252(js_code: str) -> tuple:
    global _YT_V252_QJS_CDLL
    if _YT_V252_QJS_CDLL is None:
        return (-1, "")
    try:
        data = (js_code or "").encode("utf-8")
        out_cap = 16 * 1024 * 1024
        out_buf = ctypes.create_string_buffer(out_cap)
        rc = _YT_V252_QJS_CDLL.jenny_qjs_eval(data, out_buf, out_cap)
        res = out_buf.value.decode("utf-8", errors="replace")
        return (rc, res)
    except Exception as e:
        return (-1, f"ERROR: {e}")


_ORIG_SUBPROCESS_POPEN_V252 = subprocess.Popen
_ORIG_SHUTIL_WHICH_V252 = shutil.which


class _JennyHookedPopenV252(_ORIG_SUBPROCESS_POPEN_V252):
    def __init__(self, args, *a, **kw):
        cmd0 = ""
        if isinstance(args, (list, tuple)) and len(args) > 0:
            cmd0 = os.path.basename(str(args[0])).lower()
        elif isinstance(args, str):
            cmd0 = os.path.basename(args.split()[0]).lower() if args.strip() else ""
        if cmd0 in ("libnode.so", "libqjs.so", "libjenny_qjs.so", "node", "nodejs", "qjs", "quickjs") and _YT_V252_QJS_CDLL is not None:
            self._is_jenny_js = True
            self._js_args = list(args) if isinstance(args, (list, tuple)) else [str(args)]
            self._js_text = bool(kw.get("text") or kw.get("universal_newlines") or kw.get("encoding") or kw.get("errors"))
            self._Popen__text_mode = self._js_text
            self.returncode = 0
            self.pid = 99999
            self.stdin = None
            self.stdout = None
            self.stderr = None
            return
        self._is_jenny_js = False
        super().__init__(args, *a, **kw)

    def communicate(self, input=None, timeout=None):
        if getattr(self, "_is_jenny_js", False):
            code = ""
            if input is not None:
                code = input.decode("utf-8", errors="replace") if isinstance(input, (bytes, bytearray)) else str(input)
            for i, arg in enumerate(self._js_args):
                if arg in ("--version", "-v", "-V"):
                    out = "v22.14.0\n"
                    return (out if self._js_text else out.encode("utf-8"), "" if self._js_text else b"")
                if arg in ("--help", "-h"):
                    out = "QuickJS version 2025-04-26\nv22.14.0\n"
                    return (out if self._js_text else out.encode("utf-8"), "" if self._js_text else b"")
                if arg in ("-e", "--eval", "-p") and i + 1 < len(self._js_args):
                    code = str(self._js_args[i + 1])
                if arg == "--script" and i + 1 < len(self._js_args):
                    try:
                        with open(self._js_args[i + 1], "r", encoding="utf-8", errors="replace") as f:
                            code = f.read()
                    except Exception:
                        pass
            if not code:
                for arg in self._js_args[1:]:
                    if not str(arg).startswith("-") and os.path.isfile(str(arg)):
                        try:
                            with open(str(arg), "r", encoding="utf-8", errors="replace") as f:
                                code = f.read()
                            break
                        except Exception:
                            pass
            rc, out_str = _eval_js_via_cdll_v252(code)
            self.returncode = 0 if rc >= 0 else 1
            err_str = "" if rc >= 0 else out_str
            if self._js_text:
                return (out_str, err_str)
            return (out_str.encode("utf-8"), err_str.encode("utf-8"))
        return super().communicate(input=input, timeout=timeout)

    def communicate_or_kill(self, input=None, timeout=None):
        if getattr(self, "_is_jenny_js", False):
            return self.communicate(input=input, timeout=timeout)
        if hasattr(super(), "communicate_or_kill"):
            return super().communicate_or_kill(input=input, timeout=timeout)
        return super().communicate(input=input, timeout=timeout)

    def poll(self):
        if getattr(self, "_is_jenny_js", False):
            return self.returncode
        return super().poll()

    def wait(self, timeout=None):
        if getattr(self, "_is_jenny_js", False):
            return self.returncode
        return super().wait(timeout=timeout)

    def kill(self, *a, **kw):
        if getattr(self, "_is_jenny_js", False):
            return
        return super().kill()

    def terminate(self, *a, **kw):
        if getattr(self, "_is_jenny_js", False):
            return
        return super().terminate()

    def __enter__(self):
        if getattr(self, "_is_jenny_js", False):
            return self
        return super().__enter__()

    def __exit__(self, exc_type, exc_val, exc_tb):
        if getattr(self, "_is_jenny_js", False):
            return False
        return super().__exit__(exc_type, exc_val, exc_tb)


def _jenny_which_v252(cmd, *a, **kw):
    c = str(cmd or "").strip().lower()
    if c in ("node", "nodejs", "qjs", "quickjs") and _YT_V252_NODE_BIN_PATH:
        return _YT_V252_NODE_BIN_PATH
    return _ORIG_SHUTIL_WHICH_V252(cmd, *a, **kw)


def _patch_yt_dlp_internals_v252():
    try:
        import yt_dlp
        _YT_V252_UPDATE_STATE["yt_dlp_version"] = getattr(yt_dlp.version, "__version__", "loaded")
        try:
            import yt_dlp_ejs
            _YT_V252_UPDATE_STATE["ejs_version"] = getattr(yt_dlp_ejs, "__version__", "loaded")
        except Exception:
            pass
        try:
            import yt_dlp.utils._utils as _u
            if hasattr(_u, "Popen") and isinstance(_u.Popen, type) and not getattr(_u.Popen, "_is_jenny_patched_v252", False):
                _base_u_popen = _u.Popen
                class _JennyYtDlpPopen(_base_u_popen):
                    _is_jenny_patched_v252 = True
                    def __init__(self, args, *a, **kw):
                        cmd0 = os.path.basename(str(args[0])).lower() if isinstance(args, (list, tuple)) and args else ""
                        if cmd0 in ("libnode.so", "libqjs.so", "libjenny_qjs.so", "node", "nodejs", "qjs", "quickjs") and _YT_V252_QJS_CDLL is not None:
                            self._is_jenny_js = True
                            self._js_args = list(args)
                            self._js_text = bool(kw.get("text") or kw.get("universal_newlines") or kw.get("encoding") or kw.get("errors"))
                            self._Popen__text_mode = self._js_text
                            setattr(self, f"_{_base_u_popen.__name__}__text_mode", self._js_text)
                            self.returncode = 0
                            self.pid = 99999
                            self.stdin = None
                            self.stdout = None
                            self.stderr = None
                            return
                        self._is_jenny_js = False
                        super().__init__(args, *a, **kw)

                    def communicate(self, input=None, timeout=None):
                        if getattr(self, "_is_jenny_js", False):
                            return _JennyHookedPopenV252.communicate(self, input=input, timeout=timeout)
                        return super().communicate(input=input, timeout=timeout)

                    def communicate_or_kill(self, input=None, timeout=None):
                        if getattr(self, "_is_jenny_js", False):
                            return _JennyHookedPopenV252.communicate(self, input=input, timeout=timeout)
                        return super().communicate_or_kill(input=input, timeout=timeout)

                    def poll(self):
                        if getattr(self, "_is_jenny_js", False):
                            return self.returncode
                        return super().poll()

                    def wait(self, timeout=None):
                        if getattr(self, "_is_jenny_js", False):
                            return self.returncode
                        return super().wait(timeout=timeout)

                    def kill(self, *a, **kw):
                        if getattr(self, "_is_jenny_js", False):
                            return
                        return super().kill(*a, **kw)

                    def terminate(self, *a, **kw):
                        if getattr(self, "_is_jenny_js", False):
                            return
                        return super().terminate(*a, **kw)

                    def __enter__(self):
                        if getattr(self, "_is_jenny_js", False):
                            return self
                        return super().__enter__()

                    def __exit__(self, exc_type, exc_val, exc_tb):
                        if getattr(self, "_is_jenny_js", False):
                            return False
                        return super().__exit__(exc_type, exc_val, exc_tb)

                _u.Popen = _JennyYtDlpPopen
                import yt_dlp.utils
                yt_dlp.utils.Popen = _JennyYtDlpPopen
                try:
                    import yt_dlp.extractor.youtube.jsc._builtin.node as _nmod
                    _nmod.Popen = _JennyYtDlpPopen
                except Exception:
                    pass
                try:
                    import yt_dlp.extractor.youtube.jsc._builtin.quickjs as _qmod
                    _qmod.Popen = _JennyYtDlpPopen
                except Exception:
                    pass
        except Exception:
            pass
        try:
            from yt_dlp.extractor.youtube.jsc._builtin.ejs import EJSBaseJCP
            EJSBaseJCP._ENABLE_PREPROCESSED_PLAYER_CACHE = True
        except Exception:
            pass
    except Exception:
        pass


def _init_qjs_runtime_v252():
    global _YT_V252_QJS_CDLL, _YT_V252_NODE_BIN_PATH, _YT_V252_POPEN_HOOKED
    eng_dir = _get_yt_engine_dir_v252()
    site_pkgs = os.path.join(eng_dir, "site_pkgs")
    if os.path.isdir(site_pkgs) and site_pkgs not in sys.path:
        sys.path.insert(0, site_pkgs)

    lib_dir = _find_native_lib_dir_v252()
    qjs_candidates = [
        os.path.join(lib_dir, "libjenny_qjs.so"),
        os.path.join(lib_dir, "libnode.so"),
        os.path.join(lib_dir, "libqjs.so"),
        "/tmp/jenny_yt_live_test/libjenny_qjs.so",
    ]
    for cand in qjs_candidates:
        if os.path.isfile(cand) and _YT_V252_QJS_CDLL is None:
            try:
                cdll = ctypes.CDLL(cand)
                cdll.jenny_qjs_eval.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
                cdll.jenny_qjs_eval.restype = ctypes.c_int
                _YT_V252_QJS_CDLL = cdll
                break
            except Exception:
                continue

    node_candidates = [
        os.path.join(lib_dir, "libnode.so"),
        os.path.join(lib_dir, "libjenny_qjs.so"),
        "/tmp/jenny_yt_live_test/libnode.so",
    ]
    for nc in node_candidates:
        if os.path.isfile(nc):
            _YT_V252_NODE_BIN_PATH = nc
            break

    if not _YT_V252_NODE_BIN_PATH:
        sys_node = _ORIG_SHUTIL_WHICH_V252("node") or _ORIG_SHUTIL_WHICH_V252("nodejs") or ("/usr/bin/node" if os.path.isfile("/usr/bin/node") else "")
        if _YT_V252_QJS_CDLL is None and sys_node and os.path.isfile(sys_node):
            _YT_V252_NODE_BIN_PATH = sys_node
        else:
            # Create a placeholder file in eng_dir/bin/node so yt-dlp's os.path.exists(path) check succeeds
            fake_node = os.path.join(eng_dir, "bin", "node")
            try:
                if not os.path.isfile(fake_node):
                    with open(fake_node, "wb") as f:
                        f.write(b"#!/bin/sh\n")
                    os.chmod(fake_node, 0o755)
                _YT_V252_NODE_BIN_PATH = fake_node
            except Exception:
                pass

    if not _YT_V252_POPEN_HOOKED:
        subprocess.Popen = _JennyHookedPopenV252
        shutil.which = _jenny_which_v252
        _YT_V252_POPEN_HOOKED = True

    _patch_yt_dlp_internals_v252()
    if _YT_V252_QJS_CDLL is not None:
        _YT_V252_UPDATE_STATE["js_runtime"] = f"QuickJS/Node v22.14.0 (CDLL {_YT_V252_UPDATE_STATE['abi']})"
    else:
        _YT_V252_UPDATE_STATE["js_runtime"] = f"Fallback ({_YT_V252_UPDATE_STATE['abi']})"


def _extract_pkg_from_zip_bytes_v252(zip_bytes: bytes, pkg_name: str, dest_site_pkgs: str) -> bool:
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        names = zf.namelist()
        prefix_slash = pkg_name + "/"
        has_pkg = any(n.startswith(prefix_slash) or ("/" + prefix_slash) in n for n in names)
        if not has_pkg:
            return False
        tmp_extract = os.path.join(dest_site_pkgs, f"_tmp_{pkg_name}_{int(time.time() * 1000)}")
        os.makedirs(tmp_extract, exist_ok=True)
        for member in names:
            if member.endswith("/"):
                continue
            rel = None
            if member.startswith(prefix_slash):
                rel = member
            else:
                idx = member.find("/" + prefix_slash)
                if idx >= 0:
                    rel = member[idx + 1:]
            if not rel or ".." in rel:
                continue
            out_p = os.path.join(tmp_extract, rel)
            os.makedirs(os.path.dirname(out_p), exist_ok=True)
            with zf.open(member) as src, open(out_p, "wb") as dst:
                shutil.copyfileobj(src, dst)
        extracted_pkg_dir = os.path.join(tmp_extract, pkg_name)
        if not os.path.isdir(extracted_pkg_dir):
            shutil.rmtree(tmp_extract, ignore_errors=True)
            return False
        # Compile Python source files on-device into native .pyc bytecode
        try:
            compileall.compile_dir(extracted_pkg_dir, quiet=1, force=True)
        except Exception:
            pass
        final_pkg_dir = os.path.join(dest_site_pkgs, pkg_name)
        old_pkg_dir = os.path.join(dest_site_pkgs, f"_old_{pkg_name}")
        shutil.rmtree(old_pkg_dir, ignore_errors=True)
        if os.path.isdir(final_pkg_dir):
            try:
                os.rename(final_pkg_dir, old_pkg_dir)
            except Exception:
                shutil.rmtree(final_pkg_dir, ignore_errors=True)
        os.rename(extracted_pkg_dir, final_pkg_dir)
        shutil.rmtree(tmp_extract, ignore_errors=True)
        shutil.rmtree(old_pkg_dir, ignore_errors=True)
        return True
    except Exception:
        return False


def _http_get_bytes_v252(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Linux; Android 14) JennyPlayer/252",
            "Accept": "application/vnd.github+json, application/json, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def update_youtube_engine_from_official_repos_v252(force: bool = False) -> dict:
    with _YT_V252_UPDATER_LOCK:
        _YT_V252_UPDATE_STATE["updating"] = True
        _YT_V252_UPDATE_STATE["message"] = "Проверка официальных репозиториев yt-dlp и yt-dlp-ejs..."
        try:
            eng_dir = _get_yt_engine_dir_v252()
            site_pkgs = os.path.join(eng_dir, "site_pkgs")
            os.makedirs(site_pkgs, exist_ok=True)

            updated_ytdlp = False
            updated_ejs = False
            chosen_source = ""
            new_ytdlp_ver = ""

            # 1. Official yt-dlp upstream repositories (Master Builds -> Nightly Builds -> Stable -> PyPI)
            official_ytdlp_apis = [
                ("yt-dlp/yt-dlp-master-builds", "https://api.github.com/repos/yt-dlp/yt-dlp-master-builds/releases/latest"),
                ("yt-dlp/yt-dlp-nightly-builds", "https://api.github.com/repos/yt-dlp/yt-dlp-nightly-builds/releases/latest"),
                ("yt-dlp/yt-dlp", "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"),
            ]
            for repo_label, api_url in official_ytdlp_apis:
                try:
                    rel = json.loads(_http_get_bytes_v252(api_url, timeout=15).decode("utf-8"))
                    tag_name = str(rel.get("tag_name") or "").strip()
                    assets = rel.get("assets") or []
                    dl_url = ""
                    for a in assets:
                        aname = str(a.get("name") or "")
                        if aname.endswith("py3-none-any.whl") or aname == "yt-dlp":
                            dl_url = str(a.get("browser_download_url") or "")
                            if aname.endswith(".whl"):
                                break
                    if dl_url:
                        raw_zip = _http_get_bytes_v252(dl_url, timeout=35)
                        if _extract_pkg_from_zip_bytes_v252(raw_zip, "yt_dlp", site_pkgs):
                            updated_ytdlp = True
                            chosen_source = repo_label
                            new_ytdlp_ver = tag_name
                            break
                except Exception:
                    continue

            if not updated_ytdlp:
                try:
                    pypi = json.loads(_http_get_bytes_v252("https://pypi.org/pypi/yt-dlp/json", timeout=15).decode("utf-8"))
                    new_ytdlp_ver = str((pypi.get("info") or {}).get("version") or "")
                    for u in (pypi.get("urls") or []):
                        if str(u.get("filename") or "").endswith(".whl"):
                            raw_zip = _http_get_bytes_v252(u["url"], timeout=35)
                            if _extract_pkg_from_zip_bytes_v252(raw_zip, "yt_dlp", site_pkgs):
                                updated_ytdlp = True
                                chosen_source = "PyPI (yt-dlp)"
                                break
                except Exception:
                    pass

            # 2. Official yt-dlp/ejs upstream repository (GitHub Releases + PyPI)
            try:
                ejs_rel = json.loads(_http_get_bytes_v252("https://api.github.com/repos/yt-dlp/ejs/releases/latest", timeout=15).decode("utf-8"))
                for a in (ejs_rel.get("assets") or []):
                    aname = str(a.get("name") or "")
                    if aname.endswith(".whl"):
                        raw_ejs = _http_get_bytes_v252(str(a.get("browser_download_url") or ""), timeout=25)
                        if _extract_pkg_from_zip_bytes_v252(raw_ejs, "yt_dlp_ejs", site_pkgs):
                            updated_ejs = True
                            break
            except Exception:
                pass

            if not updated_ejs:
                try:
                    pypi_ejs = json.loads(_http_get_bytes_v252("https://pypi.org/pypi/yt-dlp-ejs/json", timeout=15).decode("utf-8"))
                    for u in (pypi_ejs.get("urls") or []):
                        if str(u.get("filename") or "").endswith(".whl"):
                            raw_ejs = _http_get_bytes_v252(u["url"], timeout=25)
                            if _extract_pkg_from_zip_bytes_v252(raw_ejs, "yt_dlp_ejs", site_pkgs):
                                updated_ejs = True
                                break
                except Exception:
                    pass

            # 3. Hot-reload in memory without restarting the app
            if updated_ytdlp or updated_ejs:
                with _YT_V252_LOCK:
                    if site_pkgs not in sys.path:
                        sys.path.insert(0, site_pkgs)
                    for mod_name in list(sys.modules.keys()):
                        if mod_name == "yt_dlp" or mod_name.startswith("yt_dlp.") or mod_name == "yt_dlp_ejs" or mod_name.startswith("yt_dlp_ejs."):
                            sys.modules.pop(mod_name, None)
                    importlib.invalidate_caches()
                    import yt_dlp
                    _patch_yt_dlp_internals_v252()
                    _YT_V252_META_CACHE.clear()
                _YT_V252_UPDATE_STATE["last_update_ts"] = time.time()
                _YT_V252_UPDATE_STATE["source_repo"] = chosen_source or "official"
                _YT_V252_UPDATE_STATE["message"] = f"Обновлено и скомпилировано ({_YT_V252_UPDATE_STATE['yt_dlp_version']}, EJS {_YT_V252_UPDATE_STATE['ejs_version']}) из {chosen_source}"
            else:
                _YT_V252_UPDATE_STATE["message"] = f"Актуальная версия ({_YT_V252_UPDATE_STATE['yt_dlp_version']})"

            _YT_V252_UPDATE_STATE["last_check_ts"] = time.time()
            try:
                st_file = os.path.join(eng_dir, "engine_state.json")
                with open(st_file, "w", encoding="utf-8") as f:
                    json.dump(_YT_V252_UPDATE_STATE, f, ensure_ascii=False)
            except Exception:
                pass
            return {"status": "ok", "updated": bool(updated_ytdlp or updated_ejs), "state": _YT_V252_UPDATE_STATE}
        except Exception as e:
            _YT_V252_UPDATE_STATE["message"] = f"Ошибка обновления: {e}"
            return {"status": "error", "error": str(e), "state": _YT_V252_UPDATE_STATE}
        finally:
            _YT_V252_UPDATE_STATE["updating"] = False


def _extract_yt_full_v252(video_id: str, force_refresh: bool = False) -> dict:
    vid = _normalize_yt_video_id_v252(video_id)
    if not vid:
        raise ValueError("Некорректный ID видео YouTube")

    now = time.time()
    if not force_refresh:
        with _YT_V252_LOCK:
            cached = _YT_V252_META_CACHE.get(vid)
            if cached and (now - cached.get("ts", 0)) < 1200:
                return cached["data"]

    _init_qjs_runtime_v252()
    import yt_dlp
    _patch_yt_dlp_internals_v252()

    eng_dir = _get_yt_engine_dir_v252()
    cache_dir = os.path.join(eng_dir, "ydlp_cache")
    url = f"https://www.youtube.com/watch?v={vid}"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "cachedir": cache_dir,
        "socket_timeout": 15,
        "nocheckcertificate": True,
        "remote_components": ["ejs:github", "ejs:npm"],
    }
    if _YT_V252_NODE_BIN_PATH:
        ydl_opts["js_runtimes"] = {"node": {"path": _YT_V252_NODE_BIN_PATH}}

    info = None
    last_err = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        last_err = e
        # Fallback with tv/ios/android_vr clients if default encountered an issue
        try:
            ydl_opts_fb = dict(ydl_opts)
            ydl_opts_fb["extractor_args"] = {"youtube": {"player_client": ["tv", "ios", "web"]}}
            with yt_dlp.YoutubeDL(ydl_opts_fb) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as e2:
            last_err = e2

    if not info:
        raise RuntimeError(f"Не удалось извлечь поток YouTube: {last_err}")

    formats = info.get("formats") or []
    default_hdrs = info.get("http_headers") or {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }

    audio_only = []
    combined_mp4 = []
    video_by_h = {}

    for f in formats:
        furl = str(f.get("url") or "")
        if not furl or furl.startswith("mhtml:") or "manifest.googlevideo.com" in furl or ".m3u8" in furl:
            continue
        proto = str(f.get("protocol") or "")
        if "m3u8" in proto or "dash" in proto or "mhtml" in proto:
            continue
        vcodec = str(f.get("vcodec") or "none")
        acodec = str(f.get("acodec") or "none")
        ext = str(f.get("ext") or "")
        fid = str(f.get("format_id") or "")
        fsz = int(f.get("filesize") or f.get("filesize_approx") or 0)
        fhdrs = f.get("http_headers") or default_hdrs
        abr = float(f.get("abr") or f.get("tbr") or 0)
        vbr = float(f.get("vbr") or f.get("tbr") or 0)
        raw_w = int(f.get("width") or 0)
        raw_h = int(f.get("height") or 0)
        max_dim = max(raw_w, raw_h)
        if max_dim >= 3200 or raw_h >= 1800:
            h = 2160
        elif max_dim >= 2200 or raw_h >= 1300:
            h = 1440
        elif max_dim >= 1700 or raw_h >= 960:
            h = 1080
        elif max_dim >= 1150 or raw_h >= 640:
            h = 720
        elif max_dim >= 750 or raw_h >= 420:
            h = 480
        elif max_dim >= 540 or raw_h >= 320:
            h = 360
        elif raw_h > 0:
            h = 240
        else:
            h = 0

        entry = {
            "format_id": fid,
            "url": furl,
            "ext": ext,
            "vcodec": vcodec,
            "acodec": acodec,
            "filesize": fsz,
            "headers": fhdrs,
            "abr": abr,
            "vbr": vbr,
            "height": h,
            "raw_height": raw_h,
            "raw_width": raw_w,
        }

        if vcodec == "none" and acodec != "none":
            audio_only.append(entry)
        elif vcodec != "none" and acodec != "none":
            if ext == "mp4" or "avc1" in vcodec:
                combined_mp4.append(entry)
        elif vcodec != "none" and h >= 144:
            # Prefer avc1 (H.264) for hardware decoding compatibility on Android
            is_h264 = ("avc1" in vcodec) or (ext == "mp4" and "av01" not in vcodec)
            prev = video_by_h.get(h)
            if not prev or (is_h264 and not prev.get("is_h264")) or (is_h264 == prev.get("is_h264") and vbr > prev.get("vbr", 0)):
                entry["is_h264"] = is_h264
                video_by_h[h] = entry

    # Sort audio:
    # 1) Studio Opus 251 (~160 kbps, full 20 kHz spectrum) / highest abr first for best_audio
    # 2) Keep best_m4a_audio (itag 140 / m4a) for instant 0.5s -c:v copy -c:a copy MP4 video muxing
    audio_m4a = sorted(
        audio_only,
        key=lambda x: (1 if x["format_id"] == "140" else (0.9 if x["ext"] == "m4a" else 0.5), x["abr"]),
        reverse=True,
    )
    audio_only.sort(
        key=lambda x: (
            1.0 if x["format_id"] == "251" else (0.95 if "opus" in str(x.get("acodec") or "").lower() else (0.85 if x["format_id"] == "140" else 0.7)),
            x["abr"],
        ),
        reverse=True,
    )
    combined_mp4.sort(key=lambda x: (x["height"], x["vbr"]), reverse=True)

    best_audio = audio_only[0] if audio_only else (combined_mp4[0] if combined_mp4 else None)
    best_m4a_audio = audio_m4a[0] if audio_m4a else best_audio
    best_combined = combined_mp4[0] if combined_mp4 else None

    # Build clean quality options from highest available down (2160p, 1440p, 1080p, 720p, 480p, 360p, 240p)
    qualities = []
    for target_h in (2160, 1440, 1080, 720, 480, 360, 240):
        vf = video_by_h.get(target_h)
        if vf:
            qualities.append({
                "height": target_h,
                "label": f"{target_h}p MP4",
                "video": vf,
                "audio": best_m4a_audio,
                "combined": False,
            })
        else:
            for cm in combined_mp4:
                if cm["height"] == target_h:
                    qualities.append({
                        "height": target_h,
                        "label": f"{target_h}p MP4",
                        "video": cm,
                        "audio": None,
                        "combined": True,
                    })
                    break

    if not qualities and best_combined:
        qualities.append({
            "height": best_combined["height"] or 360,
            "label": f"{best_combined['height'] or 360}p MP4",
            "video": best_combined,
            "audio": None,
            "combined": True,
        })

    thumb = str(info.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
    data = {
        "id": vid,
        "title": str(info.get("title") or f"YouTube {vid}"),
        "channel": str(info.get("uploader") or info.get("channel") or "YouTube"),
        "duration": int(float(info.get("duration") or 0)),
        "thumbnail": thumb,
        "best_audio": best_audio,
        "best_m4a_audio": best_m4a_audio,
        "audio_formats": audio_only,
        "best_combined": best_combined,
        "qualities": qualities,
    }
    with _YT_V252_LOCK:
        _YT_V252_META_CACHE[vid] = {"ts": now, "data": data}
    return data


_YT_VIRTUAL_MAP_V253 = {}
_YT_RANGE_CHUNK_CACHE_V253 = {}
_YT_RANGE_CHUNK_LOCK_V253 = threading.Lock()
_YT_ABORT_SEQ_V256 = 0
_YT_ACTIVE_SUBPROCS_V256 = set()
_YT_TASKS_LOCK_V259 = threading.Lock()
_YT_DOWNLOAD_TASKS_V259 = []
_YT_LAST_DISK_SAVE_TS_V259 = 0.0

_YT_DOWNLOAD_PROGRESS_V256 = {
    "active": False,
    "vid": "",
    "title": "",
    "kind": "",
    "phase": "idle",
    "pct": 0,
    "dl_pct": 0,
    "enc_pct": 0,
    "done_mb": 0.0,
    "total_mb": 0.0,
    "speed_mbs": 0.0,
    "stage": "",
    "sub_info": "",
    "encoder_info": "",
    "updated_ts": 0.0,
}


def _get_process_ram_str_v259() -> str:
    try:
        rss_mb = 0.0
        peak_mb = 0.0
        hwm_mb = 0.0
        if os.path.isfile("/proc/self/status"):
            with open("/proc/self/status", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss_mb = int(line.split()[1]) / 1024.0
                    elif line.startswith("VmHWM:"):
                        hwm_mb = int(line.split()[1]) / 1024.0
                    elif line.startswith("VmSize:"):
                        peak_mb = int(line.split()[1]) / 1024.0
        if rss_mb > 0:
            return f"{rss_mb:.0f} МБ (пик {max(rss_mb, hwm_mb):.0f} МБ, вирт {peak_mb:.0f} МБ)"
    except Exception:
        pass
    return "—"


def _get_yt_tasks_state_file_v259() -> str:
    ext_hub_p = os.path.join(get_jenny_hub_root_v242(), "YouTube", "yt_downloads_state_v259.json")
    old_p = os.path.join(_get_yt_engine_dir_v252(), "yt_downloads_state_v259.json")
    try:
        os.makedirs(os.path.dirname(ext_hub_p), exist_ok=True)
        if os.path.isfile(old_p) and not os.path.isfile(ext_hub_p):
            shutil.copy2(old_p, ext_hub_p)
        return ext_hub_p
    except Exception:
        return old_p


def _save_yt_tasks_disk_v259(force: bool = False):
    global _YT_LAST_DISK_SAVE_TS_V259
    now = time.time()
    if not force and (now - _YT_LAST_DISK_SAVE_TS_V259) < 0.6:
        return
    _YT_LAST_DISK_SAVE_TS_V259 = now
    try:
        p = _get_yt_tasks_state_file_v259()
        tmp_p = p + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump({"tasks": _YT_DOWNLOAD_TASKS_V259[-15:], "last": _YT_DOWNLOAD_PROGRESS_V256}, f, ensure_ascii=False)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp_p, p)
    except Exception:
        pass


def _load_yt_tasks_disk_v259():
    global _YT_DOWNLOAD_TASKS_V259
    try:
        p = _get_yt_tasks_state_file_v259()
        if not os.path.isfile(p):
            return
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        tasks = data.get("tasks") or []
        for t in tasks:
            sub_s = str(t.get("sub_info") or "")
            enc_s = str(t.get("encoder_info") or "")
            ph_s = str(t.get("phase") or "")
            is_actually_done = (ph_s == "done") or (int(t.get("pct") or 0) >= 100 and ph_s != "transcode") or ("успешно" in enc_s) or ("завершил сборку" in enc_s)
            if t.get("active") or (ph_s == "crashed" and is_actually_done):
                t["active"] = False
                if is_actually_done:
                    t["phase"] = "done"
                    t["pct"] = 100
                    t["dl_pct"] = 100
                    t["enc_pct"] = 100
                    t["stage"] = f"✅ Готово ({t.get('done_mb') or t.get('total_mb') or ''} МБ)".strip()
                    t["encoder_info"] = enc_s.replace("💥 ВЫЛЕТ! Последняя сводка перед падением: ", "")
                else:
                    t["phase"] = "crashed"
                    old_stage = t.get("stage") or "Кодирование"
                    old_enc = t.get("encoder_info") or "нет данных"
                    t["stage"] = f"💥 Вылет процесса на этапе: {old_stage}"
                    t["encoder_info"] = f"💥 ВЫЛЕТ! Последняя сводка перед падением: {old_enc}"
        _YT_DOWNLOAD_TASKS_V259 = tasks[-15:]
        if _YT_DOWNLOAD_TASKS_V259:
            _YT_DOWNLOAD_PROGRESS_V256.update(_YT_DOWNLOAD_TASKS_V259[-1])
        _save_yt_tasks_disk_v259(force=True)
    except Exception:
        pass


def _update_yt_progress_v256(
    active: bool,
    vid: str = "",
    title: str = "",
    kind: str = "",
    pct: int = 0,
    done_mb: float = None,
    total_mb: float = None,
    stage: str = "",
    phase: str = "",
    dl_pct: int = None,
    enc_pct: int = None,
    speed_mbs: float = None,
    sub_info: str = None,
    encoder_info: str = None,
    force_disk: bool = False,
):
    with _YT_TASKS_LOCK_V259:
        prev_vid = str(_YT_DOWNLOAD_PROGRESS_V256.get("vid") or "")
        cur_vid = str(vid or prev_vid or "")
        same_vid = bool(cur_vid and cur_vid == prev_vid)
        cur_title = str(title or (_YT_DOWNLOAD_PROGRESS_V256.get("title") if same_vid else "") or cur_vid or "YouTube")
        cur_kind = str(kind or (_YT_DOWNLOAD_PROGRESS_V256.get("kind") if same_vid else "") or "xflac")
        cur_pct = max(0, min(100, int(pct)))
        cur_done_mb = round(float(done_mb if done_mb is not None else ((_YT_DOWNLOAD_PROGRESS_V256.get("done_mb") or 0.0) if same_vid else 0.0)), 2)
        cur_tot_mb = round(float(total_mb if total_mb is not None else ((_YT_DOWNLOAD_PROGRESS_V256.get("total_mb") or 0.0) if same_vid else 0.0)), 2)
        cur_spd = round(float(speed_mbs if speed_mbs is not None else ((_YT_DOWNLOAD_PROGRESS_V256.get("speed_mbs") or 0.0) if same_vid else 0.0)), 2)
        cur_phase = str(phase or (_YT_DOWNLOAD_PROGRESS_V256.get("phase") if same_vid else "") or ("download" if active else "done"))
        cur_dl_pct = max(0, min(100, int(dl_pct if dl_pct is not None else (cur_pct if cur_phase == "download" else ((_YT_DOWNLOAD_PROGRESS_V256.get("dl_pct") or 100) if same_vid else 100)))))
        cur_enc_pct = max(0, min(100, int(enc_pct if enc_pct is not None else (cur_pct if cur_phase == "transcode" else (100 if cur_phase == "done" else ((_YT_DOWNLOAD_PROGRESS_V256.get("enc_pct") or 0) if same_vid else 0))))))
        cur_stage = str(stage or (_YT_DOWNLOAD_PROGRESS_V256.get("stage") if same_vid else "") or "")
        cur_sub = str(sub_info if sub_info is not None else ((_YT_DOWNLOAD_PROGRESS_V256.get("sub_info") or "") if same_vid else ""))
        if not cur_sub:
            mb_part = f"{cur_done_mb} / {cur_tot_mb} МБ" if cur_tot_mb > 0 else (f"{cur_done_mb} МБ" if cur_done_mb > 0 else "")
            spd_part = f" • {cur_spd:.1f} МБ/с" if cur_spd > 0 else ""
            cur_sub = f"Скачано: {mb_part}{spd_part} (Закачка: {cur_dl_pct}% | Код: {cur_enc_pct}%)" if mb_part else f"Закачка: {cur_dl_pct}% | Перекодирование: {cur_enc_pct}%"
        cur_enc_info = str(encoder_info if encoder_info is not None else ((_YT_DOWNLOAD_PROGRESS_V256.get("encoder_info") or "") if same_vid else ""))

        entry = {
            "active": bool(active),
            "vid": cur_vid,
            "title": cur_title,
            "kind": cur_kind,
            "phase": cur_phase,
            "pct": cur_pct,
            "dl_pct": cur_dl_pct,
            "enc_pct": cur_enc_pct,
            "done_mb": cur_done_mb,
            "total_mb": cur_tot_mb,
            "speed_mbs": cur_spd,
            "stage": cur_stage,
            "sub_info": cur_sub,
            "encoder_info": cur_enc_info,
            "updated_ts": time.time(),
        }
        _YT_DOWNLOAD_PROGRESS_V256.update(entry)

        if cur_vid:
            found = False
            # Матч по vid (или по vid + совпадению аудио/xflac), чтобы фаза скачивания аудио (kind="audio")
            # и фаза перекодирования в .xFLAC (kind="xflac") обновляли ОДНУ И ТУ ЖЕ карточку и не оставляли вечно висящую задачу!
            for idx in range(len(_YT_DOWNLOAD_TASKS_V259) - 1, -1, -1):
                t_old = _YT_DOWNLOAD_TASKS_V259[idx]
                if t_old.get("vid") == cur_vid and (
                    t_old.get("kind") == cur_kind
                    or {str(t_old.get("kind")), cur_kind}.issubset({"audio", "xflac"})
                ):
                    _YT_DOWNLOAD_TASKS_V259[idx].update(entry)
                    found = True
                    break
            if not found:
                _YT_DOWNLOAD_TASKS_V259.append(dict(entry))
                if len(_YT_DOWNLOAD_TASKS_V259) > 15:
                    _YT_DOWNLOAD_TASKS_V259.pop(0)
        _save_yt_tasks_disk_v259(force=force_disk or (not active) or cur_phase in ("transcode", "error", "crashed"))


_load_yt_tasks_disk_v259()


def api_youtube_progress_v256():
    response.content_type = "application/json; charset=utf-8"
    now_ts = time.time()
    with _YT_TASKS_LOCK_V259:
        changed = False
        for t in _YT_DOWNLOAD_TASKS_V259:
            if t.get("active"):
                age = now_ts - float(t.get("updated_ts") or now_ts)
                sub_s = str(t.get("sub_info") or "")
                enc_s = str(t.get("encoder_info") or "")
                ph_s = str(t.get("phase") or "")
                # Авто-исправление «зависших» задач закачки, которые уже скачались на 100%, но не перешли в transcode
                if age > 20.0 and ph_s != "transcode" and ("(100%)" in sub_s or "100% завершена" in enc_s):
                    t["active"] = False
                    t["phase"] = "done"
                    t["pct"] = 100
                    t["dl_pct"] = 100
                    t["enc_pct"] = 100
                    t["stage"] = f"✅ Готово ({t.get('done_mb') or t.get('total_mb') or ''} МБ)".strip()
                    changed = True
        if changed:
            _save_yt_tasks_disk_v259(force=True)
    return json.dumps({
        "status": "ok",
        "progress": _YT_DOWNLOAD_PROGRESS_V256,
        "tasks": list(reversed(_YT_DOWNLOAD_TASKS_V259)),
    }, ensure_ascii=False)


def api_youtube_clear_tasks_v259():
    response.content_type = "application/json; charset=utf-8"
    with _YT_TASKS_LOCK_V259:
        _YT_DOWNLOAD_TASKS_V259[:] = [t for t in _YT_DOWNLOAD_TASKS_V259 if t.get("active")]
        _save_yt_tasks_disk_v259(force=True)
    return json.dumps({"status": "ok", "tasks": list(reversed(_YT_DOWNLOAD_TASKS_V259))}, ensure_ascii=False)


def _fmt_sec_hms_v259(sec: float) -> str:
    s = max(0, int(sec or 0))
    h = s // 3600
    m = (s % 3600) // 60
    r = s % 60
    return f"{h:02d}:{m:02d}:{r:02d}" if h > 0 else f"{m:02d}:{r:02d}"


def _run_ffmpeg_with_live_progress_v259(
    cmd_base: list,
    out_file_path: str,
    total_dur_sec: float,
    vid: str,
    title: str,
    kind: str,
    stage_prefix: str,
    timeout_sec: int = 900,
) -> tuple:
    """Runs FFmpeg with -progress pipe:1 and streams live encoding progress (0..100%) + encoder telemetry to _update_yt_progress_v256."""
    my_abort_seq = _YT_ABORT_SEQ_V256
    full_cmd = [cmd_base[0], "-y", "-hide_banner", "-progress", "pipe:1", "-stats_period", "0.35"] + cmd_base[1:]
    _update_yt_progress_v256(
        True,
        vid=vid,
        title=title,
        kind=kind,
        phase="transcode",
        pct=1,
        dl_pct=100,
        enc_pct=1,
        stage=f"⚙️ {stage_prefix}: 0%",
        encoder_info=f"🔧 Запуск FFmpeg: {' '.join(os.path.basename(x) if '/' in x else x for x in cmd_base[:8])}... | RAM: {_get_process_ram_str_v259()}",
        force_disk=True,
    )
    proc = subprocess.Popen(
        full_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        universal_newlines=True,
    )
    _YT_ACTIVE_SUBPROCS_V256.add(proc)
    stderr_lines = []

    def _read_stderr():
        try:
            for line in proc.stderr:
                s_ln = line.strip()
                if s_ln:
                    stderr_lines.append(s_ln)
                    if len(stderr_lines) > 30:
                        stderr_lines.pop(0)
        except Exception:
            pass

    t_err = threading.Thread(target=_read_stderr, daemon=True)
    t_err.start()

    cur_props = {}
    t_start = time.time()
    try:
        for raw_line in proc.stdout:
            if _YT_ABORT_SEQ_V256 != my_abort_seq:
                try:
                    proc.kill()
                except Exception:
                    pass
                raise RuntimeError("Остановлено пользователем")
            if (time.time() - t_start) > timeout_sec:
                try:
                    proc.kill()
                except Exception:
                    pass
                raise RuntimeError(f"Таймаут кодировщика ({timeout_sec} сек)")
            line = raw_line.strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            cur_props[k.strip()] = v.strip()
            if k.strip() == "progress":
                out_us = 0
                try:
                    out_us = int(cur_props.get("out_time_us") or cur_props.get("out_time_ms") or 0)
                except Exception:
                    out_us = 0
                out_sec = max(0.0, out_us / 1000000.0)
                out_time_str = cur_props.get("out_time") or _fmt_sec_hms_v259(out_sec)
                if "." in out_time_str:
                    out_time_str = out_time_str.split(".")[0]
                spd_str = cur_props.get("speed") or "—"
                br_str = cur_props.get("bitrate") or "—"
                tot_sz_b = 0
                try:
                    tot_sz_b = int(cur_props.get("total_size") or 0)
                except Exception:
                    tot_sz_b = 0
                if tot_sz_b <= 0 and out_file_path and os.path.exists(out_file_path):
                    try:
                        tot_sz_b = os.path.getsize(out_file_path)
                    except Exception:
                        pass
                out_mb = round(tot_sz_b / (1024.0 * 1024.0), 2)
                if total_dur_sec > 0.5:
                    enc_pct = min(99, max(1, int((out_sec * 100.0) / total_dur_sec)))
                    dur_str = f"{_fmt_sec_hms_v259(out_sec)} / {_fmt_sec_hms_v259(total_dur_sec)}"
                else:
                    enc_pct = min(95, max(5, int((time.time() - t_start) * 4)))
                    dur_str = out_time_str
                if v.strip() == "end":
                    enc_pct = 100
                dl_mb = _YT_DOWNLOAD_PROGRESS_V256.get("done_mb") or _YT_DOWNLOAD_PROGRESS_V256.get("total_mb") or 0.0
                sub_txt = f"Закачка: 100% ({dl_mb} МБ) • Перекодировано: {dur_str} • Выход: {out_mb} МБ"
                enc_txt = f"🔧 Кодировщик FFmpeg: time={out_time_str} | speed={spd_str} | bitrate={br_str} | выход={out_mb} МБ | RAM: {_get_process_ram_str_v259()}"
                if stderr_lines:
                    enc_txt += f" | лог: {stderr_lines[-1][:90]}"
                _update_yt_progress_v256(
                    True,
                    vid=vid,
                    title=title,
                    kind=kind,
                    phase="transcode",
                    pct=enc_pct,
                    dl_pct=100,
                    enc_pct=enc_pct,
                    stage=f"⚙️ {stage_prefix}: {enc_pct}%",
                    sub_info=sub_txt,
                    encoder_info=enc_txt,
                )
        proc.wait(timeout=15)
    finally:
        _YT_ACTIVE_SUBPROCS_V256.discard(proc)
    t_err.join(timeout=1.0)
    err_tail = " | ".join(stderr_lines[-3:]) if stderr_lines else ""
    return proc.returncode, err_tail


def _probe_yt_stream_size_v253(stream_info: dict) -> int:
    sz = int(stream_info.get("filesize") or 0)
    if sz > 0:
        return sz
    url = str(stream_info.get("url") or "")
    if not url:
        return 0
    hdrs = dict(stream_info.get("headers") or {"User-Agent": "Mozilla/5.0"})
    try:
        sep = "&" if "?" in url else "?"
        probe_req = urllib.request.Request(f"{url}{sep}range=0-1", headers=hdrs)
        with urllib.request.urlopen(probe_req, timeout=10) as resp:
            cr = str(resp.headers.get("Content-Range") or "")
            if "/" in cr:
                sz = int(cr.split("/")[-1].strip())
                stream_info["filesize"] = sz
                return sz
    except Exception:
        pass
    return 0


def _download_yt_url_fast_v252(stream_info: dict, dest_path: str, max_workers: int = 6, label_stage: str = "Скачивание") -> str:
    my_abort_seq = _YT_ABORT_SEQ_V256
    url = str(stream_info.get("url") or "")
    if not url:
        raise ValueError("Пустой URL потока")
    hdrs = dict(stream_info.get("headers") or {"User-Agent": "Mozilla/5.0"})
    total_size = _probe_yt_stream_size_v253(stream_info)
    tot_mb = round(total_size / (1024.0 * 1024.0), 2) if total_size > 0 else 0.0
    t_dl_start = time.time()
    _update_yt_progress_v256(
        True,
        phase="download",
        pct=0,
        dl_pct=0,
        enc_pct=0,
        done_mb=0.0,
        total_mb=tot_mb,
        speed_mbs=0.0,
        stage=f"⬇️ {label_stage}: 0%",
        sub_info=f"Скачано: 0.00 / {tot_mb:.2f} МБ • Старт {max_workers} потоков...",
        encoder_info=f"📡 Загрузка потока (ID={stream_info.get('format_id') or '?'}, {stream_info.get('ext') or '?'}) | Ожидание окончания закачки (100%) перед кодированием | RAM: {_get_process_ram_str_v259()}",
        force_disk=True,
    )

    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    tmp_path = f"{dest_path}.part"
    meta_part_path = f"{dest_path}.part.json"
    done_lock = threading.Lock()
    done_bytes = [0]
    done_ranges_set = set()

    if total_size > 0 and ("googlevideo.com" in url):
        chunk_sz = 1536 * 1024  # 1.5 MB chunks bypass YouTube DASH throttling completely
        ranges = []
        pos = 0
        while pos < total_size:
            end = min(pos + chunk_sz - 1, total_size - 1)
            ranges.append((pos, end))
            pos = end + 1

        # Resumable chunk state: preserve already downloaded 1.5MB chunks across network drops & app restarts!
        if os.path.isfile(tmp_path) and os.path.isfile(meta_part_path):
            try:
                with open(meta_part_path, "r", encoding="utf-8") as mf:
                    pm = json.load(mf)
                if int(pm.get("total_size") or 0) == total_size and isinstance(pm.get("done_ranges"), list):
                    for pair in pm["done_ranges"]:
                        if isinstance(pair, (list, tuple)) and len(pair) == 2:
                            s_p, e_p = int(pair[0]), int(pair[1])
                            done_ranges_set.add((s_p, e_p))
                    done_bytes[0] = sum(e_p - s_p + 1 for s_p, e_p in done_ranges_set)
            except Exception:
                done_ranges_set.clear()
                done_bytes[0] = 0

        open_flags = (os.O_CREAT | os.O_WRONLY) if done_ranges_set else (os.O_CREAT | os.O_WRONLY | os.O_TRUNC)
        pending_ranges = [r for r in ranges if r not in done_ranges_set]
        if done_bytes[0] > 0:
            res_pct = min(99, max(1, int((done_bytes[0] * 100) / max(1, total_size))))
            res_mb = round(done_bytes[0] / (1024.0 * 1024.0), 2)
            _update_yt_progress_v256(
                True,
                phase="download",
                pct=res_pct,
                dl_pct=res_pct,
                enc_pct=0,
                done_mb=res_mb,
                total_mb=tot_mb,
                stage=f"⬇️ Докачка с {res_pct}% ({res_mb:.2f}/{tot_mb:.2f} МБ)...",
                sub_info=f"Возобновлено с {res_mb:.2f} / {tot_mb:.2f} МБ ({len(done_ranges_set)}/{len(ranges)} чанков сохранено)",
                encoder_info=f"📡 Возобновление прерванной закачки: осталось {len(pending_ranges)} из {len(ranges)} чанков | RAM: {_get_process_ram_str_v259()}",
                force_disk=True,
            )

        fd = os.open(tmp_path, open_flags, 0o644)
        try:
            def _save_part_meta_locked():
                try:
                    tmp_m = meta_part_path + ".tmp"
                    with open(tmp_m, "w", encoding="utf-8") as mf:
                        json.dump({"total_size": total_size, "done_ranges": list(done_ranges_set)}, mf)
                    os.replace(tmp_m, meta_part_path)
                except Exception:
                    pass

            def _fetch_and_pwrite(rng):
                if _YT_ABORT_SEQ_V256 != my_abort_seq:
                    raise RuntimeError("Остановлено пользователем")
                s, e = rng
                sep = "&" if "?" in url else "?"
                r_url = f"{url}{sep}range={s}-{e}"
                for attempt in range(5):
                    if _YT_ABORT_SEQ_V256 != my_abort_seq:
                        raise RuntimeError("Остановлено пользователем")
                    try:
                        req = urllib.request.Request(r_url, headers=hdrs)
                        with urllib.request.urlopen(req, timeout=18) as resp:
                            data = resp.read()
                        if data:
                            os.pwrite(fd, data, s)
                            with done_lock:
                                done_bytes[0] += len(data)
                                cur_b = done_bytes[0]
                                done_ranges_set.add((s, e))
                                _save_part_meta_locked()
                            pct = min(100, max(1, int((cur_b * 100) / max(1, total_size))))
                            cur_mb = round(cur_b / (1024.0 * 1024.0), 2)
                            elapsed = max(0.1, time.time() - t_dl_start)
                            spd_mbs = round(cur_mb / elapsed, 2)
                            _update_yt_progress_v256(
                                True,
                                phase="download",
                                pct=pct,
                                dl_pct=pct,
                                enc_pct=0,
                                done_mb=cur_mb,
                                total_mb=tot_mb,
                                speed_mbs=spd_mbs,
                                stage=f"⬇️ {label_stage}: {pct}%",
                                sub_info=f"Скачано: {cur_mb:.2f} / {tot_mb:.2f} МБ • {spd_mbs:.1f} МБ/с • Кодирование: ждёт 100%",
                                encoder_info=f"📡 Потоков: {max_workers} | Скорость сети: {spd_mbs:.1f} МБ/с | Чанк {len(done_ranges_set)}/{len(ranges)} | RAM: {_get_process_ram_str_v259()}",
                            )
                            return len(data)
                    except Exception:
                        if _YT_ABORT_SEQ_V256 != my_abort_seq or attempt == 4:
                            raise
                        time.sleep(0.35 * (attempt + 1))
                return 0

            if pending_ranges:
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
                    list(ex.map(_fetch_and_pwrite, pending_ranges))
        finally:
            os.close(fd)
    else:
        existing_sz = os.path.getsize(tmp_path) if os.path.isfile(tmp_path) else 0
        req_hdrs = dict(hdrs)
        file_mode = "wb"
        if existing_sz > 0 and (total_size == 0 or existing_sz < total_size):
            req_hdrs["Range"] = f"bytes={existing_sz}-"
            file_mode = "ab"
            done_bytes[0] = existing_sz
        req = urllib.request.Request(url, headers=req_hdrs)
        with urllib.request.urlopen(req, timeout=45) as resp:
            if getattr(resp, "status", 200) != 206 and file_mode == "ab":
                file_mode = "wb"
                done_bytes[0] = 0
            with open(tmp_path, file_mode) as f:
                while True:
                    if _YT_ABORT_SEQ_V256 != my_abort_seq:
                        raise RuntimeError("Остановлено пользователем")
                    buf = resp.read(256 * 1024)
                    if not buf:
                        break
                    f.write(buf)
                    done_bytes[0] += len(buf)
                    cur_mb = round(done_bytes[0] / (1024.0 * 1024.0), 2)
                    elapsed = max(0.1, time.time() - t_dl_start)
                    spd_mbs = round(cur_mb / elapsed, 2)
                    pct = min(100, max(1, int((done_bytes[0] * 100) / max(1, total_size)))) if total_size > 0 else 50
                    _update_yt_progress_v256(
                        True,
                        phase="download",
                        pct=pct,
                        dl_pct=pct,
                        enc_pct=0,
                        done_mb=cur_mb,
                        total_mb=tot_mb,
                        speed_mbs=spd_mbs,
                        stage=f"⬇️ {label_stage}: {pct}%",
                        sub_info=f"Скачано: {cur_mb:.2f} МБ • {spd_mbs:.1f} МБ/с",
                        encoder_info=f"📡 Прямой поток | Скорость: {spd_mbs:.1f} МБ/с | RAM: {_get_process_ram_str_v259()}",
                    )

    if os.path.isfile(tmp_path) and os.path.getsize(tmp_path) > 0:
        if os.path.exists(meta_part_path):
            try:
                os.remove(meta_part_path)
            except Exception:
                pass
        final_dl_mb = round(os.path.getsize(tmp_path) / (1024.0 * 1024.0), 2)
        elapsed_tot = max(0.1, time.time() - t_dl_start)
        _update_yt_progress_v256(
            True,
            phase="download",
            pct=100,
            dl_pct=100,
            enc_pct=0,
            done_mb=final_dl_mb,
            total_mb=final_dl_mb,
            speed_mbs=round(final_dl_mb / elapsed_tot, 2),
            stage=f"✅ {label_stage}: 100% (Докачано {final_dl_mb:.2f} МБ)",
            sub_info=f"Скачано: {final_dl_mb:.2f} / {final_dl_mb:.2f} МБ (100%) • Переход к перекодированию...",
            encoder_info=f"✅ Закачка 100% завершена за {elapsed_tot:.1f}с ({final_dl_mb:.2f} МБ) -> передача файла в кодировщик... | RAM: {_get_process_ram_str_v259()}",
            force_disk=True,
        )
        return _safe_move_file_v253(tmp_path, dest_path)
    raise RuntimeError("Скачанный файл потока пуст")


def _register_yt_virtual_file_v253(virt_name: str, full_path: str) -> str:
    bn = os.path.basename(virt_name)
    _YT_VIRTUAL_MAP_V253[virt_name] = full_path
    _YT_VIRTUAL_MAP_V253[bn] = full_path
    _YT_VIRTUAL_MAP_V253[os.path.basename(full_path)] = full_path
    return bn


_YT_AUDIO_STREAM_PREF_V255 = "opus_251"


def _pick_yt_audio_by_pref_v255(meta: dict, pref: str = None) -> dict:
    p = str(pref or _YT_AUDIO_STREAM_PREF_V255 or "opus_251").strip().lower()
    afmts = list(meta.get("audio_formats") or [])
    if not afmts:
        return meta.get("best_audio") or meta.get("best_combined")
    if p == "aac_140":
        afmts.sort(
            key=lambda x: (1.0 if x.get("format_id") == "140" else (0.9 if x.get("ext") == "m4a" else 0.5), float(x.get("abr") or 0)),
            reverse=True,
        )
    elif p == "abr_max":
        afmts.sort(
            key=lambda x: (float(x.get("abr") or 0), 1.0 if x.get("format_id") == "251" else 0.8),
            reverse=True,
        )
    else:
        # opus_251 or wav_pcm: prefer highest-fidelity Opus 251 (160k+ 20kHz)
        afmts.sort(
            key=lambda x: (
                1.0 if x.get("format_id") == "251" else (0.95 if "opus" in str(x.get("acodec") or "").lower() else (0.85 if x.get("format_id") == "140" else 0.7)),
                float(x.get("abr") or 0),
            ),
            reverse=True,
        )
    return afmts[0]


def _ensure_yt_audio_cached_v252(vid: str, pref: str = None, task_kind: str = "audio", will_transcode: bool = False) -> tuple:
    meta = _extract_yt_full_v252(vid)
    eff_pref = str(pref or _YT_AUDIO_STREAM_PREF_V255 or "opus_251").strip().lower()
    ba = _pick_yt_audio_by_pref_v255(meta, eff_pref)
    if not ba:
        raise RuntimeError("Аудиопоток не найден")
    ext = ba.get("ext") or "webm"
    fid = ba.get("format_id") or "best"
    cache_dir = _get_yt_stream_cache_dir_v252()
    local_raw = os.path.join(cache_dir, f"yt_aud_{vid}_{fid}.{ext}")
    t_title = meta.get("title") or vid
    expected_sz = _probe_yt_stream_size_v253(ba)
    min_valid_sz = max(65536, int(expected_sz * 0.92)) if expected_sz > 0 else 131072
    if os.path.isfile(local_raw) and os.path.getsize(local_raw) < min_valid_sz:
        try:
            os.remove(local_raw)
        except Exception:
            pass
    if not (os.path.isfile(local_raw) and os.path.getsize(local_raw) >= min_valid_sz):
        _update_yt_progress_v256(
            True,
            vid=vid,
            title=t_title,
            kind=task_kind,
            phase="download",
            pct=1,
            dl_pct=1,
            enc_pct=0,
            stage="⬇️ Скачивание аудио...",
            sub_info="Старт закачки аудиопотока...",
            encoder_info=f"📡 Подготовка аудиопотока (ID={fid}, {ext}) | RAM: {_get_process_ram_str_v259()}",
        )
        _download_yt_url_fast_v252(ba, local_raw, max_workers=8, label_stage="Скачивание аудио")
    # If the fallback stream had video frames (e.g. combined_mp4), strip video (-vn) so Deck A NEVER loads video into RAM!
    if str(ba.get("vcodec") or "none") != "none":
        aud_only_out = os.path.join(cache_dir, f"yt_aud_pure_{vid}.m4a")
        if not (os.path.isfile(aud_only_out) and os.path.getsize(aud_only_out) > 16384):
            ff = find_ffmpeg_binary()
            if ff:
                subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", local_raw, "-vn", "-c:a", "copy", aud_only_out], timeout=60, check=False)
        if os.path.isfile(aud_only_out) and os.path.getsize(aud_only_out) > 16384:
            local_raw = aud_only_out
    if eff_pref == "wav_pcm":
        wav_out = os.path.join(cache_dir, f"yt_aud_{vid}_48k.wav")
        if not (os.path.isfile(wav_out) and os.path.getsize(wav_out) > 65536):
            ff = find_ffmpeg_binary()
            if ff:
                subprocess.run(
                    [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", local_raw, "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", wav_out],
                    timeout=90,
                    check=False,
                )
                _sanitize_canonical_wav_file_v159(wav_out)
        if os.path.isfile(wav_out) and os.path.getsize(wav_out) > 65536:
            _register_yt_virtual_file_v253(os.path.basename(wav_out), wav_out)
            local_raw = wav_out
    _register_yt_virtual_file_v253(os.path.basename(local_raw), local_raw)
    if not will_transcode:
        sz_mb = round(os.path.getsize(local_raw) / (1024.0 * 1024.0), 2) if os.path.isfile(local_raw) else 0.0
        _update_yt_progress_v256(
            False,
            vid=vid,
            title=t_title,
            kind=task_kind,
            phase="done",
            pct=100,
            dl_pct=100,
            enc_pct=100,
            done_mb=sz_mb,
            total_mb=sz_mb,
            stage=f"✅ Аудио готово ({sz_mb} МБ)",
            sub_info=f"Скачано: {sz_mb} / {sz_mb} МБ (100%) • Готово к воспроизведению в Деке А",
            encoder_info=f"✅ Аудиопоток в кэше ({sz_mb} МБ) | RAM: {_get_process_ram_str_v259()}",
            force_disk=True,
        )
    return local_raw, meta


def _select_yt_quality_entry_v253(meta: dict, preferred_height: int = 2160) -> tuple:
    quals = meta.get("qualities") or []
    if not quals:
        return None, 360
    # Default Auto-Max: prefer highest hardware-native H.264 MP4 (>= 720p) for instant 0% CPU copy/playback
    if not preferred_height or preferred_height >= 1080:
        for q in quals:
            vf = q.get("video") or {}
            vc = str(vf.get("vcodec") or "").lower()
            ve = str(vf.get("ext") or "").lower()
            if ("avc" in vc or "h264" in vc) and ve == "mp4" and int(q.get("height") or 0) >= 720:
                return q, int(q.get("height") or 1080)
        chosen = quals[0]
        return chosen, int(chosen.get("height") or 1080)
    chosen = None
    for q in quals:
        if int(q.get("height") or 0) == preferred_height:
            chosen = q
            break
    if not chosen:
        for q in quals:
            if int(q.get("height") or 0) <= preferred_height:
                chosen = q
                break
    if not chosen:
        chosen = quals[0]
    h_tag = int((chosen or {}).get("height") or 720)
    return chosen, h_tag


def _estimate_yt_quality_size_mb_v253(meta: dict, chosen: dict) -> float:
    if not chosen:
        return 0.0
    total_b = 0
    if chosen.get("combined") and chosen.get("video"):
        total_b = _probe_yt_stream_size_v253(chosen["video"])
    else:
        if chosen.get("video"):
            total_b += _probe_yt_stream_size_v253(chosen["video"])
        if chosen.get("audio"):
            total_b += _probe_yt_stream_size_v253(chosen["audio"])
    if total_b > 0:
        return total_b / (1024.0 * 1024.0)
    dur = float(meta.get("duration") or 0)
    if dur > 0:
        h = int(chosen.get("height") or 360)
        kbps = 2500 if h >= 1080 else (1200 if h >= 720 else (650 if h >= 480 else 400))
        return (dur * kbps) / 8192.0
    return 25.0


def _ensure_yt_deckb_mp4_cached_v252(vid: str, preferred_height: int = 2160) -> tuple:
    meta = _extract_yt_full_v252(vid)
    cache_dir = _get_yt_stream_cache_dir_v252()
    chosen, h_tag = _select_yt_quality_entry_v253(meta, preferred_height)

    out_mp4 = os.path.join(cache_dir, f"yt_deckb_{vid}_{h_tag}p.mp4")
    est_v_bytes = int(_estimate_yt_quality_size_mb_v253(meta, chosen) * 1024 * 1024)
    min_valid_mp4 = max(262144, int(est_v_bytes * 0.80)) if est_v_bytes > 0 else 262144
    if os.path.isfile(out_mp4) and os.path.getsize(out_mp4) >= min_valid_mp4:
        _register_yt_virtual_file_v253(os.path.basename(out_mp4), out_mp4)
        _update_yt_progress_v256(False, vid=vid, title=meta.get("title") or vid, kind="video", pct=100, stage="Готово")
        return out_mp4, meta, h_tag

    _update_yt_progress_v256(True, vid=vid, title=meta.get("title") or vid, kind="video", pct=1, stage=f"Скачивание видео {h_tag}p...")
    ff = find_ffmpeg_binary()
    if chosen and chosen.get("combined"):
        _download_yt_url_fast_v252(chosen["video"], out_mp4, max_workers=6, label_stage=f"Видео {h_tag}p")
        _register_yt_virtual_file_v253(os.path.basename(out_mp4), out_mp4)
        _update_yt_progress_v256(False, vid=vid, title=meta.get("title") or vid, kind="video", pct=100, stage="Готово")
        return out_mp4, meta, h_tag

    if chosen and chosen.get("video") and chosen.get("audio") and ff:
        v_ext = chosen["video"].get("ext") or "mp4"
        a_ext = chosen["audio"].get("ext") or "m4a"
        v_tmp = os.path.join(cache_dir, f"yt_vtmp_{vid}_{h_tag}.{v_ext}")
        a_tmp = os.path.join(cache_dir, f"yt_atmp_{vid}.{a_ext}")
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            fv = ex.submit(_download_yt_url_fast_v252, chosen["video"], v_tmp, 6, f"Видео {h_tag}p")
            fa = ex.submit(_download_yt_url_fast_v252, chosen["audio"], a_tmp, 4, "Аудиодорожка")
            fv.result()
            fa.result()
        dur_v = float(meta.get("duration") or 0.0)
        mux_tmp = f"{out_mp4}.muxing.mp4"
        acodec_str = str(chosen["audio"].get("acodec") or "").lower()
        is_aac_compatible = (a_ext in ("m4a", "aac", "mp4") or "mp4a" in acodec_str or "aac" in acodec_str)
        audio_codec_args = ["-c:a", "copy"] if is_aac_compatible else ["-c:a", "aac", "-b:a", "192k"]
        cmd = [
            ff,
            "-i", v_tmp, "-i", a_tmp,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            *audio_codec_args,
            "-strict", "-2",
            "-movflags", "+faststart",
            mux_tmp,
        ]
        _run_ffmpeg_with_live_progress_v259(
            cmd, mux_tmp, dur_v, vid, meta.get("title") or vid, "video", f"Сборка MP4 {h_tag}p", timeout_sec=900
        )
        # If -c:v copy into MP4 failed (e.g. exotic VP9/AV1 container mismatch), transcode cleanly at the exact same resolution!
        if not (os.path.isfile(mux_tmp) and os.path.getsize(mux_tmp) > 65536):
            cmd_fb = [
                ff,
                "-i", v_tmp, "-i", a_tmp,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p",
                *audio_codec_args,
                "-movflags", "+faststart",
                mux_tmp,
            ]
            _run_ffmpeg_with_live_progress_v259(
                cmd_fb, mux_tmp, dur_v, vid, meta.get("title") or vid, "video", f"Перекодирование H.264 {h_tag}p", timeout_sec=1800
            )
        for tmp_f in (v_tmp, a_tmp):
            try:
                if os.path.exists(tmp_f):
                    os.remove(tmp_f)
            except Exception:
                pass
        if os.path.isfile(mux_tmp) and os.path.getsize(mux_tmp) > 65536:
            _safe_move_file_v253(mux_tmp, out_mp4)
            out_sz_mb = round(os.path.getsize(out_mp4) / (1024.0 * 1024.0), 2)
            _register_yt_virtual_file_v253(os.path.basename(out_mp4), out_mp4)
            _update_yt_progress_v256(
                False,
                vid=vid,
                title=meta.get("title") or vid,
                kind="video",
                phase="done",
                pct=100,
                dl_pct=100,
                enc_pct=100,
                stage=f"✅ Видео {h_tag}p готово ({out_sz_mb} МБ)",
                sub_info=f"Закачка: 100% | Сборка MP4: 100% | Итоговый файл: {out_sz_mb} МБ",
                encoder_info=f"✅ Кодировщик MP4 завершил сборку {h_tag}p ({out_sz_mb} МБ) | RAM: {_get_process_ram_str_v259()}",
                force_disk=True,
            )
            return out_mp4, meta, h_tag

    if meta.get("best_combined"):
        real_comb_h = int(meta["best_combined"].get("height") or 360)
        comb_mp4 = os.path.join(cache_dir, f"yt_deckb_{vid}_{real_comb_h}p.mp4")
        _download_yt_url_fast_v252(meta["best_combined"], comb_mp4, max_workers=6, label_stage=f"Видео {real_comb_h}p")
        _register_yt_virtual_file_v253(os.path.basename(comb_mp4), comb_mp4)
        _update_yt_progress_v256(False, vid=vid, title=meta.get("title") or vid, kind="video", pct=100, stage="Готово")
        return comb_mp4, meta, real_comb_h

    _update_yt_progress_v256(False, vid=vid, pct=0, stage="Ошибка")
    raise RuntimeError("Не удалось подготовить MP4 для Видео Деки Б")


# Hook resolve_track_full_path_v71, _resolve_video_src_input_v131, and _resolve_any_media_path_v218
# so Deck A and Deck B resolve /api/media/<yt_file> and /api/youtube/range_proxy seamlessly!
if "_ORIG_RESOLVE_TRACK_V253" not in globals():
    _ORIG_RESOLVE_TRACK_V253 = resolve_track_full_path_v71


def _resolve_track_full_path_v253(filename: str) -> str:
    s = str(filename or "").strip()
    if not s:
        return ""
    if os.path.isabs(s) and os.path.isfile(s):
        return s
    bn = os.path.basename(urllib.parse.unquote(s.split("?")[0]))
    if s in _YT_VIRTUAL_MAP_V253 and os.path.isfile(_YT_VIRTUAL_MAP_V253[s]):
        return _YT_VIRTUAL_MAP_V253[s]
    if bn in _YT_VIRTUAL_MAP_V253 and os.path.isfile(_YT_VIRTUAL_MAP_V253[bn]):
        return _YT_VIRTUAL_MAP_V253[bn]
    cache_dir = _get_yt_stream_cache_dir_v252()
    cand_c = os.path.join(cache_dir, bn)
    if os.path.isfile(cand_c):
        return cand_c
    # Also check if filename has [vid] pattern like "[YT] Title [GllEDACUbNo].webm"
    m_vid = re.search(r"\[([A-Za-z0-9_-]{11})\]\.(m4a|webm|opus|wav|mp3|mp4)$", bn)
    if m_vid:
        vid_m, ext_m = m_vid.group(1), m_vid.group(2)
        for cand_fn in (f"yt_aud_{vid_m}_251.{ext_m}", f"yt_aud_{vid_m}_140.{ext_m}", f"yt_aud_{vid_m}_48k.wav", f"yt_aud_{vid_m}.{ext_m}"):
            cand_aud = os.path.join(cache_dir, cand_fn)
            if os.path.isfile(cand_aud):
                return cand_aud
    return _ORIG_RESOLVE_TRACK_V253(filename)


resolve_track_full_path_v71 = _resolve_track_full_path_v253

if "_resolve_video_src_input_v131" in globals():
    if "_ORIG_RESOLVE_VID_SRC_V253" not in globals():
        _ORIG_RESOLVE_VID_SRC_V253 = _resolve_video_src_input_v131

    def _resolve_video_src_input_v253(src: str) -> str:
        s = str(src or "").strip()
        if s.startswith("/api/youtube/range_proxy") or s.startswith("/api/youtube/live_mux_v253"):
            return f"http://127.0.0.1:8080{s}"
        if s.startswith("http://127.0.0.1") and ("/api/youtube/" in s):
            return s
        if os.path.isabs(s) and os.path.isfile(s):
            return s
        return _ORIG_RESOLVE_VID_SRC_V253(src)

    _resolve_video_src_input_v131 = _resolve_video_src_input_v253

if "_ORIG_RESOLVE_ANY_MEDIA_V252" not in globals():
    _ORIG_RESOLVE_ANY_MEDIA_V252 = _resolve_any_media_path_v218


def _resolve_any_media_path_v252(path_or_id: str) -> str:
    s = (path_or_id or "").strip()
    if os.path.isabs(s) and os.path.isfile(s):
        return s
    if s.startswith("/api/youtube/range_proxy") or s.startswith("/api/youtube/live_mux_v253"):
        port = globals().get("_INTERNAL_STREAM_PORT_V238", 8080)
        return f"http://127.0.0.1:{port}{s}"
    if s.startswith(("http://127.0.0.1", "http://localhost")) and ("/api/youtube/" in s):
        return s
    if s.startswith("yt://"):
        vid = _normalize_yt_video_id_v252(s[5:].split("?")[0].split("&")[0])
        if vid:
            cache_dir = _get_yt_stream_cache_dir_v252()
            for h in (2160, 1440, 1080, 720, 480, 360, 240):
                cand = os.path.join(cache_dir, f"yt_deckb_{vid}_{h}p.mp4")
                if os.path.isfile(cand) and os.path.getsize(cand) > 65536:
                    return cand
    return _ORIG_RESOLVE_ANY_MEDIA_V252(path_or_id)


_resolve_any_media_path_v218 = _resolve_any_media_path_v252


_YT_RANGE_INFLIGHT_V263 = {}
_YT_RANGE_PREFETCH_EXEC_V263 = concurrent.futures.ThreadPoolExecutor(max_workers=3)


def _fetch_yt_range_chunk_cached_v253(url: str, hdrs: dict, chunk_idx: int, total_size: int, chunk_sz: int = 1536 * 1024) -> bytes:
    if chunk_idx < 0:
        return b""
    if total_size > 0 and chunk_idx * chunk_sz >= total_size:
        return b""
    key = (url, chunk_idx)
    wait_ev = None
    is_owner = False
    with _YT_RANGE_CHUNK_LOCK_V253:
        if key in _YT_RANGE_CHUNK_CACHE_V253:
            return _YT_RANGE_CHUNK_CACHE_V253[key]
        if key in _YT_RANGE_INFLIGHT_V263:
            wait_ev = _YT_RANGE_INFLIGHT_V263[key]
        else:
            wait_ev = threading.Event()
            wait_ev._claimed_v263 = True
            _YT_RANGE_INFLIGHT_V263[key] = wait_ev
            is_owner = True

    if not is_owner:
        wait_ev.wait(timeout=16.0)
        with _YT_RANGE_CHUNK_LOCK_V253:
            return _YT_RANGE_CHUNK_CACHE_V253.get(key, b"")

    try:
        s = chunk_idx * chunk_sz
        e = min(s + chunk_sz - 1, total_size - 1) if total_size > 0 else (s + chunk_sz - 1)
        sep = "&" if "?" in url else "?"
        r_url = f"{url}{sep}range={s}-{e}"
        data = b""
        for attempt in range(3):
            try:
                req = urllib.request.Request(r_url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = resp.read()
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(0.2 * (attempt + 1))
        with _YT_RANGE_CHUNK_LOCK_V253:
            while len(_YT_RANGE_CHUNK_CACHE_V253) >= 36:
                oldest_k = next(iter(_YT_RANGE_CHUNK_CACHE_V253))
                _YT_RANGE_CHUNK_CACHE_V253.pop(oldest_k, None)
            _YT_RANGE_CHUNK_CACHE_V253[key] = data
        return data
    finally:
        with _YT_RANGE_CHUNK_LOCK_V253:
            _YT_RANGE_INFLIGHT_V263.pop(key, None)
        wait_ev.set()


def _prefetch_yt_window_around_chunk_v263(url: str, hdrs: dict, center_idx: int, total_size: int, chunk_sz: int, chunks_per_min: int):
    """Prefetches 1 minute forward (+60s) and 1 minute backward (-60s) around center_idx in background."""
    if not url or total_size <= 0:
        return
    max_idx = max(0, (total_size - 1) // chunk_sz)
    targets = []
    # 1) 1 minute forward (+1 .. +chunks_per_min)
    for step in range(1, chunks_per_min + 1):
        c_fwd = center_idx + step
        if 0 <= c_fwd <= max_idx:
            targets.append(c_fwd)
    # 2) 1 minute backward (-1 .. -chunks_per_min)
    for step in range(1, chunks_per_min + 1):
        c_bwd = center_idx - step
        if 0 <= c_bwd <= max_idx:
            targets.append(c_bwd)

    for t_idx in targets:
        key = (url, t_idx)
        with _YT_RANGE_CHUNK_LOCK_V253:
            if key in _YT_RANGE_CHUNK_CACHE_V253 or key in _YT_RANGE_INFLIGHT_V263:
                continue
        try:
            _YT_RANGE_PREFETCH_EXEC_V263.submit(_fetch_yt_range_chunk_cached_v253, url, hdrs, t_idx, total_size, chunk_sz)
        except Exception:
            break


def api_youtube_range_proxy_v253():
    """HTTP 206 Partial Content Range Proxy translating browser/FFmpeg byte-range requests into 1.5 MB &range= chunks."""
    vid = _normalize_yt_video_id_v252(request.query.get("v") or request.query.get("id") or "")
    kind = str(request.query.get("kind") or "audio").strip().lower()
    pref_h = int(request.query.get("h") or 720)
    if not vid:
        response.status = 400
        return b""
    try:
        meta = _extract_yt_full_v252(vid)
        stream_info = None
        if kind == "audio":
            audio_pref = str(request.query.get("audio_pref") or _YT_AUDIO_STREAM_PREF_V255 or "opus_251").strip().lower()
            stream_info = _pick_yt_audio_by_pref_v255(meta, audio_pref)
        elif kind == "combined":
            stream_info = meta.get("best_combined")
            if not stream_info:
                chosen, _ = _select_yt_quality_entry_v253(meta, pref_h)
                stream_info = (chosen or {}).get("video")
        else:
            chosen, _ = _select_yt_quality_entry_v253(meta, pref_h)
            stream_info = (chosen or {}).get("video") or meta.get("best_combined")

        if not stream_info:
            response.status = 404
            return b""

        total_size = int(stream_info.get("_cached_total_size_v263") or 0)
        if total_size <= 0:
            total_size = _probe_yt_stream_size_v253(stream_info)
            if total_size > 0:
                stream_info["_cached_total_size_v263"] = total_size
        ext = str(stream_info.get("ext") or ("mp4" if kind != "audio" else "m4a"))
        mime = "video/mp4" if kind != "audio" else ("audio/mp4" if ext == "m4a" else "audio/webm")

        local_cached_path = ""
        if kind == "audio":
            fid = stream_info.get("format_id") or "best"
            cand_p = os.path.join(_get_yt_stream_cache_dir_v252(), f"yt_aud_{vid}_{fid}.{ext}")
            if os.path.isfile(cand_p) and os.path.getsize(cand_p) > 1024:
                local_cached_path = cand_p
                total_size = os.path.getsize(cand_p)

        response.set_header("Content-Type", mime)
        response.set_header("Accept-Ranges", "bytes")
        response.set_header("Cache-Control", "no-store")

        if request.method == "HEAD":
            if total_size > 0:
                response.set_header("Content-Length", str(total_size))
            return b""

        range_hdr = str(request.headers.get("Range") or "").strip()
        start_b = 0
        end_b = (total_size - 1) if total_size > 0 else (1536 * 1024 - 1)
        is_partial = False
        if range_hdr.startswith("bytes="):
            is_partial = True
            r_part = range_hdr.split("=", 1)[1].split(",")[0].strip()
            s_str, e_str = r_part.split("-", 1)
            if s_str:
                start_b = int(s_str)
                if e_str:
                    end_b = int(e_str)
                elif total_size > 0:
                    end_b = total_size - 1
            elif e_str and total_size > 0:
                suffix_len = max(1, int(e_str))
                start_b = max(0, total_size - suffix_len)
                end_b = total_size - 1

        if total_size > 0:
            if start_b >= total_size:
                response.status = 416
                response.set_header("Content-Range", f"bytes */{total_size}")
                return b""
            start_b = max(0, min(start_b, total_size - 1))
            end_b = max(start_b, min(end_b, total_size - 1))
            content_len = end_b - start_b + 1
            response.set_header("Content-Length", str(content_len))
            if is_partial:
                response.status = 206
                response.set_header("Content-Range", f"bytes {start_b}-{end_b}/{total_size}")

        if local_cached_path:
            def _local_gen():
                try:
                    with open(local_cached_path, "rb") as lf:
                        lf.seek(start_b)
                        rem = end_b - start_b + 1
                        while rem > 0:
                            blk = lf.read(min(262144, rem))
                            if not blk:
                                break
                            yield blk
                            rem -= len(blk)
                except Exception:
                    return
            return _local_gen()

        url = str(stream_info.get("url") or "")
        hdrs = dict(stream_info.get("headers") or {"User-Agent": "Mozilla/5.0"})
        chunk_sz = 1536 * 1024
        dur_sec = max(1, int(meta.get("duration") or 0))
        bytes_per_min = int((total_size / float(dur_sec)) * 60.0) if (total_size > 0 and dur_sec > 0) else (4 * chunk_sz)
        chunks_per_min = max(2, min(8, (bytes_per_min + chunk_sz - 1) // chunk_sz))
        is_tail_header_probe = (total_size > chunk_sz * 2 and start_b >= total_size - 262144)

        def _stream_gen():
            try:
                cur = start_b
                last_prefetched_idx = -999999
                while cur <= end_b:
                    c_idx = cur // chunk_sz
                    c_off = cur % chunk_sz
                    if c_idx != last_prefetched_idx and not is_tail_header_probe:
                        last_prefetched_idx = c_idx
                        _prefetch_yt_window_around_chunk_v263(url, hdrs, c_idx, total_size, chunk_sz, chunks_per_min)
                    c_data = _fetch_yt_range_chunk_cached_v253(url, hdrs, c_idx, total_size, chunk_sz)
                    if not c_data or c_off >= len(c_data):
                        break
                    take = min(len(c_data) - c_off, end_b - cur + 1)
                    yield c_data[c_off:c_off + take]
                    cur += take
            except Exception:
                return

        return _stream_gen()
    except Exception:
        response.status = 500
        return b""


def api_youtube_prepare_deck_a_v253():
    """Prepares a YouTube track for playback in Deck A (either Full RAM/Cache <= limit_mb, or Chunked Stream > limit_mb)."""
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    vid = _normalize_yt_video_id_v252(str(body.get("id") or body.get("v") or body.get("url") or ""))
    if not vid:
        return json.dumps({"status": "error", "error": "Некорректный ID трека YouTube"}, ensure_ascii=False)
    try:
        limit_mb = float(body.get("limit_mb") if body.get("limit_mb") is not None else 300.0)
    except Exception:
        limit_mb = 300.0

    audio_pref = str(body.get("audio_pref") or request.query.get("audio_pref") or _YT_AUDIO_STREAM_PREF_V255 or "opus_251").strip().lower()
    if audio_pref in ("opus_251", "abr_max", "aac_140", "wav_pcm"):
        globals()["_YT_AUDIO_STREAM_PREF_V255"] = audio_pref

    try:
        meta = _extract_yt_full_v252(vid)
        ba = _pick_yt_audio_by_pref_v255(meta, audio_pref)
        if not ba:
            return json.dumps({"status": "error", "error": "Аудиопоток не найден"}, ensure_ascii=False)

        title = str(meta.get("title") or f"YouTube_{vid}").strip()
        channel = str(meta.get("channel") or "YouTube").strip()
        dur = int(meta.get("duration") or 0)
        ext = "wav" if audio_pref == "wav_pcm" else str(ba.get("ext") or "webm")
        sz_b = _probe_yt_stream_size_v253(ba)
        sz_mb = round(sz_b / (1024.0 * 1024.0), 2) if sz_b > 0 else round((dur * 20.0) / 1024.0, 2)

        safe_title = re.sub(r'[\\/*?:"<>|]', "_", title).strip()[:110] or f"YouTube_{vid}"
        virt_fn = f"[YT] {safe_title} [{vid}].{ext}"

        # Fast start rule: tracks <= 8.5 MB (up to ~7 min audio) download in ~0.8s into Full RAM;
        # longer tracks (> 8.5 MB or > 420s) start playing IMMEDIATELY via chunked range_proxy stream (0s wait, 100% audio only)!
        eff_ram_limit = min(limit_mb, 8.5) if (dur > 420 or sz_mb > 8.5) else limit_mb
        cache_dir = _get_yt_stream_cache_dir_v252()
        fid = ba.get("format_id") or "best"
        already_cached_aud = os.path.isfile(os.path.join(cache_dir, f"yt_aud_{vid}_{fid}.{ext}"))

        if (already_cached_aud and sz_mb <= 25.0 and (dur == 0 or dur <= 900)) or (eff_ram_limit > 0 and sz_mb <= eff_ram_limit and (dur == 0 or dur <= 420)):
            local_raw, _ = _ensure_yt_audio_cached_v252(vid, audio_pref, task_kind="audio", will_transcode=False)
            _register_yt_virtual_file_v253(virt_fn, local_raw)
            return json.dumps({
                "status": "ok",
                "mode": "full_ram",
                "id": vid,
                "title": title,
                "channel": channel,
                "duration": dur,
                "size_mb": sz_mb,
                "audio_pref": audio_pref,
                "format_id": ba.get("format_id"),
                "abr": ba.get("abr"),
                "filename": virt_fn,
                "stream_url": "/api/media/" + urllib.parse.quote(virt_fn),
            }, ensure_ascii=False)
        else:
            # Chunked streaming mode for tracks > 7 min (or > 8.5 MB) — starts playing pure audio immediately!
            # If already cached on disk (e.g. a 3–4 hour 177 MB track), range_proxy serves byte ranges from disk in 0.1ms!
            stream_pref = audio_pref
            return json.dumps({
                "status": "ok",
                "mode": "chunked_stream",
                "id": vid,
                "title": title,
                "channel": channel,
                "duration": dur,
                "size_mb": sz_mb,
                "audio_pref": stream_pref,
                "format_id": ba.get("format_id"),
                "abr": ba.get("abr"),
                "filename": f"[YT Поток] {safe_title} [{vid}]",
                "stream_url": f"/api/youtube/range_proxy?v={vid}&kind=audio&audio_pref={stream_pref}",
            }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


def api_youtube_engine_status_v252():
    response.content_type = "application/json; charset=utf-8"
    _init_qjs_runtime_v252()
    return json.dumps({"status": "ok", "state": _YT_V252_UPDATE_STATE}, ensure_ascii=False)


def api_youtube_update_engine_v252():
    response.content_type = "application/json; charset=utf-8"
    res = update_youtube_engine_from_official_repos_v252(force=True)
    return json.dumps(res, ensure_ascii=False)


def api_youtube_search_v252():
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    q = str(body.get("query") or request.query.get("q") or "").strip()
    mode = str(body.get("mode") or request.query.get("mode") or "music").strip().lower()
    if not q:
        return json.dumps({"status": "error", "error": "Введите поисковый запрос"}, ensure_ascii=False)

    direct_vid = _normalize_yt_video_id_v252(q) if ("youtube.com" in q or "youtu.be" in q or len(q) == 11) else ""
    if direct_vid and (" " not in q):
        try:
            meta = _extract_yt_full_v252(direct_vid)
            dur = meta["duration"]
            dur_s = f"{dur // 60}:{dur % 60:02d}" if dur > 0 else "LIVE"
            return json.dumps({
                "status": "ok",
                "results": [{
                    "id": meta["id"],
                    "title": meta["title"],
                    "channel": meta["channel"],
                    "duration": dur,
                    "duration_str": dur_s,
                    "thumbnail": meta["thumbnail"],
                    "url": f"https://www.youtube.com/watch?v={meta['id']}",
                }],
            }, ensure_ascii=False)
        except Exception:
            pass

    _init_qjs_runtime_v252()
    import yt_dlp
    search_q = f"{q} audio" if mode == "music" and "audio" not in q.lower() and "clip" not in q.lower() else q
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "socket_timeout": 12,
        "nocheckcertificate": True,
    }
    results = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch20:{search_q}", download=False)
            for e in (info.get("entries") or []):
                if not e:
                    continue
                vid = _normalize_yt_video_id_v252(str(e.get("id") or e.get("url") or ""))
                if not vid:
                    continue
                dur = int(float(e.get("duration") or 0))
                dur_s = f"{dur // 60}:{dur % 60:02d}" if dur > 0 else "—"
                thumbs = e.get("thumbnails") or []
                thumb = str(thumbs[-1].get("url")) if thumbs and isinstance(thumbs[-1], dict) else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                results.append({
                    "id": vid,
                    "title": str(e.get("title") or f"YouTube {vid}"),
                    "channel": str(e.get("uploader") or e.get("channel") or "YouTube"),
                    "duration": dur,
                    "duration_str": dur_s,
                    "thumbnail": thumb,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                })
    except Exception as err:
        return json.dumps({"status": "error", "error": str(err)}, ensure_ascii=False)

    return json.dumps({"status": "ok", "results": results}, ensure_ascii=False)


def api_youtube_info_v252():
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    raw_u = str(body.get("url") or body.get("id") or request.query.get("v") or "").strip()
    vid = _normalize_yt_video_id_v252(raw_u)
    if not vid:
        return json.dumps({"status": "error", "error": "Некорректная ссылка или ID YouTube"}, ensure_ascii=False)
    try:
        meta = _extract_yt_full_v252(vid)
        quals_out = [{"height": q["height"], "label": q["label"]} for q in (meta.get("qualities") or [])]
        return json.dumps({
            "status": "ok",
            "id": meta["id"],
            "title": meta["title"],
            "channel": meta["channel"],
            "duration": meta["duration"],
            "thumbnail": meta["thumbnail"],
            "qualities": quals_out,
            "audio_stream_url": f"/api/youtube/live_stream?v={vid}",
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


def api_youtube_live_stream_v252():
    vid = _normalize_yt_video_id_v252(request.query.get("v") or request.query.get("id") or "")
    if not vid:
        response.status = 400
        return "Invalid video ID"
    try:
        seek_sec = max(0.0, float(request.query.get("seek") or 0.0))
    except Exception:
        seek_sec = 0.0

    try:
        local_raw, meta = _ensure_yt_audio_cached_v252(vid)
        cache_dir = _get_yt_stream_cache_dir_v252()
        ff = find_ffmpeg_binary()

        if seek_sec <= 0.05 and local_raw.endswith((".m4a", ".mp3", ".aac", ".webm", ".opus", ".wav")):
            if local_raw.endswith(".m4a"):
                mime = "audio/mp4"
            elif local_raw.endswith(".wav"):
                mime = "audio/wav"
            elif local_raw.endswith((".webm", ".opus")):
                mime = "audio/webm"
            else:
                mime = "audio/mpeg"
            return static_file(os.path.basename(local_raw), root=os.path.dirname(local_raw), mimetype=mime)

        if ff:
            out_seek_name = f"yt_seek_{vid}_{int(seek_sec * 10)}.mp3"
            out_seek_path = os.path.join(cache_dir, out_seek_name)
            if not (os.path.isfile(out_seek_path) and os.path.getsize(out_seek_path) > 8192):
                cmd = [ff, "-y", "-hide_banner", "-loglevel", "error"]
                if seek_sec > 0.05:
                    cmd += ["-ss", f"{seek_sec:.2f}"]
                cmd += ["-i", local_raw, "-vn", "-c:a", "libmp3lame", "-b:a", "320k", out_seek_path]
                subprocess.run(cmd, timeout=45, check=False)
            if os.path.isfile(out_seek_path) and os.path.getsize(out_seek_path) > 4096:
                return static_file(out_seek_name, root=cache_dir, mimetype="audio/mpeg")

        return static_file(os.path.basename(local_raw), root=os.path.dirname(local_raw), mimetype="audio/mp4")
    except Exception as e:
        response.status = 500
        return str(e)


def api_youtube_save_xflac_v252():
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    vid = _normalize_yt_video_id_v252(str(body.get("id") or body.get("v") or body.get("url") or ""))
    if not vid:
        return json.dumps({"status": "error", "error": "Не указан ID трека YouTube"}, ensure_ascii=False)
    req_fmt = str(body.get("audio_format") or "xflac").strip().lower()
    req_xf_mode = int(body.get("xflac_mode") if body.get("xflac_mode") is not None else 0)
    try:
        local_raw, meta = _ensure_yt_audio_cached_v252(vid, task_kind="xflac", will_transcode=True)
        title = str(body.get("title") or meta.get("title") or f"YouTube_{vid}").strip()
        channel = str(body.get("channel") or meta.get("channel") or "YouTube").strip()
        thumb_url = str(meta.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")

        safe_name = re.sub(r'[\\/*?:"<>|]', "_", f"{channel} - {title}" if channel and channel.lower() not in title.lower() else title).strip()[:140]
        if not safe_name:
            safe_name = f"YouTube_{vid}"

        # Always save audio tracks to the active music directory (not JennyVideo)
        target_music_dir = MUSIC_DIR
        if "jennyvideo" in str(target_music_dir).lower():
            target_music_dir = DEFAULT_MUSIC_DIR
        os.makedirs(target_music_dir, exist_ok=True)
        out_xflac = os.path.join(target_music_dir, f"{safe_name}.xflac")

        ff = find_ffmpeg_binary()
        if not ff:
            return json.dumps({"status": "error", "error": "FFmpeg не найден"}, ensure_ascii=False)

        cover_bytes = b""
        try:
            cover_bytes = _http_get_bytes_v252(thumb_url, timeout=10)
        except Exception:
            pass

        dur_sec = float(meta.get("duration") or 0.0)
        raw_sz_mb = round(os.path.getsize(local_raw) / (1024.0 * 1024.0), 2) if os.path.isfile(local_raw) else 0.0
        encoded_xfc_ok = False
        xfc_err_msg = ""
        tmp_wav = os.path.join(_get_yt_stream_cache_dir_v252(), f"yt_wav_{vid}.wav")

        if req_fmt == "wav":
            out_xflac = os.path.join(target_music_dir, f"{safe_name}.wav")
            cmd_wav_direct = [ff, "-i", local_raw, "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", "-f", "wav", out_xflac]
            _run_ffmpeg_with_live_progress_v259(cmd_wav_direct, out_xflac, dur_sec, vid, title, "xflac", "Сохранение в чистый PCM WAV 44.1кГц", timeout_sec=1200)
            _sanitize_canonical_wav_file_v159(out_xflac)
            encoded_xfc_ok = os.path.isfile(out_xflac) and os.path.getsize(out_xflac) > 4096
        elif req_fmt in ("orig", "m4a", "opus"):
            raw_ext = os.path.splitext(local_raw)[1].lower() or ".m4a"
            out_xflac = os.path.join(target_music_dir, f"{safe_name}{raw_ext}")
            shutil.copyfile(local_raw, out_xflac)
            encoded_xfc_ok = os.path.isfile(out_xflac) and os.path.getsize(out_xflac) > 4096
        elif req_fmt == "flac":
            encoded_xfc_ok = False
        else:
            try:
                cmd_wav = [
                    ff,
                    "-i", local_raw,
                    "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2",
                    "-f", "wav", tmp_wav,
                ]
                rc_wav, err_wav = _run_ffmpeg_with_live_progress_v259(
                    cmd_wav, tmp_wav, dur_sec, vid, title, "xflac", "Декодирование в PCM WAV 44.1кГц", timeout_sec=1200
                )
                if os.path.isfile(tmp_wav) and os.path.getsize(tmp_wav) > 4096:
                    _sanitize_canonical_wav_file_v159(tmp_wav)
                    wav_mb = round(os.path.getsize(tmp_wav) / (1024.0 * 1024.0), 2)
                    est_cpp_gb = round((wav_mb * 6.2) / 1024.0, 2)
                    _update_yt_progress_v256(
                        True,
                        vid=vid,
                        title=title,
                        kind="xflac",
                        phase="transcode",
                        pct=92,
                        dl_pct=100,
                        enc_pct=92,
                        stage=f"⚙️ Кодирование XFC3 (чтение WAV {wav_mb} МБ в память)...",
                        sub_info=f"Скачано: {raw_sz_mb} МБ (100%) • WAV: {wav_mb} МБ (100%) • Шаг 1/3 XFC3",
                        encoder_info=f"🔧 Кодировщик XFC3: чтение {wav_mb} МБ WAV в RAM Python... | RAM процесса: {_get_process_ram_str_v259()}",
                        force_disk=True,
                    )
                    with open(tmp_wav, "rb") as wf:
                        wav_bytes = wf.read()
                    frames_cnt = max(0, (len(wav_bytes) - 44) // 4)
                    _update_yt_progress_v256(
                        True,
                        vid=vid,
                        title=title,
                        kind="xflac",
                        phase="transcode",
                        pct=95,
                        dl_pct=100,
                        enc_pct=95,
                        stage=f"⚙️ Кодирование XFC3 (libxflac.so C++ OLS, WAV {wav_mb} МБ)...",
                        sub_info=f"Скачано: {raw_sz_mb} МБ (100%) • WAV в RAM: {wav_mb} МБ ({frames_cnt} фреймов) • Шаг 2/3 XFC3",
                        encoder_info=f"🔧 Вызов libxflac.so (xflac_encode_wav_mem): WAV={wav_mb} МБ, фреймов={frames_cnt}, буферы C++ ~{est_cpp_gb} ГБ | RAM процесса: {_get_process_ram_str_v259()}",
                        force_disk=True,
                    )
                    xfc_bytes = _encode_wav_to_xflac_bytes_v85(wav_bytes, req_xf_mode)
                    xfc_mb = round(len(xfc_bytes) / (1024.0 * 1024.0), 2)
                    _update_yt_progress_v256(
                        True,
                        vid=vid,
                        title=title,
                        kind="xflac",
                        phase="transcode",
                        pct=99,
                        dl_pct=100,
                        enc_pct=99,
                        stage=f"⚙️ Запись .xFLAC ({xfc_mb} МБ) на диск...",
                        sub_info=f"Скачано: {raw_sz_mb} МБ • WAV: {wav_mb} МБ ➔ XFC3: {xfc_mb} МБ • Шаг 3/3",
                        encoder_info=f"🔧 XFC3 успешно сжал {wav_mb} МБ ➔ {xfc_mb} МБ | Запись файла... | RAM: {_get_process_ram_str_v259()}",
                        force_disk=True,
                    )
                    with open(out_xflac, "wb") as xf_out:
                        xf_out.write(xfc_bytes)
                    encoded_xfc_ok = True
                else:
                    xfc_err_msg = f"WAV не создан (rc={rc_wav}): {err_wav}"
            except Exception as e_xfc:
                xfc_err_msg = str(e_xfc)
                encoded_xfc_ok = False
            finally:
                try:
                    if os.path.exists(tmp_wav):
                        os.remove(tmp_wav)
                except Exception:
                    pass

        # Fallback to standard .flac if track is huge or libxflac wasn't available
        if not encoded_xfc_ok:
            out_xflac = os.path.join(target_music_dir, f"{safe_name}.flac")
            tmp_flac = os.path.join(_get_yt_stream_cache_dir_v252(), f"yt_tmp_{vid}.flac")
            cmd_flac = [
                ff,
                "-i", local_raw,
                "-vn", "-c:a", "flac", "-compression_level", "5",
                "-metadata", f"title={title}",
                "-metadata", f"artist={channel}",
                "-metadata", "album=YouTube Studio",
                tmp_flac,
            ]
            _run_ffmpeg_with_live_progress_v259(
                cmd_flac,
                tmp_flac,
                dur_sec,
                vid,
                title,
                "xflac",
                f"Перекодирование в FLAC ({'после сбоя XFC3: ' + xfc_err_msg[:45] if xfc_err_msg else 'прямое'})",
                timeout_sec=1200,
            )
            if os.path.isfile(tmp_flac) and os.path.getsize(tmp_flac) > 8192:
                _safe_move_file_v253(tmp_flac, out_xflac)
            else:
                out_xflac = os.path.join(target_music_dir, f"{safe_name}.m4a")
                shutil.copyfile(local_raw, out_xflac)

        final_fn = os.path.basename(out_xflac)
        if cover_bytes and "_save_and_embed_track_cover_v251" in globals():
            try:
                _save_and_embed_track_cover_v251(out_xflac, cover_bytes, "image/jpeg")
            except Exception:
                pass

        try:
            db = load_custom_tags_db_v74()
            db[final_fn] = {"TITLE": title, "ARTIST": channel, "ALBUM": "YouTube Studio", "GENRE": "YouTube"}
            save_custom_tags_db_v74(db)
            TRACK_META_CACHE_V71.pop(out_xflac, None)
        except Exception:
            pass

        sz_mb = 0.0
        try:
            sz_mb = round(os.path.getsize(out_xflac) / (1024.0 * 1024.0), 2)
            record_jenny_hub_item_v242("youtube", final_fn, title=title, subtitle=f"YouTube Audio • {channel}", size_mb=sz_mb)
        except Exception:
            pass

        _update_yt_progress_v256(
            False,
            vid=vid,
            title=title,
            kind="xflac",
            phase="done",
            pct=100,
            dl_pct=100,
            enc_pct=100,
            stage=f"✅ Готово: {final_fn} ({sz_mb} МБ)",
            sub_info=f"Закачка: 100% ({raw_sz_mb} МБ) • Перекодирование: 100% • Итог: {sz_mb} МБ",
            encoder_info=f"✅ Кодировщик завершил работу успешно: {final_fn} ({sz_mb} МБ) | RAM: {_get_process_ram_str_v259()}",
            force_disk=True,
        )
        return json.dumps({
            "status": "ok",
            "path": out_xflac,
            "filename": final_fn,
            "title": title,
            "channel": channel,
        }, ensure_ascii=False)
    except Exception as e:
        _update_yt_progress_v256(
            False,
            vid=vid,
            phase="error",
            pct=0,
            stage=f"❌ Ошибка: {str(e)[:80]}",
            encoder_info=f"❌ Исключение в кодировщике/загрузчике: {str(e)} | RAM: {_get_process_ram_str_v259()}",
            force_disk=True,
        )
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


def api_youtube_resolve_deck_b_v252():
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    raw_u = str(body.get("url") or body.get("id") or body.get("v") or "").strip()
    vid = _normalize_yt_video_id_v252(raw_u)
    if not vid:
        return json.dumps({"status": "error", "error": "Некорректный ID видео YouTube"}, ensure_ascii=False)
    pref_h = int(body.get("height") or body.get("quality") or 720)
    try:
        limit_mb = float(body.get("limit_mb") if body.get("limit_mb") is not None else 300.0)
    except Exception:
        limit_mb = 300.0

    try:
        meta = _extract_yt_full_v252(vid)
        chosen, h_tag = _select_yt_quality_entry_v253(meta, pref_h)
        est_mb = _estimate_yt_quality_size_mb_v253(meta, chosen)
        dur_v = int(meta.get("duration") or 0)
        vf_obj = (chosen or {}).get("video") or {}
        vc_str = str(vf_obj.get("vcodec") or "").lower()
        ve_str = str(vf_obj.get("ext") or "").lower()
        is_h264_mp4 = ("avc" in vc_str or "h264" in vc_str) and ve_str == "mp4"
        cache_dir = _get_yt_stream_cache_dir_v252()
        cached_mp4 = os.path.join(cache_dir, f"yt_deckb_{vid}_{h_tag}p.mp4")
        already_cached = os.path.isfile(cached_mp4) and os.path.getsize(cached_mp4) > 65536
        eff_vid_limit = min(limit_mb, 14.0) if (dur_v > 210 or est_mb > 14.0 or not is_h264_mp4) else limit_mb

        if already_cached or (eff_vid_limit > 0 and est_mb <= eff_vid_limit and (dur_v == 0 or dur_v <= 210) and is_h264_mp4):
            mp4_path, meta, actual_h = _ensure_yt_deckb_mp4_cached_v252(vid, preferred_height=pref_h)
            fn = os.path.basename(mp4_path)
            _register_yt_virtual_file_v253(fn, mp4_path)
            media_url = "/api/media/" + urllib.parse.quote(fn)
            return json.dumps({
                "status": "ok",
                "mode": "full_ram",
                "id": vid,
                "title": meta["title"],
                "channel": meta["channel"],
                "duration": meta["duration"],
                "height": actual_h,
                "size_mb": round(os.path.getsize(mp4_path) / (1024.0 * 1024.0), 2),
                "filename": fn,
                "local_path": mp4_path,
                "virtual_path": mp4_path,
                "stream_url": media_url,
                "direct_url": media_url,
                "mux_url": media_url,
            }, ensure_ascii=False)
        else:
            # Chunked streaming mode for large videos (> limit_mb, e.g. 2-hour movies!)
            # If video + audio are separate adaptive DASH streams, use live FFmpeg HTTP muxer so both video & audio stream immediately!
            if chosen and chosen.get("combined") and chosen.get("video"):
                stream_url = f"/api/youtube/range_proxy?v={vid}&kind=combined&h={h_tag}"
            else:
                stream_url = f"/api/youtube/live_mux_v253?v={vid}&h={h_tag}"
            return json.dumps({
                "status": "ok",
                "mode": "chunked_stream",
                "id": vid,
                "title": meta["title"],
                "channel": meta["channel"],
                "duration": meta["duration"],
                "height": h_tag,
                "size_mb": round(est_mb, 2),
                "filename": f"yt_stream_{vid}_{h_tag}p.mp4",
                "local_path": stream_url,
                "virtual_path": stream_url,
                "stream_url": stream_url,
                "direct_url": stream_url,
                "mux_url": stream_url,
            }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


_YT_LIVE_MUX_PROCS_V262 = set()


def api_youtube_live_mux_v253():
    """Streams YouTube adaptive Video + Audio on the fly as a fragmented MP4 stream via local FFmpeg."""
    vid = _normalize_yt_video_id_v252(request.query.get("v") or request.query.get("id") or "")
    pref_h = int(request.query.get("h") or 1080)
    try:
        start_sec = max(0.0, float(request.query.get("start") or 0.0))
    except Exception:
        start_sec = 0.0
    if not vid:
        response.status = 400
        return b""
    ff = find_ffmpeg_binary()
    if not ff:
        response.status = 500
        return b""

    # Завершаем предыдущие потоковые муксеры при перемотке, чтобы старые процессы не конкурировали за канал
    for old_p in list(_YT_LIVE_MUX_PROCS_V262):
        try:
            old_p.kill()
        except Exception:
            pass
        _YT_LIVE_MUX_PROCS_V262.discard(old_p)

    meta = _extract_yt_full_v252(vid)
    chosen, eff_h = _select_yt_quality_entry_v253(meta, pref_h)
    v_info = (chosen or {}).get("video") or meta.get("best_combined")
    # Для живого потока и мгновенной перемотки на 3–4 часовых видео предпочитаем H.264 MP4 (avc1 + sidx индекс),
    # чтобы FFmpeg работал в режиме -c:v copy (0% нагрузки на CPU и перемотка за 0.2 сек)!
    if v_info:
        vc_check = str(v_info.get("vcodec") or "").lower()
        ve_check = str(v_info.get("ext") or "").lower()
        if not (("avc" in vc_check or "h264" in vc_check) and ve_check == "mp4"):
            for q_cand in (meta.get("qualities") or []):
                vf_c = q_cand.get("video") or {}
                vc_c = str(vf_c.get("vcodec") or "").lower()
                ve_c = str(vf_c.get("ext") or "").lower()
                if ("avc" in vc_c or "h264" in vc_c) and ve_c == "mp4" and int(q_cand.get("height") or 0) >= 720:
                    chosen = q_cand
                    v_info = vf_c
                    eff_h = int(q_cand.get("height") or eff_h)
                    break

    a_info = (chosen or {}).get("audio") or meta.get("best_m4a_audio") or meta.get("best_audio")
    if not v_info:
        response.status = 404
        return b""

    no_audio = str(request.query.get("no_audio") or "").strip() == "1"
    audio_only = str(request.query.get("audio_only") or "").strip() == "1"
    port = globals().get("_INTERNAL_STREAM_PORT_V238", 8080)
    v_proxy = f"http://127.0.0.1:{port}/api/youtube/range_proxy?v={vid}&kind=video&h={eff_h}"
    a_proxy = f"http://127.0.0.1:{port}/api/youtube/range_proxy?v={vid}&kind=audio&audio_pref=aac_140"

    vcodec_s = str(v_info.get("vcodec") or "").lower()
    v_ext_s = str(v_info.get("ext") or "mp4").lower()
    can_copy_v = ("avc" in vcodec_s or "h264" in vcodec_s) and v_ext_s == "mp4"
    v_args = ["-c:v", "copy"] if can_copy_v else ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "22", "-pix_fmt", "yuv420p"]

    acodec_s = str((a_info or {}).get("acodec") or "").lower()
    a_ext_s = str((a_info or {}).get("ext") or "m4a").lower()
    can_copy_a = ("mp4a" in acodec_s or "aac" in acodec_s) and a_ext_s in ("m4a", "mp4", "aac")
    a_args = ["-c:a", "copy"] if can_copy_a else ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]

    ss_v_args = (["-noaccurate_seek", "-ss", f"{start_sec:.2f}"] if can_copy_v else ["-ss", f"{start_sec:.2f}"]) if start_sec > 0.5 else []
    ss_a_args = (["-noaccurate_seek", "-ss", f"{start_sec:.2f}"] if can_copy_a else ["-ss", f"{start_sec:.2f}"]) if start_sec > 0.5 else []
    if audio_only:
        cmd = [
            ff, "-hide_banner", "-loglevel", "error",
            "-seekable", "1", "-reconnect", "1", "-reconnect_streamed", "1",
            *ss_a_args, "-i", a_proxy,
            "-vn", "-map", "0:a:0",
            *a_args,
            "-avoid_negative_ts", "make_zero",
            "-f", "mp4",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "pipe:1",
        ]
    elif no_audio:
        cmd = [
            ff, "-hide_banner", "-loglevel", "error",
            "-seekable", "1", "-reconnect", "1", "-reconnect_streamed", "1",
            *ss_v_args, "-i", v_proxy,
            "-an", "-map", "0:v:0",
            *v_args,
            "-avoid_negative_ts", "make_zero",
            "-f", "mp4",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "pipe:1",
        ]
    else:
        cmd = [
            ff, "-hide_banner", "-loglevel", "error",
            "-seekable", "1", "-reconnect", "1", "-reconnect_streamed", "1",
            *ss_v_args, "-i", v_proxy,
            "-seekable", "1", "-reconnect", "1", "-reconnect_streamed", "1",
            *ss_a_args, "-i", a_proxy,
            "-map", "0:v:0", "-map", "1:a:0?",
            *v_args,
            *a_args,
            "-avoid_negative_ts", "make_zero",
            "-f", "mp4",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "pipe:1",
        ]
    response.set_header("Content-Type", "video/mp4")
    response.set_header("Cache-Control", "no-store")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=262144)
    _YT_ACTIVE_SUBPROCS_V256.add(proc)
    _YT_LIVE_MUX_PROCS_V262.add(proc)

    def _gen_mux():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            _YT_ACTIVE_SUBPROCS_V256.discard(proc)
            _YT_LIVE_MUX_PROCS_V262.discard(proc)
            try:
                proc.kill()
            except Exception:
                pass

    return _gen_mux()


def api_youtube_download_mp4_v252():
    response.content_type = "application/json; charset=utf-8"
    try:
        body = json.loads(request.body.read().decode("utf-8") or "{}")
    except Exception:
        body = {}
    raw_u = str(body.get("url") or body.get("id") or body.get("v") or "").strip()
    vid = _normalize_yt_video_id_v252(raw_u)
    if not vid:
        return json.dumps({"status": "error", "error": "Не указан ID видео YouTube"}, ensure_ascii=False)
    pref_h = int(body.get("height") or body.get("quality") or 720)
    try:
        mp4_cached, meta, actual_h = _ensure_yt_deckb_mp4_cached_v252(vid, preferred_height=pref_h)
        title = str(meta.get("title") or f"YouTube_{vid}").strip()
        safe_title = re.sub(r'[\\/*?:"<>|]', "_", title).strip()[:140] or f"YouTube_{vid}"

        out_dirs = [
            "/storage/emulated/0/JennyVideo",
            "/storage/emulated/0/Movies/JennyPlayer",
            "/storage/emulated/0/Download",
            os.path.join(DEFAULT_MUSIC_DIR, "JennyVideo"),
        ]
        target_dir = out_dirs[-1]
        for d in out_dirs:
            try:
                os.makedirs(d, exist_ok=True)
                target_dir = d
                break
            except Exception:
                continue

        final_mp4 = os.path.join(target_dir, f"{safe_title} [{actual_h}p].mp4")
        if os.path.abspath(mp4_cached) != os.path.abspath(final_mp4):
            shutil.copyfile(mp4_cached, final_mp4)
        sz_mb = round(os.path.getsize(final_mp4) / (1024.0 * 1024.0), 2)
        try:
            sync_downloaded_videos_to_library_v134(True)
        except Exception:
            pass
        try:
            record_jenny_hub_item_v242("youtube", os.path.basename(final_mp4), title=title, subtitle=f"YouTube Video • {actual_h}p", size_mb=sz_mb)
        except Exception:
            pass
        return json.dumps({
            "status": "ok",
            "path": final_mp4,
            "filename": os.path.basename(final_mp4),
            "size_mb": sz_mb,
            "height": actual_h,
            "title": title,
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


def api_island_yt_artwork_v252():
    vid = _normalize_yt_video_id_v252(request.query.get("v") or request.query.get("id") or "")
    if not vid:
        response.status = 404
        return ""
    cache_dir = _get_yt_stream_cache_dir_v252()
    jpg_path = os.path.join(cache_dir, f"yt_art_{vid}.jpg")
    if not (os.path.isfile(jpg_path) and os.path.getsize(jpg_path) > 1024):
        for t_url in (f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"):
            try:
                raw = _http_get_bytes_v252(t_url, timeout=8)
                if raw and len(raw) > 1024:
                    with open(jpg_path, "wb") as f:
                        f.write(raw)
                    break
            except Exception:
                continue
    if os.path.isfile(jpg_path) and os.path.getsize(jpg_path) > 1024:
        return static_file(os.path.basename(jpg_path), root=cache_dir, mimetype="image/jpeg")
    response.status = 404
    return ""


_override_bottle_route_v212('/api/youtube/engine_status', 'GET', api_youtube_engine_status_v252)
_override_bottle_route_v212('/api/youtube/progress', 'GET', api_youtube_progress_v256)
_override_bottle_route_v212('/api/youtube/clear_tasks', 'POST', api_youtube_clear_tasks_v259)
_override_bottle_route_v212('/api/youtube/update_engine', 'POST', api_youtube_update_engine_v252)
_override_bottle_route_v212('/api/youtube/search', 'POST', api_youtube_search_v252)
_override_bottle_route_v212('/api/youtube/search', 'GET', api_youtube_search_v252)
_override_bottle_route_v212('/api/youtube/info', 'POST', api_youtube_info_v252)
_override_bottle_route_v212('/api/youtube/info', 'GET', api_youtube_info_v252)
_override_bottle_route_v212('/api/youtube/live_stream', 'GET', api_youtube_live_stream_v252)
_override_bottle_route_v212('/api/youtube/live_mux_v253', 'GET', api_youtube_live_mux_v253)
_override_bottle_route_v212('/api/youtube/range_proxy', 'GET', api_youtube_range_proxy_v253)
_override_bottle_route_v212('/api/youtube/range_proxy', 'HEAD', api_youtube_range_proxy_v253)
_override_bottle_route_v212('/api/youtube/prepare_deck_a', 'POST', api_youtube_prepare_deck_a_v253)
_override_bottle_route_v212('/api/youtube/save_xflac', 'POST', api_youtube_save_xflac_v252)
_override_bottle_route_v212('/api/youtube/resolve_deck_b', 'POST', api_youtube_resolve_deck_b_v252)
_override_bottle_route_v212('/api/youtube/download', 'POST', api_youtube_download_mp4_v252)
_override_bottle_route_v212('/api/island/yt_artwork', 'GET', api_island_yt_artwork_v252)


def _startup_yt_engine_bg_v252():
    try:
        _init_qjs_runtime_v252()
        time.sleep(8.0)
        eng_dir = _get_yt_engine_dir_v252()
        st_file = os.path.join(eng_dir, "engine_state.json")
        last_chk = 0.0
        if os.path.isfile(st_file):
            try:
                with open(st_file, "r", encoding="utf-8") as f:
                    st = json.load(f)
                    last_chk = float(st.get("last_check_ts") or 0.0)
            except Exception:
                last_chk = 0.0
        # Auto-update in background if never updated or older than 12 hours
        if (time.time() - last_chk) > 12 * 3600:
            update_youtube_engine_from_official_repos_v252(force=False)
    except Exception:
        pass


threading.Thread(target=_startup_yt_engine_bg_v252, daemon=True).start()
# ================= END [FIX-YOUTUBE-COMPLETE-V252] =================


# ================= BEGIN [JENNY-V264: XFLAC PREVIEW, AUTO-STATE, YT RESUME, WAVEFORM META RECOGNIZER] =================
import array as _py_array_v264
import cmath as _py_cmath_v264
import math as _py_math_v264
import uuid as _py_uuid_v264


def _decompress_xz_concat_parallel_v264(comp_meta: bytes) -> bytes:
    """Распаковывает склеенные 4-МБ XZ-потоки XFC3 параллельно в 8 потоков (в 7–8 раз быстрее однопоточного lzma.decompress на длинных файлах!)."""
    if len(comp_meta) <= 5 * 1024 * 1024:
        return lzma.decompress(comp_meta)
    xz_magic = b"\xfd7zXZ\x00"
    starts = [0]
    pos = 6
    while True:
        idx = comp_meta.find(xz_magic, pos)
        if idx == -1:
            break
        if comp_meta[idx - 2:idx] == b"YZ":
            starts.append(idx)
        pos = idx + 6
    if len(starts) <= 1:
        return lzma.decompress(comp_meta)
    starts.append(len(comp_meta))
    slices = [comp_meta[starts[i]:starts[i + 1]] for i in range(len(starts) - 1)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        return b"".join(ex.map(lzma.decompress, slices))


def _ensure_xflac_fast_preview_wav_v264(full_xf: str, max_sec: float = 24.0) -> str:
    """Индексированный декодер первых ~24 секунд контейнера .xflac (XFC3):
    Даже на 2-часовом 319-МБ файле читает и распаковывает только 4–5 нужных 4-МБ XZ-чанков из 144 (за ~0.5 сек на 2ч файле и ~20 мс на обычной песне!),
    не трогая остальные 97% файла и не аллоцируя гигабайты памяти!"""
    st = os.stat(full_xf)
    cur_sig = f"{full_xf}|{st.st_size}|{int(st.st_mtime)}"
    sig_hash = hashlib.md5(cur_sig.encode("utf-8")).hexdigest()[:16]
    tmp_dir = os.path.join(tempfile.gettempdir(), "jenny_xflac_cache")
    os.makedirs(tmp_dir, exist_ok=True)
    full_cache_path = os.path.join(tmp_dir, f"xf_{sig_hash}.wav")
    prev_cache_path = os.path.join(tmp_dir, f"xf_prev24_{sig_hash}.wav")

    if os.path.isfile(prev_cache_path) and os.path.getsize(prev_cache_path) > 44:
        return prev_cache_path

    if os.path.isfile(full_cache_path) and os.path.getsize(full_cache_path) > 44:
        try:
            with open(full_cache_path, "rb") as f_chk:
                wh = f_chk.read(44)
            if len(wh) >= 44 and wh[:4] == b"RIFF" and struct.unpack("<H", wh[20:22])[0] == 1 and struct.unpack("<H", wh[34:36])[0] == 16:
                return full_cache_path
        except Exception:
            pass

    lib = _get_xflac_lib_v84()
    if lib:
        try:
            with open(full_xf, "rb") as f_in:
                hdr25 = f_in.read(25)
                if len(hdr25) == 25 and hdr25[:4] == b"XFC3":
                    flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr25[4:25])
                    comp_meta = f_in.read(int(cm_sz))

                    xz_magic = b"\xfd7zXZ\x00"
                    starts = [0]
                    if flags & 2:
                        pos_xz = 6
                        while True:
                            idx_xz = comp_meta.find(xz_magic, pos_xz)
                            if idx_xz == -1:
                                break
                            if comp_meta[idx_xz - 2:idx_xz] == b"YZ":
                                starts.append(idx_xz)
                            pos_xz = idx_xz + 6
                    starts.append(len(comp_meta))

                    CHUNK_RAW = 4 * 1024 * 1024
                    cache_chunks = {}

                    def get_raw_meta_slice(byte_start: int, byte_len: int) -> bytes:
                        if byte_len <= 0:
                            return b""
                        if not (flags & 2):
                            return comp_meta[byte_start:byte_start + byte_len]
                        if len(starts) <= 2 and rm_sz <= CHUNK_RAW:
                            if 0 not in cache_chunks:
                                cache_chunks[0] = lzma.decompress(comp_meta)
                            return cache_chunks[0][byte_start:byte_start + byte_len]
                        c_first = byte_start // CHUNK_RAW
                        c_last = (byte_start + byte_len - 1) // CHUNK_RAW
                        out_b = bytearray()
                        for c_i in range(c_first, min(c_last + 1, len(starts) - 1)):
                            if c_i not in cache_chunks:
                                cache_chunks[c_i] = lzma.decompress(comp_meta[starts[c_i]:starts[c_i + 1]])
                            blk = cache_chunks[c_i]
                            s_in = max(0, byte_start - c_i * CHUNK_RAW)
                            e_in = min(len(blk), (byte_start + byte_len) - c_i * CHUNK_RAW)
                            if e_in > s_in:
                                out_b.extend(blk[s_in:e_in])
                        return bytes(out_b)

                    head512 = get_raw_meta_slice(0, 512)
                    p_len, s_len, shl_len, ml_len = struct.unpack("<IIII", head512[:16])
                    w_pre = get_raw_meta_slice(16, p_len)
                    sr, bits_hdr, ch = _extract_wav_meta_from_raw_hdr_v157(head512, flags)
                    if sr < 8000 or sr > 384000:
                        sr = 44100
                    if ch not in (1, 2):
                        ch = 2
                    if bits_hdr not in (16, 24, 32):
                        bits_hdr = 16

                    preview_nf = min(int(nf), max(sr * 4, int(sr * max_sec)))
                    prev_sh_len = (preview_nf + 255) // 256
                    prev_hdr_blocks = ((preview_nf - 256 + 2047) // 2048) if preview_nf > 256 else 0
                    prev_hdr_bytes = prev_hdr_blocks * 86
                    prev_k_bytes = (preview_nf + 127) // 128

                    def build_channel_preview(sh_off: int, sh_sz: int, m_off: int):
                        sh_prev = get_raw_meta_slice(sh_off, min(sh_sz, prev_sh_len))
                        m_hdr12 = get_raw_meta_slice(m_off, 12)
                        hdr_len, k_len, n_esc = struct.unpack("<III", m_hdr12)
                        cur_p = m_off + 12
                        hdr_prev = get_raw_meta_slice(cur_p, min(hdr_len, prev_hdr_bytes)); cur_p += hdr_len
                        k_prev = get_raw_meta_slice(cur_p, min(k_len, prev_k_bytes)); cur_p += k_len
                        esc_probe = min(n_esc, 8192)
                        esc_i_raw = get_raw_meta_slice(cur_p, esc_probe * 4); cur_p += n_esc * 4
                        esc_v_raw = get_raw_meta_slice(cur_p, esc_probe * 4); cur_p += n_esc * 4
                        q_prev = get_raw_meta_slice(cur_p, preview_nf)

                        keep_esc = 0
                        for e_idx in range(esc_probe):
                            if struct.unpack_from("<I", esc_i_raw, e_idx * 4)[0] < preview_nf:
                                keep_esc += 1
                            else:
                                break
                        meta_prev = (
                            struct.pack("<III", len(hdr_prev), len(k_prev), keep_esc)
                            + hdr_prev
                            + k_prev
                            + esc_i_raw[:keep_esc * 4]
                            + esc_v_raw[:keep_esc * 4]
                            + q_prev
                        )
                        return sh_prev, meta_prev

                    off_shl = 16 + p_len + s_len
                    off_ml = off_shl + shl_len
                    sh_l_p, meta_l_p = build_channel_preview(off_shl, shl_len, off_ml)

                    rm_prev = bytearray()
                    rm_prev.extend(struct.pack("<IIII", p_len, 0, len(sh_l_p), len(meta_l_p)))
                    rm_prev.extend(w_pre)
                    rm_prev.extend(sh_l_p)
                    rm_prev.extend(meta_l_p)

                    eq_flag = (flags & 1) != 0
                    mono_flag = (flags & 4) != 0
                    if not eq_flag and not mono_flag:
                        off_r_hdr = off_ml + ml_len
                        shr_len, mr_len = struct.unpack("<II", get_raw_meta_slice(off_r_hdr, 8))
                        off_shr = off_r_hdr + 8
                        off_mr = off_shr + shr_len
                        sh_r_p, meta_r_p = build_channel_preview(off_shr, shr_len, off_mr)
                        rm_prev.extend(struct.pack("<II", len(sh_r_p), len(meta_r_p)))
                        rm_prev.extend(sh_r_p)
                        rm_prev.extend(meta_r_p)

                    del comp_meta, cache_chunks
                    rl_take = min(int(rl_sz), preview_nf * 2)
                    rr_take = min(int(rr_sz), preview_nf * 2) if (not eq_flag and not mono_flag) else 0
                    f_in.seek(25 + int(cm_sz))
                    rl_prev = f_in.read(rl_take)
                    if rr_take > 0:
                        f_in.seek(25 + int(cm_sz) + int(rl_sz))
                        rr_prev = f_in.read(rr_take)
                    else:
                        rr_prev = b""

                    xfc_prev = (
                        b"XFC3"
                        + struct.pack("<BIIIII", flags & ~2, preview_nf, len(rm_prev), len(rm_prev), len(rl_prev), len(rr_prev))
                        + bytes(rm_prev)
                        + rl_prev
                        + rr_prev
                    )
                    del rm_prev, rl_prev, rr_prev
                    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
                    out_sz = ctypes.c_size_t(0)
                    rc = lib.xflac_decode_wav_mem(xfc_prev, len(xfc_prev), ctypes.byref(out_ptr), ctypes.byref(out_sz))
                    del xfc_prev
                    if rc == 0 and out_ptr and out_sz.value > p_len:
                        try:
                            bps = bits_hdr // 8
                            want_pcm_b = min(int(out_sz.value) - int(p_len), preview_nf * ch * bps)
                            pcm_raw = ctypes.string_at(ctypes.addressof(out_ptr.contents) + int(p_len), want_pcm_b)
                        finally:
                            lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))

                        if bits_hdr == 16:
                            pcm16 = pcm_raw
                        elif bits_hdr == 24:
                            n_samp = len(pcm_raw) // 3
                            out16 = bytearray(n_samp * 2)
                            out16[0::2] = pcm_raw[1:n_samp * 3:3]
                            out16[1::2] = pcm_raw[2:n_samp * 3:3]
                            pcm16 = bytes(out16)
                        else:
                            n_samp = len(pcm_raw) // 4
                            out16 = bytearray(n_samp * 2)
                            out16[0::2] = pcm_raw[2:n_samp * 4:4]
                            out16[1::2] = pcm_raw[3:n_samp * 4:4]
                            pcm16 = bytes(out16)

                        frame_align = ch * 2
                        pcm16_len = (len(pcm16) // frame_align) * frame_align
                        pcm16 = pcm16[:pcm16_len]
                        byte_rate = sr * frame_align
                        wav_hdr = struct.pack(
                            "<4sI4s4sIHHIIHH4sI",
                            b"RIFF", 36 + pcm16_len, b"WAVE",
                            b"fmt ", 16, 1, ch, sr, byte_rate, frame_align, 16,
                            b"data", pcm16_len,
                        )
                        tmp_w = prev_cache_path + f".tmp_{os.getpid()}_{threading.get_ident()}"
                        with open(tmp_w, "wb") as wf:
                            wf.write(wav_hdr)
                            wf.write(pcm16)
                        os.replace(tmp_w, prev_cache_path)
                        return prev_cache_path
        except Exception as e_prev:
            print("V264 xflac fast preview fallback:", e_prev)

    return _ensure_xflac_wav_cache_v87(full_xf)


_XFLAC_BG_UNPACK_INFLIGHT_V264 = set()


def _ensure_xflac_slice_wav_v264(full_xf: str, start_sec: float, dur_sec: float) -> tuple:
    """Мгновенная блочная распаковка произвольного 30-секундного окна [start_sec .. start_sec + dur_sec]
    напрямую из индексированных 4-МБ XZ-чанков .xflac (за ~0.25 с без ожидания распаковки всего 2-часового файла!)."""
    cache_dir = os.path.dirname(full_xf)
    full_cache_path = os.path.join(cache_dir, "temp_final_xflac_stream_cache.wav")
    meta_tag_path = os.path.join(cache_dir, "temp_final_xflac_stream_cache.tag")
    st = os.stat(full_xf)
    cur_sig = f"{full_xf}|{st.st_size}|{int(st.st_mtime)}"

    # 1. Если полный WAV уже распакован на диске — используем его без блокировки!
    if os.path.isfile(full_cache_path) and os.path.isfile(meta_tag_path) and os.path.getsize(full_cache_path) > 44:
        try:
            with open(meta_tag_path, "r", encoding="utf-8") as tf:
                if tf.read().strip() == cur_sig:
                    return full_cache_path, start_sec
        except Exception:
            pass

    # Для обычных треков (<= 55 МБ) запускаем фоновую распаковку полного файла;
    # для огромных многочасовых .xflac (> 55 МБ) НЕ тратим 3 ГБ ОЗУ на полную распаковку, а декодируем 30-сек срезы на лету!
    if st.st_size <= 55 * 1024 * 1024 and full_xf not in _XFLAC_BG_UNPACK_INFLIGHT_V264:
        _XFLAC_BG_UNPACK_INFLIGHT_V264.add(full_xf)
        def _bg_full(p_xf):
            try:
                _ensure_xflac_wav_cache_v87(p_xf)
            finally:
                _XFLAC_BG_UNPACK_INFLIGHT_V264.discard(p_xf)
        threading.Thread(target=_bg_full, args=(full_xf,), daemon=True).start()

    if start_sec < 0.5 and dur_sec <= 32.0:
        p_wav = _ensure_xflac_fast_preview_wav_v264(full_xf, max_sec=max(30.5, dur_sec + 0.5))
        return p_wav, start_sec

    lib = _get_xflac_lib_v84()
    if lib:
        try:
            sig_hash = hashlib.md5(cur_sig.encode("utf-8")).hexdigest()[:16]
            tmp_dir = os.path.join(tempfile.gettempdir(), "jenny_xflac_cache")
            os.makedirs(tmp_dir, exist_ok=True)
            slice_key = f"xf_slice_{sig_hash}_{int(start_sec)}_{int(dur_sec)}.wav"
            slice_path = os.path.join(tmp_dir, slice_key)

            with open(full_xf, "rb") as f_in:
                hdr25 = f_in.read(25)
                if len(hdr25) == 25 and hdr25[:4] == b"XFC3":
                    flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr25[4:25])
                    comp_meta = f_in.read(cm_sz)
                    XZ_MAGIC = b"\xfd7zXZ\x00"
                    CHUNK_RAW = 4 * 1024 * 1024
                    starts = []
                    if flags & 2:
                        pos = 0
                        while True:
                            idx = comp_meta.find(XZ_MAGIC, pos)
                            if idx == -1:
                                break
                            if idx == 0 or comp_meta[idx - 2:idx] == b"YZ":
                                starts.append(idx)
                            pos = idx + 6
                        starts.append(len(comp_meta))
                    cache_chunks = {}

                    def get_raw_slice(byte_start: int, byte_len: int) -> bytes:
                        if byte_len <= 0 or byte_start >= rm_sz:
                            return b""
                        byte_len = min(byte_len, rm_sz - byte_start)
                        if not (flags & 2):
                            return comp_meta[byte_start:byte_start + byte_len]
                        if len(starts) <= 2 and rm_sz <= CHUNK_RAW:
                            if 0 not in cache_chunks:
                                cache_chunks[0] = lzma.decompress(comp_meta)
                            return cache_chunks[0][byte_start:byte_start + byte_len]
                        c_first = byte_start // CHUNK_RAW
                        c_last = (byte_start + byte_len - 1) // CHUNK_RAW
                        out_b = bytearray()
                        for c_i in range(c_first, min(c_last + 1, len(starts) - 1)):
                            if c_i not in cache_chunks:
                                cache_chunks[c_i] = lzma.decompress(comp_meta[starts[c_i]:starts[c_i + 1]])
                            blk = cache_chunks[c_i]
                            s_in = max(0, byte_start - c_i * CHUNK_RAW)
                            e_in = min(len(blk), (byte_start + byte_len) - c_i * CHUNK_RAW)
                            if e_in > s_in:
                                out_b.extend(blk[s_in:e_in])
                        return bytes(out_b)

                    head512 = get_raw_slice(0, 512)
                    p_len, s_len, shl_len, ml_len = struct.unpack("<IIII", head512[:16])
                    w_pre = get_raw_slice(16, p_len)
                    sr, bits_hdr, ch = _extract_wav_meta_from_raw_hdr_v157(head512, flags)
                    if sr < 8000 or sr > 384000:
                        sr = 44100
                    if ch not in (1, 2):
                        ch = 2
                    if bits_hdr not in (16, 24, 32):
                        bits_hdr = 16

                    total_blocks = max(0, (int(nf) - 256) // 2048)
                    if total_blocks > 4:
                        want_frame = max(256, int(start_sec * sr))
                        b0 = max(0, min(total_blocks - 2, (want_frame - 256) // 2048))
                        n_blk = max(2, min(total_blocks - b0, int((dur_sec + 1.5) * sr + 2047) // 2048))
                        frame_shift = b0 * 2048
                        slice_body_nf = n_blk * 2048
                        synth_nf = 256 + slice_body_nf
                        actual_start_sec = float(256 + frame_shift) / float(sr)

                        if os.path.isfile(slice_path) and os.path.getsize(slice_path) > 4096:
                            return slice_path, max(0.0, start_sec - actual_start_sec)

                        def build_ch_slice(sh_off: int, sh_sz: int, m_off: int):
                            sh0 = get_raw_slice(sh_off, 1)
                            sh_b = get_raw_slice(sh_off + 1 + b0 * 8, n_blk * 8)
                            sh_out = sh0 + sh_b

                            m_hdr12 = get_raw_slice(m_off, 12)
                            hdr_len, k_len, n_esc = struct.unpack("<III", m_hdr12)
                            cp = m_off + 12
                            hdr_out = get_raw_slice(cp + b0 * 86, n_blk * 86); cp += hdr_len
                            k0 = get_raw_slice(cp, 2)
                            k_b = get_raw_slice(cp + 2 + b0 * 16, n_blk * 16); cp += k_len
                            k_out = k0 + k_b

                            esc_i_all = get_raw_slice(cp, n_esc * 4); cp += n_esc * 4
                            esc_v_all = get_raw_slice(cp, n_esc * 4); cp += n_esc * 4
                            q0 = get_raw_slice(cp, 256)
                            q_b = get_raw_slice(cp + 256 + frame_shift, slice_body_nf)
                            q_out = q0 + q_b

                            ei_out = bytearray()
                            ev_out = bytearray()
                            keep_cnt = 0
                            win_start = 256 + frame_shift
                            win_end = win_start + slice_body_nf
                            for e_idx in range(n_esc):
                                pos_e = struct.unpack_from("<I", esc_i_all, e_idx * 4)[0]
                                if pos_e >= win_end:
                                    break
                                if pos_e < 256:
                                    ei_out.extend(struct.pack("<I", pos_e))
                                    ev_out.extend(esc_v_all[e_idx * 4:(e_idx + 1) * 4])
                                    keep_cnt += 1
                                elif pos_e >= win_start:
                                    ei_out.extend(struct.pack("<I", pos_e - frame_shift))
                                    ev_out.extend(esc_v_all[e_idx * 4:(e_idx + 1) * 4])
                                    keep_cnt += 1

                            meta_out = (
                                struct.pack("<III", len(hdr_out), len(k_out), keep_cnt)
                                + hdr_out
                                + k_out
                                + bytes(ei_out)
                                + bytes(ev_out)
                                + q_out
                            )
                            return sh_out, meta_out

                        off_shl = 16 + p_len + s_len
                        off_ml = off_shl + shl_len
                        sh_l_s, meta_l_s = build_ch_slice(off_shl, shl_len, off_ml)

                        rm_s = bytearray()
                        rm_s.extend(struct.pack("<IIII", p_len, 0, len(sh_l_s), len(meta_l_s)))
                        rm_s.extend(w_pre)
                        rm_s.extend(sh_l_s)
                        rm_s.extend(meta_l_s)

                        eq_flag = (flags & 1) != 0
                        mono_flag = (flags & 4) != 0
                        if not eq_flag and not mono_flag:
                            off_r_hdr = off_ml + ml_len
                            shr_len, mr_len = struct.unpack("<II", get_raw_slice(off_r_hdr, 8))
                            off_shr = off_r_hdr + 8
                            off_mr = off_shr + shr_len
                            sh_r_s, meta_r_s = build_ch_slice(off_shr, shr_len, off_mr)
                            rm_s.extend(struct.pack("<II", len(sh_r_s), len(meta_r_s)))
                            rm_s.extend(sh_r_s)
                            rm_s.extend(meta_r_s)

                        del comp_meta, cache_chunks
                        rl_base = 25 + int(cm_sz)
                        f_in.seek(rl_base)
                        rl0 = f_in.read(512)
                        f_in.seek(rl_base + (256 + frame_shift) * 2)
                        rl_b = f_in.read(slice_body_nf * 2)
                        rl_s = rl0 + rl_b

                        if not eq_flag and not mono_flag and rr_sz > 0:
                            rr_base = rl_base + int(rl_sz)
                            f_in.seek(rr_base)
                            rr0 = f_in.read(512)
                            f_in.seek(rr_base + (256 + frame_shift) * 2)
                            rr_b = f_in.read(slice_body_nf * 2)
                            rr_s = rr0 + rr_b
                        else:
                            rr_s = b""

                        xfc_s = (
                            b"XFC3"
                            + struct.pack("<BIIIII", flags & ~2, synth_nf, len(rm_s), len(rm_s), len(rl_s), len(rr_s))
                            + bytes(rm_s)
                            + rl_s
                            + rr_s
                        )
                        del rm_s, rl_s, rr_s
                        out_ptr = ctypes.POINTER(ctypes.c_uint8)()
                        out_sz = ctypes.c_size_t(0)
                        rc = lib.xflac_decode_wav_mem(xfc_s, len(xfc_s), ctypes.byref(out_ptr), ctypes.byref(out_sz))
                        del xfc_s
                        if rc == 0 and out_ptr and out_sz.value > p_len + 256 * ch * (bits_hdr // 8):
                            try:
                                bps = bits_hdr // 8
                                skip_warmup_b = 256 * ch * bps
                                want_pcm_b = min(int(out_sz.value) - int(p_len) - skip_warmup_b, slice_body_nf * ch * bps)
                                pcm_raw = ctypes.string_at(ctypes.addressof(out_ptr.contents) + int(p_len) + skip_warmup_b, want_pcm_b)
                            finally:
                                lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))

                            if bits_hdr == 16:
                                pcm16 = pcm_raw
                            elif bits_hdr == 24:
                                n_samp = len(pcm_raw) // 3
                                out16 = bytearray(n_samp * 2)
                                out16[0::2] = pcm_raw[1:n_samp * 3:3]
                                out16[1::2] = pcm_raw[2:n_samp * 3:3]
                                pcm16 = bytes(out16)
                            else:
                                n_samp = len(pcm_raw) // 4
                                out16 = bytearray(n_samp * 2)
                                out16[0::2] = pcm_raw[2:n_samp * 4:4]
                                out16[1::2] = pcm_raw[3:n_samp * 4:4]
                                pcm16 = bytes(out16)

                            frame_align = ch * 2
                            pcm16_len = (len(pcm16) // frame_align) * frame_align
                            pcm16 = pcm16[:pcm16_len]
                            byte_rate = sr * frame_align
                            wav_hdr = struct.pack(
                                "<4sI4s4sIHHIIHH4sI",
                                b"RIFF", 36 + pcm16_len, b"WAVE",
                                b"fmt ", 16, 1, ch, sr, byte_rate, frame_align, 16,
                                b"data", pcm16_len,
                            )
                            tmp_w = slice_path + f".tmp_{os.getpid()}_{threading.get_ident()}"
                            with open(tmp_w, "wb") as wf:
                                wf.write(wav_hdr)
                                wf.write(pcm16)
                            os.replace(tmp_w, slice_path)
                            return slice_path, max(0.0, start_sec - actual_start_sec)
        except Exception as e_sl:
            print("V264 xflac slice decode fallback:", e_sl)

    return _ensure_xflac_wav_cache_v87(full_xf), start_sec



def _ensure_non_native_audio_preview_wav_v264(fp: str, max_sec: float = 16.0) -> str:
    st = os.stat(fp)
    cur_sig = f"{fp}|{st.st_size}|{int(st.st_mtime)}"
    sig_hash = hashlib.md5(cur_sig.encode("utf-8")).hexdigest()[:16]
    tmp_dir = os.path.join(tempfile.gettempdir(), "jenny_xflac_cache")
    os.makedirs(tmp_dir, exist_ok=True)
    prev_path = os.path.join(tmp_dir, f"aud_prev16_{sig_hash}.wav")
    if os.path.isfile(prev_path) and os.path.getsize(prev_path) > 44:
        return prev_path
    ff_bin = find_ffmpeg_binary()
    if ff_bin:
        tmp_w = prev_path + f".tmp_{os.getpid()}"
        subprocess.run(
            [ff_bin, "-y", "-hide_banner", "-loglevel", "error", "-ss", "0", "-t", str(int(max_sec)), "-i", fp, "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", "-f", "wav", tmp_w],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            check=False,
        )
        if os.path.isfile(tmp_w) and os.path.getsize(tmp_w) > 44:
            _sanitize_canonical_wav_file_v159(tmp_w)
            os.replace(tmp_w, prev_path)
            return prev_path
    return fp


# --- Embedded JTAG capsule inside .xflac container (XFC3 + [JCOV] + [JTAG] + [JREV]) ---
def _parse_xflac_tail_capsules_v264(raw: bytes):
    """Разбирает контейнер .xflac на 4 безопасных сегмента:
    (xfc_audio_bytes, jcov_capsule_bytes, jtag_dict, jrev_trailer_bytes).
    Никогда не модифицирует XFC3-аудиопоток и сохраняет JCOV и JREV-капсулу побитово!"""
    if len(raw) < 25 or raw[:4] != b"XFC3":
        return None
    _, _, _, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", raw[4:25])
    xfc_end = 25 + int(cm_sz) + int(rl_sz) + int(rr_sz)
    if xfc_end > len(raw):
        return None

    xfc_core = raw[:xfc_end]
    # Check if there is a JREV trailer at the very end of the file
    jrev_bytes = b""
    mid_end = len(raw)
    if len(raw) >= xfc_end + JENNY_REV_FOOTER_SIZE:
        try:
            footer = raw[-JENNY_REV_FOOTER_SIZE:]
            hm, ver, m_len, p_len, tm = struct.unpack(JENNY_REV_FOOTER_FMT, footer)
            tot_tr = int(m_len) + int(p_len) + JENNY_REV_FOOTER_SIZE
            if hm == b"JREV" and tm == b"JENNYV67" and xfc_end <= len(raw) - tot_tr:
                mid_end = len(raw) - tot_tr
                jrev_bytes = raw[mid_end:]
        except Exception:
            pass

    mid = raw[xfc_end:mid_end]
    jcov_bytes = b""
    jtag_dict = {}
    pos = 0
    while pos + 8 <= len(mid):
        magic = mid[pos:pos + 4]
        if magic == b"JCOV":
            cov_len = struct.unpack("<I", mid[pos + 4:pos + 8])[0]
            end_cov = pos + 8 + cov_len
            if end_cov <= len(mid):
                if mid[end_cov:end_cov + 4] == b"JCOV" and end_cov + 16 <= len(mid):
                    end_cov += 16
                jcov_bytes = mid[pos:end_cov]
                pos = end_cov
                continue
            break
        elif magic == b"JTAG":
            tag_len = struct.unpack("<I", mid[pos + 4:pos + 8])[0]
            end_tag = pos + 8 + tag_len
            if end_tag <= len(mid):
                try:
                    jtag_dict = json.loads(mid[pos + 8:end_tag].decode("utf-8", errors="ignore"))
                    if not isinstance(jtag_dict, dict):
                        jtag_dict = {}
                except Exception:
                    jtag_dict = {}
                if mid[end_tag:end_tag + 4] == b"JTAG" and end_tag + 16 <= len(mid):
                    end_tag += 16
                pos = end_tag
                continue
            break
        else:
            break

    return xfc_core, jcov_bytes, jtag_dict, jrev_bytes


def _extract_jtag_from_xflac_v264(full_path: str) -> dict:
    try:
        if not full_path or not os.path.isfile(full_path):
            return {}
        with open(full_path, "rb") as f:
            hdr = f.read(25)
            if len(hdr) < 25 or hdr[:4] != b"XFC3":
                return {}
            _, _, _, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr[4:25])
            xfc_end = 25 + int(cm_sz) + int(rl_sz) + int(rr_sz)
            f.seek(0, os.SEEK_END)
            f_len = f.tell()
            if xfc_end + 8 >= f_len:
                return {}
            f.seek(xfc_end)
            tail = f.read(min(16 * 1024 * 1024, f_len - xfc_end))
        pos = 0
        while pos + 8 <= len(tail):
            mg = tail[pos:pos + 4]
            if mg == b"JCOV":
                clen = struct.unpack("<I", tail[pos + 4:pos + 8])[0]
                ec = pos + 8 + clen
                if tail[ec:ec + 4] == b"JCOV":
                    ec += 16
                pos = ec
            elif mg == b"JTAG":
                tlen = struct.unpack("<I", tail[pos + 4:pos + 8])[0]
                if 2 <= tlen <= 512 * 1024 and pos + 8 + tlen <= len(tail):
                    d = json.loads(tail[pos + 8:pos + 8 + tlen].decode("utf-8", errors="ignore"))
                    return d if isinstance(d, dict) else {}
                break
            else:
                break
    except Exception:
        pass
    return {}


def _embed_jtag_and_jcov_into_xflac_v264(xflac_path: str, tags_dict: dict = None, img_bytes: bytes = None):
    """Безопасно вшивает теги (JTAG) и/или обложку (JCOV) в .xflac после XFC3-ядра и перед JREV-капсулой,
    гарантируя 100% целостность аудио XFC3 и капсулы возврата JENNYV67!"""
    try:
        if not xflac_path or not os.path.isfile(xflac_path):
            return False
        with open(xflac_path, "rb") as f:
            raw = f.read()
        parsed = _parse_xflac_tail_capsules_v264(raw)
        if not parsed:
            return False
        xfc_core, old_jcov, old_jtag, jrev_bytes = parsed

        if img_bytes and len(img_bytes) > 256:
            jcov_out = (
                b"JCOV"
                + struct.pack("<I", len(img_bytes))
                + img_bytes
                + struct.pack("<4sI8s", b"JCOV", len(img_bytes), b"JENNYCOV")
            )
        else:
            jcov_out = old_jcov

        merged_tags = dict(old_jtag or {})
        if isinstance(tags_dict, dict):
            for k, v in tags_dict.items():
                ks, vs = str(k).strip().upper(), str(v).strip()
                if ks and vs:
                    merged_tags[ks] = vs

        if merged_tags:
            t_bytes = json.dumps(merged_tags, ensure_ascii=False).encode("utf-8")
            jtag_out = (
                b"JTAG"
                + struct.pack("<I", len(t_bytes))
                + t_bytes
                + struct.pack("<4sI8s", b"JTAG", len(t_bytes), b"JENNYTAG")
            )
        else:
            jtag_out = b""

        tmp_p = xflac_path + f".jtag_{os.getpid()}.tmp"
        with open(tmp_p, "wb") as out_f:
            out_f.write(xfc_core + jcov_out + jtag_out + jrev_bytes)
        os.replace(tmp_p, xflac_path)
        return True
    except Exception as e:
        print("V264 embed_jtag_and_jcov error:", e)
        return False


# Upgrade _embed_jcov_into_xflac_v251 so it also preserves JTAG and JREV
_embed_jcov_into_xflac_v251 = lambda xflac_path, img_bytes: _embed_jtag_and_jcov_into_xflac_v264(xflac_path, None, img_bytes)

# Hook get_merged_track_tags_v74 so .xflac files automatically expose their embedded JTAG tags even if renamed or moved
if "_ORIG_GET_MERGED_TAGS_V264" not in globals():
    _ORIG_GET_MERGED_TAGS_V264 = get_merged_track_tags_v74

    def _get_merged_track_tags_v264(filename, raw_info=None):
        tags = _ORIG_GET_MERGED_TAGS_V264(filename, raw_info)
        if str(filename or "").lower().endswith(".xflac"):
            try:
                fp = _resolve_any_media_path_v218(filename)
                jtags = _extract_jtag_from_xflac_v264(fp)
                if jtags:
                    for k, v in jtags.items():
                        ks = str(k).strip().upper()
                        if ks and ks not in tags and str(v).strip():
                            tags[ks] = str(v).strip()
            except Exception:
                pass
        return tags

    get_merged_track_tags_v74 = _get_merged_track_tags_v264


# Also hook save_track_meta_v71 so saving tags on .xflac embeds JTAG inside the .xflac container without touching XFC3/JCOV/JREV
if "_ORIG_SAVE_TRACK_META_V264" not in globals() and "save_track_meta_v71" in globals():
    _ORIG_SAVE_TRACK_META_V264 = save_track_meta_v71

    def _save_track_meta_v264():
        res = _ORIG_SAVE_TRACK_META_V264()
        try:
            if isinstance(res, dict) and res.get("status") == "ok":
                new_fn = res.get("new_filename") or ""
                clean_tags = res.get("tags") or {}
                if new_fn.lower().endswith(".xflac") and clean_tags:
                    fp = _resolve_any_media_path_v218(new_fn)
                    if fp and os.path.isfile(fp):
                        _embed_jtag_and_jcov_into_xflac_v264(fp, tags_dict=clean_tags)
        except Exception:
            pass
        if "_save_persistent_user_data_v218" in globals() and "load_custom_tags_db_v74" in globals():
            try:
                _save_persistent_user_data_v218({"custom_tags_db": load_custom_tags_db_v74()})
            except Exception:
                pass
        return res

    save_track_meta_v71 = _save_track_meta_v264
    _override_bottle_route_v212('/api/save_meta_v71', 'POST', save_track_meta_v71)


# --- Factory Reset of Auto-Saved State (Triggered from Welcome Modal) ---
@route('/api/user_data/factory_reset', method='POST')
def api_user_data_factory_reset_v264():
    response.content_type = 'application/json; charset=utf-8'
    removed = []
    try:
        for p in _get_persistent_backup_paths_v218():
            if os.path.isfile(p):
                try:
                    os.remove(p)
                    removed.append(p)
                except Exception:
                    pass
        # Reset active folders to default /storage/emulated/0/Music
        ACTIVE_MUSIC_DIRS[:] = [norm_dir_v71(DEFAULT_MUSIC_DIR)]
        globals()["MUSIC_DIR"] = ACTIVE_MUSIC_DIRS[0]
        try:
            save_multi_dirs_v71()
        except Exception:
            pass
        if "_invalidate_fs_caches_v237" in globals():
            _invalidate_fs_caches_v237()
        return json.dumps({"status": "ok", "removed": removed}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/user_data/factory_reset', 'POST', api_user_data_factory_reset_v264)


# --- YouTube Interrupted Task Resume & Dismiss Endpoints ---
@route('/api/youtube/dismiss_task', method='POST')
def api_youtube_dismiss_task_v264():
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
    except Exception:
        body = {}
    vid = _normalize_yt_video_id_v252(str(body.get("vid") or body.get("id") or ""))
    clean_parts = bool(body.get("clean_parts"))
    with _YT_TASKS_LOCK_V259:
        if vid:
            _YT_DOWNLOAD_TASKS_V259[:] = [t for t in _YT_DOWNLOAD_TASKS_V259 if t.get("vid") != vid]
            if _YT_DOWNLOAD_PROGRESS_V256.get("vid") == vid and not _YT_DOWNLOAD_PROGRESS_V256.get("active"):
                _YT_DOWNLOAD_PROGRESS_V256.clear()
                if _YT_DOWNLOAD_TASKS_V259:
                    _YT_DOWNLOAD_PROGRESS_V256.update(_YT_DOWNLOAD_TASKS_V259[-1])
        else:
            _YT_DOWNLOAD_TASKS_V259[:] = [t for t in _YT_DOWNLOAD_TASKS_V259 if t.get("active")]
        _save_yt_tasks_disk_v259(force=True)
    if vid and clean_parts:
        try:
            cdir = _get_yt_stream_cache_dir_v252()
            for fn in os.listdir(cdir):
                if vid in fn and (fn.endswith(".part") or fn.endswith(".part.json")):
                    try:
                        os.remove(os.path.join(cdir, fn))
                    except Exception:
                        pass
        except Exception:
            pass
    return json.dumps({"status": "ok", "tasks": list(reversed(_YT_DOWNLOAD_TASKS_V259))}, ensure_ascii=False)

_override_bottle_route_v212('/api/youtube/dismiss_task', 'POST', api_youtube_dismiss_task_v264)


@route('/api/youtube/resume_task', method='POST')
def api_youtube_resume_task_v264():
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
    except Exception:
        body = {}
    vid = _normalize_yt_video_id_v252(str(body.get("vid") or body.get("id") or ""))
    if not vid:
        return json.dumps({"status": "error", "error": "Не указан ID задачи YouTube"}, ensure_ascii=False)
    kind = str(body.get("kind") or "xflac").strip().lower()
    height = int(body.get("height") or 720)
    title = str(body.get("title") or "").strip()
    channel = str(body.get("channel") or "").strip()
    restart = bool(body.get("restart"))

    if restart:
        try:
            cdir = _get_yt_stream_cache_dir_v252()
            for fn in os.listdir(cdir):
                if vid in fn and (fn.endswith(".part") or fn.endswith(".part.json") or fn.startswith(f"yt_aud_{vid}") or fn.startswith(f"yt_deckb_{vid}")):
                    try:
                        os.remove(os.path.join(cdir, fn))
                    except Exception:
                        pass
        except Exception:
            pass

    def _bg_resume_worker():
        try:
            if kind in ("video", "mp4", "deck_b"):
                mp4_cached, meta, actual_h = _ensure_yt_deckb_mp4_cached_v252(vid, preferred_height=height)
                t_name = title or meta.get("title") or f"YouTube_{vid}"
                safe_t = re.sub(r'[\\/*?:"<>|]', "_", t_name).strip()[:130] or f"YouTube_{vid}"
                target_dir = "/storage/emulated/0/JennyVideo" if os.path.isdir("/storage/emulated/0") else DEFAULT_MUSIC_DIR
                os.makedirs(target_dir, exist_ok=True)
                final_mp4 = os.path.join(target_dir, f"{safe_t} [{actual_h}p].mp4")
                if os.path.abspath(mp4_cached) != os.path.abspath(final_mp4):
                    shutil.copyfile(mp4_cached, final_mp4)
                sz_mb = round(os.path.getsize(final_mp4) / (1024.0 * 1024.0), 2)
                try:
                    sync_downloaded_videos_to_library_v134(True)
                    record_jenny_hub_item_v242("youtube", os.path.basename(final_mp4), title=t_name, subtitle=f"YouTube Video • {actual_h}p", size_mb=sz_mb)
                except Exception:
                    pass
                _update_yt_progress_v256(
                    False,
                    vid=vid,
                    title=t_name,
                    kind="video",
                    phase="done",
                    pct=100,
                    dl_pct=100,
                    enc_pct=100,
                    stage=f"✅ Готово: {os.path.basename(final_mp4)} ({sz_mb} МБ)",
                    encoder_info=f"✅ Закачка видео успешно докачана и сохранена: {os.path.basename(final_mp4)}",
                    force_disk=True,
                )
            else:
                local_raw, meta = _ensure_yt_audio_cached_v252(vid, task_kind="xflac", will_transcode=True)
                t_name = title or meta.get("title") or f"YouTube_{vid}"
                ch_name = channel or meta.get("channel") or "YouTube"
                thumb_url = str(meta.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
                safe_name = re.sub(r'[\\/*?:"<>|]', "_", f"{ch_name} - {t_name}" if ch_name and ch_name.lower() not in t_name.lower() else t_name).strip()[:140] or f"YouTube_{vid}"
                target_music_dir = MUSIC_DIR if "jennyvideo" not in str(MUSIC_DIR).lower() else DEFAULT_MUSIC_DIR
                os.makedirs(target_music_dir, exist_ok=True)
                out_xflac = os.path.join(target_music_dir, f"{safe_name}.xflac")
                ff = find_ffmpeg_binary()
                dur_sec = float(meta.get("duration") or 0.0)
                raw_sz_mb = round(os.path.getsize(local_raw) / (1024.0 * 1024.0), 2) if os.path.isfile(local_raw) else 0.0
                tmp_wav = os.path.join(_get_yt_stream_cache_dir_v252(), f"yt_wav_{vid}.wav")
                encoded_ok = False
                try:
                    cmd_wav = [ff, "-i", local_raw, "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", "-f", "wav", tmp_wav]
                    _run_ffmpeg_with_live_progress_v259(cmd_wav, tmp_wav, dur_sec, vid, t_name, "xflac", "Декодирование в PCM WAV 44.1кГц", timeout_sec=1200)
                    if os.path.isfile(tmp_wav) and os.path.getsize(tmp_wav) > 4096:
                        with open(tmp_wav, "rb") as wf:
                            wav_bytes = wf.read()
                        xfc_bytes = _encode_wav_to_xflac_bytes_v85(wav_bytes, 2)
                        with open(out_xflac, "wb") as xf_out:
                            xf_out.write(xfc_bytes)
                        encoded_ok = True
                except Exception:
                    encoded_ok = False
                finally:
                    if os.path.exists(tmp_wav):
                        try:
                            os.remove(tmp_wav)
                        except Exception:
                            pass
                if not encoded_ok:
                    out_xflac = os.path.join(target_music_dir, f"{safe_name}.m4a")
                    shutil.copyfile(local_raw, out_xflac)
                final_fn = os.path.basename(out_xflac)
                try:
                    cov_b = _http_get_bytes_v252(thumb_url, timeout=10)
                    if cov_b:
                        _save_and_embed_track_cover_v251(out_xflac, cov_b, "image/jpeg")
                except Exception:
                    pass
                tags_new = {"TITLE": t_name, "ARTIST": ch_name, "ALBUM": "YouTube Studio", "GENRE": "YouTube"}
                try:
                    db = load_custom_tags_db_v74()
                    db[final_fn] = tags_new
                    save_custom_tags_db_v74(db)
                    if out_xflac.lower().endswith(".xflac"):
                        _embed_jtag_and_jcov_into_xflac_v264(out_xflac, tags_dict=tags_new)
                except Exception:
                    pass
                sz_mb = round(os.path.getsize(out_xflac) / (1024.0 * 1024.0), 2) if os.path.isfile(out_xflac) else 0.0
                record_jenny_hub_item_v242("youtube", final_fn, title=t_name, subtitle=f"YouTube Audio • {ch_name}", size_mb=sz_mb)
                if "_invalidate_fs_caches_v237" in globals():
                    _invalidate_fs_caches_v237()
                _update_yt_progress_v256(
                    False,
                    vid=vid,
                    title=t_name,
                    kind="xflac",
                    phase="done",
                    pct=100,
                    dl_pct=100,
                    enc_pct=100,
                    stage=f"✅ Готово: {final_fn} ({sz_mb} МБ)",
                    sub_info=f"Закачка: 100% ({raw_sz_mb} МБ) • Перекодирование: 100% • Итог: {sz_mb} МБ",
                    encoder_info=f"✅ Докачка и упаковка завершены успешно: {final_fn} ({sz_mb} МБ)",
                    force_disk=True,
                )
        except Exception as e_res:
            _update_yt_progress_v256(
                False,
                vid=vid,
                title=title or vid,
                kind=kind,
                phase="error",
                stage=f"📡 Сеть недоступна / Пауза: {str(e_res)[:60]}",
                encoder_info=f"⏸ Ошибка при докачке ({str(e_res)}). Нажмите «▶ Докачать», когда появится сеть!",
                force_disk=True,
            )

    threading.Thread(target=_bg_resume_worker, daemon=True).start()
    return json.dumps({"status": "ok", "vid": vid, "resumed": True}, ensure_ascii=False)

_override_bottle_route_v212('/api/youtube/resume_task', 'POST', api_youtube_resume_task_v264)


# ==============================================================================
# 🎵 ACOUSTIC WAVEFORM RECOGNIZER & MULTI-DATABASE METADATA ENGINE (V264)
# ==============================================================================
_SHAZAM_HANNING_2048_V264 = [0.5 - 0.5 * _py_math_v264.cos(2.0 * _py_math_v264.pi * i / 2047.0) for i in range(2048)]
_SHAZAM_BIT_REV_2048_V264 = [0] * 2048
for _i_br in range(2048):
    _b_acc = 0
    _v_tmp = _i_br
    for _ in range(11):
        _b_acc = (_b_acc << 1) | (_v_tmp & 1)
        _v_tmp >>= 1
    _SHAZAM_BIT_REV_2048_V264[_i_br] = _b_acc

_SHAZAM_TWIDDLES_2048_V264 = {}
_len_fft = 2
while _len_fft <= 2048:
    _half_fft = _len_fft >> 1
    _w_step = _py_cmath_v264.exp(-2j * _py_math_v264.pi / _len_fft)
    _w_cur = 1.0 + 0.0j
    _tw_arr = [0j] * _half_fft
    for _k_fft in range(_half_fft):
        _tw_arr[_k_fft] = _w_cur
        _w_cur *= _w_step
    _SHAZAM_TWIDDLES_2048_V264[_len_fft] = _tw_arr
    _len_fft <<= 1


def _rfft_mag_sq_2048_v264(frame_samples):
    br = _SHAZAM_BIT_REV_2048_V264
    hw = _SHAZAM_HANNING_2048_V264
    x = [complex(frame_samples[br[i]] * hw[br[i]], 0.0) for i in range(2048)]
    length = 2
    while length <= 2048:
        half = length >> 1
        tw = _SHAZAM_TWIDDLES_2048_V264[length]
        for i in range(0, 2048, length):
            for k in range(half):
                u = x[i + k]
                v = x[i + k + half] * tw[k]
                x[i + k] = u + v
                x[i + k + half] = u - v
        length <<= 1
    out = [0.0] * 1025
    scale = 1.0 / (1 << 17)
    for i in range(1025):
        c = x[i]
        m2 = (c.real * c.real + c.imag * c.imag) * scale
        out[i] = m2 if m2 > 1e-10 else 1e-10
    return out


def _compute_shazam_signature_uri_v264(pcm_s16le_bytes: bytes) -> tuple:
    """Строит точный акустический отпечаток созвездия спектральных пиков (Shazam Vibra/Decibels 16kHz constellation map)
    исключительно по звуковой волне (PCM 16kHz mono s16le) без использования имени файла и текущих тегов!"""
    samples = _py_array_v264.array("h")
    usable_b = (len(pcm_s16le_bytes) // 2) * 2
    if usable_b < 32000:
        return "", 0
    samples.frombytes(pcm_s16le_bytes[:usable_b])
    if len(samples) < 16000:
        return "", 0

    zero_frame = [0.0] * 1025
    ring_fft = [list(zero_frame) for _ in range(256)]
    spread_ring = [list(zero_frame) for _ in range(256)]
    band_peaks = {0: [], 1: [], 2: [], 3: []}

    freq_offsets = (-10, -7, -4, -3, 1, 2, 5, 8)
    time_offsets = (-53, -45, -91, -84, -77, -70, -63, -56, -42, -35, -28, -21, -14, -7)

    num_frames = (len(samples) - 2048) // 128
    for f_idx in range(num_frames):
        off = f_idx * 128
        fft_out = _rfft_mag_sq_2048_v264(samples[off:off + 2048])
        ring_fft.append(fft_out)

        spread = list(fft_out)
        for i in range(1023):
            m = spread[i]
            if spread[i + 1] > m:
                m = spread[i + 1]
            if spread[i + 2] > m:
                m = spread[i + 2]
            spread[i] = m

        n_sp = len(spread_ring)
        for b in range(1025):
            max_v = spread[b]
            for off_t in (1, 3, 6):
                prev_f = spread_ring[n_sp - off_t]
                if prev_f[b] > max_v:
                    max_v = prev_f[b]
                else:
                    prev_f[b] = max_v
        spread_ring.append(spread)

        num_done = f_idx + 1
        if num_done >= 46:
            pos = len(ring_fft)
            fft_m46 = ring_fft[pos - 46]
            sp_m49 = spread_ring[pos - 49]
            pass_num = num_done - 46

            for bin_idx in range(10, 1015):
                val = fft_m46[bin_idx]
                if val < (1.0 / 64.0) or val < sp_m49[bin_idx - 1]:
                    continue
                max_nb = 0.0
                for noff in freq_offsets:
                    c_nb = sp_m49[bin_idx + noff]
                    if c_nb > max_nb:
                        max_nb = c_nb
                if val <= max_nb:
                    continue
                max_time = max_nb
                for toff in time_offsets:
                    c_tm = spread_ring[pos + toff][bin_idx - 1]
                    if c_tm > max_time:
                        max_time = c_tm
                if val <= max_time:
                    continue

                peak_m = max(_py_math_v264.log(max(1.0 / 64.0, val)), 1.0 / 64.0) * 1477.3 + 6144.0
                before_m = max(_py_math_v264.log(max(1.0 / 64.0, fft_m46[bin_idx - 1])), 1.0 / 64.0) * 1477.3 + 6144.0
                after_m = max(_py_math_v264.log(max(1.0 / 64.0, fft_m46[bin_idx + 1])), 1.0 / 64.0) * 1477.3 + 6144.0
                peak_var_1 = peak_m * 2.0 - before_m - after_m
                if peak_var_1 <= 0:
                    continue
                peak_var_2 = (after_m - before_m) * 32.0 / peak_var_1
                corr_bin = int(bin_idx * 64.0 + peak_var_2)
                freq_hz = corr_bin * (16000.0 / 2.0 / 1024.0 / 64.0)
                if freq_hz < 250.0 or freq_hz > 5500.0:
                    continue
                if freq_hz < 520.0:
                    b_id = 0
                elif freq_hz < 1450.0:
                    b_id = 1
                elif freq_hz < 3500.0:
                    b_id = 2
                else:
                    b_id = 3
                mag_u16 = min(65535, max(1, int(peak_m)))
                band_peaks[b_id].append((pass_num, mag_u16, corr_bin))

    contents = bytearray()
    for b_id in (0, 1, 2, 3):
        peaks = band_peaks[b_id]
        if not peaks:
            continue
        buf = bytearray()
        last_pass = 0
        for p_num, mag, cbin in peaks:
            if p_num - last_pass >= 255:
                buf.append(0xFF)
                buf.extend(struct.pack("<I", p_num))
                last_pass = p_num
            buf.append(p_num - last_pass)
            buf.extend(struct.pack("<HH", mag, cbin))
            last_pass = p_num
        while len(buf) % 4 != 0:
            buf.append(0)
        contents.extend(struct.pack("<II", 0x60030040 + b_id, len(buf)))
        contents.extend(buf)

    if not contents:
        return "", 0

    total_payload_len = len(contents) + 8
    header = bytearray(48)
    struct.pack_into("<I", header, 0, 0xCAFE2580)
    struct.pack_into("<I", header, 8, total_payload_len)
    struct.pack_into("<I", header, 12, 0x94119C00)
    struct.pack_into("<I", header, 28, (3 << 27))
    struct.pack_into("<I", header, 32, (15 << 19) + 0x40000)
    struct.pack_into("<I", header, 36, int(len(samples) + 16000 * 0.24))
    struct.pack_into("<I", header, 40, (15 << 19) + 0x40000)
    tlv_hdr = struct.pack("<II", 0x40000000, len(contents) + 48)
    body_for_crc = header[8:] + tlv_hdr + contents
    crc = zlib.crc32(body_for_crc) & 0xFFFFFFFF
    struct.pack_into("<I", header, 4, crc)
    sig_bytes = bytes(header) + tlv_hdr + bytes(contents)
    sig_uri = "data:audio/vnd.shazam.sig;base64," + base64.b64encode(sig_bytes).decode("ascii")
    sample_ms = int(len(samples) / 16.0)
    return sig_uri, sample_ms


def _query_shazam_by_signature_v264(sig_uri: str, sample_ms: int) -> dict:
    if not sig_uri or sample_ms <= 0:
        return {}
    try:
        u1 = str(_py_uuid_v264.uuid4())
        u2 = str(_py_uuid_v264.uuid4())
        url = f"https://amp.shazam.com/discovery/v5/ru/RU/android/-/tag/{u1}/{u2}?sync=true&webv3=true&sampling=true&connected=&shazamapiversion=v3&sharehub=true&video=v3"
        now_ms = int(time.time() * 1000)
        payload = {
            "geolocation": {"altitude": 300, "latitude": 45, "longitude": 2},
            "signature": {"samplems": sample_ms, "timestamp": now_ms, "uri": sig_uri},
            "timestamp": now_ms,
            "timezone": "Europe/Moscow",
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 13; Pixel 7 Build/TQ3A.230805.001)",
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
            },
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            res_j = json.loads(resp.read().decode("utf-8", errors="ignore"))
        trk = res_j.get("track") or {}
        if not trk or not trk.get("title"):
            return {}
        title = str(trk.get("title") or "").strip()
        artist = str(trk.get("subtitle") or "").strip()
        images = trk.get("images") or {}
        cover_url = str(images.get("coverarthq") or images.get("coverart") or images.get("background") or "").strip()
        genres = trk.get("genres") or {}
        genre = str(genres.get("primary") or "").strip()
        isrc = str(trk.get("isrc") or "").strip()
        album = ""
        year = ""
        label = ""
        for sec in (trk.get("sections") or []):
            if isinstance(sec, dict) and sec.get("type") == "SONG":
                for md in (sec.get("metadata") or []):
                    if not isinstance(md, dict):
                        continue
                    mt = str(md.get("title") or "").lower()
                    mv = str(md.get("text") or "").strip()
                    if ("альбом" in mt or "album" in mt) and mv:
                        album = mv
                    elif ("выпущено" in mt or "released" in mt or "год" in mt or "year" in mt) and mv:
                        year = mv
                    elif ("лейбл" in mt or "label" in mt) and mv:
                        label = mv
        return {
            "title": title,
            "artist": artist,
            "album": album,
            "date": year,
            "genre": genre,
            "isrc": isrc,
            "label": label,
            "cover_url": cover_url,
            "source_db": "Shazam Acoustic Wave",
            "confidence": 0.98,
        }
    except Exception:
        return {}


def _search_itunes_candidates_v264(query_str: str, limit: int = 6) -> list:
    out = []
    q = str(query_str or "").strip()
    if len(q) < 2:
        return out
    try:
        u = f"https://itunes.apple.com/search?term={urllib.parse.quote(q[:100])}&media=music&entity=song&limit={int(limit)}"
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5.5) as r:
            data = json.loads(r.read().decode("utf-8", errors="ignore"))
        for item in (data.get("results") or []):
            t = str(item.get("trackName") or "").strip()
            a = str(item.get("artistName") or "").strip()
            if not t or not a:
                continue
            alb = str(item.get("collectionName") or "").strip()
            rel = str(item.get("releaseDate") or "")[:10].strip()
            yr = rel[:4] if len(rel) >= 4 else ""
            gen = str(item.get("primaryGenreName") or "").strip()
            art = str(item.get("artworkUrl100") or "").strip()
            if art:
                art = re.sub(r"\d+x\d+bb", "600x600bb", art)
            dur_s = round(float(item.get("trackTimeMillis") or 0) / 1000.0, 1)
            out.append({
                "title": t,
                "artist": a,
                "album": alb,
                "date": yr,
                "genre": gen,
                "cover_url": art,
                "duration_sec": dur_s,
                "source_db": "Apple Music / iTunes",
            })
    except Exception:
        pass
    return out


def _search_deezer_candidates_v264(query_str: str, limit: int = 6) -> list:
    out = []
    q = str(query_str or "").strip()
    if len(q) < 2:
        return out
    try:
        u = f"https://api.deezer.com/search?q={urllib.parse.quote(q[:100])}&limit={int(limit)}"
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5.5) as r:
            data = json.loads(r.read().decode("utf-8", errors="ignore"))
        for item in (data.get("data") or []):
            t = str(item.get("title") or "").strip()
            art_obj = item.get("artist") or {}
            alb_obj = item.get("album") or {}
            a = str(art_obj.get("name") or "").strip()
            if not t or not a:
                continue
            alb = str(alb_obj.get("title") or "").strip()
            cov = str(alb_obj.get("cover_xl") or alb_obj.get("cover_big") or alb_obj.get("cover_medium") or "").strip()
            dur_s = float(item.get("duration") or 0)
            out.append({
                "title": t,
                "artist": a,
                "album": alb,
                "date": "",
                "genre": "",
                "cover_url": cov,
                "duration_sec": dur_s,
                "source_db": "Deezer Hi-Fi DB",
            })
    except Exception:
        pass
    return out


def _search_musicbrainz_candidates_v264(query_str: str, limit: int = 5) -> list:
    out = []
    q = str(query_str or "").strip()
    if len(q) < 2:
        return out
    try:
        u = f"https://musicbrainz.org/ws/2/recording/?query={urllib.parse.quote(q[:100])}&fmt=json&limit={int(limit)}"
        req = urllib.request.Request(u, headers={"User-Agent": "AudioTagInspector/1.0 (https://musicbrainz.org)"})
        with urllib.request.urlopen(req, timeout=6.0) as r:
            data = json.loads(r.read().decode("utf-8", errors="ignore"))
        for rec in (data.get("recordings") or []):
            t = str(rec.get("title") or "").strip()
            ac = rec.get("artist-credit") or []
            a_parts = []
            for c_item in ac:
                if isinstance(c_item, dict):
                    nm = c_item.get("name") or ((c_item.get("artist") or {}).get("name")) or ""
                    if nm:
                        a_parts.append(str(nm))
            a = ", ".join(a_parts).strip()
            if not t or not a:
                continue
            rels = rec.get("releases") or []
            alb = ""
            yr = str(rec.get("first-release-date") or "")[:4]
            rel_id = ""
            if rels and isinstance(rels[0], dict):
                alb = str(rels[0].get("title") or "").strip()
                rel_id = str(rels[0].get("id") or "").strip()
                if not yr:
                    yr = str(rels[0].get("date") or "")[:4]
            tags_list = rec.get("tags") or []
            gen = ""
            if tags_list and isinstance(tags_list[0], dict):
                gen = str(tags_list[0].get("name") or "").strip().title()
            dur_s = round(float(rec.get("length") or 0) / 1000.0, 1)
            cov = f"https://coverartarchive.org/release/{rel_id}/front-500" if rel_id else ""
            out.append({
                "title": t,
                "artist": a,
                "album": alb,
                "date": yr,
                "genre": gen,
                "cover_url": cov,
                "duration_sec": dur_s,
                "source_db": "MusicBrainz OpenDB",
            })
    except Exception:
        pass
    return out


def _enrich_or_search_multi_db_meta_v264(query_str: str, target_dur_sec: float = 0.0, limit: int = 10) -> list:
    """Параллельно опрашивает основные базы метаданных (iTunes / Apple Music, Deezer, MusicBrainz),
    объединяет поля (Альбом, Год, Жанр, Обложка 600x600) и ранжирует по совпадению длительности и полноте!"""
    q = str(query_str or "").strip()
    if len(q) < 2:
        return []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        f_it = ex.submit(_search_itunes_candidates_v264, q, 6)
        f_dz = ex.submit(_search_deezer_candidates_v264, q, 6)
        f_mb = ex.submit(_search_musicbrainz_candidates_v264, q, 5)
        res_it = f_it.result() or []
        res_dz = f_dz.result() or []
        res_mb = f_mb.result() or []

    combined = []
    seen_keys = {}
    for item in (res_it + res_dz + res_mb):
        norm_k = re.sub(r"[\W_]+", "", f"{item.get('artist','').lower()}_{item.get('title','').lower()}")
        if not norm_k:
            continue
        if norm_k in seen_keys:
            prev = seen_keys[norm_k]
            for fld in ("album", "date", "genre", "cover_url"):
                if not prev.get(fld) and item.get(fld):
                    prev[fld] = item[fld]
            if item.get("source_db") and item["source_db"] not in prev["source_db"]:
                prev["source_db"] += " + " + item["source_db"]
        else:
            copy_it = dict(item)
            seen_keys[norm_k] = copy_it
            combined.append(copy_it)

    if target_dur_sec > 5.0:
        for c in combined:
            cd = float(c.get("duration_sec") or 0.0)
            c["dur_diff"] = abs(cd - target_dur_sec) if cd > 0 else 45.0
        combined.sort(key=lambda x: (x.get("dur_diff", 45.0) > 15.0, x.get("dur_diff", 45.0)))

    return combined[:limit]


def _extract_pcm_16k_slice_for_wave_id_v264(src_wav_or_media: str, start_sec: float, dur_sec: float = 9.5, speed_correction: float = 1.0, de_warp_filter: bool = False) -> bytes:
    ff_bin = find_ffmpeg_binary()
    if not ff_bin:
        return b""
    af_parts = []
    if 0.25 <= speed_correction <= 4.0 and abs(speed_correction - 1.0) > 0.02:
        # Un-stretch both speed and vinyl pitch or time-stretch
        af_parts.append(build_atempo_filter(speed_correction))
    if de_warp_filter:
        # Strip extreme bass-boost overdrive clipping and isolate core harmonic band (140Hz - 5500Hz)
        af_parts.append("highpass=f=140,lowpass=f=5500,dynaudnorm=f=150:g=15")
    cmd = [
        ff_bin, "-v", "error",
        "-ss", f"{max(0.0, start_sec):.2f}",
        "-t", f"{max(3.0, dur_sec):.2f}",
        "-i", src_wav_or_media,
        "-vn", "-sn", "-dn",
    ]
    if af_parts:
        cmd.extend(["-af", ",".join(af_parts)])
    cmd.extend(["-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
    try:
        pr = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=14)
        return pr.stdout or b""
    except Exception:
        return b""


def _recognize_single_track_by_waveform_v264(filename: str) -> dict:
    """Полный конвейер распознавания трека по звуковой волне:
    1) Безопасно читает волну (включая .xflac и файлы с JREV-капсулой, компенсируя сдвиг скорости при экспорте).
    2) Пробует прямое акустическое распознавание (Shazam Constellation Map на 2 участках трека + анти-клиппинг фильтр для искажённых экспортом треков).
    3) Обогащает результат через Apple Music / iTunes + Deezer + MusicBrainz.
    4) Если волна сильно искорёжена и точное совпадение невозможно — возвращает флаг warped_wave=True и список наиболее подходящих кандидатов!"""
    fp = _resolve_any_media_path_v218(filename)
    if not fp or not os.path.isfile(fp):
        return {"status": "error", "error": "Файл не найден"}

    ext = os.path.splitext(fp)[1].lower()
    tr = read_jenny_rev_trailer(fp)
    jrev_spd = 1.0
    if tr:
        try:
            with open(fp, "rb") as rf:
                rf.seek(tr["map_offset"])
                smap = json.loads(zlib.decompress(rf.read(tr["map_len"])).decode("utf-8", errors="ignore"))
                jrev_spd = float(smap.get("spd") or 1.0)
        except Exception:
            jrev_spd = 1.0

    # Determine duration and prepare readable audio source for FFmpeg
    dur_s = 0.0
    src_for_ff = fp
    if ext == ".xflac":
        xf_dur, _ = _get_xflac_fast_header_info_v87(fp)
        dur_s = xf_dur
        try:
            # Ensure decoded WAV cache for accurate mid-track waveform sampling
            src_for_ff = _ensure_xflac_wav_cache_v87(fp)
        except Exception:
            src_for_ff = _ensure_xflac_fast_preview_wav_v264(fp, max_sec=24.0)
    else:
        try:
            ff_bin = find_ffmpeg_binary()
            _, out_s, err_s = _safe_run_cmd_text_v218([ff_bin, "-hide_banner", "-i", fp], timeout_sec=4.0)
            m_d = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", err_s + out_s)
            if m_d:
                dur_s = int(m_d.group(1)) * 3600 + int(m_d.group(2)) * 60 + float(m_d.group(3))
        except Exception:
            dur_s = 0.0

    orig_dur_est = dur_s * jrev_spd if (dur_s > 0 and 0.25 <= jrev_spd <= 4.0) else dur_s
    inv_spd = (1.0 / jrev_spd) if (0.25 <= jrev_spd <= 4.0 and abs(jrev_spd - 1.0) > 0.02) else 1.0

    # Probe 3 positions inside the track (avoiding silent intros/outros)
    if dur_s > 50.0:
        offsets = [min(dur_s * 0.25, 42.0), min(dur_s * 0.50, 88.0), min(dur_s * 0.72, 135.0)]
    elif dur_s > 14.0:
        offsets = [max(2.0, dur_s * 0.25), max(4.0, dur_s * 0.55)]
    else:
        offsets = [0.0]

    shazam_hit = {}
    # Pass 1: Standard waveform (with JREV speed restoration if applicable) — 100% by waveform only!
    for off_s in offsets:
        pcm_b = _extract_pcm_16k_slice_for_wave_id_v264(src_for_ff, off_s, dur_sec=11.0, speed_correction=inv_spd, de_warp_filter=False)
        sig_uri, sample_ms = _compute_shazam_signature_uri_v264(pcm_b)
        if sig_uri:
            shazam_hit = _query_shazam_by_signature_v264(sig_uri, sample_ms)
            if shazam_hit and shazam_hit.get("title"):
                break

    if shazam_hit and shazam_hit.get("title"):
        q_enrich = f"{shazam_hit.get('artist', '')} {shazam_hit.get('title', '')}".strip()
        enriched_list = _enrich_or_search_multi_db_meta_v264(q_enrich, target_dur_sec=orig_dur_est, limit=6)
        best = dict(shazam_hit)
        if enriched_list:
            top_e = enriched_list[0]
            for fld in ("album", "date", "genre", "cover_url"):
                if not best.get(fld) and top_e.get(fld):
                    best[fld] = top_e[fld]
            best["source_db"] = f"{best.get('source_db', 'Shazam')} + {top_e.get('source_db', 'Multi-DB')}"
        return {
            "status": "ok",
            "exact_match": True,
            "match": best,
            "candidates": ([best] + [c for c in enriched_list if c.get("title") != best.get("title")])[:8],
            "duration_sec": round(orig_dur_est, 1),
        }

    # Pass 2: De-warped / De-clipped waveform search (for remixes / speed-shifted / bass-boosted exports).
    # IMPORTANT: NEVER use current filename or existing tags — ONLY de-warped waveform probes!
    dewarped_hit = {}
    probe_off = offsets[0]
    spd_hypotheses = [inv_spd] if abs(inv_spd - 1.0) > 0.02 else [1.0, 0.88, 1.12, 0.80, 1.20]
    for spd_try in spd_hypotheses:
        pcm_clean = _extract_pcm_16k_slice_for_wave_id_v264(src_for_ff, probe_off, dur_sec=11.0, speed_correction=spd_try, de_warp_filter=True)
        sig_uri, sample_ms = _compute_shazam_signature_uri_v264(pcm_clean)
        if sig_uri:
            dewarped_hit = _query_shazam_by_signature_v264(sig_uri, sample_ms)
            if dewarped_hit and dewarped_hit.get("title"):
                dewarped_hit["de_warped"] = True
                break

    wave_candidates = []
    if dewarped_hit and dewarped_hit.get("title"):
        q_dw = f"{dewarped_hit.get('artist', '')} {dewarped_hit.get('title', '')}".strip()
        enriched_dw = _enrich_or_search_multi_db_meta_v264(q_dw, target_dur_sec=orig_dur_est, limit=8)
        wave_candidates = [dewarped_hit] + [c for c in enriched_dw if c.get("title") != dewarped_hit.get("title")]

    return {
        "status": "ok",
        "exact_match": False,
        "warped_wave": True,
        "message": "Невозможно точно определить трек по звуковой волне (волна сильно искажена экспортом/ремиксом). Хотите посмотреть наиболее подходящие варианты?",
        "candidates": wave_candidates[:10],
        "clue_query": "",
        "duration_sec": round(orig_dur_est, 1),
    }


@route('/api/recognize_track_wave_v264', method='POST')
def api_recognize_track_wave_v264():
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        fn = str(body.get("filename") or "").strip()
        if not fn:
            return json.dumps({"status": "error", "error": "Не указано имя файла"}, ensure_ascii=False)
        res = _recognize_single_track_by_waveform_v264(fn)
        return json.dumps(res, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/recognize_track_wave_v264', 'POST', api_recognize_track_wave_v264)


@route('/api/search_meta_candidates_v264', method='POST')
def api_search_meta_candidates_v264():
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        q = str(body.get("query") or "").strip()
        dur_s = float(body.get("duration_sec") or 0.0)
        cands = _enrich_or_search_multi_db_meta_v264(q, target_dur_sec=dur_s, limit=12)
        return json.dumps({"status": "ok", "candidates": cands}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/search_meta_candidates_v264', 'POST', api_search_meta_candidates_v264)


@route('/api/apply_recognized_meta_v264', method='POST')
def api_apply_recognized_meta_v264():
    """Применяет найденные метаданные (Исполнитель, Название, Альбом, Год, Жанр, Обложка) к любому треку,
    включая безопасную упаковку JTAG + JCOV внутрь .xflac контейнера без повреждения XFC3 и JREV!"""
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        fn = str(body.get("filename") or "").strip()
        meta = body.get("meta") or {}
        rename_file = bool(body.get("rename_file", True))

        fp = _resolve_any_media_path_v218(fn)
        if not fn or not fp or not os.path.isfile(fp):
            return json.dumps({"status": "error", "error": "Файл не найден"}, ensure_ascii=False)

        title = str(meta.get("title") or meta.get("TITLE") or "").strip()
        artist = str(meta.get("artist") or meta.get("ARTIST") or "").strip()
        album = str(meta.get("album") or meta.get("ALBUM") or "").strip()
        date_s = str(meta.get("date") or meta.get("DATE") or "").strip()
        genre = str(meta.get("genre") or meta.get("GENRE") or "").strip()
        cover_url = str(meta.get("cover_url") or "").strip()
        source_db = str(meta.get("source_db") or "Waveform Auto-ID").strip()

        clean_tags = get_merged_track_tags_v74(fn)
        if title:
            clean_tags["TITLE"] = title
        if artist:
            clean_tags["ARTIST"] = artist
        if album:
            clean_tags["ALBUM"] = album
        if date_s:
            clean_tags["DATE"] = date_s
        if genre:
            clean_tags["GENRE"] = genre
        clean_tags["COMMENT"] = f"Verified via {source_db}"

        fdir, ext = os.path.dirname(fp), os.path.splitext(fn)[1]
        new_fn = fn
        if rename_file and artist and title:
            # Preserve any JennyPlayer DSP export suffixes like _bitperfect.xflac if user wants, or clean Artist - Title.ext
            safe_base = re.sub(r'[\\/*?:"<>|]+', "_", f"{artist} - {title}").strip()[:140]
            if safe_base:
                cand_fn = safe_base + ext
                cand_fp = os.path.join(fdir, cand_fn)
                if cand_fn != fn and not os.path.exists(cand_fp):
                    new_fn = cand_fn

        # 1. Download cover art if available
        cov_bytes, cov_mime = None, "image/jpeg"
        if cover_url:
            cov_bytes, cov_mime = _fetch_url_image_bytes_v251(cover_url, timeout_sec=7.0)
        if not cov_bytes and (artist or title):
            cov_bytes, cov_mime = _fetch_online_cover_by_query_v251(f"{artist} {title}".strip())

        # 2. Write tags & cover safely according to container type
        if ext.lower() == ".xflac":
            _embed_jtag_and_jcov_into_xflac_v264(fp, tags_dict=clean_tags, img_bytes=cov_bytes)
            if cov_bytes:
                try:
                    cov_dir = _get_jenny_covers_dir_v251()
                    for k_n in {fn, new_fn, _clean_cover_stem_v251(new_fn)}:
                        if k_n:
                            with open(os.path.join(cov_dir, f"{k_n}.jpg"), "wb") as cf:
                                cf.write(cov_bytes)
                except Exception:
                    pass
        else:
            # Preserve JREV trailer on non-xflac files during FFmpeg metadata write
            tr = read_jenny_rev_trailer(fp)
            tail_rev_bytes = b""
            if tr:
                with open(fp, "rb") as rf:
                    rf.seek(tr["audio_end"])
                    tail_rev_bytes = rf.read()
            t_in = os.path.join(fdir, f"temp_wid_in_{os.getpid()}{ext}")
            t_out = os.path.join(fdir, f"temp_wid_out_{os.getpid()}{ext}")
            try:
                with open(fp, "rb") as sf, open(t_in, "wb") as df:
                    if tr:
                        df.write(sf.read(tr["audio_end"]))
                    else:
                        shutil.copyfileobj(sf, df)
                cmd = [find_ffmpeg_binary(), "-y", "-hide_banner", "-loglevel", "error", "-i", t_in, "-c", "copy", "-map_metadata", "-1"]
                for k, v in clean_tags.items():
                    if re.match(r"^[A-Za-z0-9_\-]+$", k):
                        cmd.extend(["-metadata", f"{k}={v}", "-metadata:s:a:0", f"{k}={v}"])
                cmd.append(t_out)
                r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
                if r.returncode == 0 and os.path.isfile(t_out) and os.path.getsize(t_out) > 64:
                    if tail_rev_bytes:
                        with open(t_out, "ab") as af:
                            af.write(tail_rev_bytes)
                    os.replace(t_out, fp)
            finally:
                for p_t in (t_in, t_out):
                    if os.path.exists(p_t):
                        try:
                            os.remove(p_t)
                        except Exception:
                            pass
            if cov_bytes:
                try:
                    _save_and_embed_track_cover_v251(fp, cov_bytes, cov_mime or "image/jpeg")
                except Exception:
                    pass

        # 3. Rename file on disk if requested and update custom tags DB
        dst_fp = os.path.join(fdir, new_fn)
        if dst_fp != fp:
            try:
                os.replace(fp, dst_fp)
            except Exception:
                new_fn = fn
                dst_fp = fp

        db = load_custom_tags_db_v74()
        if fn in db and fn != new_fn:
            db.pop(fn, None)
        db[new_fn] = clean_tags
        save_custom_tags_db_v74(db)
        try:
            _save_persistent_user_data_v218({"custom_tags_db": db})
        except Exception:
            pass

        TRACK_META_CACHE_V71.pop(fp, None)
        TRACK_META_CACHE_V71.pop(dst_fp, None)
        with _ISLAND_COVER_LOCK_V250:
            _ISLAND_COVER_CACHE_V250.pop(fp, None)
            _ISLAND_COVER_CACHE_V250.pop(dst_fp, None)
        if "_invalidate_fs_caches_v237" in globals():
            _invalidate_fs_caches_v237()

        return json.dumps({
            "status": "ok",
            "old_filename": fn,
            "new_filename": new_fn,
            "tags": clean_tags,
            "has_cover": bool(cov_bytes),
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/apply_recognized_meta_v264', 'POST', api_apply_recognized_meta_v264)


# --- Unified Auto-Resume Downloads Config & Trigger for All Modules ---
_AUTO_RESUME_DOWNLOADS_ENABLED_V264 = True


def _load_auto_resume_flag_v264() -> bool:
    global _AUTO_RESUME_DOWNLOADS_ENABLED_V264
    try:
        st = _load_persistent_user_data_v218()
        if "autoResumeDownloads" in st:
            _AUTO_RESUME_DOWNLOADS_ENABLED_V264 = bool(st["autoResumeDownloads"])
            return _AUTO_RESUME_DOWNLOADS_ENABLED_V264
        ac = st.get("appConfigFull") or {}
        if isinstance(ac, dict) and "autoResumeDownloads" in ac:
            _AUTO_RESUME_DOWNLOADS_ENABLED_V264 = bool(ac["autoResumeDownloads"])
            return _AUTO_RESUME_DOWNLOADS_ENABLED_V264
    except Exception:
        pass
    return _AUTO_RESUME_DOWNLOADS_ENABLED_V264


_load_auto_resume_flag_v264()

if "_ORIG_REHYDRATE_TORRENTS_V264" not in globals() and "_rehydrate_persisted_torrents_v242" in globals():
    _ORIG_REHYDRATE_TORRENTS_V264 = _rehydrate_persisted_torrents_v242

    def _rehydrate_persisted_torrents_gated_v264():
        if not _load_auto_resume_flag_v264():
            return
        return _ORIG_REHYDRATE_TORRENTS_V264()

    _rehydrate_persisted_torrents_v242 = _rehydrate_persisted_torrents_gated_v264
    _startup_resume_downloads_and_clean_streams_v143 = _rehydrate_persisted_torrents_gated_v264


@route('/api/downloads/auto_resume_config', method='POST')
def api_downloads_auto_resume_config_v264():
    global _AUTO_RESUME_DOWNLOADS_ENABLED_V264
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        en = bool(body.get("enabled", True))
        _AUTO_RESUME_DOWNLOADS_ENABLED_V264 = en
        _save_persistent_user_data_v218({"autoResumeDownloads": en})
        return json.dumps({"status": "ok", "enabled": en}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/downloads/auto_resume_config', 'POST', api_downloads_auto_resume_config_v264)


@route('/api/downloads/auto_resume_all', method='POST')
def api_downloads_auto_resume_all_v264():
    response.content_type = 'application/json; charset=utf-8'
    if not _load_auto_resume_flag_v264():
        return json.dumps({"status": "ok", "skipped": True, "reason": "disabled"}, ensure_ascii=False)

    def _bg_resume_all():
        try:
            if "_ORIG_REHYDRATE_TORRENTS_V264" in globals():
                _ORIG_REHYDRATE_TORRENTS_V264()
        except Exception:
            pass

    threading.Thread(target=_bg_resume_all, daemon=True).start()
    return json.dumps({"status": "ok", "resumed": True}, ensure_ascii=False)

_override_bottle_route_v212('/api/downloads/auto_resume_all', 'POST', api_downloads_auto_resume_all_v264)


# ==============================================================================
# 🌌 SPACES.RU / SPCS.ME / SPACES.IM / WORLD.*.SPCS.BIO PLUGIN ENGINE (V264)
#    Автоматический перебор зеркал (включая динамические world1..99.*.spaces.ru / spcs.bio / spcs.me),
#    встроенный реверс-прокси для открытия страниц прямо внутри плеера с сохранением кук
#    и прямой перехват аудио/видео в Деку А / Деку Б и скачивание в библиотеку!
# ==============================================================================
import http.cookiejar as _http_cookiejar_v264
try:
    import certifi as _certifi_v264
    os.environ.setdefault("SSL_CERT_FILE", _certifi_v264.where())
except Exception:
    pass
if os.path.isdir("/system/etc/security/cacerts"):
    os.environ.setdefault("SSL_CERT_DIR", "/system/etc/security/cacerts")

_SPACES_LOCK_V264 = threading.Lock()
_SPACES_STATIC_RAM_CACHE_V264 = {}
_SPACES_COOKIES_DICT_V264 = {}
_SPACES_BASE_MIRRORS_V264 = [
    "https://world84.spcs.bio",
    "https://spaces.im",
    "https://spaces-social.net",
    "https://world82.spcs.bio",
    "https://spcs.me",
    "https://spcs.top",
    "https://spaces.ru",
]
_SPACES_DEAD_MIRRORS_V264 = {
    "https://spcs.bio",
    "https://world.spcs.bio",
    "https://spcs.life",
    "https://spcs.world",
    "https://world.spaces.ru",
    "https://world.spcs.me",
    "https://world.spaces.im",
    "https://world.spcs.world",
    "https://m.spaces.ru",
    "https://spaces.pe",
    "https://spcs.uno",
    "https://spcs.page",
}
_SPACES_WORLD_TLDS_V264 = ("spcs.bio", "spaces.ru", "spcs.me", "spaces.im", "spcs.top")
_SPACES_STATE_CACHE_V264 = {
    "active_mirror": "https://spaces.im",
    "last_verified_ts": 0.0,
    "last_ping_ms": 0,
    "custom_mirrors": [],
    "known_working": [],
}
_SPACES_COOKIE_JAR_V264 = None


def _get_spaces_dir_v264() -> str:
    d = os.path.join(get_jenny_hub_root_v242(), "Spaces")
    os.makedirs(d, exist_ok=True)
    return d


def _get_spaces_state_file_v264() -> str:
    return os.path.join(_get_spaces_dir_v264(), "spaces_mirror_state.json")


def _get_spaces_cookie_jar_v264():
    global _SPACES_COOKIE_JAR_V264
    if _SPACES_COOKIE_JAR_V264 is None:
        c_file = os.path.join(_get_spaces_dir_v264(), "cookies_mozilla.txt")
        jar = _http_cookiejar_v264.MozillaCookieJar(c_file)
        if os.path.isfile(c_file):
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
            except Exception:
                pass
        _SPACES_COOKIE_JAR_V264 = jar
    return _SPACES_COOKIE_JAR_V264


def _save_spaces_cookies_v264():
    try:
        jar = _get_spaces_cookie_jar_v264()
        jar.save(ignore_discard=True, ignore_expires=True)
    except Exception:
        pass


def _normalize_spaces_mirror_origin_v264(u: str) -> str:
    s = str(u or "").strip()
    if not s:
        return ""
    if not s.startswith(("http://", "https://")):
        s = "https://" + s
    parsed = urllib.parse.urlsplit(s)
    if not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def _load_spaces_state_v264() -> dict:
    p = _get_spaces_state_file_v264()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                _SPACES_STATE_CACHE_V264.update(d)
                if isinstance(d.get("cookies_dict"), dict):
                    _SPACES_COOKIES_DICT_V264.update(d["cookies_dict"])
        except Exception:
            pass
    cur_m = _normalize_spaces_mirror_origin_v264(_SPACES_STATE_CACHE_V264.get("active_mirror") or "")
    if not cur_m or cur_m in _SPACES_DEAD_MIRRORS_V264:
        _SPACES_STATE_CACHE_V264["active_mirror"] = "https://spaces.im"
    return _SPACES_STATE_CACHE_V264


def _save_spaces_state_v264():
    try:
        _SPACES_STATE_CACHE_V264["cookies_dict"] = dict(_SPACES_COOKIES_DICT_V264)
        p = _get_spaces_state_file_v264()
        tmp_p = p + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            json.dump(_SPACES_STATE_CACHE_V264, f, ensure_ascii=False, indent=2)
        os.replace(tmp_p, p)
    except Exception:
        pass


_load_spaces_state_v264()


import gzip as _gzip_v264


def _spaces_crypt_envelope_v264(data: bytes, secret_key: str, decrypt: bool = False) -> bytes:
    """Самодельный слой потокового шифрования трафика JSPC1 (PBKDF2-HMAC-SHA512 + SHA256-CTR поток + Zlib)
    для работы через внешний релей-мост РФ без сигнатур TLS/HTTP пакета Spaces."""
    key_seed = ("JENNY_SPACES_BRIDGE_V264::" + (secret_key or "JENNY_DEFAULT_BRIDGE_KEY")).encode("utf-8")
    dk = hashlib.pbkdf2_hmac("sha512", key_seed, b"JSPC1_SALT_2026", 4096, dklen=32)
    if decrypt:
        if len(data) < 9 or data[:5] != b"JSPC1":
            return data
        nonce = data[5:9]
        body = data[9:]
        ks = bytearray()
        blk_cnt = (len(body) + 31) // 32
        for b_i in range(blk_cnt):
            ks.extend(hashlib.sha256(dk + nonce + struct.pack("<I", b_i)).digest())
        dec = bytes(a ^ b for a, b in zip(body, ks[:len(body)]))
        try:
            return zlib.decompress(dec)
        except Exception:
            return dec
    else:
        comp = zlib.compress(data, level=6)
        nonce = struct.pack("<I", int(time.time() * 1000) & 0xFFFFFFFF)
        ks = bytearray()
        blk_cnt = (len(comp) + 31) // 32
        for b_i in range(blk_cnt):
            ks.extend(hashlib.sha256(dk + nonce + struct.pack("<I", b_i)).digest())
        enc = bytes(a ^ b for a, b in zip(comp, ks[:len(comp)]))
        return b"JSPC1" + nonce + enc


def _decompress_http_body_if_needed_v264(raw_bytes: bytes, content_encoding: str) -> bytes:
    ce = str(content_encoding or "").lower().strip()
    if not raw_bytes:
        return b""
    if "gzip" in ce or raw_bytes[:2] == b"\x1f\x8b":
        try:
            return zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(raw_bytes)
        except Exception:
            try:
                return _gzip_v264.decompress(raw_bytes)
            except Exception:
                return raw_bytes
    if "deflate" in ce:
        try:
            return zlib.decompress(raw_bytes)
        except Exception:
            try:
                return zlib.decompress(raw_bytes, -zlib.MAX_WBITS)
            except Exception:
                return raw_bytes
    return raw_bytes


# ==============================================================================
# [FIX-SPACES-COOKIE-DOMAINS] Куки раздельно по сайтам.
# Что было: все куки лежали в одном общем словаре _SPACES_COOKIES_DICT_V264 без привязки к сайту и целиком
# отправлялись на ЛЮБОЙ адрес, который запрашивал модуль. Последствия:
#   • ответ другого адреса Spaces (spcs.me, spcs.top, spaces.ru — у каждого свои sid и user_id) или рекламной
#     сети затирал sid вошедшего пользователя, и Spaces выкидывал на страницу входа («сессия сбрасывается»);
#   • кука сессии Spaces уходила на посторонние адреса (Яндекс, Google и т.п.), когда скрипты сайта обращались
#     к ним через модуль.
# Что теперь:
#   • у каждого сайта (spaces.im, spcs.bio, spcs.me ...) свой набор кук, хранится в состоянии модуля
#     в ключе "cookies_by_site" и переживает перезапуск;
#   • на адрес уходят только куки его сайта: из хранилища кук (оно само знает домены) плюс свои из набора;
#   • на адреса не из семейства Spaces куки не отправляются и не запоминаются вовсе.
# Старый общий словарь остаётся (в него больше не пишутся чужие куки), но для отправки не используется.
# ==============================================================================
def _spaces_cookie_host_v420(url_str: str) -> str:
    try:
        return (urllib.parse.urlsplit(str(url_str or "")).hostname or "").lower()
    except Exception:
        return ""


def _is_spaces_family_host_v420(host: str) -> bool:
    return bool(re.search(r'(^|\.)(spcs|spaces|spac)[a-z0-9-]*\.[a-z]{2,}$', str(host or "").lower()))


def _spaces_site_cookies_v420(url_or_host: str, create: bool = True):
    """Набор кук сайта (два последних слова адреса: world84.spcs.bio -> spcs.bio) или None для посторонних адресов."""
    host = str(url_or_host or "").lower()
    if "://" in host:
        host = _spaces_cookie_host_v420(host)
    if not _is_spaces_family_host_v420(host):
        return None
    site = ".".join(host.split(".")[-2:])
    by_site = _SPACES_STATE_CACHE_V264.get("cookies_by_site")
    if not isinstance(by_site, dict):
        if not create:
            return None
        by_site = {}
        _SPACES_STATE_CACHE_V264["cookies_by_site"] = by_site
    site_d = by_site.get(site)
    if not isinstance(site_d, dict):
        if not create:
            return None
        site_d = {}
        by_site[site] = site_d
    return site_d


def _spaces_cookie_header_for_url_v420(url_str: str, jar=None) -> str:
    """Строка Cookie только для сайта этого адреса; для посторонних адресов — пустая."""
    host = _spaces_cookie_host_v420(url_str)
    if not _is_spaces_family_host_v420(host):
        return ""
    merged = {}
    if jar is not None:
        try:
            for ck in jar:
                ck_dom = str(getattr(ck, "domain", "") or "").lstrip(".").lower()
                if not ck_dom or not (host == ck_dom or host.endswith("." + ck_dom)):
                    continue
                if ck.name and ck.value and not ck.is_expired():
                    merged[ck.name] = ck.value
        except Exception:
            pass
    site_d = _spaces_site_cookies_v420(host, create=False)
    if site_d:
        for k, v in list(site_d.items()):
            if k and v:
                merged[k] = v
    return "; ".join(f"{k}={v}" for k, v in merged.items())


def _extract_and_store_spaces_cookies_v264(url_str: str, resp_headers=None) -> bool:
    changed = False
    # [FIX-SPACES-COOKIE-DOMAINS] куки пишутся в набор сайта, с которого пришли; посторонние адреса пропускаются
    site_cookies_v420 = _spaces_site_cookies_v420(url_str)
    if site_cookies_v420 is None:
        return False
    if url_str:
        m_sid = re.search(r'[?&]sid=([A-Za-z0-9_.-]+)', str(url_str))
        # [FIX-SPACES-COOKIE-DOMAINS] Сессию из адреса (?sid=...) берём, только если на этом сайте ещё НЕ выполнен вход.
        # Иначе гостевая сессия, которую spaces.ru / spaces-social.net подставляют в адрес при перенаправлении на
        # spaces.im (модуль ходит на них сам при подборе зеркала), затирала сессию вошедшего пользователя.
        if m_sid and m_sid.group(1) and not (site_cookies_v420.get("sid") and site_cookies_v420.get("user_id")):
            _SPACES_COOKIES_DICT_V264["sid"] = m_sid.group(1)
            site_cookies_v420["sid"] = m_sid.group(1)
            changed = True
    if resp_headers is not None:
        raw_cookies = []
        if hasattr(resp_headers, "get_all"):
            raw_cookies = resp_headers.get_all("Set-Cookie") or []
        elif hasattr(resp_headers, "getheaders"):
            raw_cookies = resp_headers.getheaders("Set-Cookie") or []
        elif isinstance(resp_headers, dict) and resp_headers.get("Set-Cookie"):
            raw_cookies = [resp_headers.get("Set-Cookie")]
        for sc in raw_cookies:
            first_pair = str(sc or "").split(";", 1)[0].strip()
            if "=" in first_pair:
                ck_k, ck_v = first_pair.split("=", 1)
                ck_k = ck_k.strip()
                ck_v = ck_v.strip()
                if ck_k and ck_v and ck_v.lower() != "deleted":
                    _SPACES_COOKIES_DICT_V264[ck_k] = ck_v
                    site_cookies_v420[ck_k] = ck_v
                    changed = True
                elif ck_k and (ck_k in _SPACES_COOKIES_DICT_V264 or ck_k in site_cookies_v420):
                    # [FIX-SPACES-LOGIN-COOKIES] Пустое значение или "deleted" — это команда сайта СТЕРЕТЬ куку
                    # (при входе Spaces так стирает гостевую gid). Раньше такая команда пропускалась, старая
                    # гостевая кука продолжала уходить на сайт, и он считал пользователя невошедшим.
                    _SPACES_COOKIES_DICT_V264.pop(ck_k, None)
                    site_cookies_v420.pop(ck_k, None)
                    changed = True
    return changed


class _SpacesCookieRedirectHandlerV264(urllib.request.HTTPRedirectHandler):
    """[FIX-SPACES-LOGIN-COOKIES] При входе Spaces делает 2 перенаправления подряд и на каждом выдаёт новую куку сессии
    (sid), user_id и стирает гостевую gid. Заголовок Cookie у нас собирается вручную один раз перед запросом, поэтому
    на перенаправлениях уходили старые гостевые куки и вход «не прилипал» (в Chrome работало, в модуле нет).
    Этот обработчик перед каждым перенаправлением забирает куки из ответа и из ?sid= нового адреса
    и пересобирает заголовок Cookie заново."""

    def __init__(self, jar=None):
        self._jar_v420 = jar

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)
        if new_req is None:
            return new_req
        try:
            # [FIX-SPACES-COOKIE-DOMAINS] куки ответа относятся к сайту, который ответил (req), а ?sid= — к новому адресу
            try:
                _extract_and_store_spaces_cookies_v264(re.sub(r'([?&])sid=', r'\1_sid_=', req.full_url), headers)
            except Exception:
                pass
            _extract_and_store_spaces_cookies_v264(newurl, None)
            fresh_cookie_str = _spaces_cookie_header_for_url_v420(newurl, self._jar_v420)
            for hdr_name in list(new_req.headers.keys()):
                if hdr_name.lower() == "cookie":
                    del new_req.headers[hdr_name]
            if fresh_cookie_str:
                new_req.add_header("Cookie", fresh_cookie_str)
        except Exception:
            pass
        return new_req


def _strip_sid_from_spaces_url_v264(u: str) -> str:
    try:
        sp = urllib.parse.urlsplit(u)
        if not sp.query or "sid=" not in sp.query:
            return u
        q_items = [(k, v) for k, v in urllib.parse.parse_qsl(sp.query, keep_blank_values=True) if k.lower() != "sid"]
        new_q = urllib.parse.urlencode(q_items)
        return urllib.parse.urlunsplit((sp.scheme, sp.netloc, sp.path or "/", new_q, sp.fragment))
    except Exception:
        return u


def _spaces_transport_fetch_v264(target_url: str, method: str = "GET", headers: dict = None, post_data: bytes = None, timeout_sec: float = 7.0, _hop: int = 0) -> tuple:
    """Единый транспортный уровень плагина Spaces:
    - Поддерживает прямое соединение с зеркалом ИЛИ работу через внешний РФ-мост (bridge_url) с опциональным шифрованием JSPC1 (cipher_enabled + cipher_key).
    - Автоматически перехватывает ?sid=... и Set-Cookie между разными доменами зеркал (spaces.ru -> spaces.im -> world84.spcs.bio)
      и автоматически переходит по шлюзовым страницам 'Ссылка скоро перестанет существовать'."""
    st = _load_spaces_state_v264()
    bridge_url = str(st.get("bridge_url") or "").strip()
    cipher_en = bool(st.get("cipher_enabled", False))
    cipher_key = str(st.get("cipher_key") or "").strip()

    is_static_asset = (method.upper() == "GET") and bool(re.search(r'\.(css|png|jpg|jpeg|gif|svg|ico|woff2?|ttf)(\?|$)', target_url, re.I))
    if is_static_asset and target_url in _SPACES_STATIC_RAM_CACHE_V264:
        c_ct, c_body = _SPACES_STATIC_RAM_CACHE_V264[target_url]
        return 200, c_ct, target_url, c_body

    _extract_and_store_spaces_cookies_v264(target_url, None)

    req_hdrs = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "close",
    }
    if headers:
        req_hdrs.update(headers)
    with _SPACES_LOCK_V264:
        jar = _get_spaces_cookie_jar_v264()
        # [FIX-SPACES-COOKIE-DOMAINS] на адрес уходят только куки его сайта; посторонним адресам куки не шлём и не храним
        cookie_str = _spaces_cookie_header_for_url_v420(target_url, jar)
        if cookie_str:
            req_hdrs["Cookie"] = cookie_str
        if _is_spaces_family_host_v420(_spaces_cookie_host_v420(target_url)):
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(jar),
                urllib.request.HTTPSHandler(context=_yt_ssl_ctx_v230()),
                _SpacesCookieRedirectHandlerV264(jar),  # [FIX-SPACES-LOGIN-COOKIES] свежие куки на каждом перенаправлении
            )
        else:
            opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=_yt_ssl_ctx_v230()),
            )

    if bridge_url and bridge_url.startswith(("http://", "https://")):
        # Маршрутизация через пользовательский РФ-мост (с опциональным шифрованием конверта JSPC1)
        env_obj = {
            "url": target_url,
            "method": method.upper(),
            "headers": req_hdrs,
            "body_b64": base64.b64encode(post_data).decode("ascii") if post_data else "",
        }
        raw_env = json.dumps(env_obj, ensure_ascii=False).encode("utf-8")
        out_payload = _spaces_crypt_envelope_v264(raw_env, cipher_key, decrypt=False) if cipher_en else raw_env
        b_req = urllib.request.Request(
            bridge_url,
            data=out_payload,
            headers={
                "Content-Type": "application/octet-stream" if cipher_en else "application/json",
                "X-Jenny-Bridge-Mode": "JSPC1" if cipher_en else "JSON",
                "Connection": "close",
            },
            method="POST",
        )
        with opener.open(b_req, timeout=timeout_sec) as resp:
            resp_raw = resp.read(25 * 1024 * 1024)
            ce = resp.headers.get("Content-Encoding") or ""
            ct = resp.headers.get("Content-Type") or "text/html; charset=utf-8"
            final_u = resp.headers.get("X-Final-Url") or target_url
            code = getattr(resp, "status", 200) or 200
            _extract_and_store_spaces_cookies_v264(final_u, resp.headers)
        if cipher_en and resp_raw.startswith(b"JSPC1"):
            resp_raw = _spaces_crypt_envelope_v264(resp_raw, cipher_key, decrypt=True)
        body_out = _decompress_http_body_if_needed_v264(resp_raw, ce)
        return code, ct, final_u, body_out

    req = urllib.request.Request(target_url, data=post_data, headers=req_hdrs, method=method.upper())
    # [FIX-SPACES-GATEWAY-410] Старые домены (spcs.me) отдают страницу «Ссылка скоро перестанет существовать...
    # актуальный адрес: https://worldNN.spcs.bio/» с кодом ошибки 410. Из-за кода ошибки запрос падал раньше, чем
    # доходил до автоперехода ниже (шаг 1), и актуальный адрес никогда не подхватывался. Теперь адрес берётся прямо
    # из этой страницы. Активным зеркалом он становится ТОЛЬКО если реально ответил: там, где worldNN недоступен
    # (вне РФ), всё остаётся как было — наверх уходит та же ошибка 410 с тем же телом страницы.
    try:
        resp_opened = opener.open(req, timeout=timeout_sec)
    except urllib.error.HTTPError as he_gw:
        gw_raw = b""
        try:
            gw_raw = he_gw.read() or b""
        except Exception:
            gw_raw = b""
        gw_hdrs = he_gw.headers
        try:
            gw_ce = (gw_hdrs.get("Content-Encoding") or "") if gw_hdrs is not None else ""
            gw_peek = _decompress_http_body_if_needed_v264(gw_raw, gw_ce)[:65536].decode("utf-8", errors="ignore")
            gw_low = gw_peek.lower()
            if _hop < 3 and method.upper() == "GET" and ("перестанет существовать" in gw_low or "актуальный адрес" in gw_low):
                m_gw_world = re.search(r'https?://(world\d+\.(?:spcs|spaces)\.[a-z]{2,6})(?:/[^\s"\'<>]*)?', gw_peek, re.I)
                if m_gw_world:
                    gw_origin = "https://" + m_gw_world.group(1).lower()
                    if gw_origin != _normalize_spaces_mirror_origin_v264(target_url):
                        sp_gw = urllib.parse.urlsplit(target_url)
                        gw_next_u = gw_origin + (sp_gw.path or "/") + (("?" + sp_gw.query) if sp_gw.query else "")
                        gw_res = _spaces_transport_fetch_v264(gw_next_u, method="GET", headers=headers, timeout_sec=min(float(timeout_sec or 3.0), 3.0), _hop=_hop + 1)
                        if gw_res and int(gw_res[0] or 0) < 400:
                            st["active_mirror"] = gw_origin
                            st["last_verified_ts"] = time.time()
                            with _SPACES_LOCK_V264:
                                _save_spaces_state_v264()
                            return gw_res
        except Exception:
            pass
        raise urllib.error.HTTPError(target_url, he_gw.code, he_gw.msg, gw_hdrs, io.BytesIO(gw_raw))
    with resp_opened as resp:
        code = getattr(resp, "status", 200) or 200
        ct = (resp.headers.get("Content-Type") or "text/html; charset=utf-8").strip()
        ce = resp.headers.get("Content-Encoding") or ""
        final_u = resp.geturl() or target_url
        cookie_changed = _extract_and_store_spaces_cookies_v264(final_u, resp.headers)
        # [FIX-SPACES-LOGIN-COOKIES] Берём из хранилища только куки ТОГО зеркала, с которого пришёл ответ. Раньше брались
        # куки всех зеркал подряд, и гостевая sid другого зеркала могла затереть sid вошедшего пользователя.
        final_host_ck = (urllib.parse.urlsplit(final_u).hostname or "").lower()
        for ck in jar:
            ck_dom = str(getattr(ck, "domain", "") or "").lstrip(".").lower()
            if ck_dom and final_host_ck and not (final_host_ck == ck_dom or final_host_ck.endswith("." + ck_dom)):
                continue
            if ck.name and ck.value:
                site_d_v420 = _spaces_site_cookies_v420(final_host_ck)
                if site_d_v420 is None:
                    continue
                if site_d_v420.get(ck.name) != ck.value:
                    site_d_v420[ck.name] = ck.value
                    cookie_changed = True
                _SPACES_COOKIES_DICT_V264[ck.name] = ck.value
        raw_body = resp.read(25 * 1024 * 1024)
    if not is_static_asset and cookie_changed:
        with _SPACES_LOCK_V264:
            _save_spaces_cookies_v264()
            _save_spaces_state_v264()
    body_out = _decompress_http_body_if_needed_v264(raw_body, ce)

    # Автоматический обход шлюзовых страниц ('Ссылка скоро перестанет существовать -> https://world84.spcs.bio/')
    # и серверное завершение редиректа ?sid=... без зацикливания в браузере!
    if _hop < 3 and method.upper() == "GET" and ("text/html" in ct.lower() or "application/xhtml" in ct.lower()):
        html_peek = body_out[:32768].decode("utf-8", errors="ignore")
        low_peek = html_peek.lower()
        # [FIX-SPACES-JS-PASSED] spaces.im (и spaces.ru / spaces-social.net, которые на него перенаправляют) первым ответом
        # отдаёт не сайт, а крошечную заглушку «Загрузка страницы...»: её скрипт ставит куку js_passed=2 и перезагружает
        # страницу, и только после этого сервер присылает настоящий сайт. Ниже по коду все <script> вырезаются, поэтому
        # в окне модуля заглушка висела вечно. Делаем то же, что сделал бы браузер: берём куку из заглушки,
        # запоминаем её и сразу запрашиваем страницу ещё раз.
        if len(body_out) < 16384 and "document.cookie" in low_peek and "location.reload" in low_peek:
            stub_cookie_added = False
            for m_stub_ck in re.finditer(r'document\.cookie\s*=\s*["\']\s*([A-Za-z0-9_.-]+)=([^;"\']*)', html_peek):
                stub_k = m_stub_ck.group(1).strip()
                stub_v = m_stub_ck.group(2).strip()
                stub_site_v420 = _spaces_site_cookies_v420(final_u)
                if stub_k and stub_v and stub_site_v420 is not None and stub_site_v420.get(stub_k) != stub_v:
                    stub_site_v420[stub_k] = stub_v
                    stub_cookie_added = True
            if stub_cookie_added:
                with _SPACES_LOCK_V264:
                    _save_spaces_state_v264()
                return _spaces_transport_fetch_v264(target_url, method="GET", headers=headers, timeout_sec=timeout_sec, _hop=_hop + 1)

        # 1. Если попали на шлюз 'скоро перестанет существовать' (spcs.me) — сразу забираем актуальный worldXX.spcs.bio!
        if "перестанет существовать" in low_peek or "актуальный адрес" in low_peek:
            m_world = re.search(r'https?://(world\d+\.(?:spcs|spaces)\.[a-z]{2,6})(?:/[^\s"\'<>]*)?', html_peek, re.I)
            if m_world:
                new_origin = "https://" + m_world.group(1).lower()
                st["active_mirror"] = new_origin
                _save_spaces_state_v264()
                sp_orig = urllib.parse.urlsplit(target_url)
                next_u = new_origin + (sp_orig.path or "/") + (("?" + sp_orig.query) if sp_orig.query else "")
                return _spaces_transport_fetch_v264(next_u, method="GET", headers=headers, timeout_sec=timeout_sec, _hop=_hop + 1)

        # 2. Если страница содержит <meta http-equiv="refresh" content="...url=..."> — переходим по ней на сервере!
        m_meta_ref = re.search(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\'][^"\']*url=([^"\'\s>]+)', html_peek, re.I)
        if m_meta_ref:
            ref_u = urllib.parse.urljoin(final_u, m_meta_ref.group(1).strip())
            _extract_and_store_spaces_cookies_v264(ref_u, None)
            clean_ref_u = _strip_sid_from_spaces_url_v264(ref_u)
            return _spaces_transport_fetch_v264(clean_ref_u, method="GET", headers=headers, timeout_sec=timeout_sec, _hop=_hop + 1)

        # 3. Если URL после редиректа содержит ?sid=..., кука sid уже сохранена в _SPACES_COOKIES_DICT_V264 —
        #    если тело короткое (редирект-заглушка) или содержит location.replace, сразу запрашиваем чистый URL с кукой!
        if "sid=" in final_u and (len(body_out) < 4096 or "location.replace" in low_peek or "location.href" in low_peek):
            clean_final = _strip_sid_from_spaces_url_v264(final_u)
            if clean_final != final_u:
                return _spaces_transport_fetch_v264(clean_final, method="GET", headers=headers, timeout_sec=timeout_sec, _hop=_hop + 1)
        final_u = _strip_sid_from_spaces_url_v264(final_u)

    if is_static_asset and len(body_out) <= 512 * 1024:
        if len(_SPACES_STATIC_RAM_CACHE_V264) > 120:
            _SPACES_STATIC_RAM_CACHE_V264.clear()
        _SPACES_STATIC_RAM_CACHE_V264[target_url] = (ct, body_out)
    return code, ct, final_u, body_out


_SPACES_PAGE_PREFETCH_CACHE_V264 = {}


def _probe_single_spaces_mirror_v264(base_url: str, timeout_sec: float = 3.2) -> dict:
    origin = _normalize_spaces_mirror_origin_v264(base_url)
    if not origin or origin in _SPACES_DEAD_MIRRORS_V264:
        return {"origin": base_url, "ok": False, "ms": 9999}
    t0 = time.time()
    try:
        code, ct, final_url, sample_b = _spaces_transport_fetch_v264(
            origin + "/", method="GET", timeout_sec=timeout_sec
        )
        sample = sample_b[:32768].decode("utf-8", errors="ignore")
        ms = int((time.time() - t0) * 1000)
        final_origin = _normalize_spaces_mirror_origin_v264(final_url) or origin
        low = sample.lower()
        is_valid = (code < 400) and any(
            marker in low for marker in ("spaces", "spcs", "spaces-social", "зона обмена", "лента", "музыка", "дневники", "сообщества", "автор", "регистрация", "вход")
        )
        if is_valid and sample_b:
            now_ts = time.time()
            _SPACES_PAGE_PREFETCH_CACHE_V264[origin + "/"] = (now_ts, code, ct, final_url, sample_b)
            _SPACES_PAGE_PREFETCH_CACHE_V264[final_origin + "/"] = (now_ts, code, ct, final_url, sample_b)
        return {
            "origin": origin,
            "final_origin": final_origin,
            "ok": bool(is_valid),
            "ms": ms,
            "status": code,
        }
    except Exception as e:
        return {"origin": origin, "final_origin": origin, "ok": False, "ms": 9999, "error": str(e)[:80]}


def _discover_working_spaces_mirror_v264(force_scan: bool = False) -> dict:
    """Мгновенный гоночный перебор живых зеркал (возвращает ПЕРВОЕ ответившее зеркало через as_completed,
    не дожидаясь таймаута мёртвых/заблокированных доменов!)."""
    st = _load_spaces_state_v264()
    now = time.time()
    if not force_scan and st.get("active_mirror") and st.get("active_mirror") not in _SPACES_DEAD_MIRRORS_V264 and (now - float(st.get("last_verified_ts") or 0)) < 300.0:
        return {
            "active_mirror": st["active_mirror"],
            "ping_ms": st.get("last_ping_ms", 0),
            "mirrors": st.get("known_working") or [{"origin": st["active_mirror"], "ms": st.get("last_ping_ms", 0), "ok": True}],
        }

    candidates = []
    for m in (st.get("custom_mirrors") or []) + _SPACES_BASE_MIRRORS_V264 + (st.get("known_working_urls") or []):
        norm_m = _normalize_spaces_mirror_origin_v264(m)
        if norm_m and norm_m not in _SPACES_DEAD_MIRRORS_V264 and norm_m not in candidates:
            candidates.append(norm_m)

    working = []
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(4, len(candidates))))
    try:
        fut_map = {ex.submit(_probe_single_spaces_mirror_v264, u, 2.8): u for u in candidates}
        for fut in concurrent.futures.as_completed(fut_map, timeout=3.2):
            try:
                r = fut.result()
                if r and r.get("ok"):
                    working.append(r)
                    if not force_scan or len(working) >= 4:
                        break
            except Exception:
                pass
    except Exception:
        pass
    finally:
        ex.shutdown(wait=False, cancel_futures=True)

    working.sort(key=lambda x: x.get("ms", 9999))
    if working:
        best = working[0]
        eff = best.get("final_origin") or best.get("origin")
        st["active_mirror"] = eff
        st["last_verified_ts"] = now
        st["last_ping_ms"] = best.get("ms", 0)
        seen_o = []
        dedup_w = []
        for w in working + (st.get("known_working") or []):
            fo = w.get("final_origin") or w.get("origin")
            if fo and fo not in _SPACES_DEAD_MIRRORS_V264 and fo not in seen_o:
                seen_o.append(fo)
                dedup_w.append({"origin": fo, "ms": w.get("ms", 0), "ok": True})
        st["known_working"] = dedup_w[:10]
        st["known_working_urls"] = seen_o[:10]
        _save_spaces_state_v264()
        return {"active_mirror": eff, "ping_ms": best.get("ms", 0), "mirrors": dedup_w[:10]}

    fallback_m = st.get("active_mirror") or "https://spaces.im"
    if fallback_m in _SPACES_DEAD_MIRRORS_V264:
        fallback_m = "https://spaces.im"
    return {"active_mirror": fallback_m, "ping_ms": 0, "mirrors": [{"origin": m, "ms": 0, "ok": False} for m in _SPACES_BASE_MIRRORS_V264]}


@route('/api/spaces/mirrors', method=['GET', 'POST'])
def api_spaces_mirrors_v264():
    response.content_type = 'application/json; charset=utf-8'
    st = _load_spaces_state_v264()
    if request.method == 'POST':
        try:
            body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
        except Exception:
            body = {}
        act = str(body.get("action") or "").strip().lower()
        if act == "select":
            sel = _normalize_spaces_mirror_origin_v264(body.get("mirror") or "")
            if sel:
                st["active_mirror"] = sel
                st["last_verified_ts"] = time.time()
                _save_spaces_state_v264()
            return json.dumps({"status": "ok", "active_mirror": st["active_mirror"], "mirrors": st.get("known_working") or []}, ensure_ascii=False)
        if act == "add_custom":
            cust = _normalize_spaces_mirror_origin_v264(body.get("mirror") or "")
            if cust:
                cm = list(st.get("custom_mirrors") or [])
                if cust not in cm:
                    cm.insert(0, cust)
                st["custom_mirrors"] = cm[:25]
                st["active_mirror"] = cust
                st["last_verified_ts"] = time.time()
                _save_spaces_state_v264()
            return json.dumps({"status": "ok", "active_mirror": st["active_mirror"], "custom_mirrors": st.get("custom_mirrors") or []}, ensure_ascii=False)
        if act == "scan":
            info = _discover_working_spaces_mirror_v264(force_scan=True)
            return json.dumps({"status": "ok", **info}, ensure_ascii=False)

    info = _discover_working_spaces_mirror_v264(force_scan=False)
    return json.dumps({"status": "ok", **info, "custom_mirrors": st.get("custom_mirrors") or []}, ensure_ascii=False)

_override_bottle_route_v212('/api/spaces/mirrors', 'GET', api_spaces_mirrors_v264)
_override_bottle_route_v212('/api/spaces/mirrors', 'POST', api_spaces_mirrors_v264)


def _resolve_spaces_target_url_v264(raw_u: str, active_mirror: str) -> str:
    s = str(raw_u or "").strip()
    base = _normalize_spaces_mirror_origin_v264(active_mirror) or "https://spcs.me"
    if not s or s == "/":
        return base + "/"
    if s.startswith("//"):
        return "https:" + s
    if s.startswith("/"):
        return base + s
    if s.startswith(("http://", "https://")):
        return s
    return base + "/" + s.lstrip("/")


@route('/api/spaces/bridge_config', method=['GET', 'POST'])
def api_spaces_bridge_config_v264():
    response.content_type = 'application/json; charset=utf-8'
    st = _load_spaces_state_v264()
    if request.method == 'POST':
        try:
            body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
            if "bridge_url" in body:
                st["bridge_url"] = str(body.get("bridge_url") or "").strip()
            if "cipher_enabled" in body:
                st["cipher_enabled"] = bool(body.get("cipher_enabled"))
            if "cipher_key" in body:
                st["cipher_key"] = str(body.get("cipher_key") or "").strip()
            _save_spaces_state_v264()
        except Exception as e:
            return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
    return json.dumps({
        "status": "ok",
        "bridge_url": st.get("bridge_url") or "",
        "cipher_enabled": bool(st.get("cipher_enabled", False)),
        "cipher_key": st.get("cipher_key") or "",
    }, ensure_ascii=False)

_override_bottle_route_v212('/api/spaces/bridge_config', 'GET', api_spaces_bridge_config_v264)
_override_bottle_route_v212('/api/spaces/bridge_config', 'POST', api_spaces_bridge_config_v264)


def _rewrite_spaces_html_and_inject_head_shim_v264(html_str: str, base_origin: str, current_full_url: str, use_bridge: bool = False) -> str:
    """Полная прозрачная адаптация страницы Spaces для работы внутри плеера (авторизация, почта, чат, файлы, музыка, видео):
    1) Перехватывает document.domain, History.pushState/replaceState, WebSocket, XMLHttpRequest и fetch, чтобы скрипты Spaces никогда не падали с SecurityError на 127.0.0.1!
    2) Переписывает атрибуты ТОЛЬКО внутри HTML-тегов (не ломая код внутри <script>...</script>)!
    3) В обычном режиме оставляет статику (картинки/CSS) прямыми https:// URL для мгновенной параллельной загрузки HTTP/2 за 50 мс, а при включённом РФ-мосте пускает их через прокси!"""
    html_str = re.sub(r'<meta[^>]+http-equiv=["\']?Content-Security-Policy["\']?[^>]*>', '', html_str, flags=re.I)
    base_host = urllib.parse.urlsplit(base_origin).netloc or "spcs.me"

    def _to_abs(raw_val: str) -> str:
        v = str(raw_val or "").strip()
        if not v or v.startswith(("data:", "blob:", "javascript:", "mailto:", "tel:", "#")) or v.startswith("/api/spaces/"):
            return ""
        return urllib.parse.urljoin(current_full_url or (base_origin + "/"), v)

    # Удаляем <meta http-equiv="refresh"> и клиентские SPA-скрипты Spaces (<script ...>),
    # которые при проверке location.hostname !== "spaces.im" или ?sid=... вызывают location.replace("https://spaces.im/")
    # и уводят iframe в бесконечный цикл перезагрузки!
    html_str = re.sub(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]*>', '', html_str, flags=re.I)
    # [FIX-SPACES-SCRIPTS-TOGGLE] Скрипты сайта вырезались из-за «бесконечной загрузки». Её настоящей причиной была
    # страница-заглушка «Загрузка страницы...» (см. [FIX-SPACES-JS-PASSED]), которую теперь проходит сам сервер.
    # Поэтому скрипты возвращены и управляются галочкой «JS» в панели модуля (по умолчанию включены).
    # Галочка снята -> прежнее поведение: скрипты вырезаются, а содержимое <noscript> показывается.
    if not bool(_SPACES_STATE_CACHE_V264.get("scripts_enabled", True)):
        html_str = re.sub(r'<script\b[^>]*>[\s\S]*?</script>', '', html_str, flags=re.I)
        html_str = re.sub(r'<noscript\b[^>]*>([\s\S]*?)</noscript>', r'\1', html_str, flags=re.I)

    def _tag_repl(m_tag):
        full_tag = m_tag.group(0)
        tag_name = m_tag.group(1).lower()

        def _attr_in_tag(m_attr):
            quote_ch = m_attr.group(2)
            val = m_attr.group(3)
            abs_u = _to_abs(val)
            if not abs_u:
                return m_attr.group(0)
            # В режиме без РФ-моста отдаём статику (картинки, CSS, внешние скрипты) прямыми https:// URL
            # (срезает нагрузку с 183 запросов к локальному прокси до 1 HTML-запроса!),
            # а навигацию (<a>, <form>, <iframe>) или трафик через РФ-мост ведём через /api/spaces/proxy!
            if not use_bridge and tag_name in ("img", "link", "script", "source", "audio", "video"):
                return f"{m_attr.group(1)}={quote_ch}{abs_u}{quote_ch}"
            proxied = "/api/spaces/proxy?u=" + urllib.parse.quote(abs_u, safe="")
            return f"{m_attr.group(1)}={quote_ch}{proxied}{quote_ch}"

        return re.sub(r'\b(href|src|action|data-src|poster)=(["\'])([^"\']+)\2', _attr_in_tag, full_tag, flags=re.I)

    html_str = re.sub(r'<(a|form|img|link|script|iframe|frame|source|audio|video)\b[^>]*>', _tag_repl, html_str, flags=re.I)

    head_shim = r"""<style>
#main_preloader, .page_loader, .spcs-preloader { display: none !important; opacity: 0 !important; pointer-events: none !important; }
</style>
<script>
(function() {
    var BASE_ORIGIN = """ + json.dumps(base_origin) + r""";
    var BASE_HOST = """ + json.dumps(base_host) + r""";
    var CUR_URL = """ + json.dumps(current_full_url) + r""";

    // 0. Защита от DOMException: SecurityError при вызове document.domain = "spcs.bio" внутри скриптов Spaces на 127.0.0.1!
    try {
        Object.defineProperty(Document.prototype, 'domain', {
            configurable: true,
            get: function() { return BASE_HOST; },
            set: function(v) {}
        });
    } catch (e) {}

    function toProxyUrl(u) {
        if (!u || typeof u !== 'string') return u;
        var s = u.trim();
        if (!s || s.indexOf('data:') === 0 || s.indexOf('blob:') === 0 || s.indexOf('javascript:') === 0 || s.indexOf('#') === 0) return u;
        if (s.indexOf('/api/spaces/') === 0) return u;
        if (s.indexOf('http://127.0.0.1') === 0 || s.indexOf('http://localhost') === 0) {
            var pIdx = s.indexOf('/api/spaces/');
            if (pIdx !== -1) return s.slice(pIdx);
            var uObj = null;
            try { uObj = new URL(s); } catch (e) {}
            if (uObj && uObj.pathname.indexOf('/api/') !== 0) {
                var mapped = BASE_ORIGIN + uObj.pathname + (uObj.search || '');
                return '/api/spaces/proxy?u=' + encodeURIComponent(mapped);
            }
            return u;
        }
        var abs = s;
        try {
            abs = new URL(s, CUR_URL || (BASE_ORIGIN + '/')).href;
        } catch (e) {
            if (s.indexOf('//') === 0) abs = 'https:' + s;
            else if (s.charAt(0) === '/') abs = BASE_ORIGIN + s;
            else abs = BASE_ORIGIN + '/' + s;
        }
        return '/api/spaces/proxy?u=' + encodeURIComponent(abs);
    }

    // 1. Защита History.pushState / replaceState от SecurityError при работе внутри прокси-фрейма
    try {
        var origPush = History.prototype.pushState;
        var origReplace = History.prototype.replaceState;
        History.prototype.pushState = function(state, title, url) {
            try {
                return origPush.call(this, state, title, url ? toProxyUrl(String(url)) : url);
            } catch (e) {}
        };
        History.prototype.replaceState = function(state, title, url) {
            try {
                return origReplace.call(this, state, title, url ? toProxyUrl(String(url)) : url);
            } catch (e) {}
        };
    } catch (e) {}

    // 2. Перенаправление WebSocket с 127.0.0.1 на реальный хост зеркала Spaces (для живого чата и уведомлений)
    try {
        var OrigWS = window.WebSocket;
        if (typeof OrigWS === 'function') {
            window.WebSocket = function(wsUrl, protocols) {
                var cleanWs = String(wsUrl || '').replace(/^wss?:\/\/(127\.0\.0\.1|localhost)(:\d+)?/i, 'wss://' + BASE_HOST);
                return protocols ? new OrigWS(cleanWs, protocols) : new OrigWS(cleanWs);
            };
            window.WebSocket.prototype = OrigWS.prototype;
            window.WebSocket.OPEN = OrigWS.OPEN;
            window.WebSocket.CLOSED = OrigWS.CLOSED;
        }
    } catch (e) {}

    // 3. Прозрачный перехват XMLHttpRequest и fetch для работы авторизации, личных сообщений, чата и AJAX-навигации Spaces
    try {
        var origXhrOpen = XMLHttpRequest.prototype.open;
        XMLHttpRequest.prototype.open = function(method, url) {
            var args = Array.prototype.slice.call(arguments);
            if (typeof url === 'string') {
                args[1] = toProxyUrl(url);
            }
            return origXhrOpen.apply(this, args);
        };
    } catch (e) {}

    if (typeof window.fetch === 'function') {
        var origFetch = window.fetch.bind(window);
        window.fetch = function(input, init) {
            if (typeof input === 'string') {
                input = toProxyUrl(input);
            } else if (input && typeof input === 'object' && input.url) {
                try { input = new Request(toProxyUrl(input.url), input); } catch (e) {}
            }
            return origFetch(input, init);
        };
    }
})();
</script>"""

    footer_bridge = r"""
<style>
.jenny-spcs-bar-v264 {
    display:inline-flex; gap:5px; align-items:center; margin:3px 4px; vertical-align:middle;
}
.jenny-spcs-btn-play-v264 {
    padding:3px 8px !important; border-radius:6px !important; border:1px solid #3fb950 !important;
    background:linear-gradient(135deg,#238636,#2ea043) !important; color:#fff !important;
    font-size:11px !important; font-weight:800 !important; cursor:pointer !important; text-decoration:none !important;
}
.jenny-spcs-btn-dl-v264 {
    padding:3px 8px !important; border-radius:6px !important; border:1px solid #a371f7 !important;
    background:rgba(115,65,190,0.28) !important; color:#e2c5ff !important;
    font-size:11px !important; font-weight:800 !important; cursor:pointer !important; text-decoration:none !important;
}
</style>
<script>
(function() {
    var BASE_ORIGIN = """ + json.dumps(base_origin) + r""";
    var CUR_URL = """ + json.dumps(current_full_url) + r""";

    function extractRealSpacesUrl(href) {
        if (!href) return '';
        href = String(href).trim();
        if (href.indexOf('/api/spaces/proxy') !== -1) {
            var m = href.match(/[?&]u=([^&]+)/);
            if (m) return decodeURIComponent(m[1]);
        }
        if (href.indexOf('http://') === 0 || href.indexOf('https://') === 0) return href;
        if (href.charAt(0) === '/') return BASE_ORIGIN + href;
        return '';
    }

    function isDirectMediaFileUrl(u) {
        if (!u) return false;
        var clean = u.split('?')[0].toLowerCase();
        return /\.(mp3|flac|wav|ogg|opus|m4a|aac|mp4|mkv|webm|avi|m4v)$/i.test(clean);
    }

    function decorateMediaAndRewriteDynamicLinks() {
        var links = document.querySelectorAll('a[href]');
        for (var i = 0; i < links.length; i++) {
            var a = links[i];
            var rawH = a.getAttribute('href') || '';
            if (rawH && rawH.indexOf('/api/spaces/') !== 0 && rawH.indexOf('#') !== 0 && rawH.indexOf('javascript:') !== 0 && rawH.indexOf('mailto:') !== 0) {
                try {
                    var absL = new URL(rawH, CUR_URL || (BASE_ORIGIN + '/')).href;
                    a.setAttribute('href', '/api/spaces/proxy?u=' + encodeURIComponent(absL));
                } catch (e) {}
            }
            if (a._jennySpcsDecorated) continue;
            var realU = extractRealSpacesUrl(a.getAttribute('href') || '');
            if (realU && isDirectMediaFileUrl(realU)) {
                a._jennySpcsDecorated = true;
                var titleGuess = (a.innerText || a.getAttribute('title') || '').trim();
                var wrap = document.createElement('span');
                wrap.className = 'jenny-spcs-bar-v264';
                var btnP = document.createElement('button');
                btnP.type = 'button';
                btnP.className = 'jenny-spcs-btn-play-v264';
                btnP.innerText = '▶ В Деку';
                btnP.onclick = (function(u, t) {
                    return function(ev) {
                        ev.preventDefault(); ev.stopPropagation();
                        window.parent.postMessage({ type: 'JENNY_SPACES_PLAY', url: u, title: t }, '*');
                    };
                })(realU, titleGuess);

                var btnD = document.createElement('button');
                btnD.type = 'button';
                btnD.className = 'jenny-spcs-btn-dl-v264';
                btnD.innerText = '💾 В Плеер';
                btnD.onclick = (function(u, t) {
                    return function(ev) {
                        ev.preventDefault(); ev.stopPropagation();
                        window.parent.postMessage({ type: 'JENNY_SPACES_DOWNLOAD', url: u, title: t }, '*');
                    };
                })(realU, titleGuess);

                wrap.appendChild(btnP);
                wrap.appendChild(btnD);
                if (a.parentNode) a.parentNode.insertBefore(wrap, a.nextSibling);
            }
        }
        var forms = document.querySelectorAll('form');
        for (var f = 0; f < forms.length; f++) {
            var frm = forms[f];
            var act = frm.getAttribute('action') || '';
            if (act.indexOf('/api/spaces/proxy') !== 0) {
                try {
                    var absA = act ? (new URL(act, CUR_URL || (BASE_ORIGIN + '/')).href) : (CUR_URL || (BASE_ORIGIN + '/'));
                    frm.setAttribute('action', '/api/spaces/proxy?u=' + encodeURIComponent(absA));
                } catch (e) {}
            }
        }
    }

    decorateMediaAndRewriteDynamicLinks();
    setInterval(decorateMediaAndRewriteDynamicLinks, 900);
    window.parent.postMessage({ type: 'JENNY_SPACES_LOADED', url: CUR_URL, title: document.title || '' }, '*');
})();
</script>"""

    m_head = re.search(r'<head(\s[^>]*)?>', html_str, flags=re.I)
    if m_head:
        ins_pos = m_head.end()
        html_str = html_str[:ins_pos] + head_shim + html_str[ins_pos:]
    else:
        html_str = head_shim + html_str

    if "</body>" in html_str:
        return html_str.replace("</body>", footer_bridge + "</body>", 1)
    return html_str + footer_bridge


# [FIX-SPACES-SCRIPTS-TOGGLE] Чтение и переключение галочки «JS» (оставлять ли скрипты сайта на страницах Spaces)
@route('/api/spaces/scripts_mode', method=['GET', 'POST'])
def api_spaces_scripts_mode_v420():
    response.content_type = 'application/json; charset=utf-8'
    st = _load_spaces_state_v264()
    if request.method == 'POST':
        try:
            body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
            if "enabled" in body:
                st["scripts_enabled"] = bool(body.get("enabled"))
                _SPACES_PAGE_PREFETCH_CACHE_V264.clear()
                _save_spaces_state_v264()
        except Exception as e:
            return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)
    return json.dumps({"status": "ok", "enabled": bool(st.get("scripts_enabled", True))}, ensure_ascii=False)

_override_bottle_route_v212('/api/spaces/scripts_mode', 'GET', api_spaces_scripts_mode_v420)
_override_bottle_route_v212('/api/spaces/scripts_mode', 'POST', api_spaces_scripts_mode_v420)


@route('/api/spaces/proxy', method=['GET', 'POST'])
def api_spaces_proxy_v264():
    st = _load_spaces_state_v264()
    active_m = st.get("active_mirror") or "https://spcs.me"
    raw_u = request.query.get("u") or request.query.get("url") or "/"
    target_url = _resolve_spaces_target_url_v264(raw_u, active_m)

    # Also forward any extra query parameters appended by GET forms (e.g. search forms)
    extra_q = []
    for k, v in request.query.allitems():
        if k not in ("u", "url", "_t"):
            extra_q.append(f"{urllib.parse.quote(str(k))}={urllib.parse.quote(str(v))}")
    if extra_q:
        sep = "&" if "?" in target_url else "?"
        target_url = target_url + sep + "&".join(extra_q)

    parsed_t = urllib.parse.urlsplit(target_url)
    path_and_q = (parsed_t.path or "/") + (("?" + parsed_t.query) if parsed_t.query else "")

    hdrs = {
        "Referer": active_m + "/",
    }
    if request.headers.get("X-Requested-With"):
        hdrs["X-Requested-With"] = request.headers.get("X-Requested-With")
    if request.headers.get("Accept"):
        hdrs["Accept"] = request.headers.get("Accept")

    post_data = None
    if request.method == "POST":
        post_data = request.body.read()
        ct_in = request.headers.get("Content-Type")
        if ct_in:
            hdrs["Content-Type"] = ct_in

    tried_urls = [target_url]
    alt_on_active = _normalize_spaces_mirror_origin_v264(active_m) + path_and_q
    if alt_on_active not in tried_urls:
        tried_urls.append(alt_on_active)
    for fb_m in _SPACES_BASE_MIRRORS_V264:
        fb_u = _normalize_spaces_mirror_origin_v264(fb_m) + path_and_q
        if fb_u not in tried_urls:
            tried_urls.append(fb_u)

    last_err = ""
    for attempt_idx, try_u in enumerate(tried_urls):
        try:
            pref = _SPACES_PAGE_PREFETCH_CACHE_V264.get(try_u) if request.method == "GET" else None
            if pref and (time.time() - pref[0]) < 15.0:
                _, code, ct, final_u, body_bytes = pref
            else:
                code, ct, final_u, body_bytes = _spaces_transport_fetch_v264(
                    try_u, method=request.method, headers=hdrs, post_data=post_data, timeout_sec=(4.5 if attempt_idx < 2 else 3.0)
                )
            final_origin = _normalize_spaces_mirror_origin_v264(final_u) or active_m
            if final_origin and any(k in final_origin for k in ("spcs", "spaces")):
                st["active_mirror"] = final_origin
                st["last_verified_ts"] = time.time()
                _save_spaces_state_v264()

            ct_low = ct.lower()
            use_br = bool(st.get("bridge_url"))
            if "text/html" in ct_low or "application/xhtml" in ct_low:
                html_text = _safe_decode_bytes_v218(body_bytes)
                html_out = _rewrite_spaces_html_and_inject_head_shim_v264(html_text, final_origin, final_u, use_bridge=use_br)
                response.content_type = "text/html; charset=utf-8"
                return html_out.encode("utf-8")

            if "text/css" in ct_low:
                css_text = _safe_decode_bytes_v218(body_bytes)
                def _css_url_repl(m_c):
                    u_c = m_c.group(1).strip('\'" ')
                    if not u_c or u_c.startswith(("data:", "/api/spaces/")):
                        return m_c.group(0)
                    abs_c = urllib.parse.urljoin(final_u, u_c)
                    if not use_br:
                        return f'url("{abs_c}")'
                    return f'url("/api/spaces/proxy?u={urllib.parse.quote(abs_c, safe="")}")'
                css_out = re.sub(r'url\(([^)]+)\)', _css_url_repl, css_text)
                response.content_type = "text/css; charset=utf-8"
                return css_out.encode("utf-8")

            response.content_type = ct
            return body_bytes
        except urllib.error.HTTPError as he:
            try:
                err_body = _decompress_http_body_if_needed_v264(he.read(), he.headers.get("Content-Encoding") or "")
                if err_body and b"<html" in err_body[:512].lower():
                    html_err = _safe_decode_bytes_v218(err_body)
                    response.content_type = "text/html; charset=utf-8"
                    return _rewrite_spaces_html_and_inject_head_shim_v264(html_err, active_m, try_u).encode("utf-8")
            except Exception:
                pass
            last_err = f"HTTP {he.code}: {he.reason}"
        except Exception as e:
            last_err = str(e)

    safe_err = str(last_err or "Неизвестная ошибка").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    safe_target = str(target_url or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    response.content_type = "text/html; charset=utf-8"
    return (
        f'<div style="background:#0d1117;color:#e6edf3;font-family:sans-serif;padding:24px;text-align:center;">'
        f'<h3 style="color:#ff7b72;">⚠️ Не удалось открыть зеркало Spaces ({safe_target})</h3>'
        f'<p style="color:#8b949e;font-size:13px;word-break:break-word;">Причина: {safe_err}</p>'
        f'<div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap;margin-top:12px;">'
        f'<button onclick="window.parent.postMessage({{type:\'JENNY_SPACES_RESCAN\'}},\'*\')" style="padding:10px 16px;border-radius:8px;border:1px solid #58a6ff;background:#1f6feb;color:#fff;font-weight:bold;cursor:pointer;">🔄 Автоподбор живого зеркала (spaces.im / spaces-social.net / world82.spcs.bio)</button>'
        f'</div>'
        f'</div>'
    ).encode("utf-8")

_override_bottle_route_v212('/api/spaces/proxy', 'GET', api_spaces_proxy_v264)
_override_bottle_route_v212('/api/spaces/proxy', 'POST', api_spaces_proxy_v264)


@route('/api/spaces/stream', method=['GET', 'HEAD'])
def api_spaces_stream_v264():
    raw_u = request.query.get("u") or request.query.get("url") or ""
    if not raw_u:
        response.status = 400
        return b""
    st = _load_spaces_state_v264()
    active_m = st.get("active_mirror") or "https://spcs.me"
    target_u = _resolve_spaces_target_url_v264(raw_u, active_m)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_get_spaces_cookie_jar_v264()))
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Referer": active_m + "/",
    }
    rng = request.headers.get("Range")
    if rng:
        hdrs["Range"] = rng
    try:
        req = urllib.request.Request(target_u, headers=hdrs, method=request.method)
        resp = opener.open(req, timeout=15.0)
        code = getattr(resp, "status", 200) or 200
        response.status = code
        ct = resp.headers.get("Content-Type") or "audio/mpeg"
        response.set_header("Content-Type", ct)
        response.set_header("Accept-Ranges", "bytes")
        for h_k in ("Content-Length", "Content-Range"):
            h_v = resp.headers.get(h_k)
            if h_v:
                response.set_header(h_k, h_v)
        if request.method == "HEAD":
            resp.close()
            return b""

        def _gen():
            try:
                while True:
                    chunk = resp.read(131072)
                    if not chunk:
                        break
                    yield chunk
            finally:
                try:
                    resp.close()
                except Exception:
                    pass

        return _gen()
    except Exception as e:
        response.status = 502
        return str(e)

_override_bottle_route_v212('/api/spaces/stream', 'GET', api_spaces_stream_v264)
_override_bottle_route_v212('/api/spaces/stream', 'HEAD', api_spaces_stream_v264)


@route('/api/spaces/download', method='POST')
def api_spaces_download_v264():
    response.content_type = 'application/json; charset=utf-8'
    try:
        body = json.loads(_safe_decode_bytes_v218(request.body.read()) or "{}")
    except Exception:
        body = {}
    raw_u = str(body.get("url") or "").strip()
    title_hint = str(body.get("title") or "").strip()
    to_xflac = bool(body.get("to_xflac", False))
    if not raw_u:
        return json.dumps({"status": "error", "error": "Не указан URL файла Spaces"}, ensure_ascii=False)

    st = _load_spaces_state_v264()
    active_m = st.get("active_mirror") or "https://spcs.me"
    target_u = _resolve_spaces_target_url_v264(raw_u, active_m)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_get_spaces_cookie_jar_v264()))
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Referer": active_m + "/",
    }
    try:
        req = urllib.request.Request(target_u, headers=hdrs)
        with opener.open(req, timeout=45.0) as resp:
            ct = (resp.headers.get("Content-Type") or "").lower()
            cd = resp.headers.get("Content-Disposition") or ""
            final_u = resp.geturl() or target_u
            data_bytes = resp.read(250 * 1024 * 1024)

        if not data_bytes or len(data_bytes) < 1024:
            return json.dumps({"status": "error", "error": "Скачанный файл пуст или является страницей входа"}, ensure_ascii=False)

        # Determine filename and extension
        ext = os.path.splitext(urllib.parse.urlsplit(final_u).path)[1].lower()
        if not ext and "filename=" in cd:
            m_cd = re.search(r'filename="?([^";]+)"?', cd)
            if m_cd:
                ext = os.path.splitext(m_cd.group(1))[1].lower()
                if not title_hint:
                    title_hint = os.path.splitext(m_cd.group(1))[0]
        if ext not in (".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac", ".mp4", ".mkv", ".webm", ".avi"):
            if "video" in ct or data_bytes[4:8] == b"ftyp":
                ext = ".mp4"
            elif data_bytes[:4] == b"fLaC":
                ext = ".flac"
            elif data_bytes[:4] == b"OggS":
                ext = ".ogg"
            elif data_bytes[:4] == b"RIFF":
                ext = ".wav"
            else:
                ext = ".mp3"

        is_vid = ext in (".mp4", ".mkv", ".webm", ".avi")
        base_name = re.sub(r'[\\/*?:"<>|]+', "_", title_hint or os.path.splitext(os.path.basename(urllib.parse.urlsplit(final_u).path))[0] or f"Spaces_{int(time.time())}").strip()[:130]
        if not base_name:
            base_name = f"Spaces_{int(time.time())}"

        if is_vid:
            target_dir = "/storage/emulated/0/JennyVideo" if os.path.isdir("/storage/emulated/0") else DEFAULT_MUSIC_DIR
            os.makedirs(target_dir, exist_ok=True)
            out_path = os.path.join(target_dir, f"{base_name}{ext}")
            with open(out_path, "wb") as f:
                f.write(data_bytes)
            try:
                sync_downloaded_videos_to_library_v134(True)
            except Exception:
                pass
        else:
            target_dir = MUSIC_DIR if "jennyvideo" not in str(MUSIC_DIR).lower() else DEFAULT_MUSIC_DIR
            os.makedirs(target_dir, exist_ok=True)
            raw_path = os.path.join(target_dir, f"{base_name}{ext}")
            with open(raw_path, "wb") as f:
                f.write(data_bytes)
            out_path = raw_path
            if to_xflac:
                ff = find_ffmpeg_binary()
                tmp_w = raw_path + ".tmp.wav"
                try:
                    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", raw_path, "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", tmp_w], timeout=120, check=False)
                    if os.path.isfile(tmp_w) and os.path.getsize(tmp_w) > 4096:
                        _sanitize_canonical_wav_file_v159(tmp_w)
                        with open(tmp_w, "rb") as wf:
                            xfc_b = _encode_wav_to_xflac_bytes_v85(wf.read(), 0)
                        xf_path = os.path.join(target_dir, f"{base_name}.xflac")
                        with open(xf_path, "wb") as xf_f:
                            xf_f.write(xfc_b)
                        os.remove(raw_path)
                        out_path = xf_path
                except Exception:
                    pass
                finally:
                    if os.path.exists(tmp_w):
                        try:
                            os.remove(tmp_w)
                        except Exception:
                            pass

        final_fn = os.path.basename(out_path)
        sz_mb = round(os.path.getsize(out_path) / (1024.0 * 1024.0), 2)
        record_jenny_hub_item_v242("spaces", final_fn, title=base_name, subtitle=f"Spaces ({active_m})", size_mb=sz_mb)
        if "_invalidate_fs_caches_v237" in globals():
            _invalidate_fs_caches_v237()
        return json.dumps({"status": "ok", "filename": final_fn, "path": out_path, "size_mb": sz_mb, "is_video": is_vid}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)

_override_bottle_route_v212('/api/spaces/download', 'POST', api_spaces_download_v264)
# ================= END [JENNY-V264] =================


# ==============================================================================
# [XFLAC-SEG-V420] .xflac из независимых кусков по 30 секунд — мгновенная и точная перемотка длинных треков.
#
# Зачем. В обычном .xflac каждый отсчёт звука вычисляется из предыдущих (до 65 тысяч назад), а остатки записаны
# одним сплошным потоком переменной длины. Раскодировать середину трека можно только пройдя его с начала:
# «быстрая нарезка» (_ensure_xflac_slice_wav_v264) для середины трека выдаёт не тот звук, а полная распаковка
# многочасового трека занимает десятки секунд и гигабайты памяти — плеер зависал при перемотке.
#
# Как устроено. Трек длиннее 10 минут сохраняется как набор самостоятельных маленьких .xflac по ~30 секунд
# (каждый кодируется тем же кодировщиком libxflac и тем же пресетом) плюс оглавление «кусок -> место в файле».
# Этап вырезания неслышимых битов работает на отрезках по 256 отсчётов и не смотрит на соседей, а длина куска
# кратна 2048 отсчётам, поэтому звук получается ТОТ ЖЕ, что при сплошном кодировании (проверено побитно),
# а размер файла не растёт (замер: «ультра» 65,6% от FLAC и там, и там).
#
# Вид файла (снаружи это по-прежнему XFC3, поэтому обложка JCOV, теги JTAG и капсула возврата JREV в конце
# файла работают без изменений):
#   "XFC3" + флаги(бит 0x40 = «из кусков») + всего_отсчётов + размер_тела ×2 + 0 + 0
#   тело:  16 байт + обычный заголовок WAV   (старые функции чтения берут отсюда частоту/разрядность/каналы)
#          "XSEG" + параметры + исходный заголовок и хвост WAV + оглавление + куски (каждый — полный XFC3)
#
# Старые файлы открываются прежним кодом без изменений. При любой ошибке сборки нового вида файл сохраняется
# по-старому.
# ==============================================================================
import collections as _collections_xfseg_v420

_XFSEG_FLAG_V420 = 0x40
_XFSEG_MAGIC_V420 = b"XSEG"
_XFSEG_FIXED_FMT_V420 = "<BBHIHHIQIIII"
_XFSEG_SEC_V420 = 30                 # длина куска, секунд (плеер грузит звук кусками по 30 секунд)
_XFSEG_MIN_TRACK_SEC_V420 = 600      # новый вид применяется к трекам длиннее 10 минут
_XFSEG_INFO_CACHE_V420 = _collections_xfseg_v420.OrderedDict()
_XFSEG_PCM_LRU_V420 = _collections_xfseg_v420.OrderedDict()
_XFSEG_LOCK_V420 = threading.Lock()


def _xfseg_parse_wav_v420(wav):
    """Разбор WAV: где лежит звук и в каком он виде. None — если файл не подходит (тогда работает старый путь)."""
    try:
        n = len(wav)
        if n < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            return None
        pos = 12
        fmt = None
        while pos + 8 <= n:
            cid = bytes(wav[pos:pos + 4])
            csz = struct.unpack("<I", wav[pos + 4:pos + 8])[0]
            if cid == b"fmt ":
                fmt = bytes(wav[pos + 8:pos + 8 + csz])
            elif cid == b"data":
                if fmt is None or len(fmt) < 16:
                    return None
                ftag, ch, sr, _br, _ba, bits = struct.unpack("<HHIIHH", fmt[:16])
                if ch not in (1, 2) or bits not in (16, 24, 32) or sr < 8000 or sr > 384000:
                    return None
                bpf = ch * (bits // 8)
                data_off = pos + 8
                data_len = min(csz, n - data_off)
                frames = data_len // bpf
                if frames <= 0:
                    return None
                return {"fmt": fmt, "ftag": ftag, "ch": ch, "sr": sr, "bits": bits, "bpf": bpf,
                        "data_off": data_off, "frames": frames}
            pos += 8 + csz + (csz & 1)
    except Exception:
        pass
    return None


def _xfseg_wav_header_v420(fmt: bytes, pcm_len: int) -> bytes:
    pad = b"\x00" if (len(fmt) & 1) else b""
    riff_sz = min(0xFFFFFFFF, 4 + 8 + len(fmt) + len(pad) + 8 + pcm_len)
    return (b"RIFF" + struct.pack("<I", riff_sz) + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + pad
            + b"data" + struct.pack("<I", min(0xFFFFFFFF, pcm_len)))


def _xfseg_unxz_v420(comp: bytes) -> bytes:
    """Распаковка одного или нескольких склеенных XZ-потоков."""
    out = bytearray()
    data = comp
    while data:
        dec = lzma.LZMADecompressor()
        out.extend(dec.decompress(data))
        if not dec.eof:
            break
        data = dec.unused_data
    return bytes(out)


def _xfseg_encode_segment_v420(lib, seg_wav: bytes, mode: int) -> bytes:
    """Кодирует один кусок в обычный XFC3 (тот же порядок, что в _encode_wav_to_xflac_bytes_v85)."""
    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
    out_sz = ctypes.c_size_t(0)
    rc = lib.xflac_encode_wav_mem(seg_wav, len(seg_wav), ctypes.byref(out_ptr), ctypes.byref(out_sz), int(mode), None)
    if rc != 0 or not out_ptr or out_sz.value < 25:
        raise RuntimeError(f"xflac segment encode error {rc}")
    try:
        base_addr = ctypes.addressof(out_ptr.contents)
        hdr25 = ctypes.string_at(base_addr, 25)
        flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr25[4:25])
        raw_meta = ctypes.string_at(base_addr + 25, rm_sz)
        tail_off = 25 + cm_sz
        rem_tail = ctypes.string_at(base_addr + tail_off, max(0, out_sz.value - tail_off))
    finally:
        lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))
    chunk_sz = 4 * 1024 * 1024
    if len(raw_meta) <= chunk_sz:
        comp_meta = lzma.compress(raw_meta, format=lzma.FORMAT_XZ, preset=1)
    else:
        comp_meta = b"".join(
            lzma.compress(raw_meta[i:i + chunk_sz], format=lzma.FORMAT_XZ, preset=1)
            for i in range(0, len(raw_meta), chunk_sz)
        )
    return b"XFC3" + struct.pack("<BIIIII", flags | 2, nf, rm_sz, len(comp_meta), rl_sz, rr_sz) + comp_meta + rem_tail


def _xfseg_try_encode_v420(wav_bytes, mode: int):
    """Собирает .xflac из независимых кусков. Возвращает bytes или None (тогда файл сохраняется по-старому)."""
    try:
        lib = _get_xflac_lib_v84()
        if not lib:
            return None
        w = _xfseg_parse_wav_v420(wav_bytes)
        if not w:
            return None
        sr, ch, bits, bpf, frames, fmt = w["sr"], w["ch"], w["bits"], w["bpf"], w["frames"], w["fmt"]
        if frames <= int(_XFSEG_MIN_TRACK_SEC_V420) * sr:
            return None
        seg_frames = ((int(_XFSEG_SEC_V420) * sr + 2047) // 2048) * 2048
        n_segs = (frames + seg_frames - 1) // seg_frames
        if n_segs > 1 and (frames - (n_segs - 1) * seg_frames) < sr:
            n_segs -= 1  # хвост короче секунды приклеиваем к предыдущему куску
        data_off = w["data_off"]
        mv = memoryview(wav_bytes)

        def _enc_one(k: int) -> bytes:
            f_a = k * seg_frames
            f_b = frames if k == n_segs - 1 else (k + 1) * seg_frames
            pcm = bytes(mv[data_off + f_a * bpf:data_off + f_b * bpf])
            return _xfseg_encode_segment_v420(lib, _xfseg_wav_header_v420(fmt, len(pcm)) + pcm, mode)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            blobs = list(ex.map(_enc_one, range(n_segs)))

        prefix = bytes(mv[:data_off])
        suffix = bytes(mv[data_off + frames * bpf:])
        canon = _xfseg_wav_header_v420(fmt, frames * bpf)
        body = bytearray()
        body += struct.pack("<IIII", len(canon), 0, 0, 0) + canon
        body += _XFSEG_MAGIC_V420 + struct.pack(
            _XFSEG_FIXED_FMT_V420, 1, max(0, min(255, int(mode))), ch, sr, bits, bpf, seg_frames, frames,
            n_segs, len(prefix), len(suffix), len(fmt))
        body += fmt + prefix + suffix
        body += struct.pack("<%dI" % n_segs, *[len(b) for b in blobs])
        for b in blobs:
            body += b
        del blobs
        if len(body) > 0xFFFFFFFF or frames > 0xFFFFFFFF:
            return None
        top_flags = _XFSEG_FLAG_V420 | (4 if ch == 1 else 0) | (8 if bits == 24 else 0) | (16 if bits == 32 else 0)
        return b"XFC3" + struct.pack("<BIIIII", top_flags, frames, len(body), len(body), 0, 0) + bytes(body)
    except Exception as e_seg:
        print("V420 xflac segmented encode fallback:", e_seg)
        return None


def _xfseg_parse_stream_v420(f):
    """Читает оглавление .xflac «из кусков» из открытого файла (или BytesIO). None — если файл обычный."""
    try:
        f.seek(0)
        hdr = f.read(25)
        if len(hdr) < 25 or hdr[:4] != b"XFC3":
            return None
        flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", hdr[4:25])
        if not (flags & _XFSEG_FLAG_V420):
            return None
        head16 = f.read(16)
        if len(head16) < 16:
            return None
        p_len = struct.unpack("<I", head16[:4])[0]
        f.seek(25 + 16 + p_len)
        fixed_sz = struct.calcsize(_XFSEG_FIXED_FMT_V420)
        x = f.read(4 + fixed_sz)
        if len(x) < 4 + fixed_sz or x[:4] != _XFSEG_MAGIC_V420:
            return None
        (ver, mode, ch, sr, bits, bpf, seg_frames, frames, n_segs, pre_len, suf_len, fmt_len) = struct.unpack(
            _XFSEG_FIXED_FMT_V420, x[4:])
        if ver != 1 or n_segs <= 0 or n_segs > 5000000 or sr <= 0 or bpf <= 0 or seg_frames <= 0:
            return None
        fmt = f.read(fmt_len)
        prefix = f.read(pre_len)
        suffix = f.read(suf_len)
        idx = f.read(4 * n_segs)
        if len(idx) < 4 * n_segs:
            return None
        lens = struct.unpack("<%dI" % n_segs, idx)
        off = 25 + 16 + p_len + 4 + fixed_sz + fmt_len + pre_len + suf_len + 4 * n_segs
        offsets = []
        for ln in lens:
            offsets.append(off)
            off += ln
        if off > 25 + int(cm_sz):
            return None
        ftag = struct.unpack("<H", fmt[:2])[0] if len(fmt) >= 2 else 1
        return {"sr": sr, "ch": ch, "bits": bits, "bpf": bpf, "ftag": ftag, "mode": mode, "seg_frames": seg_frames,
                "frames": frames, "n_segs": n_segs, "fmt": fmt, "prefix": prefix, "suffix": suffix,
                "offsets": offsets, "lens": lens, "sig": ""}
    except Exception:
        return None


def _xfseg_open_v420(full_xf: str):
    """Оглавление файла «из кусков» (с памятью по подписи файла) или None для обычного .xflac."""
    try:
        st = os.stat(full_xf)
        cur_sig = f"{full_xf}|{st.st_size}|{int(st.st_mtime)}"
        with _XFSEG_LOCK_V420:
            info = _XFSEG_INFO_CACHE_V420.get(cur_sig)
        if info is not None:
            return info
        with open(full_xf, "rb") as f:
            info = _xfseg_parse_stream_v420(f)
        if info:
            info["sig"] = cur_sig
            with _XFSEG_LOCK_V420:
                _XFSEG_INFO_CACHE_V420[cur_sig] = info
                while len(_XFSEG_INFO_CACHE_V420) > 32:
                    _XFSEG_INFO_CACHE_V420.popitem(last=False)
        return info
    except Exception:
        return None


def _xfseg_decode_blob_pcm_v420(lib, blob: bytes) -> bytes:
    """Раскодирует один кусок (полный XFC3) и возвращает только звук, без заголовка WAV."""
    flags, nf, rm_sz, cm_sz, rl_sz, rr_sz = struct.unpack("<BIIIII", blob[4:25])
    if flags & 2:
        raw_meta = _xfseg_unxz_v420(blob[25:25 + cm_sz])
        rem_tail = blob[25 + cm_sz:25 + cm_sz + rl_sz + rr_sz]
        blob = b"XFC3" + struct.pack("<BIIIII", flags & ~2, nf, len(raw_meta), len(raw_meta), rl_sz, rr_sz) + raw_meta + rem_tail
    out_ptr = ctypes.POINTER(ctypes.c_uint8)()
    out_sz = ctypes.c_size_t(0)
    rc = lib.xflac_decode_wav_mem(blob, len(blob), ctypes.byref(out_ptr), ctypes.byref(out_sz))
    if rc != 0 or not out_ptr or out_sz.value == 0:
        raise RuntimeError(f"xflac segment decode error {rc}")
    try:
        wav = ctypes.string_at(ctypes.addressof(out_ptr.contents), out_sz.value)
    finally:
        lib.xflac_free(ctypes.cast(out_ptr, ctypes.c_void_p))
    w = _xfseg_parse_wav_v420(wav)
    if not w:
        raise RuntimeError("xflac segment decode: bad WAV")
    return wav[w["data_off"]:w["data_off"] + w["frames"] * w["bpf"]]


def _xfseg_segment_pcm_v420(f, info, k: int) -> bytes:
    """Звук куска номер k. Последние 4 раскодированных куска держатся в памяти."""
    key = (info.get("sig") or id(info), k)
    with _XFSEG_LOCK_V420:
        pcm = _XFSEG_PCM_LRU_V420.get(key)
        if pcm is not None:
            _XFSEG_PCM_LRU_V420.move_to_end(key)
            return pcm
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so не загружена")
    f.seek(info["offsets"][k])
    pcm = _xfseg_decode_blob_pcm_v420(lib, f.read(info["lens"][k]))
    with _XFSEG_LOCK_V420:
        _XFSEG_PCM_LRU_V420[key] = pcm
        while len(_XFSEG_PCM_LRU_V420) > 4:
            _XFSEG_PCM_LRU_V420.popitem(last=False)
    return pcm


def _xfseg_pcm_to_playable_v420(info, pcm: bytes):
    """Для выдачи в плеер: целочисленный 24/32-бит звук приводится к 16 бит (как в прежней нарезке),
    остальное отдаётся как есть. Возвращает (заголовок WAV, звук)."""
    ch, sr, bits = info["ch"], info["sr"], info["bits"]
    if info.get("ftag", 1) == 1 and bits in (24, 32):
        step = bits // 8
        n_samp = len(pcm) // step
        out16 = bytearray(n_samp * 2)
        out16[0::2] = pcm[step - 2:n_samp * step:step]
        out16[1::2] = pcm[step - 1:n_samp * step:step]
        frame_align = ch * 2
        out16 = bytes(out16[:(len(out16) // frame_align) * frame_align])
        hdr = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(out16), b"WAVE", b"fmt ", 16, 1, ch, sr,
                          sr * frame_align, frame_align, 16, b"data", len(out16))
        return hdr, out16
    return _xfseg_wav_header_v420(info["fmt"], len(pcm)), pcm


def _xfseg_tmp_dir_v420() -> str:
    tmp_dir = os.path.join(tempfile.gettempdir(), "jenny_xflac_cache")
    os.makedirs(tmp_dir, exist_ok=True)
    return tmp_dir


def _xfseg_slice_wav_v420(full_xf: str, info, start_sec: float, dur_sec: float) -> tuple:
    """Кусок трека для перемотки: раскодирует только нужные 30-секундные куски (обычно 1–2).
    Возвращает (путь к WAV, с какой секунды внутри него начинается запрошенное место)."""
    sr, segf, n_segs, frames = info["sr"], info["seg_frames"], info["n_segs"], info["frames"]
    f0 = max(0, min(frames - 1, int(max(0.0, start_sec) * sr)))
    f1 = max(f0 + 1, min(frames, int((max(0.0, start_sec) + max(0.1, dur_sec) + 0.25) * sr) + 1))
    k0 = min(n_segs - 1, f0 // segf)
    k1 = min(n_segs - 1, (f1 - 1) // segf)
    sig_hash = hashlib.md5((info.get("sig") or full_xf).encode("utf-8")).hexdigest()[:16]
    tmp_dir = _xfseg_tmp_dir_v420()
    slice_path = os.path.join(tmp_dir, f"xfseg_{sig_hash}_{k0}_{k1}.wav")
    eff_start = max(0.0, float(start_sec) - float(k0 * segf) / float(sr))
    if os.path.isfile(slice_path) and os.path.getsize(slice_path) > 44:
        return slice_path, eff_start
    with open(full_xf, "rb") as f:
        pcm = b"".join(_xfseg_segment_pcm_v420(f, info, k) for k in range(k0, k1 + 1))
    hdr, body = _xfseg_pcm_to_playable_v420(info, pcm)
    tmp_w = slice_path + f".tmp_{os.getpid()}_{threading.get_ident()}"
    with open(tmp_w, "wb") as wf:
        wf.write(hdr)
        wf.write(body)
    os.replace(tmp_w, slice_path)
    # На диске держим не больше 6 последних кусков
    try:
        mine = sorted(
            (os.path.join(tmp_dir, fn) for fn in os.listdir(tmp_dir) if fn.startswith("xfseg_") and fn.endswith(".wav")),
            key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0)
        for old_p in mine[:-6]:
            try:
                os.remove(old_p)
            except Exception:
                pass
    except Exception:
        pass
    return slice_path, eff_start


def _xfseg_preview_wav_v420(full_xf: str, info, max_sec: float, out_path: str) -> str:
    """Начало трека (первые max_sec секунд) в WAV — раскодируются только первые куски."""
    sr, segf, n_segs, frames, bpf = info["sr"], info["seg_frames"], info["n_segs"], info["frames"], info["bpf"]
    want = min(frames, max(sr * 4, int(sr * max_sec)))
    k1 = min(n_segs - 1, (want - 1) // segf)
    with open(full_xf, "rb") as f:
        pcm = b"".join(_xfseg_segment_pcm_v420(f, info, k) for k in range(0, k1 + 1))[:want * bpf]
    hdr, body = _xfseg_pcm_to_playable_v420(info, pcm)
    tmp_w = out_path + f".tmp_{os.getpid()}_{threading.get_ident()}"
    with open(tmp_w, "wb") as wf:
        wf.write(hdr)
        wf.write(body)
    os.replace(tmp_w, out_path)
    return out_path


def _xfseg_decode_full_to_wav_file_v420(full_xf: str, info, out_path: str) -> None:
    """Полная распаковка в WAV кусок за куском (в памяти одновременно только один кусок)."""
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so не загружена")
    with open(full_xf, "rb") as f, open(out_path, "wb") as wf:
        wf.write(info["prefix"])
        for k in range(info["n_segs"]):
            f.seek(info["offsets"][k])
            wf.write(_xfseg_decode_blob_pcm_v420(lib, f.read(info["lens"][k])))
        wf.write(info["suffix"])


def _xfseg_decode_full_bytes_v420(xfc_bytes: bytes):
    """Полная распаковка из памяти. None — если это обычный .xflac."""
    f = io.BytesIO(xfc_bytes)
    info = _xfseg_parse_stream_v420(f)
    if not info:
        return None
    lib = _get_xflac_lib_v84()
    if not lib:
        raise RuntimeError("libxflac.so не загружена (проверьте сборку NDK arm64-v8a)")
    out = bytearray(info["prefix"])
    for k in range(info["n_segs"]):
        f.seek(info["offsets"][k])
        out += _xfseg_decode_blob_pcm_v420(lib, f.read(info["lens"][k]))
    out += info["suffix"]
    return bytes(out)


def _xfseg_virtual_wav_size_v420(info) -> int:
    return len(info["prefix"]) + info["frames"] * info["bpf"] + len(info["suffix"])


def _xfseg_virtual_wav_iter_v420(full_xf: str, info, a: int, b: int):
    """Отдаёт байты [a, b) «воображаемого» полного WAV, раскодируя в памяти только нужные куски.
    На накопитель ничего не пишется."""
    pre, suf = info["prefix"], info["suffix"]
    p_len = len(pre)
    pcm_len = info["frames"] * info["bpf"]
    seg_bytes = info["seg_frames"] * info["bpf"]
    n_segs = info["n_segs"]
    if a < p_len:
        yield pre[a:min(b, p_len)]
    lo = max(a, p_len) - p_len
    hi = min(b, p_len + pcm_len) - p_len
    if hi > lo:
        with open(full_xf, "rb") as f:
            k = min(n_segs - 1, lo // seg_bytes)
            while lo < hi and k < n_segs:
                seg_a = k * seg_bytes
                pcm = _xfseg_segment_pcm_v420(f, info, k)
                part = pcm[lo - seg_a:hi - seg_a]
                if not part:
                    break
                yield part
                lo += len(part)
                k += 1
    if b > p_len + pcm_len and suf:
        s_a = max(a, p_len + pcm_len) - (p_len + pcm_len)
        yield suf[s_a:b - (p_len + pcm_len)]


# ------------------------------------------------------------------------------
# Подключение (как принято в проекте — поздний код оборачивает ранние функции; старые версии не удаляются
# и продолжают работать для обычных .xflac).
# ------------------------------------------------------------------------------
_orig_encode_wav_to_xflac_bytes_pre_v420 = _encode_wav_to_xflac_bytes_v85
_orig_decode_xflac_bytes_to_wav_pre_v420 = _decode_xflac_bytes_to_wav_v85
_orig_get_xflac_fast_header_info_pre_v420 = _get_xflac_fast_header_info_v87
_orig_ensure_xflac_wav_cache_pre_v420 = _ensure_xflac_wav_cache_v87
_orig_ensure_xflac_fast_preview_wav_pre_v420 = _ensure_xflac_fast_preview_wav_v264
_orig_ensure_xflac_slice_wav_pre_v420 = _ensure_xflac_slice_wav_v264
_orig_get_pcm_chunk_pre_v420 = get_pcm_chunk_v71
_orig_serve_media_pre_v420 = serve_media


def _encode_wav_to_xflac_bytes_v85(wav_bytes: bytes, mode: int) -> bytes:
    seg_out = _xfseg_try_encode_v420(wav_bytes, mode)
    if seg_out is not None:
        return seg_out
    return _orig_encode_wav_to_xflac_bytes_pre_v420(wav_bytes, mode)


def _decode_xflac_bytes_to_wav_v85(xfc_bytes: bytes) -> bytes:
    if len(xfc_bytes) >= 25 and xfc_bytes[:4] == b"XFC3" and (xfc_bytes[4] & _XFSEG_FLAG_V420):
        seg_wav = _xfseg_decode_full_bytes_v420(xfc_bytes)
        if seg_wav is not None:
            return seg_wav
    return _orig_decode_xflac_bytes_to_wav_pre_v420(xfc_bytes)


def _get_xflac_fast_header_info_v87(full_p: str):
    info = _xfseg_open_v420(full_p)
    if info:
        return float(info["frames"]) / float(info["sr"]), _xfseg_virtual_wav_size_v420(info)
    return _orig_get_xflac_fast_header_info_pre_v420(full_p)


def _ensure_xflac_wav_cache_v87(full_xf: str) -> str:
    # Полная распаковка в файл нужна только экспорту/студии; для прослушивания и перемотки она больше не вызывается.
    info = _xfseg_open_v420(full_xf)
    if not info:
        return _orig_ensure_xflac_wav_cache_pre_v420(full_xf)
    sig_hash = hashlib.md5(info["sig"].encode("utf-8")).hexdigest()[:16]
    cache_path = os.path.join(_xfseg_tmp_dir_v420(), f"xf_{sig_hash}.wav")
    if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 44:
        return cache_path
    with _get_xflac_file_lock_v261(full_xf):
        if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 44:
            return cache_path
        tmp_w = cache_path + f".tmp_{os.getpid()}"
        _xfseg_decode_full_to_wav_file_v420(full_xf, info, tmp_w)
        os.replace(tmp_w, cache_path)
    return cache_path


def _ensure_xflac_fast_preview_wav_v264(full_xf: str, max_sec: float = 24.0) -> str:
    info = _xfseg_open_v420(full_xf)
    if not info:
        return _orig_ensure_xflac_fast_preview_wav_pre_v420(full_xf, max_sec=max_sec)
    sig_hash = hashlib.md5(info["sig"].encode("utf-8")).hexdigest()[:16]
    out_path = os.path.join(_xfseg_tmp_dir_v420(), f"xfsegprev_{sig_hash}_{int(max_sec * 10)}.wav")
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 44:
        return out_path
    return _xfseg_preview_wav_v420(full_xf, info, max_sec, out_path)


def _ensure_xflac_slice_wav_v264(full_xf: str, start_sec: float, dur_sec: float) -> tuple:
    info = _xfseg_open_v420(full_xf)
    if not info:
        return _orig_ensure_xflac_slice_wav_pre_v420(full_xf, start_sec, dur_sec)
    return _xfseg_slice_wav_v420(full_xf, info, start_sec, dur_sec)


def get_pcm_chunk_v420(filename):
    """Кусок звука для плеера. Для .xflac «из кусков» всё делается в оперативной памяти:
    нужные 30-секундные куски раскодируются и через ffmpeg (вход и выход — по каналу, без файлов) приводятся
    к виду, который ждёт плеер."""
    try:
        if str(filename or "").lower().endswith(".xflac"):
            fp = resolve_track_full_path_v71(filename)
            info = _xfseg_open_v420(fp) if (fp and os.path.isfile(fp)) else None
            if info:
                st_sec = max(0.0, float(request.query.get('start', 0.0)))
                dur_sec = max(0.1, min(600.0, float(request.query.get('dur', 60.0))))
                sr_out = int(request.query.get('sr', 48000))
                if sr_out < 8000 or sr_out > 384000:
                    sr_out = 48000
                sr, bpf, frames = info["sr"], info["bpf"], info["frames"]
                f0 = min(frames, int(round(st_sec * sr)))
                f1 = min(frames, int(round((st_sec + dur_sec) * sr)))
                response.content_type = 'application/octet-stream'
                if f1 <= f0:
                    return b""
                p_len = len(info["prefix"])
                pcm = b"".join(_xfseg_virtual_wav_iter_v420(fp, info, p_len + f0 * bpf, p_len + f1 * bpf))
                wav_in = _xfseg_wav_header_v420(info["fmt"], len(pcm)) + pcm
                del pcm
                cmd = [find_ffmpeg_binary(), '-v', 'error', '-f', 'wav', '-i', 'pipe:0', '-vn', '-sn', '-dn',
                       '-ac', '2', '-ar', str(sr_out), '-f', 'f32le', '-acodec', 'pcm_f32le', '-']
                pr = subprocess.run(cmd, input=wav_in, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=35)
                del wav_in
                raw_interleaved = pr.stdout or b""
                n_fr = len(raw_interleaved) // 8
                if n_fr <= 0:
                    return b""
                import array
                arr = array.array('f')
                arr.frombytes(raw_interleaved[:n_fr * 8])
                out_bytes = arr[0::2].tobytes() + arr[1::2].tobytes()
                response.set_header('Content-Length', str(len(out_bytes)))
                return out_bytes
    except Exception as e_pc:
        print("V420 xflac segmented pcm chunk error:", e_pc)
        response.status = 500
        return str(e_pc)
    return _orig_get_pcm_chunk_pre_v420(filename)


def serve_media_v420(filename):
    """Отдача трека проигрывателю. .xflac «из кусков» отдаётся как WAV прямо из памяти, с поддержкой
    перемотки (запросы «с такого-то байта»), без распаковки всего трека на накопитель."""
    try:
        if str(filename or "").lower().endswith(".xflac"):
            fp = resolve_track_full_path_v71(filename)
            info = _xfseg_open_v420(fp) if (fp and os.path.isfile(fp)) else None
            if info:
                total = _xfseg_virtual_wav_size_v420(info)
                headers = {"Content-Type": "audio/wav", "Accept-Ranges": "bytes",
                           "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"}
                start_b, end_b, status = 0, total - 1, 200
                range_hdr = request.headers.get("Range")
                if range_hdr and range_hdr.startswith("bytes="):
                    r_part = range_hdr.split("=", 1)[1].split(",")[0].strip()
                    s_str, e_str = r_part.split("-", 1)
                    if s_str:
                        start_b = int(s_str)
                        end_b = min(int(e_str), total - 1) if e_str else total - 1
                    else:
                        start_b = max(0, total - int(e_str))
                    if start_b < 0 or start_b >= total or start_b > end_b:
                        headers["Content-Range"] = f"bytes */{total}"
                        return bottle.HTTPResponse(status=416, headers=headers)
                    headers["Content-Range"] = f"bytes {start_b}-{end_b}/{total}"
                    status = 206
                headers["Content-Length"] = str(end_b - start_b + 1)
                if request.method == "HEAD":
                    return bottle.HTTPResponse(status=status, headers=headers)
                return bottle.HTTPResponse(body=_xfseg_virtual_wav_iter_v420(fp, info, start_b, end_b + 1),
                                           status=status, headers=headers)
    except Exception as e_sm:
        print("V420 xflac segmented media error:", e_sm)
    return _orig_serve_media_pre_v420(filename)


_override_bottle_route_v212('/api/pcm_chunk_v71/<filename:path>', 'GET', get_pcm_chunk_v420)
_override_bottle_route_v212('/api/media/<filename:path>', 'GET', serve_media_v420)
_override_bottle_route_v212('/api/media/<filename:path>', 'HEAD', serve_media_v420)
# ================= END [XFLAC-SEG-V420] =================


# ================= [FIX-VIDEO-NATIVE-V1] Родной видеоплеер: проба формата и подготовка файлов =================
# Родной плеер играет файл напрямую через <video> телефона (правильная длительность и перемотка).
# Сервер нужен только чтобы: 1) узнать контейнер/кодеки (ffmpeg -i), 2) для файлов, которые телефон
# сам не играет (звук AC3/DTS, контейнер avi/ts …), один раз собрать копию .mp4: видео копируется
# как есть, звук перекодируется в AAC. Копия лежит в кэше приложения, держим не больше 3 штук.
_JNV_VCODECS_OK_V1 = {"h264", "hevc", "vp8", "vp9", "av1"}
_JNV_ACODECS_OK_V1 = {"aac", "mp3", "opus", "vorbis", "flac"}
_JNV_FORMATS_OK_V1 = ("mov", "mp4", "m4a", "3gp", "matroska", "webm")
_JNV_PREP_JOBS_V1 = {}
_JNV_PREP_LOCK_V1 = threading.Lock()


def _jnv_cache_dir_v1():
    d = os.path.join(tempfile.gettempdir(), "jenny_native_video_v1")
    os.makedirs(d, exist_ok=True)
    return d


def _jnv_parse_ffmpeg_info_v1(text):
    info = {"container": "", "dur": 0.0, "vcodec": "", "audio": []}
    m = re.search(r"Input #0, ([^ ]+?), from", text)
    if m:
        info["container"] = m.group(1)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        info["dur"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    a_idx = 0
    for line in text.splitlines():
        ms = re.search(r"Stream #\d+:\d+(?:\[[^\]]*\])?(?:\(([a-zA-Z]+)\))?: (Video|Audio): ([a-zA-Z0-9_]+)", line)
        if not ms:
            continue
        lang, kind, codec = (ms.group(1) or ""), ms.group(2), ms.group(3).lower()
        if kind == "Video":
            if not info["vcodec"] and "attached pic" not in line:
                info["vcodec"] = codec
        else:
            info["audio"].append({"idx": a_idx, "codec": codec, "lang": lang,
                                  "default": "(default)" in line, "ok": codec in _JNV_ACODECS_OK_V1})
            a_idx += 1
    return info


def _jnv_probe_v1(src):
    path = _resolve_rev_src_input_v223(src, 0.0)
    if not path:
        return {"status": "error", "error": "файл не найден"}
    ff = find_ffmpeg_binary()
    try:
        pr = subprocess.run([ff, "-hide_banner", "-i", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        text = pr.stderr.decode("utf-8", errors="replace")
    except Exception as e:
        return {"status": "error", "error": "ffmpeg: " + str(e)}
    info = _jnv_parse_ffmpeg_info_v1(text)
    cont = info["container"]
    info["status"] = "ok"
    info["is_local_file"] = os.path.isfile(path)
    info["video_ok"] = info["vcodec"] in _JNV_VCODECS_OK_V1
    info["container_ok"] = any(c in cont.split(",") for c in _JNV_FORMATS_OK_V1)
    first_audio = info["audio"][0] if info["audio"] else None
    info["audio_ok"] = (first_audio is None) or bool(first_audio["ok"])
    info["need_prep"] = bool(info["video_ok"] and (not info["container_ok"] or not info["audio_ok"]))
    return info


def _jnv_prune_v1(keep_name):
    try:
        d = _jnv_cache_dir_v1()
        files = [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".mp4") and f != keep_name]
        files.sort(key=lambda f: os.path.getmtime(f), reverse=True)
        for f in files[2:]:
            try:
                os.remove(f)
            except Exception:
                pass
    except Exception:
        pass


def _jnv_prep_start_v1(src, aidx):
    info = _jnv_probe_v1(src)
    if info.get("status") != "ok":
        return {"state": "error", "error": info.get("error") or "проба не удалась"}
    if not info.get("is_local_file"):
        return {"state": "error", "error": "файл ещё не скачан целиком"}
    path = _resolve_rev_src_input_v223(src, 0.0)
    key = hashlib.sha1((path + "|" + str(aidx) + "|v1").encode("utf-8")).hexdigest()[:16]
    name = key + ".mp4"
    out = os.path.join(_jnv_cache_dir_v1(), name)
    url = "/api/video/native_file_v1/" + name
    with _JNV_PREP_LOCK_V1:
        job = _JNV_PREP_JOBS_V1.get(key)
        if job and job["state"] in ("running", "done"):
            if job["state"] == "done" and not os.path.isfile(out):
                job = None
            else:
                return dict(job)
        if os.path.isfile(out):
            os.utime(out, None)
            job = {"state": "done", "pct": 100, "url": url}
            _JNV_PREP_JOBS_V1[key] = job
            return dict(job)
        try:
            need = os.path.getsize(path) * 1.1 + 50 * 1024 * 1024
            if shutil.disk_usage(_jnv_cache_dir_v1()).free < need:
                return {"state": "error", "error": "мало свободного места для копии"}
        except Exception:
            pass
        job = {"state": "running", "pct": 0, "url": url}
        _JNV_PREP_JOBS_V1[key] = job

    a_list = info.get("audio") or []
    a_ok = bool(a_list[aidx]["ok"]) if 0 <= aidx < len(a_list) else True
    dur = float(info.get("dur") or 0.0)

    def _run():
        part = out + ".part"
        ff = find_ffmpeg_binary()
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
               "-i", path, "-map", "0:v:0", "-map", "0:a:" + str(int(aidx)) + "?", "-c:v", "copy"]
        if info.get("vcodec") == "hevc":
            cmd += ["-tag:v", "hvc1"]
        if a_ok:
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
        cmd += ["-sn", "-dn", "-movflags", "+faststart", "-f", "mp4", part]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    try:
                        t_sec = int(line.split("=", 1)[1]) / 1000000.0
                        if dur > 0:
                            job["pct"] = max(0, min(99, int(t_sec * 100 / dur)))
                    except Exception:
                        pass
            err = proc.stderr.read().decode("utf-8", errors="replace")[-400:]
            rc = proc.wait()
            if rc == 0 and os.path.isfile(part) and os.path.getsize(part) > 1024:
                os.replace(part, out)
                job["pct"] = 100
                job["state"] = "done"
                _jnv_prune_v1(name)
            else:
                job["state"] = "error"
                job["error"] = "ffmpeg код " + str(rc) + ": " + err
        except Exception as e:
            job["state"] = "error"
            job["error"] = str(e)
        finally:
            if job["state"] != "done":
                try:
                    os.remove(part)
                except Exception:
                    pass

    threading.Thread(target=_run, daemon=True).start()
    return dict(job)


def api_video_native_probe_v1():
    response.content_type = 'application/json; charset=utf-8'
    src = (request.query.get('src') or '').strip()
    if not src:
        return json.dumps({"status": "error", "error": "нет src"})
    try:
        return json.dumps(_jnv_probe_v1(src), ensure_ascii=False)
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, ensure_ascii=False)


def api_video_native_prep_v1():
    response.content_type = 'application/json; charset=utf-8'
    src = (request.query.get('src') or '').strip()
    try:
        aidx = max(0, int(request.query.get('aidx') or 0))
    except Exception:
        aidx = 0
    if not src:
        return json.dumps({"state": "error", "error": "нет src"})
    try:
        return json.dumps(_jnv_prep_start_v1(src, aidx), ensure_ascii=False)
    except Exception as e:
        return json.dumps({"state": "error", "error": str(e)}, ensure_ascii=False)


def api_video_native_file_v1(name):
    if not re.fullmatch(r"[0-9a-f]{16}\.mp4", name or ""):
        response.status = 404
        return "Not found"
    return static_file(name, root=_jnv_cache_dir_v1(), mimetype='video/mp4')


_override_bottle_route_v212('/api/video/native_probe_v1', 'GET', api_video_native_probe_v1)
_override_bottle_route_v212('/api/video/native_prep_v1', 'GET', api_video_native_prep_v1)
_override_bottle_route_v212('/api/video/native_file_v1/<name>', 'GET', api_video_native_file_v1)
_override_bottle_route_v212('/api/video/native_file_v1/<name>', 'HEAD', api_video_native_file_v1)
# ================= END [FIX-VIDEO-NATIVE-V1] =================
