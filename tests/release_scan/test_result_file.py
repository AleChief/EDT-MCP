"""The result of a scan is one YAML file: the keys of a row in one order, the rows under not_checked and not_assessed
merged, every list sorted, the same bytes whatever the run. A file that was cut short, or is of another run, is no
result. The first rows of the table are run on the rows the code of the scan makes; the last ones through scan.main()."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import scan
from scanner import catalogue, collect, contract, publish
from scanner.canon import digest
from stand import FAKE, LIMITS, PROBES, Stand, answer, build, needs_launcher, tool
from tables import answer as result
from test_confirmation import seen, tools, without

HERE = Path(__file__).resolve().parent
PLANNED = catalogue.check({"probes": PROBES})
CATALOGUE = catalogue.check({"probes": [
    {"id": "list_modules.limit", "tool": "list_modules", "args": {"limit": 1}},
    {"id": "validate_query.queryText", "tool": "validate_query", "args": {}, "json": {"identity": {"/issues": ["line"]}}},
    {"id": "get_event_log.limit", "tool": "get_event_log", "args": {"limit": 1}},
    {"id": "get_event_log.severity", "tool": "get_event_log", "args": {"severity": "ERROR"}},
    {"id": "get_tool_guide.mode", "tool": "get_tool_guide", "args": {"mode": "list"}},
    {"id": "get_tool_guide.tool", "tool": "get_tool_guide", "args": {"tool": "dcs"}},
    {"id": "get_tool_guide.all", "tool": "get_tool_guide", "args": {}},
    {"id": "get_project_errors.objects", "tool": "get_project_errors", "args": {}},
]})
COUNTED = {"type": "object", "properties": {"errorCount": {"type": "integer"}}}
LISTED = {"validate_query": contract.sealed({"name": "validate_query", "inputSchema": {"type": "object"}, "outputSchema": COUNTED})}
# The rows as the scan makes them, with their keys in the order it happens to write them, and the file they make.
ROWS = {
    "scan": {"attempts": 4, "baseline": "kept", "run": "77-1", "built": "3e63e", "result": "problems", "head": "4ead", "base": "b0b0"},
    "broken": [
        {"code": "value-changed", "field": (digest("errorCount"),), "count": 1, "id": "validate_query.queryText", "tool": "validate_query"},
        {"code": "outcome-changed", "expected": "answer", "actual": "refusal", "id": "list_modules.limit", "tool": "list_modules"}],
    "lost_fields": [{"code": "row-lost", "field": (digest("issues"),), "lost": 1, "added": 0, "id": "validate_query.queryText", "tool": "validate_query"}],
    "contract_changes": [{"change": "parameter-removed", "param": "nameFilter", "tool": "list_modules"}],
    "not_checked": [{"code": "not-repeated", "tool": "get_event_log", "id": "get_event_log.severity"}, {"code": "not-repeated", "tool": "get_event_log", "id": "get_event_log.limit"}],
    "not_assessed": [
        {"code": "retried", "side": "head", "reason": "no-answer", "tool": "get_project_errors", "id": "get_project_errors.objects"},
        *({"code": "changed", "part": "text", "id": place, "tool": "get_tool_guide"} for place in ("get_tool_guide.all", "get_tool_guide.mode", "get_tool_guide.tool"))],
    "coverage": {"not_compared": 0, "not_offered": 0, "unobserved": 1, "outcome_only": 5, "data": 2, "probes": 8},
}
FILE = """\
# Release scan: tests/release_scan/README.md
scan: {"base": "b0b0", "head": "4ead", "result": "problems", "built": "3e63e", "run": "77-1", "baseline": "kept", "attempts": 4}
broken:
  - {"id": "list_modules.limit", "tool": "list_modules", "expected": "answer", "actual": "refusal", "code": "outcome-changed"}
  - {"id": "validate_query.queryText", "tool": "validate_query", "code": "value-changed", "field": "/errorCount", "count": 1}
lost_fields:
  - {"tool": "validate_query", "field": "/issues", "code": "row-lost", "id": "validate_query.queryText", "lost": 1, "added": 0}
contract_changes:
  - {"tool": "list_modules", "param": "nameFilter", "change": "parameter-removed"}
not_checked:
  - {"code": "not-repeated", "tool": "get_event_log", "count": 2, "id": "get_event_log.limit"}
not_assessed:
  - {"code": "changed", "tool": "get_tool_guide", "part": "text", "count": 3, "id": "get_tool_guide.mode"}
  - {"code": "retried", "side": "head", "reason": "no-answer", "tool": "get_project_errors", "id": "get_project_errors.objects"}
coverage: {"probes": 8, "data": 2, "outcome_only": 5, "unobserved": 1, "not_offered": 0, "not_compared": 0}
complete: true
"""
CLEAN = """\
# Release scan: tests/release_scan/README.md
scan: {"base": "b0", "head": "c0ffee", "result": "clean", "run": "r1", "baseline": "rescanned", "attempts": 2}
broken: []
lost_fields: []
contract_changes: []
not_checked: []
not_assessed: []
coverage: {"probes": 3, "data": 1, "outcome_only": 2, "unobserved": 0, "not_offered": 0, "not_compared": 0}
complete: true
"""
NAMED = {"base": "b0", "head": "c0ffee", "run": "r1", "baseline": "rescanned", "attempts": 2}


def row(code: str, place: str = "", **more: object) -> dict:
    """A row of not_checked or not_assessed as the scan makes it for a probe of the stand."""
    return {"code": code, **more, **({"tool": place.split(".")[0], "id": place} if place else {})}


def written(rows: dict, known: publish.Known = publish.known(PLANNED), **told: object) -> list:
    """The rows a file holds for the given rows of the scan, each as its line."""
    document = {"scan": {**NAMED, "result": scan.verdict({**dict.fromkeys(scan.LISTS, []), **rows}), **told}, **dict.fromkeys(scan.LISTS, []), **rows, "coverage": publish.uncompared(3)}
    return [line.strip() for line in publish.text(document, known).splitlines() if line.startswith("  - ")]


def compared(base: dict, head: dict) -> str:
    """The file of a scan that observed the two builds once each and had nothing to confirm."""
    rows, coverage = scan.differences(base, head, PLANNED)
    return publish.text({"scan": {**NAMED, "result": scan.verdict(rows)}, **rows, "coverage": coverage}, publish.known(PLANNED, base["tools"], head["tools"]))


def sample() -> str:
    """A file with rows in every list, made of two observations by the code of the scan."""
    listed = tools(tool("alpha"), tool("beta", inputSchema={"type": "object"}), tool("gamma"), tool("delta"), tool("epsilon"))
    head = seen(result({"n": 2}), "another name", listed=listed, wrote=True, logged=("Boom", "Bang"))
    return compared(seen(result({"n": 1, "rows": [], "id": "x"})), without(head, "gamma.all"))


# (the rows of the scan; the rows of the file, in any order)
MERGED = [
    ("the probes of one tool that changed in one part are one row: their number, and the one that comes first in the catalogue",
     {"not_assessed": [row("changed", "gamma.every", part="text"), row("changed", "gamma.some", part="text"), row("changed", "gamma.some", part="rest"), row("changed", "beta.named", part="text")]},
     ['- {"code": "changed", "tool": "beta", "part": "text", "id": "beta.named"}', '- {"code": "changed", "tool": "gamma", "part": "rest", "id": "gamma.some"}',
      '- {"code": "changed", "tool": "gamma", "part": "text", "count": 2, "id": "gamma.some"}']),
    ("a row for each code",
     {"not_checked": [row("not-repeated", "gamma.some"), row("not-repeated", "gamma.all"), row("not-repeated", "gamma.every"), row("unstable-on-base", "gamma.all")]},
     ['- {"code": "not-repeated", "tool": "gamma", "count": 3, "id": "gamma.all"}', '- {"code": "unstable-on-base", "tool": "gamma", "id": "gamma.all"}']),
    ("a failure of the base and the same failure of the build are two rows",
     {"not_assessed": [row("retried", "beta.named", side=side, reason="no-answer") for side in ("head", "base")]},
     ['- {"code": "retried", "side": "base", "reason": "no-answer", "tool": "beta", "id": "beta.named"}',
      '- {"code": "retried", "side": "head", "reason": "no-answer", "tool": "beta", "id": "beta.named"}']),
    ("an attempt that failed once and was repeated is a row of its own: a side that failed so in its first observation and in its second has two",
     {"not_assessed": [row("retried", "beta.named", side="base", reason="no-answer"), row("retried", "beta.named", side="base", reason="no-answer")]},
     ['- {"code": "retried", "side": "base", "reason": "no-answer", "tool": "beta", "id": "beta.named"}'] * 2),
    ("and two when it failed at two probes of one tool: a row counts probes, and these are attempts",
     {"not_assessed": [row("retried", "gamma.some", side="head", reason="no-answer"), row("retried", "gamma.every", side="head", reason="no-answer"),
                       row("changed", "gamma.some", part="text"), row("changed", "gamma.every", part="text")]},
     ['- {"code": "changed", "tool": "gamma", "part": "text", "count": 2, "id": "gamma.some"}',
      '- {"code": "retried", "side": "head", "reason": "no-answer", "tool": "gamma", "id": "gamma.every"}',
      '- {"code": "retried", "side": "head", "reason": "no-answer", "tool": "gamma", "id": "gamma.some"}']),
    ("what was not confirmed by one side or for one reason is not merged with what was not by another",
     {"not_checked": [row("not-confirmed", "gamma.all", side="base", reason="no-answer"), row("not-confirmed", "gamma.some", side="base", reason="time-budget"),
                      row("not-confirmed", "gamma.some", side="head", reason="no-answer"), row("not-confirmed", "gamma.every", side="base", reason="no-answer")]},
     ['- {"code": "not-confirmed", "side": "base", "reason": "no-answer", "tool": "gamma", "count": 2, "id": "gamma.all"}',
      '- {"code": "not-confirmed", "side": "base", "reason": "time-budget", "tool": "gamma", "id": "gamma.some"}',
      '- {"code": "not-confirmed", "side": "head", "reason": "no-answer", "tool": "gamma", "id": "gamma.some"}']),
    ("the probes a side did not reach are counted by the row itself",
     {"not_checked": [row("not-reached", "beta.named", side="head", reason="no-connection", count=250)]},
     ['- {"code": "not-reached", "side": "head", "reason": "no-connection", "tool": "beta", "count": 250, "id": "beta.named"}']),
    ("two errors of the log that did not come again are one row, without their signatures",
     {"not_checked": [{"code": "not-repeated", "tool": "$log", "signature": digest(name), "id": "$log"} for name in "XY"]},
     ['- {"code": "not-repeated", "tool": "$log", "count": 2, "id": "$log"}']),
    ("a stop that is told twice is told once, and counts no probes",
     {"not_checked": [{"code": "time-budget"}, {"code": "time-budget"}]},
     ['- {"code": "time-budget"}']),
    ("what is broken is never merged",
     {"broken": [{"code": "error-logged", "signature": digest(name), "id": "$log", "tool": "$log"} for name in "XY"]},
     ['- {"id": "$log", "tool": "$log", "code": "error-logged", "signature": "%s"}' % digest(name) for name in "XY"]),
]
MORE = catalogue.check({"probes": [*PROBES, {"id": "gamma.some", "tool": "gamma", "args": {"name": "s"}}, {"id": "gamma.every", "tool": "gamma", "args": {"name": "e"}}]})


class TheResultFile(unittest.TestCase):
    def test_result_file(self):
        with self.subTest("the keys of the file and of every row come in one order, whatever order the scan wrote them in"):
            self.assertEqual(FILE, publish.text(ROWS, publish.known(CATALOGUE, LISTED)))
        with self.subTest("a key of an answer that no build and no probe names is written by its digest"):
            self.assertIn('"field": "/~%s"' % digest("errorCount"), publish.text(ROWS, publish.known(CATALOGUE)))
        with self.subTest("a build against itself: the lists are empty"):
            self.assertEqual(CLEAN, compared(seen(), seen()))
        with self.subTest("what the new build broke beside what could not be checked: problems"):
            self.assertIn('"result": "problems"', compared(seen(), without(seen(2), "gamma.all")))
        with self.subTest("the classes of the coverage add up to the probes"):
            for base, head in ((seen(), seen()), (seen(), seen(2, gamma=None)), (seen(beta=None), seen(beta=None)), (seen(), without(seen(), "beta.named", "unchecked"))):
                _, coverage = scan.differences(base, head, PLANNED)
                self.assertEqual(coverage["probes"], sum(coverage[name] for name in scan.CLASSES), coverage)
                self.assertEqual(list(publish.COVERAGE), list(coverage))
        for name, rows, expected in MERGED:
            with self.subTest(name):
                self.assertEqual(sorted(expected), sorted(written(rows, publish.known(MORE))))
        with self.subTest("every list is sorted: the same rows in another order make the same file"):
            self.assertEqual(FILE, publish.text({name: list(reversed(rows)) if isinstance(rows, list) else rows for name, rows in ROWS.items()}, publish.known(CATALOGUE, LISTED)))

    def test_the_same_bytes_whatever_the_order_of_a_set(self):
        told = []
        for seed in ("1", "2", "3"):
            done = subprocess.run([sys.executable, "-B", "-c", "import sys, test_result_file as t; sys.stdout.write(t.sample())"], cwd=HERE, capture_output=True,
                                  env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONIOENCODING": "utf-8"}, check=True)
            told.append(done.stdout.decode("utf-8").replace("\r\n", "\n"))
        self.assertEqual({sample()}, set(told))
        for name in scan.LISTS:
            self.assertIn(f"\n{name}:\n  - ", told[0], "the sample has a row in every list")

    def test_a_file_that_is_no_result(self):
        # (what is wrong with the file, its text or None for no file, the run it is read for)
        for name, text, run in (
                ("there is none", None, "r1"),
                ("it is empty", "", "r1"),
                ("it was cut before its last line", CLEAN[:-len("complete: true\n")], "r1"),
                ("it was cut in the middle of a line", CLEAN[:90], "r1"),
                ("it was cut in the middle of its last line", CLEAN[:-5], "r1"),
                ("it is of another run", CLEAN, "r2"),
                ("it names no run", CLEAN.replace('"run": "r1", ', ""), "r1"),
                ("its result is no result", CLEAN.replace('"clean"', '"fine"'), "r1"),
                ("it has a line that is not of a result", CLEAN.replace("broken: []", "broken: []\nfixed: []"), "r1"),
                ("it lacks a list", CLEAN.replace("lost_fields: []\n", ""), "r1"),
                ("a row of it is not JSON", CLEAN.replace("broken: []", "broken:\n  - {code: value-changed}"), "r1"),
                ("its first line is another", CLEAN.replace("# Release scan", "# Another scan"), "r1"),
                ("a code of it is of another list", FILE.replace('"code": "row-lost"', '"code": "value-changed"'), "77-1"),
                ("a word of it is in no list", FILE.replace('"actual": "refusal"', '"actual": "refused"'), "77-1"),
                ("a key of a row of it is of no row", FILE.replace('"param": "nameFilter"', '"parameter": "nameFilter"'), "77-1"),
                ("a number of it is none", FILE.replace('"lost": 1', '"lost": "one"'), "77-1"),
                ("its coverage lacks a class", CLEAN.replace('"unobserved": 0, ', ""), "r1"),
                ("its scan has a key of no scan", CLEAN.replace('"attempts": 2', '"attempts": 2, "time": "now"'), "r1"),
                ("it is not text", b"\xff\xfe\x00", "r1")):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                file = Path(folder) / "result.yaml"
                if text is not None:
                    file.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
                self.assertIsNone(publish.read(file, run))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "deep" / "result.yaml"
            publish.write(file, FILE)
            self.assertEqual(FILE.encode("utf-8"), file.read_bytes(), "the line ends are the same on every machine")
            self.assertEqual([file.name], os.listdir(file.parent), "the file is put in its place whole: nothing else is left beside it")
            read = publish.read(file, "77-1")
            self.assertEqual(("problems", 2, 1, 1, 1, 2, 8), (read["scan"]["result"], *(len(read[name]) for name in scan.LISTS), read["coverage"]["probes"]))
            self.assertEqual(read, publish.read(file), "a reader that asks for no run takes the file of any")

    def test_the_result_says_incomplete_from_the_first_moment(self):
        with tempfile.TemporaryDirectory() as folder:
            out, seen_then = Path(folder) / "result.yaml", []

            def identity(*given: object) -> dict:
                seen_then.append(out.read_text(encoding="utf-8"))
                raise KeyboardInterrupt  # the machine goes away

            (Path(folder) / "probes.json").write_text(json.dumps({"probes": PROBES}), encoding="utf-8")
            argv = ["--edt", str(FAKE), "--head", folder, "--record", str(Path(folder) / "kept.json"), "--head-name", "c0ffee", "--run", "r1",
                    "--probes", str(Path(folder) / "probes.json"), "--out", str(out), "--cache", str(Path(folder) / "cache")]
            with unittest.mock.patch.object(collect, "identity", identity), self.assertRaises(KeyboardInterrupt):
                scan.main(argv)
            self.assertEqual(seen_then, [out.read_text(encoding="utf-8")], "nothing finished the run: the file still says what it said before anything was set up")
            read = publish.read(out, "r1")
            self.assertEqual(("incomplete", [{"code": "not-finished"}], 3, 3), (read["scan"]["result"], read["not_checked"], read["coverage"]["probes"], read["coverage"]["not_compared"]))
            self.assertEqual(("c0ffee", "c0ffee", "c0ffee"), tuple(read["scan"][name] for name in ("base", "head", "built")), "a build that is kept is named by its commit")

    def test_a_result_is_written_by_the_oldest_python_the_scan_runs_on(self):
        def write_text(path: Path, data: str, encoding: object = None, errors: object = None) -> None:  # Path.write_text of Python 3.9: `newline` came with 3.10
            with open(path, "w", encoding=encoding, errors=errors) as out:  # type: ignore[call-overload]
                out.write(data)

        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(Path, "write_text", write_text):
            file = Path(folder) / "result.yaml"
            publish.write(file, FILE)
            self.assertEqual(FILE.encode(), file.read_bytes(), "the same bytes on every system: no line end is rewritten")
            self.assertEqual(["result.yaml"], os.listdir(folder), "and nothing beside the file")

    def test_a_wrong_option(self):
        # (what is wrong, the options)
        for name, options in (
                ("an option the scan does not have", ["--head", "x", "--base", "y", "--nope"]),
                ("no build to scan", ["--base", "y"]),
                ("nothing to compare with", ["--head", "x"]),
                ("an observation to keep without the commit it is of", ["--head", "x", "--record", "kept.json"]),
                ("a kept observation without the commit to compare with", ["--head", "x", "--saved-base", "kept.json"]),
                ("a commit that is named by a path", ["--head", "x", "--base", "y", "--head-name", "../../etc/passwd"]),
                ("a commit that is named by a sentence", ["--head", "x", "--base", "y", "--base-name", "the one before"]),
                ("a build that is named by a path", ["--head", "x", "--base", "y", "--built", "C:\\Users\\me"]),
                ("a run that is named by a line of YAML", ["--head", "x", "--base", "y", "--run", "1\ncomplete: true"])):
            with self.subTest(name), contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit) as ended:
                scan.main(options)
            self.assertEqual(4, ended.exception.code, "a wrong option is not taken for a result of a scan: argparse alone would end with 2")
            self.assertIn("error:", said.getvalue())


@needs_launcher
class TheResultOfAScan(unittest.TestCase):
    def test_the_result_of_a_scan(self):
        changed = build(calls={"alpha": answer({"n": 2})})
        with self.subTest("a build against itself"), Stand() as stand:
            run = stand.scan(build(), build(), "--head-name", "c0ffee", "--base-name", "b0", "--run", "r1")
            self.assertEqual((0, CLEAN), (run.code, run.text))
        with self.subTest("a build that is kept"), Stand() as stand:
            run = stand.scan(build(), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", "--run", "r1")
            self.assertEqual((0, "recorded", {"base": "c0ffee", "head": "c0ffee", "result": "recorded", "built": "c0ffee", "run": "r1", "attempts": 1}), (run.code, run.result, run.document["scan"]))
            self.assertEqual(3, run.coverage["not_compared"], "nothing was compared")
        with self.subTest("a build that changed an answer"), Stand() as stand:
            run = stand.scan(changed, build(), "--head-name", "4ead", "--base-name", "b0", "--built", "3e63e")
            self.assertEqual((1, "problems"), (run.code, run.result))
            self.assertEqual(["base", "head", "result", "built", "run", "baseline", "attempts"], list(run.document["scan"]))
            self.assertIn('  - {"id": "alpha.count", "tool": "alpha", "code": "value-changed", "field": "/~%s", "count": 1}\n' % digest("n"), run.text)
            self.assertEqual(3, sum(run.coverage[name] for name in scan.CLASSES))
        with self.subTest("an attempt that failed once changes nothing, whichever side it was of"), Stand() as stand:
            run = stand.scan(build({"start": "die"}), build({"start": "die"}))
            self.assertEqual((0, "clean", ["not_assessed: retried base server-not-started $start $start", "not_assessed: retried head server-not-started $start $start"]),
                             (run.code, run.result, run.lines))
        with self.subTest("the scan stops: nothing was compared"), Stand() as stand:
            stand.box.mkdir()  # something stands where the attempts are to run
            run = stand.scan(build(), build(), limits=dataclasses.replace(LIMITS, free=0.2))
            self.assertEqual((3, "incomplete", ["not_checked: workspace-busy"], publish.uncompared(3)), (run.code, run.result, run.lines, run.coverage))
        with self.subTest("a build that cannot be set up: nothing was compared"), Stand() as stand:
            run = stand.scan(build(), build(), "--head", str(stand.root / "no such build"))
            self.assertEqual((3, "incomplete", ["not_checked: build-not-found"], publish.uncompared(3)), (run.code, run.result, run.lines, run.coverage))
        with self.subTest("the scanner itself fails"), Stand() as stand:
            with unittest.mock.patch.object(scan, "differences", side_effect=ZeroDivisionError("the text of an error names /home/ci/secret")):
                run = stand.scan(build(), build())
            self.assertEqual((4, "incomplete", ["not_checked: scanner-failed"], 3), (run.code, run.result, run.lines, run.coverage["not_compared"]))
            self.assertNotIn("secret", run.said + run.text)


if __name__ == "__main__":
    unittest.main()
