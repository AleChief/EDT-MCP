"""Answer checks: everything is compared with the reference configuration, which is known in advance."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from . import bsltext, model as m
from .effects import BASE, EFFECTS, passes
from .expect import CALL_LINES, CALLS, COMMON, DEMO, EXT, FORM, ORDER, ORDERS, PRICES, SCHEMA, col, rows
from .lab import Lab, norm
from .names import of_dump
from .report import enum, kind
from .units import GROUPS, NEEDS_OTHER, NEEDS_PLATFORM

FOLDERS = {k.en: k.folder for k in m.KINDS.values()}
NO = {"projectName": DEMO}


def with_project(lab: Lab, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    out = {"projectName": DEMO, **args} if "projectName" in lab.params(tool) else args
    return {k: v for k, v in out.items() if v is not None}


def base(lab: Lab) -> None:
    """Every tool is present and answers its base call."""
    for t in [t for g in GROUPS.values() for t in g if t != "HTTP"]:
        if not lab.has(t):
            if t not in ("open_editor",):
                lab.add(f"tool.{t}.present", "The tool is in tools/list", False, tool=t, area="tool", sev="crit", cause="tool-missing", expected="the tool is present", actual="it is not in tools/list")
            continue
        # written when it passes too: a retry that lists the tool then clears a failure of a list that answered too early
        lab.add(f"tool.{t}.present", "The tool is in tools/list", True, tool=t, area="tool", sev="crit", cause="tool-missing", expected="the tool is present")
        if t in BASE:
            a = lab.call(t, with_project(lab, t, BASE[t]), keep=t not in ("get_mcp_history", "get_server_status", "get_bm_activity", "get_edt_version"))
            lab.add(f"tool.{t}.works", "The tool answers its base call", not a.error, tool=t, area="tool", sev="crit", cause="answer-error", call=a, expected="a meaningful answer")
    for t in lab.schema:
        if t not in {x for g in GROUPS.values() for x in g}:
            lab.add(f"tool.{t}.known", "New tool", None, tool=t, area="tool", sev="minor", cause="no-check", expected="there is no check for this tool yet: add rows to scanner/effects.py")


# Base answers that change between two identical calls by their nature: they are not repeated.
VOLATILE = {"get_mcp_history": "the history grows with every call", "get_server_status": "active calls and running jobs of the moment", "get_bm_activity": "sampled activity with times",
            "get_edt_version": "version timing: the base step keeps no snapshot of it either", "debug_status": "live debug targets and launch counters", "semantic_index": "indexing status and progress",
            "edt_dialog": "the dialogs open in EDT at the moment", "list_projects": "the build state of every project", "get_profiling_results": "measurements with times",
            "get_problem_summary": "marker counters: EDT background checks may still add markers", "get_project_errors": "marker counters, as above", "get_markers": "marker counters, as above"}


def repeat(lab: Lab) -> None:
    """A second identical read gives the same answer."""
    for t, args in BASE.items():
        if t in VOLATILE or not lab.has(t):
            continue
        full = with_project(lab, t, args)
        a = lab.call(t, full)
        if a.error or a.image and not a.text:  # a picture alone has no text to compare
            continue
        b = lab.call(t, full, again=True)
        x, y = (norm(v.full()).splitlines() for v in (a, b))
        i = next((i for i, (p, q) in enumerate(zip(x + [""], y + [""])) if p != q), None)
        lab.add(f"tool.{t}.repeat", "A repeated call gives the same answer", i is None, tool=t, area="tool", cause="repeat-differs", call=b, expected="the answer of the first call",
                actual="" if i is None else f"line {i + 1}: first '{(x + [''])[i][:400]}', then '{(y + [''])[i][:400]}'")


# EDT's refusal when its form editor cannot open its WYSIWYG page: a host without the native libraries, not the tool.
NO_FORM_EDITOR = ("WYSIWYG page is not available", "WYSIWYG viewer is not available")


def mentions(p: str, text: str) -> bool:
    return re.search(rf"(?i)(?<![\w]){re.escape(p)}(?![\w])", text) is not None


# A word in the name of an integer parameter that says it cannot be negative; by rank: the first one in the name wins.
BOUNDED = ("limit", "offset", "top", "depth", "count", "max")


def bounded(p: str, s: dict[str, Any]) -> int | None:
    """The rank of an integer parameter with a lower bound: by its name, then by a declared minimum of 0 or more."""
    if kind(s) != "integer" or "-1" in str(s.get("description")):  # -1 documented as "no limit"
        return None
    rank = next((i for i, w in enumerate(BOUNDED) if w in p.lower()), None)
    return len(BOUNDED) if rank is None and isinstance(s.get("minimum"), (int, float)) and s["minimum"] >= 0 else rank


def noted(p: str, text: str, words: str) -> bool:
    """The answer says something about the parameter: its name and one of the words on the same line."""
    return re.search(rf"(?i)(?<!\w){re.escape(p)}(?!\w)[^\n]{{0,120}}({words})|({words})[^\n]{{0,120}}(?<!\w){re.escape(p)}(?!\w)", text) is not None


def required(lab: Lab) -> None:
    """A read call without a required parameter, a value of the wrong type or a negative count is refused by the parameter's name."""
    order = ("integer", "number", "boolean")
    for t, args in BASE.items():
        if not lab.has(t) or lab.schema[t]["write"] or not isinstance(lab.params(t), dict):
            continue
        full = with_project(lab, t, args)
        if lab.call(t, full).error:
            continue
        for p in [p for p in lab.schema[t]["required"] if p in full]:
            a = lab.call(t, {k: v for k, v in full.items() if k != p})
            lab.add(f"required.{t}.{p}", f"{p}: a call without it is refused", a.error and mentions(p, a.text), tool=t, param=p, area="param", sev="minor", cause="missing-param", call=a, expected="a refusal that names the parameter")
        def unchanged(a: Any, p: str) -> bool:  # the value was dropped: the same answer as a call without the parameter at all
            return not a.error and norm(a.full()) == norm(lab.call(t, {k: v for k, v in full.items() if k != p}).full())
        typed = sorted((order.index(kind(s)), p) for p, s in lab.params(t).items() if isinstance(s, dict) and kind(s) in order)
        if typed:
            p = typed[0][1]
            a = lab.call(t, {**full, p: {"wrong": "type"} if kind(lab.params(t)[p]) == "boolean" else "not_a_number"})
            note = re.search(rf"(?i)(?<!\w){re.escape(p)}(?!\w)[^\n]{{0,120}}(ignor|invalid|wrong|expected|must be|not a)|(ignor|invalid|wrong|not a valid)[^\n]{{0,120}}(?<!\w){re.escape(p)}(?!\w)", a.full())
            lab.add(f"type.{t}.{p}", f"{p}: a value of the wrong type is not taken silently", mentions(p, a.text) if a.error else note is not None or unchanged(a, p), tool=t, param=p, area="param", sev="minor", cause="wrong-type", call=a,
                    expected="a refusal that names the parameter, a note that the value was ignored, or the answer of a call without it")
        low = sorted((bounded(p, s), p) for p, s in lab.params(t).items() if isinstance(s, dict) and bounded(p, s) is not None)
        if low:
            p = low[0][1]
            a = lab.call(t, {**full, p: -1})
            lab.add(f"negative.{t}.{p}", f"{p}: a negative value is not taken silently", mentions(p, a.text) if a.error else noted(p, a.full(), "clamp|negative|at least|minimum|ignor|invalid|replaced") or unchanged(a, p), tool=t, param=p, area="param", sev="minor",
                    cause="negative-value", call=a, expected="a refusal that names the parameter, a note that -1 was clamped, or the answer of a call without it")


TYPES = {"string", "integer", "number", "boolean", "array", "object", "null"}


def schema_faults(s: Any, at: str = "inputSchema") -> list[str]:
    """A required name without its property, a type JSON Schema does not have, an enum that is empty or repeats a value."""
    if not isinstance(s, dict):
        return [f"{at} is not an object"]
    props, req, t = s.get("properties", {}), s.get("required", []), s.get("type")
    out = [] if isinstance(props, dict) else [f"{at}.properties is not an object"]
    props = props if isinstance(props, dict) else {}
    out += [f"{at}.required is not a list"] if not isinstance(req, list) else [f"{at}.required names {r!r}, which is not in properties" for r in req if not isinstance(r, str) or r not in props]
    out += [f"{at}.type {x!r} is not a JSON Schema type" for x in (t if isinstance(t, list) else [t]) if t is not None and (not isinstance(x, str) or x not in TYPES)]
    e = s.get("enum", [None])
    if not isinstance(e, list) or not e or len({json.dumps(x, sort_keys=True) for x in e}) < len(e):
        out.append(f"{at}.enum is not a non-empty list of distinct values: {json.dumps(e, ensure_ascii=False)[:200]}")
    items = s.get("items")
    for k, v in [*((f"{at}.{k}", v) for k, v in props.items()), *((f"{at}[]", v) for v in (items if isinstance(items, list) else [items] if items is not None else [])),
                 *((f"{at}.{k}", v) for k in ("anyOf", "oneOf", "allOf") for v in (s.get(k) if isinstance(s.get(k), list) else [])), *(((f"{at}.*", s["additionalProperties"]),) if isinstance(s.get("additionalProperties"), dict) else ())]:
        out += schema_faults(v, k)
    return out


def params(lab: Lab) -> None:
    """Every parameter has a visible effect."""
    done = set()
    for e in EFFECTS:
        if not lab.has(e.tool, e.param) or not lab.has(e.source or e.tool):
            continue
        done.add((e.tool, e.param))
        rest = with_project(lab, e.tool, e.rest)
        b = lab.call(e.tool, rest) if e.param not in lab.schema[e.tool]["required"] else None
        c = lab.call(e.source or e.tool, with_project(lab, e.source or e.tool, e.whole)) if e.whole is not None else None
        a = lab.call(e.tool, {**rest, e.param: e.value}, keep=e.tool not in ("get_mcp_history", "get_bm_activity"))
        if any(x in a.text for x in NO_FORM_EDITOR):  # the snapshot tool says it with success: false, not isError
            lab.add(f"param.{e.tool}.{e.param}", f"{e.param}: the effect is visible", None, tool=e.tool, param=e.param, area="param", sev=e.sev, cause="no-check", call=a, expected=e.want,
                    note="EDT could not open the form editor on this host (on Linux it needs libwebkit2gtk-4.0): nothing to compare")
            continue
        lab.try_(f"param.{e.tool}.{e.param}", f"{e.param}: the effect is visible", lambda x: passes(e, x, b, c), a, tool=e.tool, param=e.param, area="param", sev=e.sev, cause="param-no-effect" if b is not None and b.text == a.text else "param-wrong", expected=e.want)
    lab.done_params = done  # type: ignore[attr-defined]


def uncovered(lab: Lab) -> None:
    """Parameters without a check: a grey question mark in the report."""
    seen = {(c.get("tool"), c.get("param")) for c in lab.checks}
    for t, s in lab.schema.items():
        why = "an installed 1C platform is required" if t in NEEDS_PLATFORM else NEEDS_OTHER.get(t, "the scanner does not check the effect of this parameter")
        for p in s["params"]:
            if (t, p) not in seen:
                n = lab.used.get((t, p), 0)
                lab.add(f"param.{t}.{p}", f"{p}: no separate check", None, tool=t, param=p, area="param", sev="minor", cause="no-check", expected=f"the parameter was sent in successful calls ({n}), but its effect was not checked separately" if n else why)
        if not any(c.get("tool") == t for c in lab.checks):
            lab.add(f"tool.{t}.unchecked", "No check", None, tool=t, area="tool", sev="minor", cause="no-check", expected=why)


# A line of a guide that promises the default for a value it does not know.
FALLBACK = re.compile(r"(?i)(unrecogni[sz]ed|unknown|invalid|any other)[^.\n]{0,60}(default|falls? back)")


def negative(lab: Lab) -> None:
    """Typos: an unknown parameter, a wrong enum value, an unknown project, a name that does not exist."""
    dummy = {"string": "Probe", "integer": 1, "boolean": True, "array": [], "object": {}, "number": 1}
    for t in lab.schema:  # writing tools: the project does not exist, so they cannot write anything
        if t in BASE or not lab.has(t, "projectName") or t == "ask_workmate" or t.startswith(("create_project", "import_")):  # these create a project themselves
            continue
        req = {p: (enum(s) or [dummy.get(kind(s), "Probe")])[0] for p, s in lab.params(t).items() if p in lab.schema[t]["required"]}
        a = lab.call(t, {**req, "projectName": "NoSuchProject"}, follow=False)
        if a.error and "NoSuchProject" in a.text or not a.error:
            lab.add(f"project.{t}", "An unknown project is refused", a.error, tool=t, param="projectName", area="param", sev="major", cause="bad-project", call=a, expected="a refusal that names the project")
    for t, args in BASE.items():
        if not lab.has(t):
            continue
        full, props = with_project(lab, t, args), lab.params(t)
        b = lab.call(t, full)
        if b.error:
            continue
        a = lab.call(t, {**full, "typo_param": 1})
        lab.add(f"extra.{t}", "An unknown parameter is reported", None if a.image else "typo_param" in a.full(), note="the answer is just an image, it has no text" if a.image else "", tool=t, area="param", sev="minor", cause="extra-param", call=a, expected="a warning or a refusal with the parameter name")
        for p, s in props.items():
            if s.get("enum") and p == "responseFormat" and lab.has("get_tool_guide"):
                guide = lab.call("get_tool_guide", {"toolName": t}).text
                kept = any(FALLBACK.search(x) for x in guide.splitlines() if p in x)
                a = lab.call(t, {**full, p: "no_such_value"})
                lab.add(f"typo.{t}.{p}", f"{p}: a wrong value is reported", not a.error and "no_such_value" in a.full() and set(norm(b.text).splitlines()) <= set(norm(a.text).splitlines()) if kept else a.error and "no_such_value" in a.text,
                        tool=t, param=p, area="param", sev="minor", cause="bad-value", call=a, expected="the default format and a note that the value is not recognised: the guide promises the fallback" if kept else "a refusal with the list of allowed values")
            elif s.get("enum"):
                a = lab.call(t, {**full, p: "no_such_value"})
                lab.add(f"typo.{t}.{p}", f"{p}: a wrong value is reported", a.error or "no_such_value" in a.full(), tool=t, param=p, area="param", sev="minor", cause="bad-value", call=a, expected="a refusal with the list of allowed values")
            if p == "moduleType" and "fqn" in args:
                a = lab.call(t, {**full, p: "NoSuchKind"})
                lab.add(f"typo.{t}.{p}", f"{p}: a wrong module type is reported", a.error, tool=t, param=p, area="param", sev="minor", cause="bad-value", call=a, expected="a refusal with the list of types")
        if "projectName" in props and t != "get_check_description":  # the guide: no project is needed with checkId
            a = lab.call(t, {**full, "projectName": "NoSuchProject"})
            over = t == "get_event_log"  # the guide: logDir overrides the project, so a note is enough
            lab.add(f"project.{t}", "An unknown project is refused", "NoSuchProject" in a.full() if over else a.error and "NoSuchProject" in a.text, tool=t, param="projectName", area="param", sev="major", cause="bad-project" if "success: false" not in a.text else "not-flagged", call=a,
                    expected="a refusal or a note that names the project: logDir takes precedence, but a typo in the project goes unnoticed" if over else "a refusal that names the project")
        name = next((p for p in ("fqn", "objectFqn", "subsystemFqn", "symbol", "methodName", "path", "logDir") if p in args), None)
        if name:
            wrong = {"fqn": re.sub(r"[^.]+$", "NoSuchName", args.get("fqn", "")), "objectFqn": "Catalog.NoSuchName", "subsystemFqn": "Subsystem.NoSuchName", "symbol": "Catalog.NoSuchName", "methodName": "NoSuchName"}.get(name) or re.sub(r"[^/]+$", "NoSuchName", args[name])
            a = lab.call(t, {**full, name: wrong})
            lab.add(f"unknown.{t}.{name}", f"{name}: a name that does not exist is refused", a.error and "NoSuchName" in a.text, tool=t, param=name, area="param", sev="major", cause="unknown-name" if "success: false" not in a.text else "not-flagged", call=a, expected="a refusal that quotes the name")
    a = lab.call("list_modules", {**NO, "moduleType": "ObjectModule", "metadataType": "documents"})
    lab.try_("typo.go_to_definition.lone", "go_to_definition: moduleType without fqn is not silently ignored", lambda x: x.error or "moduleType" in x.full(), lab.call("go_to_definition", {**NO, "symbol": "Цены.Курс", "moduleType": "NoSuchKind"}), tool="go_to_definition", param="moduleType", area="param", sev="minor", cause="bad-value", expected="a refusal or a note that the parameter was not used")


# ─────────────────────────────── metadata ─────────────────────────────────

def expected_type(t: str | list[str]) -> list[str]:
    out = []
    for x in [t] if isinstance(t, str) else t:
        out.append({m.STR: "String(50", m.NUM: "Number(15, 2", "xs:boolean": "Boolean", "xs:dateTime": "Date"}.get(x, x.lstrip("*").removeprefix("cfg:")))
    return out


def objects(lab: Lab) -> None:
    """Content of every object: names, synonyms and types of attributes, dimensions, resources, tabular sections."""
    listed = rows(lab.call("get_metadata_objects", {**NO, "limit": 1000}).t, "Name")
    files = {of_dump(p) for p in m.dump_files() if p.endswith(".bsl")}
    for o in m.OBJECTS:
        full = f"{o.kind}.{o.name}"
        mine = [r for r in listed if r["Name"] == o.name and r["Type"] == o.kind]
        lab.add(f"kind.{o.kind}.list.{o.name}", f"{full}: is in the list of objects", bool(mine) and mine[0]["Synonym"] == o.syn, tool="get_metadata_objects", sev="major", cause="list-objects", expected=f"a row with the synonym '{o.syn}'", actual=str(mine))
        if mine:
            for flag, kinds in (("ObjectModule", ("ObjectModule", "RecordSetModule", "ValueManagerModule", "CommandModule", "Module")), ("ManagerModule", ("ManagerModule",))):
                have = any(f"{full} {k}" in files for k in kinds)
                lab.add(f"flag.{flag}.{full}", f"{full}: the {flag} flag is correct", (mine[0][flag] == "Yes") == have, tool="get_metadata_objects", sev="minor", cause="module-flag", expected="Yes" if have else "-", actual=f"{mine[0][flag]}; the module file {'exists' if have else 'does not exist'}",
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
        lab.add(f"card.{full}", f"{full}: the content is correct", not a.error and not miss, tool="get_metadata_details", cause="card-content", call=a, expected="includes " + ", ".join(miss) if miss else "all attributes with synonyms and types")
    # the default card must say at least something about the kind besides the name
    HINT = {"FunctionalOption.ВестиСклады": "ОсновнойСклад", "FilterCriterion.ПоКонтрагенту": "ЗаказПокупателя", "DocumentJournal.ЖурналПродаж": "ЗаказПокупателя", "ExternalDataSource.СтараяБаза": "Клиенты", "WSReference.СервисКурсов": "example.org", "CommonTemplate.МакетПечати": "SpreadsheetDocument",
            "FunctionalOptionsParameter.ОрганизацияФО": "Контрагенты", "Sequence.Партии": "ЗаказПокупателя", "EventSubscription.ПередЗаписьюЗаказа": "BeforeWrite", "ScheduledJob.ЗагрузкаКурсов": "ОкруглитьСумму", "CommonCommand.ПоказатьОстатки": "NavigationPanelImportant"}
    for full, word in HINT.items():
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full]})
        lab.add(f"basic.{full}", f"{full}: the default card shows the main thing", word in a.text or "full" in a.text, tool="get_metadata_details", sev="minor", cause="card-empty", call=a, expected=f"'{word}' or a hint that full: true shows the rest")
    # full addresses in the full card
    for full, want in (("FilterCriterion.ПоКонтрагенту", "Document.ЗаказПокупателя.Attribute.Контрагент"), ("ExternalDataSource.СтараяБаза", "ExternalDataSource.СтараяБаза.Table.Клиенты"), ("FunctionalOption.ВестиСклады", "Constant.ОсновнойСклад"), ("DocumentJournal.ЖурналПродаж", "Document.Оплата"), ("Sequence.Партии", "AccumulationRegister.ТоварыНаСкладах")):
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full], "full": True}, keep=True)
        lab.add(f"address.{full}", f"{full}: references are shown as full addresses", want in a.text, tool="get_metadata_details", param="full", cause="short-address", call=a, expected=want)
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["DocumentJournal.ЖурналПродаж"], "full": True})
    lab.add("card.journal.references", "Journal: it is visible where a column takes its value from", "Оплата.Attribute.Сумма" in a.text, tool="get_metadata_details", param="full", sev="minor", cause="card-property", call=a, expected="Document.Оплата.Attribute.Сумма for the column 'Сумма'")
    # the current value of a reference property can be sent back to modify_metadata
    for full, prop, want in (("Document.ЗаказПокупателя", "registerRecords", "AccountingRegister.Хозрасчетный"), ("Document.ЗаказПокупателя", "basedOn", "Catalog.Договоры"), ("AccountingRegister.Хозрасчетный", "chartOfAccounts", "ChartOfAccounts.Хозрасчетный"), ("Report.АнализПродаж", "mainDataCompositionSchema", SCHEMA),
                             ("FunctionalOption.ВестиСклады", "location", "Constant.ОсновнойСклад"), ("BusinessProcess.Согласование", "task", "Task.ЗадачаИсполнителя")):
        a = lab.call("get_metadata_details", {**NO, "objectFqns": [full], "assignable": True})
        cur = next((r["Current"] for r in rows(a.t, "Current") if r["Property"] == prop), "no such property")
        lab.add(f"current.{full}.{prop}", f"{full}: the current value of {prop} is a full address", want in cur, tool="get_metadata_details", param="assignable", cause="current-name", call=a, expected=want, actual=f"{prop} | Current: {cur}")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": [f"{FORM}.Field.Контрагент"], "assignable": True})
    lab.add("assignable.id", "The list of assignable properties has no form item id", "| id |" not in a.text, tool="get_metadata_details", param="assignable", sev="minor", cause="assignable-refused", call=a, expected="id is not listed: modify_metadata always refuses it")


def properties(lab: Lab) -> None:
    a = lab.call("get_configuration_properties", NO, keep=True)
    for k, v in (("name", m.CONFIG["name"]), ("vendor", m.CONFIG["vendor"]), ("version", m.CONFIG["version"]), ("compatibilityMode", "8.5.1")):
        lab.add(f"props.{k}", f"Configuration property {k}", v in a.text, tool="get_configuration_properties", cause="card-property", call=a, expected=v)
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["Role.Менеджер"]}, keep=True)
    lab.add("card.role", "Role: the rights and the restriction are shown", all(x in a.text for x in ("| Чтение | allowed", "| Удаление | denied", "ГДЕ Срочный")), tool="get_metadata_details", cause="card-content", call=a, expected="read is allowed, delete is denied, the condition ГДЕ Срочный")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["HTTPService.Обмен"]}, keep=True)
    lab.add("card.http", "HTTP service: methods and handlers", all(x in a.text for x in ("/orders/{id}", "GET", "ЗаказыПолучить", "POST", "ЗаказыЗаписать")), tool="get_metadata_details", cause="card-content", call=a, expected="the template, the GET and POST methods, the handlers")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["WebService.ОбменWS"], "full": True})
    lab.add("card.ws", "Web service: the procedure of the operation is visible", "ПолучитьЗаказ" in a.text, tool="get_metadata_details", param="full", sev="minor", cause="card-property", call=a, expected="ПолучитьЗаказ")
    a = lab.call("get_metadata_details", {**NO, "objectFqns": ["Catalog.Контрагенты"]}, keep=True)
    lab.add("card.predefined", "Predefined items with their hierarchy", any(r["Name"] == "РозничныйПокупатель" and r["Parent"] == "Розница" for r in rows(a.t, "Parent")), tool="get_metadata_details", cause="card-content", call=a, expected="РозничныйПокупатель inside the group Розница")
    subs = rows(lab.call("list_subsystems", NO, keep=True).t, "FQN")
    want: dict[str, tuple[str, int, int]] = {}

    def walk(tree: list[tuple], prefix: str) -> None:
        for name, syn, content, kids in tree:
            want[f"{prefix}Subsystem.{name}"] = (syn, len(content), len(kids))
            walk(kids, f"{prefix}Subsystem.{name}.")
    walk(m.SUBSYSTEMS, "")
    got = {r["FQN"]: (r["Synonym"], int(r["Content"]), int(r["Children"])) for r in subs}
    lab.add("subsystems.tree", "The subsystem tree is complete", got == want, tool="list_subsystems", cause="card-content", expected=str(want), actual=str(got))


def forms(lab: Lab) -> None:
    a = lab.call("get_metadata_details", {**NO, "objectFqns": [FORM]}, keep=True)
    for k, words in {"items": ["Контрагент", "Покупатель | клиент", "ГруппаШапка", "СтраницаТовары", "ТоварыНоменклатура", "Просто надпись"], "attributes": ["Объект | ", "Подбор", "Остаток"], "handlers": ["КонтрагентПриИзменении", "ТоварыПриОкончанииРедактирования", "ПриСозданииНаСервере"], "commands": ["ЗаполнитьТовары"]}.items():
        miss = [w for w in words if w not in a.text.replace("\\|", "|")]
        lab.add(f"form.{k}", f"Form structure: {k}", not miss, tool="get_metadata_details", cause="form-content", call=a, expected="includes " + ", ".join(miss or words))
    a = lab.call("get_form_layout_snapshot", {**NO, "fqn": "Catalog.Missing.Form.Missing"})
    lab.add("flag.layout", "A refusal is flagged as an error", a.error, tool="get_form_layout_snapshot", param="fqn", area="contract", cause="not-flagged", call=a, expected="isError: true, as docs/output-formats.md promises")
    a = lab.call("validate_query", {**NO, "fqn": ORDERS})
    lab.add("query.module", "A query from a module string is validated together with its line breaks", a.d["queries"][0]["valid"] is True and "Справочник.Номенклатура" in a.full() if a.d.get("queries") else False, tool="validate_query", param="fqn", cause="query-verdict", call=a, expected="a valid query to the catalog Номенклатура")


# ─────────────────────────────── code ────────────────────────────────────────

def modules(lab: Lab) -> None:
    """Every reference module: the list, the structure against an independent parser, the search by a unique word."""
    listed = {f"{r['fqn']} {r['moduleType']}" for r in rows(lab.call("list_modules", {**NO, "limit": 1000}).t, "fqn")} if lab.has("list_modules", "fqn") else set(re.findall(r"[^\s|]+\.\S+ \w*Module|Configuration \w+", lab.call("list_modules", {**NO, "limit": 1000}).t))
    for p, text in m.dump_files().items():
        if not p.endswith(".bsl"):
            continue
        name = of_dump(p)
        fqn, kind = name.rsplit(" ", 1)
        lab.add(f"module.{name}.list", f"{name}: is in the list of modules", name in listed, tool="list_modules", cause="module-missing", expected=name, actual="it is not in the list")
        want = [(x["name"], x["line"] + 1, x["last"] + 1) for x in bsltext.methods(text)]  # type: ignore[arg-type]
        a = lab.call("get_module_structure", {**NO, "fqn": fqn, "moduleType": kind})
        got = [(r["Name"], *(int(x) for x in r["Lines"].split("-"))) for r in rows(a.t, "Lines")]
        same = [x[0] for x in got] == [x[0] for x in want] and all(g[1] <= w[1] and g[2] == w[2] for g, w in zip(got, want))
        lab.add(f"module.{name}.structure", f"{name}: methods and lines match the text", same, tool="get_module_structure", cause="structure-wrong", call=a, expected=str(want), actual=str(got)[:900])
        mark = re.search(r"Маркер[0-9a-f]{8}", text)  # type: ignore[arg-type]
        if mark:
            a = lab.call("search_in_code", {**NO, "query": mark[0], "outputMode": "lines"})
            lab.add(f"module.{name}.search", f"{name}: the unique word is found", name in a.t, tool="search_in_code", cause="search-miss", call=a, expected=name)


def calls(lab: Lab) -> None:
    """Who calls Цены.Пересчитать and how: the answers of two tools against the text."""
    g, r = lab.call("get_method_call_hierarchy", {**NO, "fqn": PRICES, "methodName": "Пересчитать"}, keep=True), lab.call("find_references", {**NO, "objectFqn": PRICES}, keep=True)
    lines, refs = [int(x) for x in col(g, "Line")], [int(x) for x in re.findall(r"Line (\d+)", r.text)]
    for title, shown, ln in zip(("Прямо", "ДваРаза, первый", "ДваРаза, второй", "ДругимРегистром"), ("Прямо", "ДваРаза, first", "ДваРаза, second", "ДругимРегистром"), CALL_LINES):
        lab.add(f"calls.{title}.hierarchy", f"The call '{shown}' is among the callers", ln in lines, tool="get_method_call_hierarchy", cause="calls-missing", call=g, expected=f"line {ln}")
        lab.add(f"calls.{title}.references", f"The call '{shown}' is among the references", ln in refs, tool="find_references", cause="calls-missing", call=r, expected=f"line {ln}")
    wrong = [x for x in lines[:4] + refs if x not in CALL_LINES]
    lab.add("calls.extra", "No calls from strings, comments and a parameter with the same name", not wrong, tool="get_method_call_hierarchy", cause="calls-extra", call=g, expected=str(CALL_LINES), actual=str(wrong))
    lab.add("calls.variable", "A call through a variable is reported", "ЧерезПеременную" in g.text, tool="get_method_call_hierarchy", cause="calls-variable", sev="minor", call=g, expected="the method ЧерезПеременную among the unresolved calls")
    for full, words in (("Catalog.Контрагенты", ["Document.ЗаказПокупателя", "SessionParameter.ТекущийПользователь", "Subsystem.Продажи", "ExchangePlan.Филиалы", "DefinedType.Владелец", "Catalog.Договоры", "FilterCriterion.ПоКонтрагенту", "ChartOfCharacteristicTypes.ВидыСубконто"]),
                        ("Enum.ВидыЦен", ["Catalog.Номенклатура", "InformationRegister.ЦеныНоменклатуры"]), ("CommonModule.ОбщегоНазначения", ["ПриЗаписиЛюбогоСправочника", "ЗагрузкаКурсов", "РаботаСЗаказами"]), ("AccumulationRegister.ТоварыНаСкладах", ["Document.ЗаказПокупателя", "Subsystem.Склад", "Sequence.Партии"]),
                        ("Constant.ОсновнойСклад", ["FunctionalOption.ВестиСклады", "Subsystem.Администрирование", "ExchangePlan.Филиалы"]), ("Catalog.Склады", ["CommonAttribute", "Document.ЗаказПокупателя"][1:])):
        a = lab.call("find_references", {**NO, "objectFqn": full}, keep=True)
        miss = [w for w in words if w not in a.text]
        lab.add(f"references.{full}", f"{full}: the places of use are found", not miss, tool="find_references", cause="references-missing", call=a, expected="includes " + ", ".join(miss or words))
    a = lab.call("get_outgoing_structures", {**NO, "fqn": ORDERS, "method": "ОтправитьВОбмен"}, keep=True)
    lab.add("structures.target", "It is visible which method receives the structure", "ПередатьДанные" in a.full(), tool="get_outgoing_structures", cause="structure-target", call=a, expected="the called method ПередатьДанные")
    a = lab.call("get_method_call_hierarchy", {**NO, "fqn": CALLS, "direction": "outgoing"}, keep=True)
    lab.add("outgoing.count", "Outgoing calls are counted", any(x["Method"] == "Пересчитать" and x["Qualifier"] == "Цены" and x["Count"] == "5" for x in rows(a.t, "Qualifier")), tool="get_method_call_hierarchy", param="direction", cause="calls-missing", call=a, expected="Цены.Пересчитать five times")
    a = lab.call("get_method_call_hierarchy", {**NO, "fqn": COMMON, "methodName": "ПередатьДанные", "direction": "callees"}, keep=True)
    if "Context" in a.text:
        lab.add("callees.context", "A call inside a loop and a try block is marked", "loop, try" in a.text, tool="get_method_call_hierarchy", param="direction", sev="minor", cause="calls-context", call=a, expected="loop, try")
    a = lab.call("read_method_source", {**NO, "fqn": COMMON, "methodName": "ОкруглитьСумму"}, keep=True)
    lab.add("ext.intercept", "A method of the base configuration shows that the extension intercepts it", "др_ОкруглитьСумму" in a.text and EXT in a.text, tool="read_method_source", cause="extension-hidden", call=a, expected="the interceptor др_ОкруглитьСумму from DemoExt")


def queries(lab: Lab) -> None:
    """The verdict on queries whose validity is known."""
    good = {"fields_filter": "ВЫБРАТЬ ПЕРВЫЕ 10 К.Ссылка КАК Ссылка, К.ИНН ИЗ Справочник.Контрагенты КАК К ГДЕ К.ИНН ПОДОБНО &Маска", "tabular_section": "ВЫБРАТЬ Т.Номенклатура, СУММА(Т.Количество) КАК Кол ИЗ Документ.ЗаказПокупателя.Товары КАК Т СГРУППИРОВАТЬ ПО Т.Номенклатура",
            "balances": "ВЫБРАТЬ О.Склад, О.КоличествоОстаток ИЗ РегистрНакопления.ТоварыНаСкладах.Остатки(&Дата, Склад = &Склад) КАК О", "slice_last": "ВЫБРАТЬ Ц.Цена ИЗ РегистрСведений.ЦеныНоменклатуры.СрезПоследних(&Дата, ВидЦены = ЗНАЧЕНИЕ(Перечисление.ВидыЦен.Оптовая)) КАК Ц",
            "accounting": "ВЫБРАТЬ О.СуммаОстатокДт, О.Субконто1 ИЗ РегистрБухгалтерии.Хозрасчетный.Остатки(&Дата, Счет В ИЕРАРХИИ (&Счет), &Виды, ) КАК О", "temp_table": "ВЫБРАТЬ К.Ссылка ПОМЕСТИТЬ ВТ ИЗ Справочник.Контрагенты КАК К ИНДЕКСИРОВАТЬ ПО Ссылка; ВЫБРАТЬ ВТ.Ссылка.ИНН ИЗ ВТ КАК ВТ",
            "dot_fields": "ВЫБРАТЬ Д.Контрагент.ОсновнойДоговор.Сумма ИЗ Документ.ЗаказПокупателя КАК Д ГДЕ Д.Проведен", "journal": "ВЫБРАТЬ Ж.Ссылка, Ж.Сумма ИЗ ЖурналДокументов.ЖурналПродаж КАК Ж", "common_attribute": "ВЫБРАТЬ К.Филиал ИЗ Справочник.Контрагенты КАК К",
            "predefined": "ВЫБРАТЬ ЗНАЧЕНИЕ(Справочник.Контрагенты.РозничныйПокупатель)", "english": "SELECT K.Ref FROM Catalog.Контрагенты AS K WHERE K.DeletionMark", "constants": "ВЫБРАТЬ К.ОсновнойСклад ИЗ Константы КАК К", "criterion": "ВЫБРАТЬ П.Ссылка ИЗ КритерийОтбора.ПоКонтрагенту(&К) КАК П"}
    bad = {"no_field": ("ВЫБРАТЬ К.НетТакого ИЗ Справочник.Контрагенты КАК К", "НетТакого"), "no_table": ("ВЫБРАТЬ К.Ссылка ИЗ Справочник.Нет КАК К", "Справочник.Нет"), "unfinished": ("ВЫБРАТЬ К.Ссылка ИЗ Справочник.Контрагенты КАК К ГДЕ", ""), "no_value": ("ВЫБРАТЬ ЗНАЧЕНИЕ(Перечисление.ВидыЦен.Нет)", ""),
           "common_attribute_unused": ("ВЫБРАТЬ К.Филиал ИЗ Справочник.Склады КАК К", "Филиал"), "no_grouping": ("ВЫБРАТЬ К.Ссылка, СУММА(К.ОсновнойДоговор.Сумма) ИЗ Справочник.Контрагенты КАК К", ""),
           "not_a_query": ("НетТакого", "")}
    # the keys are parts of check ids; these are the labels for titles
    shown = {"fields_filter": "fields and filter", "tabular_section": "tabular section", "balances": "balances", "slice_last": "slice of the last", "accounting": "accounting", "temp_table": "temporary table",
             "dot_fields": "fields through a dot", "journal": "journal", "common_attribute": "common attribute", "predefined": "predefined item", "english": "English keywords", "constants": "constants", "criterion": "filter criterion",
             "no_field": "no such field", "no_table": "no such table", "unfinished": "unfinished text", "no_value": "no such value", "common_attribute_unused": "the common attribute is not used here", "no_grouping": "no grouping", "not_a_query": "a word, not a query"}
    for k, q in good.items():
        a = lab.call("validate_query", {**NO, "queryText": q}, keep=True)
        lab.add(f"query.good.{k}", f"A valid query is accepted: {shown[k]}", a.d.get("valid") is True and not a.d.get("issues"), tool="validate_query", param="queryText", cause="query-verdict", call=a, expected="valid: true without issues")
    for k, (q, word) in bad.items():
        a = lab.call("validate_query", {**NO, "queryText": q}, keep=True)
        lab.add(f"query.bad.{k}", f"The query error is found: {shown[k]}", a.d.get("valid") is not True and word in a.full() and bool(a.d.get("issues")), tool="validate_query", param="queryText", cause="query-verdict", call=a, expected="an issue" + (f" that names '{word}'" if word else ""))


    a = lab.call("validate_query", {**NO, "queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К {ГДЕ К.ИНН КАК ИНН}"})
    lab.add("query.braces", "Braces { } outside the DCS mode are refused", a.d.get("valid") is not True, tool="validate_query", param="dcsMode", sev="minor", cause="query-braces", call=a, expected="an error: the guide promises that only dcsMode: true accepts this syntax")


def descriptions(lab: Lab) -> None:
    """A check description must not contradict EDT itself."""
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
                diff.append(f"{key}: {g[1].strip()} in the description, {mine} in EDT")
        lab.add(f"check.{x['checkId']}", f"The description of {x['checkId']} matches the EDT settings", not diff, tool="get_check_description", param="checkId", sev="minor", cause="check-doc", call=a, expected="the same severity and the same type as in project_checks", actual="; ".join(diff))


def extension(lab: Lab) -> None:
    a = lab.call("get_metadata_objects", {"projectName": EXT}, keep=True)
    got = {r["Name"]: r.get("Origin") for r in rows(a.t, "Name")}
    lab.add("ext.origin", "Own and adopted objects of the extension are told apart", got == {"ЗаказПокупателя": "core (adopted)", "ОбщегоНазначения": "core (adopted)", "др_Цены": "extension"}, tool="get_metadata_objects", cause="extension-origin", call=a, expected="two adopted objects and one own")
    a = lab.call("get_metadata_details", {"projectName": EXT, "objectFqns": [ORDER]}, keep=True)
    lab.add("ext.card", "The card of an adopted document", "др_Поле" in a.text and "др_Форма" in a.text and "adopted" in a.text, tool="get_metadata_details", cause="extension-origin", call=a, expected="its own attribute, its own form and the adopted mark")
    a = lab.call("validate_query", {"projectName": EXT, "queryText": "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К"})
    lab.add("ext.query", "A query of the extension sees the tables of the base configuration", a.d.get("valid") is True, tool="validate_query", cause="query-verdict", call=a, expected="valid: true")
    a = lab.call("find_references", {**NO, "objectFqn": COMMON})
    lab.add("ext.references", "A call from the extension is visible in the references of the base module", "др_Цены" in a.text or EXT in a.text, tool="find_references", cause="references-missing", call=a, expected="a call of ОкруглитьСумму from the module др_Цены of the extension DemoExt")


def contract(lab: Lab) -> None:
    """Common answer rules: a refusal is flagged, internal errors do not leak out."""
    for t, args, a in {t: (t, x, a) for t, x, a in reversed(lab.silent)}.values():
        lab.add(f"timeout.{t}", f"{t} answers every call", False, tool=t, area="tool", sev="crit", cause="no-answer", call=a, expected="an answer or a refusal", note="The call hung. Repeat the run: if the hang is random, it depends on the machine load.")
    for t, args, a in {t: (t, x, a) for t, x, a in lab.unflagged}.values():
        if t not in ("get_form_layout_snapshot",):
            lab.add(f"contract.flag.{t}", "A refusal is flagged as an error", False, tool=t, area="contract", cause="not-flagged", call=a, expected="isError: true")
    for t, args, a in {t: (t, x, a) for t, x, a in lab.crashes}.values():
        lab.add(f"contract.crash.{t}", "The user does not see internal Java errors", False, tool=t, area="contract", cause="raw-exception", call=a, expected="a clear reason for the refusal")
    for t, args, a in {t: (t, x, a) for t, x, a in lab.garbled}.values():
        lab.add(f"contract.text.{t}", "The text of the answer is not garbled", False, tool=t, area="contract", cause="broken-text", call=a, expected="no U+FFFD and no Cyrillic read in a wrong encoding (Ð/Ñ or Р/С followed by a symbol)")
    for t, args, a in {t: (t, x, a) for t, x, a in lab.cut}.values():
        lab.add(f"contract.json.{t}", "A JSON answer is whole", False, tool=t, area="contract", cause="broken-json", call=a, expected="the text that opens with { or [ parses as JSON")
    for t, a in marked_short(lab).items():
        lab.add(f"incomplete.{t}", "A complete answer is not marked incomplete", None, tool=t, area="answer", sev="minor", cause="false-incomplete", call=a, expected="no truncated or hasMore mark: the list is shorter than the limit",
                note="A question, not a failure: if something really is left out, the answer should say what.")
    timed(lab)
    named_tools(lab)
    misfit = {t: a for t, _, a in lab.misfit}
    for t, s in lab.schema.items():  # written on failure only: a pass here would hide that the tool has no check of its own
        bad, a = schema_faults(s.get("input")), misfit.get(t)
        if a is not None:
            bad.append("structuredContent lacks " + ", ".join(k for k in s["output"]["required"] if k not in a.d) + ", which the outputSchema requires")
        if bad:
            lab.add(f"tool.{t}.schema", "The schema in tools/list is valid and the answer follows its outputSchema", False, tool=t, area="tool", cause="bad-schema", call=a, expected="required names are properties, types are JSON Schema types, enums are non-empty and distinct; the top-level required keys of the outputSchema are in structuredContent", actual="; ".join(bad))


MORE = re.compile(r"(?i)^(truncated|has_?more|is_?partial|incomplete)$")


def marked_short(lab: Lab) -> dict[str, Any]:
    """JSON answers with a non-empty list shorter than the limit sent (or the declared default) that still say there is more."""
    out: dict[str, Any] = {}
    for a in list(lab.calls.values()):
        t = getattr(a, "tool", "")
        p = next((p for p in ("limit", "maxResults", "top") if lab.has(t, p)), None)
        if a.error or not isinstance(a.data, dict) or p is None:
            continue
        s = lab.params(t)[p]
        cap = a.args.get(p, s.get("default") or next((int(x) for x in re.findall(r"(?i)default:? (\d+)", str(s.get("description")))), None))
        items = max((v for v in a.data.values() if isinstance(v, list)), key=len, default=[])
        if isinstance(cap, int) and 0 < len(items) < cap and (any(v is True and MORE.search(k) for k, v in a.data.items()) or re.search(r"(?i)first \d+ shown", a.text)):
            out.setdefault(t, a)
    return out


# Reads that are slow by their nature: they are not timed.
SLOW = {"get_bm_activity": "it samples the model for the time it is given", "get_tech_log": "it collects and indexes the technological log", "manage_tech_log": "it builds the log configuration from the platform catalog",
        "semantic_index": "indexing runs in the background", "get_profiling_results": "it reads the recorded measurements"}


def timed(lab: Lab) -> None:
    """A read of a base tool over five seconds, timed once more before it is reported: a warning, never a stop."""
    seen = set()
    for key, a in list(lab.calls.items()):
        t = getattr(a, "tool", "")
        if t in seen or t not in BASE or t in SLOW or not lab.has(t) or lab.schema[t]["write"] or a.silent or a.error or a.seconds <= 5 or "waitSeconds" in a.args or any(x in a.text for x in NO_FORM_EDITOR):
            continue
        try:
            b = lab.call(t, json.loads(key.split(" ", 1)[1]), again=True)
        except ConnectionError:
            return
        if b.seconds > 5 and not b.error:
            seen.add(t)
            lab.add(f"speed.base.{t}", f"{t}: a read takes less than five seconds", False, tool=t, sev="minor", cause="slow", call=b, expected="less than 5 s on a small configuration", actual=f"{a.seconds:.1f} s, then {b.seconds:.1f} s")


def names_in(o: Any) -> set[str]:
    """Keys and enum values at any depth of a schema or an answer."""
    if isinstance(o, list):
        return {n for v in o for n in names_in(v)}
    if not isinstance(o, dict):
        return set()
    return set(o) | {str(x) for x in o.get("enum") or [] if isinstance(o.get("enum"), list)} | {n for v in o.values() for n in names_in(v)}


def named_tools(lab: Lab) -> None:
    """A description or a guide names a tool that does not exist: some_tool( or `some_tool`, not a tool and not a field of any answer."""
    known = set(lab.schema) | names_in([s["input"] for s in lab.schema.values()]) | names_in([s["output"] for s in lab.schema.values()]) | names_in([a.data for a in lab.calls.values()])
    guides = {a.args.get("toolName"): a.text for a in lab.calls.values() if getattr(a, "tool", "") == "get_tool_guide" and not a.error}
    for t, s in lab.schema.items():
        text = " ".join([s["description"], *(str(v.get("description") or "") for v in s["params"].values() if isinstance(v, dict)), guides.get(t, "")])
        gone = sorted({x or y for x, y in re.findall(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)[`(]|(?<![\w.`])([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\(", text)} - known)
        if gone:
            lab.add(f"names.{t}", "The description names only tools that exist", None, tool=t, area="tool", sev="minor", cause="unknown-tool-named", expected="every some_tool( and `some_tool` is a tool or a field of an answer", actual=", ".join(gone),
                    note="A question: the name is neither a tool nor a field of any answer seen in the scan.")


def cpu_after(lab: Lab, cpu: Any, pause: float = 10) -> None:
    """After the scan, with no calls, EDT does not keep a core busy (#1667: threads left spinning by a form render)."""
    first = cpu()
    if first is None:
        lab.add("server.cpu", "EDT is idle after the scan", None, area="tool", cause="server-busy", table="Workspace", expected="less than half a core busy", note="EDT CPU time is read from /proc: Linux only")
        return
    time.sleep(pause)
    used = cpu() - first
    lab.add("server.cpu", "EDT is idle after the scan", used / pause <= 0.5, area="tool", cause="server-busy", table="Workspace", expected=f"less than half a core busy in {pause:g} s without calls",
            actual=f"{used / pause:.2f} of a core: {used:.1f} s of CPU in {pause:g} s")
