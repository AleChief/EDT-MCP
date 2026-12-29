"""The Stop EDT steps end EDT itself and all it started, not only the xvfb-run script (issue #1679)."""

import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest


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
        wrapper = subprocess.Popen([str(self.folder / "xvfb-run")], start_new_session=True)
        self.addCleanup(wrapper.wait)
        self.addCleanup(self.kill_group, wrapper.pid)
        pids = self.folder / "pids"
        end = time.monotonic() + 20
        while not (self.folder / "ready").exists():
            self.assertLess(time.monotonic(), end, "the stand-in did not start")
            time.sleep(0.05)
        return wrapper, [int(line) for line in pids.read_text().split()]

    @staticmethod
    def kill_group(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def stop(self, *args):
        env = dict(os.environ, EDT_STOP_SECONDS="3")
        run = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, run.returncode, run.stderr)
        return run.stdout

    def test_edt_and_the_display_end_and_the_wrapper_cleans_up(self):
        wrapper, pids = self.start(Path(shutil.which("sleep")).read_bytes())
        out = self.stop(str(wrapper.pid))
        self.assertIn("nothing left running", out)
        self.assertNotIn("::warning::", out)
        self.assertEqual([], [p for p in pids if alive(p)])
        self.assertTrue((self.folder / "cleaned").exists(), "the wrapper ended by itself and removed what it had made")

    def test_an_edt_that_does_not_end_is_killed_and_named(self):
        wrapper, pids = self.start("#!/bin/bash\ntrap '' TERM\ntouch ready\nwhile :; do sleep 0.2; done\n")
        out = self.stop(str(wrapper.pid))
        self.assertRegex(out, r"::warning::.*\bjava\b")
        time.sleep(0.5)
        self.assertEqual([], [p for p in pids if alive(p)])

    def test_an_edt_that_was_never_started_or_has_exited_is_not_an_error(self):
        self.assertIn("nothing to stop", self.stop(""))
        self.assertIn("nothing to stop", self.stop())
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.assertIn("nothing to stop", self.stop(str(gone.pid)))

    def test_every_workflow_that_starts_edt_stops_it_this_way(self):
        for name in ("e2e-tests.yml", "conformance.yml"):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            self.assertIn('        if: always()\n        run: bash .github/scripts/stop-edt.sh "${edt_pid:-}"\n', text, name)
            self.assertEqual(1, text.count("name: Stop EDT"), name)


if __name__ == "__main__":
    unittest.main()
