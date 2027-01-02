"""Every node of the contract of the plugin, taken away and replaced: each such change is named, and a change of a
text is named as wording and nothing else.

The contract is the golden list of tools of the e2e suite, as tools/list sends it: without the keys that say a tool
has no output schema.
"""

from __future__ import annotations

import copy
import json
import unittest

from scanner import contract
from scanner.e2e import SUITE

GOLDEN = [{key: value for key, value in entry.items() if not (key == "outputSchema" and value is None)}
          for entry in json.loads((SUITE / "tools_list.golden.json").read_text(encoding="utf-8"))]
TEXTS = ("description", "title", "examples", "$comment")
SCHEMA, SCHEMAS, NAMED = contract.CHILD, contract.CHILDREN, contract.NAMED
# The words of JSON Schema. A property may have any of them for its name, and then it is a name.
WORDS = frozenset(TEXTS + contract.SETS + SCHEMA + SCHEMAS + NAMED + (
    "default", "const", "format", "pattern", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength",
    "minItems", "maxItems", "uniqueItems", "minProperties", "maxProperties", "$ref", "$schema", "$id", "deprecated", "readOnly", "writeOnly"))
GONE = object()
OTHER = "another value"


def places(value: object, at: tuple = (), position: str = "tool", text: bool = False):
    """(path, whether the node is wording, the name of a property when the node is one) for every node of an entry."""
    if isinstance(value, dict):
        for key, item in value.items():
            worded = text or position in ("tool", "schema") and key in TEXTS or position == "annotations" and key == "title"
            inner = "value"
            if not worded:
                if position == "tool":
                    inner = {"annotations": "annotations", "inputSchema": "schema", "outputSchema": "schema"}.get(key, "value")
                elif position == "schema":
                    inner = "schema" if key in SCHEMA else "schemas" if key in SCHEMAS else "named" if key in NAMED else "value"
                elif position == "named":
                    inner = "schema"
            yield (*at, key), worded, key if position == "named" else None
            yield from places(item, (*at, key), inner, worded)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield (*at, index), text, None
            yield from places(item, (*at, index), "schema" if position == "schemas" else "value", text)


def edited(holder: object, path: tuple, value: object) -> object:
    """A copy of the entry with the node at `path` taken away (GONE) or replaced."""
    changed = copy.copy(holder)
    if len(path) > 1:
        changed[path[0]] = edited(holder[path[0]], path[1:], value)
    elif value is GONE:
        del changed[path[0]]
    else:
        changed[path[0]] = value
    return changed


def rows(base: dict, build: dict, make: object = contract.sealed, judge: object = contract.compare, kept: object = None) -> tuple:
    """(the kinds of the rows of contract_changes, the codes of those of not_assessed) two entries of one tool give."""
    found = judge({base["name"]: kept or make(base)}, {base["name"]: make(build)})
    return [row["change"] for row in found.contract_changes], [row["code"] for row in found.not_assessed]


class Entry:
    """One row: an entry of the contract, with every node of it taken away and replaced."""

    def __init__(self, entry: dict):
        self.name, self.entry = entry["name"], entry

    def check(self, make: object = contract.sealed, judge: object = contract.compare) -> None:
        kept = make(self.entry)
        for path, worded, _ in places(self.entry):
            if path == ("name",):
                continue  # the harness refuses a list with an entry that has no name
            was = self.entry
            for step in path:
                was = was[step]
            for value in (GONE, OTHER if was != OTHER else OTHER * 2):
                if value is GONE and path[-1] == "required" and was == []:
                    continue  # no required names is the same as no list of them
                broke, more = rows(self.entry, edited(self.entry, path, value), make, judge, kept)
                what = f"{self.name}: {path} {'taken away' if value is GONE else 'replaced'}"
                if worded and (broke, more) != ([], ["changed"]):
                    raise AssertionError(f"{what} is wording and is named {broke + more}")
                if not worded and not broke + more:
                    raise AssertionError(f"{what} is not named")
                if not worded and "changed" in more:
                    raise AssertionError(f"{what} is named as wording")


CASES = [Entry(entry) for entry in GOLDEN]


class ContractNodes(unittest.TestCase):
    def test_contract_nodes(self):
        self.assertEqual(118, len(CASES))
        for case in CASES:
            with self.subTest(case.name):
                case.check()

    def test_a_property_named_as_a_word_of_a_schema_is_a_name(self):
        named = [(entry, path) for entry in GOLDEN for path, _, name in places(entry) if name in WORDS]
        self.assertEqual(17, len(named))
        for entry, path in named:
            with self.subTest(f"{entry['name']}: {path}"):
                self.assertFalse(next(worded for at, worded, _ in places(entry) if at == path))
                broke, more = rows(entry, edited(entry, path, GONE))
                if path[:2] == ("inputSchema", "properties") and len(path) == 3:
                    self.assertEqual((["parameter-removed"], []), (broke, more))
                else:
                    self.assertEqual((["changed"], []), (broke, more))
                schema = entry
                for step in path:
                    schema = schema[step]
                broke, more = rows(entry, edited(entry, (*path, "description"), OTHER))
                self.assertEqual(([], ["changed"]), (broke, more), "a description under it is still wording")
                if "type" in schema:
                    self.assertTrue(rows(entry, edited(entry, (*path, "type"), OTHER))[0], "and its type is still compared")

    def test_the_same_contract_twice(self):
        listed = {entry["name"]: contract.sealed(entry) for entry in GOLDEN}
        again = {entry["name"]: contract.sealed(json.loads(json.dumps(entry))) for entry in reversed(GOLDEN)}
        found = contract.compare(listed, again)
        self.assertEqual(((), ()), (found.contract_changes, found.not_assessed))


if __name__ == "__main__":
    unittest.main()
