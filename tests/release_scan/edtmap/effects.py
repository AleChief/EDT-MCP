"""Действие каждого параметра: вызов с ним обязан дать заранее известный ответ.

Строка: P(инструмент, параметр, остальные аргументы, значение, проверка, «что ожидаем»).
Проверка получает ответ a и ответ без параметра b (для обязательных b = None).
projectName подставляется сам. Параметр, которого здесь нет, на карте помечен «нет проверки».
"""

from __future__ import annotations

import re
from typing import Any, Callable, NamedTuple

from . import model as m
from .client import Answer

DEMO, EXT = "Demo", "DemoExt"
PRICES, CALLS, ORDERS, COMMON, TRICKY = ("CommonModule." + x for x in ("Цены", "Запуск", "РаботаСЗаказами", "ОбщегоНазначения", "Сложный"))
ORDER, FORM, LIST, SCHEMA = "Document.ЗаказПокупателя", "Document.ЗаказПокупателя.Form.ФормаДокумента", "Document.ЗаказПокупателя.Form.ФормаСписка", "Report.АнализПродаж.Template.ОсновнаяСхема"
BAD_QUERY = "ВЫБРАТЬ К.НетТакого ИЗ Справочник.Контрагенты КАК К"
LOG, TJ = "scan/ev/1Cv8Log", "scan/tj"

# Опорный вызов: обязан вернуть содержательный ответ.
BASE: dict[str, dict[str, Any]] = {
    "find_references": {"objectFqn": "Catalog.Контрагенты"}, "get_configuration_properties": {}, "get_content_assist": {"fqn": CALLS, "line": 2, "column": 7}, "get_metadata_details": {"objectFqns": [ORDER]}, "get_metadata_objects": {},
    "get_method_call_hierarchy": {"fqn": PRICES, "methodName": "Пересчитать"}, "get_module_structure": {"fqn": TRICKY}, "get_outgoing_structures": {"fqn": ORDERS}, "get_platform_documentation": {"typeName": "Array"}, "get_problem_summary": {}, "get_project_errors": {},
    "get_subsystem_content": {"subsystemFqn": "Subsystem.Продажи"}, "get_symbol_info": {"fqn": CALLS, "line": 2, "column": 8}, "get_tool_guide": {"toolName": "list_modules"}, "go_to_definition": {"symbol": "Цены.Пересчитать"}, "list_common_pictures": {}, "list_modules": {}, "list_projects": {},
    "list_subsystems": {}, "read_method_source": {"fqn": CALLS, "methodName": "Прямо"}, "read_module_source": {"fqn": CALLS}, "search_in_code": {"query": "Пересчитать"}, "search_in_dcs": {"query": "Номенклатура"}, "validate_query": {"queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К"},
    "validate_form_model": {"fqn": FORM}, "validate_xdto_package": {"fqn": "XDTOPackage.ФорматОбмена"}, "get_markers": {}, "get_tags": {}, "get_objects_by_tags": {"tags": ["Важное"]}, "get_mcp_history": {}, "get_check_description": {"checkId": "common-module-type"}, "list_configurations": {},
    "list_breakpoints": {}, "get_applications": {}, "list_toolsets": {}, "get_bm_activity": {}, "get_server_status": {}, "get_edt_version": {}, "get_profiling_results": {}, "template_content": {"method": "read", "fqn": "CommonTemplate.МакетПечати"}, "sort_metadata": {"fqn": "Configuration.Catalogs", "mode": "list"},
    "project_checks": {"action": "list"}, "dcs": {"action": "get", "type": "schema", "fqn": SCHEMA}, "debug_status": {}, "get_form_layout_snapshot": {"fqn": FORM}, "get_template_screenshot": {"fqn": "CommonTemplate.МакетПечати"}, "export_common_picture": {"fqn": "CommonPicture.Логотип"},
    "get_event_log": {"logDir": LOG}, "get_tech_log": {"path": TJ}, "edt_dialog": {"action": "list"}, "semantic_index": {"action": "status"}, "business_process_route_map": {"action": "get", "fqn": "BusinessProcess.Согласование"}, "manage_tech_log": {"mode": "preview", "location": "scan/tl", "profile": "db"},
}


class P(NamedTuple):
    tool: str
    param: str
    rest: dict[str, Any]
    value: Any
    test: Callable
    want: str
    sev: str = "major"


def rows(text: str, head: str = "") -> list[dict[str, str]]:
    """Строки таблиц Markdown; head — колонка, по которой выбирается таблица."""
    out: list[dict[str, str]] = []
    names: list[str] | None = None
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            names = None
            continue
        cells = [c.strip().replace("\\|", "|").strip("`") for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if names is None:
            names = cells
        elif not all(re.fullmatch(r":?-+:?", c or "-") for c in cells) and (not head or head in names):
            out.append(dict(zip(names, cells)))
    return out


def col(a: Answer, name: str) -> list[str]:
    return [r[name] for r in rows(a.t, name)]


def n(a: Answer, rx: str = r"\*\*(?:Total|Found|References shown|Total references found|Total matching lines|Total distinct targets|Total calls found):?\*\*:? *\**(\d+)") -> int:
    return int(re.search(rx, a.text)[1])  # type: ignore[index]


def ev(a: Answer) -> list[str]:
    return [e.get("comment", "") for e in a.d["events"]]


def less(a: Answer, b: Answer) -> bool:
    return len(a.full()) < len(b.full())


def refuses(*words: str) -> Callable:
    return lambda a, b=None: a.error and all(w.lower() in a.text.lower() for w in words)


def doc(a: Answer) -> list[str]:
    return re.findall(r"^### (\S.*?) / ", a.text, re.M)


def lineof(text: str, piece: str) -> int:
    return text[: text.index(piece)].count("\n") + 1


CALL_LINES = [2, 6, 7, lineof(m.M_CALLS, "цены.ПЕРЕ")]
EFFECTS = [
    # проекты
    P("list_projects", "format", {}, "json", lambda a, b: {p["name"] for p in a.d["projects"]} >= {DEMO, EXT} and a.d["projects"][0]["state"], "проекты структурой с состоянием"),
    # объекты
    P("get_metadata_objects", "metadataType", {}, "Справочники", lambda a, b: set(col(a, "Type")) == {"Catalog"} and len(col(a, "Name")) == 5, "пять справочников"),
    P("get_metadata_objects", "nameFilter", {}, "НОМЕН", lambda a, b: sorted(col(a, "Name")) == ["Номенклатура", "НоменклатураПрисоединенныеФайлы", "ЦеныНоменклатуры"], "три имени с «номен» в любом регистре"),
    P("get_metadata_objects", "textFilter", {}, "присоединенные", lambda a, b: col(a, "Name") == ["НоменклатураПрисоединенныеФайлы"], "объект найден и по синониму с буквой ё"),
    P("get_metadata_objects", "limit", {}, 3, lambda a, b: len(col(a, "Name")) == 3 and n(a) == n(b) and "offset=3" in a.text, "три строки, полное число и следующая страница"),
    P("get_metadata_objects", "offset", {"limit": 3}, 3, lambda a, b: len(col(a, "Name")) == 3 and not set(col(a, "Name")) & set(col(b, "Name")), "следующие три строки"),
    P("get_metadata_objects", "language", {}, "ru", lambda a, b: "Заказ клиента" in a.text, "русские синонимы"),
    P("get_metadata_details", "objectFqns", {}, ["Справочник.Договоры", "Catalog.Нет"], lambda a, b: "Сумма договора" in a.text and "Catalog.Нет" in a.text and "ERROR" in a.text, "карточка справочника и строка ошибки о втором имени"),
    P("get_metadata_details", "full", {"objectFqns": [ORDER]}, True, lambda a, b: "AccumulationRegister.ТоварыНаСкладах" in a.text and not less(a, b), "движения и прочие свойства"),
    P("get_metadata_details", "assignable", {"objectFqns": ["Catalog.Договоры.Attribute.Сумма"]}, True, lambda a, b: "indexing" in a.text and "DontIndex" in a.text, "свойства, которые можно менять, и допустимые значения"),
    P("get_metadata_details", "language", {"objectFqns": ["Role.Менеджер"]}, "en", lambda a, b: "| Read |" in a.text and "| Чтение |" in b.text, "названия прав по-английски"),
    P("get_metadata_details", "limit", {"objectFqns": ['XDTOPackage.ФорматОбмена.ObjectType."Заказ"']}, 1, lambda a, b: "Номер" in a.text and "Сумма" not in a.text and "Сумма" in b.text, "одно свойство типа XDTO"),
    P("get_metadata_details", "offset", {"objectFqns": ['XDTOPackage.ФорматОбмена.ObjectType."Заказ"']}, 1, lambda a, b: "Сумма" in a.text and "Номер" not in a.text.split("Properties", 1)[-1], "со второго свойства"),
    P("get_metadata_details", "roleObjectOffset", {"objectFqns": ["Role.Менеджер"]}, 1, lambda a, b: "| Document.ЗаказПокупателя | Чтение | allowed" not in a.text and "| Document.ЗаказПокупателя | Чтение | allowed" in b.text, "объекты после первого"),
    P("get_metadata_details", "controlledMismatches", {"projectName": EXT, "objectFqns": ["Configuration"]}, True, lambda a, b: not a.error and a.text != b.text, "строки о контролируемых свойствах расширения"),
    P("list_subsystems", "recursive", {}, False, lambda a, b: n(a) == 3 and n(b) == 6, "только три верхние подсистемы"),
    P("list_subsystems", "nameFilter", {}, "РОЗНИЦА", lambda a, b: col(a, "FQN") == ["Subsystem.Продажи.Subsystem.Розница"], "одна вложенная подсистема"),
    P("list_subsystems", "limit", {}, 2, lambda a, b: len(col(a, "FQN")) == 2 and "of 6" in a.text, "две строки и полное число"),
    P("list_subsystems", "language", {}, "ru", lambda a, b: "Продажи и клиенты" in a.text, "русские синонимы"),
    P("get_subsystem_content", "subsystemFqn", {}, "Подсистема.Продажи.Подсистема.Розница", lambda a, b: "Склады" in a.text and "ЗаказПокупателя" not in a.text, "состав вложенной подсистемы"),
    P("get_subsystem_content", "recursive", {"subsystemFqn": "Subsystem.Продажи"}, True, lambda a, b: "Document.Оплата" in a.text and "Document.Оплата" not in b.text, "добавился состав вложенных"),
    P("get_subsystem_content", "language", {"subsystemFqn": "Subsystem.Продажи"}, "ru", lambda a, b: "Заказ клиента" in a.text, "русские синонимы"),
    P("list_common_pictures", "limit", {}, 1, lambda a, b: "Логотип" in a.text, "одна картинка"),
    P("list_common_pictures", "language", {}, "ru", lambda a, b: "Логотип" in a.text, "русские синонимы"),
    P("export_common_picture", "fqn", {}, "ОбщаяКартинка.Логотип", lambda a, b: a.d["variants"][0]["sizeBytes"] == len(m.PNG), "вариант картинки и её размер"),
    P("export_common_picture", "variant", {"fqn": "CommonPicture.Логотип"}, "best", lambda a, b: len(a.full()) > len(b.full()) or a.image, "сама картинка"),
    P("get_objects_by_tags", "tags", {}, ["Важное"], lambda a, b: "Catalog.Контрагенты" in a.text and "Document.ЗаказПокупателя" in a.text and "Document.Оплата" not in a.text, "объекты с меткой «Важное»"),
    P("get_objects_by_tags", "limit", {"tags": ["Важное"]}, 1, lambda a, b: ("Catalog.Контрагенты" in a.text) != ("Document.ЗаказПокупателя" in a.text), "один объект"),
    P("validate_xdto_package", "fqn", {}, "ПакетXDTO.ФорматОбмена", lambda a, b: "valid" in a.text, "пакет верен"),
    P("validate_xdto_package", "limit", {"fqn": "XDTOPackage.ФорматОбмена"}, 1, lambda a, b: "valid" in a.text, "пакет верен"),
    # модули
    P("list_modules", "metadataType", {}, "commonModules", lambda a, b: n(a) == 6 and n(b) == 43, "шесть общих модулей из 43"),
    P("list_modules", "fqn", {}, "Документ.ЗаказПокупателя", lambda a, b: n(a) == 4, "четыре модуля документа"),
    P("list_modules", "nameFilter", {}, ".form.", lambda a, b: n(a) == 2, "два модуля форм"),
    P("list_modules", "limit", {}, 3, lambda a, b: "3 of 43" in a.text, "три строки и полное число"),
    P("read_module_source", "fqn", {}, PRICES, lambda a, b: source(a) == m.M_PRICES.rstrip("\n"), "текст модуля без изменений"),
    P("read_module_source", "moduleType", {"fqn": ORDER}, "МодульОбъекта", lambda a, b: "ОбработкаПроведения" in a.text and b.error, "модуль объекта; без вида — отказ с перечнем"),
    P("read_module_source", "startLine", {"fqn": PRICES}, 11, lambda a, b: source(a).split("\n")[0].startswith("Функция Пересчитать"), "с 11-й строки"),
    P("read_module_source", "endLine", {"fqn": PRICES}, 1, lambda a, b: source(a) == "#Область ПрограммныйИнтерфейс", "одна строка"),
    P("read_method_source", "fqn", {"methodName": "Курс"}, PRICES, lambda a, b: "Функция Курс(Знач Валюта)" in a.text and "Пересчитать" not in a.text, "только этот метод"),
    P("read_method_source", "methodName", {"fqn": PRICES}, "курс", lambda a, b: "Функция Курс(Знач Валюта)" in a.text, "метод найден без учёта регистра"),
    P("read_method_source", "methodNames", {"fqn": PRICES}, ["Курс", "Нет"], lambda a, b: "Функция Курс" in a.text and "methodsNotFound" in a.text and "Нет" in a.text, "найденный метод и список ненайденных"),
    P("read_method_source", "moduleType", {"fqn": ORDER, "methodName": "ОбработкаПроведения"}, "ObjectModule", lambda a, b: "ОбработатьЗаказ" in a.text, "метод модуля объекта"),
    P("get_module_structure", "fqn", {}, TRICKY, lambda a, b: col(a, "Name") == ["ВыбратьПоУмолчанию", "EnglishName", "БезПробелов", "РазныеСтроки"], "четыре метода, без слов из строк и комментариев"),
    P("get_module_structure", "moduleType", {"fqn": ORDER}, "ObjectModule", lambda a, b: col(a, "Name") == ["ОбработкаПроведения"], "метод модуля объекта"),
    P("get_module_structure", "responseFormat", {"fqn": TRICKY}, "detailed", lambda a, b: "Параметр" in a.text and "Parameters" in a.text and "Parameters" not in b.text, "колонка параметров"),
    P("get_module_structure", "includeComments", {"fqn": PRICES, "responseFormat": "detailed"}, True, lambda a, b: "Возвращает курс валюты" in a.text and "Возвращает курс валюты" not in b.text, "описания методов"),
    P("get_module_structure", "includeVariables", {"fqn": "CommonForm.ФормаВопроса"}, True, lambda a, b: "Счетчик" in a.text and "Счетчик" not in b.text, "переменная модуля"),
    # поиск
    P("search_in_code", "query", {"outputMode": "count"}, "ОБРАБОТАТЬЗАКАЗ", lambda a, b: n(a) == 3, "три строки без учёта регистра"),
    P("search_in_code", "caseSensitive", {"query": "пересчитать", "outputMode": "count"}, True, lambda a, b: n(a) == 0 and n(b) == 9, "ни одной строки в нижнем регистре"),
    P("search_in_code", "isRegex", {"query": "Цены\\.Пере\\w+\\(\\)", "outputMode": "count"}, True, lambda a, b: n(a) == 6 and n(b) == 0, "шесть совпадений выражения"),
    P("search_in_code", "limit", {"query": "Пересчитать", "outputMode": "lines"}, 2, lambda a, b: a.t.count("Module:") == 2 and "of 9" in a.text, "две строки и полное число"),
    P("search_in_code", "maxResults", {"query": "Пересчитать", "outputMode": "lines"}, 2, lambda a, b: a.t.count("Module:") == 2, "две строки"),
    P("search_in_code", "offset", {"query": "Пересчитать", "outputMode": "files", "limit": 1}, 1, lambda a, b: PRICES in a.t and PRICES not in b.t, "второй файл"),
    P("search_in_code", "contextLines", {"query": "Возврат 1;"}, 0, lambda a, b: "Функция Курс" not in a.text and "Функция Курс" in b.text, "без соседних строк"),
    P("search_in_code", "outputMode", {"query": "Пересчитать"}, "files", lambda a, b: sorted(int(x) for x in col(a, "Matching lines")) == [1, 8], "два файла с числом совпадений"),
    P("search_in_code", "metadataType", {"query": "Процедура", "outputMode": "files", "limit": 200}, "commonForms", lambda a, b: "CommonForm.ФормаВопроса" in a.t and PRICES not in a.t, "только общие формы"),
    P("search_in_code", "objects", {"query": "Пересчитать", "outputMode": "count"}, ["запуск"], lambda a, b: n(a) == 8 and n(b) == 9, "только модуль Запуск"),
    P("search_in_code", "objectFqns", {"query": "Пересчитать", "outputMode": "count"}, ["ОбщийМодуль.Цены", "Catalog.Нет"], lambda a, b: n(a) == 1 and "Catalog.Нет" in a.text, "один модуль и перечень ненайденных имён"),
    P("search_in_code", "moduleTypes", {"query": "Процедура", "outputMode": "files", "limit": 200}, ["МодульМенеджера"], lambda a, b: set(col(a, "moduleType")) == {"ManagerModule"}, "только модули менеджеров"),
    P("search_in_code", "includeTextTemplates", {"query": "маркершаблона", "outputMode": "count"}, True, lambda a, b: n(a) == 1 and n(b) == 0, "совпадение в текстовом макете"),
    P("search_in_dcs", "query", {"outputMode": "count"}, "справочник.НОМЕНКЛАТУРА", lambda a, b: n(a) == 1, "одна строка"),
    P("search_in_dcs", "caseSensitive", {"query": "справочник.номенклатура", "outputMode": "count"}, True, lambda a, b: n(a) == 0 and n(b) == 1, "нет совпадений в нижнем регистре"),
    P("search_in_dcs", "isRegex", {"query": "ВЫБРАТЬ\\s+Т", "outputMode": "count"}, True, lambda a, b: n(a) == 1 and n(b) == 0, "совпадение выражения"),
    P("search_in_dcs", "outputMode", {"query": "Номенклатура"}, "files", lambda a, b: SCHEMA in a.text and "```" not in a.text, "таблица файлов"),
    P("search_in_dcs", "contextLines", {"query": "Т.Ссылка"}, 0, lambda a, b: less(a, b), "без соседних строк"),
    P("search_in_dcs", "limit", {"query": "name", "outputMode": "lines"}, 1, lambda a, b: len(re.findall(r":\d+: ", a.text)) == 1 < len(re.findall(r":\d+: ", b.text)), "одна строка"),
    P("search_in_dcs", "offset", {"query": "name", "outputMode": "files"}, 1, lambda a, b: SCHEMA not in a.text and SCHEMA in b.text, "за последним файлом пусто"),
    P("search_in_dcs", "objects", {"query": "Номенклатура", "outputMode": "count"}, ["Нет"], lambda a, b: n(a) == 0 and n(b) == 1, "ни одного файла"),
    P("search_in_dcs", "objectFqns", {"query": "Номенклатура", "outputMode": "count"}, ["Отчет.АнализПродаж"], lambda a, b: n(a) == 1, "схема этого отчёта"),
    # связи
    P("find_references", "objectFqn", {}, "ОбщийМодуль.Цены", lambda a, b: all(f"Line {x}" in a.text for x in CALL_LINES), "четыре строки вызовов"),
    P("find_references", "limit", {"objectFqn": "Catalog.Контрагенты"}, 3, lambda a, b: a.text.split("\n### Event")[0].count("\n- ") == 3 and "limit=3" in a.text, "три ссылки и пометка об остановке"),
    P("find_references", "scope", {"objectFqn": PRICES}, "metadata", lambda a, b: "BSL Modules" not in a.text and "BSL Modules" in b.text, "без ссылок из кода"),
    P("get_method_call_hierarchy", "fqn", {"methodName": "Пересчитать"}, "ОбщийМодуль.Цены", lambda a, b: [int(x) for x in col(a, "Line")][:4] == CALL_LINES, "четыре вызова"),
    P("get_method_call_hierarchy", "methodName", {"fqn": COMMON}, "ОКРУГЛИТЬСУММУ", lambda a, b: "РассчитатьСумму" in a.text, "вызывающий метод, имя без учёта регистра"),
    P("get_method_call_hierarchy", "moduleType", {"fqn": ORDER, "methodName": "ОбработкаПроведения", "direction": "callees"}, "ObjectModule", lambda a, b: "ОбработатьЗаказ" in a.text, "вызовы из модуля объекта"),
    P("get_method_call_hierarchy", "direction", {"fqn": CALLS, "methodName": "ДваРаза"}, "callees", lambda a, b: n(a) == 3 and "ТекущаяДата" in a.text, "три исходящих вызова"),
    P("get_method_call_hierarchy", "depth", {"fqn": COMMON, "methodName": "ОкруглитьСумму"}, 3, lambda a, b: {"ОбработатьЗаказ", "ОбработкаПроведения"} <= set(col(a, "Method")) and "ОбработкаПроведения" not in b.text, "цепочка до обработки проведения"),
    P("get_method_call_hierarchy", "limit", {"fqn": PRICES, "methodName": "Пересчитать"}, 1, lambda a, b: "1 of 4" in a.text, "одна строка и полное число"),
    P("get_method_call_hierarchy", "exactTotal", {"fqn": PRICES, "methodName": "Пересчитать", "limit": 1}, True, lambda a, b: n(a) == 4, "точное число вызовов", "minor"),
    P("get_method_call_hierarchy", "extApiPrefix", {"fqn": CALLS, "direction": "outgoing"}, "ОбщегоНаз", lambda a, b: any(r["Qualifier"] == "ОбщегоНазначения" and r["ExtAPI"] == "yes" for r in rows(a.t, "ExtAPI")) and "yes" not in b.text, "пометка у модуля с этим началом имени"),
    P("get_outgoing_structures", "fqn", {}, "ОбщийМодуль.РаботаСЗаказами", lambda a, b: any(s["keys"] == ["Дата", "Сумма"] for s in a.d["structures"]), "ключи «Дата» и «Сумма»"),
    P("get_outgoing_structures", "method", {"fqn": ORDERS}, "отправитьвобмен", lambda a, b: a.d["structureCount"] == 1 < b.d["structureCount"], "только этот метод"),
    P("get_outgoing_structures", "qualifier", {"fqn": ORDERS}, "Нет", lambda a, b: a.d["structureCount"] == 0 < b.d["structureCount"], "ни одного вызова"),
    P("get_outgoing_structures", "limit", {"fqn": ORDERS}, 1, lambda a, b: a.d["structureCount"] == 1 and a.d["truncated"] is True, "одна запись и truncated"),
    P("get_outgoing_structures", "moduleType", {"fqn": ORDER}, "ObjectModule", lambda a, b: a.d["success"] and b.error, "модуль объекта"),
    P("go_to_definition", "symbol", {}, "Справочник.Контрагенты", lambda a, b: "MetadataObject" in a.text and "Catalog.Контрагенты" in a.t, "объект и его модули"),
    P("go_to_definition", "fqn", {"symbol": "Курс"}, PRICES, lambda a, b: "Функция Курс" in a.text and b.error, "метод модуля; без fqn — отказ"),
    P("go_to_definition", "moduleType", {"symbol": "ОбработкаПроведения", "fqn": ORDER}, "ObjectModule", lambda a, b: "ОбработатьЗаказ" in a.text, "метод модуля объекта"),
    P("go_to_definition", "includeSource", {"symbol": "Цены.Курс"}, False, lambda a, b: "```" not in a.text and "```" in b.text, "без текста метода"),
    P("get_symbol_info", "fqn", {"line": 2, "column": 8}, CALLS, lambda a, b: "Пересчитать" in a.text and "сколько цен изменилось" in a.text, "описание вызванной функции"),
    P("get_symbol_info", "line", {"fqn": CALLS, "column": 2}, 11, lambda a, b: "МодульЦен" in a.text, "переменная в 11-й строке"),
    P("get_symbol_info", "column", {"fqn": CALLS, "line": 2}, 3, lambda a, b: "Цены" in a.text and "Пересчитать" not in a.text, "модуль, а не метод"),
    P("get_symbol_info", "moduleType", {"fqn": ORDER, "line": 2, "column": 20}, "ObjectModule", lambda a, b: "ОбработатьЗаказ" in a.text, "вызов в модуле объекта"),
    P("get_content_assist", "fqn", {"line": 2, "column": 7}, CALLS, lambda a, b: {"Курс", "Пересчитать"} <= heads(a), "методы модуля Цены"),
    P("get_content_assist", "line", {"fqn": CALLS, "column": 7}, 25, lambda a, b: not {"Курс"} & heads(a), "другая строка — другие подсказки"),
    P("get_content_assist", "column", {"fqn": CALLS, "line": 2}, 2, lambda a, b: "Пересчитать" not in heads(a) and a.d["totalProposals"] > 20, "вне модуля — общий список"),
    P("get_content_assist", "limit", {"fqn": CALLS, "line": 2, "column": 7}, 2, lambda a, b: a.d["returnedProposals"] == 2 and a.d["totalProposals"] == b.d["totalProposals"], "две подсказки и полное число"),
    P("get_content_assist", "offset", {"fqn": CALLS, "line": 2, "column": 7}, 2, lambda a, b: a.d["returnedProposals"] == b.d["returnedProposals"] - 2, "без первых двух"),
    P("get_content_assist", "contains", {"fqn": CALLS, "line": 2, "column": 7}, "курс", lambda a, b: heads(a) == {"Курс"}, "только Курс"),
    P("get_content_assist", "moduleType", {"fqn": ORDER, "line": 2, "column": 18}, "ObjectModule", lambda a, b: "ОбработатьЗаказ" in heads(a), "методы модуля РаботаСЗаказами"),
    P("get_content_assist", "extendedDocumentation", {"fqn": CALLS, "line": 2, "column": 7}, True, lambda a, b: len(a.full()) > len(b.full()), "подсказки с описаниями", "minor"),
    # запросы, формы, СКД
    P("validate_query", "queryText", {}, BAD_QUERY, lambda a, b: a.d["valid"] is False and "НетТакого" in a.full(), "ошибка: поля НетТакого нет"),
    P("validate_query", "fqn", {}, ORDERS, lambda a, b: a.d["foundCount"] == 1 and a.d["queries"][0]["valid"] is True, "запрос модуля проверен"),
    P("validate_query", "method", {"fqn": ORDERS}, "РассчитатьСумму", lambda a, b: not a.d.get("queries") and b.d.get("queries"), "в этом методе запросов нет"),
    P("validate_query", "moduleType", {"fqn": ORDER}, "ObjectModule", lambda a, b: not a.error and b.error, "модуль объекта"),
    P("validate_query", "includeFields", {"queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К"}, True, lambda a, b: "ОсновнойДоговор" in a.full() and "ОсновнойДоговор" not in b.full(), "поля источника"),
    P("validate_query", "dcsMode", {"queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К {ГДЕ К.ИНН КАК ИНН}"}, True, lambda a, b: a.d["valid"] is True and a.d["dcsMode"] is True, "режим СКД"),
    P("validate_form_model", "fqn", {}, "Документ.ЗаказПокупателя.Форма.ФормаСписка", lambda a, b: a.d["valid"] is True, "форма верна"),
    P("get_form_layout_snapshot", "mode", {"fqn": FORM}, "full", lambda a, b: "mode: full" in a.text and not a.error, "подробный режим"),
    P("get_form_layout_snapshot", "refresh", {"fqn": FORM}, True, lambda a, b: "success: true" in a.text or a.error, "снимок пересчитан или отказ"),
    P("template_content", "fqn", {"method": "read"}, "ОбщийМакет.МакетПечати", lambda a, b: [x["name"] for x in a.d["template"]["areas"]] == ["Шапка", "Строка"], "области Шапка и Строка"),
    P("template_content", "areaName", {"method": "read", "fqn": "CommonTemplate.МакетПечати"}, "строка", lambda a, b: [c.get("text") or c.get("parameter") for c in a.d["template"]["cells"]] == ["Покупатель", "Контрагент"], "две ячейки области"),
    P("template_content", "limit", {"method": "read", "fqn": "CommonTemplate.МакетПечати"}, 1, lambda a, b: len(a.d["template"]["cells"]) == 1 and a.d["template"]["nextOffset"] == 1, "одна ячейка и следующая страница"),
    P("template_content", "offset", {"method": "read", "fqn": "CommonTemplate.МакетПечати"}, 2, lambda a, b: [c.get("parameter") for c in a.d["template"]["cells"]] == ["Контрагент"], "третья ячейка"),
    P("template_content", "method", {"projectName": None}, "help", lambda a, b: "Methods" in a.full() and not a.error, "справка"),
    P("get_template_screenshot", "fqn", {}, "CommonTemplate.МакетПечати", lambda a, b: len(a.image) > 100, "картинка макета"),
    P("dcs", "type", {"action": "get", "fqn": SCHEMA}, "dataSet", lambda a, b: "Продажи" in a.text, "набор данных Продажи"),
    P("dcs", "action", {"type": "field", "fqn": SCHEMA}, "options", lambda a, b: "periodType" in a.text, "справочник значений"),
    P("dcs", "fqn", {"action": "get", "type": "dynamicList"}, LIST + ".Attribute.Список", lambda a, b: "Dynamic List" in a.text, "динамический список формы"),
    P("dcs", "format", {"action": "get", "type": "schema", "fqn": SCHEMA}, "xml", lambda a, b: "<DataCompositionSchema" in a.full(), "XML схемы"),
    P("dcs", "limit", {"action": "get", "type": "schema", "fqn": SCHEMA, "format": "xml"}, 200, lambda a, b: '"hasMore": true' in js(a) and '"hasMore": true' not in js(b), "часть XML и hasMore"),
    P("dcs", "offset", {"action": "get", "type": "schema", "fqn": SCHEMA, "format": "xml"}, 200, lambda a, b: "<?xml" not in js(a) and "<?xml" in js(b), "XML с 200-го знака"),
    # ошибки и проверки
    P("get_project_errors", "severity", {}, "ERRORS", lambda a, b: 0 < n(a) < n(b) and "undefined-function" in a.text, "только ошибки"),
    P("get_project_errors", "checkId", {}, "undefined-function", lambda a, b: set(col(a, "Check code")) == {"undefined-function"}, "только эта проверка"),
    P("get_project_errors", "objects", {}, ["CommonModule.Сложный"], lambda a, b: col(a, "Location") and all("Сложный" in x for x in col(a, "Location")), "только модуль Сложный"),
    P("get_project_errors", "objectFqns", {}, [TRICKY, "Catalog.Нет"], lambda a, b: "Подождать" in a.full() and "Catalog.Нет" in a.full(), "замечания модуля и перечень ненайденных имён"),
    P("get_project_errors", "modules", {}, [{"fqn": TRICKY}], lambda a, b: "Подождать" in a.text and "РаботаСЗаказами.Модуль" not in a.text, "замечания этого модуля"),
    P("get_project_errors", "limit", {}, 2, lambda a, b: len(col(a, "Check code")) == 2 and n(a) == n(b), "две строки и полное число"),
    P("get_project_errors", "offset", {"limit": 2}, 2, lambda a, b: "showing 3-4" in a.text, "третья и четвёртая строки"),
    P("get_project_errors", "responseFormat", {"limit": 5}, "detailed", lambda a, b: "Has docs" in a.text and "Has docs" not in b.text, "колонка Has docs"),
    P("get_problem_summary", "groupBy", {}, "check", lambda a, b: "common-module-type" in a.text and "common-module-type" not in b.text, "счёт по проверкам"),
    P("get_problem_summary", "top", {"groupBy": "check"}, 2, lambda a, b: "top 2" in a.text or len(rows(a.text, "Check code")) <= 3, "две группы"),
    P("get_problem_summary", "severity", {}, "ERRORS", lambda a, b: a.text != b.text, "счёт только по ошибкам"),
    P("get_problem_summary", "checkId", {}, "undefined-function", lambda a, b: "**1**" in a.text, "одно замечание"),
    P("get_problem_summary", "modules", {}, [{"fqn": TRICKY}], lambda a, b: a.text != b.text and not a.error, "счёт по модулю"),
    P("get_check_description", "checkId", {}, "common-module-type", lambda a, b: "common-module-type" in a.text, "описание проверки"),
    P("project_checks", "checkIds", {"action": "list"}, ["module-unused-local-variable"], lambda a, b: a.d["total"] == 1, "одна проверка"),
    P("project_checks", "limit", {"action": "list"}, 2, lambda a, b: a.d["returned"] == 2 and a.d["total"] > 200, "две проверки и полное число"),
    P("project_checks", "offset", {"action": "list", "limit": 2}, 2, lambda a, b: a.d["checks"][0]["checkId"] != b.d["checks"][0]["checkId"], "следующие две"),
    P("project_checks", "onlyCustomized", {"action": "list"}, True, lambda a, b: a.d["total"] == 0, "изменённых проверок нет"),
    P("project_checks", "action", {}, "profiles", lambda a, b: a.d["profiles"][0]["name"] == "Default", "профили"),
    P("get_markers", "markerKind", {}, "bookmark", lambda a, b: n(a) == 0 and n(b) == 2, "закладок нет, заметок две"),
    P("get_markers", "priority", {}, "high", lambda a, b: n(a) == 1 and "FIXME" in a.text, "одна заметка FIXME"),
    P("get_markers", "objects", {}, ["Цены"], lambda a, b: n(a) == 0 and n(b) == 2, "в этом модуле заметок нет"),
    P("get_markers", "objectFqns", {}, [ORDERS], lambda a, b: n(a) == 2, "две заметки модуля"),
    P("get_markers", "limit", {}, 1, lambda a, b: len(col(a, "Type")) == 1, "одна строка"),
    # справка и сервер
    P("get_platform_documentation", "typeName", {}, "ТаблицаЗначений", lambda a, b: "ValueTable" in a.text and "CopyColumns" in a.text, "тип по русскому имени"),
    P("get_platform_documentation", "category", {"typeName": "СтрНайти"}, "builtin", lambda a, b: "StrFind" in a.text and b.error, "глобальная функция"),
    P("get_platform_documentation", "memberName", {"typeName": "Array"}, "Добавить", lambda a, b: doc(a) == ["Add"], "один метод"),
    P("get_platform_documentation", "memberType", {"typeName": "ValueTable"}, "property", lambda a, b: "## Properties" in a.text and "## Methods" not in a.text, "только свойства"),
    P("get_platform_documentation", "limit", {"typeName": "ValueTable"}, 3, lambda a, b: "limited to 3" in a.text, "три записи и пометка"),
    P("get_platform_documentation", "language", {"typeName": "Array", "responseFormat": "detailed"}, "ru", lambda a, b: "Добавляет" in a.text and "Добавляет" not in b.text, "русское описание"),
    P("get_platform_documentation", "responseFormat", {"typeName": "Array"}, "detailed", lambda a, b: "Parameters" in a.text and "Parameters" not in b.text, "параметры методов"),
    P("get_platform_documentation", "projectName", {"typeName": "Array"}, DEMO, lambda a, b: "Array" in a.text, "справка версии проекта"),
    P("get_tool_guide", "toolName", {}, "find_references", lambda a, b: "find_references" in a.text, "справка инструмента"),
    P("get_tool_guide", "mode", {"toolName": "modify_metadata"}, "summary", lambda a, b: less(a, b) and not a.error, "перечень разделов"),
    P("get_tool_guide", "section", {"toolName": "list_modules"}, "Examples", lambda a, b: "Only common modules" in a.text and less(a, b), "один раздел"),
    P("get_tool_guide", "query", {"toolName": "list_modules"}, "truncation", lambda a, b: "truncation" in a.text.lower() and less(a, b), "места с этим словом"),
    P("get_mcp_history", "limit", {}, 1, lambda a, b: a.d["returned"] == 1, "одна запись"),
    P("get_mcp_history", "tool", {}, "list_projects", lambda a, b: {r["tool"] for r in a.d["records"]} == {"list_projects"}, "только этот инструмент"),
    P("get_mcp_history", "status", {}, "error", lambda a, b: a.d["records"] and {r["status"] for r in a.d["records"]} == {"error"}, "только ошибки"),
    P("get_mcp_history", "minDurationMs", {}, 10 ** 7, lambda a, b: a.d["matched"] == 0, "таких долгих нет"),
    P("get_mcp_history", "sinceMs", {}, 4 * 10 ** 12, lambda a, b: a.d["matched"] == 0, "из будущего записей нет"),
    P("get_mcp_history", "untilMs", {}, 1, lambda a, b: a.d["matched"] == 0, "до 1970 года записей нет"),
    P("get_mcp_history", "includeBodies", {"limit": 1}, True, lambda a, b: "requestJson" in a.full() and "requestJson" not in b.full(), "тексты запросов"),
    P("get_mcp_history", "includeStats", {"limit": 1}, True, lambda a, b: len(a.full()) > len(b.full()), "сводка по инструментам"),
    P("get_bm_activity", "sampleMs", {}, 0, lambda a, b: a.d["sampleMs"] == 0, "без ожидания"),
    P("get_bm_activity", "maxFrames", {"sampleMs": 0}, 1, lambda a, b: len(a.full()) <= len(b.full()) + 200, "короткие стеки", "minor"),
    P("edt_dialog", "action", {}, "list", lambda a, b: a.d["dialogs"] == [], "открытых окон нет"),
    P("list_breakpoints", "projectName", {}, DEMO, lambda a, b: a.d["success"], "точки проекта"),
    P("list_configurations", "type", {}, "client", lambda a, b: a.d["success"], "клиентские конфигурации"),
    # журналы
    P("get_event_log", "logDir", {}, LOG, lambda a, b: len(ev(a)) == 5, "пять записей"),
    P("get_event_log", "severity", {"logDir": LOG}, ["Ошибка"], lambda a, b: ev(a) == ["Файл не найден"], "одна ошибка"),
    P("get_event_log", "user", {"logDir": LOG}, ["Петров"], lambda a, b: ev(a) == ["Файл не найден"], "запись Петрова"),
    P("get_event_log", "from", {"logDir": LOG}, "2026-07-05", lambda a, b: len(ev(a)) == 4, "четыре записи с 5 июля"),
    P("get_event_log", "to", {"logDir": LOG}, "2026-07-04", lambda a, b: len(ev(a)) == 1, "одна запись 4 июля, день включён целиком"),
    P("get_event_log", "event", {"logDir": LOG}, "_$Data$_.Update", lambda a, b: ev(a) == ["Изменён заказ", "Примечание"], "две записи об изменении"),
    P("get_event_log", "eventContains", {"logDir": LOG}, "ЗАГРУЗКА", lambda a, b: ev(a) == ["Файл не найден"], "событие обмена"),
    P("get_event_log", "metadataContains", {"logDir": LOG}, "документ", lambda a, b: ev(a) == ["Изменён заказ", "Примечание"], "записи о документах"),
    P("get_event_log", "commentContains", {"logDir": LOG}, "ИЗМЕНЁН", lambda a, b: ev(a) == ["Изменён заказ"], "запись с этим словом"),
    P("get_event_log", "session", {"logDir": LOG}, "7", lambda a, b: ev(a) == ["Примечание"], "запись седьмого сеанса"),
    P("get_event_log", "limit", {"logDir": LOG}, 2, lambda a, b: a.d["returned"] == 2 and a.d["matched"] == 5, "две записи из пяти"),
    P("get_event_log", "offset", {"logDir": LOG}, 4, lambda a, b: ev(a) == ["Примечание"], "последняя запись"),
    P("get_event_log", "order", {"logDir": LOG}, "date_desc", lambda a, b: ev(a) == ev(b)[::-1], "обратный порядок"),
    P("get_tech_log", "path", {"mode": "events"}, TJ, lambda a, b: len(col(a, "Event")) == 5, "пять событий"),
    P("get_tech_log", "mode", {"path": TJ}, "events", lambda a, b: col(a, "Event") == ["CALL", "DBMSSQL", "EXCP", "TLOCK", "TDEADLOCK"], "события по порядку"),
    P("get_tech_log", "event", {"path": TJ, "mode": "events"}, "EXCP", lambda a, b: col(a, "Event") == ["EXCP"], "только исключения"),
    P("get_tech_log", "minDurationMs", {"path": TJ, "mode": "events"}, 1000, lambda a, b: col(a, "Event") == ["CALL", "TLOCK"], "дольше секунды"),
    P("get_tech_log", "from", {"path": TJ, "mode": "events"}, "2026-07-05T14:31:00", lambda a, b: col(a, "Event") == ["TLOCK", "TDEADLOCK"], "с 14:31"),
    P("get_tech_log", "to", {"path": TJ, "mode": "events"}, "2026-07-05T14:30:01", lambda a, b: col(a, "Event") == ["CALL"], "до 14:30:01"),
    P("get_tech_log", "session", {"path": TJ, "mode": "events"}, "6", lambda a, b: col(a, "Event") == ["TLOCK", "TDEADLOCK"], "шестой сеанс"),
    P("get_tech_log", "contains", {"path": TJ, "mode": "events", "property": "Descr"}, "Деление", lambda a, b: col(a, "Event") == ["EXCP"], "событие с этим текстом"),
    P("get_tech_log", "property", {"path": TJ, "mode": "events", "contains": "Деление"}, "Descr", lambda a, b: col(a, "Event") == ["EXCP"], "поиск в этом свойстве"),
    P("get_tech_log", "limit", {"path": TJ, "mode": "events"}, 2, lambda a, b: len(col(a, "Event")) == 2 and "of 5" in a.text, "два события из пяти"),
    P("get_tech_log", "offset", {"path": TJ, "mode": "events"}, 4, lambda a, b: col(a, "Event") == ["TDEADLOCK"], "последнее событие"),
    P("get_tech_log", "problem", {"mode": "describe"}, "slow-db", lambda a, b: "slow-db" in a.text and len(a.text) < len(b.text), "описание одной проблемы"),
    P("get_tech_log", "profile", {"mode": "describe"}, "locks", lambda a, b: "locks" in a.text and a.text != b.text, "описание профиля"),
    P("manage_tech_log", "profile", {"mode": "preview", "location": "scan/tl"}, "locks", lambda a, b: "TLOCK" in a.text and a.text != b.text, "события блокировок"),
    P("manage_tech_log", "thresholdMs", {"mode": "preview", "location": "scan/tl", "profile": "slow-calls"}, 777, lambda a, b: "777" in a.text, "порог 777 мс"),
    P("manage_tech_log", "infobase", {"mode": "preview", "location": "scan/tl", "profile": "db"}, "ПробнаяБаза", lambda a, b: "ПробнаяБаза" in a.text, "отбор по базе"),
    P("manage_tech_log", "historyHours", {"mode": "preview", "location": "scan/tl", "profile": "db"}, 13, lambda a, b: "13" in a.text and a.text != b.text, "история 13 часов"),
    P("manage_tech_log", "extraEvents", {"mode": "preview", "location": "scan/tl", "profile": "db"}, "TTIMEOUT", lambda a, b: "TTIMEOUT" in a.text and "TTIMEOUT" not in b.text, "добавлено событие"),
    P("manage_tech_log", "plans", {"mode": "preview", "location": "scan/tl", "profile": "db"}, True, lambda a, b: a.text != b.text, "планы запросов"),
    P("manage_tech_log", "dbmsLocks", {"mode": "preview", "location": "scan/tl", "profile": "locks"}, True, lambda a, b: a.text != b.text, "блокировки СУБД"),
    P("manage_tech_log", "rotationMb", {"mode": "preview", "location": "scan/tl", "profile": "db"}, 77, lambda a, b: "77" in a.text and "77" not in b.text, "размер файла"),
]


def js(a: Answer) -> str:
    import json
    return json.dumps(a.data, ensure_ascii=False)


def heads(a: Answer) -> set[str]:
    return {re.split(r"[( :]", p["displayString"])[0] for p in a.d["proposals"]}


def source(a: Answer) -> str:
    return re.search(r"```bsl\n(.*?)\n?```", a.text, re.S)[1].rstrip("\n")  # type: ignore[index]
