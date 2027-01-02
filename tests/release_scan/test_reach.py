"""Three lists that are kept in step with the code, and the README with them.

The codes. Every code a result can carry, in every list it can stand in, is reached by one test, and that test names
it. A code without a test, a test that is gone and a code that is in two tests fail here.

The rules. The scan was designed as numbered rules, and every rule is checked by one test. The letters of a number
say what the rule is about:

    G   every difference is named; T, what may differ without a row: a closed list
    CL  the catalogue of probes              OC  how a call ends
    JS  the JSON of the structured content   KB, RM  the kinds of the content and the remainder
    FX  side effects and the fixture         CT  the contract
    RC  the folder and the port              AT  attempts and the confirmation
    BV, MR  a kept baseline, a manual run    YM  the result file
    SF  what the scan may do                 ST, RD  a workspace that is quiet, a server that is ready
    L   the known limits of the README       R24, R26, R51 and #1720: carried over from the review of the first scan

The words. Every word the scan can write is in scanner.publish, and scanner.publish holds no word that nothing writes.
"""

from __future__ import annotations

import ast
import re
import tempfile
import unittest
from pathlib import Path

import scan
import test_known_limits
from scanner import collect, contract, publish, record
from scanner.e2e import SUITE

HERE = Path(__file__).resolve().parent
# The test, and the codes it reaches by the list they stand in. A test is a file and the function of its name.
REACHED = {
    "test_how_a_call_ends": {"broken": ("outcome-changed",)},
    "test_json_nodes": {"broken": ("type-changed", "value-changed"), "lost_fields": ("key-lost",), "not_assessed": ("added",)},
    "test_rows_and_order": {"broken": ("order-changed",), "lost_fields": ("row-lost",)},
    "test_the_remainder": {"broken": ("shape-changed",), "not_assessed": ("changed",)},
    "test_side_effects": {"broken": ("files-written", "error-logged")},
    "test_contract_classes": {"contract_changes": (*contract.KINDS, "changed")},
    "test_the_box_and_the_port": {"not_checked": ("workspace-busy",)},
    "test_an_attempt_and_its_stops": {"not_checked": ("time-budget", "scanner-failed", "not-our-server", "server-not-ready", "schema-not-supported")},
    "test_a_failed_attempt_is_repeated_once": {"not_checked": ("not-reached",), "not_assessed": ("retried",)},
    "test_confirmation": {"not_checked": ("not-confirmed", "unstable-on-base", "not-repeated")},
    "test_a_baseline_is_refused": {"not_checked": ("baseline-missing", "bundles-mismatch")},
    "test_result_file": {"not_checked": ("not-finished",)},
    "test_the_gate": {"not_checked": ("call-not-read-only",)},
    "test_builds": {"not_checked": ("build-not-found", "release-not-downloaded", "release-checksum-mismatch", "edt-not-given", "edt-not-installed", "edt-not-supported",
                                    "plugin-not-installed")},
    "test_ci_decisions": {"not_checked": ("scanner-tests-failed",)},
}
# (the rules, the file of their test, the test)
RULES = [
    ("G1 G2 T1 T2 T3 T4 T5", "test_every_difference_is_named", "test_every_difference_is_named"),
    ("G3", "test_canon", "test_canonical_form"),
    ("G4", "test_volatile", "test_volatile"),
    ("CL1", "test_catalogue", "test_a_catalogue_is_refused"),
    ("OC1 OC2", "test_how_a_call_ends", "test_how_a_call_ends"),
    ("JS1 JS2 JS7", "test_json_nodes", "test_json_nodes"),
    ("JS3 JS4 JS5 JS6", "test_rows_and_order", "test_rows_and_order"),
    ("KB1 RM1 RM2 T6 T7", "test_the_remainder", "test_the_remainder"),
    ("T8", "test_catalogue", "test_the_catalogue_of_the_scan"),
    ("FX1 FX2 FX3", "test_side_effects", "test_side_effects"),
    ("FX4", "test_fixture", "test_two_runs_of_the_generator_write_the_same_bytes"),
    ("CT1 CT2 CT3 CT4", "test_contract_nodes", "test_contract_nodes"),
    ("CT5 CT6 CT7", "test_contract_classes", "test_contract_classes"),
    ("RC1", "test_the_box_and_the_port", "test_the_box_and_the_port"),
    ("AT1 AT3 SF2 SF3 ST1", "test_an_attempt_and_its_stops", "test_an_attempt_and_its_stops"),
    ("RD1", "test_an_attempt_and_its_stops", "test_an_answer_the_server_gives_before_it_is_ready_is_no_observation"),
    ("AT2", "test_a_failed_attempt_is_repeated_once", "test_a_failed_attempt_is_repeated_once"),
    ("AT4 AT5", "test_confirmation", "test_confirmation"),
    ("BV1 BV2 MR1", "test_a_baseline_is_refused", "test_a_baseline_is_refused"),
    ("YM1 YM2 YM3 YM4 YM5", "test_result_file", "test_result_file"),
    ("YM6", "test_nothing_the_server_said_leaves_the_machine", "test_nothing_the_server_said_leaves_the_machine"),
    ("SF1", "test_the_gate", "test_the_gate"),
    ("SF4", "test_workflows", "test_the_rights_of_a_job_and_the_one_step_that_holds_its_token"),
    ("R24", "test_builds", "test_builds"),
    ("R26", "test_deadlines", "test_deadlines"),
    ("R51", "test_ci_decisions", "test_ci_decisions"),
    ("#1720", "test_issue_1720", "test_issue_1720_pairs_are_never_silent"),
    (" ".join(f"L{number}" for number in range(1, 14)), "test_known_limits", "test_known_limits"),
]
# How many rules there are under each letter.
NUMBERED = {"G": 4, "T": 8, "CL": 1, "OC": 2, "JS": 7, "KB": 1, "RM": 2, "FX": 4, "CT": 7, "RC": 1, "AT": 5, "BV": 2, "MR": 1, "YM": 6, "SF": 4, "ST": 1, "RD": 1, "L": 13}
CARRIED = ("R24", "R26", "R51", "#1720")
SOURCES = [HERE / "scan.py", HERE / "observe.py", HERE / "ci.py", *sorted((HERE / "scanner").glob("*.py"))]
WORD = re.compile(r"[a-z]+(?:-[a-z]+)+")  # the form every code has
NO_WORDS = {"release-scan-box", "release-scan", "xvfb-run"}  # of that form and not written into a result: two folders and a program


def strings(file: Path) -> set:
    """The strings of a Python file, without its docstrings."""
    tree = ast.parse(file.read_text(encoding="utf-8"))
    documented = [node.body[0].value for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body and isinstance(node.body[0], ast.Expr)]
    return {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and not any(node is doc for doc in documented)}


def tests(module: str) -> set:
    """The tests a file of this folder holds."""
    tree = ast.parse((HERE / f"{module}.py").read_text(encoding="utf-8"))
    return {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")}


def call_outcomes() -> tuple:
    """How a call ends, as the e2e harness names it. The harness is read, not imported: it takes its address from the environment."""
    tree = ast.parse((SUITE / "harness.py").read_text(encoding="utf-8"))
    return next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CALL_OUTCOMES")


def readme() -> str:
    return (HERE / "README.md").read_text(encoding="utf-8")


class Reach(unittest.TestCase):
    def test_every_code_is_reached_by_one_test(self):
        reached: dict = {name: [] for name in publish.LISTS}
        for test, codes in REACHED.items():
            self.assertIn(test, tests(test), f"{test}.py holds the test of its name")
            said = strings(HERE / f"{test}.py")
            for name, found in codes.items():
                reached[name] += found
                for code in found:
                    self.assertTrue(any(re.search(rf"(?<![\w-]){re.escape(code)}(?![\w-])", text) for text in said), f"{test} names {code}")
        for name in publish.LISTS:
            self.assertEqual(sorted(publish.IN[name]), sorted(reached[name]), f"every code under {name} is in one test, and in one only")
        self.assertEqual(len(publish.CODES), len({code for name in publish.LISTS for code in publish.IN[name]}))

    def test_every_rule_has_one_test(self):
        named = [rule for rules, _, _ in RULES for rule in rules.split()]
        self.assertEqual(len(named), len(set(named)), "a rule is in one row")
        self.assertEqual({f"{letters}{number}" for letters, count in NUMBERED.items() for number in range(1, count + 1)} | set(CARRIED), set(named))
        for rules, module, test in RULES:
            self.assertIn(test, tests(module), f"{rules}: {module}.py holds {test}")
        self.assertEqual(NUMBERED["L"], len(test_known_limits.KNOWN), "a limit of the README is a rule with a row of its own")

    def test_every_word_the_scan_can_write_is_in_the_lists(self):
        self.assertEqual(len(publish.WORDS), len(set(publish.WORDS)), "a word is in one list")
        self.assertEqual(set(publish.OUTCOMES), set(record.OUTCOMES) | set(call_outcomes()), "how a call ends: the words of the harness and the one of the scan")
        self.assertEqual(publish.STARTS, record.STARTS)
        self.assertLessEqual(set(collect.STARTS.values()), set(publish.STARTS[1:]))
        self.assertEqual(set(publish.TYPES), {name for _, name in record.TYPES})
        self.assertEqual(publish.IN["contract_changes"], (*contract.KINDS, "changed"))
        self.assertLessEqual({*collect.STOPS, *collect.UNRECORDED.values()}, set(publish.IN["not_checked"]))
        self.assertEqual(set(publish.RESULTS), set(scan.EXIT))
        self.assertLessEqual(set(publish.REASONS), set(publish.WORDS))
        written = {file.name: strings(file) for file in SOURCES}
        like_a_code = {text for said in written.values() for text in said if WORD.fullmatch(text)}
        self.assertEqual(NO_WORDS, like_a_code - set(publish.WORDS), "a word of the form of a code is in the lists, or it is named here as no word")
        elsewhere = {text for name, said in written.items() if name != "publish.py" for text in said} | set(call_outcomes())
        self.assertEqual([], [word for word in publish.WORDS if word not in elsewhere], "the lists hold no word that nothing writes")

    def test_the_readme_explains_every_word(self):
        explained: dict = {name: [] for name in publish.LISTS}
        under = None
        for line in readme().splitlines():
            under = (re.match(r"Under `(\w+)`", line) or [None, None if line.startswith("#") else under])[1]
            code = re.match(r"\| `([a-z-]+)` \|", line)
            if under and code:
                explained[under].append(code[1])
        for name in publish.LISTS:
            self.assertEqual(sorted(publish.IN[name]), sorted(explained[name]), f"the codes under {name}, each with its meaning")
        quoted = set(re.findall(r"`([^`\n]+)`", readme()))
        self.assertEqual([], [word for word in publish.WORDS if word not in quoted], "every word a result can hold is in the README")
        self.assertEqual([], [key for key in (*publish.SCAN, *publish.LISTS, *publish.COVERAGE, *(key for keys in publish.KEYS.values() for key in keys)) if key not in quoted],
                         "and every key")
        for result, code in scan.EXIT.items():
            self.assertRegex(readme(), rf"(?m)^\| `{result}` \| .* \| {code} \|$", "the exit code of a result")

    def test_the_example_of_the_readme_is_a_result(self):
        example = re.search(r"```yaml\n(.*?)```", readme(), re.S)
        self.assertTrue(example, "the README shows a result")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "result.yaml"
            file.write_text(example[1], encoding="utf-8", newline="\n")  # type: ignore[index]
            read = publish.read(file)
        self.assertIsNotNone(read, "the scan reads the example as a result of its own")
        self.assertEqual(sum(read["coverage"][name] for name in publish.COVERAGE[1:]), read["coverage"]["probes"])  # type: ignore[index]
        self.assertTrue(all(read[name] for name in publish.LISTS), "with a row in every list")  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
