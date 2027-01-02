"""The folder and the port of an attempt: the same in every attempt, never shared and never looked for elsewhere.
A scan has the ones of the code; a stand of the tests gives it its own, so that two runs of the tests on one machine
do not take them from each other."""

import dataclasses
import inspect
import os
import socket
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

import scan
from scanner import collect
from stand import FAKE, LIMITS, Stand, build, link, linked, needs_launcher

BUSY = ["not_checked: workspace-busy"]
SOON = dataclasses.replace(LIMITS, free=0.3)  # a test of a place that stays taken waits this long
LINKS = (("a link stands in the place of the folder", True), ("a link to nothing stands in the place of the folder", False))


def a_link(stand: Stand, there: bool) -> tuple:
    """Puts a link in the place of the folder of the attempts: (that place, what the link leads to), or nothing where
    no link can be made. The link leads to a folder, and to nothing when `there` is false."""
    place, behind = stand.box, stand.root / "elsewhere"
    if there:
        behind.mkdir()
    return (place, behind) if link(behind, place) else ()


def not_followed(case: unittest.TestCase, stand: Stand, place: Path, behind: Path, there: bool) -> None:
    """Each of the three ways a link in the place of the folder can go wrong, told apart."""
    case.assertEqual(place, stand.box, "the scan takes what the link leads to for its folder")
    case.assertTrue(linked(place), "the link was removed from the place of the folder")
    case.assertEqual([] if there else None, os.listdir(behind) if behind.exists() else None, "something was made or put behind the link")


class Holder:
    """Something that listens on the port of the attempts, as the EDT of an attempt before would. It lets go once it
    was asked `lets_go_after` times whether it is there; never, when that is None."""

    def __init__(self, port: int, lets_go_after: object = None):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", port))
        self.listener.listen(8)
        self.asked, self.left = 0, lets_go_after
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while self.left is None or self.asked < self.left:
            try:
                self.listener.accept()[0].close()
            except OSError:
                return
            self.asked += 1
        self.listener.close()

    def close(self) -> None:
        self.listener.close()


class ThePlaceOfAScan(unittest.TestCase):
    def test_a_scan_has_the_folder_and_the_port_of_the_code(self):
        place = collect.Place()
        self.assertEqual((Path(tempfile.gettempdir()).resolve() / "release-scan-box", 18765), (place.box, place.port))
        self.assertEqual(place, inspect.signature(scan.main).parameters["place"].default, "a scan that is given none")
        self.assertEqual(place, inspect.signature(collect.attempt).parameters["place"].default)

    def test_a_stand_of_the_tests_has_its_own(self):
        with Stand() as one, Stand() as other:
            self.assertNotEqual(one.place.box, other.place.box)
            self.assertNotEqual(one.place.port, other.place.port)
            for stand in (one, other):
                self.assertNotEqual(collect.Place().port, stand.place.port)
                self.assertIn(stand.root, stand.place.box.parents, "in the folder of the stand, not in the folder for temporary files")
                self.assertEqual(stand.box, stand.place.box)
            made = [collect.identity(FAKE, None, stand.root / "probes.json", stand.place) for stand in (one, other)]
            self.assertEqual(["machine"], [name for name in collect.IDENTITY if made[0][name] != made[1][name]], "an answer may name the folder or the port")
            port = collect.identity(FAKE, None, one.root / "probes.json", collect.Place(one.place.box, other.place.port))
            self.assertEqual(["machine"], [name for name in collect.IDENTITY if port[name] != made[0][name]], "the port alone")

    def test_a_link_in_the_place_of_the_folder_is_not_followed(self):
        for name, there in LINKS:
            with self.subTest(name), Stand() as stand, unittest.mock.patch.object(collect, "listening", lambda port: False):
                place, behind = a_link(stand, there) or self.skipTest("this system lets no link be made")
                self.assertFalse(collect.free(SOON, 1, stand.place), "a link is something in the place of the folder")
                with self.assertRaises(FileExistsError):
                    collect.take(stand.place)
                collect.leave(stand.box)
                not_followed(self, stand, place, behind, there)

    def test_a_folder_in_the_place_of_the_one_the_scan_made_is_not_removed(self):
        with Stand() as stand, unittest.mock.patch.object(collect, "listening", lambda port: False):
            box = collect.take(stand.place)
            box.rename(stand.root / "taken-away")  # another process took the folder of the attempt away and put its own there
            box.mkdir()
            (box / "theirs.txt").write_text("not of this scan", encoding="utf-8")
            collect.leave(box)
            self.assertFalse(collect.free(SOON, 1, stand.place), "the place is taken")
            self.assertEqual("not of this scan", (box / "theirs.txt").read_text(encoding="utf-8"), "a folder the scan did not make was removed")


@needs_launcher
class TheBoxAndThePort(unittest.TestCase):
    def test_the_box_and_the_port(self):
        with self.subTest("the folder is taken"), Stand() as stand:
            stand.box.mkdir()
            (stand.box / "theirs.txt").write_text("not of this scan", encoding="utf-8")
            run = stand.scan(build(), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=SOON)
            self.assertEqual((3, "incomplete", BUSY), (run.code, run.result, run.lines))
            self.assertEqual([], run.journal("head", "start"), "no EDT was started")
            self.assertEqual("not of this scan", (stand.box / "theirs.txt").read_text(encoding="utf-8"), "and nothing of the folder was removed")
            self.assertFalse((stand.root / "kept.json").exists())
        with self.subTest("the port is taken for longer than the scan waits"), Stand() as stand:
            holder = Holder(stand.place.port)
            try:
                run = stand.scan(build(), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=SOON)
            finally:
                holder.close()
            self.assertEqual((3, "incomplete", BUSY), (run.code, run.result, run.lines))
            self.assertEqual([], run.journal("head", "start"), "no EDT was started, on this port or on another")
            self.assertGreater(holder.asked, 1, "the scan waited and asked again")
            self.assertFalse(os.path.lexists(stand.box))
        for name, there in LINKS:
            with self.subTest(name), Stand() as stand:
                place, behind = a_link(stand, there) or self.skipTest("this system lets no link be made; the rows before this one passed")
                run = stand.scan(build(), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=SOON)
                self.assertEqual((3, "incomplete", BUSY), (run.code, run.result, run.lines))
                self.assertEqual([], run.journal("head", "start") + run.journal("head", "initialize-only"), "no EDT was started")
                not_followed(self, stand, place, behind, there)
                self.assertFalse((stand.root / "kept.json").exists())

    def test_every_attempt_has_the_same_folder_and_port(self):
        with Stand() as stand:
            holder = Holder(stand.place.port, lets_go_after=2)  # what held the port lets go of it while the scan waits: the scan goes on
            try:
                run = stand.scan(build(), build())
            finally:
                holder.close()
            self.assertEqual((0, "clean", []), (run.code, run.result, run.lines))
            self.assertEqual(2, holder.asked)
            starts = run.journal("base", "start") + run.journal("head", "start")
            self.assertEqual(2, len(starts))
            self.assertEqual({(str(stand.box / "ws"), str(stand.place.port))}, {(start["data"], start["port"]) for start in starts})
            warmed = run.journal("base", "initialize-only") + run.journal("head", "initialize-only")
            self.assertEqual({str(stand.box / "ws")}, {start["data"] for start in warmed}, "the start that warms EDT up is in the same folder")
            self.assertFalse(os.path.lexists(stand.box), "the folder of the last attempt is gone")


if __name__ == "__main__":
    unittest.main()
