"""The Stop EDT steps end EDT itself and all it started, not only the xvfb-run script (issue #1679)."""

import os
from pathlib import Path
import shutil
import signal
import subprocess
import re
import tempfile
import time
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".github/scripts/stop-edt.sh"
# What xvfb-run does: it starts a display, runs its command as a child and cleans up when the command ends.
WRAPPER = """#!/bin/bash
cd "$(dirname "$0")"
sleep 300 &
echo $! >> pids
trap "kill $!; touch cleaned" EXIT
./launcher
"""
LAUNCHER = """#!/bin/bash
./java 300 &
echo $! >> pids
[ -n "$(head -c 2 java | grep '#!')" ] || touch ready
wait
"""


def alive(pid):
    state = Path("/proc/%d/stat" % pid)
    return state.exists() and state.read_text().rsplit(")", 1)[1].split()[0] != "Z"


@unittest.skipUnless(Path("/proc/self/stat").exists() and shutil.which("pgrep"), "the script runs on the Linux runners")
class StopEdtTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def start(self, java):
        """A stand-in for `xvfb-run ... eclipse ...`; the JVM is a program with that name."""
        for name, text in {"xvfb-run": WRAPPER, "launcher": LAUNCHER, "java": java}.items():
            (self.folder / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            (self.folder / name).chmod(0o755)
        self.scope = str(uuid.uuid4())
        wrapper = subprocess.Popen([str(self.folder / "xvfb-run")], start_new_session=True,
                                   env=dict(os.environ, EDT_SCOPE=self.scope))
        self.addCleanup(wrapper.wait)
        self.addCleanup(self.kill_group, wrapper.pid)
        return wrapper, self.recorded(2)

    def recorded(self, count):
        """The pids the stand-in wrote down, once there are `count` of them and it is ready."""
        pids = self.folder / "pids"
        end = time.monotonic() + 20
        while not ((self.folder / "ready").exists() and pids.exists() and len(pids.read_text().split()) >= count):
            self.assertLess(time.monotonic(), end, "the stand-in did not start")
            time.sleep(0.05)
        return [int(line) for line in pids.read_text().split()]

    @staticmethod
    def kill_group(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def stop(self, *args, seconds="3"):
        """The script's whole output, both streams."""
        env = dict(os.environ, EDT_STOP_SECONDS=seconds)
        env.pop("EDT_SCOPE", None)
        run = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, run.returncode, run.stderr)
        return run.stdout + run.stderr

    def test_edt_and_the_display_end_and_the_wrapper_cleans_up(self):
        wrapper, pids = self.start(Path(shutil.which("sleep")).read_bytes())
        out = self.stop(self.scope)
        self.assertIn("nothing left running", out)
        self.assertNotIn("::warning::", out)
        self.assertEqual([], [p for p in pids if alive(p)])
        self.assertTrue((self.folder / "cleaned").exists(), "the wrapper ended by itself and removed what it had made")

    def test_an_edt_that_does_not_end_is_killed_and_named(self):
        _, pids = self.start("#!/bin/bash\ntrap '' TERM\ntouch ready\nwhile :; do sleep 0.2; done\n")
        out = self.stop(self.scope)
        self.assertRegex(out, r"::warning::.*\bjava\b")
        time.sleep(0.5)
        self.assertEqual(2, len(pids), "the display and java")
        self.assertEqual([], [p for p in pids if alive(p)])

    def test_a_process_started_while_edt_stops_is_stopped_too(self):
        # On TERM the JVM starts a worker and exits at once, so the worker is left without a parent.
        _, pids = self.start("#!/bin/bash\ntrap 'sleep 300 & echo $! >> pids; exit 0' TERM\ntouch ready\nwhile :; do sleep 0.1; done\n")
        out = self.stop(self.scope)
        time.sleep(0.5)
        everything = [int(line) for line in (self.folder / "pids").read_text().split()]
        self.assertEqual(3, len(everything), "the display, java and the worker")
        self.assertEqual([], [p for p in everything if alive(p)], out)

    def test_a_process_of_the_session_without_the_mark_is_stopped_too(self):
        # A helper started with another environment loses the mark but stays in EDT's session, also once its parent is gone.
        self.start("#!/bin/bash\ntrap 'env -u EDT_SCOPE sleep 300 & echo $! >> pids; exit 0' TERM\ntouch ready\nwhile :; do sleep 0.1; done\n")
        out = self.stop(self.scope)
        time.sleep(0.5)
        everything = [int(line) for line in (self.folder / "pids").read_text().split()]
        self.assertEqual(3, len(everything), "the display, java and the helper")
        self.assertEqual([], [p for p in everything if alive(p)], out)

    def test_the_launch_hands_its_mark_to_the_stop_step(self):
        """The lines of each launch step that make the mark and pass it on, run as they are."""
        for name in (".github/workflows/e2e-tests.yml", ".github/actions/setup-edt/action.yml"):
            with self.subTest(name):
                text = (ROOT / name).read_text(encoding="utf-8").splitlines()
                at = next(i for i, line in enumerate(text) if "Every process EDT starts carries this mark" in line)
                lines = [line.strip() for line in text[at + 1:at + 4]]
                self.assertTrue(lines[2].startswith('EDT_SCOPE="$edt_scope" setsid xvfb-run '), lines)
                env_file = self.folder / ("env-" + Path(name).stem)
                script = "\n".join(lines[:2] + ['echo "launched=$edt_scope" > "%s.launch"' % env_file])
                subprocess.run(["bash", "-c", script], env=dict(os.environ, GITHUB_ENV=str(env_file)), check=True, timeout=30)
                written = env_file.read_text().split()
                self.assertEqual(1, len(written), written)
                self.assertRegex(written[0], r"^edt_scope=[0-9a-f-]{36}$")
                self.assertEqual("launched=" + written[0].split("=", 1)[1], Path(str(env_file) + ".launch").read_text().strip(),
                                 "the mark the stop step gets is the one the launch passes to EDT")

    def test_an_edt_that_ends_within_the_wait_is_no_warning(self):
        self.start("#!/bin/bash\ntrap 'sleep 0.2; exit 0' TERM\ntouch ready\nwhile :; do sleep 0.1; done\n")
        out = self.stop(self.scope, seconds="1")
        self.assertIn("nothing left running", out)
        self.assertNotIn("::warning::", out)

    def test_a_process_without_the_mark_is_never_signalled(self):
        # A pid used again by another program, or another EDT on the runner, carries no mark or another one.
        foreign = subprocess.Popen(["sleep", "300"], env=dict(os.environ, EDT_SCOPE=str(uuid.uuid4())))
        self.addCleanup(foreign.wait)
        self.addCleanup(foreign.kill)
        _, pids = self.start(Path(shutil.which("sleep")).read_bytes())
        self.stop(self.scope)
        self.assertTrue(alive(foreign.pid), "a process of another mark lives on")
        self.assertEqual([], [p for p in pids if alive(p)])

    def test_an_edt_that_was_never_started_or_has_exited_is_not_an_error(self):
        for args in ([""], [], [str(uuid.uuid4())]):
            with self.subTest(args=args):
                out = self.stop(*args)
                self.assertEqual("[edt] nothing to stop: EDT was not started or has already exited\n", out)

    def test_every_workflow_that_starts_edt_stops_it_this_way(self):
        stop = '      - name: Stop EDT\n        if: always()\n        run: bash .github/scripts/stop-edt.sh "${edt_scope:-}"\n'
        launch = 'EDT_SCOPE="$edt_scope" setsid xvfb-run '
        action = (ROOT / ".github/actions/setup-edt/action.yml").read_text(encoding="utf-8")
        self.assertEqual(1, action.count(launch), "setup-edt marks what it starts")
        for name, start in (("e2e-tests.yml", launch), ("conformance.yml", "uses: ./.github/actions/setup-edt")):
            with self.subTest(name):
                text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
                self.assertEqual(1, text.count(start), "EDT is started once")
                self.assertEqual(1, text.count(stop), "and stopped once, by its mark")
                self.assertEqual(1, text.count("name: Stop EDT"))
                job = self.job(text, text.index(start))
                self.assertEqual(job, self.job(text, text.index(stop)), "in the job that starts it")
                self.assertLess(text.index(start), text.index(stop), "after it was started")
        for name in ("e2e-2026.2.yml", "e2e-2027.1.yml", "e2e-2027.1-languagetool.yml"):
            with self.subTest(name):
                text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
                self.assertIn("uses: ./.github/workflows/e2e-tests.yml", text, "reaches the job that stops EDT")

    @staticmethod
    def job(text, at):
        """The name of the job that holds position `at` of a workflow."""
        return [m[1] for m in re.finditer(r"(?m)^  ([\w-]+):\s*$", text[text.index("\njobs:"):at])][-1]


if __name__ == "__main__":
    unittest.main()
