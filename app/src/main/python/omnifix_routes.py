# [FIX-KNABEN-MOVED-V1] Пересылка запросов ядер поиска к Knaben на его новый адрес.
# Причина (19.12.2026): api.knaben.eu теперь отвечает «301 → api.knaben.org». Go-ядра при 301 повторяют
# запрос как GET без тела, и Knaben возвращал одну и ту же ленту свежих раздач на ЛЮБОЙ запрос:
# так поиск «ововлв» находил «Magical Explorer … .mkv». Готовые ядра (jniLibs/arm64-v8a/libomnitorrent*.so)
# пропатчены: строка «https://api.knaben.eu/v1» заменена на «http://127.0.0.1:8080/kb» (той же длины),
# а здесь запрос с телом пересылается на https://api.knaben.org/v1 и ответ отдаётся ядру как есть.
# Подключается из player.py одной строкой import. Python строго 3.11.

import urllib.request
import urllib.error

from bottle import route, request, response

KNABEN_URL = "https://api.knaben.org/v1"


@route('/kb', method='POST')
def omni_knaben_proxy_v1():
    body = request.body.read()
    req = urllib.request.Request(KNABEN_URL, data=body, method="POST", headers={
        "Content-Type": request.headers.get("Content-Type") or "application/json",
        "User-Agent": request.headers.get("User-Agent") or "Mozilla/5.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read()
            response.status = r.status
    except urllib.error.HTTPError as e:
        data = e.read() or b""
        response.status = e.code
    except Exception as e:
        response.status = 502
        data = ('{"error":"knaben proxy: %s"}' % str(e).replace('"', "'")).encode("utf-8")
    response.content_type = "application/json"
    return data
