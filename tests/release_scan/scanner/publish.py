"""What a scan writes for others to read: its result, one YAML file.

Nothing a server said is written. A value of the file is a word of WORDS, a string of the catalogue, a name a build
gives a tool or a property when it has the form of a name, a number, a digest, or a commit or a version the run was
given. A key of an answer is written by its name when one of these sources has that name, and as `~` and its digest
when none has. Anything else is an error of the scanner: Unprintable, and nothing is written.

Every value is written as JSON, which is YAML as well: the scan needs no YAML library, and any reader of YAML takes
the file. The file is a function of what was observed and of the names the run was given: it holds no time.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from scanner import disk
from scanner.canon import EACH, canon, digest, path, pointer
from scanner.contract import NAME, properties

FIRST = "# Release scan: tests/release_scan/README.md"
LAST = "complete: true"
LISTS = ("broken", "lost_fields", "contract_changes", "not_checked", "not_assessed")
COVERAGE = ("probes", "data", "outcome_only", "unobserved", "not_offered", "not_compared")
# The codes, by the list a row with the code stands in. Under not_checked: the run could not be set up; the scan
# stopped; a probe, or everything, could not be compared or confirmed.
IN = {
    "broken": ("outcome-changed", "shape-changed", "type-changed", "value-changed", "order-changed", "files-written", "error-logged"),
    "lost_fields": ("key-lost", "row-lost"),
    "contract_changes": ("tool-removed", "parameter-removed", "required-parameter-added", "parameter-became-required", "type-removed", "enum-value-removed", "changed"),
    "not_checked": ("not-finished", "build-not-found", "release-not-downloaded", "release-checksum-mismatch", "edt-not-given", "edt-not-installed", "edt-not-supported",
                    "plugin-not-installed", "baseline-missing", "scanner-tests-failed", "bundles-mismatch",
                    "time-budget", "scanner-failed", "not-our-server", "call-not-read-only", "workspace-busy",
                    "server-not-ready", "schema-not-supported", "not-reached", "not-confirmed", "unstable-on-base", "not-repeated"),
    "not_assessed": ("changed", "added", "retried"),
}
CODES = tuple(dict.fromkeys(code for name in LISTS for code in IN[name]))
OUTCOMES = ("answer", "refusal", "protocol-error", "schema-violation", "malformed", "no-answer", "no-connection", "not-offered")
STARTS = ("started", "server-not-started", "tools-list-failed", "fixture-not-loaded", "fixture-not-settled")
PARTS = ("text", "prose", "layout", "rest", "structured", "content", "contract", "files", "log")
SIDES = ("base", "head")
BASELINES = ("kept", "rescanned")
RESULTS = ("problems", "clean", "incomplete", "recorded")
TYPES = ("null", "boolean", "number", "string", "object", "array")
PSEUDO = ("$start", "$files", "$log")  # what an attempt does beside its probes: each is its own tool
WORDS = CODES + OUTCOMES + STARTS + PARTS + SIDES + BASELINES + RESULTS + TYPES + PSEUDO
# Why a side has no observation, or an observation no record of a probe: the word of a failed attempt or a code.
REASONS = STARTS[1:] + ("no-answer", "no-connection") + IN["not_checked"]
# The keys of a row, in the order they are written in: first the ones the example of the maintainer has.
KEYS = {
    "broken": ("id", "tool", "expected", "actual", "code", "field", "count", "signature"),
    "lost_fields": ("tool", "field", "code", "id", "lost", "added"),
    "contract_changes": ("tool", "param", "change", "pointer"),
    "not_checked": ("code", "side", "reason", "tool", "part", "count", "id"),
    "not_assessed": ("code", "side", "reason", "tool", "part", "count", "id"),
}
SCAN = ("base", "head", "result", "built", "run", "baseline", "attempts")
MERGED = ("not_checked", "not_assessed")
SAME = ("code", "side", "reason", "part", "tool")  # the rows that are the same in these are one row of the file
ALONE = ("retried",)  # a row with this code is an attempt, not a probe: it is never merged with another
LEFT_OUT = {"not_checked": ("signature",)}  # an error of the log that was not confirmed is counted, not told apart
REVISION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,79}")  # a commit, a version, the number of a run
DIGEST = re.compile(r"[0-9a-f]{16}")


class Unprintable(ValueError):
    """The scan was about to write what is in no list of what may be written. The message never quotes it."""


@dataclass(frozen=True)
class Known:
    """What may be written beside the words: the strings of the catalogue and the names the builds give."""

    places: dict = field(default_factory=dict)  # the id of a probe: where it stands in the catalogue
    tools: frozenset = frozenset()  # the tools the catalogue calls
    names: dict = field(default_factory=dict)  # the digest of a name: the name

    def position(self, place: object) -> tuple:
        """Where a row stands among the rows it is merged with: $start before every probe, what is no probe after."""
        return (self.places.get(place, -1 if place == PSEUDO[0] else len(self.places)), place or "")  # type: ignore[arg-type]


def known(planned: list, *contracts: dict) -> Known:
    """What a scan may write: of its catalogue the ids, the tools and the keys its probes name; of each build given,
    as scanner.contract keeps its tools, the names of the tools and of their properties that have the form of a name."""
    names = set(WORDS)
    for probe in planned:
        names.update((probe.id, probe.tool))
        for place in (*probe.identity, *probe.ordered, *probe.unordered, *probe.volatile, *probe.unjudged, *probe.exact):
            names.update(segment for segment in place if segment is not EACH)
        for fields in probe.identity.values():
            names.update(fields)
    for listed in contracts:
        for tool, entry in listed.items():
            names.update(name for name in (tool, *properties(entry)) if isinstance(name, str) and NAME.fullmatch(name))
    return Known({probe.id: number for number, probe in enumerate(planned)}, frozenset(probe.tool for probe in planned), {digest(name): name for name in names})


def revision(value: object) -> bool:
    """Whether this may be written as a commit, a version or the number of a run."""
    return isinstance(value, str) and bool(REVISION.fullmatch(value))


def uncompared(probes: int) -> dict:
    """The coverage of a scan that compared nothing."""
    return {"probes": probes, **dict.fromkeys(COVERAGE[1:-1], 0), "not_compared": probes}


def text(document: dict, known: Known = Known()) -> str:
    """The file of a result: `document` has `scan`, the rows of every list as the scan makes them, and `coverage`.

    The keys of a row come in the order of KEYS. The rows under not_checked and not_assessed are merged: one for a
    code, a side, a reason, a part and a tool, with the id of the first of its probes in the catalogue and, when they
    are several, their number under `count`. A row `retried` stays as it is: each is one attempt that failed and was
    repeated. Every list is in the order of the canonical forms of its rows.
    Unprintable for a word, a key or a value that is in no list."""
    if set(document) != {"scan", *LISTS, "coverage"}:
        raise Unprintable("a result holds its scan, its lists and its coverage")
    lines = [FIRST, "scan: " + _json(_scan(document["scan"]))]
    for name in LISTS:
        rows = [_row(name, row, known) for row in document[name]]
        rows = sorted(_merged(rows, known) if name in MERGED else rows, key=canon)
        lines += [f"{name}:", *("  - " + _json(row) for row in rows)] if rows else [f"{name}: []"]
    return "\n".join([*lines, "coverage: " + _json(_coverage(document["coverage"])), LAST]) + "\n"


def write(file: Path, said: str) -> None:
    """Puts the file in the place of the one before it at once: a reader never finds a part of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    disk.replace(file, said.encode("utf-8"))  # as it is said: no line end is rewritten; not through a link either


def read(file: Path, run: object = None) -> dict | None:
    """The document of a result file: `scan`, every list and `coverage`. None for a file that is no result to go by:
    there is none, it was cut short (its last line says it is whole), it is of another run than `run`, its result is
    not a word of RESULTS, or it holds a line, a key or a word that this module does not write."""
    try:
        lines = Path(file).read_text(encoding="utf-8").split("\n")
        if lines[0] != FIRST or lines[-2:] != [LAST, ""]:
            return None
        found: dict = {}
        rows = None  # the list that is open: a row may follow only the line that opens its list
        for line in lines[1:-2]:
            if line.startswith("  - "):
                if rows is None:
                    return None
                rows.append(json.loads(line[4:]))
                continue
            name, colon, value = line.partition(":")
            if not colon or name in found or value and not value.startswith(" "):
                return None
            found[name] = json.loads(value) if value else []
            rows = None if value else found[name]
    except (OSError, ValueError, LookupError):
        return None
    if list(found) != ["scan", *LISTS, "coverage"] or not isinstance(found["scan"], dict) or not all(isinstance(found[name], list) for name in LISTS):
        return None
    if not all(_written(name, row) for name in LISTS for row in found[name]) or not _counted(found["coverage"], COVERAGE, COVERAGE):
        return None
    told = found["scan"]
    if set(told) - set(SCAN) or told.get("result") not in RESULTS or told.get("baseline", BASELINES[0]) not in BASELINES or run is not None and told.get("run") != run:
        return None
    return found


def _written(name: str, row: object) -> bool:
    """Whether a row that was read is one this module writes under this list: its keys, its code and its words."""
    if not isinstance(row, dict) or set(row) - set(KEYS[name]) or row.get("change" if name == "contract_changes" else "code") not in IN[name]:
        return False
    return all(type(row.get(key, "")) is str for key in ("id", "tool", "param", "pointer", "field", "signature")) and _counted(row, (), ("count", "lost", "added")) and \
        all(row[key] in allowed for key, allowed in (("expected", OUTCOMES + STARTS + TYPES), ("actual", OUTCOMES + STARTS + TYPES), ("side", SIDES), ("reason", REASONS), ("part", PARTS)) if key in row)


def _counted(found: object, needed: tuple, numbers: tuple) -> bool:
    """Whether what was read has the numbers it must have, and a number wherever it may have one."""
    return isinstance(found, dict) and set(needed) <= set(found) and all(type(found[key]) is int and found[key] >= 0 for key in numbers if key in found)


def _json(value: object) -> str:
    """A value on one line. What a reader of YAML may not take as it is, such as a control character, is escaped."""
    said = json.dumps(value, ensure_ascii=False)
    return said if said.isprintable() else json.dumps(value)


def _scan(told: object) -> dict:
    if not isinstance(told, dict) or set(told) - set(SCAN) or not {"base", "head", "result", "attempts"} <= set(told):
        raise Unprintable("scan: a key that is not of a scan, or one that is missing")
    for key, value in told.items():
        if key == "result":
            _among(value, RESULTS, key)
        elif key == "baseline":
            _among(value, BASELINES, key)
        elif key == "attempts":
            _number(value, key)
        elif value != "" and not revision(value):
            raise Unprintable(f"scan: {key} does not name a commit, a version or a run")
    return {key: told[key] for key in SCAN if key in told}


def _coverage(counted: object) -> dict:
    if not isinstance(counted, dict) or set(counted) != set(COVERAGE):
        raise Unprintable("coverage: a class that is not counted, or one that is missing")
    return {key: _number(counted[key], key) for key in COVERAGE}


def _row(name: str, row: dict, known: Known) -> dict:
    """A row of the scan as it is written: its keys in their order, each value looked up in the list it must be of."""
    code = row.get("change" if name == "contract_changes" else "code")
    if type(code) is not str or code not in IN[name]:
        raise Unprintable(f"{name}: a code that is not of this list")
    if set(row) - set(KEYS[name]) - set(LEFT_OUT.get(name, ())):
        raise Unprintable(f"{name}: a key that is not of this list")
    return {key: _value(key, row[key], code, known) for key in KEYS[name] if key in row}


def _value(key: str, value: object, code: str, known: Known) -> object:
    if key in ("code", "change"):
        return code
    if key in ("expected", "actual"):
        return _among(value, OUTCOMES + STARTS if code == "outcome-changed" else TYPES if code == "type-changed" else (), key)
    if key in ("side", "reason", "part"):
        return _among(value, {"side": SIDES, "reason": REASONS, "part": PARTS}[key], key)
    if key == "id":
        return _among(value, (*known.places, *PSEUDO), key)
    if key == "tool":
        return value if type(value) is str and (value in known.tools or value in PSEUDO) else _name(value, key)
    if key == "param":
        return _name(value, key)
    if key == "pointer":
        return _place_in_a_contract(value)
    if key == "field":
        return _place_in_an_answer(value, known)
    if key == "signature":
        if type(value) is not str or not DIGEST.fullmatch(value):
            raise Unprintable("signature is not a digest")
        return value
    return _number(value, key)


def _among(value: object, allowed: tuple, key: str) -> object:
    if type(value) is not str or value not in allowed:
        raise Unprintable(f"{key}: a word that is not in its list")
    return value


def _number(value: object, key: str) -> int:
    if type(value) is not int or value < 0:
        raise Unprintable(f"{key} is not a number")
    return value


def _name(value: object, key: str) -> str:
    """A name a build gives: as it is when it has the form of a name or is the digest of one already."""
    if type(value) is not str:
        raise Unprintable(f"{key} is not a name")
    return value if NAME.fullmatch(value) or value[:1] == "~" and DIGEST.fullmatch(value[1:]) else "~" + digest(value)


def _place_in_a_contract(value: object) -> str:
    """The place of a change in a contract, as scanner.contract tells it: every step is a key of the kept entry (a
    name, or `~` and the digest of what is none), the number of an item, or `*`."""
    try:
        steps = path(value)
    except ValueError:
        raise Unprintable("pointer is not a place in a contract") from None
    return _pointer("*" if step is EACH else step if step.isascii() and step.isdigit() else _name(step, "pointer") for step in steps)


def _place_in_an_answer(value: object, known: Known) -> str:
    """A place in a structured content: the scan keeps the digests of its keys, and a key is written by name when the
    name is known. `/` is the content itself."""
    if not isinstance(value, (list, tuple)) or not all(step is EACH or type(step) is str and DIGEST.fullmatch(step) for step in value):
        raise Unprintable("field is not a place in an answer")
    return _pointer("*" if step is EACH else pointer((known.names[step],))[1:] if step in known.names else "~" + step for step in value) or "/"


def _pointer(steps: object) -> str:
    """A place as a JSON Pointer, of steps that are written as they are given: a name, `*` for every item of an
    array, or `~` and a digest for a key that has no name to be written by."""
    return "".join("/" + step for step in steps)  # type: ignore[attr-defined]


def _merged(rows: list, known: Known) -> list:
    """One row for the rows that say the same of several probes: it has the first of them in the catalogue, and their
    number when they are more than one. A row that counts probes itself keeps its count. A row of ALONE is a group
    of its own."""
    groups: dict = {}
    for number, row in enumerate(rows):
        groups.setdefault((number,) if row.get("code") in ALONE else tuple(row.get(key) for key in SAME), []).append(row)
    merged = []
    for same in groups.values():
        first = min(same, key=lambda row: known.position(row.get("id")))
        own = [row["count"] for row in same if "count" in row]
        count = sum(own) if own else len(same) if len(same) > 1 and "id" in first else None
        merged.append({key: count if key == "count" else first[key] for key in KEYS[MERGED[0]] if key in first or key == "count" and count is not None})
    return merged
