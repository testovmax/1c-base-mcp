# -*- coding: utf-8 -*-
"""
mcp_base_server.py - MCP-сервер работы с ДЕМО-базой 1С через COM.

Экономичная версия: короткие описания инструментов, фильтры и пагинация
вместо больших выгрузок, обрезка длинных значений. Контекст агента
тратится на задачу, а не на простыни списков.

Запуск (32-битным Python, т.к. COM-коннектор 32-битный):
    C:\\Python312-32\\python.exe C:\\1c-mcp\\mcp_base_server.py
"""

import json
import threading

import pythoncom
import win32com.client
from mcp.server.fastmcp import FastMCP

import base_config as cfg

mcp = FastMCP("1c-base")

# -- Лимиты вывода (можно переопределить в base_config.py) --------------------
MAX_ROWS = getattr(cfg, "MAX_ROWS", 50)        # строк в ответе запроса
MAX_ITEMS = getattr(cfg, "MAX_ITEMS", 40)      # элементов в списках
MAX_CELL = getattr(cfg, "MAX_CELL", 60)        # символов в одной ячейке
MAX_CHARS = getattr(cfg, "MAX_CHARS", 4000)    # символов во всём ответе

_local = threading.local()
_lock = threading.Lock()

_KINDS = {
    "Справочники": "Catalogs",
    "Документы": "Documents",
    "РегистрыСведений": "InformationRegisters",
    "РегистрыНакопления": "AccumulationRegisters",
    "Перечисления": "Enums",
    "ПланыВидовХарактеристик": "ChartsOfCharacteristicTypes",
    "Обработки": "DataProcessors",
    "Отчеты": "Reports",
}


def get_conn():
    """Соединение с базой. COM требует инициализации в каждом потоке."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        with _lock:
            pythoncom.CoInitialize()
            connector = win32com.client.Dispatch(cfg.COM_CONNECTOR)
            conn = connector.Connect(cfg.connection_string())
            _local.conn = conn
    return conn


def _guard_write():
    if getattr(cfg, "READONLY", False):
        raise PermissionError("Сервер в режиме только чтение (READONLY=True).")


def _cut(text, limit=MAX_CHARS):
    """Обрезаем длинный ответ, честно предупреждая об этом."""
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[обрезано, всего {len(text)} символов]"


def _fmt(value, limit=MAX_CELL):
    """Значение 1С -> короткая строка."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str):
        try:
            value = str(get_conn().String(value))
        except Exception:
            try:
                value = str(value)
            except Exception:
                return "?"
    value = value.strip()
    return value if len(value) <= limit else value[:limit] + "…"


_PREFIX = {
    "Справочник": "Спр.",
    "Документ": "Док.",
    "Перечисление": "Перечисл.",
    "ПланВидовХарактеристик": "ПВХ.",
    "БизнесПроцесс": "БП.",
    "Задача": "Задача.",
}


def _type_str(type_description):
    """Типы реквизита короткой строкой.

    Для ссылочных типов даём ИМЯ объекта (Спр.Номенклатура), а не синоним:
    агенту нужно имя, чтобы писать код и запросы.
    """
    try:
        conn = get_conn()
        names = []
        for tp in type_description.Types():
            name = None
            # Ссылочные типы: достаём имя объекта из метаданных
            try:
                meta = conn.Metadata.FindByType(tp)
                if meta is not None:
                    full = str(meta.FullName())          # "Справочник.Номенклатура"
                    kind, _, obj = full.partition(".")
                    name = _PREFIX.get(kind, kind + ".") + obj
            except Exception:
                pass
            if not name:
                # Примитивные типы: Строка, Число, Дата, Булево
                try:
                    name = str(conn.String(tp))
                except Exception:
                    name = "?"
            names.append(name)
        return "/".join(names) if names else "?"
    except Exception:
        return "?"


def _meta_collection(kind):
    prop = _KINDS.get(kind)
    if not prop:
        raise ValueError(f"kind: {', '.join(_KINDS)}")
    return getattr(get_conn().Metadata, prop)


@mcp.tool()
def list_metadata(kind: str = "Справочники", filter: str = "",
                  limit: int = MAX_ITEMS) -> str:
    """Найти объекты метаданных по подстроке имени.

    kind: Справочники|Документы|РегистрыСведений|РегистрыНакопления|
          Перечисления|ПланыВидовХарактеристик|Обработки|Отчеты
    filter: часть имени, например "Контраг". Пусто - первые limit имён.
    """
    try:
        coll = _meta_collection(kind)
    except Exception as e:
        return f"Ошибка: {e}"
    names = [coll.Get(i).Name for i in range(coll.Count())]
    total = len(names)
    if filter:
        low = filter.lower()
        names = [n for n in names if low in n.lower()]
    shown = names[:limit]
    head = f"{kind}: всего {total}"
    if filter:
        head += f", по «{filter}» найдено {len(names)}"
    if len(names) > limit:
        head += f", показаны первые {limit}"
    return _cut(head + "\n" + "\n".join(shown))


@mcp.tool()
def describe_object(kind: str, name: str, filter: str = "",
                    tables: bool = False) -> str:
    """Реквизиты объекта (имя : тип). Вызывать перед созданием данных.

    kind: Справочник|Документ|РегистрСведений|РегистрНакопления
    filter: только реквизиты с этой подстрокой в имени.
    tables: True - раскрыть состав табличных частей.
    """
    prop = {"Справочник": "Catalogs", "Документ": "Documents",
            "РегистрСведений": "InformationRegisters",
            "РегистрНакопления": "AccumulationRegisters"}.get(kind)
    if not prop:
        return "kind: Справочник|Документ|РегистрСведений|РегистрНакопления"
    try:
        meta = getattr(get_conn().Metadata, prop).Find(name)
        if meta is None:
            return f"{kind} «{name}» не найден (проверь через list_metadata)."
        out = [f"{kind}.{name}"]

        attrs = meta.Attributes
        rows = []
        for i in range(attrs.Count()):
            a = attrs.Get(i)
            if filter and filter.lower() not in a.Name.lower():
                continue
            rows.append(f"{a.Name} : {_type_str(a.Type)}")
        out.append(f"Реквизиты ({len(rows)} из {attrs.Count()}):" if filter
                   else f"Реквизиты ({attrs.Count()}):")
        cap = MAX_ITEMS * 2
        out.extend(rows[:cap])
        if len(rows) > cap:
            out.append(f"...ещё {len(rows) - cap}, уточни filter")

        ts = meta.TabularSections
        if ts.Count() and not tables:
            tnames = [ts.Get(i).Name for i in range(ts.Count())]
            out.append("Табличные части: " + ", ".join(tnames)
                       + " (tables=True - состав)")
        elif ts.Count():
            for i in range(ts.Count()):
                t = ts.Get(i)
                out.append(f"ТЧ {t.Name}:")
                ta = t.Attributes
                for j in range(ta.Count()):
                    x = ta.Get(j)
                    out.append(f"  {x.Name} : {_type_str(x.Type)}")
    except Exception as e:
        return f"Ошибка: {e}"
    return _cut("\n".join(out))


@mcp.tool()
def run_query(query_text: str, limit: int = 20) -> str:
    """Запрос на языке 1С (только чтение). Результат - таблица TSV.

    Выбирай только нужные поля: "ВЫБРАТЬ *" съедает контекст.
    """
    limit = min(limit, MAX_ROWS)
    try:
        conn = get_conn()
        q = conn.NewObject("Query")
        q.Text = query_text
        result = q.Execute()
        cols = [result.Columns.Get(i).Name for i in range(result.Columns.Count())]
        sel = result.Choose()
        rows = []
        more = False
        while sel.Next():
            if len(rows) >= limit:
                more = True
                break
            rows.append([_fmt(getattr(sel, c)) for c in cols])
    except Exception as e:
        return f"Ошибка запроса: {e}"
    if not rows:
        return "0 строк."
    body = "\t".join(cols) + "\n" + "\n".join("\t".join(r) for r in rows)
    tail = f"\n[показано {len(rows)}, есть ещё]" if more else ""
    return _cut(body + tail)


@mcp.tool()
def count_data(kind: str, name: str, condition: str = "") -> str:
    """Количество записей. condition - условие ГДЕ без слова ГДЕ."""
    table = {"Справочник": "Справочник", "Документ": "Документ"}.get(kind)
    if not table:
        return 'kind: "Справочник" или "Документ"'
    where = f" ГДЕ {condition}" if condition else ""
    try:
        conn = get_conn()
        q = conn.NewObject("Query")
        q.Text = f"ВЫБРАТЬ КОЛИЧЕСТВО(*) КАК Всего ИЗ {table}.{name}{where}"
        sel = q.Execute().Choose()
        sel.Next()
        return str(sel.Всего)
    except Exception as e:
        return f"Ошибка: {e}"


def _set_attr(conn, obj, key, value):
    """Проставить реквизит; строку для ссылочного типа ищем по наименованию."""
    try:
        current = getattr(obj, key)
    except Exception:
        raise ValueError(f"нет реквизита «{key}» (см. describe_object)")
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
def create_element(catalog: str, fields: str, folder: bool = False) -> str:
    """Создать элемент справочника.

    fields: JSON реквизитов, ссылочные - строкой-наименованием.
            {"Наименование": "Диск R16", "Артикул": "D-16"}
    """
    try:
        _guard_write()
        data = json.loads(fields)
    except Exception as e:
        return f"Ошибка: {e}"
    try:
        conn = get_conn()
        mgr = getattr(conn.Catalogs, catalog)
        obj = mgr.CreateFolder() if folder else mgr.CreateItem()
        for key, value in data.items():
            _set_attr(conn, obj, key, value)
        obj.Write()
        return f"OK {catalog}: {_fmt(obj.Ref)}"
    except Exception as e:
        return f"Ошибка создания: {e}"


@mcp.tool()
def create_document(document: str, header: str, tables: str = "{}",
                    post: bool = False) -> str:
    """Создать документ.

    header: JSON шапки, дата строкой "2026-01-15".
    tables: JSON табличных частей {"Товары": [{"Номенклатура": "Диск"}]}
    post: True - провести.
    """
    try:
        _guard_write()
        head = json.loads(header)
        tabs = json.loads(tables) if tables else {}
    except Exception as e:
        return f"Ошибка: {e}"
    try:
        conn = get_conn()
        doc = getattr(conn.Documents, document).CreateDocument()
        for key, value in head.items():
            if key == "Дата" and isinstance(value, str):
                doc.Дата = conn.NewObject("Date", *[int(p) for p in value.split("-")])
                continue
            _set_attr(conn, doc, key, value)
        for tname, rows in tabs.items():
            ts = getattr(doc, tname)
            for row_data in rows:
                row = ts.Add()
                for key, value in row_data.items():
                    _set_attr(conn, row, key, value)
        if post:
            doc.Write(conn.NewObject("DocumentWriteMode").Posting)
        else:
            doc.Write()
        return f"OK {document} №{doc.Номер}" + (" (проведён)" if post else "")
    except Exception as e:
        return f"Ошибка создания документа: {e}"


@mcp.tool()
def execute_code(code: str, in_transaction: bool = False) -> str:
    """Выполнить код 1С (нужна runner.epf). Для массовых операций.

    Результат вернуть через переменную Результат.
    in_transaction: True - при ошибке всё откатится.
    """
    import os
    if getattr(cfg, "READONLY", False):
        return "Сервер в режиме только чтение (READONLY=True)."
    if not os.path.isfile(cfg.RUNNER_EPF):
        return (f"runner.epf не найдена: {cfg.RUNNER_EPF}. "
                "Собери её или используй create_element/create_document.")
    try:
        conn = get_conn()
        processor = conn.ExternalDataProcessors.Create(cfg.RUNNER_EPF, False)
        return _cut(str(processor.ВыполнитьКод(code, in_transaction)))
    except Exception as e:
        return f"Ошибка выполнения: {e}"


# --- Сетевой запуск: HTTP + токен и IP-фильтр -------------------------------
def _build_app():
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    cfg.validate()

    # Библиотека MCP защищается от DNS-rebinding и по умолчанию принимает
    # только Host: localhost, отвечая "421 Invalid Host header" на сетевые
    # запросы. Мы за токеном и IP-фильтром в закрытой сети - отключаем.
    try:
        from mcp.server.transport_security import TransportSecuritySettings
        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
        print("[ok] DNS-rebinding protection отключена (доступ по сети разрешён)")
    except Exception as e:
        print(f"[warn] transport_security: {e}")

    inner = mcp.streamable_http_app()

    class Auth(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            # OAuth-обнаружение: без 404 клиенты уходят в регистрацию и падают
            if request.url.path.startswith("/.well-known"):
                return JSONResponse({"error": "no oauth"}, status_code=404)

            prefixes = getattr(cfg, "ALLOWED_IP_PREFIXES", [])
            if prefixes:
                client = request.client.host if request.client else ""
                if not any(client.startswith(p) for p in prefixes):
                    return JSONResponse({"error": "IP not allowed"}, status_code=403)

            token = (request.headers.get("X-Auth-Token")
                     or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                     or request.query_params.get("token", ""))
            if token != cfg.AUTH_TOKEN:
                return JSONResponse({"error": "bad or missing token"}, status_code=401)
            return await call_next(request)

    app = Starlette(routes=inner.routes, lifespan=inner.router.lifespan_context)
    app.add_middleware(Auth)
    return app


if __name__ == "__main__":
    import uvicorn
    print(f"MCP 1c-base слушает http://{cfg.HOST}:{cfg.PORT}/mcp")
    print(f"База: {cfg.REF} на {cfg.SRVR}"
          + (" [ТОЛЬКО ЧТЕНИЕ]" if getattr(cfg, "READONLY", False) else ""))
    print(f"Лимиты: строк {MAX_ROWS}, символов {MAX_CHARS}")
    print("Авторизация: X-Auth-Token или Authorization: Bearer <token>")
    uvicorn.run(_build_app(), host=cfg.HOST, port=cfg.PORT, log_level="warning")
