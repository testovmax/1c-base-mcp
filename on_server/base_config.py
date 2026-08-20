# -*- coding: utf-8 -*-
"""
base_config.py - настройки MCP-сервера работы с ДЕМО-базой 1С.

Сервер запускается НА СЕРВЕРЕ 1С и отдаёт инструменты по сети.
Разработчики подключаются по URL, у них ничего не ставится.

Настройки и секреты читаются из переменных окружения. Указывай ТОЛЬКО
базу-песочницу: при отключённом режиме только чтение агент может менять данные.
"""

import os


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} должен быть true/false, 1/0, yes/no или on/off")


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return int(value) if value is not None else default


def _env_list(name: str, default: list[str]) -> list[str]:
    value = os.getenv(name)
    if value is None:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


# -- Подключение к базе (сервер работает на той же машине) --------------------
SRVR = os.getenv("ONEC_SRVR", "localhost")
REF = os.getenv("ONEC_REF", "")
USR = os.getenv("ONEC_USR", "")
PWD = os.getenv("ONEC_PASSWORD", "")

COM_CONNECTOR = os.getenv("ONEC_COM_CONNECTOR", "V83.COMConnector")

# -- Сетевой режим ------------------------------------------------------------
HOST = os.getenv("MCP_HOST", "127.0.0.1")
PORT = _env_int("MCP_PORT", 8765)

# Общий секрет: клиент обязан прислать заголовок X-Auth-Token.
# Сгенерируй длинную случайную строку и передай её через MCP_AUTH_TOKEN.
AUTH_TOKEN = os.getenv("MCP_AUTH_TOKEN", "")

# Кому можно обращаться (префиксы IP). Пустой список = не проверять.
ALLOWED_IP_PREFIXES = _env_list(
    "MCP_ALLOWED_IP_PREFIXES", ["127.0.0.1", "::1"]
)

# -- Runner-обработка (нужна только для execute_code) -------------------------
RUNNER_EPF = os.getenv("MCP_RUNNER_EPF", r"C:\1c-mcp\runner.epf")

# -- Предохранители -----------------------------------------------------------
MAX_ROWS = _env_int("MCP_MAX_ROWS", 200)
READONLY = _env_bool("MCP_READONLY", True)


def validate() -> None:
    """Не даём запустить сервер без обязательных настроек."""
    missing = []
    if not REF:
        missing.append("ONEC_REF")
    if not AUTH_TOKEN:
        missing.append("MCP_AUTH_TOKEN")
    if missing:
        raise RuntimeError(
            "Не заданы обязательные переменные окружения: " + ", ".join(missing)
        )


def connection_string() -> str:
    return f'Srvr="{SRVR}";Ref="{REF}";Usr="{USR}";Pwd="{PWD}";'