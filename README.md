# 1C Base MCP

MCP-сервер для работы AI-агентов с тестовой базой 1С через
`V83.COMConnector`. Сервер запускается рядом с 1С, публикует инструменты по
Streamable HTTP, а локальный Python-мост позволяет подключать stdio-клиенты.

> Проект предназначен только для изолированной демо- или тестовой базы.
> По умолчанию сервер доступен лишь локально и работает в режиме только чтения.

## Возможности

- `list_metadata` — список справочников, документов, регистров и перечислений;
- `describe_object` — реквизиты и табличные части объекта;
- `run_query` — выполнение запросов 1С на чтение;
- `count_data` — подсчёт элементов справочника или документов;
- `create_element` — создание элемента или группы справочника;
- `create_document` — создание и опциональное проведение документа;
- `execute_code` — выполнение кода 1С через внешнюю обработку `runner.epf`.

Инструменты записи и `execute_code` заблокированы, пока
`MCP_READONLY=true`.

## Как это работает

```text
MCP-клиент ──stdio──> mcp_bridge.py ──HTTP + токен──>
mcp_base_server.py ──COM──> тестовая база 1С
```

Клиент с поддержкой Streamable HTTP может обращаться к серверу напрямую,
без `mcp_bridge.py`.

## Требования

На сервере 1С:

- Windows и установленная платформа 1С:Предприятие 8.3;
- зарегистрированный `V83.COMConnector`;
- Python той же разрядности, что и COM-коннектор;
- сетевой доступ к выбранной тестовой информационной базе.

На машине со stdio-клиентом нужен Python 3 и пакет `requests`.

## Установка сервера

```powershell
git clone https://github.com/testovmax/1c-base-mcp.git
cd 1c-base-mcp
C:\Python312-32\python.exe -m pip install -r requirements-server.txt
```

Скопируйте `.env.example` в `.env` и заполните секреты, либо задайте
переменные в том же процессе, из которого будет запущен сервер:

```powershell
$env:ONEC_SRVR = "localhost"
$env:ONEC_REF = "ИмяТестовойБазы"
$env:ONEC_USR = "Пользователь"
$env:ONEC_PASSWORD = "Пароль"

# Сгенерировать значение: python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:MCP_AUTH_TOKEN = "длинный-случайный-токен"

# Для доступа из доверенной локальной сети:
$env:MCP_HOST = "0.0.0.0"
$env:MCP_ALLOWED_IP_PREFIXES = "172.20.,192.168.100.,127.0.0.1"

# Безопасное значение по умолчанию. Для записи явно укажите false.
$env:MCP_READONLY = "true"

C:\Python312-32\python.exe .\on_server\mcp_base_server.py
```

По умолчанию сервер слушает `127.0.0.1:8765`. При сетевом запуске откройте
порт только для доверенных адресов и не публикуйте его напрямую в интернет.

Доступные переменные окружения:

- `ONEC_SRVR`, `ONEC_REF`, `ONEC_USR`, `ONEC_PASSWORD` — подключение к 1С;
- `ONEC_COM_CONNECTOR` — ProgID коннектора, по умолчанию
  `V83.COMConnector`;
- `MCP_HOST`, `MCP_PORT` — адрес и порт HTTP-сервера;
- `MCP_AUTH_TOKEN` — обязательный токен доступа;
- `MCP_ALLOWED_IP_PREFIXES` — разрешённые префиксы IP через запятую;
- `MCP_READONLY` — запрет записи и произвольного кода, по умолчанию `true`;
- `MCP_MAX_ROWS`, `MCP_MAX_ITEMS`, `MCP_MAX_CELL`, `MCP_MAX_CHARS` — лимиты ответа;
- `MCP_RUNNER_EPF` — путь к обработке для `execute_code`.

## Проверка сервера

На машине, имеющей сетевой доступ к серверу:

```powershell
python -m pip install requests
python .\on_server\check_mcp_base.py http://SERVER:8765 $env:MCP_AUTH_TOKEN
```

Скрипт выполняет MCP-рукопожатие и запрашивает список инструментов.

## Подключение stdio-клиента

Установите клиентскую зависимость:

```powershell
python -m pip install -r requirements-client.txt
```

Пример конфигурации MCP-клиента:

```json
{
  "mcpServers": {
    "1c-base": {
      "command": "python",
      "args": [
        "C:\\path\\to\\1c-base-mcp\\mcp_bridge.py",
        "http://SERVER:8765/mcp"
      ],
      "env": {
        "MCP_AUTH_TOKEN": "длинный-случайный-токен"
      }
    }
  }
}
```

Мост также принимает URL из `MCP_SERVER_URL`, а токен можно передать вторым
аргументом. Для прямого HTTP-подключения используйте endpoint
`http://SERVER:8765/mcp` и заголовок `X-Auth-Token` либо
`Authorization: Bearer <token>`.

## Безопасность

- Используйте отдельную тестовую базу без продуктивных данных.
- Оставляйте `MCP_READONLY=true`, если агенту не нужна запись.
- Включайте запись и `execute_code` только на время контролируемой задачи.
- Храните пароль 1С и токен в секретах окружения, не в Git.
- Передавайте токен заголовком. Параметр `?token=` поддерживается только для
  совместимости и может попасть в журналы, историю или прокси.
- Ограничивайте доступ одновременно файрволом и
  `MCP_ALLOWED_IP_PREFIXES`.

## Структура проекта

```text
.
├── mcp_bridge.py                  # stdio ↔ HTTP мост
├── requirements-client.txt
├── requirements-server.txt
└── on_server/
    ├── Runner.epf                 # обработка для execute_code
    ├── base_config.py             # настройки из переменных окружения / .env
    ├── check_mcp_base.py          # проверка MCP-рукопожатия
    ├── mcp_base_server.py         # MCP-сервер и инструменты 1С
    └── start-mcp-base.bat         # циклический запуск на Windows
```
