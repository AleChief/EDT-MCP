"""A server that keeps sending, a byte now and then, never runs into the limit of a silent connection: the scan has a
limit of its own for an answer and for /health, and a limit for an attempt that writes nothing. Run against a server
that does so, through the client the e2e suite calls the tools with."""

from __future__ import annotations

import dataclasses
import socketserver
import threading
import time
import unittest

from scanner import edt
from stand import LIMITS, Stand, build, needs_launcher

# A connection may be silent for two seconds and an attempt may write nothing for four: the server below is never
# silent for that long, and is stopped all the same. The base, which is not slow, starts in the time any stand gives.
SHORT = dataclasses.replace(LIMITS, call=2, stall=4)
# How long a server that never answers on /health is waited for. The base is given the same, and answers at once.
NO_START = dataclasses.replace(LIMITS, start=8)
TRICKLE = {"calls": {"gamma": {"does": "trickle"}}}


class Endless(socketserver.StreamRequestHandler):
    """Answers any request with headers that never end."""

    def handle(self) -> None:
        try:
            self.wfile.write(b"HTTP/1.1 200 OK\r\n")
            while True:
                self.wfile.write(b"X-Wait: more\r\n")
                time.sleep(0.1)
        except OSError:
            pass


class Deadlines(unittest.TestCase):
    def test_a_health_answer_that_never_ends(self):
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Endless) as server:
            server.daemon_threads, server.block_on_close = True, False
            threading.Thread(target=server.serve_forever, daemon=True).start()
            began = time.monotonic()
            self.assertFalse(edt.healthy(server.server_address[1], 1), "a server that has not answered within the limit is not healthy, however much it sent")
            self.assertLess(time.monotonic() - began, 10)
            server.shutdown()

    @needs_launcher
    def test_deadlines(self):
        with self.subTest("an answer that comes a byte at a time is no answer"), Stand() as stand:
            began = time.monotonic()
            run = stand.scan(build(**TRICKLE), build(), limits=SHORT)
            self.assertEqual((1, "problems", ["broken: outcome-changed answer no-answer gamma gamma.all", "not_checked: not-reached head no-answer gamma 1 gamma.all"]),
                             (run.code, run.result, run.lines), "the build gives no answer where the base, observed twice, gives one")
            self.assertEqual(2, len(run.journal("head", "start")), "the attempt is stopped and repeated once")
            self.assertLess(time.monotonic() - began, 120, "it is stopped at the limit of the scan, not when the server is done")
        with self.subTest("once: the repeat is compared"), Stand() as stand:
            run = stand.scan(build(TRICKLE), build(), limits=SHORT)
            self.assertEqual((0, "clean", ["not_assessed: retried head no-answer gamma gamma.all"]), (run.code, run.result, run.lines))
        with self.subTest("/health that never ends: the server has not started"), Stand() as stand:
            began = time.monotonic()
            run = stand.scan(build(start="slow"), build(), limits=NO_START)
            self.assertEqual((1, "problems", ["broken: outcome-changed started server-not-started $start $start", "not_checked: not-reached head server-not-started $start 3 $start"]),
                             (run.code, run.result, run.lines))
            self.assertEqual([], run.called("head"), "no tool is called on a server that did not start")
            self.assertLess(time.monotonic() - began, 120)


if __name__ == "__main__":
    unittest.main()
