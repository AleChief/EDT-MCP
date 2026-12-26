"""The checks the fault-injection audit asked for: each one fails on a corrupted answer and passes a correct one."""

from __future__ import annotations

import json
import unittest

from scanner import checks
from scanner.client import Answer
from scanner.lab import Lab

READ = {"readOnlyHint": True}
MODULE = {"name": "get_module_structure", "annotations": READ, "inputSchema": {"type": "object", "required": ["projectName", "fqn"],
          "properties": {"projectName": {"type": "string"}, "fqn": {"type": "string"}, "includeComments": {"type": "boolean"}}}}


def said(text: str, error: bool = False, data: dict | None = None) -> Answer:
    res: dict = {"content": [{"type": "text", "text": text}], "isError": error}
    if data is not None:
        res["structuredContent"] = data
    return Answer({"result": res})


class Server:
    """Declares the given tools and answers by a function of the tool, the arguments and the number of the call."""
    def __init__(self, answer, *tools: dict):
        self.answer, self.n = answer, 0
        self.tools = {t["name"]: t for t in tools}

    def call(self, tool, args, timeout=None, follow=True):
        self.n += 1
        return self.answer(tool, args, self.n)


def ran(step, answer, *tools: dict) -> dict[str, str]:
    lab = Lab(Server(answer, *tools), [])
    step(lab)
    checks.contract(lab)
    return {c["id"]: c["status"] for c in lab.checks}


def tool(name: str, **more) -> dict:
    return {"name": name, "annotations": READ, "inputSchema": {"type": "object", "properties": {}}, **more}


class Repeat(unittest.TestCase):
    def test_a_second_identical_read_must_give_the_same_answer(self) -> None:
        guide, history = tool("get_tool_guide"), tool("get_mcp_history")
        drift = lambda t, a, n: said(f"Guide, call {n}" if t == "get_tool_guide" else f"{n} calls")  # noqa: E731
        stable = lambda t, a, n: said(f"Guide 2026-12-26T10:00:0{n}Z" if t == "get_tool_guide" else f"{n} calls")  # noqa: E731
        self.assertEqual(ran(checks.repeat, drift, guide, history), {"tool.get_tool_guide.repeat": "fail"})
        self.assertEqual(ran(checks.repeat, stable, guide, history), {"tool.get_tool_guide.repeat": "pass"}, "a time is noise, and the history is volatile")


class Internals(unittest.TestCase):
    TRACE = "Cannot read the module: com.ditrix.edt.mcp.server.tools.ModuleReadException: no resource\n\tat com.ditrix.edt.mcp.server.tools.ReadModule.run(ReadModule.java:42)\n\tat org.eclipse.core.internal.jobs.Worker.run(Worker.java:63)"

    def test_a_stack_trace_or_an_exception_class_reaches_the_client(self) -> None:
        for text, error in ((self.TRACE, True), ("com.ditrix.edt.mcp.server.tools.ModuleReadException: no resource", True), ("Done.\n" + self.TRACE.split("\n", 1)[1], False)):
            self.assertEqual(ran(lambda lab: lab.call("read_module_source", {}), lambda t, a, n: said(text, error), tool("read_module_source")), {"contract.crash.read_module_source": "fail"}, text)

    def test_a_class_name_in_a_description_or_a_clear_refusal_is_not_a_crash(self) -> None:
        for text, error in (("The check is implemented by com._1c.g5.v8.dt.bsl.check.ModuleCheckException handlers at org.level.", False), ("Module CommonModule.Нет is not found", True)):
            self.assertEqual(ran(lambda lab: lab.call("read_module_source", {}), lambda t, a, n: said(text, error), tool("read_module_source")), {}, text)


class Encoding(unittest.TestCase):
    def test_garbled_text_is_reported_and_russian_text_is_not(self) -> None:
        word = "Справочник.Контрагенты"
        for text in (word.encode("utf-8").decode("latin-1"), word.encode("utf-8").decode("cp1251"), "Справ\ufffdчник"):
            self.assertEqual(ran(lambda lab: lab.call("list_modules", {}), lambda t, a, n: said(text), tool("list_modules")), {"contract.text.list_modules": "fail"}, text)
        good = "Реквизит «Счёт» — Сумма… СОЗДАТЬ, С «Р» и Р – С; ВЫБРАТЬ Т.Ссылка ИЗ Справочник.Контрагенты"
        self.assertEqual(ran(lambda lab: lab.call("list_modules", {}), lambda t, a, n: said(good, data={"text": good}), tool("list_modules")), {})


class Schema(unittest.TestCase):
    def test_a_broken_input_schema_is_reported(self) -> None:
        props = {"type": {"type": "string"}, "limit": {"type": "integer"}, "mode": {"type": "string", "enum": ["a", "b"]}}  # a property named "type" is not a type
        good = tool("dcs", inputSchema={"type": "object", "required": ["type"], "properties": props})
        self.assertEqual(ran(lambda lab: None, lambda t, a, n: said("OK"), good), {})
        for broken in ({"required": ["type", "fqn"]}, {"properties": {**props, "limit": {"type": "int"}}}, {"properties": {**props, "mode": {"type": "string", "enum": []}}}, {"properties": {**props, "mode": {"enum": ["a", "a"]}}},
                       {"properties": {**props, "items": {"type": "array", "items": {"type": "list"}}}}):
            self.assertEqual(ran(lambda lab: None, lambda t, a, n: said("OK"), tool("dcs", inputSchema={**good["inputSchema"], **broken})), {"tool.dcs.schema": "fail"}, json.dumps(broken))

    def test_an_answer_without_a_key_the_output_schema_requires(self) -> None:
        listed = tool("list_projects", outputSchema={"type": "object", "required": ["projects", "success"], "properties": {}})
        call = lambda lab: lab.call("list_projects", {})  # noqa: E731
        self.assertEqual(ran(call, lambda t, a, n: said("OK", data={"projects": [], "success": True, "extra": {}}), listed), {})
        self.assertEqual(ran(call, lambda t, a, n: said("OK", data={"success": True}), listed), {"tool.list_projects.schema": "fail"})
        self.assertEqual(ran(call, lambda t, a, n: said("No such project", True, data={"success": False}), listed), {}, "a refusal is not held to the schema of the answer")


class Required(unittest.TestCase):
    IDS = ("required.get_module_structure.projectName", "required.get_module_structure.fqn", "type.get_module_structure.includeComments")

    def run_on(self, answer) -> tuple[str, ...]:
        got = ran(checks.required, answer, MODULE)
        return tuple(got.get(i, "missing") for i in self.IDS)

    def test_a_missing_or_mistyped_parameter_is_refused_by_name(self) -> None:
        def strict(t, a, n):
            gone = [p for p in ("projectName", "fqn") if p not in a]
            if gone:
                return said(f"{gone[0]} is required", True)
            return said("includeComments must be a boolean", True) if not isinstance(a.get("includeComments", False), bool) else said("Methods: 2")
        self.assertEqual(self.run_on(strict), ("pass", "pass", "pass"))
        noted = lambda t, a, n: said("Methods: 2" + ("\nincludeComments: the value is not a boolean, ignored" if "includeComments" in a else "")) if "fqn" in a and "projectName" in a else strict(t, a, n)  # noqa: E731
        self.assertEqual(self.run_on(noted), ("pass", "pass", "pass"), "a note that the value was ignored")

    def test_a_silent_default_or_a_refusal_that_does_not_name_the_parameter_fails(self) -> None:
        self.assertEqual(self.run_on(lambda t, a, n: said("Methods: 2" + (" with comments" if "includeComments" in a else ""))), ("fail", "fail", "fail"))
        self.assertEqual(self.run_on(lambda t, a, n: said("Methods: 2") if len(a) == 2 else said("Internal error", True)), ("fail", "fail", "fail"))

    def test_writing_tools_are_left_alone(self) -> None:
        lab = Lab(Server(lambda t, a, n: said("OK"), {**MODULE, "annotations": {}}), [])
        checks.required(lab)
        self.assertEqual((lab.checks, lab.count), ([], 0))


def listing(**props) -> dict:
    return tool("list_modules", inputSchema={"type": "object", "properties": {"projectName": {"type": "string"}, **props}})


class Negative(unittest.TestCase):
    def run_on(self, answer) -> str:
        return ran(checks.required, answer, listing(limit={"type": "integer"}, line={"type": "integer", "minimum": 1})).get("negative.list_modules.limit", "missing")

    def test_a_negative_limit_is_refused_or_noted(self) -> None:
        self.assertEqual(self.run_on(lambda t, a, n: said("limit must be at least 1, got -1", True) if a.get("limit") == -1 else said("Modules: 3")), "pass")
        self.assertEqual(self.run_on(lambda t, a, n: said("Modules: 3" + ("\nlimit -1 is negative, clamped to 1" if a.get("limit") == -1 else ""))), "pass")

    def test_a_negative_limit_taken_silently_fails(self) -> None:
        self.assertEqual(self.run_on(lambda t, a, n: said("Modules: 1 of 3" if a.get("limit") == -1 else "Modules: 3")), "fail")

    def test_a_negative_limit_dropped_like_an_absent_one_passes(self) -> None:
        self.assertEqual(self.run_on(lambda t, a, n: said("Modules: 3")), "pass")


class Unknown(unittest.TestCase):
    def test_a_log_path_or_a_project_next_to_logdir_that_does_not_exist(self) -> None:
        tj, ev = tool("get_tech_log", inputSchema={"type": "object", "properties": {"path": {"type": "string"}}}), tool("get_event_log", inputSchema={"type": "object", "properties": {"projectName": {"type": "string"}, "logDir": {"type": "string"}}})
        ids = ("unknown.get_tech_log.path", "unknown.get_event_log.logDir", "project.get_event_log")
        silent = ran(checks.negative, lambda t, a, n: said("Events: 5"), tj, ev)
        self.assertEqual(tuple(silent.get(i) for i in ids), ("fail", "fail", "fail"))
        told = lambda t, a, n: said(f"No log at {a.get('path') or a.get('logDir')}", True) if "NoSuchName" in json.dumps(a) else said("Events: 5" + ("\nprojectName NoSuchProject is ignored: logDir is given" if a.get("projectName") else ""))  # noqa: E731
        self.assertEqual(tuple(ran(checks.negative, told, tj, ev).get(i) for i in ids), ("pass", "pass", "pass"))

    def test_a_word_that_is_not_a_query_is_not_valid(self) -> None:
        query = tool("validate_query", inputSchema={"type": "object", "properties": {"queryText": {"type": "string"}}})
        verdict = lambda ok: lambda t, a, n: said("OK", data={"valid": True, "issues": []} if ok or a.get("queryText") != "НетТакого" else {"valid": False, "issues": [{"message": "Syntax error"}]})  # noqa: E731
        self.assertEqual(ran(checks.queries, verdict(True), query)["query.bad.not_a_query"], "fail")
        self.assertEqual(ran(checks.queries, verdict(False), query)["query.bad.not_a_query"], "pass")


class ResponseFormat(unittest.TestCase):
    ERRORS = tool("get_project_errors", inputSchema={"type": "object", "properties": {"responseFormat": {"type": "string", "enum": ["concise", "detailed"]}}})

    def run_on(self, guide: str, answer) -> str:
        reply = lambda t, a, n: said(guide) if t == "get_tool_guide" else answer(a)  # noqa: E731
        return ran(checks.negative, reply, self.ERRORS, tool("get_tool_guide")).get("typo.get_project_errors.responseFormat", "missing")

    def test_a_promised_fallback_needs_the_default_and_a_note(self) -> None:
        promised = "- `responseFormat` - `concise` (default) or `detailed`. An absent/unrecognized value defaults to `concise`."
        default = lambda a: said("| Description |\n| x |")  # noqa: E731
        noted = lambda a: said(("responseFormat 'no_such_value' is not recognised, concise is used\n" if "responseFormat" in a else "") + "| Description |\n| x |")  # noqa: E731
        self.assertEqual(self.run_on(promised, default), "fail", "the default without a note")
        self.assertEqual(self.run_on(promised, noted), "pass")
        self.assertEqual(self.run_on(promised, lambda a: said("responseFormat must be one of concise, detailed; got no_such_value", True) if "responseFormat" in a else default(a)), "fail", "a refusal breaks the promise")

    def test_without_a_promise_a_refusal(self) -> None:
        plain = "- `responseFormat` - `concise` (default) or `detailed`."
        self.assertEqual(self.run_on(plain, lambda a: said("| Description |\n| x |")), "fail")
        self.assertEqual(self.run_on(plain, lambda a: said("responseFormat must be one of concise, detailed; got no_such_value", True) if "responseFormat" in a else said("| x |")), "pass")


class Json(unittest.TestCase):
    def test_a_json_text_cut_off_midway(self) -> None:
        call = lambda lab: lab.call("list_modules", {})  # noqa: E731
        self.assertEqual(ran(call, lambda t, a, n: said('{"modules": [{"fqn": "CommonModule.A"}, {"fqn": "Comm'), tool("list_modules")), {"contract.json.list_modules": "fail"})
        for whole in ('{"modules": []}', '[1, 2]\n\nNote: two of three', "[refused] not JSON", "{name} is a placeholder"):
            self.assertEqual(ran(call, lambda t, a, n: said(whole), tool("list_modules")), {}, whole)


class Doubt(unittest.TestCase):
    def run_on(self, data: dict, args: dict) -> dict:
        return ran(lambda lab: lab.call("get_markers", args), lambda t, a, n: said("OK", data=data), tool("get_markers", inputSchema={"type": "object", "properties": {"limit": {"type": "integer", "description": "default 100"}}}))

    def test_a_short_list_marked_truncated_is_a_question(self) -> None:
        self.assertEqual(self.run_on({"markers": [1, 2], "truncated": True}, {"limit": 10}), {"incomplete.get_markers": "skip"})
        self.assertEqual(self.run_on({"markers": [1, 2], "hasMore": True}, {}), {"incomplete.get_markers": "skip"}, "the default limit from the description")

    def test_a_full_page_or_no_mark_is_left_alone(self) -> None:
        self.assertEqual(self.run_on({"markers": [1, 2], "truncated": True}, {"limit": 2}), {})
        self.assertEqual(self.run_on({"markers": [1, 2], "truncated": False}, {"limit": 10}), {})


class Slow(unittest.TestCase):
    def run_on(self, times: list[float], name: str = "list_modules") -> dict:
        def answer(t, a, n):
            r = said("Modules: 3")
            r.seconds = times[min(n, len(times)) - 1]
            return r
        return ran(lambda lab: lab.call(name, {}), answer, tool(name))

    def test_a_read_slow_twice_is_a_warning(self) -> None:
        self.assertEqual(self.run_on([6.0, 7.5]), {"speed.base.list_modules": "fail"})

    def test_a_read_slow_once_or_slow_by_nature_is_not(self) -> None:
        self.assertEqual(self.run_on([6.0, 0.2]), {})
        self.assertEqual(self.run_on([9.0, 9.0], "get_bm_activity"), {})


class Docs(unittest.TestCase):
    def test_a_description_names_a_tool_that_does_not_exist(self) -> None:
        listed = tool("list_modules", description="Lists modules; read one with `read_module_source` or get_module_text(fqn).", inputSchema={"type": "object", "properties": {"name_filter": {"type": "string"}}})
        got = ran(lambda lab: None, lambda t, a, n: said("OK"), listed, tool("read_module_source"))
        self.assertEqual(got, {"names.list_modules": "skip"})
        named = tool("list_modules", description="Read one with `read_module_source`; `name_filter` narrows, `module_type` is a field of the answer.", inputSchema=listed["inputSchema"])
        self.assertEqual(ran(lambda lab: lab.call("list_modules", {}), lambda t, a, n: said("OK", data={"items": [{"module_type": "Module"}]}), named, tool("read_module_source")), {})


class Idle(unittest.TestCase):
    def test_edt_busy_without_calls_fails_and_an_idle_one_passes(self) -> None:
        for used, want in ((0.009, "fail"), (0.001, "pass")):
            lab, seen = Lab(Server(lambda t, a, n: said("OK")), []), iter((100.0, 100.0 + used))
            checks.cpu_after(lab, lambda: next(seen), pause=0.01)
            self.assertEqual([(c["id"], c["status"]) for c in lab.checks], [("server.cpu", want)])

    def test_without_proc_it_is_skipped(self) -> None:
        lab = Lab(Server(lambda t, a, n: said("OK")), [])
        checks.cpu_after(lab, lambda: None)
        self.assertEqual([(c["id"], c["status"]) for c in lab.checks], [("server.cpu", "skip")])


if __name__ == "__main__":
    unittest.main()
