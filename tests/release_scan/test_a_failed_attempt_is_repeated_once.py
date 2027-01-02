"""An attempt that fails is tried once more, and only a complete attempt counts: a failure followed by a complete
repeat is named and changes nothing; two failures leave the side without an observation."""

import dataclasses
import json
import unittest

from stand import LIMITS, Stand, answer, build, needs_launcher

SHORT = dataclasses.replace(LIMITS, call=1)  # how long a call that never answers is waited for
HANGS, DROPS, DIES = ({"calls": {"beta": {"does": does}}} for does in ("hang", "drop", "die"))
NO_START = {"start": "die"}
REFUSES = {**answer(text="No such module"), "result": {**answer(text="No such module")["result"], "isError": True}}
INVALID = {"error": {"code": -32602, "message": "Invalid params"}}


@needs_launcher
class AFailedAttemptIsRepeatedOnce(unittest.TestCase):
    def kept(self, stand: Stand, made: dict, limits: object = LIMITS) -> tuple:
        """(the scan of a push to master, the observation it kept or None)"""
        kept = stand.root / "kept.json"
        run = stand.scan(made, None, "--record", str(kept), "--head-name", "c0ffee", limits=limits)
        return run, json.loads(kept.read_text(encoding="utf-8")) if kept.exists() else None

    def test_a_failed_attempt_is_repeated_once(self):
        with self.subTest("a push to master: a call without an answer, then a complete attempt"), Stand() as stand:
            # In the complete attempt one probe is refused and one gets an error of the protocol: both are answers.
            run, kept = self.kept(stand, build(HANGS, calls={"alpha": REFUSES, "beta": INVALID}), SHORT)
            self.assertEqual((0, "recorded", ["not_assessed: retried head no-answer beta beta.named"]), (run.code, run.result, run.lines))
            self.assertEqual(2, len(run.journal("head", "start")))
            self.assertEqual((True, "c0ffee"), (kept["complete"], kept["revision"]))
            self.assertEqual({"alpha.count": "refusal", "beta.named": "protocol-error", "gamma.all": "answer"}, {name: made["outcome"] for name, made in kept["probes"].items()})
            self.assertEqual(2, run.document["scan"]["attempts"])
        with self.subTest("a job: EDT of the base does not start, the server of the build goes down; each once"), Stand() as stand:
            run = stand.scan(build(DIES), build(NO_START))
            self.assertEqual((0, "clean", ["not_assessed: retried base server-not-started $start $start", "not_assessed: retried head no-connection beta beta.named"]),
                             (run.code, run.result, run.lines))
            self.assertEqual((2, 2, 4), (len(run.journal("base", "start")), len(run.journal("head", "start")), run.document["scan"]["attempts"]))
        with self.subTest("a push to master: the repeat fails in the same way"), Stand() as stand:
            run, kept = self.kept(stand, build(DROPS, DROPS))
            self.assertEqual((3, "incomplete", ["not_checked: not-reached head no-connection beta 2 beta.named"]), (run.code, run.result, run.lines))
            self.assertEqual((2, None), (len(run.journal("head", "start")), kept), "no third attempt, and nothing is kept")
            self.assertEqual(3, run.coverage["not_compared"])
        with self.subTest("the build: the repeat fails in another way"), Stand() as stand:
            run = stand.scan(build(HANGS, {"calls": {"gamma": {"does": "die"}}}), build(), limits=SHORT)
            self.assertEqual((3, "incomplete", ["not_checked: not-reached head no-connection gamma 1 gamma.all"]), (run.code, run.result, run.lines))
            self.assertEqual((1, 2), (len(run.journal("base", "start")), len(run.journal("head", "start"))), "two failures that differ are nothing to look at the base again for")
            self.assertEqual(3, run.coverage["not_compared"])
        with self.subTest("the base fails twice: the build is not observed"), Stand() as stand:
            run = stand.scan(build(), build(NO_START, HANGS), limits=SHORT)
            self.assertEqual((3, "incomplete", ["not_checked: not-reached base no-answer beta 2 beta.named"]), (run.code, run.result, run.lines))
            self.assertEqual((2, 0), (len(run.journal("base", "start")), len(run.journal("head", "start"))))
        with self.subTest("an attempt in which no probe got an answer"), Stand() as stand:
            run, kept = self.kept(stand, build(calls={"alpha": REFUSES, "beta": INVALID, "gamma": {"does": "not-json"}}))
            self.assertEqual((3, "incomplete", ["not_checked: not-reached head fixture-not-loaded $start 3 $start"]), (run.code, run.result, run.lines))
            self.assertEqual((2, None), (len(run.journal("head", "start")), kept))
            self.assertEqual(["alpha", "beta", "gamma"], [name for name in run.called("head") if name in ("alpha", "beta", "gamma")][:3], "every probe was asked: an answer that is refused does not end an attempt")
        with self.subTest("the server goes down after the last probe"), Stand() as stand:
            run, kept = self.kept(stand, build({"calls": {"gamma": {**answer(text="all"), "then": "die"}}}))
            self.assertEqual((0, "recorded", ["not_assessed: retried head no-connection gamma gamma.all"]), (run.code, run.result, run.lines))
            self.assertEqual(["get_project_errors"], [fact["asked"] for fact in run.journal("head", "down")], "the probe was answered: the server was gone when it was asked whose it is")
            self.assertTrue(kept["complete"])
        with self.subTest("the start that warms EDT up fails"), Stand() as stand:
            run, kept = self.kept(stand, build(warmup=[13]))
            self.assertEqual((0, "recorded", ["not_assessed: retried head server-not-started $start $start"]), (run.code, run.result, run.lines))
            self.assertEqual((2, 1, 2), (len(run.journal("head", "initialize-only")), len(run.journal("head", "start")), run.document["scan"]["attempts"]))


if __name__ == "__main__":
    unittest.main()
