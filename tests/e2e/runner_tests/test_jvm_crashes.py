"""A JVM that crashes while EDT keeps running is reported and its report is kept (issue #1688)."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".github/scripts/jvm-crashes.sh"
WORKER = "com._1c.g5.v8.dt.internal.pm.process.Worker"
REPORT = """#
# A fatal error has been detected by the Java Runtime Environment:
#
#  SIGSEGV (0xb) at pc=0x00007f2d28c98b3f, pid=41, tid=57
#
# Problematic frame:
# C  [libstdc++.so.6+0xb0a5a]  __gxx_personality_v0+0x5a
#

VM Arguments:
java_command: %s 8.5.1 40321
""" % WORKER


@unittest.skipUnless(shutil.which("bash") and shutil.which("find"), "the script runs on the Linux runners")
class JvmCrashesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work, self.tmp, self.dest = (Path(folder.name) / name for name in ("work copy", "tmp", "crashes"))
        self.work.mkdir()
        self.tmp.mkdir()

    def collect(self):
        run = subprocess.run(["bash", str(SCRIPT), str(self.dest), str(self.work), str(self.tmp)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(0, run.returncode, run.stderr)
        return run.stdout

    def test_each_crash_is_named_and_its_report_is_kept(self):
        (self.work / "hs_err_pid41.log").write_text(REPORT, encoding="utf-8")
        (self.tmp / "hs_err_pid42.log").write_text("cut short", encoding="utf-8")
        out = self.collect()
        self.assertIn("::%s: SIGSEGV (0xb) in C  [libstdc++.so.6+0xb0a5a]  __gxx_personality_v0+0x5a. "
                      "Report: hs_err_pid41.log\n" % WORKER, out)
        self.assertIn("::unknown process: unknown reason. Report: hs_err_pid42.log\n", out)
        self.assertEqual(2, out.count("::warning "))
        self.assertEqual(["hs_err_pid41.log", "hs_err_pid42.log"], sorted(p.name for p in self.dest.iterdir()))

    def test_a_run_without_crashes_warns_of_nothing_and_leaves_nothing_to_upload(self):
        (self.work / "nested").mkdir()
        (self.work / "nested/hs_err_pid1.log").write_text(REPORT, encoding="utf-8")
        self.assertEqual("[crash] no JVM crash report\n", self.collect())
        self.assertFalse(self.dest.exists())

    def test_the_shards_collect_reports_after_the_tests_and_upload_them(self):
        text = (ROOT / ".github/workflows/e2e-tests.yml").read_text(encoding="utf-8")
        run = text.index("- name: Run E2E tests")
        collect = text.index('run: bash .github/scripts/jvm-crashes.sh "$RUNNER_TEMP/jvm-crashes" "$GITHUB_WORKSPACE" /tmp')
        upload = text.index("path: ${{ runner.temp }}/jvm-crashes")
        self.assertLess(run, collect)
        self.assertLess(collect, upload)


if __name__ == "__main__":
    unittest.main()
