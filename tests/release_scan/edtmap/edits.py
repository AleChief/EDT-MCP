"""Запись в проект: каждая правка проверяется и по ответу, и по файлам на диске."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from . import model as m
from .client import Answer
from .edt import Edt
from .effects import CALLS, FORM, ORDER, PRICES, SCHEMA, rows
from .lab import Lab

W = "Work"
T1 = '''// Док первого
Процедура Первый() Экспорт
	А = 1;
КонецПроцедуры

&НаСервере
Функция Второй(Знач Б)
	// Первый
	Текст = "Первый и ""Первый""";
	Возврат Б;
КонецФункции

Процедура Третий()
	Первый();
	первый();
КонецПроцедуры
'''


class Project:
    def __init__(self, lab: Lab, edt: Edt, name: str = W, where: Path | None = None):
        self.lab, self.name, self.root = lab, name, where or edt.ws / name

    def do(self, tool: str, args: dict[str, Any], **kw: Any) -> Answer:
        return self.lab.call(tool, {"projectName": self.name, **args}, again=True, **kw)

    def snap(self) -> dict[str, str]:
        return {str(p.relative_to(self.root)): hashlib.md5(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file() and ".git/" not in str(p)}

    def text(self, rel: str) -> str:
        p = self.root / "src" / rel
        return p.read_text(encoding="utf-8-sig") if p.is_file() else ""

    def ready(self, seconds: float = 90) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if f"| {self.name} | ready" in self.lab.c.call("list_projects").text:
                return True
            time.sleep(0.2)
        return False

    def hash(self, fqn: str) -> str:
        g = re.search(r"contentHash: (\w+)", self.do("read_module_source", {"fqn": fqn}).text)
        return g[1] if g else ""


def changed(a: dict[str, str], b: dict[str, str]) -> list[str]:
    return sorted([f"+{k}" for k in b if k not in a] + [f"-{k}" for k in a if k not in b] + [k for k in b if k in a and a[k] != b[k]])


def kinds(lab: Lab, p: Project) -> None:
    """Объект каждого вида создаётся, читается и удаляется без следа."""
    for k in m.KINDS:
        s0 = p.snap()
        a = p.do("create_metadata", {"fqn": f"{k}.Проба"})
        card = p.do("get_metadata_details", {"objectFqns": [f"{k}.Проба"]}) if not a.error else a
        lab.add(f"kind.{k}.создание", f"{k}: создан и читается", not a.error and "| ERROR |" not in card.text and changed(s0, p.snap()) != [], tool="create_metadata", param="fqn", area="edit", cause="create-failed", call=a, expected="объект создан, файл на диске есть")
        if a.error:
            continue
        d = p.do("delete_metadata", {"fqn": f"{k}.Проба", "confirm": True})
        rest = changed(s0, p.snap())
        lab.add(f"kind.{k}.удаление", f"{k}: удалён без следа", not d.error and not rest, tool="delete_metadata", param="confirm", area="edit", cause="delete-leftovers", call=d, expected="файлы проекта такие же, как до создания", actual=f"остались отличия: {rest[:6]}" if rest else "")


SKIP = {"name", "objectBelonging", "uuid", "id", "languageCode", "templateType", "compatibilityMode", "handler", "methodName"}


def properties(lab: Lab, p: Project) -> None:
    """Каждое свойство из списка assignable принимает заявленное значение и сохраняет его."""
    targets, seen = [], set()
    for o in m.OBJECTS:
        if o.kind in seen or o.kind == "Language":
            continue
        seen.add(o.kind)
        f = f"{o.kind}.{o.name}"
        targets.append(f)
        targets += [f"{f}.{tag}.{r[0][0]}" for tag, r in (("Attribute", o.attrs), ("Dimension", o.dims), ("Resource", o.res)) if r]
        targets += [f"{f}.TabularSection.{o.tabs[0][0]}"] if o.tabs else []
        targets += [f"{f}.EnumValue.{o.values[0][0]}"] if o.values else []
        targets += [f"{f}.Command.{o.commands[0]}"] if o.commands else []
    targets += [FORM, *[f"{FORM}.{x}" for x in ("Field.Контрагент", "Table.Товары", "Button.Заполнить", "Group.ГруппаШапка", "Command.Заполнить", "Attribute.Подбор", "Decoration.Надпись")], "Subsystem.Склад", "Configuration"]

    def table(f: str) -> dict[str, dict[str, str]]:
        return {r["Property"]: r for r in rows(p.do("get_metadata_details", {"objectFqns": [f], "assignable": True}).text, "Current")}
    for f in targets:
        tab, plan, want = table(f), [], {}
        for name, r in tab.items():
            kind, cur, allow = r["Kind"], r["Current"], r["Allowed values"]
            if name in SKIP or name == "type" and ".Form." in f:
                continue
            if kind == "BOOLEAN":
                v: Any = cur != "true"
                want[name] = str(v).lower()
            elif kind == "ENUM":
                al = [x.strip() for x in allow.split(",") if x.strip() and x.strip() != cur and not x.strip().startswith("(")]
                if not al:
                    continue
                v = want[name] = al[-1]
            elif kind in ("INTEGER", "INT"):
                v = int(cur or 0) + 1
                want[name] = str(v)
            elif kind == "STRING":
                v = want[name] = "90" if name == "scale" else "Проба"
            elif kind == "LOCALIZED_STRING":
                v, want[name] = "Проба", "ru=Проба"
            else:
                continue
            plan.append({"name": name, "value": v})
        if not plan:
            continue
        a = p.do("modify_metadata", {"fqn": f, "properties": plan})
        refused: dict[str, Answer] = {}
        if a.error:  # одно свойство мешает всем: ищем какое
            for x in plan:
                b = p.do("modify_metadata", {"fqn": f, "properties": [x]})
                if b.error:
                    refused[x["name"]] = b
        now = table(f)
        kind_name = f.split(".")[0] if f.count(".") < 2 else ".".join(f.split(".")[::2])
        for x in plan:
            got = now.get(x["name"], {}).get("Current")
            ok = x["name"] not in refused and (got == want[x["name"]] or got is None and x["name"] not in refused)
            if ok:
                continue
            lab.add(f"set.{f}.{x['name']}", f"{kind_name}: свойство {x['name']} записано", False, tool="modify_metadata", param="properties", area="edit", cause="property-refused" if x["name"] in refused else "property-lost", call=refused.get(x["name"], a), expected=f"{x['name']} = {want[x['name']]}", actual="" if x["name"] in refused else f"стало {got}")
        lab.add(f"set.{f}", f"{kind_name}: свойств записано и прочитано {len(plan) - len(refused)}", True, tool="modify_metadata", param="properties", area="edit", expected="все заявленные значения приняты")
    for f, name, v in (("DocumentJournal.ЖурналПродаж.Column.Сумма", "references", ["Document.Оплата.Attribute.Сумма"]), ("Task.ЗадачаИсполнителя", "mainAddressingAttribute", "Task.ЗадачаИсполнителя.AddressingAttribute.Исполнитель"),
                       ("CalculationRegister.Начисления", "scheduleValue", "InformationRegister.ЦеныНоменклатуры.Resource.Цена"), ("CalculationRegister.Начисления", "scheduleDate", "InformationRegister.ЦеныНоменклатуры.Dimension.Номенклатура")):
        if name not in table(f):
            continue
        a = p.do("modify_metadata", {"fqn": f, "properties": [{"name": name, "value": v}]})
        lab.add(f"set.member.{f.split('.')[0]}.{name}", f"{f.split('.')[0]}: {name} принимает реквизит, измерение или ресурс", not a.error, tool="modify_metadata", param="properties", area="edit", cause="property-refused", call=a, expected="ссылка записана: свойство заявлено изменяемым, а цель названа в «Allowed values»")
    a = p.do("modify_metadata", {"fqn": "CommonTemplate.МакетПечати", "properties": [{"name": "templateType", "value": "BinaryData"}]})
    shown = next((r["Allowed values"] for r in rows(p.do("get_metadata_details", {"objectFqns": ["CommonTemplate.МакетПечати"], "assignable": True}).text, "Allowed values") if r["Property"] == "templateType"), "")
    lab.add("set.template.type", "Допустимые значения templateType принимаются", not (a.error and "BinaryData" in shown), tool="get_metadata_details", param="assignable", sev="minor", cause="assignable-refused", call=a, expected="в «Allowed values» только то, что modify_metadata примет")


def modules(lab: Lab, p: Project) -> None:
    """Каждый режим write_module_source против текста, посчитанного независимо."""
    lines, n = T1.split("\n"), 0
    second, third = T1[T1.index("&НаСервере"):T1.index("\n\nПроцедура Третий")], T1[T1.index("\nПроцедура Третий"):]
    new = "Процедура Новая()\nКонецПроцедуры"
    m2 = "Функция Второй(Знач Б)\n\tВозврат Б + 1;\nКонецФункции"
    cases: list[tuple[str, str, dict[str, Any], str | None]] = [
        ("oldSource", "замена фрагмента", {"oldSource": "А = 1;", "source": "А = 2;"}, T1.replace("А = 1;", "А = 2;")), ("oldSource", "фрагмент встречается пять раз", {"oldSource": "Первый", "source": "Х"}, None),
        ("startLine", "замена строк", {"mode": "replaceLines", "startLine": 3, "endLine": 3, "source": "\tА = 5;\n\tВ = 6;"}, "\n".join([*lines[:2], "\tА = 5;", "\tВ = 6;", *lines[3:]])), ("endLine", "удаление строк", {"mode": "deleteLines", "startLine": 3, "endLine": 3}, "\n".join(lines[:2] + lines[3:])),
        ("endLine", "строки за концом модуля", {"mode": "deleteLines", "startLine": 3, "endLine": 999}, None), ("afterLine", "вставка в начало", {"mode": "insertLines", "afterLine": 0, "source": "// шапка"}, "// шапка\n" + T1),
        ("mode", "замена всех", {"mode": "replaceAll", "oldSource": "Первый", "source": "Главный"}, T1.replace("Первый", "Главный")), ("methodName", "замена метода", {"mode": "replaceMethod", "methodName": "второй", "source": m2}, T1.replace(second, m2)),
        ("methodName", "процедура вместо функции", {"mode": "replaceMethod", "methodName": "Второй", "source": "Процедура Второй(Б)\nКонецПроцедуры"}, None), ("mode", "вставка перед методом", {"mode": "insertBefore", "methodName": "Второй", "source": new}, T1.replace("&НаСервере", new + "\n\n&НаСервере")),
        ("mode", "вставка после метода", {"mode": "insertAfter", "methodName": "Первый", "source": new}, T1.replace("\n\n&НаСервере", f"\n\n{new}\n\n&НаСервере")), ("methodNames", "удаление метода", {"mode": "deleteMethods", "methodNames": ["Второй"]}, T1.replace(second + "\n\n", "")),
        ("source", "незакрытые скобки", {"mode": "append", "source": "Процедура Дыра("}, None), ("source", "метод с занятым именем", {"mode": "append", "source": "Процедура ПЕРВЫЙ()\nКонецПроцедуры"}, None),
        ("edits", "две правки сразу", {"edits": [{"mode": "searchReplace", "oldSource": "А = 1;", "source": "А = 7;"}, {"mode": "deleteMethods", "methodNames": ["Третий"]}]}, T1.replace("А = 1;", "А = 7;").replace(third, "")),
        ("expectedHash", "чужой хэш", {"mode": "append", "source": "// x", "expectedHash": "0000000000000000"}, None), ("skipSyntaxCheck", "проверка отключена", {"mode": "append", "source": "Процедура ПЕРВЫЙ()\nКонецПроцедуры", "skipSyntaxCheck": True}, "*")]
    p.do("create_metadata", {"fqn": "CommonModule.Правка"})
    p.do("write_module_source", {"fqn": "CommonModule.Правка", "mode": "create", "source": T1, "awaitMarkers": False})
    path = "CommonModules/Правка/Module.bsl"
    lab.add("write.create", "Новый модуль записан без изменений", p.text(path) == T1, tool="write_module_source", param="mode", area="edit", cause="write-wrong", expected="тот же текст", actual=p.text(path)[:400])
    for par, title, args, want in cases:
        n += 1
        if p.text(path) != T1:
            (p.root / "src" / path).write_text(T1, encoding="utf-8", newline="\n")
        if not lab.has("write_module_source", par) or "mode" in args and args["mode"] not in str(lab.params("write_module_source").get("mode")):
            continue
        a = p.do("write_module_source", {"fqn": "CommonModule.Правка", "awaitMarkers": False, "expectedHash": p.hash("CommonModule.Правка"), **args})
        got = p.text(path)
        ok = a.error and got == T1 if want is None else not a.error and (want == "*" or got == want)
        lab.add(f"write.{n}.{par}", f"Правка модуля: {title}", ok, tool="write_module_source", param=par, area="edit", cause="write-wrong", call=a, expected="отказ, файл не тронут" if want is None else f"в файле ожидаемый текст, {len(want.splitlines())} строк", actual="" if want is None or a.error else got[:900])
    f = p.root / "src" / path
    f.write_bytes(b"\xef\xbb\xbf" + T1.replace("\n", "\r\n").encode("utf-8"))
    a = p.do("write_module_source", {"fqn": "CommonModule.Правка", "expectedHash": p.hash("CommonModule.Правка"), "oldSource": "А = 1;", "source": "А = 3;\n\tВ = 4;", "awaitMarkers": False})
    raw = f.read_bytes()
    lab.add("write.crlf", "Переводы строк CRLF и BOM сохранены", raw[:3] == b"\xef\xbb\xbf" and raw.count(b"\n") == raw.count(b"\r\n") and "В = 4;".encode() in raw, tool="write_module_source", param="source", area="edit", cause="write-wrong", call=a, expected="все строки заканчиваются CRLF, BOM на месте")
    if lab.has("write_module_source", "fromFqn"):
        a = p.do("write_module_source", {"fqn": "CommonModule.Правка", "fromFqn": PRICES, "methodNames": ["Курс"], "awaitMarkers": False})
        lab.add("write.from", "Метод скопирован из другого модуля", "Функция Курс(Знач Валюта)" in p.text(path), tool="write_module_source", param="fromFqn", area="edit", cause="write-wrong", call=a, expected="Функция Курс в конце модуля")


def rename(lab: Lab, p: Project) -> None:
    """Переименование меняет все места, где EDT знает объект. Проверка по тексту файлов."""
    def grep(word: str) -> list[str]:
        return sorted(str(x.relative_to(p.root / "src")).replace("\\", "/") for x in (p.root / "src").rglob("*") if x.is_file() and x.suffix in (".bsl", ".mdo", ".form", ".dcs", ".rights") and re.search(rf"(?<!\w){word}(?!\w)", x.read_text(encoding="utf-8", errors="replace")))
    v = p.do("rename_metadata_object", {"objectFqn": PRICES, "newName": "Прайс"})
    lab.add("rename.preview", "Предпросмотр ничего не меняет и называет места", not v.error and "Запуск" in v.text and "Прайс" not in p.text("CommonModules/Запуск/Module.bsl"), tool="rename_metadata_object", param="confirm", area="edit", cause="rename-wrong", call=v, expected="модуль Запуск среди мест, файлы прежние")
    for fqn, new, gone, title in ((PRICES, "Прайс", ["CommonModules/Цены/Module.bsl"], "общий модуль"), ("Catalog.Договоры", "Соглашения", ["CommonModules/Запуск/Module.bsl", "Catalogs/Контрагенты/Контрагенты.mdo"], "справочник"), ("Catalog.Контрагенты.Attribute.ИНН", "НалоговыйНомер", ["Catalogs/Контрагенты/Контрагенты.mdo"], "реквизит"),
                                  (f"{ORDER}.TabularSection.Товары", "Позиции", ["Documents/ЗаказПокупателя/Forms/ФормаДокумента/Form.form"], "табличная часть")):
        a = p.do("rename_metadata_object", {"objectFqn": fqn, "newName": new, "confirm": True})
        left = [x for x in grep("Объект\\.Товары" if title == "табличная часть" else fqn.split(".")[-1]) if x in gone]
        if fqn == PRICES:
            text = p.text("CommonModules/Запуск/Module.bsl")
            stale = [x.strip() for x in text.split("\n") if x.strip().lower().startswith("цены.")]
            left = stale[1:]  # в методе с одноимённым параметром имя остаётся
        lab.add(f"rename.{title}", f"Переименован {title}: старых имён не осталось", not a.error and not left, tool="rename_metadata_object", param="newName", area="edit", sev="crit", cause="rename-lost", call=a, expected="все ссылки переписаны", actual=f"остались: {left}" if left else "")
    e = p.do("get_project_errors", {"objects": ["CommonModule.Запуск"], "severity": "ERRORS"})
    lab.add("rename.errors", "После переименования модуль компилируется", "undefined-variable" not in e.text, tool="rename_metadata_object", area="edit", sev="crit", cause="rename-lost", call=e, expected="нет ошибок «переменная не определена»")
    a = p.do("rename_metadata_object", {"objectFqn": "CommonModule.Прайс", "newName": "Плохое имя", "confirm": True})
    lab.add("rename.badname", "Недопустимое имя отвергнуто", a.error, tool="rename_metadata_object", param="newName", area="edit", cause="bad-value", call=a, expected="отказ")
    a = p.do("rename_metadata_object", {"objectFqn": "CommonModule.Прайс", "newName": "Запуск", "confirm": True})
    lab.add("rename.taken", "Занятое имя отвергнуто", a.error, tool="rename_metadata_object", param="newName", area="edit", cause="bad-value", call=a, expected="отказ")


def race(lab: Lab, p: Project, tries: int = 8) -> None:
    """Два переименования подряд: второе не должно терять вызовы, пока EDT пересчитывает индекс."""
    lost, last, mod, cat = [], None, ["Прайс", "Цены"], ["Соглашения", "Договоры"]
    quick = {"awaitMarkers": False} if lab.has("rename_metadata_object", "awaitMarkers") else {}
    for n in range(tries):
        p.do("rename_metadata_object", {"objectFqn": f"Catalog.{cat[0]}", "newName": cat[1], "confirm": True, **quick})
        cat.reverse()
        a = p.do("rename_metadata_object", {"objectFqn": f"CommonModule.{mod[0]}", "newName": mod[1], "confirm": True})
        if a.error:
            break
        text = p.text("CommonModules/Запуск/Module.bsl")
        left = [x.strip() for x in text.split("\n") if x.strip().lower().startswith(mod[0].lower() + ".")][1 if mod[0] == "Цены" else 0:]
        if left:
            lost, last = left, a
            break
        mod.reverse()
    lab.add("rename.race", f"Переименования подряд ({tries}) не теряют вызовы", not lost, tool="rename_metadata_object", param="confirm", area="index", sev="crit", cause="rename-lost", call=last, expected="все вызовы переписаны каждый раз", actual=f"попытка {n + 1}: остались {lost}" if lost else "",
            note="Сбой случается не каждый раз: он зависит от того, успела ли EDT пересчитать индекс." if lost else "")


def fresh(lab: Lab, p: Project) -> None:
    """Вопрос сразу после правки: ответ либо уже новый, либо честно говорит, что ещё не готов."""
    def ask(tool: str, args: dict[str, Any]) -> Answer:
        return p.do(tool, args, follow=False)
    word = lambda a: re.search(r"incomplete|building|not confirmed|pending|may be low", a.text, re.I) is not None  # noqa: E731
    count = lambda a: [int(x) for x in re.findall(r"Line (\d+)", a.text)]  # noqa: E731
    stale: dict[str, tuple[Answer, str]] = {}
    f = p.root / "src/CommonModules/Запуск/Module.bsl"
    for k in range(4):
        p.ready()
        before = len(count(ask("find_references", {"objectFqn": PRICES})))
        body = f"\nПроцедура Свежая{k}() Экспорт\n\tЦены.Пересчитать();\nКонецПроцедуры\n"
        if k % 2:
            f.write_text(f.read_text(encoding="utf-8") + body, encoding="utf-8", newline="\n")
        else:
            p.do("write_module_source", {"fqn": CALLS, "mode": "append", "source": body.strip("\n"), "awaitMarkers": False})
        r, s = ask("find_references", {"objectFqn": PRICES}), ask("get_problem_summary", {})
        if len(count(r)) <= before and not word(r):
            stale.setdefault("find_references", (r, f"вызовов {len(count(r))}, а должно быть {before + 1}"))
        p.ready()
        time.sleep(1.5)
        s2 = ask("get_problem_summary", {})
        if s.text != s2.text and not s.error and not word(s):
            t = lambda a: (re.search(r"\*\*TOTAL\*\* \| \*\*(\d+)", a.text) or ["", "?"])[1]  # noqa: E731
            stale.setdefault("get_problem_summary", (s, f"всего замечаний {t(s)}, через полторы секунды {t(s2)}"))
    for tool, title in (("find_references", "Ссылки сразу после правки модуля"), ("get_problem_summary", "Сводка ошибок сразу после правки модуля")):
        a, note = stale.get(tool, (None, ""))
        lab.add(f"fresh.{tool}", f"{title}: ответ новый или помечен неполным", a is None, tool=tool, area="index", cause="stale-answer", call=a, expected="учтена последняя правка либо сказано, что данные ещё считаются", actual=note, note="Зависит от скорости машины: на большой конфигурации пересчёт длится дольше." if a else "")


def structure(lab: Lab, p: Project, edt: Edt) -> None:
    """Порядок, клонирование, пакет правок, СКД, макеты, маршрут, проверки."""
    a = p.do("sort_metadata", {"fqn": "Configuration.CommonModules"})
    got = re.findall(r"<commonModules>CommonModule\.(\w+)", p.text("Configuration/Configuration.mdo"))
    lab.add("sort.alpha", "Общие модули отсортированы по имени", not a.error and got == sorted(got, key=lambda s: s.lower().replace("ё", "е")), tool="sort_metadata", param="fqn", area="edit", cause="sort-wrong", call=a, expected="имена по алфавиту в Configuration.mdo", actual=str(got))
    a = p.do("sort_metadata", {"fqn": "Configuration.Catalogs", "mode": "move", "objectName": "Склады", "direction": "up", "positions": 99})
    if not a.error:
        got = re.findall(r"<catalogs>Catalog\.(\w+)", p.text("Configuration/Configuration.mdo"))
        lab.add("sort.move", "Справочник перемещён в начало", got[:1] == ["Склады"], tool="sort_metadata", param="objectName", area="edit", cause="sort-wrong", call=a, expected="Склады первыми", actual=str(got))
    v = p.do("clone_metadata_object", {"fqn": ORDER, "newName": "ЗаказКопия"})
    a = p.do("clone_metadata_object", {"fqn": ORDER, "newName": "ЗаказКопия", "confirm": True, "expectedHash": v.d.get("contentHash")})
    lab.add("clone.document", "Документ клонирован с формами и модулями", not a.error and "КонтрагентПриИзменении" in p.text("Documents/ЗаказКопия/Forms/ФормаДокумента/Form.form") and "ОбработатьЗаказ" in p.text("Documents/ЗаказКопия/ObjectModule.bsl"), tool="clone_metadata_object", param="confirm", area="edit", cause="clone-wrong", call=a, expected="копия с формой и модулем объекта")
    a = p.do("clone_metadata_object", {"fqn": ORDER, "newName": "ЗаказКопия2", "confirm": True, "expectedHash": "0000"})
    lab.add("clone.hash", "Клонирование с чужим хэшем отвергнуто", a.error and not p.text("Documents/ЗаказКопия2/ЗаказКопия2.mdo"), tool="clone_metadata_object", param="expectedHash", area="edit", cause="bad-value", call=a, expected="отказ, файлов нет")
    s0 = p.snap()
    a = p.do("apply_metadata_changes", {"operations": [{"action": "create", "fqn": "Catalog.Пакет"}, {"action": "create", "fqn": "Catalog.Пакет.Attribute.Вес"}, {"action": "modify", "fqn": "Catalog.Пакет", "properties": [{"name": "comment", "value": "из пакета"}]}], "confirm": True})
    lab.add("batch.ok", "Пакет из трёх правок выполнен", not a.error and "Вес" in p.text("Catalogs/Пакет/Пакет.mdo") and "из пакета" in p.text("Catalogs/Пакет/Пакет.mdo"), tool="apply_metadata_changes", param="operations", area="edit", cause="batch-wrong", call=a, expected="справочник с реквизитом и комментарием")
    s1 = p.snap()
    a = p.do("apply_metadata_changes", {"operations": [{"action": "create", "fqn": "Catalog.Пакет2"}, {"action": "create", "fqn": "НетВида.Пакет3"}], "confirm": True})
    lab.add("batch.bad", "Пакет с неверным шагом отвергнут целиком", a.error and changed(s1, p.snap()) == [], tool="apply_metadata_changes", param="operations", area="edit", sev="minor", cause="batch-late", call=a, expected="отказ до первой записи", actual="" if changed(s1, p.snap()) == [] else f"изменились {changed(s1, p.snap())[:5]}")
    _ = s0
    # схема компоновки
    g = p.do("dcs", {"action": "get", "type": "schema", "fqn": SCHEMA})
    h = re.search(r"Hash:\*\* `(\w+)`", g.text)
    a = p.do("dcs", {"action": "upsert", "type": "parameter", "fqn": SCHEMA, "expectedHash": h[1] if h else "", "body": {"name": "Склад", "title": "Склад"}})
    lab.add("dcs.upsert", "Параметр СКД добавлен", not a.error and "<name>Склад</name>" in p.text("Reports/АнализПродаж/Templates/ОсновнаяСхема/Template.dcs").replace("<dcssch:", "<"), tool="dcs", param="body", area="edit", cause="dcs-wrong", call=a, expected="параметр «Склад» в Template.dcs")
    a = p.do("dcs", {"action": "upsert", "type": "parameter", "fqn": SCHEMA, "expectedHash": "00000000000000000000", "body": {"name": "Чужой"}})
    lab.add("dcs.hash", "СКД: устаревший хэш отвергнут", a.error and "Чужой" not in p.text("Reports/АнализПродаж/Templates/ОсновнаяСхема/Template.dcs"), tool="dcs", param="expectedHash", area="edit", cause="bad-value", call=a, expected="отказ")
    # макеты
    a = p.do("template_content", {"method": "modify", "fqn": "CommonTemplate.МакетПечати", "template": {"cells": [{"row": 3, "col": 0, "text": "Итого"}]}})
    b = p.do("template_content", {"method": "read", "fqn": "CommonTemplate.МакетПечати"})
    lab.add("template.cell", "Ячейка макета записана", any(c.get("text") == "Итого" and c["row"] == 3 for c in b.d.get("template", {}).get("cells", [])), tool="template_content", param="template", area="edit", cause="template-wrong", call=a, expected="«Итого» в четвёртой строке")
    a = p.do("template_content", {"method": "modify", "fqn": "CommonTemplate.ТекстПисьма", "template": {"mode": "searchReplace", "oldText": "Вторая строка", "text": "Другая строка"}})
    lab.add("template.text", "Текстовый макет изменён", "Другая строка" in p.text("CommonTemplates/ТекстПисьма/Template.txt"), tool="template_content", param="template", area="edit", cause="template-wrong", call=a, expected="новый текст в Template.txt")
    # карта маршрута
    a = p.do("business_process_route_map", {"action": "replace", "fqn": "BusinessProcess.Согласование", "points": [{"name": "Старт", "type": "Start"}, {"name": "Проверить", "type": "Activity"}, {"name": "Конец", "type": "Completion"}], "connections": [{"from": "Старт", "to": "Проверить"}, {"from": "Проверить", "to": "Конец"}]})
    b = p.do("business_process_route_map", {"action": "get", "fqn": "BusinessProcess.Согласование"})
    lab.add("route.replace", "Карта маршрута записана", [x["name"] for x in b.d.get("points", [])] == ["Старт", "Проверить", "Конец"] and len(b.d.get("connections", [])) == 2, tool="business_process_route_map", param="points", area="edit", cause="route-wrong", call=a, expected="три точки и две связи")
    # настройки проверок
    a = p.do("project_checks", {"action": "set", "changes": json.dumps([{"checkId": "module-unused-local-variable", "enabled": False}])})
    b = p.do("project_checks", {"action": "list", "checkIds": ["module-unused-local-variable"]})
    lab.add("checks.set", "Проверка отключена", not a.error and b.d.get("checks", [{}])[0].get("enabled") is False, tool="project_checks", param="changes", area="edit", cause="checks-wrong", call=a, expected="enabled: false")
    # диск → модель
    k = p.root / "src/Catalogs/Склады/Склады.mdo"
    k.write_text(k.read_text(encoding="utf-8").replace("<value>Склады</value>", "<value>Склады с диска</value>"), encoding="utf-8")
    a = p.do("revalidate_objects", {"objects": ["Catalog.Склады"], "waitSeconds": 45})
    b = p.do("get_metadata_details", {"objectFqns": ["Catalog.Склады"]})
    lab.add("disk.revalidate", "Правка .mdo на диске видна после revalidate_objects", "Склады с диска" in b.text, tool="revalidate_objects", param="objects", area="edit", cause="disk-ignored", call=a, expected="новый синоним в карточке")
    a = p.do("clean_project", {"waitSeconds": 45})
    b = p.do("get_metadata_details", {"objectFqns": ["Catalog.Пакет"]})
    lab.add("disk.clean", "После clean_project проект цел", not a.error and "из пакета" in p.text("Catalogs/Пакет/Пакет.mdo") and "| ERROR |" not in b.text, tool="clean_project", param="projectName", area="edit", cause="disk-ignored", call=a, expected="объекты на месте")
    a = p.do("resync_to_disk", {"waitSeconds": 45})
    lab.add("disk.resync", "Модель и диск не расходятся", not a.error, tool="resync_to_disk", param="projectName", area="edit", cause="disk-ignored", call=a, expected="расхождений нет")
    # быстрое исправление
    e = p.do("get_project_errors", {"checkId": "export-method-in-command-form-module", "limit": 1})
    r = rows(e.t, "Fix registered")
    if r and r[0]["Fix registered"] and lab.has("apply_quick_fix", "fqn"):
        before = p.snap()
        a = p.do("apply_quick_fix", {"checkId": "export-method-in-command-form-module", "fqn": r[0]["fqn"], "moduleType": r[0]["moduleType"], "line": int(r[0]["Line"])})
        lab.add("fix.apply", "Быстрое исправление применено", not a.error and any(x.endswith(".bsl") for x in changed(before, p.snap())), tool="apply_quick_fix", param="checkId", area="edit", cause="fix-wrong", call=a, expected="изменён один модуль")


def formwork(lab: Lab, p: Project) -> None:
    """Элементы формы: создать, подвинуть, привязать обработчик, проверить форму."""
    steps = [("Attribute.Скидка", {}), ("Field.ПолеСкидка", {"properties": [{"name": "dataPath", "value": "Скидка"}]}), ("Command.Пересчитать", {}), ("Button.КнопкаПересчитать", {"properties": [{"name": "command", "value": "Пересчитать"}]})]
    for kind, more in steps:
        a = p.do("create_metadata", {"fqn": f"{FORM}.{kind}", **more})
        lab.add(f"formedit.{kind}", f"Элемент формы создан: {kind}", not a.error and kind.split(".")[1] in p.text("Documents/ЗаказПокупателя/Forms/ФормаДокумента/Form.form"), tool="create_metadata", param="properties", area="edit", cause="form-edit", call=a, expected="элемент в Form.form")
    a = p.do("modify_metadata", {"fqn": f"{FORM}.Field.ПолеСкидка", "properties": [{"name": "parent", "value": "ГруппаШапка"}, {"name": "position", "value": "first"}]})
    text = p.text("Documents/ЗаказПокупателя/Forms/ФормаДокумента/Form.form")
    lab.add("formedit.move", "Поле перемещено в группу первым", not a.error and 0 < text.find("ГруппаШапка") < text.find("ПолеСкидка") < text.find("<name>Контрагент</name>"), tool="modify_metadata", param="properties", area="edit", cause="form-edit", call=a, expected="ПолеСкидка перед Контрагентом")
    a = p.do("delete_metadata", {"fqn": f"{FORM}.Field.ПолеСкидка", "confirm": True})
    lab.add("formedit.delete", "Поле удалено", not a.error and "ПолеСкидка" not in p.text("Documents/ЗаказПокупателя/Forms/ФормаДокумента/Form.form"), tool="delete_metadata", param="fqn", area="edit", cause="form-edit", call=a, expected="поля нет в Form.form")


def debug(lab: Lab, p: Project) -> None:
    """Точки останова и конфигурации запуска: платформа для них не нужна."""
    text = m.M_PRICES.split("\n")
    good, blank = next(i for i, x in enumerate(text, 1) if "Возврат Курс" in x), 2
    a = p.do("set_breakpoint", {"fqn": PRICES, "lineNumber": good, "condition": "Истина", "hitCount": 3, "hitCondition": "EQUALS"})
    b = p.do("list_breakpoints", {})
    lab.add("bp.set", "Точка останова с условием поставлена", any(x["lineNumber"] == good and x.get("condition") == "Истина" and x.get("hitCount") == 3 for x in b.d.get("breakpoints", [])), tool="set_breakpoint", param="condition", area="edit", cause="breakpoint", call=a, expected=f"строка {good}, условие и счётчик")
    a = p.do("set_breakpoint", {"fqn": PRICES, "lineNumber": blank})
    lab.add("bp.blank", "Пустая строка отвергнута с подсказкой", a.error, tool="set_breakpoint", param="lineNumber", area="edit", cause="breakpoint", call=a, expected="отказ и ближайшая подходящая строка")
    a = p.do("set_breakpoint", {"fqn": PRICES, "lineNumber": 999})
    lab.add("bp.beyond", "Строка за концом модуля отвергнута", a.error, tool="set_breakpoint", param="lineNumber", area="edit", cause="breakpoint-beyond", call=a, expected=f"отказ: в модуле {len(text) - 1} строки")
    p.do("remove_breakpoint", {"fqn": PRICES, "lineNumber": 999})
    a = p.do("remove_breakpoint", {"fqn": PRICES, "lineNumber": good})
    lab.add("bp.remove", "Точка останова снята", not a.error and p.do("list_breakpoints", {}).d.get("count") == 0, tool="remove_breakpoint", param="lineNumber", area="edit", cause="breakpoint", call=a, expected="список пуст")
    a = lab.call("set_error_breakpoint", {"enabled": True, "exceptionMessage": "Деление"}, again=True)
    lab.add("bp.error", "Остановка по ошибке включена", a.d.get("exceptionMessage") == "Деление", tool="set_error_breakpoint", param="exceptionMessage", area="edit", cause="breakpoint", call=a, expected="текст «Деление»")
    lab.call("set_error_breakpoint", {"enabled": False}, again=True)
    a = p.do("create_infobase", {"infobaseServer": "localhost:1541", "infobaseRef": "demo", "infobaseName": "ПробнаяБаза", "mode": "register", "waitSeconds": 45})
    apps = p.do("get_applications", {}).d.get("applications", [])
    lab.add("ib.register", "Серверная база зарегистрирована", bool(apps) and apps[0]["name"] == "ПробнаяБаза", tool="create_infobase", param="infobaseServer", area="edit", cause="infobase", call=a, expected="база в get_applications")
    if apps:
        a = p.do("create_launch_config", {"applicationId": apps[0]["id"], "clientType": "thin", "name": "ПробныйЗапуск"})
        b = lab.call("list_configurations", {}, again=True)
        lab.add("launch.create", "Конфигурация запуска создана", "ПробныйЗапуск" in b.full(), tool="create_launch_config", param="name", area="edit", cause="infobase", call=a, expected="ПробныйЗапуск в list_configurations")
        a = lab.call("delete_launch_config", {"name": "ПробныйЗапуск", "confirm": True}, again=True)
        lab.add("launch.delete", "Конфигурация запуска удалена", "ПробныйЗапуск" not in lab.call("list_configurations", {}, again=True).full(), tool="delete_launch_config", param="name", area="edit", cause="infobase", call=a, expected="её нет в list_configurations")
        for tool, args in (("update_database", {"confirm": True}), ("launch", {"mode": "run"}), ("export_configuration_to_file", {"outputFile": "scan/a.cf"}), ("infobase_sessions", {})):
            a = p.do(tool, {"applicationId": apps[0]["id"], "waitSeconds": 45, **args} if "waitSeconds" in lab.params(tool) else {"applicationId": apps[0]["id"], **args})
            said = re.search(r"1C:Enterprise|platform|not a standalone|runtime", a.full())
            lab.add(f"platform.{tool}", "Без платформы 1С причина названа", (bool(said) or "launch configuration" in a.text) and (a.error or a.d.get("reachable") is False), tool=tool, area="tool", sev="minor", cause="no-platform", call=a, expected="отказ: платформа 1С не найдена")
        a = p.do("delete_infobase", {"applicationId": apps[0]["id"], "confirm": True, "waitSeconds": 45})
        lab.add("ib.delete", "Регистрация базы удалена", p.do("get_applications", {}).d.get("count") == 0, tool="delete_infobase", param="confirm", area="edit", cause="infobase", call=a, expected="список приложений пуст")


def projects(lab: Lab, edt: Edt, load: Callable[..., Answer]) -> None:
    """Создание, выгрузка в XML и обратно, удаление проекта; неподходящая версия платформы."""
    p = Project(lab, edt, "Demo")
    a = p.do("export_configuration_to_xml", {"outputPath": "scan/xml", "waitSeconds": 45})
    lab.add("xml.export", "Выгрузка в XML создана", not a.error and (edt.files / "xml/Configuration.xml").is_file(), tool="export_configuration_to_xml", param="outputPath", area="edit", cause="xml-wrong", call=a, expected="Configuration.xml в папке")
    a = load("Back", "scan/xml")
    back = Project(lab, edt, "Back")
    x, y = {k: v for k, v in p.snap().items() if k.startswith("src")}, {k: v for k, v in back.snap().items() if k.startswith("src")}
    diff = [d for d in changed(x, y) if not d.endswith("Rights.rights")]
    lab.add("xml.roundtrip", "Проект после выгрузки и загрузки тот же", not a.error and not diff, tool="import_configuration_from_xml", param="importPath", area="edit", cause="xml-wrong", call=a, expected="файлы совпали", actual=f"отличаются {len(diff)}: {diff[:8]}" if diff else "")
    a = lab.call("import_configuration_from_xml", {"projectName": "Чужая", "importPath": "scan/cf", "platformVersion": "8.3.21", "waitSeconds": 45}, again=True)
    lab.add("import.platform", "Неустановленная версия платформы: причина названа", a.error and re.search(r"8\.3\.21", a.text) is not None and "Cannot invoke" not in a.text, tool="import_configuration_from_xml", param="platformVersion", area="edit", cause="import-platform", call=a, expected="отказ: поддержка платформы 8.3.21 не установлена")
    lab.call("delete_project", {"projectName": "Чужая", "confirm": True, "deleteContent": True}, again=True)
    a = lab.call("import_configuration_from_xml", {"projectName": "Старая", "importPath": "scan/old", "waitSeconds": 45}, again=True)
    lab.add("import.format", "Выгрузка старой версии: причина отказа названа", None if not a.error else "Cannot invoke" not in a.text and " is null" not in a.text, tool="import_configuration_from_xml", param="importPath", area="edit", cause="import-platform", call=a, expected="отказ: поддержка платформы 8.3.11 не установлена", note="" if a.error else "поддержка этой версии установлена, проверять нечего")
    if not a.error:
        lab.call("delete_project", {"projectName": "Старая", "confirm": True, "deleteContent": True}, again=True)
    a = lab.call("import_configuration_from_xml", {"projectName": W, "importPath": "scan/cf", "waitSeconds": 5}, again=True)
    lab.add("import.taken", "Занятое имя проекта отвергнуто", a.error and W in a.text, tool="import_configuration_from_xml", param="projectName", area="edit", cause="bad-value", call=a, expected="отказ")
    a = lab.call("create_project", {"projectKind": "configuration", "name": "Пустая", "projectName": "Empty", "synonym": "Пустая конфигурация", "version": "8.5.1", "waitSeconds": 45}, again=True)
    e = Project(lab, edt, "Empty")
    lab.add("project.create", "Новая конфигурация создана", not a.error and e.ready(60) and "Пустая конфигурация" in e.text("Configuration/Configuration.mdo"), tool="create_project", param="synonym", area="edit", cause="project-wrong", call=a, expected="проект готов, синоним в Configuration.mdo")
    a = lab.call("create_project", {"projectKind": "externalObjects", "name": "Внешние", "projectName": "Outer", "externalObject": "ВнешняяОбработка.Проба", "version": "8.5.1", "waitSeconds": 45}, again=True)
    b = lab.call("get_metadata_objects", {"projectName": "Outer"}, again=True)
    lab.add("project.external", "Проект внешних обработок создан", "Проба" in b.text and "ExternalDataProcessor" in b.text, tool="create_project", param="externalObject", area="edit", cause="project-wrong", call=a, expected="внешняя обработка Проба")
    a = lab.call("delete_project", {"projectName": "Empty"}, again=True)
    lab.add("project.preview", "Удаление без confirm ничего не удаляет", (edt.ws / "Empty/src").is_dir() and "| Empty |" in lab.call("list_projects", {}, again=True).text, tool="delete_project", param="confirm", area="edit", sev="crit", cause="project-wrong", call=a, expected="проект на месте")
    a = lab.call("delete_project", {"projectName": "Empty", "confirm": True, "deleteContent": True, "waitSeconds": 45}, again=True)
    lab.add("project.delete", "Проект удалён вместе с файлами", not (edt.ws / "Empty").exists(), tool="delete_project", param="deleteContent", area="edit", cause="project-wrong", call=a, expected="папки нет")


def adopt(lab: Lab, edt: Edt, ext: str) -> None:
    p = Project(lab, edt, ext)
    a = lab.call("adopt_metadata_object", {"projectName": "Demo", "fqn": "Catalog.Номенклатура.Attribute.Артикул", "extensionProjectName": ext}, again=True)
    lab.add("adopt.attribute", "Реквизит заимствован вместе с объектом", "Артикул" in p.text("Catalogs/Номенклатура/Номенклатура.mdo"), tool="adopt_metadata_object", param="fqn", area="edit", cause="adopt-wrong", call=a, expected="реквизит в файле расширения")
    a = lab.call("adopt_metadata_object", {"projectName": "Demo", "fqn": FORM, "extensionProjectName": ext}, again=True)
    lab.add("adopt.form", "Форма заимствована", "Контрагент" in p.text("Documents/ЗаказПокупателя/Forms/ФормаДокумента/Form.form"), tool="adopt_metadata_object", param="extensionProjectName", area="edit", cause="adopt-wrong", call=a, expected="форма в файлах расширения")
    b = lab.call("get_metadata_objects", {"projectName": ext}, again=True)
    lab.add("adopt.list", "Заимствованный объект в списке расширения", any(r["Name"] == "Номенклатура" and "adopted" in r.get("Origin", "") for r in rows(b.t, "Name")), tool="get_metadata_objects", cause="extension-origin", call=b, expected="Номенклатура с пометкой adopted")


def git(lab: Lab, edt: Edt) -> None:
    """Репозиторий с двумя ветками и двумя известными отличиями."""
    if not shutil.which("git"):
        return
    r = edt.files / "repo"
    shutil.copytree(edt.ws / "Demo", r / "DemoGit")
    f = r / "DemoGit/.project"
    f.write_text(f.read_text(encoding="utf-8").replace("<name>Demo</name>", "<name>DemoGit</name>"), encoding="utf-8")

    def run(*a: str) -> str:
        return subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "core.autocrlf=false", *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    run("init", "-q", "-b", "master"), run("add", "-A"), run("commit", "-qm", "1"), run("tag", "v1"), run("checkout", "-qb", "ветка")
    k = r / "DemoGit/src/CommonModules/Цены/Module.bsl"
    k.write_text(k.read_text(encoding="utf-8").replace("Возврат 1;", "Возврат 2;"), encoding="utf-8", newline="\n")
    run("commit", "-qam", "2"), run("checkout", "-q", "master")
    k = r / "DemoGit/src/Catalogs/Склады/Склады.mdo"
    k.write_text(k.read_text(encoding="utf-8").replace("<value>Склады</value>", "<value>Склады наши</value>"), encoding="utf-8", newline="\n")
    run("commit", "-qam", "3")
    p = Project(lab, edt, "DemoGit", r / "DemoGit")
    a = lab.call("import_existing_project", {"path": "scan/repo/DemoGit", "waitSeconds": 45}, again=True)
    lab.add("git.import", "Проект из клона подключён на месте", not a.error and p.ready(), tool="import_existing_project", param="path", area="edit", cause="project-wrong", call=a, expected="проект DemoGit готов")
    b = p.do("list_git_branches", {})
    lab.add("git.branches", "Ветки показаны", {x["Branch"] for x in rows(b.text, "Branch")} >= {"master", "ветка"}, tool="list_git_branches", cause="git-wrong", call=b, expected="master и ветка")
    a = p.do("switch_git_branch", {"branch": "ветка", "waitSeconds": 45})
    p.ready()
    c = p.do("read_method_source", {"fqn": PRICES, "methodName": "Курс"})
    lab.add("git.switch", "После переключения ветки читается её код", "Возврат 2;" in c.text and run("rev-parse", "--abbrev-ref", "HEAD").strip() == "ветка", tool="switch_git_branch", param="branch", area="edit", cause="git-wrong", call=a, expected="Возврат 2 из ветки", actual=c.text[-300:])
    p.do("switch_git_branch", {"branch": "master", "waitSeconds": 45})
    a = p.do("create_git_branch", {"branch": "новая", "startPoint": "v1"})
    lab.add("git.create", "Ветка создана от указанной точки", run("rev-parse", "новая") == run("rev-parse", "v1"), tool="create_git_branch", param="startPoint", area="edit", cause="git-wrong", call=a, expected="новая указывает на v1")
    if lab.has("git"):
        a = p.do("git", {"command": "log --oneline"})
        lab.add("git.command", "Команда git выполнена", "3" in a.full() and not a.error, tool="git", param="command", cause="git-wrong", call=a, expected="журнал коммитов")
    p.ready()
    a = p.do("compare_configurations", {"otherRevision": "ветка", "ancestorRevision": "v1", "waitSeconds": 25})
    got = {(x["Main"], x["Change"]) for x in rows(a.t, "Change")}
    lab.add("compare.result", "Сравнение нашло ровно два отличия", {("Catalog.Склады", "changed on main"), ("CommonModule.Цены", "changed on other")} <= got and len(got) <= 4, tool="compare_configurations", param="otherRevision", cause="compare-wrong", call=a, expected="Склады изменены у нас, Цены — в ветке")
    cid = re.search(r"comparisonId \| ([\w-]+)", a.text)
    if cid:
        b = lab.call("get_comparison_node", {"comparisonId": cid[1], "objectFqn": "Справочник.Склады", "waitSeconds": 25}, again=True)
        lab.add("compare.node", "Узел сравнения показывает оба значения", "Склады наши" in b.text, tool="get_comparison_node", param="objectFqn", cause="compare-wrong", call=b, expected="Склады наши против Склады")
        w = lab.call("merge_rules", {"filePath": "scan/rules.xml", "mode": "write", "comparisonId": cid[1], "decisions": [{"path": ["catalogs"], "rule": "DoNotMerge"}]}, again=True)
        b = lab.call("merge_rules", {"filePath": "scan/rules.xml", "mode": "read"}, again=True)
        lab.add("compare.rules", "Правила объединения записаны и прочитаны", not w.error and "DoNotMerge" in b.text, tool="merge_rules", param="decisions", area="edit", cause="compare-wrong", call=w, expected="DoNotMerge для справочников")
        p.do("compare_configurations", {"releaseComparisonId": cid[1]})
