"""Проверки ответов: всё сверяется с эталонной конфигурацией, которая известна заранее."""

from __future__ import annotations

import json
import re
from typing import Any

from . import bsltext, model as m
from .effects import BASE, CALL_LINES, CALLS, COMMON, DEMO, EFFECTS, EXT, FORM, ORDER, ORDERS, PRICES, SCHEMA, TRICKY, col, heads, n, rows
from .lab import Lab
from .names import of_dump
from .report import enum, kind
from .units import GROUPS, NEEDS_OTHER, NEEDS_PLATFORM

FOLDERS = {k.en: k.folder for k in m.KINDS.values()}
NO = {"projectName": DEMO}


def with_project(lab: Lab, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    out = {"projectName": DEMO, **args} if "projectName" in lab.params(tool) else args
    return {k: v for k, v in out.items() if v is not None}


def base(lab: Lab) -> None:
    """Каждый инструмент на месте и отвечает на опорный вызов."""
    for t in [t for g in GROUPS.values() for t in g if t != "HTTP"]:
        if not lab.has(t):
            if t not in ("open_editor",):
                lab.add(f"tool.{t}.present", "Инструмент есть в tools/list", False, tool=t, area="tool", sev="crit", cause="tool-missing", expected="инструмент есть", actual="в tools/list его нет")
            continue
        if t in BASE:
            a = lab.call(t, with_project(lab, t, BASE[t]), keep=t not in ("get_mcp_history", "get_server_status", "get_bm_activity", "get_edt_version"))
            lab.add(f"tool.{t}.works", "Инструмент отвечает на опорный вызов", not a.error, tool=t, area="tool", sev="crit", cause="answer-error", call=a, expected="содержательный ответ")
    for t in lab.schema:
        if t not in {x for g in GROUPS.values() for x in g}:
            lab.add(f"tool.{t}.known", "Новый инструмент", None, tool=t, area="tool", sev="minor", cause="no-check", expected="проверки для этого инструмента ещё нет: добавьте строки в edtmap/effects.py")


def params(lab: Lab) -> None:
    """У каждого параметра видно действие."""
    done = set()
    for e in EFFECTS:
        if not lab.has(e.tool, e.param):
            continue
        done.add((e.tool, e.param))
        rest = with_project(lab, e.tool, e.rest)
        b = lab.call(e.tool, rest) if e.param not in lab.schema[e.tool]["required"] else None
        a = lab.call(e.tool, {**rest, e.param: e.value}, keep=e.tool not in ("get_mcp_history", "get_bm_activity"))
        lab.try_(f"param.{e.tool}.{e.param}", f"{e.param}: видно действие", lambda x: e.test(x, b), a, tool=e.tool, param=e.param, area="param", sev=e.sev, cause="param-no-effect" if b is not None and b.text == a.text else "param-wrong", expected=e.want)
    lab.done_params = done  # type: ignore[attr-defined]


def uncovered(lab: Lab) -> None:
    """Параметры без проверки: на карте серый знак вопроса."""
    seen = {(c.get("tool"), c.get("param")) for c in lab.checks}
    for t, s in lab.schema.items():
        why = "нужна установленная платформа 1С" if t in NEEDS_PLATFORM else NEEDS_OTHER.get(t, "действие параметра сканер не проверяет")
        for p in s["params"]:
            if (t, p) not in seen:
                n = lab.used.get((t, p), 0)
                lab.add(f"param.{t}.{p}", f"{p}: отдельной проверки нет", None, tool=t, param=p, area="param", sev="minor", cause="no-check", expected=f"параметр передан в успешных вызовах ({n}), но его действие отдельно не сверено" if n else why)
        if not any(c.get("tool") == t for c in lab.checks):
            lab.add(f"tool.{t}.unchecked", "Нет проверки", None, tool=t, area="tool", sev="minor", cause="no-check", expected=why)


def negative(lab: Lab) -> None:
    """Опечатки: неизвестный параметр, неверное значение перечисления, чужой проект, несуществующее имя."""
    dummy = {"string": "Проба", "integer": 1, "boolean": True, "array": [], "object": {}, "number": 1}
    for t in lab.schema:  # пишущие инструменты: проекта нет, поэтому записать они ничего не могут
        if t in BASE or not lab.has(t, "projectName") or t == "ask_workmate" or t.startswith(("create_project", "import_")):  # эти сами создают проект
            continue
        req = {p: (enum(s) or [dummy.get(kind(s), "Проба")])[0] for p, s in lab.params(t).items() if p in lab.schema[t]["required"]}
        a = lab.call(t, {**req, "projectName": "НетПроекта"}, follow=False)
        if a.error and "НетПроекта" in a.text or not a.error:
            lab.add(f"project.{t}", "Неизвестный проект отвергнут", a.error, tool=t, param="projectName", area="param", sev="major", cause="bad-project", call=a, expected="отказ, где назван проект")
    for t, args in BASE.items():
        if not lab.has(t):
            continue
        full, props = with_project(lab, t, args), lab.params(t)
        b = lab.call(t, full)
        if b.error:
            continue
        a = lab.call(t, {**full, "опечатка": 1})
        lab.add(f"extra.{t}", "О неизвестном параметре сказано", None if a.image else "опечатка" in a.full(), note="ответ — одна картинка, текста в нём нет" if a.image else "", tool=t, area="param", sev="minor", cause="extra-param", call=a, expected="предупреждение или отказ с именем параметра")
        for p, s in props.items():
            if s.get("enum") and p != "responseFormat":  # справка обещает для неё вид по умолчанию
                a = lab.call(t, {**full, p: "нет_такого"})
                lab.add(f"typo.{t}.{p}", f"{p}: о неверном значении сказано", a.error or "нет_такого" in a.full(), tool=t, param=p, area="param", sev="minor", cause="bad-value", call=a, expected="отказ с перечнем допустимых значений")
            if p == "moduleType" and "fqn" in args:
                a = lab.call(t, {**full, p: "НетТакогоВида"})
                lab.add(f"typo.{t}.{p}", f"{p}: о неверном виде модуля сказано", a.error, tool=t, param=p, area="param", sev="minor", cause="bad-value", call=a, expected="отказ с перечнем видов")
        if "projectName" in props and t not in ("get_check_description", "get_event_log"):  # справка: с checkId и logDir проект не нужен
            a = lab.call(t, {**full, "projectName": "НетПроекта"})
            lab.add(f"project.{t}", "Неизвестный проект отвергнут", a.error and "НетПроекта" in a.text, tool=t, param="projectName", area="param", sev="major", cause="bad-project" if "success: false" not in a.text else "not-flagged", call=a, expected="отказ, где назван проект")
        name = next((p for p in ("fqn", "objectFqn", "subsystemFqn", "symbol", "methodName") if p in args), None)
        if name:
            wrong = {"fqn": re.sub(r"[^.]+$", "НетТакого", args.get("fqn", "")), "objectFqn": "Catalog.НетТакого", "subsystemFqn": "Subsystem.НетТакого", "symbol": "Catalog.НетТакого", "methodName": "НетТакого"}[name]
            a = lab.call(t, {**full, name: wrong})
            lab.add(f"unknown.{t}.{name}", f"{name}: несуществующее имя отвергнуто", a.error and "НетТакого" in a.text, tool=t, param=name, area="param", sev="major", cause="unknown-name" if "success: false" not in a.text else "not-flagged", call=a, expected="отказ, где названо имя")
    a = lab.call("list_modules", {**NO, "moduleType": "ObjectModule", "metadataType": "documents"})
    lab.try_("typo.go_to_definition.lone", "go_to_definition: moduleType без fqn не игнорируется молча", lambda x: x.error or "moduleType" in x.full(), lab.call("go_to_definition", {**NO, "symbol": "Цены.Курс", "moduleType": "НетТакогоВида"}), tool="go_to_definition", param="moduleType", area="param", sev="minor", cause="bad-value", expected="отказ или пометка, что параметр не учтён")


# ─────────────────────────────── метаданные ─────────────────────────────────

def expected_type(t: str | list[str]) -> list[str]:
    out = []
    for x in [t] if isinstance(t, str) else t:
        out.append({m.STR: "String(50", m.NUM: "Number(15, 2", "xs:boolean": "Boolean", "xs:dateTime": "Date"}.get(x, x.lstrip("*").removeprefix("cfg:")))
    return out


def objects(lab: Lab) -> None:
    """Состав каждого объекта: имена, синонимы и типы реквизитов, измерений, ресурсов, табличных частей."""
    listed = rows(lab.call("get_metadata_objects", {**NO, "limit": 1000}).t, "Name")
    files = {of_dump(p) for p in m.dump_files() if p.endswith(".bsl")}
    for o in m.OBJECTS:
        full = f"{o.kind}.{o.name}"
        mine = [r for r in listed if r["Name"] == o.name and r["Type"] == o.kind]
        lab.add(f"kind.{o.kind}.список.{o.name}", f"{full}: есть в списке объектов", bool(mine) and mine[0]["Synonym"] == o.syn, tool="get_metadata_objects", sev="major", cause="list-objects", expected=f"строка с синонимом «{o.syn}»", actual=str(mine))
        if mine:
            for flag, kinds in (("ObjectModule", ("ObjectModule", "RecordSetModule", "ValueManagerModule", "CommandModule", "Module")), ("ManagerModule", ("ManagerModule",))):
                have = any(f"{full} {k}" in files for k in kinds)
                lab.add(f"flag.{flag}.{full}", f"{full}: признак {flag} верный", (mine[0][flag] == "Yes") == have, tool="get_metadata_objects", sev="minor", cause="module-flag", expected="Yes" if have else "-", actual=f"{mine[0][flag]}; файла модуля {'есть' if have else 'нет'}",
                        call={"tool": "get_metadata_objects", "args": {**NO, "nameFilter": o.name}})
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full]}, keep=True)
        if o.kind in ("Role", "CommonForm"):
            continue
        want = [(x, s, t) for x, s, t in [*o.attrs, *o.dims, *o.res]] + [(x, s, t) for _, rs in o.tabs for x, s, t in rs]
        table = rows(a.t, "Type")
        miss = [x for x, s, t in want if not any(r.get("Name") == x and r.get("Synonym") == s and all(e in r["Type"] for e in expected_type(t)) for r in table)]
        miss += [x for x, _ in o.values if x not in a.text] + [t for t, _ in o.tabs if f"#### {t}" not in a.text] + [f for f in o.forms if f and f not in a.text] + [f for f in o.templates if f not in a.text]
        if o.types:
            miss += [e for e in expected_type(o.types) if e not in a.text]
        lab.add(f"card.{full}", f"{full}: состав верный", not a.error and not miss, tool="get_metadata_details", cause="card-content", call=a, expected="есть " + ", ".join(miss) if miss else "все реквизиты с синонимами и типами")
    # карточка по умолчанию обязана сказать о виде хоть что-то, кроме имени
    HINT = {"FunctionalOption.ВестиСклады": "ОсновнойСклад", "FilterCriterion.ПоКонтрагенту": "ЗаказПокупателя", "DocumentJournal.ЖурналПродаж": "ЗаказПокупателя", "ExternalDataSource.СтараяБаза": "Клиенты", "WSReference.СервисКурсов": "example.org", "CommonTemplate.МакетПечати": "SpreadsheetDocument",
            "FunctionalOptionsParameter.ОрганизацияФО": "Контрагенты", "Sequence.Партии": "ЗаказПокупателя", "EventSubscription.ПередЗаписьюЗаказа": "BeforeWrite", "ScheduledJob.ЗагрузкаКурсов": "ОкруглитьСумму", "CommonCommand.ПоказатьОстатки": "NavigationPanelImportant"}
    for full, word in HINT.items():
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full]})
        lab.add(f"basic.{full}", f"{full}: в карточке по умолчанию видно главное", word in a.text or "full" in a.text, tool="get_metadata_details", sev="minor", cause="card-empty", call=a, expected=f"«{word}» или подсказка, что остальное покажет full: true")
    # полные адреса в полной карточке
    for full, want in (("FilterCriterion.ПоКонтрагенту", "Document.ЗаказПокупателя.Attribute.Контрагент"), ("ExternalDataSource.СтараяБаза", "ExternalDataSource.СтараяБаза.Table.Клиенты"), ("FunctionalOption.ВестиСклады", "Constant.ОсновнойСклад"), ("DocumentJournal.ЖурналПродаж", "Document.Оплата"), ("Sequence.Партии", "AccumulationRegister.ТоварыНаСкладах")):
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full], "full": True}, keep=True)
        lab.add(f"address.{full}", f"{full}: ссылки показаны полным адресом", want in a.text, tool="get_metadata_details", param="full", cause="short-address", call=a, expected=want)
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["DocumentJournal.ЖурналПродаж"], "full": True})
    lab.add("card.journal.references", "Журнал: видно, откуда графа берёт значение", "Оплата.Attribute.Сумма" in a.text, tool="get_metadata_details", param="full", sev="minor", cause="card-property", call=a, expected="Document.Оплата.Attribute.Сумма у графы «Сумма»")
    # текущее значение ссылочного свойства можно отправить обратно в modify_metadata
    for full, prop, want in (("Document.ЗаказПокупателя", "registerRecords", "AccountingRegister.Хозрасчетный"), ("Document.ЗаказПокупателя", "basedOn", "Catalog.Договоры"), ("AccountingRegister.Хозрасчетный", "chartOfAccounts", "ChartOfAccounts.Хозрасчетный"), ("Report.АнализПродаж", "mainDataCompositionSchema", SCHEMA),
                             ("FunctionalOption.ВестиСклады", "location", "Constant.ОсновнойСклад"), ("BusinessProcess.Согласование", "task", "Task.ЗадачаИсполнителя")):
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full], "assignable": True})
        cur = next((r["Current"] for r in rows(a.t, "Current") if r["Property"] == prop), "свойства нет")
        lab.add(f"current.{full}.{prop}", f"{full}: текущее значение {prop} — полный адрес", want in cur, tool="get_metadata_details", param="assignable", cause="current-name", call=a, expected=want, actual=f"{prop} | Current: {cur}")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": [f"{FORM}.Field.Контрагент"], "assignable": True})
    lab.add("assignable.id", "В списке изменяемых свойств нет id элемента формы", "| id |" not in a.text, tool="get_metadata_details", param="assignable", sev="minor", cause="assignable-refused", call=a, expected="id не заявлен: modify_metadata отвергает его всегда")


def properties(lab: Lab) -> None:
    a = lab.call("get_configuration_properties", NO, keep=True)
    for k, v in (("name", m.CONFIG["name"]), ("vendor", m.CONFIG["vendor"]), ("version", m.CONFIG["version"]), ("compatibilityMode", "8.5.1")):
        lab.add(f"props.{k}", f"Свойство конфигурации {k}", v in a.text, tool="get_configuration_properties", cause="card-property", call=a, expected=v)
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["Role.Менеджер"]}, keep=True)
    lab.add("card.role", "Роль: права и ограничение показаны", all(x in a.text for x in ("| Чтение | allowed", "| Удаление | denied", "ГДЕ Срочный")), tool="get_metadata_details", cause="card-content", call=a, expected="чтение разрешено, удаление запрещено, условие ГДЕ Срочный")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["HTTPService.Обмен"]}, keep=True)
    lab.add("card.http", "HTTP-сервис: методы и обработчики", all(x in a.text for x in ("/orders/{id}", "GET", "ЗаказыПолучить", "POST", "ЗаказыЗаписать")), tool="get_metadata_details", cause="card-content", call=a, expected="шаблон, методы GET и POST, обработчики")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["WebService.ОбменWS"], "full": True})
    lab.add("card.ws", "Веб-сервис: видна процедура операции", "ПолучитьЗаказ" in a.text, tool="get_metadata_details", param="full", sev="minor", cause="card-property", call=a, expected="ПолучитьЗаказ")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["Catalog.Контрагенты"]}, keep=True)
    lab.add("card.predefined", "Предопределённые элементы с иерархией", any(r["Name"] == "РозничныйПокупатель" and r["Parent"] == "Розница" for r in rows(a.t, "Parent")), tool="get_metadata_details", cause="card-content", call=a, expected="РозничныйПокупатель внутри группы Розница")
    subs = rows(lab.call("list_subsystems", NO, keep=True).t, "FQN")
    want: dict[str, tuple[str, int, int]] = {}

    def walk(tree: list[tuple], prefix: str) -> None:
        for name, syn, content, kids in tree:
            want[f"{prefix}Subsystem.{name}"] = (syn, len(content), len(kids))
            walk(kids, f"{prefix}Subsystem.{name}.")
    walk(m.SUBSYSTEMS, "")
    got = {r["FQN"]: (r["Synonym"], int(r["Content"]), int(r["Children"])) for r in subs}
    lab.add("subsystems.tree", "Дерево подсистем полное", got == want, tool="list_subsystems", cause="card-content", expected=str(want), actual=str(got))


def forms(lab: Lab) -> None:
    a = lab.call("get_metadata_details", {**NO, "objectFqns": [FORM]}, keep=True)
    for k, words in {"items": ["Контрагент", "Покупатель | клиент", "ГруппаШапка", "СтраницаТовары", "ТоварыНоменклатура", "Просто надпись"], "attributes": ["Объект | ", "Подбор", "Остаток"], "handlers": ["КонтрагентПриИзменении", "ТоварыПриОкончанииРедактирования", "ПриСозданииНаСервере"], "commands": ["ЗаполнитьТовары"]}.items():
        miss = [w for w in words if w not in a.text.replace("\\|", "|")]
        lab.add(f"form.{k}", f"Структура формы: {k}", not miss, tool="get_metadata_details", cause="form-content", call=a, expected="есть " + ", ".join(miss or words))
    a = lab.call("get_form_layout_snapshot", {**NO, "fqn": "Catalog.Нет.Form.Нет"})
    lab.add("flag.layout", "Отказ помечен как ошибка", a.error, tool="get_form_layout_snapshot", param="fqn", area="contract", cause="not-flagged", call=a, expected="isError: true, как обещает docs/output-formats.md")
    a = lab.call("validate_query", {**NO, "fqn": ORDERS})
    lab.add("query.module", "Запрос из строки модуля проверен вместе с переносами", a.d["queries"][0]["valid"] is True and "Справочник.Номенклатура" in a.full() if a.d.get("queries") else False, tool="validate_query", param="fqn", cause="query-verdict", call=a, expected="верный запрос к справочнику Номенклатура")


# ─────────────────────────────── код ────────────────────────────────────────

def modules(lab: Lab) -> None:
    """Каждый модуль эталона: список, структура против независимого разбора, поиск по уникальному слову."""
    listed = {f"{r['fqn']} {r['moduleType']}" for r in rows(lab.call("list_modules", {**NO, "limit": 1000}).t, "fqn")} if lab.has("list_modules", "fqn") else set(re.findall(r"[^\s|]+\.\S+ \w*Module|Configuration \w+", lab.call("list_modules", {**NO, "limit": 1000}).t))
    for p, text in m.dump_files().items():
        if not p.endswith(".bsl"):
            continue
        name = of_dump(p)
        fqn, kind = name.rsplit(" ", 1)
        lab.add(f"module.{name}.список", f"{name}: есть в списке модулей", name in listed, tool="list_modules", cause="module-missing", expected=name, actual="в списке его нет")
        want = [(x["name"], x["line"] + 1, x["last"] + 1) for x in bsltext.methods(text)]  # type: ignore[arg-type]
        a = lab.call("get_module_structure", {**NO, "fqn": fqn, "moduleType": kind})
        got = [(r["Name"], *(int(x) for x in r["Lines"].split("-"))) for r in rows(a.t, "Lines")]
        same = [x[0] for x in got] == [x[0] for x in want] and all(g[1] <= w[1] and g[2] == w[2] for g, w in zip(got, want))
        lab.add(f"module.{name}.структура", f"{name}: методы и строки совпали с текстом", same, tool="get_module_structure", cause="structure-wrong", call=a, expected=str(want), actual=str(got)[:900])
        mark = re.search(r"Маркер[0-9a-f]{8}", text)  # type: ignore[arg-type]
        if mark:
            a = lab.call("search_in_code", {**NO, "query": mark[0], "outputMode": "lines"})
            lab.add(f"module.{name}.поиск", f"{name}: уникальное слово найдено", name in a.t, tool="search_in_code", cause="search-miss", call=a, expected=name)


def calls(lab: Lab) -> None:
    """Кто и как вызывает Цены.Пересчитать: ответы двух инструментов против текста."""
    g, r = lab.call("get_method_call_hierarchy", {**NO, "fqn": PRICES, "methodName": "Пересчитать"}, keep=True), lab.call("find_references", {**NO, "objectFqn": PRICES}, keep=True)
    lines, refs = [int(x) for x in col(g, "Line")], [int(x) for x in re.findall(r"Line (\d+)", r.text)]
    for title, ln in zip(("Прямо", "ДваРаза, первый", "ДваРаза, второй", "ДругимРегистром"), CALL_LINES):
        lab.add(f"calls.{title}.дерево", f"Вызов «{title}» есть среди вызывающих", ln in lines, tool="get_method_call_hierarchy", cause="calls-missing", call=g, expected=f"строка {ln}")
        lab.add(f"calls.{title}.ссылки", f"Вызов «{title}» есть в ссылках", ln in refs, tool="find_references", cause="calls-missing", call=r, expected=f"строка {ln}")
    wrong = [x for x in lines[:4] + refs if x not in CALL_LINES]
    lab.add("calls.extra", "Нет вызовов из строк, комментариев и одноимённого параметра", not wrong, tool="get_method_call_hierarchy", cause="calls-extra", call=g, expected=str(CALL_LINES), actual=str(wrong))
    lab.add("calls.variable", "О вызове через переменную сказано", "ЧерезПеременную" in g.text, tool="get_method_call_hierarchy", cause="calls-variable", sev="minor", call=g, expected="метод ЧерезПеременную среди неразрешённых вызовов")
    for full, words in (("Catalog.Контрагенты", ["Document.ЗаказПокупателя", "SessionParameter.ТекущийПользователь", "Subsystem.Продажи", "ExchangePlan.Филиалы", "DefinedType.Владелец", "Catalog.Договоры", "FilterCriterion.ПоКонтрагенту", "ChartOfCharacteristicTypes.ВидыСубконто"]),
                        ("Enum.ВидыЦен", ["Catalog.Номенклатура", "InformationRegister.ЦеныНоменклатуры"]), ("CommonModule.ОбщегоНазначения", ["ПриЗаписиЛюбогоСправочника", "ЗагрузкаКурсов", "РаботаСЗаказами"]), ("AccumulationRegister.ТоварыНаСкладах", ["Document.ЗаказПокупателя", "Subsystem.Склад", "Sequence.Партии"]),
                        ("Constant.ОсновнойСклад", ["FunctionalOption.ВестиСклады", "Subsystem.Администрирование", "ExchangePlan.Филиалы"]), ("Catalog.Склады", ["CommonAttribute", "Document.ЗаказПокупателя"][1:])):
        a = lab.call("find_references", {**NO, "objectFqn": full}, keep=True)
        miss = [w for w in words if w not in a.text]
        lab.add(f"references.{full}", f"{full}: места использования найдены", not miss, tool="find_references", cause="references-missing", call=a, expected="есть " + ", ".join(miss or words))
    a = lab.call("get_outgoing_structures", {**NO, "fqn": ORDERS, "method": "ОтправитьВОбмен"}, keep=True)
    lab.add("structures.target", "Видно, какому методу передана структура", "ПередатьДанные" in a.full(), tool="get_outgoing_structures", cause="structure-target", call=a, expected="вызванный метод ПередатьДанные")
    a = lab.call("get_method_call_hierarchy", {**NO, "fqn": CALLS, "direction": "outgoing"}, keep=True)
    lab.add("outgoing.count", "Исходящие вызовы посчитаны", any(x["Method"] == "Пересчитать" and x["Qualifier"] == "Цены" and x["Count"] == "5" for x in rows(a.t, "Qualifier")), tool="get_method_call_hierarchy", param="direction", cause="calls-missing", call=a, expected="Цены.Пересчитать пять раз")
    a = lab.call("get_method_call_hierarchy", {**NO, "fqn": COMMON, "methodName": "ПередатьДанные", "direction": "callees"}, keep=True)
    if "Context" in a.text:
        lab.add("callees.context", "Вызов внутри цикла и попытки помечен", "loop, try" in a.text, tool="get_method_call_hierarchy", param="direction", sev="minor", cause="calls-context", call=a, expected="loop, try")
    a = lab.call("read_method_source", {**NO, "fqn": COMMON, "methodName": "ОкруглитьСумму"}, keep=True)
    lab.add("ext.intercept", "У метода базы видно, что расширение его перехватывает", "др_ОкруглитьСумму" in a.text and EXT in a.text, tool="read_method_source", cause="extension-hidden", call=a, expected="перехватчик др_ОкруглитьСумму из DemoExt")


def queries(lab: Lab) -> None:
    """Вердикт по запросам, верность которых известна."""
    good = {"поля и отбор": "ВЫБРАТЬ ПЕРВЫЕ 10 К.Ссылка КАК Ссылка, К.ИНН ИЗ Справочник.Контрагенты КАК К ГДЕ К.ИНН ПОДОБНО &Маска", "табличная часть": "ВЫБРАТЬ Т.Номенклатура, СУММА(Т.Количество) КАК Кол ИЗ Документ.ЗаказПокупателя.Товары КАК Т СГРУППИРОВАТЬ ПО Т.Номенклатура",
            "остатки": "ВЫБРАТЬ О.Склад, О.КоличествоОстаток ИЗ РегистрНакопления.ТоварыНаСкладах.Остатки(&Дата, Склад = &Склад) КАК О", "срез последних": "ВЫБРАТЬ Ц.Цена ИЗ РегистрСведений.ЦеныНоменклатуры.СрезПоследних(&Дата, ВидЦены = ЗНАЧЕНИЕ(Перечисление.ВидыЦен.Оптовая)) КАК Ц",
            "бухгалтерия": "ВЫБРАТЬ О.СуммаОстатокДт, О.Субконто1 ИЗ РегистрБухгалтерии.Хозрасчетный.Остатки(&Дата, Счет В ИЕРАРХИИ (&Счет), &Виды, ) КАК О", "временная таблица": "ВЫБРАТЬ К.Ссылка ПОМЕСТИТЬ ВТ ИЗ Справочник.Контрагенты КАК К ИНДЕКСИРОВАТЬ ПО Ссылка; ВЫБРАТЬ ВТ.Ссылка.ИНН ИЗ ВТ КАК ВТ",
            "через точку": "ВЫБРАТЬ Д.Контрагент.ОсновнойДоговор.Сумма ИЗ Документ.ЗаказПокупателя КАК Д ГДЕ Д.Проведен", "журнал": "ВЫБРАТЬ Ж.Ссылка, Ж.Сумма ИЗ ЖурналДокументов.ЖурналПродаж КАК Ж", "общий реквизит": "ВЫБРАТЬ К.Филиал ИЗ Справочник.Контрагенты КАК К",
            "предопределённый": "ВЫБРАТЬ ЗНАЧЕНИЕ(Справочник.Контрагенты.РозничныйПокупатель)", "английский": "SELECT K.Ref FROM Catalog.Контрагенты AS K WHERE K.DeletionMark", "константы": "ВЫБРАТЬ К.ОсновнойСклад ИЗ Константы КАК К", "критерий": "ВЫБРАТЬ П.Ссылка ИЗ КритерийОтбора.ПоКонтрагенту(&К) КАК П"}
    bad = {"нет поля": ("ВЫБРАТЬ К.НетТакого ИЗ Справочник.Контрагенты КАК К", "НетТакого"), "нет таблицы": ("ВЫБРАТЬ К.Ссылка ИЗ Справочник.Нет КАК К", "Справочник.Нет"), "обрыв": ("ВЫБРАТЬ К.Ссылка ИЗ Справочник.Контрагенты КАК К ГДЕ", ""), "нет значения": ("ВЫБРАТЬ ЗНАЧЕНИЕ(Перечисление.ВидыЦен.Нет)", ""),
           "не общий реквизит": ("ВЫБРАТЬ К.Филиал ИЗ Справочник.Склады КАК К", "Филиал"), "без группировки": ("ВЫБРАТЬ К.Ссылка, СУММА(К.ОсновнойДоговор.Сумма) ИЗ Справочник.Контрагенты КАК К", "")}
    for k, q in good.items():
        a = lab.call("validate_query", {**NO, "queryText": q}, keep=True)
        lab.add(f"query.good.{k}", f"Верный запрос принят: {k}", a.d.get("valid") is True and not a.d.get("issues"), tool="validate_query", param="queryText", cause="query-verdict", call=a, expected="valid: true без замечаний")
    for k, (q, word) in bad.items():
        a = lab.call("validate_query", {**NO, "queryText": q}, keep=True)
        lab.add(f"query.bad.{k}", f"Ошибка в запросе найдена: {k}", a.d.get("valid") is not True and word in a.full() and bool(a.d.get("issues")), tool="validate_query", param="queryText", cause="query-verdict", call=a, expected=f"замечание{', где названо «' + word + '»' if word else ''}")


    a = lab.call("validate_query", {**NO, "queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К {ГДЕ К.ИНН КАК ИНН}"})
    lab.add("query.braces", "Скобки { } вне режима СКД отвергнуты", a.d.get("valid") is not True, tool="validate_query", param="dcsMode", sev="minor", cause="query-braces", call=a, expected="ошибка: справка обещает, что такой синтаксис примет только dcsMode: true")


def descriptions(lab: Lab) -> None:
    """Описание проверки не должно спорить с самой EDT."""
    allc: list[dict] = []
    while True:
        d = lab.call("project_checks", {**NO, "action": "list", "limit": 200, "offset": len(allc)}).d
        allc += d.get("checks", [])
        if not d.get("checks") or len(allc) >= d["total"]:
            break
    for x in allc:
        a = lab.call("get_check_description", {**NO, "checkId": x["checkId"]})
        if a.error:
            continue
        diff = []
        for key, mine in (("Severity", x["defaultSeverity"]), ("Type", x["type"])):
            g = re.search(rf"\*\*{key}\*\* \| `?([^`|]+)", a.text)
            if g and g[1].strip() != mine:
                diff.append(f"{key}: в описании {g[1].strip()}, в EDT {mine}")
        lab.add(f"check.{x['checkId']}", f"Описание {x['checkId']} совпадает с настройкой EDT", not diff, tool="get_check_description", param="checkId", sev="minor", cause="check-doc", call=a, expected="та же серьёзность и тот же тип, что в project_checks", actual="; ".join(diff))


def extension(lab: Lab) -> None:
    a = lab.call("get_metadata_objects", {"projectName": EXT}, keep=True)
    got = {r["Name"]: r.get("Origin") for r in rows(a.t, "Name")}
    lab.add("ext.origin", "Свои и заимствованные объекты расширения различаются", got == {"ЗаказПокупателя": "core (adopted)", "ОбщегоНазначения": "core (adopted)", "др_Цены": "extension"}, tool="get_metadata_objects", cause="extension-origin", call=a, expected="два заимствованных и один свой")
    a = lab.call("get_metadata_details", {"projectName": EXT, "objectFqns": [ORDER]}, keep=True)
    lab.add("ext.card", "Карточка заимствованного документа", "др_Поле" in a.text and "др_Форма" in a.text and "adopted" in a.text, tool="get_metadata_details", cause="extension-origin", call=a, expected="свой реквизит, своя форма и пометка adopted")
    a = lab.call("validate_query", {"projectName": EXT, "queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К"})
    lab.add("ext.query", "Запрос расширения видит таблицы базы", a.d.get("valid") is True, tool="validate_query", cause="query-verdict", call=a, expected="valid: true")
    a = lab.call("find_references", {**NO, "objectFqn": COMMON})
    lab.add("ext.references", "Вызов из расширения виден в ссылках модуля базы", "др_Цены" in a.text or EXT in a.text, tool="find_references", cause="references-missing", call=a, expected="вызов ОкруглитьСумму из модуля др_Цены расширения DemoExt")


def contract(lab: Lab) -> None:
    """Общие правила ответа: отказ помечен, внутренние ошибки не вылезают наружу."""
    for t, args, a in {t: (t, x, a) for t, x, a in reversed(lab.silent)}.values():
        lab.add(f"timeout.{t}", f"{t} отвечает на каждый вызов", False, tool=t, area="tool", sev="crit", cause="no-answer", call=a, expected="ответ или отказ", note="Вызов завис. Повторите прогон: если зависание случайное, оно зависит от нагрузки на машину.")
    for t, args, a in {t: (t, x, a) for t, x, a in lab.unflagged}.values():
        if t not in ("get_form_layout_snapshot",):
            lab.add(f"contract.flag.{t}", "Отказ помечен как ошибка", False, tool=t, area="contract", cause="not-flagged", call=a, expected="isError: true")
    for t, args, a in {t: (t, x, a) for t, x, a in lab.crashes}.values():
        lab.add(f"contract.crash.{t}", "Пользователь не видит внутренних ошибок Java", False, tool=t, area="contract", cause="raw-exception", call=a, expected="понятная причина отказа")
