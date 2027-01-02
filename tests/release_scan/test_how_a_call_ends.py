"""How a call ends, against a server that answers as it is told to: the outcome is the harness's, the row is the scan's."""

from __future__ import annotations

import http.server
import json
import threading
import types
import unittest

from scanner import compare, record
from scanner.e2e import SUITE
from tables import answer, asked, lines, names, refusal, text

COUNTED = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}
TOOLS = [{"name": "count", "inputSchema": {"type": "object"}, "outputSchema": COUNTED},
         {"name": "plain", "inputSchema": {"type": "object"}},
         {"name": "odd", "inputSchema": {"type": "object"}, "outputSchema": {"type": "object", "pattern": "^x"}}]
HARNESS = compile((SUITE / "harness.py").read_text(encoding="utf-8"), str(SUITE / "harness.py"), "exec")

# What the server does with a tools/call: a result or an error to put into the envelope, or one of the words below.
HANG, DROP, NOT_JSON, NAN, OVERFLOW, ANOTHER_ID, NOT_OFFERED = "hang", "drop", "not-json", "nan", "overflow", "another-id", "not-offered"
TWO = answer({"n": 2}, text("Two"))
THREE = answer({"n": 3}, text("Three"))
NO = refusal("No such project")
BROKEN = answer({"n": "two"}, text("Two"))  # breaks the outputSchema of `count`
INVALID = {"error": {"code": -32602, "message": "Invalid params", "data": {"param": "n"}}}
OUTCOME = {"answer": TWO, "refusal": NO, "protocol-error": INVALID, "schema-violation": BROKEN, "malformed": NOT_JSON}


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.does, self.released = None, threading.Event()
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    def handle_error(self, request: object, client_address: object) -> None:
        pass  # a client that stopped waiting


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        does = self.server.does if message["method"] == "tools/call" else {"tools": TOOLS}
        if does == HANG:
            self.server.released.wait(5)
        if does in (HANG, DROP):
            self.close_connection = True
            return
        data = body(does, message["id"]).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def body(does: object, request: int) -> str:
    """The response the server gives to request number `request`."""
    if does == NOT_JSON:
        return "<html>Bad gateway</html>"
    said = {ANOTHER_ID: TWO, NAN: answer({"n": "nan"}), OVERFLOW: answer({"n": "overflow"})}.get(does, does) if isinstance(does, str) else does
    sent = json.dumps({"jsonrpc": "2.0", "id": request + (does == ANOTHER_ID), **(said if "error" in said else {"result": said})})
    return sent.replace('"nan"', "NaN").replace('"overflow"', "1e400")  # a number Python reads as infinity


class Scene:
    """A server and a harness of its own, as every attempt of the scan has: the harness keeps its state for good."""

    def __enter__(self) -> "Scene":
        self.server = Server()
        self.harness = types.ModuleType("harness_of_a_scene")
        self.harness.__file__ = HARNESS.co_filename
        exec(HARNESS, self.harness.__dict__)
        self.harness.MCP_URL, self.harness.CALL_TIMEOUT, self.harness.BUILDING_RETRY_TIMEOUT = f"http://127.0.0.1:{self.server.server_port}/mcp", 30, 0
        return self

    def __exit__(self, *error: object) -> None:
        self.server.released.set()
        self.server.shutdown()
        self.server.server_close()

    def call(self, does: object, tool: str = "count") -> tuple:
        self.server.does = does
        return self.harness.observe_call(tool, {})

    def record(self, does: object, make: object) -> dict:
        probe = asked()
        return make(probe, NOT_OFFERED) if does == NOT_OFFERED else make(probe, *self.call(does))


class Ends:
    """One row: what the server does for the base build, then what it does for the new one and the lines expected."""

    def __init__(self, name: str, base: object, *steps: tuple):
        self.name, self.base, self.steps = name, base, steps

    def check(self, make: object = record.probe, judge: object = compare.probe) -> None:
        with Scene() as scene:
            base = scene.record(self.base, make)
            for build, expected in self.steps:
                got = lines(judge(base, scene.record(build, make)), {"error", "code", *names([self.base, build])}, expected)
                if got != sorted(expected):
                    raise AssertionError(f"{self.name}, then {build if isinstance(build, str) else json.dumps(build)}: expected {sorted(expected)}, got {got}")


class NotRecorded:
    """One row: a call that ends an attempt. It has an outcome and no record."""

    def __init__(self, name: str, does: str, outcome: str):
        self.name, self.does, self.outcome = name, does, outcome

    def check(self, make: object = record.probe, judge: object = compare.probe) -> None:
        with Scene() as scene:
            scene.harness.CALL_TIMEOUT = 0.3  # the server waits longer than that before it hangs up
            ended = scene.call(self.does)
            if ended != (self.outcome, None):
                raise AssertionError(f"{self.name}: expected {self.outcome}, got {ended}")
            try:
                made = make(asked(), *ended)
            except ValueError:
                return
            raise AssertionError(f"{self.name}: a call that ends the attempt got a record: {made}")


def changed(expected: str, actual: str) -> list:
    return [f"broken: outcome-changed {expected} -> {actual}"]


CASES = [
    *(Ends(f"{name} against every other outcome", does, (does, []), *((other, changed(name, word)) for word, other in OUTCOME.items() if word != name))
      for name, does in OUTCOME.items()),
    Ends("an answer that is not an envelope", TWO,
         (NAN, changed("answer", "malformed")),
         (OVERFLOW, changed("answer", "malformed")),
         (ANOTHER_ID, changed("answer", "malformed")),
         (NOT_JSON, changed("answer", "malformed"))),
    Ends("two answers that are not envelopes are the same", NOT_JSON,
         (NAN, []),
         (TWO, changed("malformed", "answer"))),
    Ends("an outcome that changes is one row whatever else changes", TWO,
         (refusal("No", n=7, more=1), changed("answer", "refusal")),
         ({**THREE, "isError": True}, changed("answer", "refusal")),
         (THREE, ["broken: value-changed /n x1"])),
    Ends("a flag in the data is not the outcome", answer({"n": 2, "success": True}, text("Two")),
         (answer({"n": 2, "success": False}, text("Two")), ["broken: value-changed /success x1"]),
         (answer({"n": 2, "success": True}, text("Two"), isError=True), changed("answer", "refusal"))),
    Ends("an answer that breaks its schema is kept", BROKEN,
         (answer({"n": "three"}, text("Two")), ["broken: value-changed /n x1", "coverage: data"]),
         (answer({"n": None}, text("Two")), ["broken: type-changed /n string -> null"]),
         (answer({"n": 2}, text("Two")), changed("schema-violation", "answer"))),
    Ends("two errors of the protocol", INVALID,
         ({"error": {**INVALID["error"], "code": -32603}}, ["broken: value-changed /error/code x1", "coverage: outcome_only"]),
         ({"error": {**INVALID["error"], "message": "Bad params"}}, ["not_assessed: changed text"]),
         ({"error": {**INVALID["error"], "data": {"param": "m"}}}, ["not_assessed: changed text"]),
         ({"error": {"code": -32602, "message": "Invalid params"}}, ["not_assessed: changed text"]),
         ({"error": {**INVALID["error"], "retry": True}}, ["not_assessed: changed rest"]),
         ({"error": {"message": "Invalid params", "data": {"param": "n"}}}, ["lost_fields: key-lost /error/code"]),
         ({"error": {**INVALID["error"], "code": "-32602"}}, ["broken: type-changed /error/code number -> string"]),
         ({"error": {**INVALID["error"], "code": -32603, "message": "Internal error"}}, ["broken: value-changed /error/code x1"])),
    Ends("a call the build does not offer", TWO,
         (NOT_OFFERED, ["coverage: not_offered"]),
         (THREE, ["broken: value-changed /n x1", "coverage: data"])),
    Ends("a call the base did not offer", NOT_OFFERED,
         (TWO, ["coverage: not_offered"]),
         (NO, ["coverage: not_offered"]),
         (NOT_OFFERED, ["coverage: not_offered"])),
    NotRecorded("a call without an answer", HANG, "no-answer"),
    NotRecorded("a call that loses the connection", DROP, "no-connection"),
]


class HowACallEnds(unittest.TestCase):
    def test_how_a_call_ends(self):
        for case in CASES:
            with self.subTest(case.name):
                case.check()

    def test_the_server_says_how_each_call_ended(self):
        with Scene() as scene:
            for word, does in OUTCOME.items():
                with self.subTest(word):
                    outcome, result = scene.call(does)
                    self.assertEqual((word, word != "malformed"), (outcome, result is not None))
            self.assertEqual({"n": "two"}, scene.call(BROKEN)[1].structured)
            self.assertEqual("answer", scene.call(BROKEN, "plain")[0])  # a tool without a schema breaks none
            self.assertEqual(("malformed", None), scene.call(NAN))
            self.assertEqual(("malformed", None), scene.call(OVERFLOW, "plain"))
            self.assertEqual(set(OUTCOME) | {"no-answer", "no-connection"}, set(scene.harness.CALL_OUTCOMES))

    def test_a_schema_that_cannot_be_checked_is_no_outcome(self):
        with Scene() as scene:
            with self.assertRaises(scene.harness.SchemaUnsupported):
                scene.call(TWO, "odd")
            with self.assertRaises(scene.harness.ToolNotDeclared):
                scene.call(TWO, "ghost")

    def test_a_record_knows_the_outcomes_of_a_call_and_one_of_its_own(self):
        for outcome in ("ok", "no-answer", "no-connection", "started", ""):
            with self.subTest(outcome), self.assertRaises(ValueError):
                record.probe(asked(), outcome)
        self.assertEqual("not-offered", record.probe(asked(), "not-offered")["outcome"])


if __name__ == "__main__":
    unittest.main()
