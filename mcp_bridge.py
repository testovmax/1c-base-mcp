# -*- coding: utf-8 -*-
"""
mcp_bridge.py - локальный мостик stdio <-> HTTP для MCP.

Зачем: Claude Desktop подключает сетевые MCP только по https, а наш
сервер внутренний (http). Готовый mcp-remote в этой связке падает на
баге HTTP-клиента Node. Этот мостик делает то же самое на Python:
Claude общается с ним через stdio, а он переправляет вызовы на наш
HTTP-сервер, добавляя заголовок авторизации.

Запуск (обычно его запускает Claude Desktop сам, по конфигу):
    python mcp_bridge.py http://172.20.0.12:8765/mcp ТОКЕН

Требует: requests  (python -m pip install requests)
"""

import json
import sys

import requests

# На Windows stdin/stdout по умолчанию в cp1251 - кириллица в именах
# объектов 1С бьётся в обе стороны. Принудительно ставим UTF-8.
try:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

URL = sys.argv[1] if len(sys.argv) > 1 else "http://172.20.0.12:8765/mcp"
TOKEN = sys.argv[2] if len(sys.argv) > 2 else ""

HEADERS = {
    "X-Auth-Token": TOKEN,
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}

INIT_MESSAGE = None      # запрос initialize - для переустановки сессии

session = requests.Session()
session.trust_env = False          # игнорируем системный прокси: адрес внутренний


def log(msg):
    """Диагностика идёт в stderr - Claude показывает её в логах сервера."""
    print(f"[bridge] {msg}", file=sys.stderr, flush=True)


def parse_response(resp):
    """Ответ приходит как JSON или как SSE-поток (строки data: ...)."""
    resp.encoding = "utf-8"
    text = resp.text
    try:
        return json.loads(text)
    except Exception:
        pass
    chunks = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
    if chunks:
        for candidate in ("".join(chunks), *reversed(chunks)):
            try:
                return json.loads(candidate)
            except Exception:
                continue
    return None


def main():
    log(f"старт, сервер: {URL}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except Exception as e:
            log(f"не разобрал входящее сообщение: {e}")
            continue

        # Версию протокола берём из запроса клиента - так она заведомо
        # совпадает с той, что ждёт сервер (иначе он отвечает 421).
        if message.get("method") == "initialize":
            global INIT_MESSAGE
            INIT_MESSAGE = line          # пригодится для восстановления сессии
            ver = (message.get("params") or {}).get("protocolVersion")
            if ver:
                HEADERS["MCP-Protocol-Version"] = ver
                log(f"версия протокола: {ver}")
            HEADERS.pop("mcp-session-id", None)

        try:
            resp = session.post(URL, data=line.encode("utf-8"),
                                headers=HEADERS, timeout=300)
        except Exception as e:
            log(f"ошибка запроса к серверу: {e}")
            if message.get("id") is not None:
                err = {"jsonrpc": "2.0", "id": message["id"],
                       "error": {"code": -32000, "message": f"bridge: {e}"}}
                print(json.dumps(err), flush=True)
            continue

        # Сессия MCP: сервер выдаёт id при initialize, дальше его надо слать
        sid = resp.headers.get("mcp-session-id")
        if sid and HEADERS.get("mcp-session-id") != sid:
            HEADERS["mcp-session-id"] = sid
            log(f"сессия установлена: {sid}")

        # Сервер перезапустили - наша сессия умерла. Он отвечает 404/400/421
        # (в зависимости от версии). Сбрасываем сессию, заново здороваемся
        # и повторяем запрос: клиент этого даже не замечает.
        if resp.status_code in (400, 404, 421):
            log(f"{resp.status_code}: сессия недействительна, переустанавливаю")
            HEADERS.pop("mcp-session-id", None)
            try:
                if INIT_MESSAGE and message.get("method") != "initialize":
                    r0 = session.post(URL, data=INIT_MESSAGE.encode("utf-8"),
                                      headers=HEADERS, timeout=120)
                    sid = r0.headers.get("mcp-session-id")
                    if sid:
                        HEADERS["mcp-session-id"] = sid
                    # подтверждаем готовность, иначе сервер не примет вызовы
                    session.post(URL, headers=HEADERS, timeout=60,
                                 data=json.dumps(
                                     {"jsonrpc": "2.0",
                                      "method": "notifications/initialized"}
                                 ).encode("utf-8"))
                resp = session.post(URL, data=line.encode("utf-8"),
                                    headers=HEADERS, timeout=300)
                sid = resp.headers.get("mcp-session-id")
                if sid:
                    HEADERS["mcp-session-id"] = sid
                log(f"сессия восстановлена, повтор дал {resp.status_code}")
            except Exception as e:
                log(f"восстановление не удалось: {e}")

        if resp.status_code >= 400:
            log(f"HTTP {resp.status_code}: {resp.text[:300]}")
        if resp.status_code == 401:
            log("401: сервер не принял токен")
        elif resp.status_code == 403:
            log("403: IP не в белом списке сервера (ALLOWED_IP_PREFIXES)")

        # Уведомления (без id) ответа не требуют
        if message.get("id") is None:
            continue

        data = parse_response(resp)
        if data is None:
            log(f"пустой/непонятный ответ, код {resp.status_code}")
            err = {"jsonrpc": "2.0", "id": message["id"],
                   "error": {"code": -32000,
                             "message": f"bridge: HTTP {resp.status_code}"}}
            print(json.dumps(err), flush=True)
        else:
            print(json.dumps(data, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()