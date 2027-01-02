"""What one attempt does, in what order, and what ends a scan at once: a stop of the scan itself is not a failure of a
build and is not tried again."""

import contextlib
import dataclasses
import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import observe
import scan
from scanner import catalogue, collect, compare
from scanner.e2e import harness
from stand import LIMITS, Stand, answer, build, needs_launcher, tool
from test_the_gate import Gate

SERVICE = {"get_project_errors", "import_configuration_from_xml", "list_projects", "get_problem_summary"}
PROBED = ["alpha", "beta", "gamma"]
EARLY = "**Scan incomplete:** the workspace build that indexes changed BSL modules has not finished, so references to Catalog.Goods may be missing."
# What a server that is ready says in the words the list of observe.UNREADY once had.
CALM = (
    "Workmate services are not ready on this host",
    "The switch was refused as 'Project is building'. Retry when the build ends.",
    "**Scan incomplete:** EDT does not check this project, so BSL references to Catalog.Goods may be missing.",
    "A section that begins with `**Scan incomplete:**` says the scan was cut short.",
    "Please wait for the export, then retry the read.",
    "Nothing of the answer is not ready-made.",
)
PROJECTS = {"structuredContent": {"projects": [{"name": name, "state": "ready"} for name in observe.FIXTURE]}, "content": [{"type": "text", "text": "2 projects"}], "isError": False}
ALPHA = "alpha alpha.count"
OTHER = build(calls={"alpha": answer({"n": 2})})  # a build that answers one probe otherwise
# (what stops the scan, the build, the limits, the row, the exit code, the tools called before it stopped)
STOPS = [
    ("the server that answers is not the one the scan started", build(own="silent"), dataclasses.replace(LIMITS, own=0.2), "not-our-server", 3, ["get_project_errors"]),
    ("a call of the scan itself is to a tool the build does not call a read", build(tools=[tool("alpha"), tool("beta"), tool("gamma"), tool("get_project_errors", reads=False)]),
     LIMITS, "call-not-read-only", 3, []),
]
# A build with a schema of an answer that the harness has no check for: what alpha answers cannot be judged.
ODD = build(tools=[tool("alpha", outputSchema={"type": "object", "minProperties": 1}), tool("beta"), tool("gamma")])
UNCHECKED = "not_checked: schema-not-supported %s alpha alpha.count"


@needs_launcher
class AnAttemptAndItsStops(unittest.TestCase):
    def test_an_attempt_and_its_stops(self):
        with self.subTest("an attempt"), Stand() as stand:
            run = stand.scan(build(pages=3), build())
            self.assertEqual((0, "clean", []), (run.code, run.result, run.lines))
            for side in ("base", "head"):
                called = run.called(side)
                first = called.index("alpha")
                self.assertEqual(PROBED + ["get_project_errors"], called[first:], "every probe once, in the order of the catalogue, then the server is asked whose it is")
                self.assertEqual("get_project_errors", called[0], "whose server it is comes before anything is imported")
                self.assertLessEqual(set(called[:first]), SERVICE)
                self.assertEqual(2, called.count("import_configuration_from_xml"))
                settled = [fact["arguments"].get("projectName") for fact in run.journal(side, "call")[:first] if fact["tool"] == "get_problem_summary"]
                self.assertGreaterEqual(settled.count("Demo"), observe.QUIET)
                self.assertEqual(settled.count("Demo"), settled.count("DemoExt"), "both projects are read until they are quiet")
                self.assertEqual([1], [fact["id"] for fact in run.journal(side, "initialize")], "a process of its own: its first request")
                start, = run.journal(side, "start")
                self.assertEqual((False, False), (start["consent"], start["token"]), "EDT gets no consent to destroy and no token")
            self.assertEqual(2, run.document["scan"]["attempts"])
        for name, made, limits, code, exit_code, called in STOPS:
            with self.subTest(name), Stand() as stand:
                run = stand.scan(made, None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=limits)
                self.assertEqual((exit_code, "incomplete", [f"not_checked: {code}"]), (run.code, run.result, run.lines))
                self.assertEqual(1, len(run.journal("head", "start")), "a stop is not tried again")
                self.assertFalse((stand.root / "kept.json").exists())
                self.assertEqual(3, run.coverage["not_compared"])
                if called is not None:
                    self.assertEqual(called, run.called("head"))
        with self.subTest("the fixture does not get ready: no probe is asked"), Stand() as stand:
            run = stand.scan(build(ready=False), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=dataclasses.replace(LIMITS, ready=0.2))
            self.assertEqual((3, ["not_checked: not-reached head fixture-not-loaded $start 3 $start"]), (run.code, run.lines))
            self.assertEqual(2, len(run.journal("head", "start")), "that is a failure of the build: it is tried once more")
            self.assertFalse(set(PROBED) & set(run.called("head")))

    def test_an_answer_the_scan_cannot_check_against_its_schema(self):
        for name, head, base, result, expected in (
                ("in the build", ODD, build(), "incomplete", ["not_assessed: added alpha contract", UNCHECKED % "head"]),
                ("in the base", build(), ODD, "problems", ["contract_changes: alpha changed", UNCHECKED % "base"]),  # the schema is gone from the contract
                ("in both", ODD, ODD, "incomplete", [UNCHECKED % "base"])):
            with self.subTest(name), Stand() as stand:
                run = stand.scan(head, base)
                self.assertEqual((scan.EXIT[result], result, expected), (run.code, run.result, run.lines))
                self.assertEqual({"probes": 3, "data": 0, "outcome_only": 2, "unobserved": 0, "not_offered": 0, "not_compared": 1}, run.coverage)
                for side in ("base", "head"):
                    self.assertEqual((1, PROBED), (len(run.journal(side, "start")), [tool for tool in run.called(side) if tool in PROBED]),
                                     "the attempt goes on to its end and is not tried again")
        with self.subTest("a push to master"), Stand() as stand:
            run = stand.scan(ODD, None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee")
            self.assertEqual((0, "recorded", []), (run.code, run.result, run.lines))
            self.assertEqual(["alpha.count"], json.loads((stand.root / "kept.json").read_text(encoding="utf-8"))["unchecked"])

    def test_a_difference_the_comparison_cannot_name(self):
        with Stand() as stand, unittest.mock.patch.object(scan.compare, "probe", side_effect=compare.Unclassified("no rule")):
            run = stand.scan(OTHER, build())
            self.assertEqual((4, "incomplete", ["not_checked: scanner-failed"]), (run.code, run.result, run.lines), "two builds that differ without a row are not called the same")
            self.assertEqual(3, run.coverage["not_compared"])
            self.assertIn("Unclassified at ", run.said)
            self.assertNotIn("no rule", run.said)

    def test_the_budget(self):
        with self.subTest("no time for the build after the base"), Stand() as stand:
            run = stand.scan(OTHER, build(), "--budget", "2400", clock=stand.clock(1000))
            self.assertEqual((3, "incomplete", ["not_checked: time-budget"]), (run.code, run.result, run.lines))
            self.assertEqual((1, 0), (len(run.journal("base", "start")), len(run.journal("head", "start"))), "an attempt there is no time for is not begun")
            self.assertEqual(3, run.coverage["not_compared"])
        with self.subTest("no time to look again"), Stand() as stand:
            run = stand.scan(OTHER, build(), "--budget", "3400", clock=stand.clock(1000))
            self.assertEqual((3, "incomplete", [f"not_checked: not-confirmed base time-budget {ALPHA}", "not_checked: time-budget"]), (run.code, run.result, run.lines))
            self.assertEqual((1, 1), (len(run.journal("base", "start")), len(run.journal("head", "start"))))
            self.assertEqual({"probes": 3, "data": 1, "outcome_only": 2, "unobserved": 0, "not_offered": 0, "not_compared": 0}, run.coverage, "what was compared stays compared")

    def test_an_answer_the_server_gives_before_it_is_ready_is_no_observation(self):
        with Stand() as stand:
            early = build(calls={"beta": {"first": answer(text=EARLY), **answer(text="a name")}, "gamma": answer(text=EARLY)})
            run = stand.scan(early, build())
            self.assertEqual((3, "incomplete", ["not_checked: server-not-ready head gamma gamma.all"]), (run.code, run.result, run.lines))
            called = run.called("head")
            self.assertEqual((1, 2, 2), tuple(called.count(name) for name in PROBED), "such a probe is asked once more, and only once")
            again = called.index("beta") + 1
            self.assertEqual(["list_projects", "beta"], called[again:again + 2], "after the projects were read ready")
            self.assertEqual({"probes": 3, "data": 1, "outcome_only": 1, "unobserved": 0, "not_offered": 0, "not_compared": 1}, run.coverage)



class Clock:
    """The time of a test: it passes when the test says so."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class WhatIsLeftOfTheBudget(unittest.TestCase):
    """An attempt of a scan whose three steps take the time the test gives them: the installation of the plugin, the
    start that warms EDT up, and the attempt itself."""

    def attempt(self, budget: float, install: float, warm: float, longest: float = 0, times: int = 1) -> tuple:
        """(the attempts as they ended or the code that stopped the scan, what each step was told is left, the scan)"""
        clock, given = Clock(), []

        def installed(home: Path, site: Path, dest: Path, *more: object) -> Path:
            clock.now += install
            return dest

        def warmed(home: Path, java: object, planned: list, limits: object, left: float, place: object) -> None:
            given.append(("warm-up", left))
            clock.now += warm

        def attempted(home: Path, java: object, probes: Path, planned: list, limits: object, left: float, *more: object) -> collect.Attempt:
            given.append(("attempt", left))
            clock.now += 100
            return collect.Attempt("complete", observation={})

        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                unittest.mock.patch.object(scan.release, "plugin", return_value=(Path(folder), "")), unittest.mock.patch.object(scan.release, "with_plugin", installed), \
                unittest.mock.patch.object(scan.collect, "warm_up", warmed), unittest.mock.patch.object(scan.collect, "attempt", attempted):
            args = scan.parsed(["--head", "head-p2", "--base", "base-p2", "--out", str(Path(folder) / "result.json"), "--cache", str(Path(folder) / "cache")])
            made = scan.Scan(args, dataclasses.replace(LIMITS, budget=budget), clock)
            made.edt, made.longest = Path(folder), longest
            try:
                ended = [made.attempt(made.sides["head"], None).status for _ in range(times)]
            except scan.Stopped as stopped:
                ended = str(stopped)
        return ended, given, made

    def test_what_is_left_is_counted_again_after_the_plugin_is_installed_and_edt_is_warm(self):
        ended, given, made = self.attempt(budget=1200, install=300, warm=200, times=2)
        self.assertEqual(["complete", "complete"], ended)
        self.assertEqual([("warm-up", 900), ("attempt", 700), ("attempt", 600)], given, "each step is told what is left when it begins")
        self.assertEqual((300, 2), (made.longest, made.attempts), "the start that warms EDT up is of the first attempt; the installation is of none")

    def test_an_attempt_is_not_begun_with_what_the_steps_before_it_left(self):
        for name, install, warm, steps in (
                ("the installation took what was left", 900, 0, []),
                ("the start that warms EDT up took what was left", 0, 900, ["warm-up"]),
                ("both left enough", 400, 400, ["warm-up", "attempt"])):
            with self.subTest(name):
                ended, given, _ = self.attempt(budget=1000, install=install, warm=warm, longest=100)
                self.assertEqual((["complete"] if "attempt" in steps else "time-budget", steps), (ended, [step for step, _ in given]))
        self.assertEqual(("time-budget", []), self.attempt(budget=0, install=0, warm=0)[:2])


def told(structured: object = None, text: str = "ok") -> object:
    """An answer as the harness gives it to the observer."""
    return harness.Result({"result": answer(structured, text)["result"]})


class AServerThatIsNotReady(unittest.TestCase):
    def test_the_words_of_a_server_that_is_not_ready_are_in_its_sources(self):
        self.assertGreater(len(observe.UNREADY), 8)
        for said, source in observe.UNREADY:
            with self.subTest(said):
                self.assertIn('"' + said, (Path(harness.SERVER_SOURCES) / source).read_text(encoding="utf-8"), "the words a string of that source begins with")
                self.assertGreaterEqual(len(said.split()), 3, "a phrase: a word or two of it a ready server says as well")
                self.assertTrue(observe.early("alpha", told(text=f"Note. {said}more")))
                self.assertTrue(observe.early("alpha", told({"rows": [{"note": f"{said}more"}]})))
                self.assertFalse(observe.early(observe.GUIDE, told(text=f"Note. {said}more")), "a guide quotes the server: that is not the server saying so")
        self.assertFalse(observe.early("alpha", told(text="x")))
        self.assertFalse(observe.early("alpha", None))
        for said in CALM:
            with self.subTest(said):
                self.assertFalse(observe.early("alpha", told(text=said)))
                self.assertFalse(observe.early("alpha", told({"note": said})))
        self.assertFalse(observe.early("alpha", told({observe.UNREADY[0][0]: 1})), "a key is not what the server says")

    def test_an_answer_that_cannot_be_checked_against_its_schema_ends_no_attempt(self):
        tools = [tool("alpha", outputSchema={"type": "object", "minProperties": 1}), tool("beta")]
        with Gate(tools=tools) as gate, unittest.mock.patch.object(observe, "harness", gate.harness):
            gate.server.says = {"alpha": answer({"n": 1})["result"]}
            for name in ("alpha", "beta", "alpha"):
                gate.observer.observe(catalogue.check({"probes": [{"id": name, "tool": name, "args": {}}]})[0])
            facts = [fact for fact in gate.told() if fact["kind"] == "probe"]
            self.assertEqual(["alpha", "beta", "alpha"], [fact["id"] for fact in facts])
            self.assertEqual([True, False, True], [fact.get("unchecked", False) for fact in facts])
            self.assertEqual([False, True, False], ["record" in fact for fact in facts])
            self.assertEqual(["alpha", "beta", "alpha"], [name for method, name in gate.server.got if method == "tools/call"], "every probe was asked")

    def test_a_probe_is_asked_once_more_and_a_guide_is_not(self):
        tools = [tool("alpha"), tool(observe.GUIDE), tool("list_projects")]
        with Gate(tools=tools) as gate, unittest.mock.patch.object(observe, "harness", gate.harness):
            gate.observer.limits = dataclasses.replace(gate.observer.limits, ready=0, pause=0)
            gate.server.says = {"list_projects": PROJECTS, "alpha": answer(text=EARLY)["result"], observe.GUIDE: answer(text=EARLY)["result"]}
            for name, asked in (("alpha", 2), (observe.GUIDE, 1)):
                with self.subTest(name):
                    gate.server.got.clear()
                    gate.observer.observe(catalogue.check({"probes": [{"id": name, "tool": name, "args": {}}]})[0])
                    fact = gate.told()[-1]
                    self.assertEqual([("tools/call", name), ("tools/call", "list_projects"), ("tools/call", name)] if asked == 2 else [("tools/call", name)],
                                     [got for got in gate.server.got if got[0] == "tools/call"])
                    self.assertEqual(("probe", name, asked == 2), (fact["kind"], fact["id"], fact.get("unready", False)))
                    self.assertEqual(asked == 1, fact.get("record", {}).get("outcome") == "answer")


if __name__ == "__main__":
    unittest.main()
