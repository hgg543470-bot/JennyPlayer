# -*- coding: utf-8 -*-
# =====================================================================================================
#  🤖 Claude Search 5.2 — ядро поиска раздач для JennyPlayer   [FIX-CLAUDE-SEARCH-V1]
# =====================================================================================================
#  Написано с нуля 19.12.2026 по просьбе пользователя («собери с нуля ядро 5.2 Claude Search»).
#  Почему не Go, как прежние три ядра: Python уже встроен в приложение, сам узнаёт адреса сайтов
#  (у Go-ядер на Android это ломалось: «lookup … on [::1]:53»), и ядро можно править БЕЗ пересборки:
#
#    • настройки  — /storage/emulated/0/JENNY/ClaudeSearch/settings.json  (их же меняет окно настроек);
#    • список сайтов — …/ClaudeSearch/sources.json  (переехал сайт — поправить адрес в одной строке);
#    • сам код ядра — положить исправленную копию этого файла в …/ClaudeSearch/claude_search_core.py
#      (рядом лежит claude_search_core.original.py — копия встроенной версии) и нажать
#      «🔁 Перезагрузить ядро» в настройках. Своя копия берётся, только если её CORE_BUILD
#      не меньше встроенного (чтобы после обновления программы не застрять на старом коде).
#    • ключ OpenRouter хранится отдельно, в закрытой папке программы (не на общей памяти).
#
#  Как ищет (подробности — в журнале omni_simple.log, «🔎 НОВЫЙ ПОИСК»):
#    1. Запрос → варианты, у каждого своя уверенность: как ввели (100%), другая раскладка (85%),
#       свой словарь опечаток (75%), перевод букв (70%), названия из каталогов (Deezer, iTunes,
#       MusicBrainz, Shikimori, AniList, Википедия), языковая модель через OpenRouter (по желанию).
#    2. Каждый вариант уходит на сайты с раздачами (Knaben, ApiBay, Rutor, BitSearch, Nyaa, Torrents-CSV).
#    3. Проверка честности: каждый сайт раз в 15 минут спрашивается заведомой бессмыслицей. Ответил
#       раздачами — сайт сломан (так было с Knaben: лента свежих раздач на любой запрос), его выдача
#       отбрасывается. Одинаковый ответ на два разных запроса — тоже поломка.
#    4. Жёсткое правило: в названии раздачи должны найтись слова варианта (сколько — зависит от
#       настройки «Прощение»). Нет слов — раздачи нет в выдаче, как бы её ни «угадали».
#    5. Найденное по запросу как есть — первая группа; найденное по догадкам — отдельные группы
#       «Возможно, вы имели в виду» с объяснением, какая догадка сработала.
#    6. Для каждой раздачи запоминается, откуда она взялась (/explain) — это видно в окне
#       «Сведения о файле» (долгое нажатие на файл).
#
#  Python строго 3.11: без нового синтаксиса (никаких f-строк с теми же кавычками внутри, type-алиасов…).
# =====================================================================================================

import gzip
import html as _html
import http.client
import json
import math
import os
import random
import re
import socket
import ssl
import threading
import time
import urllib.parse
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

CORE_NAME = "Claude Search"
CORE_VERSION = "5.2-cs"
CORE_BUILD = 18         # увеличивать при каждой правке встроенной версии
# 9 — [FIX-CS-ASSIST-BRACKETS-V1] «Помочь найти»: ответ «[что искать] + пояснение», память поиска (history.json),
#     сломанные/занятые бесплатные модели не дёргаются каждый раз (20.12.2026)
# 10 — [FIX-CS-ASSIST-WIKI-V1] ответ «Помочь найти» сверяется с Википедией (20.12.2026)
# 17 — [FIX-CS-KEY-KEEP-V1] копия ключей ИИ в папке JENNY — переживает переустановку (20.12.2026)
# 16 — [FIX-CS-AI-TITLE-V1] поиск по названию, которое только что дал ИИ, — без второй модели и каталогов (20.12.2026)
# 15 — [FIX-CS-GEMINI-GOOGLE-V1] Gemini всегда ищет в Google перед ответом (20.12.2026)
# 14 — [FIX-CS-NO-SHEET-V1] черновик рассуждений модели не показывается как ответ; «скачать её» — поиск прошлого (20.12.2026)
# 13 — [FIX-CS-ONE-SEARCH-V1] описание в обычном поиске понимается так же, как «Помочь найти»; ответ без скобок,
#      но со строками wiki: — это всё равно ответ для поиска (20.12.2026)
# 12 — [FIX-CS-COST-V1] настоящая цена ответа ИИ по счёту OpenRouter (usage.cost), без оценок (20.12.2026)
# 11 — [FIX-CS-JUNK-GUESS-V1] без мусорных догадок (транслит длинных фраз, случайные песни из каталогов) (20.12.2026)

UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36"

# ------------------------------------------------------------------------------------------------
#  Пути и настройки
# ------------------------------------------------------------------------------------------------
_PATHS = {"root": "", "private": ""}


def set_paths(root_dir, private_dir):
    _PATHS["root"] = root_dir or ""
    _PATHS["private"] = private_dir or root_dir or ""
    for d in (_PATHS["root"], _PATHS["private"]):
        if d:
            try:
                os.makedirs(d, exist_ok=True)
            except Exception:
                pass


def _p(name, private=False):
    base = _PATHS["private"] if private else _PATHS["root"]
    return os.path.join(base, name) if base else ""


DEFAULT_SETTINGS = {
    "forgive": "normal",            # strict | normal | lenient
    "max_variants": 5,              # сколько вариантов запроса отправлять на сайты (включая исходный)
    "use_layout": True,
    "use_translit": True,
    "use_typos": True,
    "use_music_catalogs": True,     # Deezer, iTunes, MusicBrainz
    "use_anime_catalogs": True,     # Shikimori, AniList
    "use_wikipedia": True,
    "llm_mode": "auto",             # off | fallback | auto | always
    "llm_provider": "openrouter",   # openrouter | gemini
    "llm_model": "",
    "source_timeout_s": 7,
    "canary_minutes": 15,
    "ru_first": True,               # [FIX-CS-RU-DUB-V1] раздачи с русской озвучкой — наверх
}

DEFAULT_SOURCES = [
    {"id": "knaben", "title": "Knaben", "on": True, "kind": "knaben", "url": "https://api.knaben.org/v1"},
    {"id": "apibay", "title": "ApiBay (The Pirate Bay)", "on": True, "kind": "apibay", "url": "https://apibay.org/q.php?q={q}"},
    {"id": "rutor", "title": "Rutor", "on": True, "kind": "rutor", "url": "http://rutor.is/search/0/0/100/2/{q}",
     "deep_url": "http://rutor.is/search/0/0/300/2/{q}", "doh": True},
    {"id": "bitsearch", "title": "BitSearch", "on": True, "kind": "bitsearch", "url": "https://bitsearch.eu/search?q={q}&sort=seeders"},
    {"id": "nyaa", "title": "Nyaa (аниме)", "on": True, "kind": "nyaa", "url": "https://nyaa.si/?page=rss&q={q}&s=seeders&o=desc"},
    {"id": "tcsv", "title": "Torrents-CSV", "on": True, "kind": "tcsv", "url": "https://torrents-csv.com/service/search?q={q}&size=50"},
]

_LOCK = threading.RLock()
_STATE = {"settings": None, "sources": None, "secret": None, "engine_cfg": {}, "canary": {}, "explain": {},
          "vocab": None, "vocab_dirty": 0, "vocab_index": None, "last": None}


def _read_json(path, default):
    try:
        if path and os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return default


def _write_json(path, data):
    if not path:
        return
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        pass


def settings():
    with _LOCK:
        if _STATE["settings"] is None:
            s = dict(DEFAULT_SETTINGS)
            s.update(_read_json(_p("settings.json"), {}) or {})
            _STATE["settings"] = s
            if not os.path.isfile(_p("settings.json")):
                _write_json(_p("settings.json"), s)
        return _STATE["settings"]


def sources():
    with _LOCK:
        if _STATE["sources"] is None:
            src = _read_json(_p("sources.json"), None)
            if not isinstance(src, list) or not src:
                src = [dict(x) for x in DEFAULT_SOURCES]
                _write_json(_p("sources.json"), src)
            else:
                # новые встроенные сайты добавляются в конец, правки пользователя не трогаются
                have = set(str(x.get("id")) for x in src)
                for d in DEFAULT_SOURCES:
                    if d["id"] not in have:
                        src.append(dict(d))
            _STATE["sources"] = src
        return _STATE["sources"]


# [FIX-CS-KEY-KEEP-V1] 20.12.2026: у каждой сборки своя подпись, поэтому установка = удаление старой, и закрытая
# папка приложения (там лежал ключ) стирается — ключ Google приходилось вводить заново после каждой сборки.
# Пользователь: «ключ вшей в локальные настройки, пофиг». Теперь копия лежит рядом с settings.json в папке JENNY
# (её читают и другие приложения с доступом ко всем файлам — пользователь согласен); закрытая — как и раньше.
SECRET_KEEP_NAME = "claude_search_secret.json"


def _save_secret(sec):
    _write_json(_p(SECRET_KEEP_NAME, private=True), sec)
    if _p(SECRET_KEEP_NAME):
        _write_json(_p(SECRET_KEEP_NAME), sec)


def secret():
    with _LOCK:
        if _STATE["secret"] is None:
            sec = _read_json(_p(SECRET_KEEP_NAME, private=True), {}) or {}
            kept = (_read_json(_p(SECRET_KEEP_NAME), {}) or {}) if _p(SECRET_KEEP_NAME) else {}
            if isinstance(kept, dict) and kept:
                for k, v in kept.items():
                    if v and not sec.get(k):
                        sec[k] = v          # после переустановки закрытая папка пуста — берём из копии
            _STATE["secret"] = sec
            if sec and sec != kept:
                try:
                    _save_secret(sec)
                except Exception:
                    pass
        return _STATE["secret"]


def public_settings():
    s = dict(settings())
    s["llm_key_set"] = bool(llm_key())
    s["llm_keys_set"] = dict((k, bool(secret().get(v["key"]))) for k, v in LLM_PROVIDERS.items())
    s["llm_providers"] = dict((k, v["title"]) for k, v in LLM_PROVIDERS.items())
    s["sources"] = [{"id": x.get("id"), "title": x.get("title"), "on": bool(x.get("on", True)),
                     "url": x.get("url"), "health": _canary_public(x.get("id"))} for x in sources()]
    s["core"] = CORE_NAME + " " + CORE_VERSION
    s["build"] = CORE_BUILD
    s["paths"] = {"settings": _p("settings.json"), "sources": _p("sources.json"),
                  "override": _p("claude_search_core.py"), "original": _p("claude_search_core.original.py")}
    return s


def update_settings(patch):
    if not isinstance(patch, dict):
        return public_settings()
    with _LOCK:
        s = settings()
        if "llm_provider" in patch and patch["llm_provider"] in LLM_PROVIDERS:
            if patch["llm_provider"] != s.get("llm_provider"):
                s["llm_model"] = ""     # у другого сервиса другие названия моделей
            if patch["llm_provider"] == "nano":
                s["llm_model"] = NANO_MODEL
        for kname in ("openrouter_key", "gemini_key", "llm_key"):
            if kname in patch:
                k = str(patch.pop(kname) or "").strip()
                field = LLM_PROVIDERS[patch.get("llm_provider") or s.get("llm_provider") or "openrouter"]["key"] if kname == "llm_key" else kname
                sec = secret()
                if k:
                    sec[field] = k
                else:
                    sec.pop(field, None)
                _save_secret(sec)       # [FIX-CS-KEY-KEEP-V1]
        src_patch = patch.pop("sources", None)
        for k, v in patch.items():
            if k in DEFAULT_SETTINGS:
                s[k] = v
        _write_json(_p("settings.json"), s)
        if isinstance(src_patch, dict):
            for x in sources():
                if x.get("id") in src_patch:
                    x["on"] = bool(src_patch[x.get("id")])
            _write_json(_p("sources.json"), sources())
    return public_settings()


# ------------------------------------------------------------------------------------------------
#  Журнал (тот же файл, что у прежних ядер: окно «Посмотреть журнал» в настройках его показывает)
# ------------------------------------------------------------------------------------------------
class Log(object):
    def __init__(self, enabled, path):
        self.enabled = bool(enabled and path)
        self.path = path
        self.t0 = time.time()
        self.lines = []
        self.lock = threading.Lock()

    def __call__(self, msg):
        if not self.enabled:
            return
        ms = int((time.time() - self.t0) * 1000)
        ln = "[%s | +%5dмс] %s" % (time.strftime("%H:%M:%S"), ms, msg)
        with self.lock:
            self.lines.append(ln)

    def flush(self):
        if not self.enabled or not self.lines:
            return
        try:
            with self.lock:
                data = "\n".join(self.lines) + "\n"
                self.lines = []
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(data)
        except Exception:
            pass


def _log_path():
    cfg = _STATE.get("engine_cfg") or {}
    if cfg.get("disable_logs") or cfg.get("enable_simple_log") is False:
        return ""
    d = cfg.get("log_dir") or "/storage/emulated/0/scripts/JennyPlayer"
    return os.path.join(d, "omni_simple.log")


# ------------------------------------------------------------------------------------------------
#  Сеть: свой поиск адресов (DoH) и переезды сайтов без потери текста запроса
# ------------------------------------------------------------------------------------------------
_DNS_CACHE = {}
_SSL = {"verified": None, "loose": None}


def _ssl_ctx(verified=True):
    key = "verified" if verified else "loose"
    if _SSL[key] is None:
        if verified:
            ctx = None
            try:
                import certifi  # есть в приложении
                ctx = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                ctx = None
            if ctx is None:
                ctx = ssl.create_default_context()
                if os.path.isdir("/system/etc/security/cacerts"):
                    try:
                        ctx.load_verify_locations(capath="/system/etc/security/cacerts")
                    except Exception:
                        pass
        else:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        _SSL[key] = ctx
    return _SSL[key]


def _doh(host):
    now = time.time()
    c = _DNS_CACHE.get(host)
    if c and now - c[1] < 600:
        return c[0]
    for url in ("https://1.1.1.1/dns-query?name=%s&type=A", "https://8.8.8.8/resolve?name=%s&type=A"):
        try:
            st, body, _ = _raw_request(url % urllib.parse.quote(host), headers={"accept": "application/dns-json"},
                                       timeout=4, resolve=False)
            if st == 200:
                d = json.loads(body.decode("utf-8", "ignore"))
                for a in d.get("Answer") or []:
                    if a.get("type") == 1 and a.get("data"):
                        _DNS_CACHE[host] = (a["data"], now)
                        return a["data"]
        except Exception:
            continue
    return None


def _resolve(host, port, force_doh=False):
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", host or ""):
        return host
    if not force_doh:
        try:
            infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if infos:
                return infos[0][4][0]
        except Exception:
            pass
    return _doh(host)


def _decode_body(r, body):
    enc = (r.getheader("Content-Encoding") or "").lower()
    try:
        if "gzip" in enc:
            return gzip.decompress(body)
        if "deflate" in enc:
            return zlib.decompress(body)
    except Exception:
        pass
    return body


def _raw_request(url, data=None, headers=None, timeout=8, method=None, resolve=True, force_doh=False,
                 verified=True):
    u = urllib.parse.urlsplit(url)
    https = (u.scheme == "https")
    host = u.hostname or ""
    port = u.port or (443 if https else 80)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    if https:
        conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=_ssl_ctx(verified))
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    if resolve:
        ip = _resolve(host, port, force_doh)
        if not ip:
            raise OSError("не удалось узнать адрес сайта %s" % host)
        if ip != host:
            def _cc(addr, timeout=None, source_address=None, _ip=ip, _port=port):
                return socket.create_connection((_ip, _port), timeout)
            conn._create_connection = _cc
    h = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    h.update(headers or {})
    try:
        conn.request(method or ("POST" if data is not None else "GET"), path, body=data, headers=h)
        r = conn.getresponse()
        body = _decode_body(r, r.read())
        return r.status, body, r
    finally:
        try:
            conn.close()
        except Exception:
            pass


def http_fetch(url, data=None, headers=None, timeout=8, force_doh=False, log=None, verified_only=False):
    """GET/POST с переходом по переездам. В отличие от Go-ядер, POST после переезда остаётся POST
    с тем же текстом запроса (именно на этом сломался Knaben)."""
    method = "POST" if data is not None else "GET"
    for _hop in range(5):
        try:
            st, body, r = _raw_request(url, data=data, headers=headers, timeout=timeout, method=method,
                                       force_doh=force_doh)
        except ssl.SSLError:
            if verified_only:
                raise
            st, body, r = _raw_request(url, data=data, headers=headers, timeout=timeout, method=method,
                                       force_doh=force_doh, verified=False)
        if st in (301, 302, 303, 307, 308):
            loc = r.getheader("Location") or ""
            if not loc:
                return st, body, url
            new_url = urllib.parse.urljoin(url, loc)
            if log:
                log("↪️ Сайт переехал: %s → %s (запрос отправлен заново целиком)" % (_host(url), _host(new_url)))
            if st == 303:
                method, data = "GET", None
            url = new_url
            continue
        return st, body, url
    raise OSError("слишком много переездов")


def _host(url):
    try:
        return urllib.parse.urlsplit(url).hostname or url
    except Exception:
        return url


# ------------------------------------------------------------------------------------------------
#  Текст: нормализация, перевод букв, раскладка, сравнение слов
# ------------------------------------------------------------------------------------------------
_RU2LAT = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
           "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
           "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "",
           "э": "e", "ю": "yu", "я": "ya", "і": "i", "ї": "i", "є": "e", "ґ": "g"}
_LAT2RU_MULTI = [("shch", "щ"), ("sch", "щ"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("ch", "ч"), ("sh", "ш"),
                 ("yu", "ю"), ("ya", "я"), ("yo", "ё"), ("ye", "е")]
_LAT2RU_ONE = {"a": "а", "b": "б", "v": "в", "g": "г", "d": "д", "e": "е", "z": "з", "i": "и", "y": "й",
               "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "r": "р", "s": "с", "t": "т",
               "u": "у", "f": "ф", "h": "х", "c": "к", "w": "в", "x": "кс", "q": "к", "j": "дж"}
_EN_KEYS = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`"
_RU_KEYS = "йцукенгшщзхъфывапролджэячсмитьбюё"
_EN2RU = dict(zip(_EN_KEYS, _RU_KEYS))
_RU2EN = dict(zip(_RU_KEYS, _EN_KEYS))
_STOP = set(["the", "a", "an", "of", "and", "in", "on", "by", "to", "for", "feat", "ft", "vs", "и", "в", "на",
             "по", "с", "из", "для", "от", "или", "le", "la", "de", "der", "die", "das"])
# слова-подсказки «что ищем»: в названиях раздач их обычно нет («Vikings S01…», а не «сериал Vikings»),
# поэтому требовать их в названии нельзя — они только подсказывают каталогам и Википедии, что искать
_KIND_WORDS = {"сериал": "series", "сериала": "series", "сериалы": "series", "series": "series", "сезон": "series",
               "season": "series", "фильм": "movie", "фильма": "movie", "фильмы": "movie", "movie": "movie",
               "film": "movie", "мультфильм": "cartoon", "мультик": "cartoon", "мульт": "cartoon",
               "аниме": "anime", "anime": "anime", "альбом": "music", "album": "music", "дискография": "music",
               "discography": "music", "песня": "music", "песню": "music", "трек": "music", "song": "music",
               "track": "music", "музыка": "music", "игра": "game", "игру": "game", "game": "game",
               "книга": "book", "аудиокнига": "book", "audiobook": "book"}
_KIND_WIKI = {"series": "телесериал", "movie": "фильм", "cartoon": "мультфильм", "anime": "аниме", "game": "игра"}
# числа словами ↔ цифрами («фифти» ≈ «fifty» ≈ «50»)
_NUM_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
              "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fifteen": "15",
              "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
              "eighty": "80", "ninety": "90", "hundred": "100"}
_JUNK_RE = re.compile(r"(?i)(\bfitgirl\b|\bхатаб\b|\bxatab\b|\bмеханики\b|\bfb2\b|\bpdf\b|\brtf\b|\bepub\b|\bmobi\b|\bdjvu\b|\bapk\b)")


def has_cyr(s):
    return bool(re.search(r"[а-яё]", s or "", re.I))


# [FIX-CS-RU-DUB-V1] 20.12.2026, пользователь: «что бы я ни качал — ничего не могу найти с русской озвучкой».
# Проверка на телефоне: все скачанные файлы (YIFY, YTS, RCVR, CtrlHD, NIT158) — только с английским звуком,
# а Rutor находил русские раздачи («Пятница / Friday (1995) BDRip», «Торчки / How High … D, P», «Южный парк
# (перевод MTV) [S13]»), но у них 0–4 сида против сотен у английских — сортировка по сидам топила их в конец,
# а с 0 сидов их и вовсе прятала. Русскую раздачу узнаём по кириллице в названии (так подписывают русские
# трекеры) или по пометкам озвучки в латинице.
_RU_DUB = re.compile(r"(?i)(?:\b(?:rus|russian|dub|mvo|dvo|avo)\b)")


def is_ru_release(title):
    t = title or ""
    return has_cyr(t) or bool(_RU_DUB.search(t))


def norm(s):
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"[^\w]+", " ", s, flags=re.U).replace("_", " ")
    return " ".join(s.split())


def ru2lat(s):
    return "".join(_RU2LAT.get(ch, ch) for ch in (s or "").lower())


def lat2ru(s):
    s = (s or "").lower()
    out, i = [], 0
    while i < len(s):
        for a, b in _LAT2RU_MULTI:
            if s.startswith(a, i):
                out.append(b)
                i += len(a)
                break
        else:
            out.append(_LAT2RU_ONE.get(s[i], s[i]))
            i += 1
    return "".join(out)


def swap_layout(s):
    s = s or ""
    if has_cyr(s):
        return "".join(_RU2EN.get(ch, _RU2EN.get(ch.lower(), ch)) for ch in s)
    return "".join(_EN2RU.get(ch, _EN2RU.get(ch.lower(), ch)) for ch in s)


def vowel_ratio(s):
    letters = [c for c in (s or "").lower() if c.isalpha()]
    if not letters:
        return 1.0
    v = sum(1 for c in letters if c in "aeiouyаеёиоуыэюя")
    return float(v) / len(letters)


def latin_tokens(s):
    return [t for t in norm(ru2lat(norm(s))).split() if t]


def skeleton(w):
    w = w.lower()
    # звучание: немецкое «st/sch» ≈ русское «шт», «ei/ey/ay» ≈ «ай» (Rammstein ≈ раммштайн), c/k, ph/f, w/v…
    for a, b in (("sch", "sh"), ("sht", "st"), ("ck", "k"), ("ph", "f"), ("kh", "h"), ("ce", "se"), ("ci", "si"),
                 ("cy", "si"), ("c", "k"), ("q", "k"),
                 ("w", "v"), ("x", "ks"), ("ee", "i"), ("oo", "u"), ("ou", "u"), ("ey", "ai"), ("ay", "ai"),
                 ("ei", "ai"), ("y", "i"), ("j", "i")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


_NUM_SK = {}


def numval(w):
    if w.isdigit():
        return w
    if not _NUM_SK:
        for k, v in _NUM_WORDS.items():
            _NUM_SK[skeleton(k)] = v
    return _NUM_SK.get(skeleton(w))


_KIND_LAT = set()


def kind_lat():
    if not _KIND_LAT:
        for k in _KIND_WORDS:
            _KIND_LAT.add(norm(ru2lat(k)))
    return _KIND_LAT


def strip_kind(q):
    """«сериал викенги» → («викенги», "series")."""
    words, kind, rest = (q or "").split(), "", []
    for w in words:
        k = _KIND_WORDS.get(norm(w))
        if k and len(words) > 1:
            kind = kind or k
        else:
            rest.append(w)
    return " ".join(rest), kind


def dl(a, b, cap=3):
    """Расстояние Дамерау–Левенштейна (сколько правок букв нужно), с ранним выходом."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > cap:
        return cap + 1
    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        best = cur[0]
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
            if v < best:
                best = v
        if best > cap:
            return cap + 1
        prev2, prev = prev, cur
    return prev[lb]


def word_match(q, t):
    """Насколько слово запроса q совпадает со словом названия t: 1.0 — точно, 0.85 — почти, 0 — нет."""
    if q == t:
        return 1.0
    if len(q) >= 4 and t.startswith(q):
        return 0.9
    if q.isdigit() or t.isdigit() or numval(q):
        nq, nt = numval(q), numval(t)
        return 0.95 if (nq and nq == nt) else 0.0
    if len(q) >= 4:
        lim = 1 if len(q) < 8 else 2
        if dl(q, t, lim) <= lim:
            return 0.85
        sq, st = skeleton(q), skeleton(t)
        if len(sq) >= 3 and (sq == st or (len(sq) >= 5 and dl(sq, st, 1) <= 1)):
            return 0.8
    return 0.0


def coverage(variant_tokens, title_tokens):
    """Доля слов варианта, найденных в названии, и какие именно совпали."""
    kl = kind_lat()
    vt = [w for w in variant_tokens if w not in _STOP and w not in kl and len(w) >= 2] or list(variant_tokens)
    if not vt:
        return 0.0, []
    tset = list(set(title_tokens))
    got, hits = 0.0, []
    for w in vt:
        best, bw = 0.0, ""
        for t in tset:
            m = word_match(w, t)
            if m > best:
                best, bw = m, t
                if m == 1.0:
                    break
        if best > 0:
            got += best
            hits.append(w if bw == w else "%s≈%s" % (w, bw))
    return got / len(vt), hits


# ------------------------------------------------------------------------------------------------
#  Свой словарь опечаток (учится на названиях найденных раздач и каталогов)
# ------------------------------------------------------------------------------------------------
def _vocab():
    with _LOCK:
        if _STATE["vocab"] is None:
            v = _read_json(_p("vocab.json"), {})
            _STATE["vocab"] = v if isinstance(v, dict) else {}
        return _STATE["vocab"]


def vocab_learn(texts):
    v = _vocab()
    with _LOCK:
        for s in texts:
            for w in latin_tokens(s):
                if 3 <= len(w) <= 20 and not w.isdigit():
                    v[w] = v.get(w, 0) + 1
        if len(v) > 30000:
            for w, _c in sorted(v.items(), key=lambda kv: kv[1])[:len(v) - 25000]:
                v.pop(w, None)
        _STATE["vocab_dirty"] += 1
        _STATE["vocab_index"] = None


def vocab_save():
    with _LOCK:
        if _STATE["vocab_dirty"]:
            _write_json(_p("vocab.json"), _vocab())
            _STATE["vocab_dirty"] = 0


def _deletes1(w):
    return set(w[:i] + w[i + 1:] for i in range(len(w)))


def vocab_correct(word):
    v = _vocab()
    # слова-подсказки («игра», «мультик») и числа не «исправляем» — иначе «игра» становилась «игла»
    if len(word) < 5 or word.isdigit() or word in v or word in kind_lat() or numval(word):
        return None
    with _LOCK:
        idx = _STATE["vocab_index"]
        if idx is None:
            idx = {}
            for w in v:
                if 4 <= len(w) <= 16:
                    for d in _deletes1(w) | set([w]):
                        idx.setdefault(d, []).append(w)
            _STATE["vocab_index"] = idx
    cand = set()
    for d in _deletes1(word) | set([word]):
        for w in idx.get(d, ()):
            cand.add(w)
    best, bc = None, 0
    for w in cand:
        if dl(word, w, 1) <= 1 and v.get(w, 0) >= 5 and v.get(w, 0) > bc:
            best, bc = w, v[w]
    return best


# ------------------------------------------------------------------------------------------------
#  Сайты с раздачами
# ------------------------------------------------------------------------------------------------
def _size_to_bytes(num, unit):
    try:
        val = float(str(num).replace(",", "."))
    except Exception:
        return 0
    u = (unit or "").upper().replace("И", "").replace("I", "")
    mul = {"B": 1, "Б": 1, "KB": 1024, "КБ": 1024, "MB": 1024 ** 2, "МБ": 1024 ** 2, "GB": 1024 ** 3, "ГБ": 1024 ** 3,
           "TB": 1024 ** 4, "ТБ": 1024 ** 4, "KIB": 1024, "MIB": 1024 ** 2, "GIB": 1024 ** 3, "TIB": 1024 ** 4}
    u2 = (unit or "").upper()
    return int(val * mul.get(u2, mul.get(u, 1)))


def _human(n):
    n = float(n or 0)
    for u in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or u == "ТБ":
            return ("%.0f %s" % (n, u)) if u == "Б" else ("%.1f %s" % (n, u))
        n /= 1024.0
    return "%.1f ТБ" % n


def _clean_title(t):
    t = _html.unescape(re.sub(r"<[^>]+>", "", t or ""))
    return " ".join(t.split())


def _item(title, ih, size, seeds, peers, source, category=""):
    ih = (ih or "").lower().strip()
    if not re.match(r"^[0-9a-f]{40}$", ih) or ih == "0" * 40:
        return None
    title = _clean_title(title)
    if not title:
        return None
    try:
        seeds = int(str(seeds).replace(",", "").strip() or 0)
    except Exception:
        seeds = 0
    try:
        peers = int(str(peers).replace(",", "").strip() or 0)
    except Exception:
        peers = 0
    return {"title": title, "info_hash": ih, "size_bytes": int(size or 0), "seeders": seeds, "peers": peers,
            "source": source, "category": category or ""}


def _ok(st, url):
    """Сайт ответил ошибкой (429 «слишком часто», 403, 5xx…) — это НЕ «ничего не нашлось»."""
    if st != 200:
        raise OSError("сайт %s ответил кодом %s%s" % (_host(url), st, " (слишком частые запросы)" if st == 429 else ""))


def _q(url_tpl, q, path=False):
    enc = urllib.parse.quote(q) if path else urllib.parse.quote_plus(q)
    return url_tpl.replace("{q}", enc)


def ix_knaben(src, q, log, timeout):
    body = json.dumps({"query": q, "size": 80, "order_by": "seeders", "order_direction": "desc",
                       "hide_unsafe": True, "hide_xxx": True}).encode("utf-8")
    st, data, _ = http_fetch(src["url"], data=body, headers={"Content-Type": "application/json"}, timeout=timeout,
                             log=log)
    _ok(st, src["url"])
    d = json.loads(data.decode("utf-8", "ignore"))
    out = []
    for h in d.get("hits") or []:
        ih = h.get("hash") or ""
        if not ih:
            m = re.search(r"btih:([0-9a-fA-F]{40})", h.get("magnetUrl") or "")
            ih = m.group(1) if m else ""
        it = _item(h.get("title"), ih, h.get("bytes"), h.get("seeders"), h.get("peers"), src["title"], h.get("category"))
        if it:
            out.append(it)
    return out


def ix_apibay(src, q, log, timeout):
    st, data, _ = http_fetch(_q(src["url"], q), timeout=timeout, log=log)
    _ok(st, src["url"])
    out = []
    for h in json.loads(data.decode("utf-8", "ignore")) or []:
        it = _item(h.get("name"), h.get("info_hash"), h.get("size"), h.get("seeders"), h.get("leechers"),
                   src["title"], h.get("category"))
        if it:
            out.append(it)
    return out


_RUTOR_ROW = re.compile(r'(?s)<tr class="(?:gai|tum)">(.*?)</tr>')


def _rutor_parse(txt, src):
    out = []
    for row in _RUTOR_ROW.findall(txt):
        row = row.replace("&nbsp;", " ").replace("&#160;", " ")
        mm = re.search(r'(?i)href="magnet:\?xt=urn:btih:([a-f0-9]{40})', row)
        mt = re.search(r'(?s)<a[^>]+href="/torrent/[^"]+"[^>]*>(.*?)</a>', row)
        if not mm or not mt:
            continue
        ms = re.search(r"(?i)([0-9]+(?:[.,][0-9]+)?)\s*(GB|MB|KB|TB|ГБ|МБ|КБ|ТБ)", row)
        sd = re.search(r'(?s)class="green"[^>]*>.*?([0-9]+)', row)
        pr = re.search(r'(?s)class="red"[^>]*>.*?([0-9]+)', row)
        it = _item(mt.group(1), mm.group(1), _size_to_bytes(ms.group(1), ms.group(2)) if ms else 0,
                   sd.group(1) if sd else 0, pr.group(1) if pr else 0, src["title"])
        if it:
            out.append(it)
    return out


def ix_rutor(src, q, log, timeout):
    st, data, _ = http_fetch(_q(src["url"], q, path=True), timeout=timeout, force_doh=bool(src.get("doh")), log=log)
    _ok(st, src["url"])
    out = _rutor_parse(data.decode("utf-8", "replace"), src)
    if len(out) < 3 and src.get("deep_url") and len(q) >= 4:
        try:
            st2, data2, _ = http_fetch(_q(src["deep_url"], q, path=True), timeout=timeout,
                                       force_doh=bool(src.get("doh")), log=log)
            seen = set(x["info_hash"] for x in out)
            for it in _rutor_parse(data2.decode("utf-8", "replace"), src):
                if it["info_hash"] not in seen:
                    it["category"] = "tracklist"
                    out.append(it)
        except Exception:
            pass
    return out


def ix_bitsearch(src, q, log, timeout):
    st, data, _ = http_fetch(_q(src["url"], q), timeout=timeout, log=log)
    _ok(st, src["url"])
    txt = data.decode("utf-8", "replace")
    out = []
    for card in re.split(r'<div class="torrent-result-card', txt)[1:]:
        mt = re.search(r'(?s)<a href="/torrent/[^"]*"[^>]*>(.*?)</a>', card)
        mh = re.search(r"/download/torrent/([0-9A-Fa-f]{40})", card) or re.search(r"btih:([0-9A-Fa-f]{40})", card)
        if not mt or not mh:
            continue
        ms = re.search(r"<span>\s*([0-9.,]+)\s*(B|KB|MB|GB|TB)\s*</span>", card)
        sd = re.search(r'data-swarm-field="seeders">\s*([0-9,]+)', card)
        pr = re.search(r'data-swarm-field="leechers">\s*([0-9,]+)', card)
        it = _item(mt.group(1), mh.group(1), _size_to_bytes(ms.group(1), ms.group(2)) if ms else 0,
                   sd.group(1) if sd else 0, pr.group(1) if pr else 0, src["title"])
        if it:
            out.append(it)
    return out


def ix_nyaa(src, q, log, timeout):
    st, data, _ = http_fetch(_q(src["url"], q), timeout=timeout, log=log)
    _ok(st, src["url"])
    txt = data.decode("utf-8", "replace")
    out = []
    for item in re.findall(r"(?s)<item>(.*?)</item>", txt):
        def g(tag):
            m = re.search(r"(?s)<%s>(.*?)</%s>" % (tag, tag), item)
            return m.group(1).strip() if m else ""
        ms = re.match(r"([0-9.,]+)\s*([KMGT]?i?B)", g("nyaa:size"))
        it = _item(g("title"), g("nyaa:infoHash"), _size_to_bytes(ms.group(1), ms.group(2)) if ms else 0,
                   g("nyaa:seeders"), g("nyaa:leechers"), src["title"], g("nyaa:category"))
        if it:
            out.append(it)
    return out


def ix_tcsv(src, q, log, timeout):
    st, data, _ = http_fetch(_q(src["url"], q), timeout=timeout, log=log)
    _ok(st, src["url"])
    d = json.loads(data.decode("utf-8", "ignore"))
    out = []
    for h in d.get("torrents") or []:
        it = _item(h.get("name"), h.get("infohash"), h.get("size_bytes"), h.get("seeders"), h.get("leechers"),
                   src["title"])
        if it:
            out.append(it)
    return out


INDEXERS = {"knaben": ix_knaben, "apibay": ix_apibay, "rutor": ix_rutor, "bitsearch": ix_bitsearch,
            "nyaa": ix_nyaa, "tcsv": ix_tcsv}


def run_indexer(src, q, log, timeout):
    fn = INDEXERS.get(src.get("kind"))
    if not fn:
        return [], "нет разборщика для вида «%s»" % src.get("kind")
    t0 = time.time()
    # [FIX-CS-JUNK-GUESS-V1] Torrents-CSV отвечал 500 на «(» и «&» («Ray Parker Jr. Ghostbusters (From»)
    q = " ".join(re.sub(r"[()\[\]{}&|!\"<>^~*]", " ", q or "").split()) or q
    try:
        res = fn(src, q, log, timeout)
        res = [x for x in res if not _JUNK_RE.search(x["title"])]
        log("   🌐 %s по «%s»: %d раздач за %d мс" % (src["title"], q, len(res), int((time.time() - t0) * 1000)))
        return res, ""
    except Exception as e:
        log("   ⚠️ %s по «%s»: ошибка — %s" % (src["title"], q, str(e)[:160]))
        return [], str(e)[:160]


# ------------------------------------------------------------------------------------------------
#  Проверка честности сайтов («канарейка»)
# ------------------------------------------------------------------------------------------------
def _canary_public(sid):
    c = _STATE["canary"].get(sid)
    if not c:
        return {"state": "unknown"}
    return {"state": c["state"], "ago_s": int(time.time() - c["ts"]), "note": c.get("note", "")}


def canary_check(src, log, timeout, force=False):
    sid = src.get("id")
    s = settings()
    c = _STATE["canary"].get(sid)
    if c and not force and time.time() - c["ts"] < float(s.get("canary_minutes", 15)) * 60:
        return c["state"]
    junk = "zqxj" + "".join(random.choice("vkwqpfh") for _ in range(6))
    res, err = run_indexer(src, junk, log, timeout)
    if err:
        state, note = "down", "не отвечает: " + err
    elif len(res) >= 2:
        state, note = "broken", "на бессмыслицу «%s» прислал %d раздач — выдача не по запросу" % (junk, len(res))
    else:
        state, note = "ok", "честно ответил «ничего» на бессмыслицу"
    _STATE["canary"][sid] = {"state": state, "ts": time.time(), "note": note}
    log("🐤 Проверка честности %s: %s" % (src["title"], {"ok": "✅ честный", "broken": "❌ СЛОМАН", "down": "⚠️ недоступен"}[state] + " — " + note))
    return state


# ------------------------------------------------------------------------------------------------
#  Каталоги: правильные названия по кривому запросу
# ------------------------------------------------------------------------------------------------
def _sim(query, cand):
    """Похожесть кандидата на запрос (0..1) — по словам, в латинице."""
    qt, ct = latin_tokens(query), latin_tokens(cand)
    if not qt or not ct:
        return 0.0
    a, _ = coverage(qt, ct)
    b, _ = coverage(ct, qt)
    return 0.65 * a + 0.35 * b


def _json_get(url, log, timeout=6, headers=None):
    st, data, _ = http_fetch(url, timeout=timeout, headers=headers, log=log)
    if st != 200:
        raise OSError("ответ %s" % st)
    return json.loads(data.decode("utf-8", "ignore"))


def _cat_clean(t):
    """[FIX-CS-JUNK-GUESS-V1] Название из каталога — без хвостов: «(Original Motion Picture Soundtrack)», «(From»,
    «(Instrumental Version)», «- Single», «[Remastered]»."""
    t = re.sub(r"\s*[\(\[][^\)\]]*([\)\]]|$)", " ", str(t or ""))
    t = re.sub(r"(?i)\s+-\s+(single|ep|remaster(ed)?( \d{4})?)\s*$", "", t)
    return " ".join(t.split()).strip(" -—:")


def _cat_pair(q, art, name):
    """[FIX-CS-JUNK-GUESS-V1] «исполнитель + альбом/трек» из каталога, но без мусора:
    • альбом уже начинается с имени исполнителя → не повторять («The Simpsons The Simpsons Sing The Blues»);
    • с запросом совпало только название песни, а исполнитель случайный («spaross Симпсоны», «холли ветролов
      Симпсоны») → не брать: сам запрос и так ищется."""
    art, name = _cat_clean(art), _cat_clean(name)
    if not art or not name:
        return ""
    if _sim(q, name) >= 0.8 and _sim(q, art) < 0.5:
        return ""
    if (" " + " ".join(latin_tokens(art)) + " ") in (" " + " ".join(latin_tokens(name)) + " "):
        return name                     # имя исполнителя уже есть в названии альбома — не повторять
    return art + " " + name


def cat_deezer(q, log):
    d = _json_get("https://api.deezer.com/search?limit=10&q=" + urllib.parse.quote_plus(q), log)
    out = []
    for x in d.get("data") or []:
        art = (x.get("artist") or {}).get("name") or ""
        if art:
            out.append(_cat_clean(art))
        for nm in ((x.get("album") or {}).get("title"), x.get("title")):
            pr = _cat_pair(q, art, nm)
            if pr:
                out.append(pr)
    return [o for o in out if o]


def cat_itunes(q, log):
    d = _json_get("https://itunes.apple.com/search?media=music&limit=10&term=" + urllib.parse.quote_plus(q), log)
    out = []
    for x in d.get("results") or []:
        art = x.get("artistName") or ""
        if art:
            out.append(_cat_clean(art))
        pr = _cat_pair(q, art, x.get("collectionName"))
        if pr:
            out.append(pr)
    return [o for o in out if o]


def cat_musicbrainz(q, log):
    # [FIX-CS-JUNK-GUESS-V1] MusicBrainz отвечал 503 («занят», ограничение 1 запрос/с на адрес) почти на каждый
    # поиск — после 503 отдыхает 10 минут
    if _STATE.get("mb_rest", 0) > time.time():
        return []
    try:
        return _cat_musicbrainz(q, log)
    except OSError as e:
        if "503" in str(e) or "429" in str(e):
            _STATE["mb_rest"] = time.time() + 600
            raise OSError("%s — отдыхает 10 мин" % e)
        raise


def _cat_musicbrainz(q, log):
    d = _json_get("https://musicbrainz.org/ws/2/artist/?fmt=json&limit=5&query=" + urllib.parse.quote_plus(q), log,
                  headers={"User-Agent": "JennySearch/5.2 (music player)"})
    out = []
    for a in d.get("artists") or []:
        if int(a.get("score") or 0) >= 80 and a.get("name"):
            out.append(a["name"])
            for al in a.get("aliases") or []:
                if al.get("name"):
                    out.append(al["name"])
    return out


def cat_shikimori(q, log):
    d = _json_get("https://shikimori.io/api/animes?limit=5&search=" + urllib.parse.quote(q), log,
                  headers={"User-Agent": "JennySearch/5.2"})
    out = []
    for a in d or []:
        for k in ("name", "russian"):
            if a.get(k):
                out.append(a[k])
    return out


def cat_anilist(q, log):
    gql = {"query": "query($s:String){Page(perPage:5){media(search:$s,type:ANIME){title{romaji english}synonyms}}}",
           "variables": {"s": q}}
    st, data, _ = http_fetch("https://graphql.anilist.co", data=json.dumps(gql).encode("utf-8"),
                             headers={"Content-Type": "application/json", "Accept": "application/json"}, timeout=6, log=log)
    d = json.loads(data.decode("utf-8", "ignore"))
    out = []
    for m in (((d.get("data") or {}).get("Page") or {}).get("media") or []):
        t = m.get("title") or {}
        for k in ("english", "romaji"):
            if t.get(k):
                out.append(t[k])
    return out


def cat_wikipedia(q, log, kind=""):
    lang = "ru" if has_cyr(q) else "en"
    hint = _KIND_WIKI.get(kind, "") if lang == "ru" else ({"series": "TV series", "movie": "film"}.get(kind, ""))

    def _srch(text):
        return _json_get("https://%s.wikipedia.org/w/api.php?action=query&format=json&list=search&srlimit=3"
                         "&srinfo=suggestion&srsearch=%s" % (lang, urllib.parse.quote_plus(text)), log,
                         headers={"User-Agent": "JennySearch/5.2"})
    d = _srch((q + " " + hint).strip())
    titles = [x.get("title") for x in ((d.get("query") or {}).get("search") or []) if x.get("title")]
    sug = ((d.get("query") or {}).get("searchinfo") or {}).get("suggestion") or ""
    if sug:
        # Википедия сама исправила опечатку («викенги» → «викинги») — ищем ещё раз по исправленному
        sug_core = " ".join(w for w in sug.split() if w.lower() != hint.lower())
        log("   📖 Википедия предлагает исправление: «%s» → «%s»" % (q, sug_core))
        d2 = _srch(sug)
        t2 = [x.get("title") for x in ((d2.get("query") or {}).get("search") or []) if x.get("title")]
        titles = t2 + [t for t in titles if t not in t2]
        _WIKI_SUG[q] = sug_core
    out = []
    for t in titles:
        out.append(re.sub(r"\s*\(.*?\)\s*$", "", t))
    if lang == "ru" and titles:
        try:
            d2 = _json_get("https://ru.wikipedia.org/w/api.php?action=query&format=json&prop=langlinks&lllang=en&titles=%s"
                           % urllib.parse.quote("|".join(titles[:3])), log, headers={"User-Agent": "JennySearch/5.2"})
            for pg in ((d2.get("query") or {}).get("pages") or {}).values():
                for ll in pg.get("langlinks") or []:
                    if ll.get("*"):
                        out.append(re.sub(r"\s*\(.*?\)\s*$", "", ll["*"]))
        except Exception:
            pass
    return out


_WIKI_SUG = {}

CATALOGS = [("Deezer", cat_deezer, "use_music_catalogs"), ("iTunes", cat_itunes, "use_music_catalogs"),
            ("MusicBrainz", cat_musicbrainz, "use_music_catalogs"), ("Shikimori", cat_shikimori, "use_anime_catalogs"),
            ("AniList", cat_anilist, "use_anime_catalogs"), ("Википедия", cat_wikipedia, "use_wikipedia")]


# ------------------------------------------------------------------------------------------------
#  Языковая модель через OpenRouter
# ------------------------------------------------------------------------------------------------
LLM_PROMPT = (
    "You help a BitTorrent search engine inside a music/video player. The user typed a query that may contain "
    "typos, the wrong keyboard layout, transliteration, slang, or a free-form description (in any language). "
    "Work out what they most likely want and reply with ONLY a JSON object, no other text:\n"
    "{\"kind\": \"music|movie|series|anime|game|book|software|other\", "
    "\"queries\": [up to 4 short search strings written the way torrent titles usually are, most likely first: "
    "canonical artist/album/track or title names in their original or English form, add a year only if sure], "
    "\"explain\": \"one short sentence in Russian: what you think the user wants\"}\n"
    "If the query is meaningless, return {\"kind\":\"other\",\"queries\":[],\"explain\":\"…\"}.\n"
    # [FIX-CS-ASSIST-BRACKETS-V1] трекеры хранят раздачи целиком: сезон, альбом, саундтрек — не серию и не песню
    "Torrents are whole releases: a series episode lives inside a season pack (\"<Title> S04\"), a song inside "
    "its album or the film's soundtrack. Name the release, not the episode/scene/song description. If you are "
    "unsure which season or album, give the plain series/artist title. Recent searches of this user may be given "
    "as context — use them to understand follow-ups.")


def looks_like_description(q):
    words = norm(q).split()
    if len(words) >= 5:
        return True
    return bool(re.search(r"(?i)\b(тот|та|то|где|который|которая|из фильма|из игры|из сериала|песня про|трек про|"
                          r"как называется|что за|that song|the one|from the movie|song about)\b", q or ""))


# Куда отправлять вопрос модели. У обоих один и тот же формат запроса (как у OpenAI):
#   OpenRouter — сотни моделей по одному ключу (среди них есть бесплатные, с пометкой :free);
#   Google AI Studio (Gemini) — ключ бесплатно на aistudio.google.com, бесплатный запас запросов в день.
LLM_PROVIDERS = {
    "openrouter": {"title": "OpenRouter", "chat": "https://openrouter.ai/api/v1/chat/completions",
                   "models": "https://openrouter.ai/api/v1/models", "key": "openrouter_key"},
    "gemini": {"title": "Google AI Studio (Gemini)",
               "chat": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               "models": "https://generativelanguage.googleapis.com/v1beta/openai/models", "key": "gemini_key"},
    # [FIX-NANO-AI-V1] Gemini Nano — ИИ Google в самом телефоне (служба AICore): без интернета, ключа и VPN,
    # но есть не на всех телефонах. Вопрос задаёт загрузчик через Android (NANO["ask"]), здесь только формат.
    "nano": {"title": "Gemini Nano (в телефоне)", "chat": None, "models": None, "key": "nano_key"},
}
NANO = {"ask": None, "status": None}     # заполняет claude_search_loader.py (вызов NanoAiV1.java)
NANO_MODEL = "gemini-nano"


def llm_provider():
    p = settings().get("llm_provider") or "openrouter"
    return p if p in LLM_PROVIDERS else "openrouter"


def llm_key():
    if llm_provider() == "nano":
        return "в телефоне" if NANO.get("ask") else ""      # ключ не нужен
    return secret().get(LLM_PROVIDERS[llm_provider()]["key"]) or ""


def llm_ready():
    return bool(llm_key() and settings().get("llm_model"))


# [FIX-CS-COST-V1] 20.12.2026: показывать цену запроса — только настоящую, как её посчитал OpenRouter (поле
# usage.cost в его ответе, в долларах). Своих оценок по прайсу нет: если хоть один ответ пришёл без цены
# (Gemini, модель в телефоне, OpenRouter не прислал) — цена не показывается вовсе.
_COST = threading.local()


def cost_begin():
    _COST.items = []


def cost_end():
    """Сумма настоящих цен всех ответов модели с cost_begin() в этом потоке; None — если хоть одной цены нет."""
    items = getattr(_COST, "items", None)
    _COST.items = None
    if not items or any(c is None for c in items):
        return None
    return round(sum(items), 10)


def _cost_note(c):
    items = getattr(_COST, "items", None)
    if items is not None:
        try:
            items.append(float(c) if c is not None else None)
        except (TypeError, ValueError):
            items.append(None)


def _llm_chat(messages, model=None, timeout=20):
    """Один вопрос модели (OpenRouter / Google / в телефоне). Возвращает (текст ответа, модель, размышления, конец)."""
    prov = LLM_PROVIDERS[llm_provider()]
    if llm_provider() == "nano":
        ask = NANO.get("ask")
        if not ask:
            raise OSError("Gemini Nano доступен только в самом плеере на телефоне")
        flat = "\n\n".join(str(m.get("content") or "") for m in messages)
        out = _llm_text(ask(flat, int(max(5, timeout) * 1000)))
        _cost_note(None)            # [FIX-CS-COST-V1] в телефоне цены нет — не показываем
        return out, NANO_MODEL, "", ""
    key = llm_key()
    model = model or settings().get("llm_model") or ""
    if not key:
        raise OSError("нет ключа %s" % prov["title"])
    if not model:
        raise OSError("не выбрана модель")
    if llm_provider() == "gemini":
        return _gemini_grounded(messages, model, key, timeout)
    # [FIX-LLM-EMPTY-ANSWER-V1] На телефоне (19.12.2026) nvidia/nemotron-3.5-super-vl:free ответил пусто:
    # «думающие» модели тратят весь запас слов (было max_tokens 400) на размышления, а сам ответ — пустой.
    # Теперь запас больше, у OpenRouter просим думать поменьше, а если ответ всё же пуст — ищем
    # названия в размышлениях; непонятный ответ пишется в журнал как есть.
    req = {"model": model, "temperature": 0.2, "max_tokens": 1500, "messages": messages}
    if llm_provider() == "openrouter":
        req["reasoning"] = {"effort": "low", "exclude": False}
        req["usage"] = {"include": True}        # [FIX-CS-COST-V1] пусть OpenRouter пришлёт настоящую цену ответа
    body = json.dumps(req).encode("utf-8")
    st, data, _ = http_fetch(prov["chat"], data=body, timeout=timeout,
                             headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                             verified_only=True)
    d = json.loads(data.decode("utf-8", "ignore") or "{}")
    if st != 200:
        err = (d.get("error") if isinstance(d, dict) else None) or {}
        if isinstance(d, list) and d:
            err = (d[0] or {}).get("error") or {}
        raise OSError("%s ответил %s: %s" % (prov["title"], st, (err.get("message") if isinstance(err, dict) else err) or ""))
    _cost_note(((d.get("usage") or {}).get("cost")) if isinstance(d, dict) and isinstance(d.get("usage"), dict) else None)
    ch = ((d.get("choices") or [{}])[0]) if isinstance(d, dict) else {}
    msg = ch.get("message") or {}
    reasoning = _llm_text(msg.get("reasoning")) or _llm_text(msg.get("reasoning_content"))
    return _llm_text(msg.get("content")), model, reasoning, ch.get("finish_reason") or ""


def _fmt_cost(c):
    return ("%.8f" % c).rstrip("0").rstrip(".") if c else "0"


_DESCR_WORDS = set("где когда который которая которое которые которой котором которую как про из сцена сцене серия серию "
                   "серии эпизод эпизоде песня песню песни трек музыка музыку мелодия мелодию фильм фильме мультик "
                   "мультфильм сериал сериале там тот та тип мужик парень девушка герой поёт поет играет звучит".split())


def is_description(q):
    """[FIX-CS-ONE-SEARCH-V1] запрос похож на описание своими словами («а серию где рик превратился в огурец?»),
    а не на название — такой поиск понимаем так же, как кнопка «Помочь найти»."""
    w = re.findall(r"[а-яёa-z0-9]+", str(q or "").lower())
    return has_cyr(q) and len(w) >= 3 and any(x in _DESCR_WORDS for x in w)


def _gemini_grounded(messages, model, key, timeout):
    """[FIX-CS-GEMINI-GOOGLE-V1] Пользователь (20.12.2026): «пусть ищет всегда». Gemini перед ответом сама ищет в Google
    (инструмент google_search) — так она находит мелочи вроде «серия, где Бендер купил отмычку за 300». Это родной
    способ Google (generateContent), похожий на OpenAI вход google_search не понимает. Если Google откажет в поиске
    (запас кончился, модель не умеет) — тот же вопрос без поиска."""
    sys_t = "\n\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
    contents = []
    for m in messages:
        if m.get("role") == "system":
            continue
        contents.append({"role": "model" if m.get("role") == "assistant" else "user",
                         "parts": [{"text": str(m.get("content") or "")}]})
    mid = model[len("models/"):] if model.startswith("models/") else model
    url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % urllib.parse.quote(mid)

    def call(with_search):
        req = {"contents": contents, "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500}}
        if sys_t:
            req["systemInstruction"] = {"parts": [{"text": sys_t}]}
        if with_search:
            req["tools"] = [{"google_search": {}}]
        st, data, _ = http_fetch(url, data=json.dumps(req).encode("utf-8"), timeout=timeout, verified_only=True,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
        d = json.loads(data.decode("utf-8", "ignore") or "{}")
        if isinstance(d, list) and d:
            d = d[0]
        return st, d if isinstance(d, dict) else {}

    st, d = call(True)
    searched = st == 200
    if st != 200 and st not in (401, 403) and st != 429:
        st, d = call(False)
    if st != 200:
        err = d.get("error") or {}
        raise OSError("Google AI Studio (Gemini) ответил %s: %s" % (st, (err.get("message") if isinstance(err, dict) else err) or ""))
    cand = (d.get("candidates") or [{}])[0]
    parts = ((cand.get("content") or {}).get("parts") or [])
    txt = "".join(str(p.get("text") or "") for p in parts if not p.get("thought"))
    gm = cand.get("groundingMetadata") or {}
    _STATE["gemini_last_search"] = {"t": time.time(), "searched": searched,
                                    "queries": list(gm.get("webSearchQueries") or [])[:5]}
    _cost_note(None)       # Google цену в ответе не присылает — не показываем
    return txt, model, "", str(cand.get("finishReason") or "").lower()


def llm_ask(q, log, model=None, timeout=20, total=None):
    if llm_provider() == "nano":
        return _nano_ask(q, log, timeout)
    # [FIX-CS-ONE-SEARCH-V1] пользователь (20.12.2026): «надо объединять просто поиск с кнопкой помочь найти» — в журнале
    # обычный поиск «а серию где рик превратился в огурец?» спросил модель по старой инструкции (несколько вариантов,
    # без Википедии), а «Помочь найти» на тот же текст ответил точно. Описание теперь идёт тем же путём, что и кнопка;
    # её ответ (что это и цена) уходит в окно, и кнопка сразу становится «Не то».
    if model is None and total and is_description(q):
        t0 = time.time()
        try:
            a = assist(q, [], log=log, budget=max(5.0, total), from_search=True)
        except LookupError:
            raise OSError("ИИ не подключён")
        qs = [a["query"]] if a.get("query") else []
        if log:
            log("🤖 Модель %s за %d мс%s (как «Помочь найти»): %s → %s" % (
                a.get("model"), int((time.time() - t0) * 1000),
                (", цена $%s" % _fmt_cost(a["cost"])) if a.get("cost") is not None else "", a.get("what") or "", qs))
        return {"kind": a.get("kind") or "", "queries": qs, "explain": a.get("what") or "", "model": a.get("model"),
                "cost": a.get("cost"),
                "assist": {"text": q, "query": a.get("query") or "", "what": a.get("what") or "", "cost": a.get("cost"),
                           "model": a.get("model")}}
    t0 = time.time()
    cost_begin()                   # [FIX-CS-COST-V1]
    ctx = hist_context(6)          # [FIX-CS-HISTORY-V1]
    msgs = [{"role": "system", "content": LLM_PROMPT},
            {"role": "user", "content": (("Recent searches (context):\n" + ctx + "\n\nQuery: ") if ctx else "") + q}]
    txt, fin = "", ""
    if model is None and total:
        # [FIX-ASSIST-FIND-V2] в поиске: занятая модель (429) — сразу пробуем другую бесплатную, пока есть время
        def _p(t):
            r = _llm_json(t)
            return r if r.get("queries") else None
        try:
            res, model = _chat_with_fallback(msgs, log=log, total_s=total, parse=_p)
        except OSError:
            raise
    else:
        txt, model, reasoning, fin = _llm_chat(msgs, model=model, timeout=timeout)
        res = _llm_json(txt)
        if not res.get("queries") and reasoning:
            r2 = _llm_json(reasoning)
            if r2.get("queries"):
                res = r2
    qs = [str(x).strip() for x in (res.get("queries") or []) if str(x).strip()][:4]
    cost = cost_end()
    if log:
        log("🤖 Модель %s за %d мс%s: %s → %s" % (model, int((time.time() - t0) * 1000),
            (", цена $%s" % _fmt_cost(cost)) if cost is not None else "", res.get("explain") or "", qs))
        if not qs:
            log("   🤖 ответ без названий (%s): %s" % (fin or "?", (txt or "— пусто —")[:300].replace("\n", " ")))
    return {"kind": res.get("kind") or "", "queries": qs, "explain": res.get("explain") or "", "model": model,
            "cost": cost}


# ------------------------------------------------------------------------------------------------
#  [FIX-ASSIST-FIND-V1] «🔎 Помочь найти» — кнопка под поиском торрентов (просьба пользователя 19.12.2026):
#  человек пишет как может («музыка из фильма сорвиголова»), модель по жёсткой инструкции отвечает ОДНОЙ
#  строкой для поиска, плеер сразу вставляет её в поиск. «🙅 Не то» — модель получает список отвергнутых
#  ответов и предлагает другой.
# ------------------------------------------------------------------------------------------------
# [FIX-CS-ASSIST-BRACKETS-V2] Пользователь (20.12.2026) о первом варианте: «смотри сериал целиком — это вообще
# не то… весь смысл в том, чтобы она именно поняла, что я хочу найти». Поэтому: ИИ ОБЯЗАН назвать одну конкретную
# вещь (фильм, серию, песню) и раздачу, где она лежит; никаких «смотри всё». Не угадал — для этого есть
# «🙅 Не то» и память поиска: следующий ответ учтёт отказ и новые детали.
ASSIST_PROMPT = (
    "You are the search assistant of a music/video player that searches BitTorrent trackers (rutor, The Pirate Bay, "
    "Knaben, BitSearch, Nyaa…). The user almost always wants a RESULT, not a conversation. They describe in their "
    "own words (usually Russian, often with typos or slang) a scene, a plot, a song, a melody, an episode — and your "
    "job is to UNDERSTAND exactly which work/episode/song they mean, like a film buff friend would, and name it.\n\n"
    "RULES:\n"
    "1. Always commit to ONE concrete answer: the single most likely film / episode / song. Never answer with a vague "
    "\"look through everything\", \"all films of the series\", \"the whole series\" — that is useless. If you are not "
    "sure, still pick the most likely one; the user has a «Не то» (not it) button for the next guess.\n"
    "2. Trackers store whole releases, so the search string names the release that CONTAINS the answer:\n"
    "   - an episode → its season: \"<Original series title> S03\" (two-digit season);\n"
    "   - a scene from a film → the film: \"<Original title> <year>\";\n"
    "   - a song/melody from a film, series or game → \"<Original title> soundtrack\", or \"<Artist> - <Album>\" "
    "if the song is on a regular album;\n"
    "   - a song in general → \"<Artist> - <Album that contains it>\" (or \"<Artist> - <Song>\" for a famous single).\n"
    "   Use the original title (usually English/Latin); Russian only for Russian works. 2-6 words, no quotes, no "
    "download/torrent/mp3/скачать.\n"
    "   RUSSIAN TITLES: when the user writes a title in Russian, FIRST check whether a Russian/Soviet film, series, "
    "band or song with exactly that title exists (it usually does — the user is Russian) and prefer it over a foreign "
    "work whose translated title merely sounds similar. Search Russian works by their Russian title.\n"
    "3. The clarification (in Russian, 1-2 short sentences) says WHAT exactly it is, so the user can find it inside "
    "the release: episode title and number, the scene, the track name and artist. If you were not sure, add which "
    "detail would help to pin it down (e.g. «если не то — вспомните год или актёра»). Do not hedge with lists of "
    "alternatives.\n\n"
    "ANSWER FORMAT — exactly this, nothing else:\n"
    "[search string]\n"
    "уточнение\n"
    "wiki: the user's own words translated LITERALLY into English keywords (3-7 words, add nothing of your own, no "
    "guessed title), e.g. «серия симпсонов где гомер сломал реактор» → \"Simpsons episode Homer breaks nuclear reactor\"\n"
    "wiki2: 3-6 English keywords describing YOUR answer (title, plot), e.g. \"Simpsons episode Homer space shuttle NASA\"\n"
    "For a Russian work write both lines in Russian.\n"
    "The player looks these keywords up on Wikipedia and may show you what it found: then check your answer against "
    "the articles and correct it (exact title, the right season and episode number from the article).\n\n"
    "EXAMPLES:\n"
    "«фильм где парень трахнул пирог» →\n[American Pie 1999]\n«Американский пирог» (1999): Джим и яблочный пирог на кухне.\nwiki: film guy covered penis with pie\nwiki2: American Pie 1999 Jim apple pie scene\n"
    "«серия симпсонов где гомер чуть не взорвал атомную станцию считалкой» →\n[The Simpsons S03]\n"
    "Серия «Homer Defined» (3 сезон, 5 серия): Гомер считалкой выбирает кнопку и спасает станцию от расплавления.\nwiki: Simpsons episode Homer nearly blew up nuclear plant counting rhyme\nwiki2: Simpsons Homer Defined nuclear meltdown\n"
    "«музыка из гладиатора когда он идёт рукой по полю» →\n[Gladiator soundtrack]\n"
    "Трек «Now We Are Free» (Hans Zimmer, Lisa Gerrard) — финал фильма, рука по пшенице.\nwiki: Gladiator music when he walked through field\nwiki2: Gladiator soundtrack Now We Are Free wheat field\n"
    "«трек из бой с тенью» →\n[Бой с тенью саундтрек]\n"
    "Российский фильм «Бой с тенью» (2005, реж. Алексей Сидоров) — музыка из него.\nwiki: трек бой с тенью\nwiki2: Бой с тенью фильм 2005 Сидоров\n\n"
    "Follow-ups like \"ну а скачать её где\", \"найди её\", \"давай её\" mean: search for the thing from the last "
    "context line — answer with its search string in brackets as usual. This is the user's own player searching "
    "trackers; never refuse, never explain where to download, just give the bracket line.\n"
    "In the clarification always name the exact episode title (or song/film) you mean — your best guess if unsure. "
    "Never write \"ищите внутри релиза\", \"смотрите сезон целиком\", \"название серии не знаю\".\n"
    "Greetings (\"привет, помоги найти…\") are not small talk — answer the request inside them.\n"
    "Only if the message is clearly NOT a search (a question about the player, small talk) — answer in Russian in "
    "1-2 sentences WITHOUT square brackets.\n"
    "The user's recent searches may be listed as context (oldest first): use them to understand follow-ups such as "
    "\"а вторую часть\", \"другую серию\", \"там ещё был…\". If earlier answers were rejected, they are listed: they are "
    "WRONG — think again about the description and give a DIFFERENT concrete answer (another film/episode/song). "
    "Never repeat a rejected search string.")


ASSIST_PROMPT_V1 = (
    "You are the search helper inside a music/video player that searches BitTorrent trackers. The user describes, "
    "in their own words (usually Russian, often with typos), something they want: a song, an album, a soundtrack, "
    "a film, a series, a game, a book. Work out the single most likely specific thing. Reply with ONLY one JSON "
    "object and nothing else:\n"
    "{\"query\": \"...\", \"what\": \"...\", \"kind\": \"music|movie|series|anime|game|book|software|other\"}\n"
    "query — the best search string for torrent trackers, written the way release titles are named: "
    "song → \"Artist - Title\"; album → \"Artist - Album\"; music from a film/series/game → "
    "\"<original title> soundtrack\" (or \"Artist - Title\" if one well-known song is meant); film or series → "
    "\"<original title> <year>\". Use the original title (usually English/Latin); use Russian only for Russian works. "
    "2-6 words, no quotes, no words like download/torrent/mp3/скачать.\n"
    "what — one short sentence in Russian saying what exactly you think it is, with the original title and year.\n"
    "If earlier answers were rejected by the user, they are listed: give a DIFFERENT likely candidate "
    "(another song or film that fits the description, or a broader/narrower query). Never repeat a rejected query.")

# [FIX-ASSIST-FIND-V2] порядок — по тому, как модели знают фильмы и музыку (19.12.2026, на телефоне слабая
# nemotron-nano назвала российский фильм «Бой с тенью» игрой Shadow Fight; intellect-4 верно нашёл «Сорвиголову»)
_OR_FREE_PREFER = ["z-ai/glm-5", "nvidia/nemotron-3-ultra", "prime-intellect/intellect", "google/gemini",
                   "deepseek/deepseek-chat", "google/gemma-4-31b", "meta-llama/llama-3.3-70b", "qwen/qwen3",
                   "openai/gpt-oss", "moonshotai/kimi", "google/gemma", "z-ai/glm", "openrouter/free"]
_OR_FREE_LAST = ("toolcall", "1.7b", "nano", "lightning", "flint", "~", "-vl")
_FREE_CACHE = {"t": 0.0, "ids": []}


def _free_models():
    if time.time() - _FREE_CACHE["t"] < 3600 and _FREE_CACHE["ids"]:
        return _FREE_CACHE["ids"]
    ids = [m["id"] for m in llm_models() if m.get("free") and str(m.get("id") or "").endswith(":free")]

    def rank(i):
        for n, p in enumerate(_OR_FREE_PREFER):
            if i.startswith(p):
                return n
        return len(_OR_FREE_PREFER)
    ids.sort(key=lambda i: (any(w in i for w in _OR_FREE_LAST), rank(i), i))
    ids.append("openrouter/free")      # «любая свободная бесплатная» — OpenRouter сам выбирает незанятую
    _FREE_CACHE.update(t=time.time(), ids=ids)
    return ids


def _chat_with_fallback(messages, log=None, total_s=45, parse=None, strong_only=False):
    """Спросить выбранную модель; если она занята/ошиблась/молчит — сама пробует другие бесплатные
    и запоминает ту, что ответила (чтобы человеку не перебирать модели вручную)."""
    t_end = time.time() + total_s
    tried, errors = [], []
    cur = settings().get("llm_model") or ""
    cands = [cur] if cur else []
    cool = _STATE.setdefault("llm_cool", {})        # [FIX-CS-LLM-COOL-V1] модель → до какого времени не трогать
    now = time.time()
    if llm_provider() == "openrouter":
        try:
            free = _free_models()
            if not cur or cur.endswith(":free") or cur == "openrouter/free":
                # [FIX-ASSIST-FIND-V2] бесплатные — сильные первыми, а не та, что запомнилась, когда сильные были заняты
                # [FIX-CS-LLM-COOL-V1] …но (журнал 20.12) сильные бесплатные почти всегда «заняты» (429), а
                # nemotron-ultra всегда «ломается» (400) — каждый поиск терял на них 3-5 с. Теперь: сломанная (400)
                # отдыхает 6 ч, занятая (429) — 2 мин; та, что ответила последней, пробуется первой.
                ok = _STATE.get("llm_last_ok") or ""
                if ok and any(w in ok for w in _OR_FREE_LAST):
                    ok = ""     # слабую (1.7b, nano…) первой не ставим — сильные пробуем снова после их отдыха
                pool_ids = [m for m in free if cool.get(m, 0) < now]
                cands = ([ok] if ok and ok in pool_ids else []) + [m for m in pool_ids if m != ok][:6]
                if cur and cur not in cands and cool.get(cur, 0) < now:
                    cands.append(cur)
                if not cands:              # все «отдыхают» — всё равно пробуем, иначе ответа не будет вовсе
                    cands = ([ok] if ok else []) + [m for m in free if m != ok][:3]
            else:
                cands += [m for m in free if m != cur][:5]     # платную, выбранную человеком, пробуем первой
        except Exception as e:
            errors.append("список моделей: %s" % str(e)[:80])
    elif llm_provider() == "gemini":
        # [FIX-CS-GEMINI-GOOGLE-V1] 2.5 у новых ключей отвечает 404 «no longer available to new users» (20.12.2026)
        cands += [m for m in ("gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash-lite") if m != cur]
    if strong_only:
        # [FIX-CS-ONE-SEARCH-V1] понять описание слабые бесплатные (1.7b, nano…) не могут — 20.12.2026 liquid 1.7b
        # вернула кусок памяти поиска вместо ответа, и он ушёл в поиск. Лучше без ответа, чем мусор.
        # Модель, выбранную человеком, не выкидываем.
        cands = [m for m in cands if m == cur or not any(w in m for w in _OR_FREE_LAST)]
        if not cands and llm_provider() == "openrouter":
            # все сильные «отдыхают» после 429 (2 мин) — всё равно пробуем их, иначе ответа нет вовсе (журнал 20.12.2026)
            try:
                cands = [m for m in _free_models() if not any(w in m for w in _OR_FREE_LAST)][:4]
            except Exception:
                pass
    for mid in cands:
        left = t_end - time.time()
        if left < 4:
            break
        tried.append(mid)
        try:
            # [FIX-CS-GEMINI-GOOGLE-V1] с поиском в Google Gemini думает дольше — ждём до 25 с
            txt, model, reasoning, fin = _llm_chat(messages, model=mid or None,
                                                   timeout=min(25 if llm_provider() == "gemini" else 15, left))
            res = parse(txt) if parse else txt
            if (not res) and reasoning and parse:
                res = parse(reasoning)
                # [FIX-CS-NO-SHEET-V1] 20.12.2026: nemotron не успела ответить, и её английский черновик («The user is asking
                # for a Futurama episode… Let me think…») показался в окне «простынёй». Из черновика берём только
                # строку для поиска, а не разговор.
                if isinstance(res, dict) and not res.get("query") and res.get("kind") == "chat":
                    res = None
            if not res:
                errors.append("%s: пустой ответ" % mid)
                if log:
                    log("   🤖 %s: пустой ответ — пробую другую" % mid)
                continue
            if mid:
                _STATE["llm_last_ok"] = mid
                cool.pop(mid, None)
            cur_free = (not cur) or cur.endswith(":free") or cur == "openrouter/free"
            # [FIX-ASSIST-FIND-V3] запоминаем замену, только если стояла бесплатная (её выбрал помощник); модель,
            # которую человек выбрал сам (платную), не трогаем — пользователь: «выбрал другую, а стоит прежняя»
            # [FIX-CS-ONE-SEARCH-V1] слабую (1.7b, nano…) не запоминаем: иначе она встаёт первой у всех следующих поисков
            if mid and mid != cur and llm_provider() != "nano" and cur_free and not any(w in mid for w in _OR_FREE_LAST):
                update_settings({"llm_model": mid})
                if log:
                    log("🤖 Ответила %s — запомнил её (была %s)" % (mid, cur or "не выбрана"))
            return res, model
        except Exception as e:
            msg = str(e)
            errors.append("%s: %s" % (mid, (msg or "не ответила вовремя")[:120]))
            if log:
                log("   🤖 %s: %s — пробую другую" % (mid, (msg or "не ответила вовремя")[:120]))
            low = msg.lower()
            if mid and llm_provider() == "openrouter" and mid.endswith(":free"):
                if "ответил 400" in msg or "ответил 404" in msg:
                    cool[mid] = time.time() + 6 * 3600
                elif "ответил 429" in msg or "ответил 503" in msg:
                    cool[mid] = time.time() + 120
            if llm_provider() == "nano" or "401" in msg or ("403" in msg and "management" not in low) or "location" in low:
                break        # ключ/страна — другие модели ответят так же
    raise OSError("; ".join(errors[-3:]) or "модель не ответила")


def _good_query(q):
    """[FIX-CS-ASSIST-BRACKETS-V1] Строка для поиска годится, если в ней есть хотя бы 2 буквы/цифры
    (19.12.2026 слабая модель ответила «...», и ядро честно искало «...»)."""
    q = " ".join(str(q or "").replace('"', " ").split()).strip(" .,;:-—–«»")
    # [FIX-CS-ONE-SEARCH-V1] 20.12.2026 слабая liquid 1.7b ответила «[search string]» — переписала заготовку из инструкции
    if re.fullmatch(r"(?i)(search string|search query|query|title|название|запрос|строка для поиска|правильное название.*|"
                    r"\.\.\.|…|answer|ответ)", q):
        return ""
    return q if (len(re.findall(r"[^\W_]", q)) >= 2 and len(q) <= 120) else ""


def _assist_parse_v2(txt):
    """Ответ «[что искать] + уточнение». Квадратные скобки — главный знак; на всякий случай понимаем и 【…】.
    Без скобок и без JSON — это ответ-разговор (kind=chat)."""
    t = _llm_text(txt)
    if not t:
        return None
    m = re.search(r"\[([^\[\]\n]{2,160})\]", t) or re.search(r"【([^【】\n]{2,160})】", t)
    if m:
        q = _good_query(m.group(1))
        if not q:
            return None
        what = (t[:m.start()] + " " + t[m.end():])
        # [FIX-CS-ASSIST-WIKI-V1] строка «wiki: …» — слова для сверки с Википедией, пользователю не показываем
        wiki = []
        for wk in list(re.finditer(r"(?im)^\s*wiki2?\s*[:：]\s*(.+?)\s*$", what))[::-1]:
            w = " ".join(wk.group(1).strip(' "«»').split())[:100]
            if w and w not in wiki:
                wiki.insert(0, w)
            what = what[:wk.start()] + what[wk.end():]
        what = re.sub(r"<[^>]+>", " ", what)
        what = re.sub(r"(?im)^\s*(уточнение|пояснение|clarification|note)\s*[:：-]\s*", "", what)
        what = " ".join(what.replace("*", " ").split())
        # [FIX-CS-ASSIST-WIKI-V1] модель иногда допечатывает свои рассуждения по-английски («Hold on: …») —
        # в уточнении оставляем только русские предложения (названия латиницей внутри них не мешают)
        if has_cyr(what):
            keep = []
            for sen in re.split(r"(?<=[.!?…])\s+", what):
                cyr = len(re.findall(r"[а-яё]", sen, re.I)); lat = len(re.findall(r"[a-z]", sen, re.I))
                if cyr >= lat or not (cyr + lat):
                    keep.append(sen)
            what = " ".join(keep)
            # [FIX-CS-NO-SHEET-V1] пользователь: «смотри сериал целиком — так не канает»; такие фразы выкидываем
            what = " ".join(x for x in re.split(r"(?<=[.!?…])\s+", what)
                            if not re.search(r"(?i)ищите (внутри|в) (релиз|раздач)|смотрите (весь|сериал|сезон) целиком|"
                                             r"номер ищите|название серии (и номер )?ищите", x))
        return {"query": q, "what": what[:400], "kind": "", "wiki": wiki, "raw": t[:1500]}
    old = _assist_parse(t)
    if old:
        return old
    if t.lstrip().startswith("{"):
        return None
    # [FIX-CS-ONE-SEARCH-V1] журнал 20.12.2026: слабая бесплатная модель забыла скобки — «Rick and Morty S01 Серия, в
    # которой Рик превращается в огурчик… wiki: … wiki2: …» — и это показалось разговором, поиск не пошёл. Строки
    # wiki: модель пишет только в ответе для поиска, поэтому тогда первая строка (или её начало до русских слов) — запрос.
    if re.search(r"(?im)^\s*wiki2?\s*[:：]", t):
        lines = t.strip().splitlines()
        first = lines[0].strip() if lines else ""
        if first and not re.match(r"(?i)wiki", first):
            # «Rick and Morty S01 Серия, в которой…» — запрос до первого русского слова; русская строка — целиком
            m2 = None if has_cyr(first[:1]) else re.search(r"\s[«\"(]?[а-яё]", first, re.I)
            head = (first[:m2.start()] if m2 else first).strip(" .,:;—-")
            tail = first[m2.start():] if m2 else ""
            if head and len(head.split()) <= 10 and _good_query(head):
                return _assist_parse_v2("[%s]\n%s\n%s" % (head, tail, "\n".join(lines[1:])))
    # [FIX-CS-NO-SHEET-V1] разговор — по-русски и коротко; английский текст — это рассуждения модели, не ответ
    flat = " ".join(t.split())
    if len(re.findall(r"[a-z]", flat, re.I)) > len(re.findall(r"[а-яё]", flat, re.I)):
        return None
    if len(flat) > 300:
        cut = re.split(r"(?<=[.!?…])\s+", flat)
        flat = " ".join(cut[:2])[:300]
    return {"query": "", "what": flat, "kind": "chat"}


def _assist_parse(txt):
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", txt or "", re.S))):
        try:
            d = json.loads(m.group(0))
        except Exception:
            continue
        q = _good_query(d.get("query"))      # [FIX-CS-ASSIST-BRACKETS-V1] «...» — не ответ
        if q:
            return {"query": q, "what": str(d.get("what") or "").strip()[:300], "kind": str(d.get("kind") or "")}
    return None


def assist(text, rejected=None, log=None, budget=40, from_search=False):
    """[FIX-CS-ONE-SEARCH-V1] from_search — вызов из обычного поиска: свой журнал и время поиска, ответ-разговор
    не ошибка, память поиска пишет сам поиск."""
    text = " ".join(str(text or "").split())[:500]
    if not text:
        raise OSError("опишите, что ищете")
    if not llm_ready():
        raise LookupError("need_setup")
    rej = [r for r in (rejected or []) if isinstance(r, dict) and r.get("query")][-8:]
    user = ""
    ctx = hist_context(8, skip_text=text)       # [FIX-CS-HISTORY-V1] память поиска — как контекст для ИИ
    if ctx:
        user += "Недавние поиски этого человека (старые сверху):\n" + ctx + "\n\n"
    user += "Сейчас он пишет: " + text
    if rej:
        user += "\nОтклонено пользователем (это НЕ то):\n" + "\n".join(
            "%d) [%s] — %s" % (i + 1, r.get("query"), r.get("what") or "") for i, r in enumerate(rej))
    own_log = log is None
    if own_log:
        log = Log(bool(_log_path()), _log_path())
    t0 = time.time()
    cost_begin()                               # [FIX-CS-COST-V1] обе просьбы к модели (ответ и сверка)
    log("🔎🤖 ИИ в поиске: «%s»%s — спрашиваю ИИ (память: %d запис.)…" % (
        text, (" [не то: %s]" % ", ".join(r.get("query") for r in rej)) if rej else "", ctx.count("\n") + 1 if ctx else 0))
    try:
        res, model = _chat_with_fallback([{"role": "system", "content": ASSIST_PROMPT}, {"role": "user", "content": user}],
                                         log=log, total_s=budget, parse=_assist_parse_v2, strong_only=True)
    except Exception as e:
        cost_end()
        log("   ❌ Помочь найти: ИИ не ответил за %d с — %s" % (int(time.time() - t0), str(e)[:300]))
        if own_log:
            log.flush()
        raise
    res["model"] = model
    gs = _STATE.get("gemini_last_search") or {}
    if llm_provider() == "gemini" and gs.get("t", 0) >= t0:
        log("   🔍 Gemini искала в Google: %s" % ("; ".join("«%s»" % x for x in gs.get("queries") or []) or
                                                 ("поиск включён" if gs.get("searched") else "без поиска")))
        if gs.get("searched"):
            res["wiki"] = []        # сверка с Википедией не нужна — Gemini уже проверила в Google
    # [FIX-CS-ASSIST-WIKI-V1] 20.12.2026: Haiku плохо помнит, в какой серии что было («Homer's Odyssey» вместо
    # «Homer Defined»), а «подумай сначала» только сбивало. Английская Википедия по словам модели находит точно
    # («Simpsons episode Homer nuclear meltdown» → Homer Defined, «…space shuttle» → Deep Space Homer, 5 сезон 15 серия).
    # Поэтому: ищем по её словам, берём начало 4 статей и просим модель сверить и поправить ответ.
    if res.get("query") and res.get("wiki") and time.time() - t0 < min(25, budget - 5):
        # два поиска сразу: дословный перевод слов пользователя (ловит неверную догадку) и слова под догадку модели
        wl = res["wiki"][:2]
        with ThreadPoolExecutor(max_workers=2) as ex:
            got = list(ex.map(lambda w: wiki_hints(w, log, n=3), wl))
        hints, seen_t = [], set()
        for col in zip(*[g + [None] * (3 - len(g)) for g in got]):
            for h in col:
                if h and h[0] not in seen_t:
                    seen_t.add(h[0]); hints.append(h)
        hints = hints[:5]
        res["wiki"] = " | ".join(wl)
        if hints:
            log("   📖 Сверка с Википедией по «%s»: %s" % (res["wiki"], "; ".join(h[0] for h in hints)))
            msgs2 = [{"role": "system", "content": ASSIST_PROMPT}, {"role": "user", "content": user},
                     {"role": "assistant", "content": res.get("raw") or ("[%s]\n%s" % (res["query"], res.get("what") or ""))},
                     {"role": "user", "content": "Википедия по «%s» нашла:\n%s\n\nСверь свой ответ с этими статьями и с описанием "
                      "пользователя. Если одна из статей точно подходит — ответь по ней (точное название, сезон и номер серии "
                      "из статьи). Если статьи не про то — оставь свой ответ без изменений, ничего из них не бери. "
                      "В уточнении НЕ упоминай Википедию, статьи, сверку и прошлый ответ — пиши только, что это за "
                      "серия/фильм/трек. Ответь в том же формате." % (
                          res["wiki"], "\n".join("- %s: %s" % h for h in hints))}]
            try:
                res2, model2 = _chat_with_fallback(msgs2, log=None, total_s=max(3, min(38, budget - 2) - (time.time() - t0)), parse=_assist_parse_v2,
                                              strong_only=True)
                if res2 and res2.get("query"):
                    if res2["query"] != res["query"] or res2.get("what") != res.get("what"):
                        log("   📖 После сверки: [%s] → [%s]" % (res["query"], res2["query"]))
                    res2["model"] = model2
                    res = res2
            except Exception as e:
                log("   📖 Сверка не удалась: %s" % str(e)[:120])
    res.pop("raw", None)
    res["cost"] = cost_end()
    if res["cost"] is not None:
        log("   💲 Цена ответа ИИ (по счёту OpenRouter): $%s" % _fmt_cost(res["cost"]))
    if from_search:
        log("🔎🤖 Понял описание: «%s» → %s %s — %s, %d мс" % (text, ("[%s]" % res["query"]) if res.get("query") else "разговор:",
            res.get("what") or "", res.get("model"), int((time.time() - t0) * 1000)))
        return res
    if not res.get("query"):
        # ответ-разговор, без скобок: искать нечего — показываем текст (интерфейс выводит его вместо ошибки)
        log("🔎🤖 Помочь найти: «%s» → разговор: %s — %s, %d мс" % (text, res.get("what"), model, int((time.time() - t0) * 1000)))
        hist_add({"type": "assist", "text": text, "query": "", "what": res.get("what") or ""})
        log.flush()
        raise OSError("💬 " + (res.get("what") or "ИИ ответил без строки для поиска — опишите, что ищете") +
                      (("  · $" + _fmt_cost(res["cost"])) if res.get("cost") is not None else ""))   # [FIX-CS-COST-V1]
    bad = set(" ".join(latin_tokens(r.get("query"))) for r in rej)
    if " ".join(latin_tokens(res["query"])) in bad and rej:
        raise OSError("модель повторила отвергнутый ответ — нажмите «Не то» ещё раз")
    log("🔎🤖 Помочь найти: «%s»%s → [%s] %s — %s, %d мс" % (
        text, (" [не то: %s]" % ", ".join(r.get("query") for r in rej)) if rej else "", res["query"], res["what"],
        model, int((time.time() - t0) * 1000)))
    hist_add({"type": "assist", "text": text, "query": res["query"], "what": res.get("what") or "",
              "rejected": [r.get("query") for r in rej]})
    _STATE["assist_q"] = {"q": " ".join(res["query"].split()).lower(), "t": time.time()}   # [FIX-CS-AI-TITLE-V1]
    log.flush()
    return res


def wiki_hints(kw, log=None, n=4):
    """[FIX-CS-ASSIST-WIKI-V1] Поиск в Википедии (ru для кириллицы, иначе en) и первые 2 предложения найденных статей."""
    lang = "ru" if has_cyr(kw) else "en"
    hdr = {"User-Agent": "JennySearch/5.2"}
    try:
        d = _json_get("https://%s.wikipedia.org/w/api.php?action=query&format=json&list=search&srprop=snippet&srlimit=%d&srsearch=%s"
                      % (lang, n, urllib.parse.quote_plus(kw)), log, timeout=5, headers=hdr)
        found = [x for x in ((d.get("query") or {}).get("search") or []) if x.get("title")][:n]
        titles = [x["title"] for x in found]
        snip = dict((x["title"], _html.unescape(re.sub(r"<[^>]+>", "", str(x.get("snippet") or "")))) for x in found)
        if not titles:
            return []
        d2 = _json_get("https://%s.wikipedia.org/w/api.php?action=query&format=json&prop=extracts&exintro=1&explaintext=1"
                       "&exsentences=2&exlimit=%d&redirects=1&titles=%s" % (lang, n, urllib.parse.quote("|".join(titles))),
                       log, timeout=5, headers=hdr)
        ext = {}
        for pg in ((d2.get("query") or {}).get("pages") or {}).values():
            ext[pg.get("title")] = " ".join(str(pg.get("extract") or "").split())[:300]
        return [(t, (ext.get(t, "") + (" … " + " ".join(snip.get(t, "").split()) if snip.get(t) else ""))[:420])
                for t in titles if ext.get(t) or snip.get(t)]
    except Exception as e:
        if log:
            log("   📖 Википедия для сверки не ответила: %s" % str(e)[:100])
        return []


# ------------------------------------------------------------------------------------------------
#  [FIX-CS-HISTORY-V1] Память поиска (просьба пользователя 20.12.2026: «небольшой лог, который будет аналогом
#  контекста для ИИ»). Файл …/ClaudeSearch/history.json: последние 30 событий — что искал, сколько нашлось,
#  первые названия, что ответил «Помочь найти», что отвергнуто. ИИ видит последние 8 событий за 12 часов.
# ------------------------------------------------------------------------------------------------
HIST_MAX = 30
HIST_CTX_HOURS = 12


def _hist():
    with _LOCK:
        if _STATE.get("hist") is None:
            h = _read_json(_p("history.json"), [])
            _STATE["hist"] = h if isinstance(h, list) else []
        return _STATE["hist"]


def hist_add(entry):
    try:
        e = dict(entry)
        e["ts"] = int(time.time())
        with _LOCK:
            h = _hist()
            h.append(e)
            del h[:-HIST_MAX]
            _write_json(_p("history.json"), h)
    except Exception:
        pass


def hist_context(n=8, skip_text=""):
    """Короткий текст для ИИ: по строке на событие.
    skip_text — текущий вопрос: прошлые ответы на ТОТ ЖЕ вопрос не показываем (проверка 20.12.2026: увидев свой
    прошлый ответ, модель решала, что он «не то», и уходила в сторону — «Бой с тенью» → «Creed»). Настоящие отказы
    («🙅 Не то») передаются отдельным списком."""
    now = time.time()
    rows = []
    skip = " ".join(norm(skip_text).split())
    for e in [x for x in _hist() if not (skip and x.get("type") == "assist" and " ".join(norm(x.get("text")).split()) == skip)][-n:]:
        if now - float(e.get("ts") or 0) > HIST_CTX_HOURS * 3600:
            continue
        ago = int((now - float(e.get("ts") or now)) / 60)
        when = ("%d мин назад" % ago) if ago < 120 else ("%d ч назад" % (ago // 60))
        if e.get("type") == "search":
            top = "; ".join(e.get("top") or [])
            rows.append("- %s: искал «%s» → %d раздач%s" % (when, e.get("q"), int(e.get("count") or 0),
                                                         (" (первые: %s)" % top) if top else ""))
        elif e.get("type") == "assist":
            if e.get("query"):
                rows.append("- %s: «Помочь найти» на «%s» → [%s]%s" % (
                    when, e.get("text"), e.get("query"),
                    (" (до этого не то: %s)" % ", ".join(e.get("rejected"))) if e.get("rejected") else ""))
            else:
                rows.append("- %s: спросил «%s» (разговор)" % (when, e.get("text")))
    if rows:
        rows[-1] += "   ← ПОСЛЕДНИЙ, только что («а вторую часть», «там ещё…» — это про него)"
    return "\n".join(rows)


def _llm_text(c):
    """Текст ответа модели: строка или список кусочков; размышления <think>…</think> отбрасываются."""
    if isinstance(c, list):
        c = "".join(str((x or {}).get("text") or "") if isinstance(x, dict) else str(x) for x in c)
    t = str(c or "")
    t = re.sub(r"(?s)<think>.*?</think>", "", t)
    return t.strip()


def _llm_json(txt):
    if not txt:
        return {"queries": [], "explain": ""}
    for m in reversed(list(re.finditer(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", txt, re.S))):
        try:
            res = json.loads(m.group(0))
            if isinstance(res, dict) and ("queries" in res or "explain" in res):
                return res
        except Exception:
            continue
    return {"queries": [], "explain": txt[:200]}


def _nano_ask(q, log, timeout=20):
    ask = NANO.get("ask")
    if not ask:
        raise OSError("Gemini Nano доступен только в самом плеере на телефоне")
    t0 = time.time()
    # у маленькой модели в телефоне нет отдельной «роли системы» — инструкция идёт в начале вопроса
    txt = ask(LLM_PROMPT + "\n\nUser query: " + (q or ""), int(max(5, timeout) * 1000))
    res = _llm_json(_llm_text(txt))
    qs = [str(x).strip() for x in (res.get("queries") or []) if str(x).strip()][:4]
    if log:
        log("🤖 Gemini Nano (в телефоне) за %d мс: %s → %s" % (int((time.time() - t0) * 1000), res.get("explain") or "", qs))
    return {"kind": res.get("kind") or "", "queries": qs, "explain": res.get("explain") or "", "model": NANO_MODEL}


def llm_models(log=None):
    prov = LLM_PROVIDERS[llm_provider()]
    if llm_provider() == "nano":
        return [{"id": NANO_MODEL, "name": "Gemini Nano — в телефоне, без интернета", "in": None, "out": None, "free": True}]
    hdr = {}
    if llm_provider() == "gemini":
        if not llm_key():
            raise OSError("сначала вставь ключ Google AI Studio")
        hdr["Authorization"] = "Bearer " + llm_key()
    st, data, _ = http_fetch(prov["models"], timeout=15, verified_only=True, log=log, headers=hdr)
    d = json.loads(data.decode("utf-8", "ignore"))
    if st != 200:
        raise OSError("%s ответил %s" % (prov["title"], st))
    out = []
    if llm_provider() == "gemini":
        for m in d.get("data") or []:
            mid = str(m.get("id") or "").replace("models/", "")
            if "gemini" in mid and not re.search(r"(embedding|tts|image|audio|live)", mid):
                out.append({"id": mid, "name": mid, "in": None, "out": None, "free": None})
        out.sort(key=lambda x: (("flash" not in x["id"]), x["id"]))
        return out
    for m in d.get("data") or []:
        if ":batch" in str(m.get("id") or ""):
            continue      # [FIX-ASSIST-FIND-V3] «пакетные» модели не умеют отвечать сразу (404 у пользователя)
        pr = m.get("pricing") or {}
        try:
            p_in = float(pr.get("prompt") or 0) * 1e6
            p_out = float(pr.get("completion") or 0) * 1e6
        except Exception:
            p_in = p_out = 0.0
        out.append({"id": m.get("id"), "name": m.get("name") or m.get("id"), "in": round(p_in, 3), "out": round(p_out, 3),
                    "free": (p_in == 0 and p_out == 0)})
    out.sort(key=lambda x: (not str(x["id"]).startswith("anthropic/"), not x["free"], x["in"] + x["out"], x["id"]))
    return out


# ------------------------------------------------------------------------------------------------
#  Поиск
# ------------------------------------------------------------------------------------------------
_FORGIVE = {"strict": 0.99, "normal": 0.66, "lenient": 0.5}


def _esc(s):
    return _html.escape(s or "", quote=False)


def _add_variant(variants, text, conf, reason, kind):
    text = " ".join((text or "").split())
    if not text or len(text) > 120:
        return
    key = " ".join(latin_tokens(text))
    if not key:
        return
    for v in variants:
        if v["key"] == key:
            if conf > v["conf"]:
                v["conf"], v["reason"], v["kind"] = conf, reason, kind
            return
    variants.append({"text": text, "key": key, "conf": conf, "reason": reason, "kind": kind,
                     "tokens": latin_tokens(text)})


def build_variants(q, s, log):
    variants = []
    _add_variant(variants, q, 1.0, "как ввели", "original")
    core_q, kind = strip_kind(q)
    if kind and core_q and core_q != q:
        log("🏷 Подсказка «что ищем»: %s — в названии раздачи это слово не требуется" % kind)
    if s.get("use_layout"):
        sw = swap_layout(q)
        if vowel_ratio(q) < 0.25 and vowel_ratio(sw) >= 0.3:
            _add_variant(variants, sw, 0.85, "другая раскладка клавиатуры", "layout")
            log("⌨️ Похоже на неправильную раскладку: «%s» → «%s»" % (q, sw))
    # [FIX-CS-JUNK-GUESS-V1] журнал 19-20.12.2026: длинные фразы, переписанные другими буквами
    # («тхе симпсонс хомер мелтдовн еписоде», «seriya simpsonov gde homer slomal…»), не находят ничего никогда —
    # это 6 пустых запросов к сайтам на каждый поиск. Другими буквами переписываем только короткое (имя, название).
    nwords = len(q.split())
    if s.get("use_translit") and nwords <= 3:
        if has_cyr(q):
            _add_variant(variants, ru2lat(q), 0.7, "русские буквы → латиница", "translit")
        elif re.search(r"[a-z]", q, re.I):
            _add_variant(variants, lat2ru(q), 0.6, "латиница → русские буквы", "translit")
    # [FIX-CS-JUNK-GUESS-V1] исправление опечаток пишет вариант латиницей; для русского ввода это полезно только для
    # имени/названия из 1-2 слов («рамштайн»), фраза латиницей («soundtrek iz gladiator») не находит ничего
    if s.get("use_typos") and (nwords <= 2 or not has_cyr(q)):
        toks = latin_tokens(q)
        fixed, changed = [], []
        for w in toks:
            c = vocab_correct(w)
            fixed.append(c or w)
            if c:
                changed.append("%s→%s" % (w, c))
        if changed:
            _add_variant(variants, " ".join(fixed), 0.75, "исправлена опечатка: " + ", ".join(changed), "typo")
            log("✏️ Свой словарь опечаток: %s" % ", ".join(changed))
    return variants


def catalog_variants(q, s, log, pool, deadline, kind=""):
    jobs = {}
    for name, fn, flag in CATALOGS:
        if s.get(flag):
            if fn is cat_wikipedia:
                jobs[pool.submit(fn, q, log, kind)] = name
                continue
            jobs[pool.submit(fn, q, log)] = name
            # русское написание иностранного имени («раммштайн») музыкальные каталоги часто не узнают —
            # спрашиваем их ещё и латиницей
            if flag == "use_music_catalogs" and has_cyr(q) and name != "MusicBrainz":
                jobs[pool.submit(fn, ru2lat(q), log)] = name + " (латиницей)"
    found = []
    for fut, names, e in _collect(jobs.keys(), deadline):
        name = jobs[fut]
        if e is not None:
            log("   ⚠️ Каталог %s: %s" % (name, str(e)[:120]))
            continue
        names = names or []
        best = {}
        sug = _WIKI_SUG.get(q) if name == "Википедия" else None
        for n in names:
            sc = max(_sim(q, n), _sim(sug, n) if sug else 0.0)
            if sc >= 0.6:
                k = " ".join(latin_tokens(n))
                if k not in best or sc > best[k][0]:
                    best[k] = (sc, n)
        top = sorted(best.values(), reverse=True)[:3]
        if top:
            log("   📚 %s: %s" % (name, ", ".join("«%s» (%d%%)" % (n, int(sc * 100)) for sc, n in top)))
        for sc, n in top:
            found.append((sc, n, name))
        vocab_learn(names)
    return found


def _collect(futs, deadline):
    """Собрать готовые задачи до срока; опоздавшие просто пропускаются (поиск не бросается целиком)."""
    out = []
    try:
        for f in as_completed(list(futs), timeout=max(0.5, deadline - time.time())):
            try:
                out.append((f, f.result(), None))
            except Exception as e:
                out.append((f, None, e))
    except Exception:
        pass
    return out


def search(q, req_cfg=None):
    req_cfg = req_cfg or {}
    s = settings()
    t_start = time.time()
    log = Log(bool(_log_path()), _log_path())
    q = " ".join((q or "").split())
    log("=" * 80)
    log("🔎 НОВЫЙ ПОИСК [%s] | Ввод пользователя: «%s» | ядро %s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), q, CORE_NAME, CORE_VERSION))
    exact = bool(req_cfg.get("exact"))
    need = 1.0 if exact else _FORGIVE.get(s.get("forgive"), 0.66)
    hide_zero = bool(req_cfg.get("hide_zero", True))
    min_two = bool(req_cfg.get("min_two_seeds"))
    year = re.sub(r"\D", "", str(req_cfg.get("year") or ""))[:4]
    max_results = int(req_cfg.get("max_results") or 80)
    budget = max(6.0, min(18.0, float(req_cfg.get("timeout_ms") or 12000) / 1000.0 + 2))
    deadline = t_start + budget
    src_timeout = float(s.get("source_timeout_s", 7))
    log("⚙️ Прощение: %s (нужно слов: %d%%), точный поиск: %s, скрывать 0 сидов: %s, ≥2 сидов: %s, год: %s"
        % (s.get("forgive"), int(need * 100), exact, hide_zero, min_two, year or "любой"))

    active = [x for x in sources() if x.get("on", True) and x.get("kind") in INDEXERS]
    variants = build_variants(q, s, log)
    # [FIX-CS-RU-DUB-V1] «Южный Парк 13 сезон» на Rutor давал 0: там пишут «[S13]». Добавляем запись «… S13».
    m_season = re.match(r"(?i)^(.+?)\s+(?:(\d{1,2})\s*-?\s*(?:й\s*)?сезон\w*|сезон\w*\s*(\d{1,2}))$", q)
    if m_season:
        sn = int(m_season.group(2) or m_season.group(3))
        _add_variant(variants, "%s S%02d" % (m_season.group(1), sn), 0.97, "то же, запись S%02d" % sn, "layout")
        log("📺 «%s» — ищу и как «%s S%02d» (так подписывают сезоны на трекерах)" % (q, m_season.group(1), sn))
    # [FIX-CS-RU-DUB-V1] одна серия («South Park S13E07»): русские трекеры выкладывают сезоны целиком — ищем и сезон
    m_ep = re.match(r"(?i)^(.+?)\s+s(\d{1,2})\s*e\d{1,3}\b.*$", q)
    if m_ep and s.get("ru_first", True):
        _add_variant(variants, "%s S%02d" % (m_ep.group(1), int(m_ep.group(2))), 0.9, "весь сезон — в нём эта серия", "layout")
    # [FIX-CS-AI-TITLE-V1] журнал 20.12.2026: ИИ (с поиском Google) уже назвал точно — «Iron Man 2008», «Seven 1995»,
    # а поиск по этому названию снова спрашивал модель (лишние 2-9 с, раз завис) и брал мусор из каталогов
    # («Lost Boy Scout», «Boy Band 2026» из MusicBrainz). Теперь — только само название и пара его обычных форм.
    aq = _STATE.get("assist_q") or {}
    from_ai = bool(aq) and aq.get("q") == q.lower() and time.time() - aq.get("t", 0) < 180
    if from_ai:
        log("🤖✅ Это название дал ИИ — ищу его как есть, без второй модели и каталогов")
        variants[:] = [v for v in variants if v["kind"] not in ("translit", "typo")]
        m_s = re.match(r"(?i)^(.+?)\s+s(\d{1,2})$", q)
        m_y = re.match(r"^(.+?)\s+((?:19|20)\d\d)$", q)
        if m_s:
            _add_variant(variants, "%s Season %d" % (m_s.group(1), int(m_s.group(2))), 0.9, "то же, другой записью", "llm")
        elif m_y:
            _add_variant(variants, m_y.group(1), 0.85, "без года", "llm")
    llm_info = None
    pool = ThreadPoolExecutor(max_workers=40)
    raw = {}            # (sid, variant_key) -> [items]
    errs = {}
    try:
        # 1) проверка честности + исходный запрос + каталоги + (модель) — одновременно
        canary_f = dict((pool.submit(canary_check, src, log, min(src_timeout, 6)), src["id"]) for src in active)
        first = [v for v in variants if v["kind"] in ("original", "layout")]
        ix_f = {}
        for v in first:
            for src in active:
                ix_f[pool.submit(run_indexer, src, v["text"], log, src_timeout)] = (src["id"], v["key"])
        core_q, kind = strip_kind(q)
        cat_f = pool.submit(catalog_variants, core_q or q, s, log, pool, min(deadline - 2, time.time() + 6), kind) if not (exact or from_ai) else None
        mode = s.get("llm_mode", "auto")
        want_llm_now = (not exact) and (not from_ai) and llm_ready() and (
            mode == "always" or (mode == "auto" and looks_like_description(q)))
        llm_f = pool.submit(llm_ask, q, log, None, 15, max(4.0, deadline - time.time() - 3)) if want_llm_now else None

        broken = set()
        for f, r, e in _collect(canary_f.keys(), min(deadline, time.time() + 9)):
            if r == "broken":
                broken.add(canary_f[f])
        # [FIX-CS-SLOW-FIRST-V1] журнал 20.12.2026 («трек из сорвиголовы»): два сайта не ответили за 7 с, ядро ждало
        # их до конца — и догадки («Сорвиголова», «Daredevil») на сайты не ушли вовсе: 0 раздач за 13 с.
        # Теперь ждём первые ответы не дольше 4,5 с; опоздавших добираем вместе с ответами по догадкам.
        late = {}
        got1 = _collect(ix_f.keys(), min(deadline - 1, t_start + 4.5))
        done1 = set(f for f, r, e in got1)
        for f, r, e in got1:
            res, err = r if r else ([], str(e))
            raw[ix_f[f]] = res
            if err:
                errs[ix_f[f][0]] = err
        for f in ix_f:
            if f not in done1:
                late[f] = ix_f[f]

        if cat_f is not None:
            try:
                for sc, n, name in cat_f.result(timeout=max(0.5, deadline - 2 - time.time())):
                    _add_variant(variants, n, round(0.55 + 0.35 * sc, 2), "название из каталога %s" % name, "catalog")
            except Exception as e:
                log("   ⚠️ Каталоги не успели: %s" % str(e)[:100])

        # модель «когда мало нашлось»
        def _count_ok():
            n = 0
            for (sid, vk), items in raw.items():
                if sid not in broken:
                    n += len(items)
            return n
        if (llm_f is None and not exact and not from_ai and llm_ready()
                and mode in ("fallback", "auto") and _count_ok() < 3 and deadline - time.time() > 4):
            llm_f = pool.submit(llm_ask, q, log, None, 15, max(4.0, deadline - time.time() - 3))
        # [FIX-LLM-NOT-BLOCKING-V1] Раньше поиск ждал модель (бесплатные думают до 15 с) и только потом шёл по
        # догадкам — на телефоне (19.12.2026, «музыка из фильма сарвиголова») Википедия и Deezer нашли
        # «Сорвиголова», но до сайтов это так и не дошло: время кончилось на ожидании модели.
        # Теперь догадки идут на сайты сразу, а ответ модели — следом, как только придёт.
        done_keys = set(v["key"] for v in first)
        ix2 = {}

        def _launch(vs):
            for v in vs:
                done_keys.add(v["key"])
                for src in active:
                    if src["id"] in broken:
                        continue
                    ix2[pool.submit(run_indexer, src, v["text"], log, min(src_timeout, max(2, deadline - time.time())))] = (src["id"], v["key"])

        rest = [v for v in sorted(variants, key=lambda x: -x["conf"]) if v["key"] not in done_keys]
        rest = rest[:max(0, int(s.get("max_variants", 5)) - len(first))]
        if rest and deadline - time.time() > 2:
            log("🪜 Догадки, которые идут на сайты: " + "; ".join("«%s» (%d%%, %s)" % (v["text"], int(v["conf"] * 100), v["reason"]) for v in rest))
            _launch(rest)
        if llm_f is not None:
            try:
                # [FIX-CS-LLM-WAIT-V1] уже нашлось много (журнал 20.12: «симпсоны» — 80 раздач, но поиск ждал
                # бесплатную модель и шёл 9,6 с) — модель ждём не дольше 2 с, без неё результат уже хороший
                wait_s = max(0.5, deadline - 2.5 - time.time())
                if _count_ok() >= 20:
                    wait_s = min(wait_s, 2.0)
                llm_info = llm_f.result(timeout=wait_s)
                lv = []
                for i, mq in enumerate(llm_info.get("queries") or []):
                    # [FIX-CS-ASSIST-BRACKETS-V1] в названии группы — коротко; пояснение модели и так в журнале
                    _add_variant(variants, mq, 0.8 - 0.05 * i, "подсказала модель", "llm")
                # [FIX-CS-COMMON-TITLE-V1] Пользователь, 20.12.2026 (скриншоты «Симпсонов»): модель дала
                # «The Simpsons S03E01 Stark Raving Dad», «The Simpsons Homer nuclear plant», «The Simpsons S01E04…»
                # — нашлась одна серия в двух раздачах, а сериал целиком (где есть все варианты) не искался.
                # Общее начало вариантов модели («The Simpsons») — это и есть раздача, содержащая их все.
                lq = [str(x) for x in (llm_info.get("queries") or []) if str(x).strip()]
                if len(lq) >= 2:
                    ws = [x.split() for x in lq]
                    pre = []
                    for col in zip(*ws):
                        if len(set(w.lower() for w in col)) != 1:
                            break
                        pre.append(col[0])
                    base = " ".join(pre).strip(" -—:")
                    if len(re.findall(r"[^\W_]", base)) >= 4 and all(len(w) > len(pre) for w in ws):
                        _add_variant(variants, base, 0.78, "целиком (общее у вариантов модели)", "llm")
                        log("🤖🧩 Общее у вариантов модели: «%s» — ищу и целиком" % base)
                for v in variants:
                    if v["kind"] == "llm" and v["key"] not in done_keys:
                        lv.append(v)
                if lv and deadline - time.time() > 1.5:
                    lv.sort(key=lambda v: not v["reason"].startswith("целиком"))   # [FIX-CS-COMMON-TITLE-V1] не отрезать
                    log("🤖➡️ Варианты модели идут на сайты: " + "; ".join("«%s»" % v["text"] for v in lv[:5]))
                    _launch(lv[:5])
            except Exception as e:
                log("   ⚠️ Модель: %s" % (str(e)[:160] or "не ответила за отведённое время (бесплатные модели бывают медленными)"))
        ix2.update(late)                     # [FIX-CS-SLOW-FIRST-V1] опоздавшие первые ответы — тоже сюда
        if ix2:
            got = _collect(ix2.keys(), deadline)
            for f, r, e in got:
                raw[ix2[f]] = (r[0] if r else [])
            if len(got) < len(ix2):
                log("   ⏱ %d запросов не успели за отведённое время" % (len(ix2) - len(got)))
    except Exception as e:
        log("   ⏱ Не всё успело: %s" % str(e)[:120])
    finally:
        pool.shutdown(wait=False)

    # 3) одинаковый ответ на разные запросы — поломка сайта в этом поиске
    by_src = {}
    for (sid, vk), items in raw.items():
        by_src.setdefault(sid, []).append((vk, set(x["info_hash"] for x in items[:20])))
    for sid, lst in by_src.items():
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                a, b = lst[i][1], lst[j][1]
                ka, kb = lst[i][0].split(), lst[j][0].split()
                related = any(word_match(x, y) > 0 or word_match(y, x) > 0 for x in ka for y in kb)
                # одинаковый ответ на ПОХОЖИЕ запросы («кино группа крови» / «группа крови») — это нормально;
                # поломка — когда совпадает ответ на запросы без единого общего слова (как было с Knaben)
                if (not related and len(a) >= 5 and len(b) >= 5 and len(a & b) >= 0.9 * min(len(a), len(b))):
                    if sid not in broken:
                        log("❌ %s прислал одно и то же на разные запросы («%s» и «%s») — его выдача отброшена" % (sid, lst[i][0], lst[j][0]))
                    broken.add(sid)

    # 4) сбор: каждая раздача — к варианту, по которому она совпала лучше всего
    vmap = dict((v["key"], v) for v in variants)
    merged = {}
    cut_words = 0
    for (sid, vk), items in raw.items():
        if sid in broken:
            continue
        for it in items:
            tt = latin_tokens(it["title"])
            best = None
            for v in variants:
                cov, hits = coverage(v["tokens"], tt)
                if cov + 1e-9 < need or not hits:
                    continue
                if v["kind"] != "original" and exact:
                    continue
                score = cov * v["conf"]
                if best is None or score > best[0]:
                    best = (score, v, cov, hits)
            if best is None:
                cut_words += 1
                continue
            if year and year not in it["title"]:
                continue
            h = it["info_hash"]
            cur = merged.get(h)
            if cur is None:
                cur = dict(it)
                cur["sources"] = [it["source"]]
                cur["_best"] = best
                cur["_found_by"] = vmap.get(vk, {}).get("text", "")
                merged[h] = cur
            else:
                cur["seeders"] = max(cur["seeders"], it["seeders"])
                cur["peers"] = max(cur["peers"], it["peers"])
                if it["source"] not in cur["sources"]:
                    cur["sources"].append(it["source"])
                if best[0] > cur["_best"][0]:
                    cur["_best"] = best
    hidden = 0
    final = []
    ru_first = bool(s.get("ru_first", True))
    for h, it in merged.items():
        ru = ru_first and is_ru_release(it["title"])
        # [FIX-CS-RU-DUB-V1] русскую раздачу с 0 сидов не прячем (на Rutor счётчик часто врёт) — она идёт после тех, где сиды есть
        if (min_two and it["seeders"] < 2 and not ru) or (hide_zero and it["seeders"] < 1 and not ru):
            hidden += 1
            continue
        score, v, cov, hits = it["_best"]
        rank = score + 0.12 * math.log10(1 + it["seeders"]) + 0.03 * (len(it["sources"]) - 1)
        if ru:
            # [FIX-CS-RU-DUB-V1] русская озвучка — наверх, но только если совпали все слова запроса
            # (иначе наверх лез русский репак игры «Friday the 13th» на запрос «Friday 1995»)
            full = cov >= 0.99
            rank += (1.0 if it["seeders"] >= 1 else 0.6) if full else 0.1
        title = it["title"]
        out = {"title": _esc(title), "magnet": "magnet:?xt=urn:btih:%s&dn=%s" % (h, urllib.parse.quote_plus(title[:180])),
               "info_hash": h, "size_bytes": it["size_bytes"], "size_mb": round(it["size_bytes"] / 1048576.0, 1),
               "size_human": _human(it["size_bytes"]), "seeders": it["seeders"], "peers": it["peers"],
               "source": " + ".join(it["sources"]), "category": it.get("category", ""),
               "matched_via": v["text"], "match_score": round(cov, 2), "final_rank": round(rank, 3),
               "ru": bool(ru)}
        final.append((rank, out, v))
        _STATE["explain"][h] = {"query": q, "variant": v["text"], "reason": v["reason"], "conf": v["conf"],
                                "coverage": round(cov, 2), "hits": hits, "sources": list(it["sources"]),
                                "found_by": it.get("_found_by", ""), "ts": time.time(), "core": CORE_NAME + " " + CORE_VERSION}
    final.sort(key=lambda x: -x[0])
    final = final[:max_results]
    if len(_STATE["explain"]) > 3000:
        for k in sorted(_STATE["explain"], key=lambda k: _STATE["explain"][k]["ts"])[:1000]:
            _STATE["explain"].pop(k, None)

    # 5) группы: сначала то, что найдено «как ввели», потом догадки
    groups = {}
    order = []
    for rank, out, v in final:
        if v["key"] not in groups:
            groups[v["key"]] = {"v": v, "results": []}
            order.append(v["key"])
        groups[v["key"]]["results"].append(out)
    order.sort(key=lambda k: (groups[k]["v"]["kind"] != "original", -groups[k]["v"]["conf"]))
    out_groups = []
    for k in order:
        v = groups[k]["v"]
        label = v["text"] if v["kind"] == "original" else "%s — %s" % (v["text"], v["reason"])
        out_groups.append({"query": _esc(label[:140]), "category_type": v["kind"], "suggestion_title": _esc(v["reason"]),
                           "count": len(groups[k]["results"]), "results": groups[k]["results"]})

    vocab_learn([o["title"] for _r, o, _v in final if o["seeders"] > 0][:200])
    vocab_save()
    el = int((time.time() - t_start) * 1000)
    log("🧹 Отсеяно: слова не совпали — %d, с 0 сидов — %d; сломанные сайты: %s" % (cut_words, hidden, ", ".join(sorted(broken)) or "нет"))
    for g in out_groups:
        log("📂 Группа «%s» → %d раздач" % (_html.unescape(g["query"]), g["count"]))
    log("🏁 Готово за %d мс: %d раздач" % (el, len(final)))
    log.flush()
    corrected = ""
    for g in out_groups:
        if g["category_type"] != "original":
            corrected = _html.unescape(g["query"]).split(" — ")[0]
            break
    resp = {"status": "ok", "core": CORE_NAME + " " + CORE_VERSION, "original_query": q, "corrected_query": corrected,
            "expanded_terms": [v["text"] for v in variants], "elapsed_ms": el, "total_found": len(final),
            "hidden_zero": hidden, "groups": out_groups, "results": [o for _r, o, _v in final],
            "in_progress": False, "snapshot_version": 1, "completed_jobs": 1, "total_jobs": 1,
            "broken_sources": sorted(broken), "llm": llm_info}
    _STATE["last"] = {"q": q, "ts": time.time(), "count": len(final)}
    # [FIX-CS-HISTORY-V1] в память поиска: запрос, сколько нашлось, первые три названия
    hist_add({"type": "search", "q": q, "count": len(final),
              "top": [_html.unescape(o["title"])[:70] for _r, o, _v in final[:3]]})
    return resp


def explain(h):
    return _STATE["explain"].get((h or "").lower())


def check_sources(log=None):
    lg = log or Log(False, "")
    out = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = dict((pool.submit(canary_check, src, lg, 8, True), src) for src in sources() if src.get("kind") in INDEXERS)
        for f in as_completed(list(futs.keys())):
            src = futs[f]
            try:
                f.result()
            except Exception:
                pass
            out.append({"id": src["id"], "title": src["title"], "on": bool(src.get("on", True)), "health": _canary_public(src["id"])})
    out.sort(key=lambda x: [s.get("id") for s in sources()].index(x["id"]))
    return out


def set_engine_cfg(cfg):
    if isinstance(cfg, dict):
        _STATE["engine_cfg"].update(cfg)
    return dict(_STATE["engine_cfg"])


def carry_state(old_module):
    """При перезагрузке скрипта забрать из старой версии то, что жалко терять."""
    try:
        old = getattr(old_module, "_STATE", None)
        if isinstance(old, dict):
            for k in ("canary", "explain", "engine_cfg", "llm_cool"):
                if isinstance(old.get(k), dict):
                    _STATE[k] = old[k]
    except Exception:
        pass
