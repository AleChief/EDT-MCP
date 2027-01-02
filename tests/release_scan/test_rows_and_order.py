"""The items of an array: told apart by a key, counted when they share one, and put in an order or not."""

import json
import unittest

from scanner import catalogue
from tables import Case, answer, run

A = {"line": 1, "code": "A", "sev": "error"}
B = {"line": 2, "code": "B", "sev": "warn"}
C = {"line": 3, "code": "C", "sev": "warn"}
D = {"line": 4, "code": "D", "sev": "info"}
A2 = {"line": 1, "code": "A", "sev": "warn"}  # shares the key of A
BARE = {"line": 5, "sev": "warn"}  # has no field `code`
KEY = {"/issues": ["line", "code"]}
ADDED = "not_assessed: added structured"
MOVED = "not_assessed: changed rest"


def issues(*items: object) -> dict:
    return answer({"issues": list(items)})


def tags(*items: object) -> dict:
    return answer({"tags": list(items)})


def lost(count: int, added: int = 0, field: str = "/issues") -> str:
    return f"lost_fields: row-lost {field} lost {count} added {added}"


def but(item: dict, **changed: object) -> dict:
    return {**item, **changed}


SOURCES = {"sources": [{"name": "T", "fields": [{"name": "f1", "type": "N"}, {"name": "f2", "type": "S"}]}, {"name": "U", "fields": [{"name": "f1", "type": "N"}]}]}
EVENTS = [{"date": f"2026-01-0{day}T10:00:00", "event": "_$Data$_.Update", "user": "one"} for day in (3, 2, 1)]


def of_the_scan(probe: str) -> dict:
    """What the catalogue of the scan declares for the answer to one of its probes."""
    return next(entry["json"] for entry in json.loads(catalogue.FILE.read_text(encoding="utf-8"))["probes"] if entry["id"] == probe)


CASES = [
    Case("the events in another order than the call asked for, by the catalogue of the scan", answer({"events": EVENTS}),
         (answer({"events": EVENTS[::-1]}), ["broken: order-changed /events"]),
         (answer({"events": EVENTS[:2]}), [lost(1, field="/events")]),
         json=of_the_scan("get_event_log.order")),
    Case("an order the probe asks to compare", issues(A, B, C),
         (issues(B, A, C), ["broken: order-changed /issues"]),
         (issues(C, B, A), ["broken: order-changed /issues"]),
         (issues(A, C), [lost(1)]),
         (issues(C, A), [lost(1), "broken: order-changed /issues"]),
         (issues(D, A, B, C), [ADDED]),
         (issues(A, D, B, C, D), [ADDED]),
         json={"identity": KEY, "ordered": ["/issues"]}),
    Case("an order the probe leaves out", issues(A, B, C),
         (issues(C, A, B), []),
         (issues(C, but(A, sev="warn"), B), ["broken: value-changed /issues/*/sev x1"]),
         (issues(C, B), [lost(1)]),
         json={"identity": KEY, "unordered": {"/issues": "a set of problems"}}),
    Case("an order the probe says nothing about", issues(A, B, C),
         (issues(B, A, C), [MOVED]),
         (issues(D, A, B, C), [ADDED]),
         (issues(A, D, B, C, but(D, line=9)), [ADDED]),
         (issues(B, A, C, D), [ADDED, MOVED]),
         (issues(B, A), [lost(1)]),
         json={"identity": KEY}),
    Case("an item is lost, added, repeated, or changes its key", issues(A, B, C),
         (issues(A, B), [lost(1)]),
         (issues(B), [lost(2)]),
         (issues(), [lost(3)]),
         (issues(A, B, C, C), [ADDED]),
         (issues(A, but(B, line=20), C), [lost(1, 1), ADDED]),
         (issues(A, but(B, code="b"), C), [lost(1, 1), ADDED]),
         (issues(A, but(B, line="2"), C), [lost(1, 1), ADDED]),
         json={"identity": KEY}),
    Case("a value under a key", issues(A, B, C),
         (issues(but(A, sev="fatal"), B, C), ["broken: value-changed /issues/*/sev x1"]),
         (issues(but(A, sev="fatal"), but(B, sev="fatal"), C), ["broken: value-changed /issues/*/sev x2"]),
         (issues(but(A, sev=1), B, C), ["broken: type-changed /issues/*/sev string -> number"]),
         (issues(but(A, fix=True), but(B, fix=True), but(C, fix=False)), [ADDED]),
         (issues(A, {"line": 2, "code": "B"}, C), ["lost_fields: key-lost /issues/*/sev"]),
         json={"identity": KEY}),
    Case("an item without a field of the key", issues(A, BARE),
         (issues(A, but(BARE, sev="error")), ["broken: value-changed /issues/*/sev x1"]),
         (issues(A, but(BARE, code="E")), [lost(1, 1), ADDED]),
         (issues(A, but(BARE, code=None)), [lost(1, 1), ADDED]),
         (issues({"line": 1, "sev": "error"}, BARE), [lost(1, 1), ADDED]),
         (issues(A), [lost(1)]),
         json={"identity": KEY}),
    Case("an item that is no object", issues(A, "tail", 5),
         (issues(but(A, sev="warn"), "tail", 5), ["broken: value-changed /issues/*/sev x1"]),
         (issues(A, "end", 5), [lost(1, 1), ADDED]),
         (issues(A, "tail", 5.0), [lost(1, 1), ADDED]),
         (issues(A, "tail"), [lost(1)]),
         (issues(A, "tail", 5, 5), [ADDED]),
         json={"identity": KEY}),
    Case("items that share a key are counted", issues(A, A2, B),
         (issues(but(A, fix=True), but(A2, fix=True), B), [MOVED, "coverage: unobserved"]),
         (issues(A2, A, B), [MOVED]),
         (issues(A, but(A2, sev="info"), B), [MOVED]),
         (issues(A, B), [lost(1)]),
         (issues(A2, B), [lost(1)]),
         (issues(B), [lost(2)]),
         (issues(A, A2, A2, B), [ADDED]),
         (issues(A, A2, but(B, sev="info")), ["broken: value-changed /issues/*/sev x1"]),
         json={"identity": KEY}),
    Case("two items where the base had one with their key", issues(A, B),
         (issues(A, A2, B), [ADDED, "coverage: data"]),
         json={"identity": KEY}),
    Case("items with a key inside items with a key", answer(SOURCES),
         (answer({"sources": [{"name": "T", "fields": [{"name": "f1", "type": "N"}, {"name": "f2", "type": "D"}]}, SOURCES["sources"][1]]}),
          ["broken: value-changed /sources/*/fields/*/type x1"]),
         (answer({"sources": [{"name": "T", "fields": [{"name": "f1", "type": "N"}]}, {"name": "U", "fields": []}]}), [lost(2, 0, "/sources/*/fields")]),
         (answer({"sources": [SOURCES["sources"][0]]}), [lost(1, 0, "/sources")]),
         json={"identity": {"/sources": ["name"], "/sources/*/fields": ["name"]}}),
    Case("scalars are their own keys", tags("x", "y", "z"),
         (tags("y", "x", "z"), [MOVED, "coverage: data"]),
         (tags("x", "y"), [lost(1, 0, "/tags")]),
         (tags("x", "y", "z", "z"), [ADDED]),
         (tags("x", "y", "Z"), [lost(1, 1, "/tags"), ADDED]),
         (tags("x", "y", 1), [lost(1, 1, "/tags"), ADDED]),
         (tags("w", "x", "y", "z"), [ADDED]),
         (tags(), [lost(3, 0, "/tags")])),
    Case("an object where the base had a scalar", tags("x", "y", "z"),
         (tags("x", "y", {"z": 1}), [lost(1, 1, "/tags"), ADDED]),
         (tags("x", "y", "z", ["z"]), [ADDED]),
         (tags({"x": 1}, {"y": 1}, {"z": 1}), [lost(3, 3, "/tags"), ADDED])),
    Case("scalars in an order the probe asks to compare", tags("x", "y", "z"),
         (tags("y", "x", "z"), ["broken: order-changed /tags"]),
         (tags("x", "w", "y", "z"), [ADDED]),
         json={"ordered": ["/tags"]}),
    Case("scalars in an order the probe leaves out", tags("x", "y", "z"),
         (tags("z", "y", "x"), []),
         (tags("z", "y"), [lost(1, 0, "/tags")]),
         json={"unordered": {"/tags": "a set"}}),
    Case("objects without a key are not compared item by item", issues(A, B, C),
         (issues(A, but(B, sev="info"), C), [MOVED, "coverage: unobserved"]),
         (issues(A, B), [MOVED]),
         (issues(B, A, C), [MOVED]),
         (issues(A, B, C, D), [MOVED]),
         (issues("a", "b", "c"), [MOVED]),
         (issues(), [MOVED]),
         (answer({"issues": {}}), ["broken: type-changed /issues array -> object"])),
    Case("objects without a key in an order the probe leaves out", issues(A, B, C),
         (issues(C, B, A), []),
         (issues(C, B, but(A, sev="info")), [MOVED]),
         json={"unordered": {"/issues": "a set of problems"}}),
    Case("an order left out inside items that are compared whole", answer({"loose": [{"tags": ["x", "y"]}, {"tags": ["z"]}]}),
         (answer({"loose": [{"tags": ["y", "x"]}, {"tags": ["z"]}]}), []),
         (answer({"loose": [{"tags": ["y", "w"]}, {"tags": ["z"]}]}), [MOVED]),
         json={"unordered": {"/loose/*/tags": "a set"}}),
    Case("arrays in an array", answer({"grid": [[1, 2], [3, 4]]}),
         (answer({"grid": [[1, 2], [3, 5]]}), [MOVED, "coverage: unobserved"]),
         (answer({"grid": [[3, 4], [1, 2]]}), [MOVED])),
]


class RowsAndOrder(unittest.TestCase):
    def test_rows_and_order(self):
        run(self, CASES)


if __name__ == "__main__":
    unittest.main()
