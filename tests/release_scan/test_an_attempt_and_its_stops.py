"""What one attempt does, in what order, and what ends a scan at once: a stop of the scan itself is not a failure of a
build and is not tried again."""

import dataclasses
import unittest
import unittest.mock
from pathlib import Path

import observe
import scan
from scanner import compare
from scanner.e2e import harness
from stand import LIMITS, Stand, answer, build, needs_launcher, tool

SERVICE = {"get_project_errors", "import_configuration_from_xml", "list_projects", "get_problem_summary"}
PROBED = ["alpha", "beta", "gamma"]
EARLY = "**Scan incomplete:** the workspace build has not finished"
ALPHA = "alpha alpha.count"
OTHER = build(calls={"alpha": answer({"n": 2})})  # a build that answers one probe otherwise
# (what stops the scan, the build, the limits, the row, the exit code, the tools called before it stopped)
STOPS = [
    ("the server that answers is not the one the scan started", build(own="silent"), dataclasses.replace(LIMITS, own=0.2), "not-our-server", 3, ["get_project_errors"]),
    ("a call of the scan itself is to a tool the build does not call a read", build(tools=[tool("alpha"), tool("beta"), tool("gamma"), tool("get_project_errors", reads=False)]),
     LIMITS, "call-not-read-only", 3, []),
    ("an answer the scan cannot check against its schema", build(tools=[tool("alpha", outputSchema={"type": "object", "minProperties": 1}), tool("beta"), tool("gamma")]),
     LIMITS, "scanner-failed", 4, None),
]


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
                run = stand.scan(made, None, "--record", str(stand.root / "kept.json"), limits=limits)
                self.assertEqual((exit_code, "incomplete", [f"not_checked: {code}"]), (run.code, run.result, run.lines))
                self.assertEqual(1, len(run.journal("head", "start")), "a stop is not tried again")
                self.assertFalse((stand.root / "kept.json").exists())
                self.assertEqual(3, run.coverage["not_compared"])
                if called is not None:
                    self.assertEqual(called, run.called("head"))
        with self.subTest("the fixture does not get ready: no probe is asked"), Stand() as stand:
            run = stand.scan(build(ready=False), None, "--record", str(stand.root / "kept.json"), limits=dataclasses.replace(LIMITS, ready=0.2))
            self.assertEqual((3, ["not_checked: not-reached head fixture-not-loaded $start 3 $start"]), (run.code, run.lines))
            self.assertEqual(2, len(run.journal("head", "start")), "that is a failure of the build: it is tried once more")
            self.assertFalse(set(PROBED) & set(run.called("head")))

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

    def test_the_words_of_a_server_that_is_not_ready_are_in_its_sources(self):
        for said, source in observe.UNREADY:
            with self.subTest(said):
                self.assertIn(said, (Path(harness.SERVER_SOURCES) / source).read_text(encoding="utf-8"))
        result = harness.Result({"result": answer(text="x")["result"]})
        self.assertFalse(observe.early(result))
        self.assertFalse(observe.early(None))
        for said, _ in observe.UNREADY:
            with self.subTest(said):
                self.assertTrue(observe.early(harness.Result({"result": answer(text=f"Note. {said} more")["result"]})))
                self.assertTrue(observe.early(harness.Result({"result": answer({"note": said})["result"]})))
        quoted = "A section that begins with `**Scan incomplete:**` says the scan was cut short."
        self.assertFalse(observe.early(harness.Result({"result": answer(text=quoted)["result"]})), "a guide that quotes the label is not the server saying so")


if __name__ == "__main__":
    unittest.main()
