# -*- coding: utf-8 -*-
"""Проверка сетевого MCP-сервера базы (полное рукопожатие MCP).

Запуск:
    python check_mcp_base.py http://СЕРВЕР:8765 ТОКЕН
"""
import json
import os
import sys

import requests

base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8765"
url = base + "/mcp"

# Токен: аргумент, MCP_AUTH_TOKEN или .env через base_config.py.
if len(sys.argv) > 2:
    token = sys.argv[2]
else:
    token = os.getenv("MCP_AUTH_TOKEN", "")
    if not token:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import base_config
            token = base_config.AUTH_TOKEN
            print("Токен взят из окружения / .env")
        except Exception as e:
            print(f"[FAIL] Токен не задан и не прочитался из base_config.py: {e}")
            sys.exit(1)

if not token:
    print("[FAIL] Токен пуст. Передай его аргументом или через MCP_AUTH_TOKEN.")
    sys.exit(1)

try:
    token.encode("ascii")
except UnicodeEncodeError:
    print("[FAIL] Токен должен быть латиницей. Похоже, ты передал плейсхолдер,")
    print("       а не настоящий токен из base_config.py (AUTH_TOKEN).")
    sys.exit(1)

H = {"X-Auth-Token": token,
     "Content-Type": "application/json",
     "Accept": "application/json, text/event-stream"}


def parse(resp):
    """Ответ приходит либо как JSON, либо как SSE-поток (строки data: ...).
    Длинный JSON может быть разбит на несколько data-строк, поэтому пробуем
    и каждую по отдельности, и их склейку."""
    resp.encoding = "utf-8"      # сервер отдаёт UTF-8, requests угадывает latin-1
    text = resp.text
    # 1. Чистый JSON
    try:
        return json.loads(text)
    except Exception:
        pass
    # 2. SSE: собираем все data-строки
    chunks = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
    if chunks:
        joined = "".join(chunks)
        for candidate in (joined, *reversed(chunks)):
            try:
                return json.loads(candidate)
            except Exception:
                continue
    return {"raw": text[:600]}


# 1. initialize - рукопожатие, получаем session id
init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18",
                   "capabilities": {},
                   "clientInfo": {"name": "check", "version": "1.0"}}}
try:
    r = requests.post(url, json=init, headers=H, timeout=30)
except Exception as e:
    print(f"[FAIL] Сервер недоступен: {e}")
    print("Проверь: запущен ли сервер, открыт ли порт в файрволе.")
    sys.exit(1)

if r.status_code == 401:
    print("[FAIL] Неверный или отсутствующий токен (X-Auth-Token).")
    sys.exit(1)
if r.status_code == 403:
    print("[FAIL] IP не в белом списке (ALLOWED_IP_PREFIXES).")
    sys.exit(1)
if r.status_code != 200:
    print(f"[FAIL] initialize вернул {r.status_code}: {r.text[:300]}")
    sys.exit(1)

sid = r.headers.get("mcp-session-id")
if sid:
    H["mcp-session-id"] = sid
print(f"[OK] Рукопожатие прошло. Session ID: {sid or '(не выдан)'}")

# 2. notifications/initialized - подтверждаем готовность
requests.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"},
              headers=H, timeout=15)

# 3. tools/list - что умеет сервер
r = requests.post(url, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                  headers=H, timeout=30)
data = parse(r)
tools = data.get("result", {}).get("tools", [])
if tools:
    print(f"[OK] Инструментов доступно: {len(tools)}")
    for t in tools:
        print("   -", t.get("name"))
    print()
    print("Сервер готов. Можно прописывать 1c-base в .mcp.json.")
else:
    print(f"[?] Ответ без списка инструментов: {str(data)[:400]}")