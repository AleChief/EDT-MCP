"""The worker of the pilot and the record made of its lines, against the server of test_observe.py."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import observe
import pilot
import pilot_observe
from scanner.e2e import harness, ratchet
from test_observe import BUILDING, READY, Case, Handler, said, settle  # Case brings the server and no test of its own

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
        self.assertEqual((seen["settled"], seen["unready"]), ({"readings": 1 + observe.QUIET}, []))
        self.assertEqual([c for c in self.server.calls if c[0] == "get_project_errors" and c[1]["projectName"] in ("Demo", "DemoExt")],
                         [("get_project_errors", {"projectName": name}) for name in ("Demo", "DemoExt")] * (1 + observe.QUIET), "the problems of both projects at every reading")

    def test_the_answers_that_say_the_workspace_was_not_ready_are_named(self) -> None:
        late = ONE | {"id": "late", "args": {"q": "2"}}
        self.server.answers["ask"] = lambda args: said("**Origin:** core\n" + "**Extension coverage incomplete:** search dependencies or readiness could not be determined.\n" * (args["q"] == "2"))
        seen = self.attempt([ONE, late, TWO], "--reverse")
        self.assertEqual((seen["status"], seen["unready"]), ("complete", ["late"]))

    def test_an_answer_given_before_the_workspace_was_ready_is_asked_for_once_more(self) -> None:
        late, early = ONE | {"id": "late", "args": {"q": "2"}}, "**Scan incomplete:** search-scope project(s) still not ready: DemoExt (building)."
        # (what happens, the answers to the probe in turn, readings in which the extension still builds after the first;
        #  reasked, unready, not_checked, the text that is kept, how often the probe is asked, readings between two askings)
        for name, answers, building, want in [
            ("no answer says so", ["clean"], 0, ([], [], None, "clean", 1, 0)),
            ("the second answer is clean", [early, "clean"], 0, (["late"], [], None, "clean", 2, 1)),
            ("the extension is ready at the second reading only", [early, "clean"], 1, (["late"], [], None, "clean", 2, 2)),
            ("the second answer says the same", [early, early + " Again.", "never asked for"], 0, (["late"], ["late"], "server-not-ready", early + " Again.", 2, 1)),
        ]:
            with self.subTest(name):
                left, builds = list(answers), []

                def answer(args: dict) -> dict:
                    if args["q"] == "1":
                        return said("**Answer:** ask")
                    builds.extend(["building"] * building if len(left) == len(answers) else [])
                    return said(left.pop(0))
                self.server.calls.clear()
                self.server.answers = {"ask": answer, "list_projects": lambda args: said("{}", structuredContent={"projects": [
                    {"name": "Demo", "state": "ready"}, {"name": "DemoExt", "state": builds.pop() if builds else "ready"}]})}
                seen = self.attempt([ONE, late], "--keep-texts")
                kept, calls = seen["probes"]["late"], [c[0] if c[0] != "ask" else c[1]["q"] for c in self.server.calls]
                first = calls.index("2")
                between = calls[first + 1:calls.index("2", first + 1)] if calls.count("2") > 1 else []
                self.assertEqual((seen["status"], list(seen["probes"])), ("complete", ["one", "late"]), seen)
                self.assertEqual((seen["reasked"], seen["unready"], kept.get("not_checked"), kept["text"], calls.count("2"), between), (*want[:5], ["list_projects"] * want[5]))
                self.assertEqual(kept["rest"], pilot_observe.mark(said(want[3])), "the digests are those of the answer that is kept")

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


class Rest(unittest.TestCase):
    def test_the_pilot_waits_for_both_projects_too_and_tells_its_readings(self) -> None:
        with tempfile.TemporaryDirectory() as box:
            took, asked, told = settle(pilot_observe.Pilot, [BUILDING, BUILDING, READY], Path(box))
        self.assertEqual((took, told[-1]), (3 + observe.QUIET, {"kind": "settled", "readings": 3 + observe.QUIET}))
        self.assertEqual(len(asked), 4 * (1 + observe.QUIET))

    def test_what_the_server_says_when_it_is_not_ready(self) -> None:
        for name, text, want in [
            ("the adopted copies of a details card", "**Origin:** core\n**Extension coverage incomplete:** search dependencies or readiness could not be determined.\n", True),
            ("a search that could not inspect every module", "**Total references found:** 24\n\n**Scan incomplete:** the BSL code scan for Catalog.X could not inspect every module", True),
            ("a search in a scope that is not ready", "**Scan incomplete:** search-scope project(s) still not ready: DemoExt (building). Wait for list_projects to report them 'ready' and retry.", True),
            ("markers of a project that builds", "> \u26a0\ufe0f Still building (markers may be incomplete): DemoExt. Retry once the build ends.", True),
            ("a refusal of a project that builds", "Project is building: the model or the reference index is still being computed. Please wait and retry.", True),
            ("a wait that ran out", "Poll list_projects until the project reads 'ready'. Please wait and retry.", True),
            ("advice to come back", "The count above may be low. Retry once list_projects reports every project ready.", True),
            ("the same advice in a sentence", "Nothing was changed; retry once list_projects reports it ready.", True),
            ("a model that is not ready", "This template's content could not be read right now (the project model is not ready); retry.", True),
            ("a guide that quotes the label", "If the build has not ended, a `**Scan incomplete:**` paragraph after the count explains the gap.", False),
            ("a search stopped by its limit", "**Search stopped early:** more than 3 reference(s) exist; the search stopped at limit=3", False),
            ("a list that is ready", "| Demo | ready | Yes |\n| DemoExt | ready | Yes |", False),
            ("a page that is not the last", "**Incomplete:** the time budget ran out. Retry once the file is readable.", False),
        ]:
            with self.subTest(name):
                self.assertEqual(bool(pilot_observe.UNREADY.search(json.dumps({"result": said(text)}, ensure_ascii=False))), want)


def got(text: object = None, structured: object = None, **more: object) -> types.SimpleNamespace:
    """An answer as harness.call gives it: `text` is a text, or a whole item of the content."""
    content = [] if text is None else [text if isinstance(text, dict) else {"type": "text", "text": text}]
    return types.SimpleNamespace(rpc_error=None, result={"content": content, **({} if structured is None else {"structuredContent": structured}), **more})


def page(text: str) -> dict:
    return {"type": "resource", "resource": {"uri": "embedded://page.md", "mimeType": "text/markdown", "text": text}}


class Kept(unittest.TestCase):
    def test_the_keys_of_a_generic_summary_are_told_in_one_order(self) -> None:
        checks = {"total": 50, "activeProfile": "Default", "checks": [1, 2]}
        for name, text, structured, want in [
            ("with the number of its first array", "OK - checks: 2 - keys: total, activeProfile, checks", checks, "OK - checks: 2 - keys: activeProfile, checks, total"),
            ("without an array", "OK - keys: b, a", {"a": 1, "b": 2}, "OK - keys: a, b"),
            ("in order already", "OK - keys: a, b", {"a": 1, "b": 2}, "OK - keys: a, b"),
            ("keys of another object", "OK - keys: b, a", {"a": 1, "c": 2}, "OK - keys: b, a"),
            ("a key missing from the list", "OK - keys: b, a", {"a": 1, "b": 2, "c": 3}, "OK - keys: b, a"),
            ("a summary that was cut", "OK - keys: b, a\u2026", {"a": 1, "b": 2}, "OK - keys: b, a\u2026"),
            ("a sentence that goes on", "OK - keys: b, a. Done", {"a": 1, "b": 2}, "OK - keys: b, a. Done"),
            ("a sentence that begins otherwise", "Said OK - keys: b, a", {"a": 1, "b": 2}, "Said OK - keys: b, a"),
            ("a second line", "OK - keys: b, a\n", {"a": 1, "b": 2}, "OK - keys: b, a\n"),
            ("a structure that is a list", "OK - keys: b, a", ["a", "b"], "OK - keys: b, a"),
        ]:
            with self.subTest(name):
                self.assertEqual(pilot_observe.remainder(got(text, structured).result, structured)["content"], [{"type": "text", "text": want}])
        self.assertEqual(pilot_observe.remainder(got("OK - keys: b, a").result, None)["content"], [{"type": "text", "text": "OK - keys: b, a"}], "no structure, no summary of it")
        one, other = (pilot_observe.facts(got(f"OK - checks: 2 - keys: {keys}", checks), True) for keys in ("total, activeProfile, checks", "activeProfile, total, checks"))
        self.assertEqual((one["rest"], one["text"]), (other["rest"], "OK - checks: 2 - keys: activeProfile, checks, total"))

    def test_a_digest_that_does_not_see_the_order(self) -> None:
        rows = {"problems": [{"line": 1, "at": ["x", "y"]}, {"line": 2, "at": ["y"]}], "found": 2}
        turned = {"found": 2, "problems": [{"at": ["y"], "line": 2}, {"line": 1, "at": ["x", "y"]}]}
        deep = {"groups": [{"name": "g", "rows": [{"n": 1}, {"n": 2}]}, {"name": "h", "rows": []}]}
        deeper = {"groups": [{"name": "h", "rows": []}, {"name": "g", "rows": [{"n": 2}, {"n": 1}]}]}
        # (what differs, one answer, the other, whether rest, rest_set, data and data_set are the same)
        for name, one, other, same in [
            ("nothing", got("a\nb", rows), got("a\nb", rows), (True, True, True, True)),
            ("the order of the lines of a text", got("| a |\n| b |\n| c |"), got("| c |\n| a |\n| b |"), (False, True, True, True)),
            ("the order of the lines of a page", got(page("# P\n| a |\n| b |")), got(page("# P\n| b |\n| a |")), (False, True, True, True)),
            ("a line twice", got("a\nb"), got("a\nb\nb"), (False, False, True, True)),
            ("another line", got("a\nb"), got("a\nc"), (False, False, True, True)),
            ("the address of a page", got(page("a")), got({"type": "resource", "resource": {"uri": "embedded://other.md", "mimeType": "text/markdown", "text": "a"}}), (False, False, True, True)),
            ("the failure flag", got("a\nb"), got("a\nb", isError=True), (False, False, True, True)),
            ("the order of the items of an array of objects", got(None, rows), got(None, turned), (True, True, False, True)),
            ("the same in an array inside an item", got(None, deep), got(None, deeper), (True, True, False, True)),
            ("the order of an array of values", got(None, {"path": ["a", "b"]}), got(None, {"path": ["b", "a"]}), (True, True, False, False)),
            ("a value of an item", got(None, rows), got(None, {"found": 2, "problems": [{"line": 1, "at": ["x", "y"]}, {"line": 3, "at": ["y"]}]}), (True, True, False, False)),
            ("the order of the lines of a report in the structure", got(None, {"report": "# P\n| a |\n| b |"}), got(None, {"report": "# P\n| b |\n| a |"}), (True, True, False, True)),
            ("a line of such a report", got(None, {"report": "# P\n| a |"}), got(None, {"report": "# P\n| b |"}), (True, True, False, False)),
        ]:
            with self.subTest(name):
                a, b = pilot_observe.facts(one), pilot_observe.facts(other)
                self.assertEqual(tuple(a.get(key) == b.get(key) for key in ("rest", "rest_set", "data", "data_set")), same)
        self.assertEqual(set(pilot_observe.facts(got("a"))) & {"rest_set", "data_set"}, {"rest_set"}, "no structure, no digest of it")
        failed = pilot_observe.facts(types.SimpleNamespace(rpc_error={"code": -1, "message": "x"}, result={}))
        self.assertEqual((failed["rest_set"] is not None, "data_set" in failed, pilot_observe.facts(None)), (True, False, {"data": None, "rest": None, "class": "outcome_only"}))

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
