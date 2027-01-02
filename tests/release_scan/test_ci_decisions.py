"""What the two ends of a scan in a workflow make of a result: ci.py begin before anything is set up, ci.py finish
last. The result a job shows is the one its own scan finished; any other file is `incomplete`. finish never fails a
job and warns for every result that is not `clean` or `recorded`. The numbers a workflow gives the scan fit: its
budget ends before its step does."""

from __future__ import annotations

import contextlib
import io
import os
import re
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import ci
import scan
from scanner import catalogue, publish
from scanner.limits import Limits
from test_result_file import CATALOGUE, CLEAN, FILE, LISTED
from test_workflows import GATE, MANUAL, job, steps

NAMES = ["--head-name", "4ead", "--base-name", "b0b0", "--built", "3e63e"]
EMPTY = dict.fromkeys(publish.LISTS, [])
WARNING = "::warning title=Release scan::"


def result(word: str, run: str = "77-1", **rows: list) -> str:
    """The file of a scan that ended with this result."""
    told = {"base": "b0b0", "head": "4ead", "result": word, "built": "3e63e", "run": run, "baseline": "kept", "attempts": 2}
    return publish.text({"scan": told, **EMPTY, **rows, "coverage": {**publish.uncompared(8), "not_compared": 0, "outcome_only": 8}}, publish.known(CATALOGUE, LISTED))


RETRIED = {"code": "retried", "side": "head", "reason": "no-answer", "tool": "get_project_errors", "id": "get_project_errors.objects"}
UNFINISHED = """\
# Release scan: tests/release_scan/README.md
scan: {"base": "b0b0", "head": "4ead", "result": "incomplete", "built": "3e63e", "run": "77-1", "attempts": 0}
broken: []
lost_fields: []
contract_changes: []
not_checked:
  - {"code": "%s"}
not_assessed: []
coverage: {"probes": %d, "data": 0, "outcome_only": 0, "unobserved": 0, "not_offered": 0, "not_compared": %d}
complete: true
"""
# (the result the scan left, its exit code; the result after finish, whether finish warns)
ENDED = [
    ("clean", 0, "clean", False),
    ("recorded", 0, "recorded", False),
    ("problems", 1, "problems", True),
    ("incomplete", 3, "incomplete", True),
    ("the scanner failed", 4, "incomplete", True),
]
FILES = {
    "clean": CLEAN.replace('"run": "r1"', '"run": "77-1"'),
    "recorded": result("recorded"),
    "problems": FILE,
    "incomplete": result("incomplete", not_checked=[{"code": "time-budget"}]),
    "the scanner failed": result("incomplete", not_checked=[{"code": "scanner-failed"}]),
}
# (what is wrong with the file, its text or None for no file)
UNTRUSTED = [
    ("there is no file", None),
    ("the file is of another run", result("clean", run="77-2")),
    ("the file of the run before it, which ended clean", result("clean", run="76-1")),
    ("the file was cut short", FILE[:len(FILE) // 2]),
    ("the file lacks its last line", FILE[:-len("complete: true\n")]),
    ("the file is not YAML of this scan", "result: clean\n"),
    ("a line of the file is damaged", FILE.replace('"tool": "list_modules", "expected"', '"tool": "list_modules" "expected"')),
    ("a word of the file is in no list", FILE.replace('"actual": "refusal"', '"actual": "/home/ci/secret"')),
    ("the file is not text", b"\x00\xff\xfe"),
]


class CiDecisions(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.out = Path(self.folder.name) / "release-scan" / "result.yaml"
        self.summary = Path(self.folder.name) / "summary.md"
        self.probes = len(catalogue.load(catalogue.FILE))

    def ci(self, end: str, *options: str, run: str = "77-1") -> tuple:
        """(the exit code, what was printed, the step summary, the result) of one end of a scan."""
        self.summary.write_text("", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as said, unittest.mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.summary)}):
            code = ci.main([end, "--out", str(self.out), "--run", run, *NAMES, *options])
        return code, said.getvalue(), self.summary.read_text(encoding="utf-8"), self.out.read_text(encoding="utf-8")

    def left(self, text: object) -> None:
        self.out.parent.mkdir(exist_ok=True)
        if text is None:
            self.out.unlink(missing_ok=True)
        else:
            self.out.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def test_ci_decisions(self):
        with self.subTest("begin: the result is there before anything is set up, and says that nothing is finished"):
            code, said, _, text = self.ci("begin")
            self.assertEqual((0, "", UNFINISHED % ("not-finished", self.probes, self.probes)), (code, said, text))
            self.assertEqual("incomplete", publish.read(self.out, "77-1")["scan"]["result"])
        for name, exit_code, expected, warns in ENDED:
            with self.subTest(f"the scan ends with {exit_code}: {name}"):
                self.assertEqual(exit_code, 4 if name == "the scanner failed" else scan.EXIT[expected])
                self.left(FILES[name])
                code, said, summary, text = self.ci("finish", "--tests", "success")
                self.assertEqual((0, FILES[name]), (code, text), "finish never fails the job and leaves the result of the scan as it is")
                self.assertEqual(warns, WARNING + expected in said)
                self.assertIn(f"### Release scan: {expected}\n", summary)
                self.assertIn(f"```yaml\n{text}```\n", summary, "the summary shows the file itself")
        for name, text in UNTRUSTED:
            with self.subTest(name):
                self.left(text)
                code, said, summary, after = self.ci("finish")
                self.assertEqual((0, UNFINISHED % ("not-finished", self.probes, self.probes)), (code, after))
                self.assertIn(WARNING + "incomplete (not_checked 1)", said)
                self.assertIn("### Release scan: incomplete\n", summary)
                self.assertNotIn("secret", said + summary)
        for name, outcome in (("failed", "failure"), ("were cancelled", "cancelled"), ("did not run", "skipped")):
            for before in ("clean", "problems"):
                with self.subTest(f"the tests of the scanner {name}: its {before} result proves nothing"):
                    self.left(FILES[before])
                    code, said, _, text = self.ci("finish", "--tests", outcome)
                    self.assertEqual((0, UNFINISHED % ("scanner-tests-failed", self.probes, self.probes)), (code, text))
                    self.assertIn(WARNING + "incomplete (not_checked 1)", said)
        with self.subTest("what a warning says: the result and the number of rows in each list that has any"):
            self.left(FILE)
            self.assertIn(WARNING + "problems (broken 2, lost_fields 1, contract_changes 1, not_checked 1): see result.yaml", self.ci("finish")[1])
        with self.subTest("an attempt that was repeated: a line of the summary for each, no warning, the result as it was"):
            twice = [{**RETRIED, "side": "base", "tool": "get_event_log", "id": f"get_event_log.{name}"} for name in ("limit", "severity")]
            self.left(result("clean", not_assessed=[RETRIED, *twice]))
            code, said, summary, text = self.ci("finish")
            self.assertEqual((0, "Release scan: clean\n"), (code, said))
            self.assertEqual(["- An attempt of `base` failed once (`no-answer` at `get_event_log.limit`) and was repeated.",
                              "- An attempt of `base` failed once (`no-answer` at `get_event_log.severity`) and was repeated.",
                              "- An attempt of `head` failed once (`no-answer` at `get_project_errors.objects`) and was repeated."],
                             [line.split(" This is not")[0] for line in summary.splitlines() if line.startswith("- ")])
        with self.subTest("a run that is named by what is no name of a run"), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.ci("begin", run="1\ncomplete: true")

    def test_the_numbers_a_workflow_gives_the_scan(self):
        """The budget of the scan ends before its step is stopped, and the step before its job is: the result is
        written by the scan, and the steps that show it still run."""
        self.assertEqual(4200, Limits().budget)
        for name in (GATE, MANUAL):
            with self.subTest(name):
                found = steps(name)
                scanning = next(step for step in found if "scan.py" in step)
                budget = [int(given) for given in re.findall(r"--budget (\d+)", scanning)]
                self.assertEqual(1, len(budget), "the step names its budget")
                limited = {step: int(re.search(r"(?m)^        timeout-minutes: (\d+)$", step)[1]) for step in found if "timeout-minutes" in step}  # type: ignore[index]
                whole = int(re.search(r"(?m)^    timeout-minutes: (\d+)$", job(name))[1])  # type: ignore[index]
                self.assertLess(budget[0] / 60 + 5, limited[scanning], "the scan ends by itself, with a result, before its step is stopped")
                testing = next(step for step in found if "id: tests" in step)
                self.assertEqual(15, limited.get(testing), "tests of the scanner that hang are stopped, and that is a failure of them: the result says so")
                self.assertLessEqual(sum(limited.values()) + 10, whole, "the step is stopped before the job is: the steps after it still run")
        self.assertIn("--budget 4200", job(GATE), "a pull request gets the budget the limits are made for")


if __name__ == "__main__":
    unittest.main()
