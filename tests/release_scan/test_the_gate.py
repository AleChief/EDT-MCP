"""The gate every message of the observing process passes before it is sent, against a server that lists the tools it
is told to and writes down what reached it: a tools/call that does not only read is not sent, by the build that is
observed and by the build it is compared with."""

from __future__ import annotations

import argparse
import contextlib
import http.server
import json
import tempfile
import threading
import types
import unittest
import unittest.mock
from pathlib import Path

import observe
from scanner import catalogue, contract
from stand import LIMITS, tool
from tables import answer
from test_how_a_call_ends import HARNESS

NOT_SENT = "call-not-read-only"
# The tools that write in some of their calls: the e2e suite or the table of the scan knows the calls that read.
SOMETIMES = ("template_content", "project_checks", "manage_tech_log", "sort_metadata", "dcs", "edt_dialog", "business_process_route_map",
             "adopt_metadata_object", "move_methods", observe.FIXTURE_IMPORT)
UNSAID = {name: value for name, value in tool("unsaid").items() if name != "annotations"}
# The build that is observed, and the build it is compared with: `loose` and `tight` changed sides, `fresh` is new.
BUILD = [tool("reader"), tool("writer", False), UNSAID, tool("loose"), tool("tight", False), tool("fresh"), *(tool(name, False) for name in SOMETIMES)]
ANCHOR = [tool("reader"), tool("writer", False), UNSAID, tool("loose", False), tool("tight"), *(tool(name, False) for name in SOMETIMES)]
# (the call, its tool, its arguments, whether it is sent when the build is observed alone, and when it is compared)
CALLS = [
    ("a tool the build calls a read", "reader", {}, True, True),
    ("a tool the build calls a write", "writer", {}, False, False),
    ("a tool the build says nothing about", "unsaid", {}, False, False),
    ("a tool the build does not list", "ghost", {}, False, False),
    ("a read of the build that the other build calls a write", "loose", {}, True, False),
    ("a read of the build that the other build does not have", "fresh", {}, True, False),
    ("a write of the build that the other build calls a read", "tight", {}, False, False),
    ("a template is read", "template_content", {"method": "read"}, True, True),
    ("the help of a template is read", "template_content", {"method": "help"}, True, True),
    ("a template is written", "template_content", {"method": "write"}, False, False),
    ("a template, and no word of what is done to it", "template_content", {}, False, False),
    ("the checks are listed", "project_checks", {"action": "list"}, True, True),
    ("the profiles of the checks are listed", "project_checks", {"action": "profiles"}, True, True),
    ("a check is switched", "project_checks", {"action": "disable"}, False, False),
    ("the checks, and no action", "project_checks", {}, False, False),
    ("the reading method of a template on another tool", "writer", {"method": "read"}, False, False),
    ("the reading action of the checks on another tool", "writer", {"action": "list"}, False, False),
    ("the reading action of the checks on a template", "template_content", {"action": "list"}, False, False),
    ("the technological log is previewed by default", "manage_tech_log", {}, True, True),
    ("the technological log is previewed", "manage_tech_log", {"mode": "preview"}, True, True),
    ("the state of the technological log is read", "manage_tech_log", {"mode": "status"}, True, True),
    ("the technological log is switched on", "manage_tech_log", {"mode": "enable"}, False, False),
    ("what can be sorted is listed", "sort_metadata", {"mode": "list"}, True, True),
    ("the metadata is sorted by default", "sort_metadata", {}, False, False),
    ("the metadata is sorted", "sort_metadata", {"mode": "sort"}, False, False),
    ("a data composition schema is read", "dcs", {"action": "get"}, True, True),
    ("the options of a data composition schema are read", "dcs", {"action": "options"}, True, True),
    ("a data composition schema is changed", "dcs", {"action": "set"}, False, False),
    ("the dialogs are listed", "edt_dialog", {"action": "list"}, True, True),
    ("a dialog is answered", "edt_dialog", {"action": "press"}, False, False),
    ("a route map is read", "business_process_route_map", {"action": "get"}, True, True),
    ("a route map is changed", "business_process_route_map", {"action": "set"}, False, False),
    ("what is adopted is read", "adopt_metadata_object", {"action": "status"}, True, True),
    ("an object is adopted", "adopt_metadata_object", {"action": "adopt"}, False, False),
    ("a move of methods is previewed", "move_methods", {}, True, True),
    ("a move of methods is confirmed", "move_methods", {"confirm": True}, False, False),
    ("the fixture is imported after it was loaded", observe.FIXTURE_IMPORT, {}, False, False),
]
# What is not a call of a tool passes whatever it names.
METHODS = ("initialize", "notifications/initialized", "ping", "tools/list", "resources/list", "resources/read", "tasks/get", "tasks/cancel")
# (what is wrong with the message, its params)
SHAPELESS = [
    ("no params", None),
    ("params that are a list", ["reader", {}]),
    ("no name", {"arguments": {}}),
    ("a name that is no text", {"name": ["reader"], "arguments": {}}),
    ("no arguments", {"name": "reader"}),
    ("arguments that are a list", {"name": "reader", "arguments": []}),
]


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, tools: list):
        super().__init__(("127.0.0.1", 0), Handler)
        self.tools, self.got, self.says = tools, [], {}  # `says` is the result of a call of a tool, when it is not a plain answer
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        params = message.get("params")
        self.server.got.append((message["method"], params.get("name") if isinstance(params, dict) else None))
        result = {"tools": self.server.tools} if message["method"] == "tools/list" else self.server.says.get(self.server.got[-1][1], answer())
        data = json.dumps({"jsonrpc": "2.0", "id": message.get("id"), "result": result}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Gate:
    """A server that lists `tools`, a harness of its own, and the observer of an attempt with its gate on that
    harness, as observe.py puts it there. `anchor` are the tools of the build this one is compared with."""

    def __init__(self, tools: list = BUILD, anchor: object = None, listed: bool = True):
        self.tools, self.anchor, self.listed = tools, anchor, listed

    def __enter__(self) -> "Gate":
        with contextlib.ExitStack() as stack:
            self.here = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            self.server = Server(self.tools)
            stack.callback(self.server.server_close)
            stack.callback(self.server.shutdown)
            self.connect()
            stack.callback(self.observer.out.close)
            if self.listed:
                self.observer.listed = {entry["name"]: contract.sealed(entry) for entry in self.harness.list_tools()}
            self.observer.step = "probes"
            self.close = stack.pop_all().close
        return self

    def __exit__(self, *error: object) -> None:
        self.close()

    def connect(self) -> None:
        here = self.here
        self.harness = types.ModuleType("harness_of_a_gate")
        self.harness.__file__ = HARNESS.co_filename
        exec(HARNESS, self.harness.__dict__)
        self.harness.MCP_URL, self.harness.CALL_TIMEOUT, self.harness.BUILDING_RETRY_TIMEOUT = f"http://127.0.0.1:{self.server.server_port}/mcp", 30, 0
        (here / "probes.json").write_text(json.dumps({"probes": []}), encoding="utf-8")
        if self.anchor is not None:
            (here / "anchor.json").write_text(json.dumps({entry["name"]: contract.sealed(entry) for entry in self.anchor}), encoding="utf-8")
        self.observer = observe.Observer(argparse.Namespace(workspace=here, files=here, limits=LIMITS.told(), out=here / "observed.jsonl", probes=here / "probes.json",
                                                            anchor=None if self.anchor is None else here / "anchor.json"))
        self.harness.on_send(self.observer.gate)

    def sent(self, method: str, params: object) -> bool:
        """Sends one message as the harness sends any. Whether it reached the server: if the gate stopped it, nothing did."""
        self.server.got.clear()
        try:
            self.harness.raw_request(self.harness.rpc_message(method, params, 7))
        except observe.Stop as stop:
            if (str(stop), self.server.got) != (NOT_SENT, []):
                raise AssertionError(f"stopped with {stop}, and the server got {self.server.got}") from None
            return False
        name = params.get("name") if isinstance(params, dict) else None
        if self.server.got != [(method, name)]:
            raise AssertionError(f"the server got {self.server.got}")
        return True

    def told(self) -> list:
        """The facts the observer wrote down."""
        return [json.loads(line) for line in (self.here / "observed.jsonl").read_text(encoding="utf-8").splitlines()]


class TheGate(unittest.TestCase):
    def test_the_gate(self):
        for compared, anchor in ((False, None), (True, ANCHOR)):
            with Gate(anchor=anchor) as gate:
                for name, called, arguments, alone, beside in CALLS:
                    with self.subTest(name, compared=compared):
                        self.assertEqual(beside if compared else alone, gate.sent("tools/call", {"name": called, "arguments": arguments}))

    def test_every_tool_is_in_the_table_on_both_sides(self):
        called = {name for _, name, *_ in CALLS}
        self.assertEqual({entry["name"] for entry in BUILD} | {"ghost"}, called)
        self.assertLess(set(observe.MIXED), called)
        for tool_name, (key, reads) in observe.MIXED.items():
            self.assertEqual(set(reads), {arguments[key] for _, name, arguments, alone, beside in CALLS if name == tool_name and alone and beside})
        self.assertLessEqual(set(observe.harness.READ_ONLY_MODEL_ACTIONS), set(SOMETIMES))
        for tool_name, actions in observe.harness.READ_ONLY_MODEL_ACTIONS.items():
            self.assertEqual(set(actions), {arguments["action"] for _, name, arguments, alone, beside in CALLS if name == tool_name and alone and beside})
        for sent in ({True}, {False}, {True, False}):
            self.assertIn(sent, [{alone, beside} for *_, alone, beside in CALLS])

    def test_a_tool_the_build_does_not_list_is_not_called(self):
        reading = [(name, called, arguments) for name, called, arguments, alone, beside in CALLS if alone and beside and called != "reader"]
        self.assertGreater(len(reading), 10)
        with Gate(tools=[tool("reader")], anchor=ANCHOR) as gate:
            for name, called, arguments in reading:
                with self.subTest(name):
                    self.assertFalse(gate.sent("tools/call", {"name": called, "arguments": arguments}), "whatever the suite knows of its arguments")
        with Gate(anchor=[tool("reader")]) as gate:
            for name, called, arguments in reading:
                with self.subTest(name, side="the other build does not list it"):
                    self.assertTrue(gate.sent("tools/call", {"name": called, "arguments": arguments}), "the arguments make it a read whoever lists the tool")

    def test_only_a_call_of_a_tool_is_stopped(self):
        with Gate(anchor=ANCHOR) as gate:
            for method in METHODS:
                for name in ("reader", "writer", "ghost", "loose"):
                    with self.subTest(method, tool=name):
                        self.assertTrue(gate.sent(method, {"name": name, "arguments": {}}))

    def test_a_call_without_a_shape_is_not_sent(self):
        with Gate() as gate:
            for name, params in SHAPELESS:
                with self.subTest(name):
                    self.assertFalse(gate.sent("tools/call", params))
            self.assertTrue(gate.sent("tools/call", {"name": "reader", "arguments": {}}))

    def test_nothing_is_called_before_the_tools_are_read(self):
        with Gate(listed=False) as gate:
            self.assertFalse(gate.sent("tools/call", {"name": "reader", "arguments": {}}))
            self.assertTrue(gate.sent("tools/list", {}))

    def test_the_fixture_is_imported_in_its_step_only(self):
        for compared, anchor in ((False, None), (True, ANCHOR)):
            with self.subTest(compared=compared), Gate(anchor=anchor) as gate:
                for step in ("tools", "own", "settle", "probes", "end"):
                    gate.observer.step = step
                    self.assertFalse(gate.sent("tools/call", {"name": observe.FIXTURE_IMPORT, "arguments": {"projectName": "Demo"}}), step)
                gate.observer.step = "load"
                self.assertTrue(gate.sent("tools/call", {"name": observe.FIXTURE_IMPORT, "arguments": {"projectName": "Demo"}}))
                self.assertFalse(gate.sent("tools/call", {"name": "writer", "arguments": {}}), "no other write in that step")

    def test_the_calls_the_harness_makes_pass_the_gate_too(self):
        with Gate(anchor=ANCHOR) as gate:
            gate.server.got.clear()
            self.assertEqual("answer", gate.harness.observe_call("reader", {})[0])
            self.assertIn(("tools/call", "reader"), gate.server.got)
            for name in ("writer", "loose"):
                with self.subTest(name):
                    gate.server.got.clear()
                    with self.assertRaises(observe.Stop) as stop:
                        gate.harness.observe_call(name, {})
                    self.assertEqual((NOT_SENT, []), (str(stop.exception), [got for got in gate.server.got if got[0] == "tools/call"]))

    def test_a_probe_the_gate_would_stop_is_not_asked(self):
        # (the tool of the probe, its arguments, whether the build is asked)
        probes = (("reader", {}, True), ("reader", {"name": "x"}, True), ("reader", {"other": 1}, False), ("loose", {}, False), ("fresh", {}, False),
                  ("writer", {}, False), ("ghost", {}, False), ("manage_tech_log", {"name": "x"}, True), ("sort_metadata", {"name": "x"}, False))
        with Gate(anchor=ANCHOR) as gate, unittest.mock.patch.object(observe, "harness", gate.harness):
            for number, (name, arguments, asked) in enumerate(probes):
                with self.subTest(name, arguments=arguments):
                    gate.server.got.clear()
                    gate.observer.observe(catalogue.check({"probes": [{"id": f"probe-{number}", "tool": name, "args": arguments}]})[0])
                    fact = gate.told()[-1]
                    self.assertEqual(("probe", f"probe-{number}", "answer" if asked else "not-offered"), (fact["kind"], fact["id"], fact["record"]["outcome"]))
                    self.assertEqual([("tools/call", name)] * asked, [got for got in gate.server.got if got[0] == "tools/call"])


if __name__ == "__main__":
    unittest.main()
