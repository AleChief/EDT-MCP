"""A place a probe names volatile: compared by presence and type, in the data and in the remainder."""

import json
import unittest

from tables import Case, answer, run, text

TIMED = {"count": 2, "elapsedMs": 17, "stats": {"runs": 3, "last": "12:00"}}
EVENTS = {"events": [{"kind": "start", "at": "12:00"}, {"kind": "stop", "at": "12:05"}]}
MOVES = {"/elapsedMs": "a duration"}


def events(*at: object) -> dict:
    return {"events": [{**event, "at": value} for event, value in zip(EVENTS["events"], at)]}


CASES = [
    Case("a volatile value", answer(TIMED),
         (answer({**TIMED, "elapsedMs": 90}), []),
         (answer({**TIMED, "elapsedMs": 17.5}), []),
         (answer({**TIMED, "elapsedMs": "17"}), ["broken: type-changed /elapsedMs number -> string"]),
         (answer({**TIMED, "elapsedMs": None}), ["broken: type-changed /elapsedMs number -> null"]),
         (answer({**TIMED, "elapsedMs": True}), ["broken: type-changed /elapsedMs number -> boolean"]),
         (answer({k: v for k, v in TIMED.items() if k != "elapsedMs"}), ["lost_fields: key-lost /elapsedMs"]),
         (answer({**TIMED, "elapsedMs": 90, "count": 3}), ["broken: value-changed /count x1"]),
         json={"volatile": MOVES}),
    Case("the same value when the probe does not name it", answer(TIMED),
         (answer({**TIMED, "elapsedMs": 90}), ["broken: value-changed /elapsedMs x1"])),
    Case("a volatile object is one value", answer(TIMED),
         (answer({**TIMED, "stats": {"runs": 4}}), []),
         (answer({**TIMED, "stats": {}}), []),
         (answer({**TIMED, "stats": []}), ["broken: type-changed /stats object -> array"]),
         json={"volatile": {"/stats": "counters of the run"}}),
    Case("a volatile field of every row", answer(EVENTS),
         (answer(events("13:00", "13:05")), []),
         (answer(events("13:00", 5)), ["broken: type-changed /events/*/at string -> number"]),
         (answer({"events": [{"kind": "start", "at": "13:00"}, {"kind": "stop"}]}), ["lost_fields: key-lost /events/*/at"]),
         json={"identity": {"/events": ["kind"]}, "volatile": {"/events/*/at": "a time"}}),
    Case("a volatile field inside an array that is not compared item by item", answer(EVENTS),
         (answer(events("13:00", "13:05")), []),
         (answer(events("13:00", 5)), ["not_assessed: changed rest"]),
         (answer({"events": [{"kind": "start", "at": "13:00"}, {"kind": "stop"}]}), ["not_assessed: changed rest"]),
         json={"volatile": {"/events/*/at": "a time"}}),
    Case("a volatile field of rows that share a key", answer({"events": [{"kind": "tick", "at": "12:00"}, {"kind": "tick", "at": "12:05"}]}),
         (answer({"events": [{"kind": "tick", "at": "13:00"}, {"kind": "tick", "at": "13:05"}]}), []),
         (answer({"events": [{"kind": "tick", "at": "13:00"}, {"kind": "tick", "at": None}]}), ["not_assessed: changed rest"]),
         json={"identity": {"/events": ["kind"]}, "volatile": {"/events/*/at": "a time"}}),
    Case("a volatile value under a name of wording", answer({"note": "Took 17 ms", "n": 1}),
         (answer({"note": "Took 90 ms", "n": 1}), []),
         (answer({"note": 90, "n": 1}), ["broken: type-changed /note string -> number"]),
         json={"volatile": {"/note": "a duration in words"}}),
    Case("a text that copies the structure copies its volatile value too", answer(TIMED, text(json.dumps(TIMED))),
         (answer({**TIMED, "elapsedMs": 90}, text(json.dumps({**TIMED, "elapsedMs": 90}))), []),
         (answer({**TIMED, "elapsedMs": 90}, text(json.dumps(TIMED))), ["not_assessed: changed text"]),
         json={"volatile": MOVES}),
    Case("a volatile value does not reach into a text", answer(TIMED, text("Took 17 ms")),
         (answer({**TIMED, "elapsedMs": 90}, text("Took 90 ms")), ["not_assessed: changed text"]),
         json={"volatile": MOVES}),
]


class Volatile(unittest.TestCase):
    def test_volatile(self):
        run(self, CASES)


if __name__ == "__main__":
    unittest.main()
