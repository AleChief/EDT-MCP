"""Nothing in an answer changes unseen: every edit of an envelope either gives a row or is one the scan is silent about
by a rule of its own - a volatile value, an order left out, a remainder left out, what the JSON parser drops, and the
layout of a text that copies the structure."""

from __future__ import annotations

import copy
import json
import unittest

from scanner import compare, record
from scanner.canon import canon
from scanner.e2e import harness
from tables import LISTS, answer, asked, envelope, observed, refusal, said, text

ROWS = [{"line": 1, "code": "A", "message": "Unknown table"}, {"line": 2, "code": "B", "message": "Unknown field"}, {"line": 2, "code": "B", "message": "Twice"}]
DATA = {"success": True, "count": 2, "ratio": 1.5, "none": None, "name": "Demo", "elapsedMs": 17, "nested": {"flag": False, "deep": {"n": 1}},
        "tags": ["x", "y", "x"], "empty": [], "issues": ROWS, "loose": [{"a": 1}, [2]], "warnings": ["Slow", "Old"], "note": "Two issues"}
RICH = answer(DATA, text("Two issues", annotations={"audience": ["user"]}), {"type": "image", "data": "iVBORw0KGgo=", "mimeType": "image/png"},
              {"type": "resource", "resource": {"uri": "embedded://page.md", "mimeType": "text/markdown", "text": "# Issues\n\n| 1 | A |"}},
              {"type": "resource", "resource": {"uri": "embedded://form.bin", "mimeType": "application/octet-stream", "blob": "AAEC"}}, _meta={"trace": "t1"})
KEYED = {"identity": {"/issues": ["line", "code"]}, "ordered": ["/tags"], "unordered": {"/loose": "a set"}, "unjudged": ["/name"], "exact": ["/note"]}
FAILED = {"code": -32602, "message": "Invalid params", "data": {"param": "n"}, "retry": False}


def places(value: object, at: tuple = ()) -> list:
    """The path of every node of a JSON value, the root left out."""
    inside = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return [found for key, item in inside for found in [(*at, key), *places(item, (*at, key))]]


def edits(subject: dict) -> list:
    """(what was done and where, the edited subject): every node removed, given another type and another value, and a
    member added to every object and array."""
    made = []
    for place in [(), *places(subject)]:
        def edited(change: object) -> dict:
            whole = copy.deepcopy(subject)
            holder = whole
            for key in place[:-1]:
                holder = holder[key]
            change(holder, place[-1]) if place else change({"": whole}, "")
            return whole

        node = subject
        for key in place:
            node = node[key]
        if place:
            made.append((("remove", place), edited(lambda holder, key: holder.pop(key))))
            made.append((("retype", place), edited(lambda holder, key: holder.__setitem__(key, 7 if isinstance(node, str) else "7"))))
        if isinstance(node, bool):
            made.append((("revalue", place), edited(lambda holder, key: holder.__setitem__(key, not node))))
        elif isinstance(node, (int, float, str)):
            made.append((("revalue", place), edited(lambda holder, key: holder.__setitem__(key, node + (1 if isinstance(node, (int, float)) else "!")))))
        elif isinstance(node, dict):
            made.append((("add", place), edited(lambda holder, key: holder[key].__setitem__("zz", 1))))
        elif isinstance(node, list):
            made.append((("add", place), edited(lambda holder, key: holder[key].append("zz"))))
    return made


def letters(sent: str, step: int) -> list:
    """(what was done and where, the edited text): every `step`-th character of an envelope replaced and removed."""
    made = []
    for at in range(0, len(sent), step):
        other = str((int(sent[at]) + 1) % 10) if sent[at].isdigit() else "\t" if sent[at] == " " else "y" if sent[at] == "x" else "x"
        made += [(("replace", at), sent[:at] + other + sent[at + 1:]), (("cut", at), sent[:at] + sent[at + 1:])]
    return made


def subject(sent: str) -> object:
    """What of an envelope the scan accounts for: how the call ended, and the result or the error it carries."""
    outcome, result = harness.read_answer(sent, 1)
    return outcome, None if result is None else canon(result.rpc_error if outcome == "protocol-error" else result.result)


class Edited:
    """One row: an envelope, its probe and the edits of it. `silent` tells the edits a rule of the scan is silent about."""

    def __init__(self, name: str, base: str, made: list, silent: object = None, **declared: object):
        self.name, self.base, self.made, self.declared = name, base, made, declared
        self.silent = silent or (lambda edit: False)

    def check(self, make: object = record.probe, judge: object = compare.probe) -> None:
        probe, wrong = asked(**self.declared), []
        base = observed(self.base, probe, make)
        for edit, sent in self.made:
            sent = sent if isinstance(sent, str) else envelope(**sent)
            build = observed(sent, probe, make)
            differs = (base["fc"], base["fr"]) != (build["fc"], build["fr"])
            expected = subject(sent) != subject(self.base) and not self.silent(edit)
            try:
                difference = judge(base, build)
            except compare.Unclassified:
                wrong.append(f"{edit}: the records differ and the comparison finds nothing")
                continue
            named = any(getattr(difference, name) for name in LISTS)
            if differs != expected:
                wrong.append(f"{edit}: {'a change nobody allowed is not seen' if expected else 'the records differ for no reason'}")
            elif named != differs:
                wrong.append(f"{edit}: {'the records differ and no row says so' if differs else 'rows for equal records'}")
        if wrong:
            raise AssertionError(f"{self.name}: {len(wrong)} of {len(self.made)} edits, the first: {wrong[:5]}")


def nodes(name: str, result: dict = None, error: dict = None, silent: object = None, **declared: object) -> Edited:
    key = "result" if error is None else "error"
    return Edited(name, envelope(**{key: result or error}), [(edit, {key: edited}) for edit, edited in edits(result or error)], silent, **declared)


def again(name: str, base: object, *same: object, **declared: object) -> Edited:
    """A row of edits the scan is silent about, and one it is not, so that the silence is not that of a scan that sees nothing."""
    other = answer({"other": 1}) if isinstance(base, str) else {**base, "isError": True}
    return Edited(name, base if isinstance(base, str) else envelope(base), [*((("same", n), {"result": s} if isinstance(s, dict) else s) for n, s in enumerate(same)),
                                                                          (("other", 0), {"result": other})], lambda edit: edit[0] == "same", **declared)


def backwards(value: object) -> object:
    """The value with the keys of every object in the opposite order."""
    if isinstance(value, dict):
        return {key: backwards(item) for key, item in reversed(value.items())}
    return [backwards(item) for item in value] if isinstance(value, list) else value


WRITTEN = envelope(answer({"count": 2, "ratio": 1.5, "big": 100.0, "name": "Demo"}))
COPIED = {"count": 2, "rows": [{"id": 1}]}

CASES = [
    nodes("every node of an answer", RICH),
    nodes("every node of an answer whose probe declares its arrays", RICH, **{"json": KEYED}),
    nodes("every node of a refusal", refusal("Project not found: Demo", code="E1")),
    nodes("every node of an answer without structure", said(text("Done."), text("Then more."), _meta={"trace": "t1"})),
    nodes("every node of an error of the protocol", error=FAILED),
    nodes("every node of an answer with a volatile value", RICH, json={"volatile": {"/elapsedMs": "a duration", "/nested": "counters"}},
          silent=lambda edit: edit == ("revalue", ("structuredContent", "elapsedMs"))
          or edit[1][:2] == ("structuredContent", "nested") and (len(edit[1]) > 2 or edit[0] == "add")),
    Edited("every character of an answer", envelope(RICH), letters(envelope(RICH), 1)),
    Edited("every character of a refusal", envelope(refusal("Project not found: Demo")), letters(envelope(refusal("Project not found: Demo")), 1)),
    Edited("every character of an error of the protocol", envelope(error=FAILED), letters(envelope(error=FAILED), 1)),
    Edited("every character of an answer whose probe declares its arrays", envelope(RICH), letters(envelope(RICH), 3), **{"json": KEYED}),
    again("what the parser of JSON drops", WRITTEN,
          envelope(backwards(json.loads(WRITTEN)["result"])),
          WRITTEN.replace("1.5", "1.50"), WRITTEN.replace("1.5", "15e-1"), WRITTEN.replace("100.0", "1e2"),
          WRITTEN.replace('"count": 2', '"count": 1, "count": 2'), WRITTEN.replace(" ", "\n ")),
    again("a volatile value of the same type", answer({"elapsedMs": 17, "at": "12:00", "n": 1}),
          answer({"elapsedMs": 90, "at": "12:05", "n": 1}), answer({"elapsedMs": 0.5, "at": "", "n": 1}),
          json={"volatile": {"/elapsedMs": "a duration", "/at": "a time"}}),
    again("an order the probe leaves out", answer({"rows": [{"id": 1}, {"id": 2}, {"id": 3}], "tags": ["x", "y"], "loose": [{"a": 1}, {"b": 2}]}),
          answer({"rows": [{"id": 3}, {"id": 1}, {"id": 2}], "tags": ["y", "x"], "loose": [{"b": 2}, {"a": 1}]}),
          json={"identity": {"/rows": ["id"]}, "unordered": {"/rows": "a set", "/tags": "a set", "/loose": "a set"}}),
    again("a remainder the probe leaves out", answer({"n": 1, "note": "One", "loose": [{"a": 1}]}, text("One at 12:00"), _meta={"trace": "t1"}),
          answer({"n": 1, "note": "1", "loose": [{"a": 2}]}, text("One at 12:05"), _meta={"trace": "t2"}),
          unread={"ignored": "the text names a time"}),
    again("the layout of a text that copies the structure", answer(COPIED, text(json.dumps(COPIED))),
          answer(COPIED, text(json.dumps(COPIED, indent=2))), answer(COPIED, text(json.dumps(backwards(COPIED), separators=(",", ":"))))),
    Edited("items that share a key change places", envelope(answer({"issues": ROWS})),
           [(("swap", 1), {"result": answer({"issues": [ROWS[0], ROWS[2], ROWS[1]]})}), (("swap", 0), {"result": answer({"issues": [ROWS[1], ROWS[0], ROWS[2]]})})],
           json={"identity": {"/issues": ["line", "code"]}}),
]


class EveryDifferenceIsNamed(unittest.TestCase):
    def test_every_difference_is_named(self):
        for case in CASES:
            with self.subTest(case.name):
                case.check()

    def test_a_record_holds_nothing_the_server_said(self):
        told = {"canaryKey": "canary value", "message": "canary wording", "canaryList": ["canary item", {"canaryInner": None}], "rows": [{"id": "canary id"}, {"id": "canary"}]}
        sent = answer(told, text("canary text", canaryField=1), {"type": "canary-kind", "data": "Y2FuYXJ5", "mimeType": "canary/png"},
                      {"type": "resource", "resource": {"uri": "canary://page", "text": "canary page", "blob": "Y2FuYXJ5"}}, _meta={"canary": "canary"}, isError="canary")
        failed = envelope(error={"code": "canary code", "message": "canary", "data": {"canary": 1}, "canaryMore": True})
        for name, declared in (("nothing declared", {}), ("arrays declared", {"json": {"identity": {"/rows": ["id"]}, "unjudged": ["/canaryKey"], "ordered": ["/canaryList"]}}),
                               ("lines in no order", {"unordered_text": "canary"})):
            for said in (sent, failed):
                with self.subTest(name, error=said is failed):
                    kept = json.dumps(observed(said, asked(**declared)))
                    self.assertNotIn("canary", kept.lower())
                    self.assertNotIn("Y2FuYXJ5", kept)
        self.assertNotIn("canary", json.dumps(record.log(["canary in the log"])))

    def test_a_difference_without_a_row_stops_the_scan(self):
        probe = asked()
        base, build = observed(answer({"n": 1}), probe), observed(answer({"n": 2}), probe)
        for name, spoiled in (("a value", {**build, "data": base["data"]}), ("a text", {**observed(answer({"n": 1}, text("new")), probe), "unread": base["unread"]})):
            with self.subTest(name), self.assertRaises(compare.Unclassified):
                compare.probe(base, spoiled)


if __name__ == "__main__":
    unittest.main()
