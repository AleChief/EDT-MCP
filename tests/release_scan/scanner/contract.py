"""The contract of a build: what tools/list says of every tool, and what changed in it between two builds.

Of an entry the scan keeps its shape and no text of it (see `sealed`). Two entries are compared piece by piece: the keys
of an object, the members of the three lists that are sets, and every other value whole. A piece that differs is called
by the first rule that fits: one of the six KINDS that break a caller, an addition of a closed list, or `changed` with
the place, which judges nothing.

The walk knows where a schema stands and where a name does: a property may be called `type` or `description`.
"""

from __future__ import annotations

import collections
import functools
import re

from scanner.canon import canon, digest, pointer
from scanner.compare import Difference, Unclassified

KINDS = ("tool-removed", "parameter-removed", "required-parameter-added", "parameter-became-required", "type-removed", "enum-value-removed")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,79}")  # a key that is kept as it is written
TEXTS = ("description", "title", "examples", "$comment")  # of a schema: wording
SETS = ("enum", "required", "type")  # lists whose order says nothing
CHILD = ("items", "additionalProperties", "not", "if", "then", "else", "contains", "propertyNames")  # a schema under the key
CHILDREN = ("allOf", "anyOf", "oneOf", "prefixItems")  # a list of schemas under the key
NAMED = ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas")  # schemas under names
PARAMETERS = ("inputSchema", "properties")


@functools.lru_cache(maxsize=1 << 12)
def _text(value: str) -> str:
    """The digest of a text. A contract says the same few words thousands of times."""
    return digest(value)


@functools.lru_cache(maxsize=1 << 12)
def name(key: str) -> str:
    """A key as it is kept: itself when it has the form of a name, else `~` and its digest."""
    return key if NAME.fullmatch(key) else "~" + _text(key)


def mark(key: str) -> str:
    """The digest of the key a kept name stands for: what a list of required names holds for it."""
    return key[1:] if key.startswith("~") else _text(key)


def sealed(entry: dict) -> dict:
    """What the scan keeps of one entry of tools/list.

    tree  the entry without its wording: every text value is its digest, a key is kept by `name`. The three lists
          that are sets are in one order, a type that is one word is a list of one, and no required names are no list.
    fc    the digest of the tree: two entries differ when, and only when, it does
    fr    the digest of the wording: the descriptions, titles, examples and comments of the tool and of its schemas
    """
    wording: dict = {}
    tree = {}
    for key, value in entry.items():
        if key in ("description", "title"):
            wording[pointer((key,))] = digest(value)
        elif key == "annotations" and isinstance(value, dict):
            wording.update({pointer((key, "title")): digest(value["title"])} if "title" in value else {})
            tree[key] = {name(hint): _value(given) for hint, given in value.items() if hint != "title"}
        elif key in ("inputSchema", "outputSchema"):
            tree[key] = _schema(value, (key,), wording)
        else:
            tree[name(key)] = _value(value)
    return {"tree": tree, "fc": digest(tree), "fr": digest(wording)}


def reads(entry: dict) -> bool:
    """Whether the build itself says that the tool of a kept entry changes nothing."""
    hints = entry["tree"].get("annotations")
    return isinstance(hints, dict) and hints.get("readOnlyHint") is True


def takes(entry: dict, arguments: dict) -> bool:
    """Whether the tool of a kept entry has every parameter these arguments name."""
    schema = entry["tree"].get("inputSchema")
    known = schema.get("properties") if isinstance(schema, dict) else None
    return all(name(argument) in known for argument in arguments) if isinstance(known, dict) else not arguments


def properties(entry: dict) -> set:
    """The names of the properties a kept entry declares, at any depth of its two schemas, as they are kept."""
    found: set = set()

    def walk(schema: object) -> None:
        for key, item in schema.items() if isinstance(schema, dict) else ():
            if key in CHILD:
                walk(item)
            elif key in CHILDREN and isinstance(item, list):
                for member in item:
                    walk(member)
            elif key in NAMED and isinstance(item, dict):
                found.update(item if key == "properties" else ())
                for member in item.values():
                    walk(member)

    for key in ("inputSchema", "outputSchema"):
        walk(entry["tree"].get(key))
    return found


def compare(base: dict, build: dict) -> Difference:
    """The difference between the contracts of two builds, each {tool: kept entry}: rows of `contract_changes` with
    `tool`, `change` and a `param` or a `pointer`, and rows of `not_assessed` for additions and for wording."""
    rows, more = [], []
    for tool, was in base.items():
        now = build.get(tool)
        if now is None:
            rows.append({"tool": tool, "change": "tool-removed"})
        elif was["fc"] != now["fc"]:
            found = _Pieces()
            found.entry(was["tree"], now["tree"])
            told = found.told(tool, was["tree"], now["tree"])
            if not (told[0] or told[1]):
                raise Unclassified("two entries of a contract differ and no rule names the difference")
            rows += told[0]
            more += told[1]
        elif was["fr"] != now["fr"]:
            more.append({"code": "changed", "tool": tool, "part": "contract"})
    more += [{"code": "added", "tool": tool, "part": "contract"} for tool in build if tool not in base]
    return Difference(contract_changes=tuple(sorted(rows, key=canon)), not_assessed=tuple(sorted(more, key=canon)))


def _member(value: object) -> tuple:
    """What two kept values are compared by: a text by itself, which is its digest already, anything else by its
    canonical form. The two never meet: a digest is not taken for the number that is written the same way."""
    return ("text", value) if type(value) is str else ("value", canon(value))


def _value(value: object) -> object:
    """A value that is no schema, kept whole: its texts as digests, its keys by `name`."""
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, dict):
        return {name(key): _value(item) for key, item in value.items()}
    return [_value(item) for item in value] if isinstance(value, list) else value


def _schema(value: object, at: tuple, wording: dict) -> object:
    if not isinstance(value, dict):
        return _value(value)
    kept = {}
    for key, item in value.items():
        if key == "type" and type(item) is str:
            kept[key] = [_text(item)]
        elif key in SETS and isinstance(item, list):
            members = [_value(member) for member in item]
            if members or key != "required":
                kept[key] = sorted(members, key=canon) if len(members) > 1 else members
        elif key in TEXTS:
            wording[pointer((*at, key))] = digest(item)
        elif key in CHILD:
            kept[key] = _schema(item, (*at, key), wording)
        elif key in CHILDREN and isinstance(item, list):
            kept[key] = [_schema(member, (*at, key, index), wording) for index, member in enumerate(item)]
        elif key in NAMED and isinstance(item, dict):
            kept[key] = {name(called): _schema(member, (*at, key, name(called)), wording) for called, member in item.items()}
        else:
            kept[name(key)] = _value(item)
    return kept


class _Pieces:
    """The pieces in which two kept entries differ: keys that came and went, members of sets that came and went, and
    values that are not the same."""

    def __init__(self) -> None:
        self.keys: list = []  # (the place of the key, whether it came, the word of the map of schemas it is a name in)
        self.members: list = []  # (the place of the set, the member, whether it came)
        self.values: list = []  # the place of a value

    def entry(self, base: dict, build: dict) -> None:
        for key in base.keys() | build.keys():
            if key in ("inputSchema", "outputSchema") and key in base and key in build:
                self.schema(base[key], build[key], (key,))
            elif key == "annotations" and isinstance(base.get(key), dict) and isinstance(build.get(key), dict):
                self.object(base[key], build[key], (key,), self.value)
            else:
                self.object({key: base[key]} if key in base else {}, {key: build[key]} if key in build else {}, (), self.value)

    def object(self, base: dict, build: dict, at: tuple, each: object, among: str = "") -> None:
        for key in base.keys() | build.keys():
            if key in base and key in build:
                each(base[key], build[key], (*at, key))
            else:
                self.keys.append(((*at, key), key in build, among))

    def value(self, base: object, build: object, at: tuple) -> None:
        if _member(base) != _member(build):
            self.values.append(at)

    def schema(self, base: object, build: object, at: tuple) -> None:
        if not (isinstance(base, dict) and isinstance(build, dict)):
            return self.value(base, build, at)
        for key in base.keys() | build.keys():
            place, was, now = (*at, key), base.get(key), build.get(key)
            if key == "required" and all(isinstance(side.get(key, []), list) for side in (base, build)):
                self.set(base.get(key, []), build.get(key, []), place)
            elif key not in base or key not in build:
                self.keys.append((place, key in build, ""))
            elif key in SETS and isinstance(was, list) and isinstance(now, list):
                self.set(was, now, place)
            elif key in CHILD:
                self.schema(was, now, place)
            elif key in NAMED and isinstance(was, dict) and isinstance(now, dict):
                self.object(was, now, place, self.schema, among=key)
            else:
                self.value(was, now, place)

    def set(self, base: list, build: list, at: tuple) -> None:
        one, other = ([_member(member) for member in side] for side in (base, build))
        if one != other:  # the members of a kept set are in one order
            was, now = collections.Counter(one), collections.Counter(other)
            self.members += [(at, member, False) for member in (was - now).elements()] + [(at, member, True) for member in (now - was).elements()]

    def told(self, tool: str, base: dict, build: dict) -> tuple:
        """(rows of contract_changes, rows of not_assessed) for the pieces found, each called by the first rule that fits."""
        rows, added = {}, False

        def broke(change: str, **where: object) -> None:
            rows[canon([change, where])] = {"tool": tool, **{key: value for key, value in where.items() if key == "param"}, "change": change,
                                           **{key: value for key, value in where.items() if key == "pointer"}}

        def parameters(tree: dict) -> dict:
            schema = tree.get("inputSchema")
            known = schema.get("properties") if isinstance(schema, dict) else None
            return known if isinstance(known, dict) else {}

        def required(tree: dict) -> list:
            schema = tree.get("inputSchema")
            names = schema.get("required", []) if isinstance(schema, dict) else []
            return [_member(member) for member in names] if isinstance(names, list) else []

        was, now = parameters(base), parameters(build)
        by_mark = {_member(mark(parameter)): parameter for parameter in was.keys() | now.keys()}
        fields = set()  # (the place of a list of required names, a name): a new field of the output the list names
        for place, came, among in self.keys:
            if came and among == "properties" and place[0] == "outputSchema":
                fields.add(((*place[:-2], "required"), _member(mark(place[-1]))))
        for place, came, among in self.keys:
            parameter = place[2] if len(place) >= 3 and place[:2] == PARAMETERS else None
            if parameter is not None and len(place) == 3 and among == "properties":
                if not came:
                    broke("parameter-removed", param=parameter)
                elif _member(mark(parameter)) in required(build):
                    broke("required-parameter-added", param=parameter)
                else:
                    added = True
            elif parameter is not None and len(place) == 4 and place[3] in ("enum", "type") and not came:
                added = True  # the parameter takes more now
            elif came and (place == ("outputSchema",) or among == "properties" and place[0] == "outputSchema"):
                added = True
            else:
                broke("changed", pointer=pointer(place))
        for place, member, came in self.members:
            parameter = place[2] if len(place) == 4 and place[:2] == PARAMETERS else None
            if place == ("inputSchema", "required"):
                named = by_mark.get(member)
                if named is None or named not in was and named not in now:
                    broke("changed", pointer=pointer(place))
                elif named in was and named in now:
                    if came:
                        broke("parameter-became-required", param=named)
                    else:
                        added = True
                # a parameter that came or went has its own row, which says this too
            elif parameter is not None and place[3] in ("enum", "type"):
                if came:
                    added = True
                else:
                    broke("type-removed" if place[3] == "type" else "enum-value-removed", param=parameter)
            elif not (came and (place, member) in fields):
                broke("changed", pointer=pointer(place))
        for place in self.values:
            broke("changed", pointer=pointer(place))
        return list(rows.values()), [{"code": "added", "tool": tool, "part": "contract"}] * added
