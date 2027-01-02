"""The open names another suite builds on: how a call ended, tools/list as sent, a hook on every request. No EDT."""

import http.client
import importlib.util
import json
from pathlib import Path
import socket
import unittest
from unittest import mock
import urllib.error


E2E = Path(__file__).resolve().parents[1]
ID = "<id>"  # in a body: the id of the request it answers


def fresh_harness():
    spec = importlib.util.spec_from_file_location("call_outcomes_harness", E2E / "harness.py")
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    harness._record_attempt = mock.Mock()
    harness._record_outcome = mock.Mock()
    return harness


def said(result):
    return '{"jsonrpc":"2.0","id":%s,"result":%s}' % (ID, json.dumps(result))


def failed(error):
    return '{"jsonrpc":"2.0","id":%s,"error":%s}' % (ID, json.dumps(error))


TEXT = {"content": [{"type": "text", "text": "ok"}]}


class Answered:
    status, headers = 200, {}

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *failure):
        return False

    def read(self):
        return self.body.encode("utf-8")


class Wire:
    """Stands for urlopen. tools/call is answered with the next of `bodies`, an exception among them is raised;
    tools/list with its pages in turn; anything else with an empty result."""

    def __init__(self, *bodies, pages=()):
        self.bodies, self.pages, self.sent = list(bodies), list(pages), []

    def __call__(self, request, timeout=None):
        message = json.loads(request.data) if request.data else None
        self.sent.append(message)
        asked = message if isinstance(message, dict) else {}
        method = asked.get("method")
        body = self.bodies.pop(0) if method == "tools/call" else self.pages.pop(0) if method == "tools/list" else said({})
        if isinstance(body, BaseException):
            raise body
        return Answered(body.replace(ID, json.dumps(asked.get("id"))))


def page(*tools, cursor=None):
    return said({"tools": list(tools), **({"nextCursor": cursor} if cursor else {})})


class Case(unittest.TestCase):
    def setUp(self):
        self.h = fresh_harness()

    def wired(self, *bodies, pages=()):
        wire = Wire(*bodies, pages=pages)
        patcher = mock.patch.object(self.h.urllib.request, "urlopen", wire)
        patcher.start()
        self.addCleanup(patcher.stop)
        return wire


ENVELOPES = [
    # (what the body is, the body, the outcome)
    ("a text answer", said(TEXT), "answer"),
    ("an answer whose data say it failed", said({**TEXT, "structuredContent": {"success": False, "error": "no"}}), "answer"),
    ("an answer in an SSE frame", "event: message\ndata: %s\n\n" % said(TEXT), "answer"),
    ("a refusal", said({**TEXT, "isError": True}), "refusal"),
    ("a protocol error", failed({"code": -32602, "message": "bad arguments"}), "protocol-error"),
    ("no JSON", "<html>502</html>", "malformed"),
    ("an empty body", "", "malformed"),
    ("NaN", said(TEXT).replace('"ok"', "NaN"), "malformed"),
    ("Infinity", said(TEXT).replace('"ok"', "Infinity"), "malformed"),
    ("-Infinity", said(TEXT).replace('"ok"', "-Infinity"), "malformed"),
    ("a number too large to hold", said(TEXT).replace('"ok"', "1e400"), "malformed"),
    ("a number too small to hold", said(TEXT).replace('"ok"', "-1e400"), "malformed"),
    ("a large number that can be held", said(TEXT).replace('"ok"', "1e300"), "answer"),
    ("the id of another request", said(TEXT).replace(ID, "0"), "malformed"),
    ("the id as a text", said(TEXT).replace(ID, '"%s"' % ID), "malformed"),
    ("the id as a fraction", said(TEXT).replace(ID, ID + ".0"), "malformed"),
    ("no id", '{"jsonrpc":"2.0","result":{}}', "malformed"),
    ("another protocol", said(TEXT).replace('"2.0"', '"1.0"'), "malformed"),
    ("a result and an error", said(TEXT)[:-1] + ',"error":{"code":1}}', "malformed"),
    ("neither a result nor an error", '{"jsonrpc":"2.0","id":%s}' % ID, "malformed"),
    ("a result that is a list", said([]), "malformed"),
    ("a result that is null", said(None), "malformed"),
    ("an error that is a text", failed("bad"), "malformed"),
    ("a list of answers", "[%s]" % said(TEXT), "malformed"),
]


class HowACallEnds(Case):
    def test_the_outcomes_are_a_closed_set(self):
        self.assertEqual(("answer", "refusal", "protocol-error", "schema-violation", "malformed", "no-answer",
                          "no-connection"), self.h.CALL_OUTCOMES)

    def test_the_envelope_decides_the_outcome(self):
        for name, body, outcome in ENVELOPES:
            with self.subTest(name):
                self.wired(body)
                got, result = self.h.observe_call("probe", {})
                self.assertEqual(outcome, got)
                if outcome == "malformed":
                    self.assertIsNone(result)
                else:
                    self.assertIsInstance(result, self.h.Result)
                    self.assertIn("error" if outcome == "protocol-error" else "result", result.raw)

    def test_a_body_is_read_as_a_call_reads_it(self):
        for name, body, outcome in ENVELOPES:
            with self.subTest(name):
                got, result = self.h.read_answer(body.replace(ID, "7"), 7)
                self.assertEqual(outcome, got)
                self.assertEqual(outcome == "malformed", result is None)

    def test_an_answer_that_breaks_its_schema_is_kept(self):
        schema = {"type": "object", "required": ["rows"], "properties": {"rows": {"type": "array"}}}
        broken = {**TEXT, "structuredContent": {"rows": 3}}
        self.wired(said(broken), pages=[page({"name": "probe", "outputSchema": schema})])
        outcome, result = self.h.observe_call("probe", {})
        self.assertEqual("schema-violation", outcome)
        self.assertEqual({"rows": 3}, result.structured)
        self.wired(said(broken))
        with self.assertRaisesRegex(self.h.SchemaViolation, r'probe structuredContent \$\["rows"\]: type') as raised:
            self.h.call("probe", {})
        self.assertIsInstance(raised.exception, AssertionError)
        self.assertEqual({"rows": 3}, raised.exception.result.structured)

    def test_a_schema_the_harness_cannot_check_is_not_an_outcome(self):
        answer = said({**TEXT, "structuredContent": {}})
        for name, entry, error in (("an unknown keyword", {"name": "probe", "outputSchema": {"minProperties": 1}}, "SchemaUnsupported"),
                                   ("an unknown type", {"name": "probe", "outputSchema": {"type": "decimal"}}, "SchemaUnsupported"),
                                   ("a tool that is not listed", {"name": "other"}, "ToolNotDeclared")):
            with self.subTest(name):
                self.h = fresh_harness()
                self.wired(answer, pages=[page(entry), page(entry)])
                with self.assertRaises(getattr(self.h, error)) as raised:
                    self.h.observe_call("probe", {})
                self.assertIsInstance(raised.exception, AssertionError)
                self.assertNotIsInstance(raised.exception, self.h.SchemaViolation)

    def test_no_answer_and_no_connection(self):
        timeout, refused = TimeoutError("timed out"), ConnectionRefusedError("refused")
        for name, failure, outcome in (
                ("the socket timed out", timeout, "no-answer"),
                ("the same, as urllib wraps it", urllib.error.URLError(timeout), "no-answer"),
                ("the same, by its old name", socket.timeout("timed out"), "no-answer"),
                ("nobody listens", refused, "no-connection"),
                ("the same, as urllib wraps it", urllib.error.URLError(refused), "no-connection"),
                ("the server hung up", http.client.RemoteDisconnected("closed"), "no-connection"),
                ("the body was cut", http.client.IncompleteRead(b"{"), "no-connection")):
            with self.subTest(name):
                self.h = fresh_harness()
                self.wired(failure)
                self.assertEqual((outcome, None), self.h.observe_call("probe", {}))

    def test_after_a_call_without_an_answer_no_call_is_sent(self):
        wire = self.wired(TimeoutError("timed out"), said(TEXT))
        self.assertEqual(("no-answer", None), self.h.observe_call("probe", {}))
        self.assertEqual(("no-answer", None), self.h.observe_call("probe", {}))
        self.assertEqual(1, len(wire.sent))

    def test_only_an_observed_call_is_read_strictly(self):
        loose = said(TEXT).replace(ID, "0").replace('"ok"', "NaN")
        self.wired(loose, loose, loose)
        self.assertFalse(self.h.call("probe", {}).is_error)
        self.assertEqual(("malformed", None), self.h.observe_call("probe", {}))
        self.assertFalse(self.h.call("probe", {}).is_error)


class ToolsAsListed(Case):
    def test_every_page_comes_as_it_was_sent(self):
        first = {"name": "a", "description": "A.", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}}
        second = {"name": "b", "outputSchema": None, "x-unknown": [1.0, 1]}
        wire = self.wired(pages=[page(first, cursor="next"), page(second)])
        self.assertEqual([first, second], self.h.list_tools())
        self.assertEqual([{}, {"cursor": "next"}], [message["params"] for message in wire.sent])

    def test_a_list_that_cannot_be_trusted_is_refused(self):
        tool = {"name": "a"}
        for name, pages, error in (
                ("a cursor twice", [page(tool, cursor="again"), page({"name": "b"}, cursor="again")], AssertionError),
                ("a name twice", [page(tool, cursor="next"), page(tool)], AssertionError),
                ("an entry without a name", [page({"description": "nameless"})], AssertionError),
                ("an entry that is no object", [page("a")], AssertionError),
                ("no list", [said({"tools": {"a": tool}})], AssertionError),
                ("an error", [failed({"code": -32601, "message": "no such method"})], AssertionError),
                ("NaN", [page(tool).replace('"a"', "NaN")], ValueError),
                ("the id of another request", [page(tool).replace(ID, "0")], ValueError)):
            with self.subTest(name):
                self.wired(pages=pages)
                with self.assertRaises(error):
                    self.h.list_tools()

    def test_the_schema_cache_still_reads_the_list_its_own_way(self):
        tool = {"name": "a", "outputSchema": {"type": "object"}}
        self.wired(pages=[page(tool, cursor="next"), page({"name": "a"})])
        self.assertEqual({"a": None}, self.h._output_schemas())


class BeforeARequestIsSent(Case):
    def test_the_hook_sees_every_request(self):
        seen = []
        self.h.on_send(lambda method, params: seen.append((method, params)))
        wire = self.wired(said(TEXT), pages=[page({"name": "probe"})])
        self.h.initialize()
        self.h.list_tools()
        self.h.observe_call("probe", {"q": 1})
        self.h.raw_request(["not", "a", "message"])
        self.h.raw_request(http_method="DELETE", session="s")
        self.assertEqual(["initialize", "notifications/initialized", "tools/list", "tools/call", None], [method for method, _ in seen])
        self.assertEqual({"name": "probe", "arguments": {"q": 1}}, seen[3][1])
        self.assertIsNone(seen[4][1])
        self.assertEqual(6, len(wire.sent))

    def test_a_hook_that_raises_stops_the_request(self):
        class Refused(Exception):
            pass

        def gate(method, params):
            if method == "tools/call":
                raise Refused(params["name"])

        self.h.on_send(gate)
        wire = self.wired(pages=[page({"name": "probe"})])
        for ask in (self.h.call, self.h.observe_call):
            with self.subTest(ask.__name__), self.assertRaises(Refused):
                ask("probe", {})
        self.assertEqual([], wire.sent)
        self.assertEqual([{"name": "probe"}], self.h.list_tools())


class ReadOnlyCalls(Case):
    def test_the_open_name_answers_as_the_suite_does(self):
        for tool, arguments, reads in (
                ("dcs", {"action": "get"}, True), ("dcs", {"action": "replace"}, False), ("dcs", {}, False),
                ("manage_tech_log", {}, True), ("manage_tech_log", {"mode": "status"}, True),
                ("manage_tech_log", {"mode": "enable"}, False),
                ("sort_metadata", {"mode": "list"}, True), ("sort_metadata", {}, False),
                ("move_methods", {}, True), ("move_methods", {"confirm": True}, False),
                ("get_project_errors", {"projectName": "p"}, False), ("dcs", None, False)):
            with self.subTest(tool=tool, arguments=arguments):
                self.assertIs(reads, self.h.is_read_only_call(tool, arguments))
                self.assertIs(reads, self.h._is_read_only_model_action(tool, arguments))


class LogRatchetNames(Case):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("call_outcomes_ratchet", E2E / "tools" / "test_edt_log_ratchet.py")
        self.ratchet = importlib.util.module_from_spec(spec)
        with mock.patch.dict("sys.modules", {"harness": self.h}), mock.patch.object(self.h, "REGISTRY", []):
            spec.loader.exec_module(self.ratchet)

    def test_the_open_names_are_the_ratchet_s_own_helpers(self):
        with mock.patch.object(self.ratchet, "_collect_our_errors", return_value=({"ours": 2}, True)) as collect, \
                mock.patch.object(self.ratchet, "_emit_log_probe", return_value="token") as emit:
            self.assertEqual(({"ours": 2}, True), self.ratchet.plugin_log_errors("ws"))
            self.assertEqual(({"ours": 2}, True), self.ratchet.plugin_log_errors("ws", "token"))
            self.assertEqual("token", self.ratchet.emit_log_probe())
        self.assertEqual([mock.call("ws", None), mock.call("ws", "token")], collect.call_args_list)
        emit.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
