"""The report of the pilot over small records made here: a table row per thing a criterion has to notice."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import pilot_report

STRUCTURED = [f"s{i}" for i in range(10)]
TEXT = [f"t{i}" for i in range(10)]
LEAVES = {"/n": "i1", "/rows/0/name": "s2", "/rows/1/name": "s3"}


def answer(name: str) -> dict:
    if name in TEXT:
        return {"tool": "t", "outcome": "ok", "seconds": 0.2, "data": None, "rest": "r-" + name, "class": "outcome_only"}
    return {"tool": "s", "outcome": "ok", "seconds": 0.2, "data": "d-" + name, "rest": "r-" + name, "class": "data", "unkeyed": [], "leaves": dict(LEAVES)}


def pilot() -> list[dict]:
    """Six jobs of ten complete attempts, the last two ask in reverse, twenty probes: every criterion passes."""
    jobs = []
    for j in range(1, 7):
        attempts = [{"kind": "attempt", "job": str(j), "n": n, "order": "reverse" if j > 4 else "forward", "status": "complete", "seconds": {"start": 60, "ready": 30, "attempt": 240},
                     "files": {"before": "f", "after": "f", "wrote": []}, "log": {"signatures": ["always"]}, "probes": {name: answer(name) for name in STRUCTURED + TEXT}} for n in range(1, 11)]
        jobs.append({"name": f"pilot-rs-{j}/pilot-{j}.jsonl", "job": {"kind": "job", "job": str(j), "probes": 20}, "installed": 200, "attempts": attempts, "stops": []})
    return jobs


def at(jobs: list[dict], job: int, n: int) -> dict:
    return jobs[job - 1]["attempts"][n - 1]


def fail(jobs: list[dict], *places: tuple[int, int]) -> None:
    for job, n in places:
        at(jobs, job, n).update(status="failed", failure={"kind": "no-answer", "at": "s3", "tool": "s"})


def every(jobs: list[dict], name: str, orders: tuple[str, ...] = ("forward", "reverse"), **facts: object) -> None:
    for job in jobs:
        for a in job["attempts"]:
            if a["order"] in orders:
                a["probes"][name].update(facts)


def once(jobs: list[dict], name: str, **facts: object) -> None:
    at(jobs, 2, 3)["probes"][name].update(facts)


def each_time_another(jobs: list[dict]) -> None:
    for job in jobs:
        for a in job["attempts"]:
            a["probes"]["t4"]["rest"] = f"r-{a['job']}-{a['n']}"


def not_made(jobs: list[dict]) -> None:
    jobs[5]["attempts"].pop()
    jobs[5]["stops"].append({"kind": "stop", "code": "time-budget", "made": 9})


def stopped(jobs: list[dict]) -> None:
    at(jobs, 6, 10).update(status="stopped", failure={"kind": "workspace-busy", "at": "$start", "tool": "$start"})
    jobs[5]["stops"].append({"kind": "stop", "code": "workspace-busy", "made": 10})


def only_first_keeps_leaves(jobs: list[dict]) -> None:
    for job in jobs:
        for a in job["attempts"][1:]:
            for probe in a["probes"].values():
                probe.pop("leaves", None)
    once(jobs, "s1", data="x", leaves={**LEAVES, "/n": "i9"})


def a_failed_attempt_with_answers_of_its_own(jobs: list[dict]) -> None:
    fail(jobs, (1, 4))
    at(jobs, 1, 4)["probes"]["t0"].update(outcome="refused", seconds=500)
    at(jobs, 1, 4)["seconds"].update(start=400, attempt=900)
    at(jobs, 1, 4)["log"] = {"signatures": ["always", "rare"]}


def one_attempt(jobs: list[dict]) -> None:
    del jobs[1:]
    del jobs[0]["attempts"][1:]


def unready(jobs: list[dict], *places: tuple[int, int, list[str]], checked: tuple[int, ...] = (1, 2, 3, 4, 5, 6), always: tuple[str, ...] = ()) -> None:
    """The check of the answers was made in the attempts of the jobs `checked`: it named `always`, and more at `places`."""
    for job in checked:
        for a in jobs[job - 1]["attempts"]:
            a["unready"] = list(always)
    for job, n, names in places:
        at(jobs, job, n)["unready"] += names


def reasked(jobs: list[dict], *places: tuple[int, int, list[str]], still: tuple[str, ...] = (), **facts: object) -> None:
    """The pilot asked the probes at `places` once more; the answers of those in `still` said the same and got `facts`."""
    for job in jobs:
        for a in job["attempts"]:
            a.update(unready=[], reasked=[])
    for job, n, names in places:
        at(jobs, job, n).update(reasked=names, unready=[name for name in names if name in still])
        for name in names:
            at(jobs, job, n)["probes"][name].update({"not_checked": "server-not-ready", **facts} if name in still else {})


SWAPPED = {"/n": "i1", "/rows/0/name": "s3", "/rows/1/name": "s2"}
# (what happened, the change to the passing pilot, the criteria that fail, what the report says)
ROWS = [
    ("nothing differs", lambda jobs: None, set(), ["0 of 60 attempts failed", "Probes that differ between attempts (0 of 20)", "comparable 10 of 10", "2 x 200 + 4 x 240 = 1360 s of 2520 s",
                                                   "Set digests: none in these records", "was not ready (unready): not recorded in these records"]),
    ("three attempts fail, none after another", lambda jobs: fail(jobs, (1, 2), (2, 5), (3, 10)), set(), ["3 of 60 attempts failed", "no-answer at s3 x3"]),
    ("four attempts fail", lambda jobs: fail(jobs, (1, 2), (2, 5), (3, 10), (4, 1)), {1}, ["4 of 60 attempts failed"]),
    ("two attempts fail in a row", lambda jobs: fail(jobs, (1, 2), (1, 3)), {1}, ["two in a row 1 times"]),
    ("the last attempt of a job and the first of the next are not in a row", lambda jobs: fail(jobs, (1, 10), (2, 1)), set(), ["two in a row 0 times"]),
    ("an attempt was not made", not_made, {1}, ["59 of 60 made", "time-budget x1"]),
    ("a stop of the pilot is not a failure of the build", stopped, {1}, ["0 of 59 attempts failed", "workspace-busy x1", "Failures (0): none"]),
    ("a probe ends in two ways", lambda jobs: once(jobs, "t0", outcome="refused"), set(), ["1 probes of 20 end in more than one way", "t0: outcome 2, data 1, rest 1 - more than one outcome", "need a look (1): t0"]),
    ("more than a tenth of the catalogue ends in two ways", lambda jobs: [once(jobs, name, outcome="refused") for name in TEXT[:3]], {2}, ["3 probes of 20"]),
    ("a probe answers otherwise when asked in reverse", lambda jobs: every(jobs, "t3", ("reverse",), rest="other"), {3}, ["1 probes answer otherwise when asked in reverse, 0 more", "asked in reverse: t3"]),
    ("no attempt asked in reverse", lambda jobs: [a.update(order="forward") for job in jobs for a in job["attempts"]], {3}, ["3 order        FAIL  not measured: complete attempts in both orders are needed"]),
    ("a probe that differs in forward runs too is not blamed on the order", each_time_another, set(), ["0 probes answer otherwise when asked in reverse, 1 more", "t4: outcome 1, data 1, rest 60 - only the text differs"]),
    ("a value differs at one place", lambda jobs: once(jobs, "s1", data="x", leaves={**LEAVES, "/n": "i9"}), set(), ["s1: outcome 1, data 2, rest 1 - values differ at the same places: volatile: /n", "comparable 10 of 10"]),
    ("the leaves of an attempt that equals the first of its job are taken from it", only_first_keeps_leaves, set(), ["volatile: /n", "comparable 10 of 10"]),
    ("the same values at other places", lambda jobs: once(jobs, "s1", data="x", leaves=SWAPPED), set(), ["s1: outcome 1, data 2, rest 1 - the same values at other places: unordered: /rows/*/name"]),
    ("a row more", lambda jobs: once(jobs, "s1", data="x", leaves={**LEAVES, "/rows/2/name": "s4"}), set(), ["the places themselves differ", ": /rows/*/name", "comparable 9 of 10", "need a look (1): s1"]),
    ("a value that is null now and then", lambda jobs: [once(jobs, name, data="x", leaves={**LEAVES, "/n": "n0"}) for name in ("s1", "s2")], {4}, ["a value changes its type: the probe leaves: /n", "comparable 8 of 10"]),
    ("a structure that is there now and then", lambda jobs: once(jobs, "s1", data=None), set(), ["the structure is there in some attempts only", "comparable 9 of 10"]),
    ("arrays no identity can tell apart", lambda jobs: [every(jobs, name, **{"class": "unobserved", "unkeyed": ["/rows"]}) for name in ("s1", "s2")], {4}, ["comparable 8 of 10 probes with structure (80.0%", "  s1: /rows", "cannot read item by item (2)"]),
    ("a log signature in some attempts", lambda jobs: at(jobs, 3, 4)["log"]["signatures"].append("rare"), {5}, ["log signatures: 1 in every attempt, 1 in some", "log rare: 1 of 60"]),
    ("a file written in some attempts", lambda jobs: at(jobs, 3, 4)["files"].update(after="g", wrote=["Demo/x"]), {5}, ["written files: 0 in every attempt, 1 in some", "file Demo/x: 1 of 60"]),
    ("a file written in every attempt", lambda jobs: [a["files"].update(after="g", wrote=["Demo/x"]) for job in jobs for a in job["attempts"]], set(), ["written files: 1 in every attempt, 0 in some"]),
    ("the worst installation and the worst attempt are too long together", lambda jobs: (jobs[0].update(installed=400), at(jobs, 4, 4)["seconds"].update(attempt=450)), {6}, ["2 x 400 + 4 x 450 = 2600 s of 2520 s"]),
    ("a start that took more than half its limit", lambda jobs: at(jobs, 4, 4)["seconds"].update(start=211), {7}, ["start 211.0 s of 210 s"]),
    ("a fixture ready later than half its limit", lambda jobs: at(jobs, 4, 4)["seconds"].update(ready=300), {7}, ["ready 300.0 s of 210 s"]),
    ("a probe slower than half its limit", lambda jobs: once(jobs, "s5", seconds=91), {7}, ["probe 91.0 s of 90 s (s5)", "slower than half the limit: s5 91.0 s"]),
    ("nothing of a failed attempt is compared", a_failed_attempt_with_answers_of_its_own, set(), ["1 of 60 attempts failed", "Probes that differ between attempts (0 of 20)", "log signatures: 1 in every attempt, 0 in some", "start 60.0 s"]),
    ("one complete attempt repeats nothing", one_attempt, {1, 2, 3, 4, 5}, ["1 of 60 made"]),
    ("no answer says the workspace was not ready", unready, set(), ["was not ready (unready): in 0 of 60 complete attempts, 0 probes\n"]),
    ("answers that say the workspace was not ready", lambda jobs: unready(jobs, (2, 3, ["s1", "t1"]), (4, 4, ["s1"])), set(),
     ["was not ready (unready): in 2 of 60 complete attempts, 2 probes\n", "  s1: in 2 of 60\n", "  t1: in 1 of 60\n"]),
    ("an answer that says so in every attempt", lambda jobs: unready(jobs, (2, 3, ["s1"]), always=("t9",)), set(), ["in 60 of 60 complete attempts, 2 probes", "  t9: in 60 of 60 - in every attempt"]),
    ("records of which some were made without that check", lambda jobs: unready(jobs, (1, 3, ["s1"]), checked=(1,)), set(),
     ["in 1 of 10 complete attempts, 1 probes; 50 attempts were recorded without this check", "  s1: in 1 of 10\n"]),
    ("a failed attempt is not counted there either", lambda jobs: (unready(jobs, (1, 2, ["s1"])), fail(jobs, (1, 2))), set(), ["in 0 of 59 complete attempts, 0 probes"]),
    ("records made before a probe was asked once more", unready, set(), ["asked once more after such an answer (reasked): not recorded in these records"]),
    ("no probe was asked once more", reasked, set(), ["(reasked): in 0 of 60 complete attempts, 0 probes; not ready the second time either (not_checked, compared with nothing): in 0 attempts, 0 probes\n"]),
    ("probes asked once more, and the second answer is an observation", lambda jobs: reasked(jobs, (2, 3, ["s1", "t1"]), (4, 4, ["s1"])), set(),
     ["(reasked): in 2 of 60 complete attempts, 2 probes; not ready the second time either (not_checked, compared with nothing): in 0 attempts, 0 probes\n",
      "  s1: asked once more in 2, not ready either in 0\n", "  t1: asked once more in 1, not ready either in 0\n", "Probes that differ between attempts (0 of 20)"]),
    ("an answer that is not ready twice is compared with nothing", lambda jobs: reasked(jobs, (5, 1, ["t3", "s1", "s2"]), (2, 3, ["s2", "t0"]), still=("t3", "s1", "s2", "t0"),
                                                                                     outcome="refused", rest="other", data="x", leaves={**LEAVES, "/n": "n0"}, seconds=500), set(),
     ["(reasked): in 2 of 60 complete attempts, 4 probes; not ready the second time either (not_checked, compared with nothing): in 2 attempts, 4 probes\n", "  s2: asked once more in 2, not ready either in 2\n",
      "0 probes of 20 end in more than one way", "0 probes answer otherwise when asked in reverse, 0 more", "comparable 10 of 10", "Probes that differ between attempts (0 of 20)", "probe 0.2 s of 90 s",
      "was not ready (unready): in 2 of 60 complete attempts, 4 probes\n"]),
    ("the same answers, had the second of them been ready", lambda jobs: reasked(jobs, (5, 1, ["t3", "s1", "s2"])) or [at(jobs, 5, 1)["probes"][name].update(
        rest="other", **({"data": "x", "leaves": {**LEAVES, "/n": "n0"}} if name != "t3" else {})) for name in ("t3", "s1", "s2")], {3, 4},
     ["3 probes answer otherwise when asked in reverse, 0 more", "comparable 8 of 10", "Probes that differ between attempts (3 of 20)", "in 1 of 60 complete attempts, 3 probes; not ready the second time either"]),
    ("a text that differs by the order of its lines alone", lambda jobs: (every(jobs, "t4", rest_set="q"), once(jobs, "t4", rest="x")), set(),
     ["Of them, 1 differ by the order of lines or items alone", "  t4: rest order-only: one set digest for 2 values"]),
    ("a structure that differs by the order of its items alone", lambda jobs: (every(jobs, "s1", data_set="q"), once(jobs, "s1", data="x", leaves=SWAPPED)), set(),
     ["Of them, 1 differ by the order", "  s1: data order-only: one set digest for 2 values"]),
    ("a text that differs in more than its order", lambda jobs: (every(jobs, "t4", rest_set="q"), once(jobs, "t4", rest="x", rest_set="z")), set(),
     ["Of them, 0 differ by the order", "  t4: rest not order-only: 2 set digests for 2 values"]),
    ("the order of the text alone, and more than the order in the structure", lambda jobs: (every(jobs, "s1", rest_set="q", data_set="q"), once(jobs, "s1", rest="x", data="x", data_set="z", leaves=SWAPPED)), set(),
     ["Of them, 0 differ by the order", "  s1: rest order-only: one set digest for 2 values; data not order-only: 2 set digests for 2 values"]),
    ("an answer recorded without its set digest", lambda jobs: (every(jobs, "t5", rest_set="q"), once(jobs, "t4", rest="x")), set(), ["Of them, 0 differ by the order", "  t4: rest has no set digest in these records"]),
    ("an outcome is no matter of order", lambda jobs: (every(jobs, "t5", rest_set="q"), once(jobs, "t0", outcome="refused")), set(), ["Of them, 0 differ by the order", "  t0: the outcome alone differs"]),
]


def kept(jobs: list[dict], name: str, part: str, usual: str, other: str, rare: str | None = None, **more: object) -> None:
    """The answers themselves, as --keep-texts writes them: `other` in the ten attempts of job 2, `rare` in one of job 3."""
    for job in jobs:
        for a in job["attempts"]:
            value = other if a["job"] == "2" else rare if rare is not None and (a["job"], a["n"]) == ("3", 1) else usual
            a["probes"][name].update({part: value, pilot_report.PARTS[part]: "d-" + value, **more})


A, B = '{"n":1,"rows":[{"name":"a"},{"name":"b"}]}', '{"n":1,"rows":[{"name":"b"},{"name":"a"}]}'
# (what differs, the probe, the part, the values, the options, what the report says, what it does not say)
DIFFS = [
    ("the order of the lines", "t4", "text", ("x\ny\nz", "y\nx\nz"), ["--diff", "t4"], ["How the kept answers differ (1 probes)", "  t4 text: 2 values, only the order of lines", "      --- t4 text, in 50 attempts", "      +++ t4 text, in 10 attempts"], []),
    ("a timestamp and a duration", "t4", "text", ("Built 2026-01-02T10:00:00Z in 15 ms\n3 rows", "Built 2026-01-02T10:00:07.5Z in 9 ms\n3 rows"), ["--diff-all"],
     ["  t4 text: 2 values, only timestamps or durations", "      -Built 2026-01-02T10:00:00Z in 15 ms", "      +Built 2026-01-02T10:00:07.5Z in 9 ms"], ["-3 rows"]),
    ("a number", "t4", "text", ("12 items\nend", "13 items\nend"), ["--diff", "t4"], ["  t4 text: 2 values, only numbers", "      -12 items", "      +13 items", "       end"], []),
    ("a word", "t4", "text", ("id a1b2", "id c3d4"), ["--diff", "t4"], ["  t4 text: 2 values, otherwise", "      -id a1b2"], []),
    ("a rare third value counts, and is not shown", "t4", "text", ("n 1", "n 2", "n x"), ["--diff", "t4"], ["  t4 text: 3 values, otherwise", "      -n 1", "      +n 2", "in 49 attempts"], ["n x"]),
    ("the items of a structure in another order", "s1", "structure", (A, B), ["--diff", "s1"], ["  s1 structure: 2 values, only the order of lines", '      -   "name": "a"', '      +   "name": "a"'], []),
    ("a structure cut in the middle", "s1", "structure", (A[:30], A[:29] + "c"), ["--diff", "s1", "--cut"], ["  s1 structure: 2 values, otherwise, cut from up to 25000 characters", '      +{c'], []),
    ("no diff is asked for", "t4", "text", ("12 items", "13 items"), [], ["  t4 text: 2 values, only numbers"], ["The two most frequent values", "-12 items"]),
    ("another probe is asked for", "t4", "text", ("12 items", "13 items"), ["--diff", "t5,nothing"], ["  t4 text: 2 values, only numbers", "  t5: the same in every complete attempt", "  nothing: no such probe in the records"], ["-12 items"]),
    ("the records hold digests only", "t4", "text", None, ["--diff-all"], ["No answer is kept in these records: --diff needs a pilot run with --keep-texts"], ["How the kept answers differ"]),
    ("digests only and no diff asked for", "t4", "text", None, [], [], ["No answer is kept", "How the kept answers differ"]),
]


ORDER, TEXT_UNREAD = {"unordered_text": "EDT gives the rows in another order"}, {"unread": {"ignored": "a page of an unordered list"}}
# (what happens, what the catalogue says of t4 and s1, the change, what the report says, what it does not say)
EXCUSED = [
    ("lines in another order", ORDER, lambda jobs: (every(jobs, "t4", rest_set="q"), each_time_another(jobs)),
     ["Probes that differ between attempts (0 of 20)", "unordered_text 2 probes, 1 of them would differ without it; unread.ignored 0 probes, 0 of them"], ["t4:"]),
    ("the same without the field", {}, lambda jobs: (every(jobs, "t4", rest_set="q"), each_time_another(jobs)),
     ["Probes that differ between attempts (1 of 20)", "  t4: outcome 1, data 1, rest 60", "unordered_text 0 probes, 0 of them"], []),
    ("a line more is no order", ORDER, lambda jobs: (every(jobs, "t4", rest_set="q"), once(jobs, "t4", rest="x", rest_set="z")), ["Probes that differ between attempts (1 of 20)", "  t4: outcome 1, data 1, rest 2 - only the text"], []),
    ("items and the lines of a report inside a structure in another order", ORDER, lambda jobs: (every(jobs, "s1", data_set="q"), once(jobs, "s1", data="x", leaves=SWAPPED)),
     ["Probes that differ between attempts (0 of 20)", "comparable 10 of 10", "unordered_text 2 probes, 1 of them would differ"], ["s1:"]),
    ("an item more is no order", ORDER, lambda jobs: (every(jobs, "s1", data_set="q"), once(jobs, "s1", data="x", data_set="z", leaves={**LEAVES, "/rows/2/name": "s4"})),
     ["Probes that differ between attempts (1 of 20)", "  s1: outcome 1, data 2, rest 1 - the places themselves differ"], []),
    ("records without set digests", ORDER, lambda jobs: once(jobs, "t4", rest="x"), ["Probes that differ between attempts (1 of 20)", "  t4: outcome 1, data 1, rest 2"], []),
    ("a text that is not read", TEXT_UNREAD, each_time_another, ["Probes that differ between attempts (0 of 20)", "unordered_text 0 probes, 0 of them would differ without it; unread.ignored 2 probes, 1 of them would differ without it"], ["t4:"]),
    ("the structure beside such a text is read", TEXT_UNREAD, lambda jobs: once(jobs, "s1", rest="x", data="x", leaves={**LEAVES, "/n": "i9"}),
     ["Probes that differ between attempts (1 of 20)", "  s1: outcome 1, data 2, rest 1 - values differ at the same places: volatile: /n"], []),
    ("the outcome of such a probe is read", TEXT_UNREAD, lambda jobs: once(jobs, "t4", outcome="refused"), ["1 probes of 20 end in more than one way"], []),
    ("the kept texts of such a probe are not set against each other", TEXT_UNREAD, lambda jobs: kept(jobs, "t4", "text", "12 items", "13 items"), ["How the kept answers differ (0 probes)"], ["t4"]),
    ("nor the kept texts that differ by their order", ORDER, lambda jobs: kept(jobs, "t4", "text", "x\ny", "y\nx", rest_set="q"), ["How the kept answers differ (0 probes)"], ["t4"]),
    ("the kept structure beside a text that is not read", TEXT_UNREAD, lambda jobs: kept(jobs, "s1", "structure", A, B, leaves=SWAPPED), ["How the kept answers differ (1 probes)", "  s1 structure: 2 values, only the order of lines"], []),
]
# (what is wrong or right, the entry of the catalogue, what the loader says: the fields it found, or None when it refuses)
FIELDS = [
    ("no field", {}, {}),
    ("a reason", {"unordered_text": "EDT gives the rows in another order"}, {"unordered_text": "EDT gives the rows in another order"}),
    ("a text that is not read, with a reason", {"unread": {"ignored": "issue #1726"}}, {"unread.ignored": "issue #1726"}),
    ("both", {"unordered_text": "a", "unread": {"ignored": "b"}}, {"unordered_text": "a", "unread.ignored": "b"}),
    ("an empty reason", {"unordered_text": ""}, None),
    ("a reason of spaces", {"unordered_text": "  "}, None),
    ("a flag in place of a reason", {"unordered_text": True}, None),
    ("no reason at all", {"unordered_text": None}, None),
    ("a text that is not read, without a reason", {"unread": {"ignored": ""}}, None),
    ("a flag there", {"unread": {"ignored": True}}, None),
    ("nothing said of the text", {"unread": {}}, None),
    ("another word beside it", {"unread": {"ignored": "a reason", "prose": "x"}}, None),
    ("a word in place of the object", {"unread": "ignored"}, None),
]


def printed(jobs: list[dict], *options: str) -> tuple[int, str]:
    """main() over the jobs written as the pilot writes them: a folder per artifact, a line per record."""
    with tempfile.TemporaryDirectory() as folder:
        for job in jobs:
            path = Path(folder) / job["name"]
            path.parent.mkdir(parents=True)
            facts = [job["job"], {"kind": "installed", "seconds": job["installed"]}, *job["attempts"], *job["stops"]]
            path.write_text("".join(json.dumps(fact) + "\n" for fact in facts) + '{"kind": "attempt", "n": 99, "stat', encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pilot_report.main([folder, *options])
    return code, out.getvalue()


class Report(unittest.TestCase):
    def test_what_each_criterion_notices(self) -> None:
        for name, change, failing, says in ROWS:
            with self.subTest(name):
                jobs = pilot()
                change(jobs)
                code, text = printed(jobs)
                verdicts = {int(line[0]) for line in text.splitlines() if line[:1].isdigit() and "FAIL" in line[:20]}
                self.assertEqual(verdicts, failing, text)
                self.assertEqual(code, 1 if failing else 0)
                for words in says:
                    self.assertIn(words, text)
                self.assertEqual(sum(line[:1].isdigit() for line in text.splitlines()), 7)

    def test_how_the_kept_answers_differ(self) -> None:
        for name, probe, part, values, options, says, silent in DIFFS:
            with self.subTest(name):
                jobs, cut = pilot(), "--cut" in options
                if values:
                    kept(jobs, probe, part, *values, **({"cut": {part: 25000}} if cut else {}))
                code, text = printed(jobs, *(o for o in options if o != "--cut"))
                self.assertEqual(code, 0, text)
                for words in says:
                    self.assertIn(words, text)
                for words in silent:
                    self.assertNotIn(words, text)
                self.assertEqual(sum(line[:1].isdigit() for line in text.splitlines()), 7, "no line of a diff reads as a criterion")

    def test_what_the_catalogue_excuses(self) -> None:
        for name, fields, change, says, silent in EXCUSED:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                catalogue = Path(folder) / "probes.json"
                catalogue.write_text(json.dumps([{"id": probe, "tool": "t", "args": {}, **fields} for probe in ("t4", "s1")]), encoding="utf-8")
                jobs = pilot()
                change(jobs)
                text = printed(jobs, "--probes", str(catalogue))[1]
                for words in says:
                    self.assertIn(words, text)
                for words in silent:
                    self.assertNotIn(words, text)
                self.assertEqual(sum(line[:1].isdigit() for line in text.splitlines()), 7)

    def test_a_field_of_the_catalogue_that_excuses_needs_a_reason(self) -> None:
        for name, fields, want in FIELDS:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                catalogue = Path(folder) / "probes.json"
                catalogue.write_text(json.dumps([{"id": "plain", "tool": "t", "args": {}}, {"id": "p", "tool": "t", "args": {}, "form": "page", "varies": ["x"], **fields}]), encoding="utf-8")
                if want is None:
                    with self.assertRaisesRegex(ValueError, r"^p: (unordered_text|unread\.ignored) must be a reason in words$"):
                        pilot_report.excused(catalogue)
                    with self.assertRaises(SystemExit) as refused, contextlib.redirect_stderr(io.StringIO()) as said:
                        pilot_report.main([folder, "--probes", str(catalogue)])
                    self.assertEqual((refused.exception.code, "the catalogue is refused: p: " in said.getvalue()), (2, True))
                else:
                    self.assertEqual(pilot_report.excused(catalogue), {"p": want} if want else {})

    def test_what_the_catalogue_of_the_scan_excuses(self) -> None:
        found = pilot_report.excused(pilot_report.HERE / "probes.json")
        errors = "get_project_errors"
        self.assertEqual({field: sorted(name for name, given in found.items() if field in given) for field in pilot_report.EXCUSES},
                         {"unordered_text": ["extension/errors", errors, errors + ".modules", errors + ".objectFqns", errors + ".objects"],
                          "unread.ignored": [errors + ".limit", errors + ".offset", errors + ".responseFormat"]})
        self.assertEqual({given["unread.ignored"] for given in found.values() if "unread.ignored" in given}, {"a page of an unordered list, issue #1726"})

    def test_a_failed_criterion_says_what_follows(self) -> None:
        jobs = pilot()
        fail(jobs, (1, 2), (1, 3))
        self.assertRegex(printed(jobs)[1], r"(?m)^1 attempts +FAIL  .* -> fix the start or the readiness and repeat the step$")

    def test_the_number_of_attempts_asked_for_is_an_option(self) -> None:
        jobs = pilot()[:1]
        jobs[0]["attempts"][5:] = [dict(a, order="reverse") for a in jobs[0]["attempts"][5:]]
        self.assertEqual(printed(jobs, "--attempts", "10")[0], 0)

    def test_a_pointer_keeps_its_names_and_loses_its_indexes(self) -> None:
        for pointer, want in [("/rows/0/name", "/rows/*/name"), ("/rows/12", "/rows/*"), ("/a1/b2", "/a1/b2"), ("/0/0", "/*/*"), ("", "")]:
            self.assertEqual(pilot_report.wild(pointer), want)


if __name__ == "__main__":
    unittest.main()
