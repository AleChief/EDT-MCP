"""The Stop EDT steps end EDT itself and all it started, not only the xvfb-run script (issue #1679)."""

import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".github/scripts/edt_scope.py"
# What xvfb-run does: it starts a display, runs its command as a child and cleans up when the command ends.
WRAPPER = """#!/bin/bash
cd "$(dirname "$0")"
sleep 300 &
echo $! >> pids
trap "kill $!; touch cleaned" EXIT
./launcher
"""
# The same, with a display that tells whether it was signalled before the JVM had ended, and a wrapper that tells
# whether it was signalled at all: EDT's JVM must end first, and the wrapper end its display itself.
ORDERED_WRAPPER = """#!/bin/bash
cd "$(dirname "$0")"
bash -c 'trap "[ -e jvm-ended ] || touch display-early; exit 0" TERM; while :; do sleep 0.1; done' &
echo $! >> pids
trap "touch wrapper-signalled" TERM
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
    try:
        return Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def session(pid):
    return int(Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[3])


def numbers(path):
    return [int(line) for line in path.read_text().split()] if path.exists() else []


@unittest.skipUnless(sys.platform == "linux", "the scope runs on the Linux runners")
class StopEdtTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.scope = self.folder / "scope"
        self.scope.mkdir()

    def start(self, java, wrapper=WRAPPER):
        """`edt_scope.py run` over a stand-in for `xvfb-run ... eclipse ...`; the JVM is a program with that name."""
        for name, text in {"xvfb-run": wrapper, "launcher": LAUNCHER, "java": java}.items():
            (self.folder / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            (self.folder / name).chmod(0o755)
        scope = subprocess.Popen([sys.executable, str(SCRIPT), "run", str(self.scope), str(self.folder / "xvfb-run")],
                                 env=dict(os.environ, PIDS_OF_THIS_TEST="1"))
        self.addCleanup(self.end, scope)
        return self.until(lambda: (self.folder / "ready").exists() and len(numbers(self.folder / "pids")) >= 2,
                          "the stand-in did not start") or numbers(self.folder / "pids")

    def end(self, scope):
        """What a failed test left: the scope and all below it."""
        if scope.poll() is None:
            (self.scope / "stop").write_text("1")
            try:
                scope.wait(timeout=60)
            except subprocess.TimeoutExpired:
                scope.kill()
                scope.wait()

    def until(self, condition, message, seconds=20):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, message)
            time.sleep(0.05)

    def stop(self, *args, seconds="3"):
        """The stop step's whole output, both streams. How long EDT may take is the stop step's to say, as in CI."""
        run = subprocess.run([sys.executable, str(SCRIPT), "stop", *args], env=dict(os.environ, EDT_STOP_SECONDS=seconds),
                             capture_output=True, text=True, timeout=90)
        self.assertEqual(0, run.returncode, run.stderr)
        return run.stdout + run.stderr

    def test_edt_and_the_display_end_and_the_wrapper_cleans_up(self):
        pids = self.start(Path(shutil.which("sleep")).read_bytes())
        out = self.stop(str(self.scope))
        self.assertEqual("[edt] stopping EDT\n[edt] stopped, nothing left running\n", out)
        self.assertEqual([], [p for p in pids if alive(p)])
        self.assertTrue((self.folder / "cleaned").exists(), "the JVM ended first, so the wrapper removed what it had made")

    def test_the_jvm_ends_before_the_display_or_the_wrapper_is_signalled(self):
        pids = self.start("#!/bin/bash\ntrap 'sleep 0.5; touch jvm-ended; exit 0' TERM\ntouch ready\nwhile :; do sleep 0.1; done\n",
                          ORDERED_WRAPPER)
        out = self.stop(str(self.scope), seconds="5")
        self.assertEqual("[edt] stopping EDT\n[edt] stopped, nothing left running\n", out)
        self.assertTrue((self.folder / "jvm-ended").exists(), "the JVM was asked to stop")
        self.assertFalse((self.folder / "display-early").exists(), "the display was signalled while the JVM still ran")
        self.assertFalse((self.folder / "wrapper-signalled").exists(), "the wrapper was signalled")
        self.assertTrue((self.folder / "cleaned").exists(), "the wrapper ended its display itself")
        self.assertEqual([], [p for p in pids if alive(p)])

    def test_an_edt_that_does_not_end_is_killed_and_named(self):
        pids = self.start("#!/bin/bash\ntrap '' TERM\ntouch ready\nwhile :; do sleep 0.2; done\n")
        out = self.stop(str(self.scope), seconds="1")
        self.assertRegex(out, r"::warning::EDT did not stop by itself within 1 seconds; killed: .*\bjava\[%d\]" % pids[1])
        self.assertTrue(out.endswith("[edt] stopped, nothing left running\n"), out)
        self.assertEqual([], [p for p in pids if alive(p)])

    def test_a_process_that_left_the_session_and_the_environment_is_stopped_too(self):
        # A helper with a session of its own and a fresh environment: nothing about it says that EDT started it.
        self.start("#!/bin/bash\nsetsid -f env -i /bin/sh -c 'echo $$ > helper; exec /bin/sleep 300'\n"
                   "touch ready\nwhile :; do sleep 0.1; done\n")
        helper = self.folder / "helper"
        self.until(lambda: numbers(helper) and Path("/proc/%d/comm" % numbers(helper)[0]).read_text().strip() == "sleep",
                   "the helper did not start")
        helper = numbers(helper)[0]
        self.assertNotEqual(session(numbers(self.folder / "pids")[1]), session(helper), "the helper left EDT's session")
        self.assertNotIn(b"PIDS_OF_THIS_TEST=", Path("/proc/%d/environ" % helper).read_bytes(), "and not the environment it was started in")
        out = self.stop(str(self.scope), seconds="1")
        self.assertTrue(out.endswith("[edt] stopped, nothing left running\n"), out)
        self.assertFalse(alive(helper), out)

    def test_a_chain_of_processes_each_started_as_the_last_one_ends_is_followed_to_the_end(self):
        # Each relay starts the next one in a session of its own and ends, all through the stop and the kill.
        relay = self.folder / "relay"
        relay.write_text('#!/bin/bash\necho $$ >> "$(dirname "$0")/relays"\n'
                         '[ "$1" -gt 0 ] && setsid "$0" $(($1 - 1)) &\nsleep 0.05\n')
        relay.chmod(0o755)
        self.start("#!/bin/bash\n%s 80 &\ntouch ready\nwhile :; do sleep 0.1; done\n" % relay)
        out = self.stop(str(self.scope), seconds="2")
        self.assertTrue(out.endswith("[edt] stopped, nothing left running\n"), out)
        relays = numbers(self.folder / "relays")
        self.assertGreater(len(relays), 10, "the chain was handed on while EDT was stopped")
        self.assertEqual([], [p for p in relays + numbers(self.folder / "pids") if alive(p)], out)

    def test_an_edt_that_ends_within_the_wait_is_no_warning(self):
        self.start("#!/bin/bash\ntrap 'sleep 0.5; exit 0' TERM\ntouch ready\nwhile :; do sleep 0.1; done\n")
        self.assertEqual("[edt] stopping EDT\n[edt] stopped, nothing left running\n", self.stop(str(self.scope), seconds="1"))

    def test_a_process_outside_the_scope_is_never_signalled(self):
        foreign = subprocess.Popen(["sleep", "300"])
        self.addCleanup(foreign.wait)
        self.addCleanup(foreign.kill)
        pids = self.start("#!/bin/bash\ntrap '' TERM\ntouch ready\nwhile :; do sleep 0.2; done\n")
        self.stop(str(self.scope), seconds="1")
        self.assertTrue(alive(foreign.pid), "a process EDT did not start lives on, through the kill too")
        self.assertEqual([], [p for p in pids if alive(p)])

    def test_an_edt_that_was_never_started_or_has_exited_is_not_an_error(self):
        for args in ([""], [], [str(self.folder / "never")]):
            with self.subTest(args=args):
                self.assertEqual("[edt] nothing to stop: EDT was not started\n", self.stop(*args))
        scope = subprocess.run([sys.executable, str(SCRIPT), "run", str(self.scope), "true"], timeout=30)
        self.assertEqual(0, scope.returncode)
        self.assertEqual("[edt] nothing to stop: EDT has already exited\n", self.stop(str(self.scope)))

    def test_a_scope_that_starts_after_the_stop_step_starts_nothing(self):
        # The launch step exports the scope's folder before the scope publishes its pid; the job may be cancelled between.
        self.assertEqual("[edt] nothing to stop: EDT was not started\n", self.stop(str(self.scope)))
        scope = subprocess.Popen([sys.executable, str(SCRIPT), "run", str(self.scope), "sleep", "300"])
        self.addCleanup(self.end, scope)
        self.assertEqual(0, scope.wait(timeout=30), "the scope started EDT after the stop step had run")
        self.assertEqual("[edt] nothing to stop: EDT was not started\n", (self.scope / "report").read_text())

    @unittest.skipIf(getattr(os, "geteuid", lambda: 0)() == 0, "root writes into a read-only folder")
    def test_a_stop_step_that_cannot_write_is_a_warning_and_no_failure(self):
        (self.scope / "pid").write_text("%d\n" % os.getpid())
        self.scope.chmod(0o555)
        self.addCleanup(self.scope.chmod, 0o755)
        out = self.stop(str(self.scope))
        self.assertRegex(out, r"^::warning::EDT could not be stopped: Permission denied; what EDT started may still run\n$")
        self.assertNotIn(str(self.scope), out, "no path of the runner in the job's log")

    def test_a_wait_that_is_not_a_number_of_seconds_is_the_default(self):
        for seconds in ("", "soon", "-1", "nan"):
            with self.subTest(seconds=seconds):
                shutil.rmtree(self.scope)
                self.scope.mkdir()
                (self.folder / "ready").unlink(missing_ok=True)
                (self.folder / "pids").unlink(missing_ok=True)
                self.start(Path(shutil.which("sleep")).read_bytes())
                out = self.stop(str(self.scope), seconds=seconds)
                self.assertEqual("[edt] stopping EDT\n[edt] stopped, nothing left running\n", out)
                self.assertEqual("30\n", (self.scope / "stop").read_text(), "the request is left, with the default wait")
                ran = self.folder / ("ran" + seconds)
                ran.mkdir()
                scope = subprocess.run([sys.executable, str(SCRIPT), "run", str(ran), "true"],
                                       env=dict(os.environ, EDT_STOP_SECONDS=seconds), capture_output=True, text=True,
                                       timeout=30)
                self.assertEqual((0, ""), (scope.returncode, scope.stderr), "the scope reads the wait before it starts EDT")

    def test_the_launch_step_as_written_hands_its_scope_to_the_stop_step(self):
        """The launch lines of each workflow, run as written with stand-ins for xvfb-run and eclipse, then the stop step
        as written, in a fresh environment that holds only what the launch wrote to GITHUB_ENV."""
        tools = self.folder / "bin"
        tools.mkdir()
        (tools / "xvfb-run").write_text('#!/bin/bash\nwhile [ "${1#-}" != "$1" ]; do [ "$1" = -s ] && shift; shift; done\n'
                                        'sleep 300 &\necho $! >> "$PIDS"\ntrap "kill $!" EXIT\n"$@"\n')
        (tools / "xvfb-run").chmod(0o755)
        for case, payload, expected in (
                ("a running EDT", 'sleep 300 &\necho $! >> "$PIDS"\ntouch "$PIDS.ready"\nwait\n',
                 "[edt] stopping EDT\n[edt] stopped, nothing left running\n"),
                ("an EDT that fails after it started", 'touch "$PIDS.ready"\nexit 13\n',
                 "[edt] nothing to stop: EDT has already exited\n"),
                ("no EDT to start", None, "[edt] nothing to stop: EDT has already exited\n")):
            for workflow in (".github/workflows/e2e-tests.yml", ".github/actions/setup-edt/action.yml"):
                with self.subTest(case, workflow=workflow):
                    run = self.folder / ("%d-%s" % (len(case), Path(workflow).stem))
                    (run / "eclipse").mkdir(parents=True)
                    if payload is not None:
                        (run / "eclipse" / "eclipse").write_text("#!/bin/bash\n" + payload)
                        (run / "eclipse" / "eclipse").chmod(0o755)
                    pids, env_file = run / "pids", run / "github-env"
                    env = dict(os.environ, PATH="%s:%s" % (tools, os.environ["PATH"]), GITHUB_ENV=str(env_file),
                               RUNNER_TEMP=str(run), GITHUB_WORKSPACE=str(ROOT), ECLIPSE=str(run / "eclipse"),
                               WS=str(run / "ws"), LOG=str(run / "edt.log"), PIDS=str(pids), JACOCO_AGENT="agent.jar",
                               EDT_JAVA="25")
                    subprocess.run(["bash", "-e", "-c", self.launch_lines(workflow)], env=env, cwd=ROOT, check=True, timeout=30)
                    written = dict(line.split("=", 1) for line in env_file.read_text().split())
                    self.assertEqual({"edt_scope", "edt_pid"}, set(written), written)
                    report = Path(written["edt_scope"]) / "report"
                    self.until(lambda: Path(str(pids) + ".ready").exists() or report.exists(), "the stand-in did not start")
                    if payload is None or "exit" in payload:
                        self.until(report.exists, "the scope did not end with EDT")
                    out = self.stop_step(workflow, {"PATH": os.environ["PATH"], "edt_scope": written["edt_scope"]})
                    self.assertEqual(expected, out)
                    self.assertEqual([], [p for p in numbers(pids) + [int(written["edt_pid"])] if alive(p)], out)

    def launch_lines(self, workflow):
        """The lines of a launch step from the scope's comment to the export of edt_pid, as bash runs them."""
        text = (ROOT / workflow).read_text(encoding="utf-8").splitlines()
        at = next(i for i, line in enumerate(text) if "Every process EDT starts stays below edt_scope.py" in line)
        last = next(i for i in range(at, len(text)) if text[i].strip() == 'echo "edt_pid=$!" >> "$GITHUB_ENV"')
        return "\n".join(line.strip() for line in text[at:last + 1]).replace("${{ inputs.java-runtime }}", "25")

    def stop_step(self, workflow, env):
        """The Stop EDT step of the job that starts EDT this way, run as written."""
        caller = ".github/workflows/conformance.yml" if "setup-edt" in workflow else workflow
        text = (ROOT / caller).read_text(encoding="utf-8").replace("\r\n", "\n")
        command = re.search(r"- name: Stop EDT\n\s+if: always\(\)\n\s+run: (.+)\n", text)[1]
        run = subprocess.run(["bash", "-c", command], env=env, cwd=ROOT, capture_output=True, text=True, timeout=90)
        self.assertEqual(0, run.returncode, run.stderr)
        return run.stdout + run.stderr

    def test_every_workflow_that_starts_edt_stops_it_this_way(self):
        stop = '      - name: Stop EDT\n        if: always()\n        run: python3 .github/scripts/edt_scope.py stop "${edt_scope:-}"\n'
        action = (ROOT / ".github/actions/setup-edt/action.yml").read_text(encoding="utf-8")
        self.assertEqual(1, action.count('/.github/scripts/edt_scope.py" run "$edt_scope" xvfb-run '), "setup-edt starts EDT below the scope")
        for name, start in (("e2e-tests.yml", 'python3 .github/scripts/edt_scope.py run "$edt_scope" xvfb-run '),
                            ("conformance.yml", "uses: ./.github/actions/setup-edt")):
            with self.subTest(name):
                text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8").replace("\r\n", "\n")
                self.assertEqual(1, text.count(start), "EDT is started once")
                self.assertEqual(1, text.count(stop), "and stopped once, through its scope")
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


def scope_module():
    spec = importlib.util.spec_from_file_location("edt_scope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HeldTest(unittest.TestCase):
    """held() over a made-up process table: what /proc and the pidfds say at each read is the test's to choose."""

    def held(self, table, parents, reaped_after_read=()):
        module, me = scope_module(), os.getpid()
        reaped, closed = set(), []

        def parent_of(pid):
            parent = parents[pid]
            reaped.update(p for p in reaped_after_read if p != pid)  # these end and are reaped once this read is done
            return parent
        with mock.patch.object(module.os, "pidfd_open", lambda pid: 1000 + pid, create=True), \
                mock.patch.object(module.os, "close", closed.append), \
                mock.patch.object(module, "parent_of", parent_of), \
                mock.patch.object(module, "alive", lambda handle: handle - 1000 not in reaped):
            taken = module.held({pid: (name, parent if parent != "me" else me) for pid, (name, parent) in table.items()})
        return {pid: name for pid, (name, _) in taken.items()}, closed

    def test_the_processes_below_are_taken_through_their_parents(self):
        me = os.getpid()
        taken, _ = self.held({200: ("xvfb-run", "me"), 300: ("java", 200), 400: ("sleep", 999)}, {200: me, 300: 200, 400: 999})
        self.assertEqual({200: "xvfb-run", 300: "java"}, taken)

    def test_a_parent_reaped_while_its_child_was_read_takes_nothing_below_it(self):
        # 300's parent pid read 200, but 200 was reaped right after: that pid may have been another process's when
        # it was read, so 300 may be a process outside the scope, and it is not signalled.
        me = os.getpid()
        taken, closed = self.held({200: ("launcher", "me"), 300: ("sleep", 200)}, {200: me, 300: 200}, reaped_after_read={200})
        self.assertEqual({200: "launcher"}, taken)
        self.assertIn(1300, closed, "the pidfd of what is not taken is closed")

    def test_a_process_reaped_while_it_was_read_is_not_taken(self):
        me = os.getpid()
        taken, _ = self.held({200: ("launcher", "me"), 300: ("sleep", 200)}, {200: me, 300: 200}, reaped_after_read={300})
        self.assertEqual({200: "launcher"}, taken)


class ToTermTest(unittest.TestCase):
    """Whom each poll of the shutdown sends TERM, over made-up tables and held trees."""

    def test_a_jvm_that_is_held_only_at_a_later_poll_is_still_asked_first(self):
        # The launcher ends between the table and the read: its JVM is the scope's child by then, so this poll holds
        # neither. The JVM is asked at the next poll, when it is held, and never twice.
        module, me, termed = scope_module(), os.getpid(), set()
        polls = [({200: ("launcher", me), 300: ("java", 200)}, {}),
                 ({300: ("java", me)}, {300: ("java", 1300)}),
                 ({300: ("java", me)}, {300: ("java", 1300)})]
        asked = []
        for table, tree in polls:
            pids = module.to_term(table, tree, termed)
            termed.update(pids)
            asked.append(pids)
        self.assertEqual([[], [300], []], asked)

    def test_without_a_jvm_everything_held_is_asked_once(self):
        module, me = scope_module(), os.getpid()
        table, tree = {200: ("sleep", me)}, {200: ("sleep", 1200)}
        self.assertEqual([200], module.to_term(table, tree, set()))
        self.assertEqual([], module.to_term(table, tree, {200}))
