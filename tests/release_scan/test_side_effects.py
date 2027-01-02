"""What an attempt does beside answering: the files it writes, the errors the plugin logs and how far the start got.
The records and their comparison first, then whole scans of builds that write, log and do not start."""

import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from scanner import compare, record
from scanner.canon import digest
from stand import LIMITS, Stand, answer, needs_launcher
from stand import build as a_build
from tables import told

STARTS = ("started", "server-not-started", "tools-list-failed", "fixture-not-loaded", "fixture-not-settled")
# A probe of this build writes a file into the project and makes the plugin log an error, in every start or in the first.
NOISY = {"calls": {"gamma": {**answer(text="all"), "writes": "Demo/src/made.txt", "logs": "Could not read 12 modules"}}}
# (the word of $start, what the build does in each of its two starts, the limits)
NO_START = [
    ("server-not-started", {"start": "die"}, LIMITS),
    ("tools-list-failed", {"list": "error"}, LIMITS),
    ("fixture-not-loaded", {"load": "refuse"}, LIMITS),
    ("fixture-not-settled", {"settle": "never"}, dataclasses.replace(LIMITS, settle=2)),  # a fixture that does settle needs less
]


def lines(difference: compare.Difference) -> list:
    return told(difference, set())


class SideEffects(unittest.TestCase):
    def test_side_effects(self):
        wrote, kept = record.files("a" * 16, "b" * 16), record.files("a" * 16, "a" * 16)
        for name, base, build, expected in (
                ("only the new build writes a file", kept, wrote, ["broken: files-written"]),
                ("only the base writes a file", wrote, kept, ["not_assessed: changed files"]),
                ("both write", wrote, record.files("c" * 16, "d" * 16), []),
                ("neither writes", kept, record.files("c" * 16, "c" * 16), [])):
            with self.subTest(name):
                self.assertEqual(expected, lines(compare.files(base, build)))
                self.assertEqual(bool(expected), base["fc"] != build["fc"])
        one, two, new = "Failed tools/call: a - <n>", "Could not read <path>", "NullPointerException in b"
        for name, base, build, expected in (
                ("a new signature", [one, two], [one, two, new], [f"broken: error-logged {digest(new)}"]),
                ("two new signatures", [], [one, new], sorted(f"broken: error-logged {digest(s)}" for s in (one, new))),
                ("a signature that is gone", [one, two], [one], ["not_assessed: changed log"]),
                ("one gone and one new", [one, two], [one, new], [f"broken: error-logged {digest(new)}", "not_assessed: changed log"]),
                ("the same signatures in another order and number", [one, two], [two, one, one], []),
                ("no signatures", [], [], [])):
            with self.subTest(name):
                self.assertEqual(expected, lines(compare.log(record.log(base), record.log(build))))
        for word in STARTS:
            with self.subTest(word):
                expected = [] if word == "started" else [f"broken: outcome-changed started -> {word}"]
                self.assertEqual(expected, lines(compare.start(record.start("started"), record.start(word))))
                self.assertEqual([], lines(compare.start(record.start(word), record.start(word))))
        for word in ("answer", "no-answer", "", "Started"):
            with self.subTest(word), self.assertRaises(ValueError):
                record.start(word)

    def test_nothing_of_a_log_line_is_kept(self):
        kept = record.log(["Could not read /home/runner/secret.txt"])
        self.assertEqual({"signatures": [digest("Could not read /home/runner/secret.txt")]}, {"signatures": kept["signatures"]})
        self.assertNotIn("secret", str(kept))

    def test_the_digest_of_a_tree_of_files(self):
        with tempfile.TemporaryDirectory() as folder:
            demo, extension = Path(folder) / "Demo", Path(folder) / "DemoExt"
            for project in (demo, extension):
                (project / "src" / "Catalogs").mkdir(parents=True)
                (project / "src" / "Catalogs" / "Goods.mdo").write_bytes(b"<mdo/>")
            first = record.tree([demo, extension])
            self.assertRegex(first, r"\A[0-9a-f]{16}\Z")
            self.assertEqual(first, record.tree([extension, demo]))
            (demo / "empty").mkdir()
            self.assertEqual(first, record.tree([demo, extension]))  # a folder without files is not a file
            changes = {
                "a byte of a file": lambda: (demo / "src" / "Catalogs" / "Goods.mdo").write_bytes(b"<mdo />"),
                "a new file": lambda: (demo / ".settings").write_bytes(b""),
                "a file in the other project": lambda: (demo / ".settings").rename(extension / ".settings"),
                "a file under another name": lambda: (extension / ".settings").rename(extension / ".project"),
                "a file that is gone": lambda: (extension / ".project").unlink(),
            }
            seen = [first]
            for name, change in changes.items():
                with self.subTest(name):
                    change()
                    self.assertNotEqual(seen[-1], record.tree([demo, extension]))
                    seen.append(record.tree([demo, extension]))
            self.assertEqual(5, len(set(seen)))  # the file that came and went leaves the tree as it was before it
            self.assertEqual(seen[1], seen[-1])
            self.assertEqual({"wrote": True}, {"wrote": record.files(first, seen[-1])["wrote"]})
            self.assertEqual({"wrote": False}, {"wrote": record.files(first, first)["wrote"]})
            self.assertNotEqual(record.tree([demo]), record.tree([demo / "missing"]))


@needs_launcher
class SideEffectsInAScan(unittest.TestCase):
    def test_side_effects_in_a_scan(self):
        with Stand() as stand:
            quiet = ("--saved-base", str(stand.recorded(a_build(), "b0")), "--base-name", "b0")
            with self.subTest("only the new build writes and logs, every time"):
                run = stand.scan(a_build(**NOISY), a_build(), *quiet)
                self.assertEqual((1, "problems", ["broken: error-logged $log $log", "broken: files-written $files $files"]), (run.code, run.result, run.lines))
                self.assertEqual([digest("Could not read <n> modules")], [row["signature"] for row in run.document["broken"] if "signature" in row])
                self.assertNotIn("Could not read", json.dumps(run.document))
                self.assertEqual((1, 2), (len(run.journal("base", "start")), len(run.journal("head", "start"))), "the base and the build were looked at again")
            with self.subTest("the new build writes and logs in one attempt of two"):
                run = stand.scan(a_build(NOISY), a_build(), *quiet)
                self.assertEqual((3, "incomplete", ["not_checked: not-repeated $files $files", "not_checked: not-repeated $log $log"]), (run.code, run.result, run.lines))
            noisy = ("--saved-base", str(stand.recorded(a_build(**NOISY), "b0")), "--base-name", "b0")
            with self.subTest("only the base writes and logs"):
                run = stand.scan(a_build(), None, *noisy)
                self.assertEqual((0, "clean", ["not_assessed: changed $files files $files", "not_assessed: changed $log log $log"]), (run.code, run.result, run.lines))
                self.assertEqual(1, run.document["scan"]["attempts"], "what the new build no longer does is not looked at again")
            with self.subTest("both write and log"):
                run = stand.scan(a_build(**NOISY), None, *noisy)
                self.assertEqual((0, "clean", []), (run.code, run.result, run.lines))

    def test_a_build_that_does_not_start(self):
        with Stand() as stand:
            kept = stand.recorded(a_build(), "b0")
            for word, turn, limits in NO_START:
                with self.subTest(word):
                    run = stand.scan(a_build(turn, turn), a_build(), "--saved-base", str(kept), "--base-name", "b0", limits=limits)
                    self.assertEqual((1, "problems", [f"broken: outcome-changed started {word} $start $start", f"not_checked: not-reached head {word} $start 3 $start"]),
                                     (run.code, run.result, run.lines))
                    self.assertEqual((1, 2), (len(run.journal("base", "start")), len(run.journal("head", "start"))), "the base was looked at again and started")
                    self.assertFalse({"alpha", "beta", "gamma"} & set(run.called("head")), "no probe is asked of a build that did not start")
            self.assertEqual(set(STARTS) - {"started"}, {word for word, _, _ in NO_START})


if __name__ == "__main__":
    unittest.main()
