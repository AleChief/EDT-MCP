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
        self.assertEqual(self.run_on(lambda t, a, n: said("Methods: 2")), ("fail", "fail", "fail"))
        self.assertEqual(self.run_on(lambda t, a, n: said("Methods: 2") if len(a) == 2 else said("Internal error", True)), ("fail", "fail", "fail"))

    def test_writing_tools_are_left_alone(self) -> None:
        lab = Lab(Server(lambda t, a, n: said("OK"), {**MODULE, "annotations": {}}), [])
        checks.required(lab)
        self.assertEqual((lab.checks, lab.count), ([], 0))


if __name__ == "__main__":
    unittest.main()
