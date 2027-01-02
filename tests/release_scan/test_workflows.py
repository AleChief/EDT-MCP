"""What the workflows that run the release scan promise, read in their text: the scan keeps to the standard library.

The scan is advisory: no step of it can turn a check red, a result is there before anything is set up and is shown
whatever happened, the token is in no step that runs code of the pull request, only the result and the kept
observation are uploaded, and the scanner installs the EDT the e2e gate installs."""

from __future__ import annotations

import contextlib
import io
import re
import unittest
from pathlib import Path

import ci
import scan
from scanner import release

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
GATE, MANUAL = "e2e-tests.yml", "release-scan.yml"
BOTH = (GATE, MANUAL)
OPTION = re.compile(r"(?<![\w-])--[a-z][a-z-]*")


def text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def job(name: str, which: str = "scan") -> str:
    """The text of one job of a workflow."""
    found = re.search(rf"^  {which}:\n((?:    .*\n|\s*\n)+)", text(name) + "\n", re.M)
    assert found, f"{name} has no job {which}"
    return found[1]


def steps(name: str, which: str = "scan") -> list:
    """The steps of a job, each without its comments."""
    body = re.sub(r"(?m)^ *#.*\n", "", job(name, which).split("    steps:\n", 1)[1])
    return ["      - " + step for step in re.split(r"(?m)^      - ", body) if step.strip()]


def taken(parser: object) -> set:
    """The options a command takes, as its own help names them."""
    with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.suppress(SystemExit):
        parser(["--help"])  # type: ignore[operator]
    return set(OPTION.findall(said.getvalue()))


class Workflows(unittest.TestCase):
    def test_no_step_can_turn_a_check_red(self):
        for name in BOTH:
            found = steps(name)
            self.assertGreater(len(found), 10)
            for step in found:
                with self.subTest(workflow=name, step=step.splitlines()[0]):
                    self.assertIn("\n        continue-on-error: true\n", step)
        self.assertRegex(job(GATE), r"(?m)^    continue-on-error: true$", "the job too: a step that is cancelled fails its job")
        scanning = [step for name in BOTH for step in steps(name) if "scan.py" in step]
        self.assertEqual(2, len(scanning))
        for step in scanning:
            self.assertIn("set +e", step, "the step runs under bash -e: a finding is an exit code, and must not end the step as a failure")
            self.assertRegex(step, r"\n          exit 0\n")

    def test_the_result_is_there_before_the_setup_and_shown_whatever_happened(self):
        for name in BOTH:
            with self.subTest(name):
                found = steps(name)
                self.assertIn("actions/checkout", found[0])
                begin = next(number for number, step in enumerate(found) if "ci.py begin" in step)
                self.assertEqual([step for step in found[1:begin + 1] if "GH_TOKEN" not in step], [found[begin]],
                                 "before anything is set up: only the checkout and the step with the token come first")
                finish = next(number for number, step in enumerate(found) if "ci.py finish" in step)
                upload = next(number for number, step in enumerate(found) if "id: upload" in step)
                self.assertLess(finish, upload, "finish may write the result anew")
                for step in (found[finish], found[upload], found[-1]):
                    self.assertIn("if: always()", step)
                self.assertIn("steps.tests.outcome", found[finish], "a scanner that fails its own tests proves nothing")
                self.assertIn("if-no-files-found: error", found[upload])
                self.assertIn("steps.upload.outcome == 'failure'", found[-1], "a result that was not uploaded is told")
                self.assertTrue(any("unittest discover -s tests/release_scan" in step and "id: tests" in step for step in found))

    def test_only_the_result_and_the_kept_observation_are_uploaded(self):
        for name in BOTH:
            with self.subTest(name):
                uploads = [step for step in steps(name) if "actions/upload-artifact" in step]
                paths = [re.search(r"(?m)^          path: (.+)$", step)[1] for step in uploads]  # type: ignore[index]
                self.assertEqual(["${{ env.RESULT }}", *(["release-scan-baseline/observation.json"] if name == GATE else [])], paths)
                self.assertNotIn("--evidence", job(name), "what the attempts wrote stays on the machine: it is not filtered")
                self.assertNotIn("secrets.", job(name))
        kept = next(step for step in steps(GATE) if "name: release-scan-baseline" in step)
        self.assertRegex(kept, r"(?m)^          retention-days: 14$", "a pull request compares with it for two weeks; after that the master build is scanned")

    def test_the_rights_of_a_job_and_the_one_step_that_holds_its_token(self):
        self.assertRegex(job(GATE), r"(?m)^    permissions:\n      contents: read\n      actions: read.*\n(?!      )")
        self.assertRegex(text(MANUAL), r"(?m)^permissions:\n  contents: read\n(?!  )")
        self.assertNotIn("permissions:", job(MANUAL), "the manual run takes no more than the workflow gives")
        self.assertNotIn("github.token", text(MANUAL))
        self.assertNotIn("GH_TOKEN", text(MANUAL))
        held = [step for step in steps(GATE) if "github.token" in step or "GH_TOKEN" in step]
        self.assertEqual(1, len(held), "one step holds the token")
        script = held[0].split("        run: |\n", 1)[1]
        self.assertNotIn("uses:", held[0])
        called = set(re.findall(r"(?m)^ +(?:\w+=\$\()?([\w\[]+)", script)) | set(re.findall(r"\$\(([\w.-]+)", script))
        self.assertEqual({"set", "echo", "if", "else", "fi", "git", "gh", "basename"}, called, "it runs gh and git alone: nothing of the checkout")
        for word in ("python", "tests/", ".github/", "./", "eval", "source "):
            self.assertNotIn(word, script)
        for step in steps(GATE)[:steps(GATE).index(held[0])]:
            # Such a step could write into $GITHUB_ENV or $GITHUB_PATH what the step with the token then runs.
            with self.subTest(before=step.splitlines()[0]):
                self.assertNotRegex(step, r"(?m)^        run:", "no step before it runs a command")
                self.assertNotRegex(step, r"(?m)^        uses: \./", "no step before it is an action of the checkout")
        for name in BOTH:
            for step in steps(name):
                if "actions/checkout" in step:
                    self.assertIn("persist-credentials: false", step)

    def test_the_commands_of_the_workflows_are_commands_of_the_scan(self):
        """An option a workflow gives is one the command takes: a wrong one would end every run as `incomplete`."""
        for name in BOTH:
            for step in steps(name):
                for command, parser in (("scan.py", scan.parsed), ("ci.py", ci.parsed)):
                    if f"tests/release_scan/{command}" in step:
                        with self.subTest(workflow=name, step=step.splitlines()[0]):
                            self.assertLessEqual(set(OPTION.findall(step)), taken(parser))
        self.assertLess({"--record", "--saved-base", "--base", "--built", "--budget"}, taken(scan.parsed), "the help of a command names its options")

    def test_the_scanner_installs_the_edt_of_the_e2e_gate(self):
        source = text(GATE)
        env = dict(re.findall(r'(?m)^  ([A-Z0-9_]+): "([^"]+)"$', source))
        inputs = dict(re.findall(r"(?m)^      ([a-z0-9-]+):\n(?:        .*\n)*?        default: \"([^\"]+)\"$", source))
        self.assertEqual(release.IUS, ["com._1c.g5.v8.dt.feature.feature.group",
                                       *(env[key] for key in ("PLATFORM_SUPPORT_IU", "PROFILING_IU", "BSL_EXTENSION_IU", "EXTENSION_IU", "BP_SCHEME_IU", "V8CODESTYLE_IU", "THIRDPARTY_IU"))])
        self.assertEqual(release.repos("2026.2")[0], env["EDT_P2"].replace("${{ inputs.edt }}", "2026.2"))
        self.assertEqual(release.repos("2026.2")[1:], [inputs["eclipse-p2"], env["ORBIT_P2"], inputs["orbit-simrel-p2"]])
        self.assertEqual(release.ECLIPSE, inputs["eclipse-archive"])

    def test_the_gate_and_the_scan_restore_one_edt_base(self):
        key = 'key="$(bash "$GITHUB_WORKSPACE/.github/scripts/edt-base-key.sh" "${{ inputs.edt }}")"'
        self.assertEqual(2, text(GATE).count(key), "the shards and the scan compute the key with one script")
        self.assertNotIn("actions/cache/save", job(GATE), "the scan restores the base and never saves it: the shards do")
        self.assertIn('".github/scripts/edt-base-key.sh"', text("e2e-2027.1-languagetool.yml"), "a change of the key runs the gate with the variant too")

    def test_the_manual_run_names_both_builds(self):
        source = text(MANUAL)
        self.assertRegex(source, r"(?m)^on:\n  workflow_dispatch:\n")
        for name in ("head", "base"):
            self.assertRegex(source, rf"(?m)^      {name}:\n        description: .*\n        required: true$")
        self.assertRegex(source, r"(?m)^          ref: master$", "the build called master is built of master, whatever branch the run was started from")

    def test_the_tests_of_the_scanner_do_not_gate_the_build(self):
        """They run in the job of the scan and, for every pull request, in a job of their own of the Build workflow
        that cannot fail: a scanner that fails its own tests makes its result incomplete, it does not stop a merge."""
        self.assertNotIn("release_scan", job("build.yml", "build"), "not in the job that gates a pull request")
        own = steps("build.yml", "release-scan-tests")
        running = [step for step in own if "unittest discover -s tests/release_scan" in step]
        self.assertEqual(1, len(running))
        self.assertIn("\n        continue-on-error: true\n", running[0])
        self.assertIn("::warning", own[-1], "a failure is told as a warning")
        self.assertRegex(job("build.yml", "release-scan-tests"), r"(?m)^    permissions:\n      contents: read\n(?!      )")


if __name__ == "__main__":
    unittest.main()
