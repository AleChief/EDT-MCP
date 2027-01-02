"""What an attempt does beside answering: the files it writes, the errors the plugin logs and how far the start got."""

import tempfile
import unittest
from pathlib import Path

from scanner import compare, record
from scanner.canon import digest
from tables import told

STARTS = ("started", "server-not-started", "tools-list-failed", "fixture-not-loaded", "fixture-not-settled")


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


if __name__ == "__main__":
    unittest.main()
