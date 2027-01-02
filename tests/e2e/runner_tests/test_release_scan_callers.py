"""Every workflow that calls the e2e gate grants what the release scan job of the gate asks for.

GitHub checks the permissions of a job of a called workflow against its caller's before the job's `if:` is looked at:
a caller that grants less does not start at all, with the scan switched off as well. The scan itself is advisory; a
caller that cannot start is not, so this check runs with the blocking runner tests."""

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
GATE = "e2e-tests.yml"
LEVELS = {"none": 0, "read": 1, "write": 2}


def permissions(block: str, indent: str) -> dict:
    """The permissions a workflow (indent '') or a job (indent '    ') states."""
    found = re.search(rf"^{indent}permissions:\n((?:{indent}  \S.*\n)+)", block, re.MULTILINE)
    return dict(re.findall(r"^\s+([\w-]+):\s*([\w-]+)", found[1], re.MULTILINE)) if found else {}


class ReleaseScanCallersTest(unittest.TestCase):
    def test_every_caller_of_the_e2e_gate_grants_what_the_scan_job_asks_for(self):
        gate = (WORKFLOWS / GATE).read_text(encoding="utf-8")
        job = re.search(r"^  scan:\n((?:    .*\n|\s*\n)+)", gate, re.MULTILINE)
        self.assertIsNotNone(job, "the e2e gate has a job named scan")
        asked = permissions(job[1], "    ")
        self.assertEqual({"contents": "read", "actions": "read"}, asked, "the scan job reads the repository and the artifacts of a master run, and writes nothing")
        callers = [file for file in sorted(WORKFLOWS.glob("*.yml")) if f"uses: ./.github/workflows/{GATE}" in file.read_text(encoding="utf-8")]
        self.assertGreaterEqual(len(callers), 3, "the gate is called once for each EDT and once with LanguageTool")
        for file in callers:
            granted = permissions(file.read_text(encoding="utf-8"), "")
            for scope, level in asked.items():
                with self.subTest(caller=file.name, scope=scope):
                    self.assertGreaterEqual(LEVELS[granted.get(scope, "none")], LEVELS[level], f"{file.name} must grant `{scope}: {level}`, or it does not start")

    def test_the_scan_runs_where_one_caller_asks_for_it(self):
        gate = (WORKFLOWS / GATE).read_text(encoding="utf-8")
        self.assertTrue(re.search(r"(?m)^      scan:\n(?:        .*\n)*?        default: false\n", gate), "a caller that does not ask gets no scan")
        self.assertTrue(re.search(r"(?m)^  scan:\n(?:    .*\n)*?    if: inputs\.scan\n", gate), "the job runs only when it is asked for")
        asking = [file.name for file in sorted(WORKFLOWS.glob("*.yml")) if re.search(r"(?m)^      scan: true$", file.read_text(encoding="utf-8"))]
        self.assertEqual(["e2e-2026.2.yml"], asking)


if __name__ == "__main__":
    unittest.main()
