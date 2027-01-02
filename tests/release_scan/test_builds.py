"""The builds a scan compares and the EDT they run in: a published release is checked against its checksums on every
use, a build or an EDT that cannot be prepared ends the scan with the code of what was missing, and an installation
that takes longer than its limit is stopped. The first table is run on scanner.release with the network replaced; the
second through scan.main()."""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import http.client
import io
import json
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
import unittest.mock
import urllib.error
import zipfile
from pathlib import Path

import scan
from scanner import publish, release
from stand import FAKE, LIMITS, Stand, build, needs_launcher

NAME = "MCP-EDT.v1.2.3.zip"
FOREVER = 1e18  # the end of a budget that never ends


def packed(files: dict) -> bytes:
    """A zip of a build."""
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return made.getvalue()


def eclipse() -> bytes:
    """An archive as the Eclipse Platform comes in: a folder `eclipse`."""
    made = io.BytesIO()
    with tarfile.open(fileobj=made, mode="w:gz") as archive:
        member = tarfile.TarInfo("eclipse/plugins/com._1c.g5.v8.dt.core_28.0.0.jar")
        archive.addfile(member, io.BytesIO(b""))
    return made.getvalue()


def java(folder: Path, version: str = "25.0.1") -> Path:
    """A folder of a JDK of this version."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "release").write_text(f'JAVA_VERSION="{version}"\n', encoding="utf-8")
    return folder


class Builds(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box = Path(folder.name).resolve()
        self.cache = self.box / "cache"

    def refused(self, code: str):
        """What follows cannot be prepared, for this reason."""
        return self.assertRaisesRegex(release.Unavailable, f"^{code}$")

    def test_builds(self):
        good = packed({"p2.index": "x"})
        sums, asked = f"{hashlib.sha256(good).hexdigest()}  {NAME}\n{'0' * 64}  other-{NAME}\n", []

        def fetch(url: str) -> bytes:
            asked.append(url.rsplit("/", 1)[1])
            return sums.encode() if url.endswith("SHA256SUMS") else good

        with unittest.mock.patch.object(release, "fetch", fetch):
            with self.subTest("a release is downloaded once and checked on every use"):
                site, digest = release.plugin("v1.2.3", self.cache)
                self.assertEqual(("x", hashlib.sha256(good).hexdigest()), ((site / "p2.index").read_text(encoding="utf-8"), digest))
                (site / "p2.index").write_text("changed", encoding="utf-8")
                release.plugin("1.2.3", self.cache)
                self.assertEqual("x", (site / "p2.index").read_text(encoding="utf-8"), "unpacked again from the archive that was checked: a kept folder proves nothing")
                self.assertEqual(["SHA256SUMS", NAME, "SHA256SUMS"], asked)
            with self.subTest("a kept archive that is not the release is downloaded again"):
                (self.cache / NAME).write_bytes(b"damaged")
                release.plugin("1.2.3", self.cache)
                self.assertEqual((good, ["SHA256SUMS", NAME]), ((self.cache / NAME).read_bytes(), asked[3:]))
            with self.subTest("release-checksum-mismatch: what was downloaded is not what the release lists"), self.refused("release-checksum-mismatch"):
                sums = sums.replace(sums[:8], "deadbeef")
                release.plugin("1.2.3", self.cache)
            self.assertFalse((self.cache / NAME).exists(), "an archive that failed the check is not kept")
            with self.subTest("release-checksum-mismatch: the release does not list the archive"), self.refused("release-checksum-mismatch"):
                sums = f"{hashlib.sha256(good).hexdigest()}  another.zip\n"
                release.plugin("1.2.3", self.cache)
        for name, error in (("the site does not answer", urllib.error.URLError("no route to host")), ("the answer is cut short", http.client.IncompleteRead(b"")),
                            ("the connection is reset", ConnectionResetError())):
            with self.subTest(f"release-not-downloaded: {name}"), unittest.mock.patch.object(release, "fetch", side_effect=error), self.refused("release-not-downloaded"):
                release.plugin("1.2.3", self.cache)
        with self.subTest("build-not-found: a folder that is not a p2 repository"), self.refused("build-not-found"):
            (self.box / "folder").mkdir()
            release.plugin(str(self.box / "folder"), self.cache)
        with self.subTest("build-not-found: nothing is there"), self.refused("build-not-found"):
            release.plugin(str(self.box / "nothing"), self.cache)
        with self.subTest("a build that is a zip is unpacked; one that is a folder is used where it is, and told apart by what is in it"):
            (self.box / "build.zip").write_bytes(good)
            site, digest = release.plugin(str(self.box / "build.zip"), self.cache)
            self.assertEqual(("x", hashlib.sha256(good).hexdigest(), self.cache), ((site / "p2.index").read_text(encoding="utf-8"), digest, site.parent))
            same, first = release.plugin(str(site), self.cache)
            (site / "p2.index").write_text("y", encoding="utf-8")
            self.assertEqual((site, True), (same, first != release.plugin(str(site), self.cache)[1]))

        jdk, linux = java(self.box / "jdk"), unittest.mock.patch.multiple(release.platform, system=lambda: "Linux", machine=lambda: "x86_64")
        for name, given, machine in (("no JDK to run the installation with", None, ("Linux", "x86_64")), ("a machine EDT is not installed on by the scan", jdk, ("Windows", "AMD64")),
                                     ("a Linux of another kind", jdk, ("Linux", "aarch64"))):
            with self.subTest(f"edt-not-given: {name}"), unittest.mock.patch.multiple(release.platform, system=lambda: machine[0], machine=lambda: machine[1]), \
                    unittest.mock.patch.object(release, "fetch", side_effect=AssertionError("nothing is downloaded")), self.refused("edt-not-given"):
                release.base("2026.2", given, self.cache, FOREVER, LIMITS)
        with self.subTest("edt-not-given: an EDT the scan knows no update site of"), linux, self.refused("edt-not-given"):
            release.base("2031.1", jdk, self.cache, FOREVER, LIMITS)
        archive = eclipse()
        with linux, contextlib.redirect_stdout(io.StringIO()), unittest.mock.patch.object(release, "ECLIPSE_SHA512", hashlib.sha512(archive).hexdigest()):
            with self.subTest("edt-not-installed: the platform is not downloaded"), unittest.mock.patch.object(release, "fetch", side_effect=urllib.error.URLError("x")), self.refused("edt-not-installed"):
                release.base("2026.2", jdk, self.cache, FOREVER, LIMITS)
            with self.subTest("edt-not-installed: what was downloaded is not the platform"), unittest.mock.patch.object(release, "fetch", return_value=archive + b"more"), self.refused("edt-not-installed"):
                release.base("2026.2", jdk, self.cache, FOREVER, LIMITS)
            with unittest.mock.patch.object(release, "fetch", return_value=archive):
                with self.subTest("edt-not-installed: the components of EDT are not installed"), unittest.mock.patch.object(release, "director", return_value=False) as director, \
                        self.refused("edt-not-installed"):
                    release.base("2026.2", jdk, self.cache, FOREVER, LIMITS)
                self.assertEqual((release.repos("2026.2"), ",".join(release.IUS), 5), (director.call_args.args[2], director.call_args.args[3], director.call_args.args[5]))
                self.assertFalse((self.cache / "edt-2026.2" / "ready").exists(), "an EDT that was not installed whole is not kept for the next run")
                with self.subTest("an EDT that was installed is kept"), unittest.mock.patch.object(release, "director", return_value=True):
                    home = release.base("2026.2", jdk, self.cache, FOREVER, LIMITS)
                    self.assertEqual((self.cache / "edt-2026.2" / "eclipse", "28.0.0"), (home, release.build_of(home)))
            ready = self.cache / "edt-2026.2" / "ready"
            kept = json.loads(ready.read_text(encoding="utf-8"))
            with unittest.mock.patch.object(release, "fetch", side_effect=urllib.error.URLError("x")):
                with self.subTest("the kept EDT is used as it is: nothing is downloaded"):
                    self.assertEqual(home, release.base("2026.2", jdk, self.cache, FOREVER, LIMITS))
                for spoiled in ("java", "units", "repositories", "eclipse", "machine", "edt"):
                    with self.subTest(f"a kept EDT that would be installed otherwise now is not used: {spoiled}"), self.refused("edt-not-installed"):
                        ready.write_text(json.dumps({**kept, spoiled: "another"}), encoding="utf-8")
                        release.base("2026.2", jdk, self.cache, FOREVER, LIMITS)

        site = self.box / "site"
        site.mkdir()
        with self.subTest("edt-not-supported: an EDT of a line the scan knows no update site of"), self.refused("edt-not-supported"):
            future = self.box / "future"
            (future / "plugins").mkdir(parents=True)
            (future / "plugins" / "com._1c.g5.v8.dt.core_99.0.0.jar").touch()
            release.with_plugin(future, site, self.box / "run", None, FOREVER, LIMITS)
        self.assertFalse((self.box / "run").exists(), "no copy is made of an EDT the build cannot be installed into")
        for name, works, asked in (("from its own repository alone", [True], 1), ("with the repositories of EDT, when it needs what this EDT does not have", [False, True], 2)):
            with self.subTest(f"a build is installed into a copy of EDT {name}"), unittest.mock.patch.object(release, "director", side_effect=works) as director:
                before = sorted(entry.name for entry in FAKE.iterdir())
                self.assertEqual(self.box / "run" / "edt", release.with_plugin(FAKE, site, self.box / "run", None, FOREVER, LIMITS))
                self.assertEqual(before, sorted(entry.name for entry in FAKE.iterdir()), "the given EDT is not changed")
                self.assertEqual([([site.as_uri()], 1), ([site.as_uri(), *release.repos("2026.2")], 3)][:asked], [(call.args[2], call.args[5]) for call in director.call_args_list])
                self.assertTrue(all(call.args[0] == self.box / "run" / "edt" for call in director.call_args_list), "it is the copy that is installed into")
        with self.subTest("plugin-not-installed: neither way"), unittest.mock.patch.object(release, "director", return_value=False), self.refused("plugin-not-installed"):
            release.with_plugin(FAKE, site, self.box / "run", None, FOREVER, LIMITS)

    def test_an_installation_past_its_limit_is_stopped(self):
        sleeping = [sys.executable, "-c", "import time; time.sleep(60)"]
        with open(self.box / "log", "wb") as log:
            began = time.monotonic()
            self.assertIsNone(release.limited(sleeping, log, 1), "it ran past its limit")
            self.assertLess(time.monotonic() - began, 30, "and was stopped, not waited for")
            self.assertEqual(0, release.limited([sys.executable, "-c", "pass"], log, 30), "one that ends in time is told by its code")
            with unittest.mock.patch.object(release.subprocess, "Popen", side_effect=AssertionError("nothing is started")):
                self.assertIsNone(release.limited(sleeping, log, 0), "with no time left nothing is started")

    def test_without_an_edt(self):
        for name, options, machine, code in (("edt-not-given: no EDT and no JDK to install one with", [], ("Linux", "x86_64"), "edt-not-given"),
                                             ("edt-not-installed: the platform is not downloaded", ["--java", "jdk"], ("Linux", "x86_64"), "edt-not-installed")):
            with self.subTest(name), Stand() as stand, unittest.mock.patch.multiple(release.platform, system=lambda: machine[0], machine=lambda: machine[1]), \
                    unittest.mock.patch.object(release, "fetch", side_effect=urllib.error.URLError("x")), contextlib.redirect_stdout(io.StringIO()):
                out = stand.root / "result.yaml"
                argv = ["--head", str(stand.site("head", build())), "--base", str(stand.site("base", build())), "--probes", str(stand.root / "probes.json"), "--out", str(out),
                        "--cache", str(stand.root / "cache"), *(str(java(stand.root / option)) if option == "jdk" else option for option in options)]
                ended = scan.main(argv, LIMITS, place=stand.place)
                read = publish.read(out)
                self.assertEqual((3, "incomplete", [{"code": code}], 3), (ended, read["scan"]["result"], read["not_checked"], read["coverage"]["not_compared"]))



@needs_launcher
class ABuildThatCannotBePrepared(unittest.TestCase):
    def test_a_scan_that_cannot_be_set_up_compares_nothing(self):
        def scanned(stand: Stand, *options: str, head: object = None, **limits: float) -> tuple:
            run = stand.scan(build() if head is None else head, build(), *options, limits=dataclasses.replace(LIMITS, **limits))
            return run.code, run.result, run.lines, run.coverage["not_compared"], len(run.journal("head", "start"))

        def ended(code: str) -> tuple:
            return 3, "incomplete", [f"not_checked: {code}"], 3, 0

        with self.subTest("build-not-found"), Stand() as stand:
            self.assertEqual(ended("build-not-found"), scanned(stand, "--head", str(stand.root / "no such build")))
        with self.subTest("release-not-downloaded"), Stand() as stand, unittest.mock.patch.object(release, "fetch", side_effect=urllib.error.URLError("x")):
            self.assertEqual(ended("release-not-downloaded"), scanned(stand, "--head", "9.9.9"))
        with self.subTest("release-checksum-mismatch"), Stand() as stand, unittest.mock.patch.object(release, "fetch", return_value=b"0  MCP-EDT.v9.9.9.zip\n"):
            self.assertEqual(ended("release-checksum-mismatch"), scanned(stand, "--head", "9.9.9"))
        with self.subTest("edt-not-supported"), Stand() as stand:
            future = stand.root / "future"
            shutil.copytree(FAKE, future)
            for marker in (future / "plugins").iterdir():
                marker.rename(marker.with_name("com._1c.g5.v8.dt.core_99.0.0.jar"))
            self.assertEqual(ended("edt-not-supported"), scanned(stand, "--edt", str(future)))
        with self.subTest("plugin-not-installed: the build is not installed"), Stand() as stand, unittest.mock.patch.object(release, "AGAIN", 0), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ended("plugin-not-installed"), scanned(stand, head={"install": "fail"}))
        with self.subTest("plugin-not-installed: an installation that never ends is stopped at its limit, each time it is tried"), Stand() as stand, unittest.mock.patch.object(release, "AGAIN", 0):
            began = time.monotonic()
            self.assertEqual(ended("plugin-not-installed"), scanned(stand, head={"install": "hang"}, install=1))
            self.assertLess(time.monotonic() - began, 60)


if __name__ == "__main__":
    unittest.main()
