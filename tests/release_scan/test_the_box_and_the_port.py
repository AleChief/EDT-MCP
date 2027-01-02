"""The folder and the port of an attempt: the same in every attempt, never shared and never looked for elsewhere."""

import dataclasses
import os
import socket
import threading
import unittest

from scanner.edt import PORT
from stand import LIMITS, Stand, build, needs_launcher

BUSY = ["not_checked: workspace-busy"]
SOON = dataclasses.replace(LIMITS, free=0.3)  # a test of a place that stays taken waits this long


class Holder:
    """Something that listens on the port of the attempts, as the EDT of an attempt before would. It lets go once it
    was asked `lets_go_after` times whether it is there; never, when that is None."""

    def __init__(self, lets_go_after: object = None):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", PORT))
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
            holder = Holder()
            try:
                run = stand.scan(build(), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=SOON)
            finally:
                holder.close()
            self.assertEqual((3, "incomplete", BUSY), (run.code, run.result, run.lines))
            self.assertEqual([], run.journal("head", "start"), "no EDT was started, on this port or on another")
            self.assertGreater(holder.asked, 1, "the scan waited and asked again")
            self.assertFalse(os.path.lexists(stand.box))
        with self.subTest("a link stands in the place of the folder"), Stand() as stand:
            (stand.root / "elsewhere").mkdir()
            try:
                os.symlink(stand.root / "elsewhere", stand.box, target_is_directory=True)
            except OSError:
                self.skipTest("this system lets no link be made; the rows before this one passed")
            run = stand.scan(build(), None, "--record", str(stand.root / "kept.json"), "--head-name", "c0ffee", limits=SOON)
            self.assertEqual((3, "incomplete", BUSY), (run.code, run.result, run.lines))
            self.assertEqual([], run.journal("head", "start"))
            self.assertTrue(os.path.islink(stand.box) and not os.listdir(stand.root / "elsewhere"), "the link is there and nothing was put behind it")

    def test_every_attempt_has_the_same_folder_and_port(self):
        with Stand() as stand:
            holder = Holder(lets_go_after=2)  # what held the port lets go of it while the scan waits: the scan goes on
            try:
                run = stand.scan(build(), build())
            finally:
                holder.close()
            self.assertEqual((0, "clean", []), (run.code, run.result, run.lines))
            self.assertEqual(2, holder.asked)
            starts = run.journal("base", "start") + run.journal("head", "start")
            self.assertEqual(2, len(starts))
            self.assertEqual({(str(stand.box / "ws"), str(PORT))}, {(start["data"], start["port"]) for start in starts})
            warmed = run.journal("base", "initialize-only") + run.journal("head", "initialize-only")
            self.assertEqual({str(stand.box / "ws")}, {start["data"] for start in warmed}, "the start that warms EDT up is in the same folder")
            self.assertFalse(os.path.lexists(stand.box), "the folder of the last attempt is gone")


if __name__ == "__main__":
    unittest.main()
