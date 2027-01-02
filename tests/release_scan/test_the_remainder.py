"""What an answer holds beside its structured content: the kinds of its content and the parts that are not read."""

import json
import unittest

from tables import Case, answer, run, said, text

DATA = {"count": 2, "note": "Two modules", "rows": [{"id": 1}, {"id": 2}]}
PNG = {"type": "image", "data": "iVBORw0KGgo=", "mimeType": "image/png"}
PAGE = {"type": "resource", "resource": {"uri": "embedded://page.md", "mimeType": "text/markdown", "text": "# Modules\n\n| a |\n| b |"}}
BLOB = {"type": "resource", "resource": {"uri": "embedded://form.bin", "mimeType": "application/octet-stream", "blob": "AAEC"}}
TEXT, PROSE, LAYOUT, REST = ("not_assessed: changed " + part for part in ("text", "prose", "layout", "rest"))
MORE = "not_assessed: added content"
SHAPE = "broken: shape-changed"


def page(body: str, **more: object) -> dict:
    return {"type": "resource", "resource": {**PAGE["resource"], "text": body, **more}}


def full(structured: object = DATA, *content: dict, **more: object) -> dict:
    return answer(structured, *content or (text("Two modules"), PNG), **more)


CASES = [
    Case("each part changes alone", full(_meta={"trace": "t1"}),
         (full(DATA, text("2 modules"), PNG, _meta={"trace": "t1"}), [TEXT]),
         (full({**DATA, "note": "2 modules"}, _meta={"trace": "t1"}), [PROSE]),
         (full(DATA, text("Two modules"), {**PNG, "data": "iVBORw0KGgp="}, _meta={"trace": "t1"}), [LAYOUT]),
         (full(_meta={"trace": "t2"}), [REST]),
         (full(), [REST]),
         (full(DATA, text("Two modules", annotations={"audience": ["user"]}), PNG, _meta={"trace": "t1"}), [REST]),
         (full({**DATA, "rows": [{"id": 1}, {"id": 3}]}, _meta={"trace": "t1"}), [REST]),
         (full({**DATA, "note": "2 modules"}, text("2 modules"), {**PNG, "data": "AA=="}, _meta={}), [LAYOUT, PROSE, REST, TEXT])),
    Case("the text of an embedded resource is a text", said(PAGE),
         (said(page("# Modules\n\n| a |\n| c |")), [TEXT]),
         (said(page("# Modules\n\n| b |\n| a |")), [TEXT]),
         (said(page(PAGE["resource"]["text"], uri="embedded://other.md")), [REST]),
         (said(page(PAGE["resource"]["text"], mimeType="text/plain")), [REST])),
    Case("a text that copies the structure is not a text of its own", full(DATA, text(json.dumps(DATA))),
         (full(DATA, text(json.dumps(DATA, indent=2))), []),
         (full(DATA, text(json.dumps(DATA, sort_keys=True, separators=(",", ":")))), []),
         (full({**DATA, "count": 3}, text(json.dumps({**DATA, "count": 3}, indent=1))), ["broken: value-changed /count x1"]),
         (full(DATA, text(json.dumps({**DATA, "count": 3}))), [TEXT]),
         (full(DATA, text(json.dumps(DATA) + " ")), []),
         (full(DATA, text(json.dumps(DATA) + ".")), [TEXT]),
         (full(DATA, text("")), [TEXT]),
         (full(DATA, {"type": "text"}), [TEXT])),
    Case("a copy that stops being one", full(DATA, text(json.dumps({**DATA, "count": 3}))),
         (full(DATA, text(json.dumps(DATA))), [TEXT])),
    Case("a probe that leaves its remainder out", full(_meta={"trace": "t1"}),
         (full({**DATA, "note": "2 modules"}, text("2 modules"), {**PNG, "data": "AA=="}, _meta={"trace": "t2"}), []),
         (full({**DATA, "count": 3}, text("3 modules"), PNG), ["broken: value-changed /count x1"]),
         (full(DATA, text("Two modules"), text("and a picture"), PNG), [MORE]),
         (full({**DATA, "more": 1}, text("2 modules"), PNG), ["not_assessed: added structured"]),
         (full({**DATA, "more": 1, "note": "2 modules", "rows": [{"id": 9}]}), ["not_assessed: added structured"]),
         (full({**DATA, "rows": [{"id": 1}, {"id": 3}]}), []),
         (full({**DATA, "rows": [1, 2]}), [REST]),  # the items became keys of their own: what is compared shows it
         (full({**DATA, "rows": []}), [REST]),
         unread={"ignored": "the text names a time"}),
    Case("a change of the remainder beside a finding is not named", full(),
         (full({**DATA, "count": 3}, text("3 modules"), PNG), ["broken: value-changed /count x1"]),
         (full({k: v for k, v in DATA.items() if k != "count"}, text("modules"), PNG, _meta={}), ["lost_fields: key-lost /count"]),
         (full(DATA, text("3 modules"), {**PNG, "mimeType": "image/jpeg"}), [SHAPE]),
         (answer(DATA, text("3 modules"), PNG, isError=True), ["broken: outcome-changed answer -> refusal"])),
    Case("what is added is always named", full(),
         (full({**DATA, "count": 3, "more": 1}), ["broken: value-changed /count x1", "not_assessed: added structured"]),
         (full({**DATA, "count": 3}, text("Two modules"), PNG, text("more")), ["broken: value-changed /count x1", MORE]),
         (full({**DATA, "more": 1}, text("2 modules"), PNG, text("more")), ["not_assessed: added structured", MORE, TEXT])),
    Case("the kinds of the content", said(text("a"), PNG, BLOB),
         (said(text("a"), text("new"), PNG, BLOB), [MORE]),
         (said(text("new"), text("a"), PNG, BLOB), [MORE, TEXT]),
         (said(text("a"), PNG, BLOB, PNG), [MORE]),
         (said(text("a"), PNG, PAGE, BLOB), [MORE]),
         (said(text("a"), BLOB), [SHAPE]),
         (said(PNG, text("a"), BLOB), [SHAPE]),
         (said(text("a"), {**PNG, "mimeType": "image/jpeg"}, BLOB), [SHAPE]),
         (said(text("a"), {**PNG, "type": "audio"}, BLOB), [SHAPE]),
         (said(text("a"), PNG, {"type": "resource", "resource": {**BLOB["resource"], "mimeType": "image/png"}}), [SHAPE]),
         (said(text("a"), PNG, {"type": "resource", "resource": {**BLOB["resource"], "blob": "AAED"}}), [LAYOUT]),
         (said(text("a"), PNG, {"type": "resource", "resource": {**BLOB["resource"], "uri": "embedded://other.bin"}}), [REST]),
         (said(), [SHAPE]),
         ({"isError": False}, [SHAPE])),
    Case("no content is not an empty content", said(),
         ({"isError": False}, [REST]),
         ({"content": None, "isError": False}, [REST]),
         ({"content": {}, "isError": False}, [REST]),
         (said(text("a")), [MORE])),
    Case("content that is no list of elements", said(text("a")),
         ({"content": None, "isError": False}, [SHAPE]),
         (said("a"), [SHAPE]),
         (said({"text": "a"}), [SHAPE]),
         (said({"type": None, "text": "a"}), [SHAPE])),
    Case("the keys a summary lists come in any order", answer({"total": 50, "checks": [1], "profile": "p"}, text("OK - checks: 1 - keys: total, checks, profile")),
         (answer({"total": 50, "checks": [1], "profile": "p"}, text("OK - checks: 1 - keys: profile, total, checks")), []),
         (answer({"total": 50, "checks": [1], "profile": "p"}, text("OK - checks: 2 - keys: total, checks, profile")), [TEXT]),
         (answer({"total": 50, "checks": [1], "profile": "p"}, text("OK - checks: 1 - keys: total, checks")), [TEXT]),
         (answer({"total": 50, "checks": [1], "profile": "p"}, text("Found - keys: profile, total, checks")), [TEXT])),
    Case("a list of words that is not the summary of this structure", answer({"total": 50}, text("OK - keys: total, checks")),
         (answer({"total": 50}, text("OK - keys: checks, total")), [TEXT])),
    Case("a text whose lines come in any order", said(PAGE),
         (said(page("| b |\n# Modules\n| a |\n")), []),
         (said(page("# Modules\n\n| a |\n| b |\n| b |")), [TEXT]),
         (said(page("# Modules\n\n| a |")), [TEXT]),
         (said(page("# Modules\n\n| a |\n| c |")), [TEXT]),
         unordered_text="the server lists the rows in any order"),
    Case("lines that end as a Windows server ends them, in any order", said(page("# Modules\r\n| a |\r\n| b |")),
         (said(page("| b |\r\n# Modules\r\n| a |")), []),
         (said(page("| b |\r\n| a |\r\n# Modules\r\n")), [TEXT]),
         (said(page("| b |\n| a |\n# Modules")), []),
         (said(page("| b |\r\n| a |\r\n# Models")), [TEXT]),
         (said(page("| b |\r\n| a |")), [TEXT]),
         unordered_text="the server lists the rows in any order"),
    Case("a string of several lines in the structure, when lines come in any order", answer({"report": "a\nb", "source": "x\ny", "n": 1}),
         (answer({"report": "b\na", "source": "y\nx", "n": 1}), []),
         (answer({"report": "b\na", "source": "y\nz", "n": 1}), ["broken: value-changed /source x1"]),
         (answer({"report": "b\nc", "source": "y\nx", "n": 1}), [PROSE]),
         unordered_text="the server lists the rows in any order"),
    Case("the same strings when the probe does not say so", answer({"source": "x\ny", "n": 1}),
         (answer({"source": "y\nx", "n": 1}), ["broken: value-changed /source x1"])),
]


class TheRemainder(unittest.TestCase):
    def test_the_remainder(self):
        run(self, CASES)


if __name__ == "__main__":
    unittest.main()
