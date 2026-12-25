"""Вызовы к запущенной EDT и запись результатов проверок."""

from __future__ import annotations

import fnmatch
import json
import re
import threading
from typing import Any

from .client import Answer, Client
from .names import adapt
from .units import READS

AREAS = {"tool": "Инструмент", "param": "Параметр", "answer": "Формирование ответа", "index": "Свежесть ответа", "contract": "Протокол", "source": "Исходный код", "edit": "Запись в проект"}
# Откуда инструмент берёт данные. На карте это последняя колонка.
SOURCES = {
    "Модель метаданных": "Объекты конфигурации в памяти EDT (BM), прочитанные из файлов .mdo", "Формы и макеты": "Form.form, Template.mxlx, Template.txt, картинки", "Модули BSL": "Тексты модулей и их разбор в EDT",
    "Индекс ссылок": "Индекс Eclipse: где используется объект или метод", "Проверки EDT": "Маркеры ошибок, правила и их настройки", "Каталог платформы": "Типы, методы и функции платформы внутри EDT",
    "Схемы СКД": "Template.dcs и динамические списки", "Файлы проекта": "Каталог проекта на диске: запись и чтение .mdo, .bsl, XML", "Git": "Репозиторий проекта и сравнение версий", "Рабочая область": "Список проектов, задания, диалоги, настройки EDT",
    "Семантический индекс": "Поиск методов по смыслу и по словам", "Журналы и замеры": "Журнал регистрации, технологический журнал, замеры производительности", "Информационная база": "Приложения, запуск, отладка: нужна платформа 1С",
}
NOISE = [(re.compile(r'[^\s"`(]*edtmap-\w+[/\\]+ws-files'), "scan"), (re.compile(r'[^\s"`(]*edtmap-\w+[/\\]+ws-home'), "~"), (re.compile(r'[^\s"`(]*edtmap-\w+[/\\]+ws\b'), "<рабочая область>"),
         (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "<uuid>"), (re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[.\dZ+:]*"), "<время>"), (re.compile(r"(elapsed|durationMs|startedAtMs|elapsedMs|timestampMs)\W+[\d.]+( s)?"), r"\1 <…>"),
         (re.compile(r"cmp-[\w-]+"), "<сравнение>"), (re.compile(r'"(breakpointId|nodeId)": \d+'), r'"\1": <…>'), (re.compile(r"\b(contentHash|hash)\W+[0-9a-f]{12,}"), r"\1 <…>")]


def norm(text: str) -> str:
    for rx, to in NOISE:
        text = rx.sub(to, text)
    return text


class Lab:
    def __init__(self, client: Client, known: list[dict[str, Any]], pages: dict[str, Any] | None = None):
        self.c, self.known = client, known
        self.root = ""  # полный путь папки scan для выпусков, где разрешённые папки ещё не имеют имён
        self.schema: dict[str, dict] = {}
        for n, t in client.tools.items():
            s = t.get("inputSchema", {})
            self.schema[n] = {"description": t.get("description") or "", "params": s.get("properties", {}), "required": s.get("required", []), "write": not (t.get("annotations") or {}).get("readOnlyHint")}
        self.checks: list[dict[str, Any]] = []
        self.calls: dict[str, Answer] = {}
        self.count = 0
        self.used: dict[tuple[str, str], int] = {}
        self.snap: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.unflagged: list[tuple[str, dict, Answer]] = []
        self.crashes: list[tuple[str, dict, Answer]] = []
        self.silent: list[tuple[str, dict, Answer]] = []

    def has(self, tool: str, param: str | None = None) -> bool:
        return tool in self.schema and (param is None or param in self.params(tool))

    def params(self, tool: str) -> dict[str, Any]:
        return self.schema[tool]["params"]

    def call(self, tool: str, args: dict[str, Any] | None = None, keep: bool = False, again: bool = False, timeout: float = 90, follow: bool = True) -> Answer:
        """Вызов инструмента. Одинаковые читающие вызовы не повторяются, если не просить again."""
        args = args or {}
        key = f"{tool} {json.dumps(args, ensure_ascii=False, sort_keys=True)}"
        if key in self.calls and not again:
            return self.calls[key]
        sent = adapt(tool, args, self.params(tool) if tool in self.schema else {})
        if self.root:
            sent = json.loads(re.sub(r'"scan(?=[/"])', lambda _: json.dumps(self.root, ensure_ascii=False)[:-1], json.dumps(sent, ensure_ascii=False)))
        a = self.c.call(tool, sent, timeout, follow)
        if self.root:
            a.text = a.text.replace(self.root, "scan")
        a.tool, a.args = tool, sent  # type: ignore[attr-defined]
        with self.lock:
            self.calls[key] = a
            self.count += 1
            if keep:
                self.snap[key] = {"tool": tool, "args": args, "answer": norm(a.t if a.data is None or not a.text.startswith("OK - ") else json.dumps(a.data, ensure_ascii=False, sort_keys=True, indent=1))[:6000]}
            if not a.error:
                for p in sent:
                    self.used[tool, p] = self.used.get((tool, p), 0) + 1
            if a.silent:
                self.silent.append((tool, sent, a))
            if not a.error and (re.match(r"\s*success: false", a.text) or a.d.get("success") is False):
                self.unflagged.append((tool, sent, a))
            if a.error and re.search(r"NullPointer|ClassCast|IllegalState|java\.lang\.|Cannot invoke|must be of type 'class|Internal error", a.text):
                self.crashes.append((tool, sent, a))
        return a

    def add(self, cid: str, title: str, ok: bool | None, *, tool: str | None = None, param: str | None = None, area: str = "answer", sev: str = "major", cause: str = "", call: Any = None, expected: str = "",
            actual: str = "", note: str = "", table: str | None = None, at: str | None = None) -> bool | None:
        rec: dict[str, Any] = {"id": cid, "title": title, "status": "skip" if ok is None else "pass" if ok else "fail", "tool": tool, "param": param, "area": area, "sev": sev, "cause": cause or cid}
        for k, v in (("table", table or (READS.get(tool or "") or [None])[0]), ("at", at), ("note", note)):
            if v:
                rec[k] = v
        if isinstance(call, Answer):
            rec["call"] = {"tool": call.tool, "args": call.args}  # type: ignore[attr-defined]
            actual = actual or short(call)
        elif call:
            rec["call"] = call
        if ok is not True:
            rec["expected"], rec["actual"] = expected, actual[:1800]
            for k in self.known:
                if any(fnmatch.fnmatchcase(cid, p) for p in k["checks"]) and re.search(k.get("actual", ""), actual, re.S):
                    rec["known"] = {"url": k["url"], "title": k["title"]}
                    break
        elif expected:
            rec["expected"] = expected
        with self.lock:
            self.checks.append(rec)
        return ok

    def try_(self, cid: str, title: str, test: Any, a: Answer, **kw: Any) -> bool:
        """Проверка с защитой: неожиданный вид ответа — это сбой, а не остановка сканера."""
        try:
            ok, note = bool(test(a)), ""
        except Exception as e:  # noqa: BLE001
            ok, note = False, f"Ответ не того вида, что раньше: {type(e).__name__} {e}"
        return bool(self.add(cid, title, ok, call=a, note=note, **kw))


def short(a: Answer, limit: int = 1500) -> str:
    t = a.text
    if a.data is not None and (t.startswith("OK - ") or t.lstrip().startswith("{") or not t):
        t = json.dumps(a.data, ensure_ascii=False)
    t = ("[отказ] " if a.error else "") + (t or ("изображение" if a.image else "пустой ответ"))
    t = re.sub(r"[^\s`\"']*edtmap-[\w-]+", "<врем>", t)
    return t if len(t) <= limit else t[:limit] + f" … (всего {len(t)} знаков)"
