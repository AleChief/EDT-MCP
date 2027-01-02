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


def permissions(block: str, indent: str) -> object:
    """The permissions a workflow (indent '') or a job (indent '    ') states: the level of each scope it names, or
    the one level it gives every scope (`read-all`, `write-all`). None when it states none."""
    every = re.search(rf"^{indent}permissions:[ \t]*(read-all|write-all|\{{\}})[ \t]*(?:#.*)?$", block, re.MULTILINE)
    if every:
        return {} if every[1] == "{}" else every[1].split("-")[0]
    found = re.search(rf"^{indent}permissions:[ \t]*(?:#.*)?\n((?:{indent}  \S.*\n)+)", block, re.MULTILINE)
    return dict(re.findall(r"^\s+([\w-]+):\s*([\w-]+)", found[1], re.MULTILINE)) if found else None


def stated(block: str, indent: str) -> object:
    """permissions(), and an error when the block states permissions in a way it cannot read: taking that for none
    would put the permissions of the workflow in place of those of the job."""
    held = permissions(block, indent)
    if held is None and re.search(rf"^{indent}permissions:", block, re.MULTILINE):
        raise ValueError(f"permissions stated in a form this check does not read: {block.strip()[:80]!r}")
    return held


def granted(source: str) -> list:
    """What each job of a workflow that calls the gate may do. A job that states its permissions has those alone:
    what the workflow states is for the jobs that state none."""
    jobs = re.split(r"(?m)^  (?=[\w-]+:[ \t]*(?:#.*)?$)", source.split("\njobs:\n", 1)[1])
    calling = [body for body in jobs if f"uses: ./.github/workflows/{GATE}" in body]
    return [next((held for held in (stated(body, "    "), stated(source.split("\njobs:\n", 1)[0], "")) if held is not None), {}) for body in calling]


def level(held: object, scope: str) -> int:
    """How much of a scope permissions give: what they state for it, and nothing when they do not name it."""
    return LEVELS[held if isinstance(held, str) else held.get(scope, "none")]  # type: ignore[attr-defined]


CALLER = """\
name: A caller
on: [push]
%s
jobs:
  lint:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
      actions: read
    steps: []
  e2e:
%s    uses: ./.github/workflows/e2e-tests.yml
    with:
      edt: "2026.2"
"""
BOTH = "permissions:\n  contents: read\n  actions: read # a comment\n"
# (what a caller states, for the workflow and for the job that calls the gate; what that job may do: actions, contents)
STATED = [
    ("the workflow grants both and the job states nothing", BOTH, "", (1, 1)),
    ("the workflow grants both and the job states less: the job has what it states alone", BOTH, "    permissions:\n      contents: read\n", (0, 1)),
    ("the workflow grants less and the job states both", "permissions:\n  contents: read\n", "    permissions:\n      contents: write\n      actions: read\n", (1, 2)),
    ("the job states that it may do nothing", BOTH, "    permissions: {}\n", (0, 0)),
    ("the job may read everything", "permissions:\n  contents: read\n", "    permissions: read-all\n", (1, 1)),
    ("the workflow may write everything", "permissions: write-all # whatever\n", "", (2, 2)),
    ("neither states any: what the repository gives is not known here, and what another job states is not its", "", "", (0, 0)),
]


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
            calling = granted(file.read_text(encoding="utf-8"))
            self.assertTrue(calling, f"{file.name} has a job that calls the gate")
            for held in calling:
                for scope, wanted in asked.items():
                    with self.subTest(caller=file.name, scope=scope):
                        self.assertGreaterEqual(level(held, scope), LEVELS[wanted], f"{file.name} must grant `{scope}: {wanted}` to the job that calls the gate, or it does not start")

    def test_a_job_that_states_its_permissions_has_those_alone(self):
        for name, workflow, job, expected in STATED:
            with self.subTest(name):
                held = granted(CALLER % (workflow, job))
                self.assertEqual([expected], [(level(one, "actions"), level(one, "contents")) for one in held])

    def test_permissions_this_check_cannot_read_are_not_taken_for_none(self):
        for name, job in (("a mapping on one line", "    permissions: {contents: read}\n"),
                          ("scopes indented by four", "    permissions:\n        contents: read\n"),
                          ("an empty line first", "    permissions:\n\n      contents: read\n")):
            with self.subTest(name), self.assertRaises(ValueError):
                granted(CALLER % (BOTH, job))

    def test_the_scan_runs_where_one_caller_asks_for_it(self):
        gate = (WORKFLOWS / GATE).read_text(encoding="utf-8")
        self.assertTrue(re.search(r"(?m)^      scan:\n(?:        .*\n)*?        default: false\n", gate), "a caller that does not ask gets no scan")
        self.assertTrue(re.search(r"(?m)^  scan:\n(?:    .*\n)*?    if: inputs\.scan\n", gate), "the job runs only when it is asked for")
        asking = [file.name for file in sorted(WORKFLOWS.glob("*.yml")) if re.search(r"(?m)^      scan: true$", file.read_text(encoding="utf-8"))]
        self.assertEqual(["e2e-2026.2.yml"], asking)


if __name__ == "__main__":
    unittest.main()
