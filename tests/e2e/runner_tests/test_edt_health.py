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
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[3] / ".github" / "scripts" / "edt_health.py"
SPIN = "while True: pass"


def proc(parent, cpu, reaped=0.0, start=1, zombie=False, name="python3"):
    """A process as processes() gives it."""
    return {"parent": parent, "name": name, "threads": 1, "start": start, "zombie": zombie, "cpu": cpu, "reaped": reaped}


def busy(snapshot, *pids):
    """A table where each of `pids` has used half a processor second more with every snapshot: one core while measured."""
    return {100: proc(1, 0), **{pid: proc(100, 0.5 * snapshot, name="java") for pid in pids}}
REST = "import time; time.sleep(600)"


class FakeProc:
    """/proc for processes(): each stat file is read through open(), and `event` runs before the read it is set for."""

    def __init__(self, health, table, event=None, at=None):
        self.health, self.table, self.event, self.at, self.reads = health, table, event, at, 0

    def listdir(self, path):
        return [str(pid) for pid in self.table] + ["self"]

    def open(self, path, **_):
        if self.reads == self.at:
            self.event(self.table)
        self.reads += 1
        pid = int(path.split("/")[2])
        if pid not in self.table:
            raise FileNotFoundError(path)
        p, ticks = self.table[pid], self.health._TICKS
        fields = ["Z" if p["zombie"] else "S", p["parent"]] + [0] * 9 + [round(p["cpu"] * ticks), 0,
                                                                         round(p["reaped"] * ticks), 0] + [0] * 2
        fields += [p["threads"], 0, p["start"]] + [0] * 30
        return io.StringIO("%d (%s) %s" % (pid, p["name"], " ".join(map(str, fields))))

    def patch(self):
        stack = ExitStack()
        stack.enter_context(mock.patch.object(self.health.os, "listdir", self.listdir))
        stack.enter_context(mock.patch.object(self.health, "open", self.open, create=True))
        return stack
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

    def snapshots(self, tables, run=None):
        """The module sees `tables`, one a snapshot of the tree, and a clock that only its sleep and `run` move."""
        tables, clock = list(tables), [1000.0]

        def sleep(seconds):
            clock[0] += seconds
        fake = mock.Mock(time=lambda: clock[0], sleep=sleep)
        stack = ExitStack()
        stack.enter_context(mock.patch.object(self.health, "snapshot", lambda root: tables.pop(0)))
        stack.enter_context(mock.patch.object(self.health, "time", fake))
        stack.enter_context(mock.patch.object(self.health, "is_jvm", lambda pid: pid in (101, 102)))
        if run:
            stack.enter_context(mock.patch.object(self.health.subprocess, "run", lambda command, **_: run(command, clock)))
        return stack

    def test_work_that_ends_is_waited_for(self):
        rested = {100: proc(1, 0), 101: proc(100, 0.5)}
        with self.snapshots([busy(0, 101), busy(1, 101), rested, rested]):
            code, out = self.idle(100)
        self.assertEqual(0, code, out)
        self.assertIn("(measurement 1): java[101] 1.00 cores", out)
        self.assertIn("(measurement 2): nothing", out)

    def test_work_that_ends_in_the_last_measurement_is_no_failure(self):
        rested = {100: proc(1, 0), 101: proc(100, 1.0)}
        dumps = lambda command, clock: mock.Mock(stdout=DUMP % ("1.00ms", "1.00ms", "1.00ms"))  # noqa: E731
        with self.snapshots([busy(0, 101), busy(1, 101), busy(1, 101), busy(2, 101), rested, rested], dumps):
            code, out = self.idle(100)
        self.assertEqual(0, code, out)
        self.assertIn("(measurement 2): java[101] 1.00 cores", out)
        self.assertIn("(measurement 3, to confirm): nothing", out)
        self.assertNotIn("::error", out)

    def test_each_jvm_is_timed_from_its_own_thread_dump(self):
        calls = []

        def run(command, clock):
            calls.append(command[1])
            if calls == ["101", "102"]:
                clock[0] += 30  # the first dump of the second JVM takes 30 seconds
            first = calls.count(command[1]) == 1
            return mock.Mock(stdout=DUMP % ("1.00ms", "1000.00ms" if first else "3000.00ms", "1.00ms"))
        with self.snapshots([busy(i, 101, 102) for i in range(6)], run):
            code, out = self.idle(100)
        self.assertEqual(1, code, out)
        # 2 seconds of the worker: the first JVM over the slow dump and the window, the second over the window alone.
        self.assertIn("the busiest threads of java[101]:\n  0.07 cores: Worker", out)
        self.assertIn("the busiest threads of java[102]:\n  4.00 cores: Worker", out)

    def test_a_child_reaped_by_a_child_that_was_reaped_counts_only_within_the_window(self):
        # A -> B -> C; C uses one second more, B reaps C, then A reaps B: A's reaped time holds both whole lives.
        before = {100: proc(1, 0), 101: proc(100, 0), 102: proc(101, 2), 103: proc(102, 10)}
        after = {100: proc(1, 0), 101: proc(100, 0, reaped=2 + 11)}
        self.assertAlmostEqual(1.0, self.health.tree_cores(100, before, after, 1.0))

    def test_a_process_that_got_the_pid_of_another_counts_from_its_start(self):
        before = {100: proc(1, 0), 200: proc(1, 10, start=5, name="other")}
        after = {100: proc(1, 0), 200: proc(100, 1, start=50, name="java")}
        self.assertAlmostEqual(1.0, self.health.tree_cores(100, before, after, 1.0))
        self.assertAlmostEqual(1.0, self.health.cores(before, after, 1.0)[200])

    def test_a_child_that_exited_unreaped_keeps_its_time_out_of_its_parents(self):
        before = {100: proc(1, 0), 101: proc(100, 0), 102: proc(101, 0.8)}
        after = {100: proc(1, 0), 101: proc(100, 0.98), 102: proc(101, 0.8, zombie=True)}
        self.assertAlmostEqual(0.98, self.health.tree_cores(100, before, after, 1.0))

    def test_a_zombie_is_read_with_the_time_it_used(self):
        fake = FakeProc(self.health, {100: proc(1, 0), 101: proc(100, 0.98), 102: proc(101, 0.8, start=7, zombie=True)})
        with fake.patch():
            read = self.health.processes()
        self.assertEqual(proc(101, 0.8, start=7, zombie=True), read[102])

    def test_a_child_reaped_while_the_tree_is_read_is_counted_once(self):
        # The parent used 1 s and its child 0.6 s; the parent reaps the child before some read of a stat file. Each
        # read of the snapshot holds the child's time exactly once, wherever the reaping falls.
        def reap(table):
            child = table.pop(200)
            table[100]["reaped"] += child["cpu"]
        for at in range(8):
            with self.subTest(reaped_before_read=at):
                fake = FakeProc(self.health, {100: proc(1, 1.0), 200: proc(100, 0.6, zombie=True)}, reap, at)
                with fake.patch():
                    table = self.health.snapshot(100)
                self.assertAlmostEqual(1.6, sum(table[p]["cpu"] + table[p]["reaped"] for p in self.health.below(100, table)))

    def test_a_process_that_left_the_tree_takes_none_of_its_past_away(self):
        before = {100: proc(1, 0), 101: proc(100, 5), 102: proc(100, 50)}
        after = {100: proc(1, 0), 101: proc(100, 6), 102: proc(1, 51)}
        self.assertAlmostEqual(1.0, self.health.tree_cores(100, before, after, 1.0))

    def test_work_in_short_children_that_end_within_the_window_counts(self):
        # Each worker computes for 80 ms and is reaped at once, so no snapshot ever holds it.
        worker = "import time\nend = time.time() + 0.08\nwhile time.time() < end: pass"
        code, out = self.idle(self.start("import subprocess, sys\nwhile True: subprocess.run([sys.executable, '-c', %r])" % worker))
        self.assertEqual(1, code, out)
        self.assertNotIn("(measurement 1): nothing", out)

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
