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
import os
import sys

import requests

URL = (
    sys.argv[1]
    if len(sys.argv) > 1
    else os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8765/mcp")
)
TOKEN = sys.argv[2] if len(sys.argv) > 2 else os.getenv("MCP_AUTH_TOKEN", "")

HEADERS = {
    "X-Auth-Token": TOKEN,
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
    "Host": "localhost",
}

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
    if not TOKEN:
        log("не задан токен: передай второй аргумент или MCP_AUTH_TOKEN")
        sys.exit(2)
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

        # 421 = сервер потерял/не принял сессию. Сбрасываем её и повторяем -
        # так мостик сам переживает перезапуск сервера.
        if resp.status_code == 421:
            log("421: сессия не принята, сбрасываю и повторяю запрос")
            HEADERS.pop("mcp-session-id", None)
            try:
                resp = session.post(URL, data=line.encode("utf-8"),
                                    headers=HEADERS, timeout=300)
                sid = resp.headers.get("mcp-session-id")
                if sid:
                    HEADERS["mcp-session-id"] = sid
                    log(f"сессия переустановлена: {sid}")
            except Exception as e:
                log(f"повтор не удался: {e}")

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