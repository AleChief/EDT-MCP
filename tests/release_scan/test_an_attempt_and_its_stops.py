"""What one attempt does, in what order, and what ends a scan at once: a stop of the scan itself is not a failure of a
build and is not tried again."""

import contextlib
import dataclasses
import io
import json
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import observe
import scan
from scanner import catalogue, collect, compare
from scanner.e2e import harness
from scanner.edt import NoServer
from stand import LIMITS, PROBES, Stand, answer, build, needs_launcher, tool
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
            args = scan.parsed(["--head", "head-p2", "--base", "base-p2", "--out", str(Path(folder) / "result.yaml"), "--cache", str(Path(folder) / "cache")])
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


class Worker:
    """The process that observes an attempt, in a test: it writes and ends when the test says, by the time of the test."""

    def __init__(self, clock: Clock, lines: Path, writes: tuple = (), ends: object = None, code: int = 0):
        self.clock, self.lines, self.writes, self.ends, self.code, self.returncode = clock, lines, sorted(writes), ends, code, None

    def wait(self, timeout: float) -> int:
        """As Popen.wait(): the time passes, no further than to the end of the process."""
        until = self.clock.now + timeout
        if self.ends is not None and self.ends <= until:
            until, self.returncode = max(self.clock.now, self.ends), self.code
        self.clock.now = until
        with open(self.lines, "a", encoding="utf-8") as out:
            while self.writes and self.writes[0] <= until:
                out.write(f"{self.writes.pop(0)}\n")
        if self.returncode is None:
            raise subprocess.TimeoutExpired("observe.py", timeout)
        return self.returncode


class Started:
    """An EDT of a test in the place of scanner.edt.Edt: whether it ends or answers, and when, is what the test says,
    by the time of the test."""

    made: list = []

    def __init__(self, clock: Clock, takes: object, code: object, home: Path, box: Path, java: object = None, only_initialize: bool = False, port: int = 0):
        self.clock, self.takes, self.code, self.box, self.files, self.port = clock, takes, code, box, box / "files", port
        self.only_initialize, self.waited, self.stopped, self.proc = only_initialize, None, False, self
        self.files.mkdir()
        Started.made.append(self)

    def passed(self, seconds: float) -> bool:
        """The time passes until this EDT does what it does, or for `seconds` when that comes first: whether it did."""
        self.waited = seconds
        done = self.takes is not None and self.takes <= seconds
        self.clock.now += self.takes if done else seconds
        return done

    def wait(self, seconds: float, pause: object = None) -> object:
        """Popen.wait() of the start that only resolves the bundles; Edt.wait() of the start of an attempt."""
        done = self.passed(seconds)
        if self.only_initialize and not done:
            raise subprocess.TimeoutExpired("1cedt", seconds)
        if not self.only_initialize and not (done and self.code == 0):
            raise NoServer
        return self.code

    def stop(self) -> None:
        self.stopped = True


class TheWatchOverAnAttempt(unittest.TestCase):
    """What ends an attempt from outside, by a clock of the test: nothing waits and nothing is started."""

    def test_the_process_that_observes_is_waited_for_no_longer_than_it_may_be_silent_or_the_budget_lasts(self):
        limits = dataclasses.replace(LIMITS, stall=10, pause=1)  # a look every half a second
        often = tuple(range(2, 60, 2))
        # (what the process does: when it writes, when it ends and with what code; when the budget ends; the word, and when it is said)
        for name, writes, ends, code, budget, expected in (
                ("it ends by itself", (1, 2), 3, 0, 100, ("", 3)),
                ("it ends by itself with an error of its own", (1, 2), 3, 1, 100, ("scanner-failed", 3)),
                ("it writes nothing for longer than it may", (), None, 0, 100, ("no-answer", 11)),
                ("it writes, and then nothing for longer than it may", (4,), None, 0, 100, ("no-answer", 14.5)),
                ("it writes again before that", (4, 14), None, 0, 100, ("no-answer", 24.5)),
                ("it keeps writing, and the budget ends", often, None, 0, 20, ("time-budget", 20.5)),
                ("it is silent, and the budget ends first", (), None, 0, 5, ("time-budget", 5.5)),
                ("it is silent for too long as the budget ends: the budget is named", (), None, 0, 10.5, ("time-budget", 11)),
                ("it ends by itself as the budget ends", often, 20, 0, 20, ("", 20)),
                ("it ends after the budget does", often, 30, 0, 20, ("time-budget", 20.5))):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                clock, lines = Clock(), Path(folder) / "observed.jsonl"
                lines.touch()
                word = collect.watch(Worker(clock, lines, writes, ends, code), lines, budget, limits, clock)
                self.assertEqual(expected, (word, clock.now))

    def started(self, step: object, left: float, takes: object, code: object = 0) -> tuple:
        """(how the step ended, the EDT it started, the time it took) for a start that `takes` so long to end with
        `code` or to answer (code 0), or never does."""
        clock, planned = Clock(), catalogue.check({"probes": PROBES})
        Started.made = []

        def observed(edt: Started, probes: Path, planned: list, limits: object, end: float, anchor: object, given: object) -> collect.Attempt:
            self.assertIs(clock, given, "the watch over the attempt reads the same clock")
            return collect.Attempt("complete", f"the budget ends at {end:g}")

        with Stand() as stand, unittest.mock.patch.object(collect, "Edt", lambda *given, **more: Started(clock, takes, code, *given, **more)), \
                unittest.mock.patch.object(collect, "observed", observed), unittest.mock.patch.object(collect, "listening", lambda port: False):
            more = (stand.place,) if step is collect.warm_up else (None, None, stand.place, clock)
            ended = step(stand.root, None, *(() if step is collect.warm_up else (stand.root / "probes.json",)), planned, dataclasses.replace(LIMITS, start=30), left, *more)
            edt, = Started.made
            self.assertEqual((True, False, stand.place.port), (edt.stopped, stand.box.exists(), edt.port), "EDT is stopped and the folder of the attempt is left")
            self.assertEqual(step is collect.warm_up, edt.only_initialize)
        return ended, edt.waited, clock.now

    def test_the_start_that_warms_edt_up(self):
        failed = collect.Attempt("failed", "server-not-started", unanswered=3)
        # (what EDT does, what is left of the budget, how long EDT takes, its exit code): how the step ends, how long EDT was waited for
        for name, left, takes, code, expected in (
                ("it resolves its bundles and ends", 100, 12, 0, (None, 30)),
                ("it ends with an error", 100, 12, 13, (failed, 30)),
                ("it does not end within the limit of a start", 100, None, 0, (failed, 30)),
                ("it ends in what is left of the budget", 20, 12, 0, (None, 20)),
                ("what is left of the budget ends first", 20, None, 0, (collect.Attempt("stopped", "time-budget"), 20)),
                ("it would have ended within the limit, after the budget", 20, 25, 0, (collect.Attempt("stopped", "time-budget"), 20)),
                ("nothing is left of the budget", -5, 12, 0, (collect.Attempt("stopped", "time-budget"), 0))):
            with self.subTest(name):
                self.assertEqual(expected, self.started(collect.warm_up, left, takes, code)[:2])

    def test_the_start_of_an_attempt(self):
        failed = collect.Attempt("failed", "server-not-started", unanswered=3)
        # (what EDT does, what is left of the budget, how long EDT takes, its exit code; 0 for a server that answers):
        # how the attempt ends, how long the server was waited for, how long it took
        for name, left, takes, code, expected in (
                ("the server answers: the attempt goes on to the end of the budget", 100, 12, 0, (collect.Attempt("complete", "the budget ends at 100"), 30, 12)),
                ("the server does not answer within the limit of a start", 100, None, 0, (failed, 30, 30)),
                ("EDT ends before its server answers", 100, 2, 13, (failed, 30, 2)),
                ("EDT ends before its server answers, and the budget is short", 20, 2, 13, (failed, 20, 2)),
                ("the server answers in what is left of the budget", 20, 12, 0, (collect.Attempt("complete", "the budget ends at 20"), 20, 12)),
                ("what is left of the budget ends first", 20, None, 0, (collect.Attempt("stopped", "time-budget"), 20, 20)),
                ("nothing is left of the budget", -5, 12, 0, (collect.Attempt("stopped", "time-budget"), 0, 0))):
            with self.subTest(name):
                self.assertEqual(expected, self.started(collect.attempt, left, takes, code))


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
