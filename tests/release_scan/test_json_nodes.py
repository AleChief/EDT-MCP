"""The nodes of structured content: a key, a type, a value, and the strings that are wording."""

import unittest

from tables import Case, answer, refusal, run, said, text

NODES = {"success": True, "count": 2, "name": "A", "ratio": 1.5, "none": None, "nested": {"flag": False, "deep": {"n": 1}}, "list": []}
ISSUES = {"issues": [{"line": 1, "message": "Unknown table"}, {"line": 7, "message": "Unknown field"}], "warnings": ["Done"], "hints": ["Retry", "Wait"]}
BY_LINE = {"identity": {"/issues": ["line"]}}


def but(value: dict, **changed: object) -> dict:
    return {**value, **changed}


def without(value: dict, key: str) -> dict:
    return {k: v for k, v in value.items() if k != key}


def issues(*messages: object, **more: object) -> dict:
    return {**ISSUES, "issues": [{**issue, "message": message} for issue, message in zip(ISSUES["issues"], messages)], **more}


CASES = [
    Case("a key is removed", answer(NODES),
         (answer(without(NODES, "count")), ["lost_fields: key-lost /count"]),
         (answer(without(NODES, "none")), ["lost_fields: key-lost /none"]),
         (answer(but(NODES, nested={"flag": False, "deep": {}})), ["lost_fields: key-lost /nested/deep/n"]),
         (answer(but(NODES, nested={"flag": False})), ["lost_fields: key-lost /nested/deep"]),
         (answer({}), [f"lost_fields: key-lost /{key}" for key in NODES])),
    Case("a type changes", answer(NODES),
         (answer(but(NODES, count="2")), ["broken: type-changed /count number -> string"]),
         (answer(but(NODES, success=1)), ["broken: type-changed /success boolean -> number"]),
         (answer(but(NODES, count=True)), ["broken: type-changed /count number -> boolean"]),
         (answer(but(NODES, none=False)), ["broken: type-changed /none null -> boolean"]),
         (answer(but(NODES, name=None)), ["broken: type-changed /name string -> null"]),
         (answer(but(NODES, nested=[])), ["broken: type-changed /nested object -> array"]),
         (answer(but(NODES, list={})), ["broken: type-changed /list array -> object"]),
         (answer(but(NODES, nested="{}")), ["broken: type-changed /nested object -> string"]),
         (answer([NODES]), ["broken: type-changed / object -> array"])),
    Case("a value changes", answer(NODES),
         (answer(but(NODES, count=3)), ["broken: value-changed /count x1"]),
         (answer(but(NODES, count=2.0)), ["broken: value-changed /count x1"]),
         (answer(but(NODES, success=False)), ["broken: value-changed /success x1"]),
         (answer(but(NODES, name="a")), ["broken: value-changed /name x1"]),
         (answer(but(NODES, name="A ")), ["broken: value-changed /name x1"]),
         (answer(but(NODES, nested={"flag": True, "deep": {"n": 2}})), ["broken: value-changed /nested/deep/n x1", "broken: value-changed /nested/flag x1"])),
    Case("a neighbour is added", answer(NODES),
         (answer(but(NODES, more=1)), ["not_assessed: added structured"]),
         (answer(but(NODES, nested={"flag": False, "deep": {"n": 1, "m": None}}, more=1)), ["not_assessed: added structured"]),
         (answer(but(NODES, more=1, count=3)), ["broken: value-changed /count x1", "not_assessed: added structured"]),
         (answer(but(without(NODES, "count"), Count=2)), ["lost_fields: key-lost /count", "not_assessed: added structured"])),
    Case("the error of a refusal is wording", refusal("Project not found: Demo"),
         (refusal("No such project: Demo"), ["not_assessed: changed prose", "not_assessed: changed text"]),
         (answer({"success": False, "error": "No such project: Demo"}, text("Project not found: Demo"), isError=True), ["not_assessed: changed prose"]),
         (answer({"success": False}, text("Project not found: Demo"), isError=True), ["lost_fields: key-lost /error"]),
         (answer({"success": False, "error": {"text": "Project not found: Demo"}}, text("Project not found: Demo"), isError=True),
          ["broken: type-changed /error string -> object"]),
         (refusal("Project not found: Demo", success=True), ["broken: value-changed /success x1"])),
    Case("a message in every row is wording", answer(ISSUES),
         (answer(issues("Unknown table", "No such field")), ["not_assessed: changed prose"]),
         (answer(issues("Unknown table", None)), ["broken: type-changed /issues/*/message string -> null"]),
         (answer({**ISSUES, "issues": [{"line": 1, "message": "Unknown table"}, {"line": 7}]}), ["lost_fields: key-lost /issues/*/message"]),
         json=BY_LINE),
    Case("the strings of an array under a name of wording are wording", answer(ISSUES),
         (answer(but(ISSUES, warnings=["Failed"])), ["not_assessed: changed prose"]),
         (answer(but(ISSUES, warnings=["Done", "Done"])), ["not_assessed: changed prose"]),
         (answer(but(ISSUES, warnings=[])), ["not_assessed: changed prose"]),
         (answer(but(ISSUES, hints=["Wait", "Retry"])), ["not_assessed: changed prose"]),
         (answer(but(ISSUES, hints="Retry")), ["broken: type-changed /hints array -> string"]),
         (answer(without(ISSUES, "warnings")), ["lost_fields: key-lost /warnings"]),
         json=BY_LINE),
    Case("only a string is wording", answer({"error": 404, "note": {"code": "E1"}, "messages": [1, 2]}),
         (answer({"error": 500, "note": {"code": "E1"}, "messages": [1, 2]}), ["broken: value-changed /error x1"]),
         (answer({"error": 404, "note": {"code": "E2"}, "messages": [1, 2]}), ["broken: value-changed /note/code x1"]),
         (answer({"error": 404, "note": {"code": "E1"}, "messages": [1]}), ["lost_fields: row-lost /messages lost 1 added 0"])),
    Case("the strings among other values of an array under a name of wording are wording too", answer({"messages": ["Done", 3, "Saved", True]}),
         (answer({"messages": ["Finished", 3, "Saved", True]}), ["not_assessed: changed prose"]),
         (answer({"messages": ["Saved", 3, "Done", True]}), ["not_assessed: changed prose"]),
         (answer({"messages": ["Done", 3, True]}), ["not_assessed: changed prose"]),
         (answer({"messages": ["Done", 3, "Saved", True, "And more"]}), ["not_assessed: changed prose"]),
         (answer({"messages": [3, "Done", True, "Saved"]}), []),
         (answer({"messages": ["Done", 4, "Saved", True]}), ["lost_fields: row-lost /messages lost 1 added 1", "not_assessed: added structured"]),
         (answer({"messages": ["Finished", "Saved", True]}), ["lost_fields: row-lost /messages lost 1 added 0"]),
         (answer({"messages": ["Done", True, "Saved", 3]}), ["not_assessed: changed rest"])),
    Case("a name of wording is told by the whole key", answer({"errorCount": 1, "messageId": "m1", "Message": "x"}),
         (answer({"errorCount": 2, "messageId": "m1", "Message": "x"}), ["broken: value-changed /errorCount x1"]),
         (answer({"errorCount": 1, "messageId": "m2", "Message": "x"}), ["broken: value-changed /messageId x1"]),
         (answer({"errorCount": 1, "messageId": "m1", "Message": "y"}), ["broken: value-changed /Message x1"])),
    Case("wording under another name is named by the probe", answer({"summary": "2 tables, 1 issue", "n": 1}),
         (answer({"summary": "two tables and an issue", "n": 1}), ["not_assessed: changed prose"]),
         (answer({"summary": 2, "n": 1}), ["broken: type-changed /summary string -> number"]),
         (answer({"n": 1}), ["lost_fields: key-lost /summary"]),
         json={"unjudged": ["/summary"]}),
    Case("a name of wording is compared exactly when the probe asks", answer({"reason": "E_LOCKED", "hints": ["h1"], "sources": [{"name": "T", "reason": "r1"}]}),
         (answer({"reason": "E_BUSY", "hints": ["h1"], "sources": [{"name": "T", "reason": "r1"}]}), ["broken: value-changed /reason x1"]),
         (answer({"reason": "E_LOCKED", "hints": ["h2"], "sources": [{"name": "T", "reason": "r1"}]}), ["lost_fields: row-lost /hints lost 1 added 1", "not_assessed: added structured"]),
         (answer({"reason": "E_LOCKED", "hints": ["h1"], "sources": [{"name": "T", "reason": "r2"}]}), ["broken: value-changed /sources/*/reason x1"]),
         json={"identity": {"/sources": ["name"]}, "exact": ["/reason", "/hints", "/sources/*/reason"]}),
    Case("structured content appears", answer(),
         (answer(NODES), ["not_assessed: added structured", "coverage: outcome_only"]),
         (answer(None), ["not_assessed: added structured"])),
    Case("structured content disappears", answer(NODES),
         (answer(), ["lost_fields: key-lost /", "coverage: data"]),
         (answer(None), ["broken: type-changed / object -> null"])),
    Case("a text written as JSON is not read", said(text('{"count": 2}')),
         (said(text('{"count": 3}')), ["not_assessed: changed text", "coverage: outcome_only"])),
]


class JsonNodes(unittest.TestCase):
    def test_json_nodes(self):
        run(self, CASES)


if __name__ == "__main__":
    unittest.main()
