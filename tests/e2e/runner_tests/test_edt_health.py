"""edt_health.py tells an EDT that keeps a CI runner busy from one that rests (#1675)."""
import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[3] / ".github" / "scripts" / "edt_health.py"
SPIN = "while True: pass"
REST = "import time; time.sleep(600)"
DUMP = '''2026-12-29 19:00:00
Full thread dump OpenJDK 64-Bit Server VM:

"main" #1 [10] prio=6 os_prio=0 cpu=%s elapsed=100.00s tid=0x01 nid=10 waiting on condition  [0x01]
   java.lang.Thread.State: WAITING (parking)
\tat jdk.internal.misc.Unsafe.park(java.base@25/Native Method)

"Worker "x" 1" #2 [11] prio=5 os_prio=0 cpu=%s elapsed=90.00s tid=0x02 nid=11 runnable  [0x02]
   java.lang.Thread.State: RUNNABLE
\tat com.example.Render.loop(Render.java:7)

"GC Thread#0" os_prio=0 cpu=%s elapsed=100.00s tid=0x03 nid=12 runnable
'''


@unittest.skipUnless(sys.platform == "linux", "the checks read /proc")
class EdtHealthTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("edt_health", SCRIPT)
        self.health = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.health)
        self.health.IDLE_SECONDS = 0.5
        self.health.IDLE_ATTEMPTS = 2

    def start(self, code):
        """A process below a shell, as EDT runs below the xvfb-run script; the pid is that of the shell."""
        shell = subprocess.Popen(["sh", "-c", '"$0" -c "$1"; true', sys.executable, code])
        self.addCleanup(self.stop, shell)
        while len(self.health.below(shell.pid, self.health.processes())) < 2:
            time.sleep(0.01)
        return shell.pid

    def stop(self, shell):
        for pid in reversed(self.health.below(shell.pid, self.health.processes())):
            os.kill(pid, 9)
        shell.wait()

    def idle(self, pid):
        with redirect_stdout(io.StringIO()) as out:
            code = self.health.idle(pid)
        return code, out.getvalue()

    def until_measured(self, count, folder):
        """processes() for the module that, once `count` measurements have taken their last snapshot, leaves a file
        the work waits for: the work ends between two measurements, wherever the scheduler puts them."""
        done, real = [], self.health.processes

        def processes():
            found = real()
            done.append(True)
            if len(done) == 2 * count:  # a measurement takes a snapshot at its start and one at its end
                Path(folder, "rest").touch()
            return found
        return processes

    def work_until_told(self, folder):
        return "import os, time\nwhile not os.path.exists(%r): pass\ntime.sleep(600)\n" % str(Path(folder, "rest"))

    def test_a_process_that_never_rests_fails_and_is_named(self):
        code, out = self.idle(self.start(SPIN))
        self.assertEqual(1, code)
        self.assertIn("measurement 2", out)
        self.assertIn("(measurement 3, to confirm)", out)
        self.assertRegex(out, r"python[\d.]*\[\d+\] \d\.\d\d cores")
        self.assertIn("::error title=EDT does not come to rest::", out)

    def test_a_resting_process_passes_at_once(self):
        code, out = self.idle(self.start(REST))
        self.assertEqual(0, code)
        self.assertNotIn("measurement 2", out)

    def test_work_that_ends_is_waited_for(self):
        with tempfile.TemporaryDirectory() as folder:
            pid = self.start(self.work_until_told(folder))
            with mock.patch.object(self.health, "processes", self.until_measured(1, folder)):
                code, out = self.idle(pid)
        self.assertEqual(0, code, out)
        self.assertRegex(out, r"\(measurement 1\): python")
        self.assertIn("(measurement 2): nothing", out)

    def test_work_that_ends_in_the_last_measurement_is_no_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            pid = self.start(self.work_until_told(folder))
            with mock.patch.object(self.health, "processes", self.until_measured(2, folder)):
                code, out = self.idle(pid)
        self.assertEqual(0, code, out)
        self.assertRegex(out, r"\(measurement 2\): python")
        self.assertIn("(measurement 3, to confirm): nothing", out)
        self.assertNotIn("::error", out)

    def test_work_in_short_children_that_end_within_the_window_counts(self):
        # Each worker computes for 80 ms and is reaped at once, so no snapshot ever holds it.
        worker = "import time\nend = time.time() + 0.08\nwhile time.time() < end: pass"
        code, out = self.idle(self.start("import subprocess, sys\nwhile True: subprocess.run([sys.executable, '-c', %r])" % worker))
        self.assertEqual(1, code, out)
        self.assertNotIn("(measurement 1): nothing", out)

    def test_each_jvm_is_timed_from_its_own_thread_dump(self):
        shell = subprocess.Popen(["sh", "-c", '"$0" -c "$1" & "$0" -c "$1"; wait', sys.executable, SPIN])
        self.addCleanup(self.stop, shell)
        while len(self.health.below(shell.pid, self.health.processes())) < 3:
            time.sleep(0.01)
        jvms = [pid for pid in self.health.below(shell.pid, self.health.processes()) if pid != shell.pid]
        calls = []

        def run(command, **_):
            calls.append(command[1])
            if len(calls) == 2:
                time.sleep(1.5)  # the first dump of the second JVM is slow
            first = calls.count(command[1]) == 1
            return mock.Mock(stdout=DUMP % (("100.00ms", "1000.00ms", "5.00ms") if first else ("100.00ms", "3000.00ms", "5.00ms")))
        with mock.patch.object(self.health, "is_jvm", lambda p: p in jvms), mock.patch.object(self.health.subprocess, "run", run):
            code, out = self.idle(shell.pid)
        self.assertEqual(1, code)
        first = re.search(r"the busiest threads of [^\n]*\[%s\]:\n  ([\d.]+) cores: Worker" % calls[0], out)
        self.assertIsNotNone(first, out)
        self.assertLess(float(first[1]), 2.0, "2 seconds of work over at least the slow dump and the window, not over the window alone")

    def test_the_busiest_threads_of_a_jvm_are_shown_whatever_its_process_is_called(self):
        # The native Eclipse launcher hosts the JVM in a process called eclipse; here a Python process stands for it.
        pid = self.start(SPIN)
        jvm = next(child for child in self.health.below(pid, self.health.processes()) if child != pid)
        dumps = [mock.Mock(stdout=DUMP % ("100.00ms", "1000.00ms", "5.00ms")), mock.Mock(stdout=DUMP % ("101.00ms", "3000.00ms", "5.00ms"))]
        with mock.patch.object(self.health, "is_jvm", lambda p: p == jvm), \
                mock.patch.object(self.health.subprocess, "run", side_effect=dumps) as run, \
                mock.patch.dict(os.environ, {"JAVA_HOME": "/jdk"}):
            code, out = self.idle(pid)
        self.assertEqual(1, code)
        self.assertEqual([mock.call(["/jdk/bin/jcmd", str(jvm), "Thread.print"], capture_output=True, text=True, timeout=60)] * 2,
                         run.call_args_list)
        self.assertRegex(out, r"the busiest threads of python[\d.]*\[%d\]:\n  \d\.\d\d cores: Worker \"x\" 1" % jvm)

    def test_an_edt_that_does_not_run_is_no_failure(self):
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.assertEqual(0, self.idle(gone.pid)[0])
        for command in ("idle", "trace"):
            run = subprocess.run([sys.executable, str(SCRIPT), command, "", "unused"], capture_output=True, text=True)
            self.assertEqual((0, ""), (run.returncode, run.stderr))

    def test_the_trace_names_the_busiest_process_and_ends_with_edt(self):
        self.health.TRACE_SECONDS = 0.5
        pid = self.start(SPIN)
        spinner = next(child for child in self.health.below(pid, self.health.processes()) if child != pid)
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "load.log")

            def sleep(seconds, real=time.sleep):
                real(seconds)
                if log.exists() and log.read_text(encoding="utf-8").count("\n") == 2:
                    for child in reversed(self.health.below(pid, self.health.processes())):
                        os.kill(child, 9)
                    os.waitpid(pid, 0)

            with mock.patch.object(self.health.time, "sleep", sleep):
                self.health.trace(pid, str(log))
            lines = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(3, len(lines))
        self.assertRegex(lines[0], r"^\d\d:\d\d:\d\d \| load [\d. ]+ \| user \d+%, system \d+%, idle \d+%, steal \d+% \| ")
        self.assertRegex(lines[0], r"\[%d\] [\d.]+ cores" % spinner, "the process that keeps computing is named")

    def test_the_trace_ends_when_edt_exits_though_nobody_reaped_it(self):
        self.health.TRACE_SECONDS = 0.2
        root = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
        self.addCleanup(root.wait)
        with tempfile.TemporaryDirectory() as folder:
            sampler = threading.Thread(target=self.health.trace, args=(root.pid, str(Path(folder, "load.log"))), daemon=True)
            sampler.start()
            sampler.join(5)
            self.assertFalse(sampler.is_alive(), "the trace stopped with EDT")
        state = Path("/proc/%d/stat" % root.pid).read_text().rsplit(")", 1)[1].split()[0]
        self.assertEqual("Z", state, "EDT had exited and was not reaped yet")

    def test_the_threads_that_used_the_most_are_shown_with_their_stacks(self):
        dumps = [DUMP % ("100.00ms", "1000.00ms", "5.00ms"), DUMP % ("101.00ms", "3000.00ms", "505.00ms")]
        with mock.patch.object(self.health.subprocess, "run",
                               side_effect=[mock.Mock(stdout=dump) for dump in dumps]) as run, \
                mock.patch.dict(os.environ, {"JAVA_HOME": ""}):
            before, after = self.health.thread_dump(7), self.health.thread_dump(7)
        self.assertEqual([mock.call(["jcmd", "7", "Thread.print"], capture_output=True, text=True, timeout=60)] * 2,
                         run.call_args_list)
        self.assertEqual(["  1.00 cores: Worker \"x\" 1", "    java.lang.Thread.State: RUNNABLE",
                          "    at com.example.Render.loop(Render.java:7)", "  0.25 cores: GC Thread#0"],
                         self.health.busy_threads(before, after, 2))


if __name__ == "__main__":
    unittest.main()
