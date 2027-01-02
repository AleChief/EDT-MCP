"""What a scan makes on disk it makes in the place it names, never behind a link that stands there: what it keeps of
an attempt for the person at the machine, its result and the observation it keeps of a build, each with its draft, a
build it unpacks, a release it downloads and a settings file of its copy of EDT. The folder of the attempts has tests
of its own, in test_the_box_and_the_port.

A link leads to a folder, to a file or to nothing. Where a system lets only a link to a folder be made, the rows of a
link to a file are skipped."""

import hashlib
import io
import json
import os
import tempfile
import time
import unittest
import unittest.mock
import zipfile
from pathlib import Path

import scan
from scanner import catalogue, collect, publish, release
from scanner.edt import NoServer
from stand import LIMITS, PROBES, Stand, link, linked
from test_confirmation import seen

THEIRS = "not of this scan"
FOLDERS = ("a folder", "nothing")  # what a link in the place of a folder leads to
FILES = ("a folder", "a file", "nothing")  # and a link in the place of a file
PUT = "something was made, put or written behind the link"


def state(path: Path) -> object:
    """What stands here: the names in a folder, the text of a file, None for nothing."""
    if path.is_dir():
        return sorted(os.listdir(path))
    return path.read_text(encoding="utf-8") if path.exists() else None


def archive() -> bytes:
    """A build as a zip."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as made:
        made.writestr("p2.index", "version=1\n")
    return packed.getvalue()


class Silent:
    """An EDT of a test in the place of scanner.edt.Edt: it wrote its log and never answers."""

    def __init__(self, home: Path, box: Path, java: object = None, port: int = 0):
        (box / "edt.log").write_text("the log of an attempt", encoding="utf-8")

    def wait(self, seconds: float, pause: float) -> None:
        raise NoServer

    def stop(self) -> None:
        pass


class NoLinkIsFollowed(unittest.TestCase):
    def behind(self, root: Path, place: Path, kind: str, text: str = THEIRS) -> tuple:
        """Puts a link in `place`: (what it leads to, what stands there). It leads to a folder, to a file with `text`
        or to nothing. The row is skipped where this system lets no such link be made."""
        behind = root / "elsewhere"
        if kind == "a folder":
            behind.mkdir()
        elif kind == "a file":
            behind.write_text(text, encoding="utf-8")
        if not link(behind, place):
            self.skipTest(f"this system lets no link to {kind} be made")
        return behind, state(behind)

    def test_what_is_kept_of_an_attempt(self):
        planned = catalogue.check({"probes": PROBES})
        for place, at, kinds in (("the folder of what is kept", "", (*FOLDERS, None)), ("a copy", "edt.log", FILES)):
            for kind in kinds:
                with self.subTest(f"a link to {kind} in the place of {place}" if kind else "no link"), Stand() as stand, \
                        unittest.mock.patch.object(collect, "Edt", Silent), unittest.mock.patch.object(collect, "listening", lambda port: False):
                    evidence = stand.root / "evidence" / "1-head"
                    (evidence if at else evidence.parent).mkdir(parents=True)
                    behind, before = self.behind(stand.root, evidence / at, kind) if kind else (stand.root / "elsewhere", None)

                    def attempt() -> collect.Attempt:
                        return collect.attempt(stand.root, None, stand.root / "probes.json", planned, LIMITS, 100, None, evidence, stand.place)
                    if kind and not at:
                        self.assertRaises(FileExistsError, attempt)
                        self.assertTrue(linked(evidence), "the link was removed")
                    else:
                        self.assertEqual("server-not-started", attempt().word)
                        self.assertEqual((False, "the log of an attempt"), (linked(evidence / "edt.log"), state(evidence / "edt.log")), "the copy is a file in its own place")
                    self.assertFalse(os.path.lexists(stand.box), "the folder of the attempt is left")
                    self.assertEqual(before, state(behind), PUT)

    def test_the_result_and_its_draft(self):
        for name in ("result.yml", "result.yml.part"):
            for kind in FILES:
                with self.subTest(f"a link to {kind} in the place of {name}"), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder).resolve()
                    out = root / "result.yml"
                    behind, before = self.behind(root, root / name, kind)
                    made = scan.Scan(scan.parsed(["--head", "head-p2", "--base", "base-p2", "--out", str(out), "--cache", str(root / "cache")]), LIMITS, time.monotonic)
                    made.write("incomplete")
                    self.assertEqual((False, "incomplete"), (linked(out), (publish.read(out) or {}).get("scan", {}).get("result")), "the result is a file in its own place")
                    self.assertEqual((False, before), (os.path.lexists(root / "result.yml.part"), state(behind)), PUT)

    def test_the_observation_that_is_kept_and_its_draft(self):
        for name in ("kept.json", "kept.json.part"):
            for kind in FILES:
                with self.subTest(f"a link to {kind} in the place of {name}"), tempfile.TemporaryDirectory() as folder, \
                        unittest.mock.patch.object(scan.Scan, "observe", lambda self, side: scan.Seen(seen())), unittest.mock.patch.object(scan.Scan, "made", lambda self: {}):
                    root = Path(folder).resolve()
                    kept = root / "kept.json"
                    behind, before = self.behind(root, root / name, kind)
                    made = scan.Scan(scan.parsed(["--head", "head-p2", "--record", str(kept), "--head-name", "c0ffee", "--cache", str(root / "cache")]), LIMITS, time.monotonic)
                    self.assertTrue(made.record())
                    self.assertEqual((False, "c0ffee"), (linked(kept), json.loads(kept.read_text(encoding="utf-8"))["revision"]), "what is kept is a file in its own place")
                    self.assertEqual((False, before), (os.path.lexists(root / "kept.json.part"), state(behind)), PUT)

    def test_a_build_unpacked_in_the_cache(self):
        for kind in FOLDERS:
            with self.subTest(f"a link to {kind}"), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                behind, before = self.behind(root, root / "build-0", kind)
                self.assertRaises(FileExistsError, release.unpacked, archive(), root / "build-0")
                self.assertTrue(linked(root / "build-0"), "the link was removed")
                self.assertEqual(before, state(behind), PUT)

    def test_a_release_downloaded_into_the_cache(self):
        data = archive()
        want = hashlib.sha256(data).hexdigest()

        def fetched(url: str) -> bytes:
            return f"{want}  MCP-EDT.v9.9.9.zip\n".encode() if url.endswith("/SHA256SUMS") else data
        for kind in FILES:
            with self.subTest(f"a link to {kind}"), tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(release, "fetch", fetched):
                root = Path(folder).resolve()
                kept = root / "MCP-EDT.v9.9.9.zip"
                behind, before = self.behind(root, kept, kind)
                site, _ = release.released("9.9.9", root)
                self.assertEqual((False, want, ["p2.index"]), (linked(kept), hashlib.sha256(kept.read_bytes()).hexdigest(), state(site)), "the archive is a file in its own place")
                self.assertEqual(before, state(behind), PUT)

    def test_a_settings_file_of_the_copy_of_edt(self):
        ini = "-vm\njre/bin\n-vmargs\n"
        for kind in ("a file", None):
            with self.subTest(f"a link to {kind}" if kind else "no link"), tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(release, "director", lambda *given: True):
                root = Path(folder).resolve()
                home = root / "given"
                for made in (home / "plugins", home / "jre" / "bin"):
                    made.mkdir(parents=True)
                (home / "plugins" / "com._1c.g5.v8.dt.core_28.0.0.jar").touch()
                if kind:
                    behind, before = self.behind(root, home / "1cedt.ini", kind, ini)
                else:
                    behind, before = home / "1cedt.ini", ini
                    behind.write_text(ini, encoding="utf-8")
                copy = release.with_plugin(home, root / "site", root / "run-head", None, time.monotonic() + 100, LIMITS)
                written = (copy / "1cedt.ini").read_text(encoding="utf-8").splitlines()
                self.assertEqual((False, ["-vm", str((home / "jre" / "bin").resolve()), "-vmargs"]), (linked(copy / "1cedt.ini"), written), "the settings file is a file of the copy")
                self.assertEqual(before, state(behind), "the settings file of the given EDT was written")


if __name__ == "__main__":
    unittest.main()
