"""What a change of tools/list is called: six kinds that break a caller, a closed list of additions, and `changed`."""

import copy
import unittest

from scanner import contract
from scanner.canon import digest

TEXT, NUMBER = {"type": "string"}, {"type": "integer", "minimum": 1, "maximum": 50}
TOOL = {
    "name": "list_modules", "description": "Lists the modules.", "annotations": {"readOnlyHint": True, "title": "Modules"},
    "inputSchema": {"type": "object", "required": ["projectName"], "properties": {
        "projectName": {**TEXT, "description": "The project."},
        "nameFilter": TEXT,
        "kind": {"type": ["string", "integer"], "enum": ["common", "object", 3]},
        "limit": NUMBER,
        "properties": {"type": "array", "items": {"type": "string", "enum": ["synonym", "comment"]}}}},
    "outputSchema": {"type": "object", "required": ["modules"], "properties": {
        "modules": {"type": "array", "items": {"type": "object", "required": ["name"], "properties": {"name": TEXT, "lines": NUMBER}}},
        "total": {"type": "integer"}}},
}
PARAMETERS, OUTPUT = TOOL["inputSchema"]["properties"], TOOL["outputSchema"]["properties"]
ROW = OUTPUT["modules"]["items"]
KIND = PARAMETERS["kind"]


def tool(**changed: object) -> dict:
    return {**copy.deepcopy(TOOL), **changed}


def takes(required: object = TOOL["inputSchema"]["required"], **parameters: object) -> dict:
    """The tool with other parameters: one that is None is taken away."""
    kept = {name: schema for name, schema in {**PARAMETERS, **parameters}.items() if schema is not None}
    return tool(inputSchema={"type": "object", **({} if required is None else {"required": required}), "properties": kept})


def gives(required: object = TOOL["outputSchema"]["required"], row: object = ROW, **fields: object) -> dict:
    """The tool with another output: other fields, another row of `modules`."""
    kept = {name: schema for name, schema in {**OUTPUT, "modules": {"type": "array", "items": row}, **fields}.items() if schema is not None}
    return tool(outputSchema={"type": "object", "required": required, "properties": kept})


def without(value: dict, key: str) -> dict:
    return {k: v for k, v in value.items() if k != key}


def lines(base: list, build: list, make: object = contract.sealed, judge: object = contract.compare) -> list:
    """What the comparison of two lists of tools says, a line for a row."""
    found = judge(*({entry["name"]: make(entry) for entry in side} for side in (base, build)))
    rows = [f"contract_changes: {row['change']} {row['tool']}" + "".join(f" {row[name]}" for name in ("param", "pointer") if name in row) for row in found.contract_changes]
    return sorted(rows + [f"not_assessed: {row['code']} {row['tool']} {row['part']}" for row in found.not_assessed])


class Row:
    """One row of a table: what changed, the rows expected, the tools of the new build, and those of the base when
    they are not the tool as it is."""

    def __init__(self, name: str, expected: list, build: list, base: object = None):
        self.name, self.expected, self.build, self.base = name, sorted(expected), build, base or AS_IT_IS

    def check(self, make: object = contract.sealed, judge: object = contract.compare) -> None:
        got = lines(self.base, self.build, make, judge)
        if got != self.expected:
            raise AssertionError(f"{self.name}: expected {self.expected}, got {got}")


def broke(change: str, *where: str) -> str:
    return " ".join(("contract_changes:", change, "list_modules", *where))


ADDED, REWORDED = "not_assessed: added list_modules contract", "not_assessed: changed list_modules contract"
OTHER = {"name": "other", "inputSchema": {"type": "object"}}
ODD = "a key/with a slash"
AS_IT_IS = [tool()]

KINDS = [
    ("tool-removed", [broke("tool-removed")], [OTHER], [tool(), OTHER]),
    ("parameter-removed", [broke("parameter-removed", "nameFilter")], [takes(nameFilter=None)]),
    ("required-parameter-added", [broke("required-parameter-added", "fqn")], [takes(["projectName", "fqn"], fqn=TEXT)]),
    ("parameter-became-required", [broke("parameter-became-required", "nameFilter")], [takes(["projectName", "nameFilter"])]),
    ("type-removed", [broke("type-removed", "kind")], [takes(kind={**KIND, "type": "string"})]),
    ("enum-value-removed", [broke("enum-value-removed", "kind")], [takes(kind={**KIND, "enum": ["common", 3]})]),
]
ADDITIONS = [
    ("a new tool", ["not_assessed: added other contract"], [tool(), OTHER]),
    ("a new optional parameter", [ADDED], [takes(fqn=TEXT)]),
    ("a new value of an enum of a parameter", [ADDED], [takes(kind={**KIND, "enum": ["common", "object", 3, "form"]})]),
    ("a new type of a parameter", [ADDED], [takes(kind={**KIND, "type": ["string", "integer", "null"]})]),
    ("a type of a parameter that was one and is two", [ADDED], [takes(nameFilter={"type": ["string", "null"]})]),
    ("a parameter that is required no more", [ADDED], [takes([])]),
    ("a parameter without its enum", [ADDED], [takes(kind=without(KIND, "enum"))]),
    ("a parameter without its type", [ADDED], [takes(nameFilter={})]),
    ("a new field of the output", [ADDED], [gives(more=TEXT)]),
    ("a new required field of the output", [ADDED], [gives(["modules", "more"], more=TEXT)]),
    ("a new field deep in the output", [ADDED], [gives(row={**ROW, "required": ["name", "path"], "properties": {**ROW["properties"], "path": TEXT}})]),
    ("an output schema that was not there", [ADDED], [tool()], [without(tool(), "outputSchema")]),
]
CHANGES = [
    ("an enum a parameter did not have", [broke("changed", "/inputSchema/properties/nameFilter/enum")], [takes(nameFilter={**TEXT, "enum": ["a"]})]),
    ("a type a parameter did not have", [broke("changed", "/inputSchema/properties/nameFilter/type")], [tool()], [takes(nameFilter={})]),
    ("a limit a parameter did not have", [broke("changed", "/inputSchema/properties/nameFilter/maxLength")], [takes(nameFilter={**TEXT, "maxLength": 80})]),
    ("another limit", [broke("changed", "/inputSchema/properties/limit/maximum")], [takes(limit={**NUMBER, "maximum": 20})]),
    ("a value of an enum below a parameter is removed", [broke("changed", "/inputSchema/properties/properties/items/enum")],
     [takes(properties={"type": "array", "items": {"type": "string", "enum": ["synonym"]}})]),
    ("a value of an enum below a parameter is added", [broke("changed", "/inputSchema/properties/properties/items/enum")],
     [takes(properties={"type": "array", "items": {"type": "string", "enum": ["synonym", "comment", "name"]}})]),
    ("a parameter named as a word of a schema is removed", [broke("parameter-removed", "properties")], [takes(properties=None)]),
    ("a field of the output is removed", [broke("changed", "/outputSchema/properties/total")], [gives(total=None)]),
    ("a field of the output is required now", [broke("changed", "/outputSchema/required")], [gives(["modules", "total"])]),
    ("a field of the output is required no more", [broke("changed", "/outputSchema/required")], [gives([])]),
    ("the output schema is gone", [broke("changed", "/outputSchema")], [without(tool(), "outputSchema")]),
    ("a hint of the tool", [broke("changed", "/annotations/readOnlyHint")], [tool(annotations={"readOnlyHint": False, "title": "Modules"})]),
    ("a key of a schema the scan does not know", [broke("changed", "/inputSchema/x-order")], [tool(inputSchema={**TOOL["inputSchema"], "x-order": ["b", "a"]})]),
    ("a key of the tool the scan does not know", [broke("changed", "/version")], [tool(version=2)]),
    ("a parameter whose name is no name is told by its digest", [broke("parameter-removed", "~" + digest(ODD))], [tool()], [takes(**{ODD: TEXT})]),
    ("a required parameter is added: one row", [broke("required-parameter-added", "fqn")], [takes(["fqn", "projectName"], fqn=TEXT)]),
    ("a required parameter is removed: one row", [broke("parameter-removed", "projectName")], [takes([], projectName=None)]),
    ("a type is replaced by another", [ADDED, broke("type-removed", "nameFilter")], [takes(nameFilter={"type": "integer"})]),
    ("two values of one enum are removed: one row", [broke("enum-value-removed", "kind")], [takes(kind={**KIND, "enum": [3]})]),
    ("several changes of one tool", [ADDED, broke("parameter-became-required", "limit"), broke("parameter-removed", "nameFilter")],
     [takes(["projectName", "limit"], nameFilter=None, fqn=TEXT)]),
]
SAME = [
    ("the same tool", [tool()]),
    ("no required against an empty one", [takes(None)], [takes([])]),
    ("the values of an enum, the types and the required names in another order",
     [tool(inputSchema={"type": "object", "required": ["b", "a"], "properties": {"a": {"type": ["integer", "string"], "enum": [3, "x"]}, "b": TEXT}})],
     [tool(inputSchema={"type": "object", "required": ["a", "b"], "properties": {"a": {"type": ["string", "integer"], "enum": ["x", 3]}, "b": TEXT}})]),
    ("the keys in another order", [dict(reversed(list(tool().items())))]),
]
WORDING = [
    ("the description of the tool", [tool(description="Lists every module.")]),
    ("a title of the tool", [tool(title="Modules")]),
    ("the title among the hints", [tool(annotations={"readOnlyHint": True, "title": "All modules"})]),
    ("the description of a parameter", [takes(projectName={**TEXT, "description": "The EDT project."})]),
    ("the texts of a field deep in the output", [gives(row={**ROW, "properties": {**ROW["properties"], "name": {**TEXT, "description": "Its name.", "title": "Name", "examples": ["A"], "$comment": "x"}}})]),
]


CASES = [Row(*row) for row in KINDS + ADDITIONS + CHANGES] + [Row(name, [REWORDED], build) for name, build in WORDING] \
    + [Row(name + ", the other way", [REWORDED], AS_IT_IS, build) for name, build in WORDING]


class ContractClasses(unittest.TestCase):
    def test_contract_classes(self):
        for case in CASES:
            with self.subTest(case.name):
                case.check()

    def test_what_is_the_same(self):
        for name, build, *base in SAME:
            with self.subTest(name):
                self.assertEqual([], lines(*base or [AS_IT_IS], build))
                self.assertEqual([], lines(build, *base or [AS_IT_IS]))

    def test_wording_beside_a_change_has_no_row_of_its_own(self):
        reworded_and_changed = takes(nameFilter=None, projectName={**TEXT, "description": "The EDT project."})
        self.assertEqual([broke("parameter-removed", "nameFilter")], lines(AS_IT_IS, [reworded_and_changed]))

    def test_every_kind_is_in_the_table(self):
        made = {}
        for name, _, build, *base in KINDS:
            found = contract.compare(*({entry["name"]: contract.sealed(entry) for entry in side} for side in (base[0] if base else AS_IT_IS, build)))
            made[name] = [row["change"] for row in found.contract_changes]
        self.assertEqual({kind: [kind] for kind in contract.KINDS}, made, "the row of each kind the code knows makes the code name that kind, once, and no other")
        self.assertEqual(6, len(contract.KINDS), "the six kinds that break a caller, each once")

    def test_nothing_the_server_wrote_is_kept(self):
        kept = str(contract.sealed(tool(description="SECRET-1", annotations={"readOnlyHint": True, "title": "SECRET-2"},
                                        inputSchema={"type": "object", "properties": {"p": {"type": "string", "default": "SECRET-3", "enum": ["SECRET-4"], "description": "SECRET-5"}, "SECRET 6": TEXT}})))
        self.assertNotIn("SECRET", kept)
        for name in ("readOnlyHint", "inputSchema", "properties", "'p'", "True"):
            self.assertIn(name, kept)

    def test_what_the_gate_asks_of_an_entry(self):
        entry = contract.sealed(tool())
        self.assertTrue(contract.reads(entry))
        self.assertFalse(contract.reads(contract.sealed(tool(annotations={"readOnlyHint": "true"}))))
        self.assertFalse(contract.reads(contract.sealed(without(tool(), "annotations"))))
        self.assertTrue(contract.takes(entry, {"projectName": "Demo", "limit": 5}))
        self.assertTrue(contract.takes(entry, {}))
        self.assertFalse(contract.takes(entry, {"projectName": "Demo", "fqn": "x"}))
        self.assertTrue(contract.takes(contract.sealed(takes(**{ODD: TEXT})), {ODD: 1}))
        self.assertFalse(contract.takes(contract.sealed(OTHER), {"projectName": "Demo"}))


if __name__ == "__main__":
    unittest.main()
