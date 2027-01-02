"""The comparison of two records of one probe: rows that name what differs, and nothing about what is the same.

A row is a dict with its `code` and what the code needs: `field` (the place, a path whose keys are their digests),
`expected` and `actual`, `count`, `lost` and `added`, `part`, `signature`. The rows come in three lists:

    broken        the new build answers otherwise where the answer is compared
    lost_fields   the new build lacks a key or an item the base has
    not_assessed  something changed where nothing is compared, or the new build has more

The records of the base decide how a place is compared: the new build is read against what the base holds.
"""

from __future__ import annotations

from dataclasses import dataclass

from scanner.canon import EACH, canon
from scanner.record import NOT_OFFERED


class Unclassified(Exception):
    """Two records differ and no row says how. The scan stops: it must not call two such builds the same."""


@dataclass(frozen=True)
class Difference:
    """What differs between two records, and for a probe the class it is counted in: `not_offered`, `unobserved` (it
    holds an array that is not compared item by item), `data` (its structured content is compared) or `outcome_only`.
    `contract_changes` are the rows of scanner.contract: two records of a probe give none."""

    broken: tuple = ()
    lost_fields: tuple = ()
    not_assessed: tuple = ()
    coverage: object = None
    contract_changes: tuple = ()


def probe(base: dict, build: dict) -> Difference:
    """The difference between the records of one probe in the base and in the new build."""
    coverage = _coverage(base, build)
    ignored = base["fr"] is None or build["fr"] is None
    if coverage == "not_offered" or base["fc"] == build["fc"] and (ignored or base["fr"] == build["fr"]):
        return Difference(coverage=coverage)
    found = _Found()
    if base["outcome"] != build["outcome"]:
        found.broken("outcome-changed", expected=base["outcome"], actual=build["outcome"])
    else:
        pairs = _embedded(base["kinds"], build["kinds"])
        if pairs is None:
            found.broken("shape-changed")
        elif len(build["kinds"]) > len(base["kinds"]):
            found.added.add("content")
        _structure(found, base["data"], build["data"])
        if not ignored:
            _remainder(found, base["unread"], build["unread"], pairs or [])
    difference = found.told(coverage, ignored)
    if not (difference.broken or difference.lost_fields or difference.not_assessed):
        raise Unclassified("two records differ and no rule names the difference")
    return difference


def files(base: dict, build: dict) -> Difference:
    """$files: the new build wrote files and the base did not, or the other way round."""
    if base["wrote"] == build["wrote"]:
        return Difference()
    return Difference(broken=({"code": "files-written"},)) if build["wrote"] else Difference(not_assessed=({"code": "changed", "part": "files"},))


def log(base: dict, build: dict) -> Difference:
    """$log: every signature is there or not. A new one is a row of its own; those that are gone make one row."""
    new = [signature for signature in build["signatures"] if signature not in base["signatures"]]
    gone = [signature for signature in base["signatures"] if signature not in build["signatures"]]
    return Difference(broken=tuple({"code": "error-logged", "signature": signature} for signature in new),
                      not_assessed=({"code": "changed", "part": "log"},) * bool(gone))


def start(base: dict, build: dict) -> Difference:
    """$start: the start of the attempt ended on another step."""
    if base["word"] == build["word"]:
        return Difference()
    return Difference(broken=({"code": "outcome-changed", "expected": base["word"], "actual": build["word"]},))


class _Found:
    """The rows of one comparison while they are found: one row for a code and a place, however often it is met."""

    def __init__(self) -> None:
        self.rows: dict = {"broken": {}, "lost_fields": {}}
        self.arrays: dict = {}  # the place of an array: [items lost, items added]
        self.added: set = set()  # the parts that hold more
        self.changed: dict = {}  # the parts of the remainder that changed: whether what is compared shows it too

    def broken(self, code: str, field: object = None, **more: object) -> None:
        row = self.rows["broken"].setdefault((code, field, *more.values()), {"code": code, **({} if field is None else {"field": field}), **more})
        if code == "value-changed":
            row["count"] = row.get("count", 0) + 1

    def lost(self, field: tuple) -> None:
        self.rows["lost_fields"][field] = {"code": "key-lost", "field": field}

    def items(self, field: tuple, lost: int = 0, added: int = 0) -> None:
        counted = self.arrays.setdefault(field, [0, 0])
        counted[0], counted[1] = counted[0] + lost, counted[1] + added
        if added:
            self.added.add("structured")

    def change(self, part: str, compared: bool = False) -> None:
        self.changed[part] = self.changed.get(part, False) or compared

    def told(self, coverage: str, ignored: bool) -> Difference:
        """The rows, in the order of their canonical forms. A change of the remainder is named only where nothing is
        broken or lost; for a probe that leaves its remainder out, only when what is compared shows it too."""
        broken = sorted(self.rows["broken"].values(), key=canon)
        lost = [*self.rows["lost_fields"].values(), *({"code": "row-lost", "field": field, "lost": counted[0], "added": counted[1]}
                                                      for field, counted in self.arrays.items() if counted[0])]
        more = [{"code": "added", "part": part} for part in self.added]
        if not (broken or lost):
            more += [{"code": "changed", "part": part} for part, compared in self.changed.items() if compared or not ignored]
        return Difference(tuple(broken), tuple(sorted(lost, key=canon)), tuple(sorted(more, key=canon)), coverage)


def _coverage(base: dict, build: dict) -> str:
    if NOT_OFFERED in (base["outcome"], build["outcome"]):
        return "not_offered"
    if base["data"] is None or base["outcome"] == "protocol-error":
        return "outcome_only"
    return "unobserved" if _blind(base["data"]) else "data"


def _blind(node: dict) -> bool:
    """Whether a tree holds an array that is not compared item by item: one without keys, or items that share a key."""
    if "keys" in node:
        return any(_blind(child) for child in node["keys"].values())
    if node.get("mode") == "identity":
        return any(isinstance(content, str) or _blind(content) for _, content in node["rows"])
    return node.get("mode") == "whole"


def _embedded(base: list, build: list) -> object:
    """The leftmost way the kinds of the base lie in those of the new build, in order: pairs of positions, or None."""
    pairs, at = [], 0
    for position, kind in enumerate(base):
        while at < len(build) and build[at] != kind:
            at += 1
        if at == len(build):
            return None
        pairs.append((position, at))
        at += 1
    return pairs


def _remainder(found: _Found, base: dict, build: dict, pairs: list) -> None:
    """The parts of the remainder outside the structured content: element against the element it is paired with."""
    for part in ("text", "layout", "rest"):
        ours, theirs = base[part], build[part]
        if any(ours["content"][one] != theirs["content"][other] for one, other in pairs) or \
                any(ours[name] != theirs[name] for name in ours if name not in ("content", "data")):
            found.change(part)


def _structure(found: _Found, base: object, build: object) -> None:
    if base is None and build is not None:
        found.added.add("structured")
    elif base is not None and build is None:
        found.lost(())
    elif base is not None:
        _node(found, base, build, ())


def _node(found: _Found, base: dict, build: dict, at: tuple) -> None:
    if base["type"] != build["type"]:
        found.broken("type-changed", at, expected=base["type"], actual=build["type"])
        return
    if base.get("value") != build.get("value"):
        found.broken("value-changed", at)
    if base.get("prose") != build.get("prose"):
        found.change("prose")
    if "keys" in base and "keys" in build:
        for key, child in base["keys"].items():
            if key in build["keys"]:
                _node(found, child, build["keys"][key], (*at, key))
            else:
                found.lost((*at, key))
        if build["keys"].keys() - base["keys"].keys():
            found.added.add("structured")
    if "rows" in base and "rows" in build:
        _array(found, base, build, at)


def _array(found: _Found, base: dict, build: dict, at: tuple) -> None:
    """An array against the array in its place, as the mode of the base says."""
    if base["mode"] in ("prose", "whole"):
        if base["mode"] != build["mode"] or base["whole"] != build["whole"]:
            found.change("prose" if base["mode"] == "prose" else "rest", compared=build["mode"] in ("identity", "scalars"))
        return
    ours, theirs = _groups(base), _groups(build)
    for key, group in ours.items():
        other = theirs.get(key, [])
        if len(other) != len(group):
            found.items(at, lost=max(len(group) - len(other), 0), added=max(len(other) - len(group), 0))
        elif len(group) == 1 and isinstance(group[0], dict) and isinstance(other[0], dict):
            _node(found, group[0], other[0], (*at, EACH))
        elif group != other and (base["order"] != "unordered" or sorted(group) != sorted(other)):
            found.change("rest")
    found.items(at, added=sum(len(group) for key, group in theirs.items() if key not in ours))
    common = {key for key, group in ours.items() if len(group) == len(theirs.get(key, ()))}
    if base["order"] != "unordered" and [key for key, _ in base["rows"] if key in common] != [key for key, _ in build["rows"] if key in common]:
        found.broken("order-changed", at) if base["order"] == "ordered" else found.change("rest")


def _groups(node: dict) -> dict:
    """{key: the contents of the items with this key, in the order of the answer}."""
    groups: dict = {}
    for key, content in node["rows"]:
        groups.setdefault(key, []).append(content)
    return groups
