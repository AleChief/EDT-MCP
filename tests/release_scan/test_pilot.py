"""The worker of the pilot and the record made of its lines, against the server of test_observe.py."""

from __future__ import annotations

import json
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import pilot
import pilot_observe
from scanner.e2e import harness, ratchet
from test_observe import Case, Handler, said  # Case brings the server and no test of its own

ONE, TWO = {"id": "one", "tool": "ask", "args": {"q": "1"}}, {"id": "two", "tool": "list_projects", "args": {"format": "json"}}
ROWS = {"n": 1, "rows": [{"name": "a"}, {"name": "b"}]}
GITHUB = Path(__file__).resolve().parents[2] / ".github"


class Worker(Case):
    def attempt(self, probes: list[dict], *options: str, why: str = "") -> dict:
        """pilot_observe.main() on the harness of this process, its pauses cut out, and the record of what it wrote."""
        (self.box / "probes.json").write_text(json.dumps(probes), encoding="utf-8")
        lines = self.box / "observed.jsonl"
        lines.write_text("", encoding="utf-8")
        argv = ["pilot_observe.py", "--workspace", str(self.box / "ws"), "--files", str(self.box / "files"), "--probes", str(self.box / "probes.json"), "--out", str(lines), *options]
        keep = {name: getattr(harness, name) for name in ("_post", "_SESSION_ID", "_OUTPUT_SCHEMAS", "_TIMED_OUT", "_FIXTURES_FROZEN", "RUN_STARTED_AT", "wait_for_named_projects_ready")}
        with mock.patch.dict("os.environ", {"EDT_MCP_ALLOWED_ROOTS": f"scan={self.box / 'files'}"}), \
                mock.patch.multiple(harness, MCP_URL=self.server.url + "/mcp", MCP_PORT=str(self.server.server_port), CALL_TIMEOUT=1.0, BUILDING_RETRY_TIMEOUT=0), \
                mock.patch.object(ratchet, "RUN_STARTED_AT", 0), mock.patch.object(time, "sleep"), mock.patch.object(sys, "argv", argv):
            try:
                self.assertEqual(pilot_observe.main(), 0)
            finally:
                for name, value in keep.items():
                    setattr(harness, name, value)
        return pilot.record(lines, why, True, probes)

    def test_a_whole_attempt(self) -> None:
        self.server.answers["ask"] = said(json.dumps(ROWS, indent=1), structuredContent=ROWS)
        seen = self.attempt([ONE, TWO])
        self.assertEqual((seen["status"], list(seen["probes"])), ("complete", ["one", "two"]), seen)
        one = seen["probes"]["one"]
        self.assertEqual((one["outcome"], one["class"], one["unkeyed"], sorted(one["leaves"])), ("ok", "data", [], ["/n", "/rows/0/name", "/rows/1/name"]))
        self.assertEqual(one["data"], pilot_observe.mark(ROWS))
        self.assertEqual(one["rest"], pilot_observe.mark({"content": []}), "a text that copies the structure is no remainder")
        self.assertEqual(set(seen["seconds"]), {"tools", "own", "load", "ready", "settle", "probes", "end"})
        self.assertEqual((seen["files"]["wrote"], seen["files"]["before"] == seen["files"]["after"], seen["log"]["signatures"], seen["tools"]["count"]), ([], True, [], 7))
        self.assertEqual([c[0] for c in self.server.calls].count("ask"), 1, "one pass")
        self.assertRegex(one["leaves"]["/n"], r"^i[0-9a-f]{8}$", "a type letter and a digest, never the value")

    def test_the_answers_themselves_are_kept_on_request_only(self) -> None:
        long = ONE | {"id": "long", "args": {"q": "2"}}
        self.server.answers["ask"] = lambda args: said(json.dumps(ROWS, indent=1), structuredContent=ROWS) if args["q"] == "1" else said("x" * (pilot_observe.KEEP + 5))
        seen = self.attempt([ONE, long], "--keep-texts")["probes"]
        self.assertEqual((seen["one"]["structure"], seen["one"]["text"], "cut" in seen["one"]), (pilot_observe.canon(ROWS), "", False))
        self.assertEqual((len(seen["long"]["text"]), seen["long"]["cut"], "structure" in seen["long"]), (pilot_observe.KEEP, {"text": pilot_observe.KEEP + 5}, False))
        self.assertFalse({"text", "structure", "cut"} & set(self.attempt([ONE, long])["probes"]["one"]))

    def test_the_probes_are_asked_backwards_on_request(self) -> None:
        seen = self.attempt([ONE, TWO], "--reverse")
        self.assertEqual((seen["status"], list(seen["probes"])), ("complete", ["two", "one"]))

    def test_what_an_attempt_leaves_behind(self) -> None:
        def answer(args: dict) -> dict:
            (self.box / "ws" / "Demo" / "a.txt").write_text("written", encoding="utf-8")
            self.server.write_log(4, "swallowed 17")
            return said("**Answer:** ask")
        self.server.answers["ask"] = answer
        seen = self.attempt([ONE])
        self.assertEqual((seen["files"]["wrote"], len(seen["log"]["signatures"])), (["Demo/a.txt"], 1))
        self.assertNotEqual(seen["files"]["before"], seen["files"]["after"])

    def test_how_an_attempt_fails(self) -> None:
        def silent(handler: Handler, message: dict) -> bool:
            if (message.get("params") or {}).get("name") != "ask":
                return False
            threading.Event().wait(3)
            return True
        refusal = said("no", isError=True)
        for name, answers, raw, probes, want in [
            ("a probe without an answer", {}, silent, [TWO, ONE, TWO | {"id": "three"}], ("failed", "no-answer", "one", 2)),
            ("a fixture that is not imported", {"import_configuration_from_xml": refusal}, None, [ONE, TWO], ("failed", "fixture-not-loaded", "$start", 2)),
            ("a fixture that never comes to rest", {"get_problem_summary": refusal}, None, [ONE, TWO], ("failed", "fixture-not-settled", "$start", 2)),
            ("no probe with an answer", {"ask": refusal}, None, [ONE], ("failed", "fixture-not-loaded", "$start", 1)),
            ("a call the build does not admit as a read", {}, None, None, ("stopped", "call-not-read-only", "$start", None)),
        ]:
            with self.subTest(name):
                self.server.answers, self.server.raw = answers, raw
                if probes is None:
                    self.server.tools = [dict(t, annotations={"readOnlyHint": False}) if t["name"] == "get_problem_summary" else t for t in self.server.tools]
                seen = self.attempt(probes or [ONE])
                failure = seen["failure"]
                self.assertEqual((seen["status"], failure["kind"], failure["at"], failure.get("unanswered")), want, seen)

    def test_an_attempt_stopped_from_outside(self) -> None:
        for why, want in [("time-budget", ("stopped", "time-budget")), ("scanner-failed", ("stopped", "scanner-failed")), ("no-answer", ("failed", "no-answer"))]:
            with self.subTest(why):
                seen = self.attempt([ONE], why=why)
                self.assertEqual((seen["status"], seen["failure"]["kind"]), want)


class Kept(unittest.TestCase):
    def test_which_arrays_no_identity_can_compare(self) -> None:
        for name, value, want in [
            ("scalars", {"a": [1, 1, "x"]}, []),
            ("items that differ in a scalar field", {"a": [{"n": 1}, {"n": 2}]}, []),
            ("two items with the same scalar fields", {"a": [{"n": 1, "more": [1]}, {"n": 1, "more": [2]}]}, ["/a"]),
            ("the same array twice among the items", [[1], [1]], [""]),
            ("inside every item, with a name that needs escaping", [{"n": 1, "a/b": [{}, {}]}, {"n": 2, "a/b": []}], ["/*/a~1b"]),
        ]:
            with self.subTest(name):
                self.assertEqual(pilot_observe.unkeyed(value), want)

    def test_a_remainder_is_kept_as_lines_to_read(self) -> None:
        rest = {"isError": True, "content": [{"type": "text", "text": "a\nb"}, {"type": "image", "data": "x"}]}
        self.assertEqual(pilot_observe.readable(rest), 'isError: true\na\nb\n{"data":"x","type":"image"}')
        self.assertEqual(pilot_observe.readable({"code": -1}), "code: -1")

    def test_a_leaf_tells_its_type(self) -> None:
        found = pilot_observe.leaves({"a": None, "b": True, "c": 1, "d": "1", "e": {}, "f": [], "g": [0.5]})
        self.assertEqual({k: v[0] for k, v in found.items()}, {"/a": "n", "/b": "b", "/c": "i", "/d": "s", "/e": "o", "/f": "a", "/g/0": "i"})
        self.assertNotEqual(found["/c"][1:], found["/d"][1:], "1 is not the text 1")

    def test_the_leaves_of_an_answer_equal_to_the_first_are_not_kept(self) -> None:
        def attempt(data: str, status: str = "complete") -> dict:
            return {"status": status, "probes": {"p": {"data": data, "leaves": {"/n": "i1"}}}}
        first, same, other, cut = attempt("d"), attempt("d"), attempt("x"), attempt("x", "failed")
        reference: dict = {}
        for seen in (cut, first, same, other):
            pilot.compact(seen, reference)
        self.assertEqual(["leaves" in a["probes"]["p"] for a in (cut, first, same, other)], [False, True, False, True])


class Workflow(unittest.TestCase):
    def setUp(self) -> None:
        self.gate, self.mine = ((GITHUB / "workflows" / name).read_text(encoding="utf-8") for name in ("e2e-tests.yml", "pilot-rs.yml"))

    def test_the_key_of_the_base_is_computed_from_what_the_e2e_gate_sets(self) -> None:
        def env(source: str) -> dict[str, str]:
            return dict(re.findall(r'(?m)^  ([A-Z0-9_]+): "([^"]+)"$', source))
        inputs = dict(re.findall(r"(?m)^      ([a-z0-9-]+):\n(?:        .*\n)*?        default: \"([^\"]+)\"$", self.gate))
        want = {**env(self.gate), "ECLIPSE_ARCHIVE": inputs["eclipse-archive"], "ECLIPSE_P2": inputs["eclipse-p2"], "ORBIT_SIMREL_P2": inputs["orbit-simrel-p2"]}
        want["EDT_P2"] = want["EDT_P2"].replace("${{ inputs.edt }}", "2026.2")
        read = set(re.findall(r'"\$([A-Z][A-Z0-9_]*)"', (GITHUB / "scripts" / "edt-base-key.sh").read_text(encoding="utf-8"))) - {"EDT_BUILD", "H"}
        self.assertGreaterEqual(len(read), 12)
        self.assertEqual({name: env(self.mine).get(name) for name in read}, {name: want[name] for name in read})

    def test_a_job_ends_within_110_minutes_and_the_budget_before_its_step(self) -> None:
        job = self.mine.split("\n  attempts:\n")[1]
        budget = int(re.search(r"--budget (\d+)", job)[1]) / 60  # type: ignore[index]
        step, whole = (int(re.search(rf"(?m)^ {{{indent}}}timeout-minutes: (\d+)$", job)[1]) for indent in (8, 4))  # type: ignore[index]
        self.assertEqual(budget * 60, pilot.BUDGET)
        self.assertLess(budget + 5, step)
        self.assertLessEqual(step + 10, whole)
        self.assertLessEqual(whole, 110)
        self.assertEqual(len(re.findall(r"if: github.event_name == 'workflow_dispatch' && github.repository != 'DitriXNew/EDT-MCP'", self.mine)), 2, "a fork only, and only by hand")

    def test_the_jobs_and_the_kept_texts_are_inputs(self) -> None:
        inputs = dict(re.findall(r"(?m)^      ([a-z_]+):\n(?:        .*\n)*?        default: \"?([^\"\n]+)\"?$", self.mine.split("\n  push:")[0]))
        self.assertEqual(inputs, {"attempts": "10", "jobs": "6", "keep_texts": "false"})
        self.assertIn("job: ${{ fromJSON(inputs.jobs == '2' && '[1, 2]' || '[1, 2, 3, 4, 5, 6]') }}", self.mine)
        self.assertIn("args+=(--keep-texts)", self.mine)


if __name__ == "__main__":
    unittest.main()
