"""The catalogue of the scan, probes.json: the calls it makes and how the answer to each is compared.

The file is data: it holds no code and no expected answer. What a probe leaves out of the comparison it leaves out
with a reason; the reason is for the reader of the file and is not used by the scan.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from scanner.canon import EACH, path, pointer

FILE = Path(__file__).resolve().parents[1] / "probes.json"
WORDING = ("message", "hint", "note", "report", "help", "error", "reason", "warning", "description")


class Refused(ValueError):
    """probes.json says something the scan does not know how to follow."""


@dataclass(frozen=True)
class Probe:
    """One call and how its answer is compared. A place is a path of scanner.canon into the structured content."""

    id: str
    tool: str
    args: dict
    identity: dict = field(default_factory=dict)  # the path of an array: the fields that tell its items apart
    ordered: frozenset = frozenset()  # arrays whose order is compared
    unordered: frozenset = frozenset()  # arrays whose order is left out
    volatile: frozenset = frozenset()  # places compared by presence and type only
    unjudged: frozenset = frozenset()  # wording under a name that does not tell
    exact: frozenset = frozenset()  # places compared exactly in spite of a name of wording
    unread_ignored: bool = False  # what is not compared is not looked at either
    unordered_text: bool = False  # the lines of a text are compared in no order


def wording(key: object) -> bool:
    """Whether a key names wording: a word of WORDING, or the same word with a final s."""
    return isinstance(key, str) and (key in WORDING or key.endswith("s") and key[:-1] in WORDING)


def load(file: Path = FILE) -> list[Probe]:
    """The probes of a catalogue file, in its order, or Refused."""
    try:
        document = json.loads(Path(file).read_text(encoding="utf-8"))
    except ValueError as error:
        raise Refused(f"{Path(file).name} is not JSON: {error}") from None
    return check(document)


def check(document: object) -> list[Probe]:
    """The probes of a parsed catalogue, or Refused with what is wrong and where.

    Refused: a field the scan does not know (the old `form` and `varies` too), an id that comes twice, an exclusion
    without a reason, a place that is no JSON Pointer or that one declaration reads as an array and another as an
    object, an array both ordered and unordered, a place both exact and unjudged, and an identity field that is not
    compared: one named volatile or unjudged, or one with a name of wording that `exact` does not list."""
    probes = _fields(document, "the catalogue", ("probes",)).get("probes")
    if not isinstance(probes, list):
        raise Refused("the catalogue: probes is not a list")
    read, taken = [], set()
    for number, entry in enumerate(probes, 1):
        probe = _probe(entry, f"probe {number}")
        if probe.id in taken:
            raise Refused(f"probe {number}: the id {probe.id} is taken")
        taken.add(probe.id)
        read.append(probe)
    return read


def _probe(entry: object, where: str) -> Probe:
    _fields(entry, where, ("id", "tool", "args", "json", "unread", "unordered_text"))
    for name in ("id", "tool"):
        if not isinstance(entry.get(name), str) or not entry[name]:
            raise Refused(f"{where}: {name} is not a name")
    if not isinstance(entry.get("args"), dict):
        raise Refused(f"{where}: args is not an object")
    where = f"probe {entry['id']}"
    told = _fields(entry.get("json", {}), f"{where}: json", ("identity", "ordered", "unordered", "volatile", "unjudged", "exact"))
    if "unread" in entry:
        _reason(_fields(entry["unread"], f"{where}: unread", ("ignored",)).get("ignored"), f"{where}: unread.ignored")
    if "unordered_text" in entry:
        _reason(entry["unordered_text"], f"{where}: unordered_text")
    probe = Probe(entry["id"], entry["tool"], entry["args"],
                  identity=_identity(told.get("identity", {}), f"{where}: identity"),
                  ordered=_places(told.get("ordered", []), f"{where}: ordered"),
                  unordered=_excused(told.get("unordered", {}), f"{where}: unordered"),
                  volatile=_excused(told.get("volatile", {}), f"{where}: volatile"),
                  unjudged=_places(told.get("unjudged", []), f"{where}: unjudged"),
                  exact=_places(told.get("exact", []), f"{where}: exact"),
                  unread_ignored="unread" in entry, unordered_text="unordered_text" in entry)
    for array, names in probe.identity.items():
        for name in names:
            place = (*array, EACH, name)
            if place in probe.volatile or place in probe.unjudged or wording(name) and place not in probe.exact:
                raise Refused(f"{where}: identity: {pointer(place)} is not compared, so it cannot tell items apart")
    _agree(probe, where)
    return probe


def _agree(probe: Probe, where: str) -> None:
    """Refused when the declarations of a probe contradict each other."""
    for one, other, names in ((probe.ordered, probe.unordered, "ordered and unordered"), (probe.exact, probe.unjudged, "exact and unjudged")):
        for place in sorted(one & other, key=pointer):
            raise Refused(f"{where}: {pointer(place)} is both {names}")
    arrays = set(probe.identity) | probe.ordered | probe.unordered
    places = arrays | probe.volatile | probe.unjudged | probe.exact
    arrays |= {place[:at] for place in places for at, segment in enumerate(place) if segment is EACH}
    objects = {place[:at] for place in places for at, segment in enumerate(place) if segment is not EACH}
    for place in sorted(arrays & objects, key=pointer):
        raise Refused(f"{where}: {pointer(place)} is an array in one place and an object in another; * stands for the items of an array")


def _fields(value: object, where: str, known: tuple) -> dict:
    if not isinstance(value, dict):
        raise Refused(f"{where} is not an object")
    for name in value:
        if name not in known:
            raise Refused(f"{where}: unknown field {name}")
    return value


def _reason(value: object, where: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"{where}: what is left out needs a reason")


def _place(text: object, where: str) -> tuple:
    try:
        return path(text)
    except ValueError:
        raise Refused(f"{where}: {text!r} is not a JSON Pointer") from None


def _places(value: object, where: str) -> frozenset:
    if not isinstance(value, list):
        raise Refused(f"{where} is not a list of places")
    return frozenset(_place(text, where) for text in value)


def _excused(value: object, where: str) -> frozenset:
    if not isinstance(value, dict):
        raise Refused(f"{where} is not an object of places and reasons")
    for text, reason in value.items():
        _reason(reason, f"{where}: {text}")
    return frozenset(_place(text, where) for text in value)


def _identity(value: object, where: str) -> dict:
    if not isinstance(value, dict):
        raise Refused(f"{where} is not an object of arrays and fields")
    for text, names in value.items():
        if not isinstance(names, list) or not names or not all(isinstance(name, str) for name in names) or len(set(names)) < len(names):
            raise Refused(f"{where}: {text} needs a list of different field names")
    return {_place(text, where): tuple(names) for text, names in value.items()}
