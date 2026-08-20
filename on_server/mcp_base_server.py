# -*- coding: utf-8 -*-
"""
mcp_base_server.py - MCP-сервер для работы с ДЕМО-базой 1С через COM.

Инструменты для Claude Code:
  - list_metadata      : какие справочники/документы есть в конфигурации
  - describe_object    : реквизиты и табличные части объекта
  - run_query          : выполнить запрос на языке запросов 1С (только чтение)
  - create_element     : создать элемент справочника
  - create_document    : создать документ (с табличными частями, опц. провести)
  - count_data         : сколько элементов/документов уже есть
  - execute_code       : выполнить произвольный код 1С (нужна runner.epf)

СЕТЕВОЙ РЕЖИМ: сервер запускается НА СЕРВЕРЕ 1С и отдаёт инструменты
по HTTP. Разработчики подключаются по URL - у них ничего не ставится.

Запуск (32-битным Python, т.к. коннектор 32-битный):
    C:\\Python312-32\\python.exe C:\\1c-mcp\\mcp_base_server.py

Требует: pywin32, mcp, uvicorn, зарегистрированный V83.COMConnector.
"""

import json
import threading

import pythoncom
import win32com.client
from mcp.server.fastmcp import FastMCP

import base_config as cfg

mcp = FastMCP("1c-base")

_local = threading.local()
_lock = threading.Lock()


def get_conn():
    """Подключение к базе. COM требует своей инициализации в каждом потоке,
    поэтому соединение храним per-thread."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        with _lock:
            pythoncom.CoInitialize()
            connector = win32com.client.Dispatch(cfg.COM_CONNECTOR)
            conn = connector.Connect(cfg.connection_string())
            _local.conn = conn
    return conn


def _guard_write():
    """Проверка режима только-чтение перед изменением данных."""
    if getattr(cfg, "READONLY", False):
        raise PermissionError("Сервер в режиме только чтение (READONLY=True).")


def _fmt(value):
    """Приводим значение 1С к читаемому для Claude виду."""
    if value is None:
        return None
    try:
        # Ссылки и перечисления -> строковое представление
        if hasattr(value, "Metadata"):
            return str(value)
    except Exception:
        pass
    return str(value)


@mcp.tool()
def list_metadata(kind: str = "Справочники") -> str:
    """Список объектов метаданных демо-базы.

    Args:
        kind: "Справочники", "Документы", "РегистрыСведений",
              "РегистрыНакопления", "ПланыВидовХарактеристик", "Перечисления".

    Returns:
        Имена объектов указанного вида, по одному в строке.
    """
    mapping = {
        "Справочники": "Catalogs",
        "Документы": "Documents",
        "РегистрыСведений": "InformationRegisters",
        "РегистрыНакопления": "AccumulationRegisters",
        "ПланыВидовХарактеристик": "ChartsOfCharacteristicTypes",
        "Перечисления": "Enums",
    }
    prop = mapping.get(kind)
    if not prop:
        return f"Неизвестный вид «{kind}». Доступно: {', '.join(mapping)}"
    try:
        coll = getattr(get_conn().Metadata, prop)
        names = [coll.Get(i).Name for i in range(coll.Count())]
    except Exception as e:
        return f"Ошибка чтения метаданных: {e}"
    return f"{kind} ({len(names)}):\n" + "\n".join(names)


@mcp.tool()
def describe_object(kind: str, name: str) -> str:
    """Структура объекта: реквизиты, типы, табличные части.

    Вызывай ПЕРЕД созданием данных, чтобы знать реальные имена реквизитов.

    Args:
        kind: "Справочник" или "Документ".
        name: имя объекта, например "Номенклатура" или "РеализацияТоваров".
    """
    prop = {"Справочник": "Catalogs", "Документ": "Documents"}.get(kind)
    if not prop:
        return 'kind должен быть "Справочник" или "Документ".'
    try:
        meta = getattr(get_conn().Metadata, prop).Find(name)
        if meta is None:
            return f"{kind} «{name}» не найден."
        out = [f"{kind}.{name} — {meta.Synonym or meta.Name}", "", "Реквизиты:"]
        attrs = meta.Attributes
        for i in range(attrs.Count()):
            a = attrs.Get(i)
            out.append(f"  {a.Name} : {a.Type}")
        ts = meta.TabularSections
        if ts.Count():
            out.append("")
            out.append("Табличные части:")
            for i in range(ts.Count()):
                t = ts.Get(i)
                out.append(f"  {t.Name}:")
                ta = t.Attributes
                for j in range(ta.Count()):
                    x = ta.Get(j)
                    out.append(f"    {x.Name} : {x.Type}")
    except Exception as e:
        return f"Ошибка: {e}"
    return "\n".join(out)


@mcp.tool()
def run_query(query_text: str, limit: int = 50) -> str:
    """Выполнить запрос на языке запросов 1С (ЧТЕНИЕ, ничего не меняет).

    Используй для проверки, что данные создались правильно.

    Args:
        query_text: текст запроса, например
                    "ВЫБРАТЬ Ссылка, Наименование ИЗ Справочник.Номенклатура".
        limit: сколько строк вернуть (максимум из настроек).
    """
    limit = min(limit, cfg.MAX_ROWS)
    try:
        conn = get_conn()
        q = conn.NewObject("Query")
        q.Text = query_text
        sel = q.Execute().Choose()
        cols = None
        rows = []
        while sel.Next() and len(rows) < limit:
            if cols is None:
                cols = [sel.Metadata.Columns.Get(i).Name
                        for i in range(sel.Metadata.Columns.Count())]
            rows.append([_fmt(getattr(sel, c)) for c in cols])
    except Exception as e:
        return f"Ошибка запроса: {e}"
    if not rows:
        return "Запрос вернул 0 строк."
    head = " | ".join(cols)
    body = "\n".join(" | ".join("" if v is None else v for v in r) for r in rows)
    return f"Строк: {len(rows)}\n\n{head}\n{'-' * len(head)}\n{body}"


@mcp.tool()
def create_element(catalog: str, fields: str, folder: bool = False) -> str:
    """Создать элемент справочника в демо-базе.

    Args:
        catalog: имя справочника, например "Номенклатура".
        fields: JSON с реквизитами, например
                {"Наименование": "Диск R16", "Артикул": "D-16"}.
                Ссылочные реквизиты указывай строкой-наименованием -
                сервер найдёт объект по наименованию сам.
        folder: True - создать группу, False - элемент.

    Returns:
        Представление созданного объекта или текст ошибки.
    """
    try:
        _guard_write()
        data = json.loads(fields)
    except Exception as e:
        return f"fields должен быть корректным JSON: {e}"
    try:
        conn = get_conn()
        mgr = getattr(conn.Catalogs, catalog)
        obj = mgr.CreateFolder() if folder else mgr.CreateItem()
        for key, value in data.items():
            _set_attr(conn, obj, key, value, catalog)
        obj.Write()
        return f"Создано: {catalog}.{obj.Наименование if hasattr(obj, 'Наименование') else obj}"
    except Exception as e:
        return f"Ошибка создания: {e}"


def _set_attr(conn, obj, key, value, owner_name=""):
    """Проставить реквизит; строку для ссылочного типа ищем по наименованию."""
    current = None
    try:
        current = getattr(obj, key)
    except Exception:
        raise ValueError(f"Нет реквизита «{key}» (проверь через describe_object)")
    # Если реквизит ссылочный, а передали строку - пробуем найти по имени
    if isinstance(value, str) and current is not None and hasattr(current, "Metadata"):
        try:
            meta_name = current.Metadata().Name
            found = getattr(conn.Catalogs, meta_name).FindByDescription(value)
            if found and not found.IsEmpty():
                setattr(obj, key, found)
                return
        except Exception:
            pass
    setattr(obj, key, value)


@mcp.tool()
def create_document(document: str, header: str, tables: str = "{}",
                    post: bool = False) -> str:
    """Создать документ в демо-базе.

    Args:
        document: имя документа, например "ПоступлениеТоваров".
        header: JSON реквизитов шапки, например
                {"Дата": "2026-01-15", "Контрагент": "ООО Ромашка"}.
        tables: JSON табличных частей, например
                {"Товары": [{"Номенклатура": "Диск R16", "Количество": 4}]}.
        post: True - провести документ, False - только записать.
    """
    try:
        _guard_write()
        head = json.loads(header)
        tabs = json.loads(tables) if tables else {}
    except Exception as e:
        return f"header/tables должны быть корректным JSON: {e}"
    try:
        conn = get_conn()
        doc = getattr(conn.Documents, document).CreateDocument()
        for key, value in head.items():
            if key == "Дата" and isinstance(value, str):
                doc.Дата = conn.NewObject("Date", *[int(p) for p in value.split("-")])
                continue
            _set_attr(conn, doc, key, value, document)
        for tname, rows in tabs.items():
            ts = getattr(doc, tname)
            for row_data in rows:
                row = ts.Add()
                for key, value in row_data.items():
                    _set_attr(conn, row, key, value, document)
        if post:
            doc.Write(conn.NewObject("DocumentWriteMode").Posting)
        else:
            doc.Write()
        return f"Создан документ {document} № {doc.Номер} от {doc.Дата}" + (
            " (проведён)" if post else " (записан без проведения)")
    except Exception as e:
        return f"Ошибка создания документа: {e}"


@mcp.tool()
def count_data(kind: str, name: str) -> str:
    """Сколько записей уже есть в справочнике или документе.

    Args:
        kind: "Справочник" или "Документ".
        name: имя объекта.
    """
    table = {"Справочник": "Справочник", "Документ": "Документ"}.get(kind)
    if not table:
        return 'kind должен быть "Справочник" или "Документ".'
    return run_query(
        f"ВЫБРАТЬ КОЛИЧЕСТВО(*) КАК Всего ИЗ {table}.{name}", limit=1)


@mcp.tool()
def execute_code(code: str) -> str:
    """Выполнить произвольный код на встроенном языке 1С в демо-базе.

    Используй, когда штатных инструментов не хватает: сложные алгоритмы,
    массовое заполнение циклами, проведение цепочками документов.
    Требует подключённой обработки runner.epf.

    Args:
        code: текст кода 1С. Результат верни через переменную Результат,
              например: Результат = "готово";
    """
    import os
    if getattr(cfg, "READONLY", False):
        return "Сервер в режиме только чтение (READONLY=True)."
    if not os.path.isfile(cfg.RUNNER_EPF):
        return (f"Обработка-исполнитель не найдена: {cfg.RUNNER_EPF}\n"
                "Собери runner.epf по инструкции (RUNNER_1C.md) и положи туда, "
                "либо пользуйся create_element / create_document / run_query.")
    try:
        conn = get_conn()
        processor = conn.ExternalDataProcessors.Create(cfg.RUNNER_EPF, False)
        return str(processor.ВыполнитьКод(code))
    except Exception as e:
        return f"Ошибка выполнения кода: {e}"


# --- Сетевой запуск: HTTP + проверка токена и IP ----------------------------
def _build_app():
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    cfg.validate()

    # Библиотека MCP защищается от DNS-rebinding: принимает только те
    # значения Host, что перечислены в TransportSecuritySettings. По
    # умолчанию список пуст, поэтому сетевые запросы получают
    # "421 Invalid Host header". Мы работаем в закрытой сети за токеном
    # и IP-фильтром, поэтому эту проверку отключаем.
    try:
        from mcp.server.transport_security import TransportSecuritySettings
        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
        print("[ok] DNS-rebinding protection отключена (доступ по сети разрешён)")
    except Exception as e:
        print(f"[warn] не удалось настроить transport_security: {e}")

    inner = mcp.streamable_http_app()

    class Auth(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            # OAuth-обнаружение: клиенты (например mcp-remote) сначала
            # спрашивают /.well-known/... Если ответить 401, клиент решит,
            # что нужен OAuth, и упадёт. Пропускаем без токена - там нет
            # маршрутов, вернётся честный 404 = "OAuth не используется".
            if request.url.path.startswith("/.well-known"):
                return JSONResponse({"error": "no oauth"}, status_code=404)

            prefixes = getattr(cfg, "ALLOWED_IP_PREFIXES", [])
            if prefixes:
                client = request.client.host if request.client else ""
                if not any(client.startswith(p) for p in prefixes):
                    return JSONResponse({"error": "IP not allowed"}, status_code=403)
            # Токен принимаем тремя способами - что удобнее клиенту:
            #   1) заголовок X-Auth-Token  (Claude Code, наши скрипты)
            #   2) заголовок Authorization: Bearer <token>
            #   3) параметр в URL ?token=<token>  (Claude Desktop: там в форме
            #      коннектора можно задать только ссылку, без заголовков)
            token = (request.headers.get("X-Auth-Token")
                     or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                     or request.query_params.get("token", ""))
            if token != cfg.AUTH_TOKEN:
                return JSONResponse({"error": "bad or missing token"},
                                    status_code=401)
            return await call_next(request)

    app = Starlette(routes=inner.routes, lifespan=inner.router.lifespan_context)
    app.add_middleware(Auth)
    return app


if __name__ == "__main__":
    import uvicorn
    print(f"MCP 1c-base слушает http://{cfg.HOST}:{cfg.PORT}/mcp")
    print(f"База: {cfg.REF} на {cfg.SRVR}")
    print("Авторизация: X-Auth-Token или Authorization: Bearer <token>")
    print("Токен в URL поддерживается для совместимости, но не рекомендуется.")
    uvicorn.run(_build_app(), host=cfg.HOST, port=cfg.PORT, log_level="info")