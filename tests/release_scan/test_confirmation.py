"""A difference is reported when a second observation of the base and of the build shows the very same one: base,
build, base, build. The table is run on observations made by the code of the scan from envelopes; two rows run through
scan.main()."""

import itertools
import unittest

import scan
from scanner import catalogue, collect, contract, record
from scanner.canon import digest
from stand import PROBES, Stand, answer, build, lines, needs_launcher, tool
from tables import answer as result
from tables import observed, refusal, said, text

PLANNED = catalogue.check({"probes": PROBES})
ALPHA, BETA, GAMMA = PLANNED
CHANGED = "broken: value-changed alpha 1 alpha.count /n"
NONE = scan.Seen(reason="no-answer")


def tools(*entries: dict) -> dict:
    return {entry["name"]: contract.sealed(entry) for entry in entries or (tool("alpha"), tool("beta"), tool("gamma"))}


def seen(alpha: object = 1, beta: object = "a name", gamma: object = "all", listed: object = None, wrote: bool = False, logged: tuple = ()) -> dict:
    """The observation of a complete attempt: a number for alpha and a text for beta and for gamma, or the result of
    each as the server sent it; None for a probe the build was not asked."""
    sent = ((ALPHA, result({"n": alpha}) if isinstance(alpha, int) else alpha), (BETA, said(text(beta)) if isinstance(beta, str) else beta),
            (GAMMA, said(text(gamma)) if isinstance(gamma, str) else gamma))
    probes = {probe.id: record.probe(probe, record.NOT_OFFERED) if made is None else observed(made, probe) for probe, made in sent}
    return collect.observation(listed or tools(), probes, [], record.files("a" * 16, "b" * 16 if wrote else "a" * 16), record.log(list(logged)))


def without(made: dict, place: str, why: str = "unready") -> dict:
    """An observation that has no record of a probe: the server was not ready for it, or its answer could not be checked."""
    return {**made, "probes": {name: kept for name, kept in made["probes"].items() if name != place}, why: [place]}


def second(made: object) -> scan.Seen:
    return NONE if made is None else scan.Seen(made)


def told(base: dict, head: dict, again: scan.Seen, repeat: scan.Seen) -> list:
    rows, _ = scan.differences(base, head, PLANNED)
    return lines(scan.confirmed(rows, base, head, again, repeat))


def failed(word: str, probe: object = None) -> collect.Attempt:
    return collect.Attempt("failed", word, *((probe.id, probe.tool) if probe else ()))


def after(base: dict, failures: tuple, again: object) -> list:
    """The rows for a build that has no complete attempt, by its two failures and a second observation of the base."""
    if scan.repeated(base, failures) is None:
        return []
    name, row = scan.failing(base, failures, second(again))
    return lines({**dict.fromkeys(scan.LISTS, []), name: [row]})


BASE, HEAD = seen(1), seen(2)
# (the base observed again, the build observed again): what becomes of the difference of alpha
AGAIN = {
    ("same", "same"): [CHANGED],
    ("same", "other"): ["not_checked: not-repeated alpha alpha.count"],
    ("same", "none"): ["not_checked: not-confirmed head no-answer alpha alpha.count"],
    ("other", "same"): ["not_checked: unstable-on-base alpha alpha.count"],
    ("other", "other"): ["not_checked: unstable-on-base alpha alpha.count"],
    ("other", "none"): ["not_checked: not-confirmed head no-answer alpha alpha.count"],
    ("none", "same"): ["not_checked: not-confirmed base no-answer alpha alpha.count"],
    ("none", "other"): ["not_checked: not-confirmed base no-answer alpha alpha.count"],
    ("none", "none"): ["not_checked: not-confirmed base no-answer alpha alpha.count"],
}
SECOND = {"base": {"same": seen(1), "other": seen(7), "none": None}, "head": {"same": seen(2), "other": seen(5), "none": None}}
TWICE = (failed("no-answer", BETA), failed("no-answer", BETA))
# (what the build did twice, the base, the base observed again, the rows)
FAILURES = [
    ("the base answers there both times", TWICE, seen(), seen(), ["broken: outcome-changed answer no-answer beta beta.named"]),
    ("the base answers there with other data", TWICE, seen(), seen(beta="another name"), ["broken: outcome-changed answer no-answer beta beta.named"]),
    ("the base ends there otherwise the second time", TWICE, seen(), seen(beta=refusal("No")), ["not_checked: unstable-on-base beta beta.named"]),
    ("the base has no second observation", TWICE, seen(), None, ["not_checked: not-confirmed base no-answer beta beta.named"]),
    ("the server of the base was not ready there the second time", TWICE, seen(), without(seen(), "beta.named"),
     ["not_checked: not-confirmed base server-not-ready beta beta.named"]),
    ("the answer of the base could not be checked there the second time", TWICE, seen(), without(seen(), "beta.named", "unchecked"),
     ["not_checked: not-confirmed base schema-not-supported beta beta.named"]),
    ("the server of the base was not ready there the first time", TWICE, without(seen(), "beta.named"), seen(), []),
    ("the base was refused there both times", TWICE, seen(beta=refusal("No")), seen(beta=refusal("No")), ["broken: outcome-changed refusal no-answer beta beta.named"]),
    ("the base was not asked there", TWICE, seen(beta=None), seen(beta=None), []),
    ("the build did not start twice", (failed("server-not-started"),) * 2, seen(), seen(), ["broken: outcome-changed started server-not-started $start $start"]),
    ("two failures with other words", (failed("no-answer", BETA), failed("no-connection", BETA)), seen(), seen(), []),
    ("two failures in other places", (failed("no-answer", BETA), failed("no-answer", GAMMA)), seen(), seen(), []),
]
# (what the base logged, the build, the base observed again, the build observed again; None for no observation):
# what becomes of each error the build logged and the base did not
LOGGED = [
    ("both errors come again", (), ("X", "Y"), (), ("X", "Y"), ["broken: error-logged X", "broken: error-logged Y"]),
    ("one error of two comes again", (), ("X", "Y"), (), ("X",), ["broken: error-logged X", "not_checked: not-repeated Y"]),
    ("neither comes again", (), ("X", "Y"), (), (), ["not_checked: not-repeated X", "not_checked: not-repeated Y"]),
    ("the base logs one of the two the second time", (), ("X", "Y"), ("Y",), ("X", "Y"), ["broken: error-logged X", "not_checked: unstable-on-base Y"]),
    ("the base logs one and the build the other", (), ("X", "Y"), ("Y",), ("Y",), ["not_checked: not-repeated X", "not_checked: unstable-on-base Y"]),
    ("the base logs another error the second time", (), ("X",), ("Z",), ("X",), ["broken: error-logged X"]),
    ("the build logs another error the second time", (), ("X",), (), ("X", "Z"), ["broken: error-logged X"]),
    ("an error of the base is gone from it the second time", ("W",), ("W", "X"), (), ("X",), ["broken: error-logged X"]),
    ("the base has no second observation", (), ("X", "Y"), None, ("X", "Y"),
     ["not_checked: not-confirmed base no-answer X", "not_checked: not-confirmed base no-answer Y"]),
    ("the build has no second observation", (), ("X", "Y"), (), None,
     ["not_checked: not-confirmed head no-answer X", "not_checked: not-confirmed head no-answer Y"]),
]


class Confirmation(unittest.TestCase):
    def test_confirmation(self):
        reached = set()
        for base, head in itertools.product(SECOND["base"], SECOND["head"]):  # every second observation of one side with every one of the other
            with self.subTest(f"the base again: {base}; the build again: {head}"):
                got = told(BASE, HEAD, second(SECOND["base"][base]), second(SECOND["head"][head]))
                self.assertEqual(AGAIN[base, head], got)
                reached.update(row.split()[1] for row in got)
        self.assertEqual({"value-changed", "not-repeated", "unstable-on-base", "not-confirmed"}, reached, "the code reaches each of the four lines of its table")
        for name, failures, base, again, expected in FAILURES:
            with self.subTest(name):
                self.assertEqual(expected, after(base, failures, again))

    def test_every_error_the_build_logs_is_confirmed_by_itself(self):
        spelled = {digest(name): name for name in "WXYZ"}
        for name, first, build, again, repeat, expected in LOGGED:
            with self.subTest(name):
                base, head = seen(logged=first), seen(logged=build)
                rows, _ = scan.differences(base, head, PLANNED)
                self.assertEqual(["$log"], scan.candidates(rows))
                kept = scan.confirmed(rows, base, head, *(second(None if logged is None else seen(logged=logged)) for logged in (again, repeat)))
                told = [(name, row) for name in scan.LISTS for row in kept[name]]
                self.assertEqual(expected, sorted(" ".join([f"{name}:", row["code"], *(row[key] for key in ("side", "reason") if key in row), spelled[row["signature"]]])
                                                  for name, row in told))
                self.assertEqual({("$log", "$log")}, {(row["tool"], row["id"]) for _, row in told})

    def test_a_second_observation_in_which_the_server_was_not_ready(self):
        early = without(seen(1), "alpha.count")
        self.assertEqual(["not_checked: not-confirmed base server-not-ready alpha alpha.count"], told(BASE, HEAD, scan.Seen(early), scan.Seen(seen(2))))
        self.assertEqual(["not_checked: not-confirmed head server-not-ready alpha alpha.count"], told(BASE, HEAD, scan.Seen(seen(1)), scan.Seen(early)))
        rows, coverage = scan.differences(early, HEAD, PLANNED)
        self.assertEqual((["not_checked: server-not-ready base alpha alpha.count"], 1, 0), (lines(rows), coverage["not_compared"], coverage["data"]))
        self.assertEqual([], scan.candidates(rows))

    def test_an_observation_with_an_answer_that_could_not_be_checked(self):
        odd = without(seen(1), "alpha.count", "unchecked")
        for side, base, head in (("base", odd, HEAD), ("head", BASE, odd), ("base", odd, odd)):
            with self.subTest(side):
                rows, coverage = scan.differences(base, head, PLANNED)
                self.assertEqual(([f"not_checked: schema-not-supported {side} alpha alpha.count"], 1, 0), (lines(rows), coverage["not_compared"], coverage["data"]))
                self.assertEqual([], scan.candidates(rows))
        self.assertEqual(["not_checked: not-confirmed base schema-not-supported alpha alpha.count"], told(BASE, HEAD, scan.Seen(odd), scan.Seen(seen(2))))
        self.assertEqual(["not_checked: not-confirmed head schema-not-supported alpha alpha.count"], told(BASE, HEAD, scan.Seen(seen(1)), scan.Seen(odd)))

    def test_the_build_is_not_looked_at_again_when_the_base_alone_says_it(self):
        # (the base, the build, the base observed again, whether that settles every candidate, the rows without a second look at the build)
        for name, base, head, again, settled, expected in (
                ("the base differs from itself", BASE, HEAD, seen(7), True, ["not_checked: unstable-on-base alpha alpha.count"]),
                ("the base is the same as itself", BASE, HEAD, seen(1), False, None),
                ("the server of the base was not ready the second time", BASE, HEAD, without(seen(1), "alpha.count"), True,
                 ["not_checked: not-confirmed base server-not-ready alpha alpha.count"]),
                ("the base differs from itself in one place of two", BASE, seen(2, wrote=True), seen(7), False, None),
                ("the base differs from itself in both places", BASE, seen(2, wrote=True), seen(7, wrote=True), True,
                 ["not_checked: unstable-on-base $files $files", "not_checked: unstable-on-base alpha alpha.count"]),
                ("the base logs one of the two errors of the build", seen(), seen(logged=("X", "Y")), seen(logged=("X",)), False, None),
                ("the base logs both errors of the build", seen(), seen(logged=("X", "Y")), seen(logged=("Y", "X")), True,
                 ["not_checked: unstable-on-base $log $log", "not_checked: unstable-on-base $log $log"])):
            with self.subTest(name):
                rows, _ = scan.differences(base, head, PLANNED)
                self.assertEqual(settled, scan.settled(rows, base, scan.Seen(again)))
                if settled:
                    self.assertEqual(expected, lines(scan.confirmed(rows, base, head, scan.Seen(again), None)))
        rows, _ = scan.differences(BASE, HEAD, PLANNED)
        self.assertTrue(scan.settled(rows, BASE, NONE), "no second observation of the base: nothing is confirmed whatever the build shows")
        self.assertEqual(["not_checked: not-confirmed base no-answer alpha alpha.count"], lines(scan.confirmed(rows, BASE, HEAD, NONE, None)))

    def test_a_probe_that_answers_as_the_base_is_never_looked_at_again(self):
        # beta is the same in the base and in the build: whatever it answers later, it has no row.
        for base in (seen(1), seen(1, beta="other"), None):
            for head in (seen(2), seen(2, beta="other"), None):
                with self.subTest(f"{base and base['probes']['beta.named']['fr']} {head and head['probes']['beta.named']['fr']}"):
                    rows = told(BASE, HEAD, second(base), second(head))
                    self.assertFalse([row for row in rows if "beta" in row])
        self.assertEqual([], told(BASE, BASE, NONE, NONE))

    def test_what_is_not_confirmed_at_all(self):
        reworded = seen(beta="a new name", listed=tools(tool("alpha"), tool("beta", description="Names it."), tool("gamma"), tool("delta")))
        rows, _ = scan.differences(seen(), reworded, PLANNED)
        self.assertEqual([], scan.candidates(rows), "rows of the contract and rows under not_assessed are not looked at again")
        self.assertEqual(["not_assessed: added delta contract", "not_assessed: changed beta contract", "not_assessed: changed beta text beta.named"], lines(rows))
        removed = seen(2, listed=tools(tool("alpha"), tool("beta")))
        rows, _ = scan.differences(seen(), removed, PLANNED)
        self.assertEqual(["alpha.count"], scan.candidates(rows))
        kept = lines(scan.confirmed(rows, seen(), removed, NONE, NONE))
        self.assertEqual(["contract_changes: gamma tool-removed", "not_checked: not-confirmed base no-answer alpha alpha.count"], kept, "a row of the contract stays whatever is confirmed")
        effects = seen(wrote=True, logged=("Boom",))
        rows, _ = scan.differences(seen(), effects, PLANNED)
        self.assertEqual(["$files", "$log"], scan.candidates(rows), "what an attempt wrote and logged is looked at again as a probe is")
        self.assertEqual(["broken: error-logged $log $log", "not_checked: not-repeated $files $files"],
                         lines(scan.confirmed(rows, seen(), effects, scan.Seen(seen(logged=("Other",))), scan.Seen(seen(logged=("Boom",))))),
                         "the error is there in both looks at the build and in none at the base, whatever else the base logged")

    def test_the_result_of_a_run(self):
        empty = dict.fromkeys(scan.LISTS, [])
        for name, rows, expected in (
                ("nothing", {}, "clean"),
                ("rows under not_assessed only", {"not_assessed": [{"code": "retried"}]}, "clean"),
                ("something not checked", {"not_checked": [{"code": "not-repeated"}], "not_assessed": [{"code": "added"}]}, "incomplete"),
                ("something broken", {"broken": [{"code": "value-changed"}]}, "problems"),
                ("something lost beside something not checked", {"lost_fields": [{"code": "key-lost"}], "not_checked": [{"code": "not-repeated"}]}, "problems"),
                ("a change of the contract", {"contract_changes": [{"change": "changed"}]}, "problems")):
            with self.subTest(name):
                self.assertEqual(expected, scan.verdict({**empty, **rows}))
        self.assertEqual("recorded", scan.verdict(empty, recorded=True))
        self.assertEqual("incomplete", scan.verdict({**empty, "not_checked": [{"code": "not-reached"}]}, recorded=True))


@needs_launcher
class ConfirmationInAScan(unittest.TestCase):
    def test_confirmation_in_a_scan(self):
        with Stand() as stand:
            kept = stand.recorded(build(), "b0")
            with self.subTest("the build differs every time"):
                run = stand.scan(build(calls={"alpha": answer({"n": 2})}), build(), "--saved-base", str(kept), "--base-name", "b0")
                self.assertEqual((1, "problems", [CHANGED]), (run.code, run.result, run.lines))
                self.assertEqual("kept", run.document["scan"]["baseline"])
                self.assertEqual((1, 2, 3), (len(run.journal("base", "start")), len(run.journal("head", "start")), run.document["scan"]["attempts"]),
                                 "the kept observation, the build, the base again, the build again: and no third look at the build")
            with self.subTest("the build differs in its first start only"):
                run = stand.scan(build({"calls": {"alpha": answer({"n": 2})}}), build(), "--saved-base", str(kept), "--base-name", "b0")
                self.assertEqual((3, "incomplete", ["not_checked: not-repeated alpha alpha.count"]), (run.code, run.result, run.lines))
                self.assertEqual((1, 2), (len(run.journal("base", "start")), len(run.journal("head", "start"))))
            with self.subTest("the base differs from itself: the build is not looked at again"):
                run = stand.scan(build(calls={"alpha": answer({"n": 2})}), build({}, {"calls": {"alpha": answer({"n": 7})}}))
                self.assertEqual((3, "incomplete", ["not_checked: unstable-on-base alpha alpha.count"]), (run.code, run.result, run.lines))
                self.assertEqual((2, 1, 3), (len(run.journal("base", "start")), len(run.journal("head", "start")), run.document["scan"]["attempts"]),
                                 "the base, the build, the base again: whatever the build shows then, the difference is not confirmed")
            with self.subTest("the server of the build goes down on the same probe twice"):
                down = {"calls": {"beta": {"does": "drop"}}}
                run = stand.scan(build(down, down), build(), "--saved-base", str(kept), "--base-name", "b0")
                self.assertEqual((1, "problems", ["broken: outcome-changed answer no-connection beta beta.named", "not_checked: not-reached head no-connection beta 2 beta.named"]),
                                 (run.code, run.result, run.lines))
                self.assertEqual((1, 2, 3), (len(run.journal("base", "start")), len(run.journal("head", "start")), run.coverage["not_compared"]))
            with self.subTest("the build differs and nothing is there to look at the base again with"):
                run = stand.scan(build(calls={"alpha": answer({"n": 2})}), None, "--saved-base", str(kept), "--base-name", "b0")
                self.assertEqual((3, "incomplete", ["not_checked: not-confirmed base baseline-missing alpha alpha.count"]), (run.code, run.result, run.lines))
                self.assertEqual(1, len(run.journal("head", "start")))


if __name__ == "__main__":
    unittest.main()
