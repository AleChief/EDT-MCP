"""How the tables of the record and comparison tests are run.

A case is the answer of the base build to one probe and the answers of the new build to the same probe, each with the
rows the comparison must give for it. An answer is the text of an envelope as the server sends it: the harness reads it
and the production code makes its record. No test writes a record by hand.

Every case can be run on two stubs in place of the production code: an observer that records how a call ended and
nothing else, and a comparison that finds nothing. A case that passes on both proves nothing, and test_red_before.py
fails it.
"""

from __future__ import annotations

import json

from scanner import catalogue, compare, record
from scanner.canon import EACH, digest, pointer
from scanner.e2e import harness

ABSENT = object()
LISTS = ("broken", "lost_fields", "not_assessed")


def envelope(result: object = ABSENT, error: object = ABSENT) -> str:
    """The text of a JSON-RPC answer to request 1."""
    message = {"jsonrpc": "2.0", "id": 1}
    message.update({name: value for name, value in (("result", result), ("error", error)) if value is not ABSENT})
    return json.dumps(message, ensure_ascii=False)


def text(value: str, **more: object) -> dict:
    return {"type": "text", "text": value, **more}


def said(*content: dict, **more: object) -> dict:
    """The result of a call that answers with content alone."""
    return {"content": list(content), "isError": False, **more}


def answer(structured: object = ABSENT, *content: dict, **more: object) -> dict:
    """The result of a call: its structured content when given, and its content (one text when none is given)."""
    return {**said(*content or [text("ok")], **more), **({} if structured is ABSENT else {"structuredContent": structured})}


def refusal(message: str, **more: object) -> dict:
    """What the server answers when a tool refuses a call."""
    return answer({"success": False, "error": message, **more}, text(message), isError=True)


def asked(**declared: object) -> catalogue.Probe:
    """The probe of a case, read by the loader of the catalogue."""
    return catalogue.check({"probes": [{"id": "probe", "tool": "tool", "args": {}, **declared}]})[0]


def observed(said: object, probe: catalogue.Probe, make: object = record.probe) -> dict:
    """The record of an answer: the text of an envelope, or a result to put into one."""
    outcome, result = harness.read_answer(said if isinstance(said, str) else envelope(said), 1)
    return make(probe, outcome, result)


def names(value: object) -> set:
    """Every key of a JSON value, or of the JSON a text holds, at any depth."""
    if isinstance(value, str):
        try:
            return names(json.loads(value))
        except ValueError:
            return set()
    if isinstance(value, dict):
        return set(value).union(*(names(v) for v in value.values()))
    return set().union(*(names(v) for v in value)) if isinstance(value, list) else set()


def told(difference: compare.Difference, known: set) -> list:
    """The rows of a difference as lines, a place written with the names of `known`."""
    spelling = {digest(name): name for name in known}

    def line(row: dict) -> str:
        words = [row["code"]]
        if "field" in row:
            words.append(pointer(tuple(s if s is EACH else spelling.get(s, "~" + s) for s in row["field"])) or "/")
        if "expected" in row:
            words.append(f"{row['expected']} -> {row['actual']}")
        if "count" in row:
            words.append(f"x{row['count']}")
        if "lost" in row:
            words.append(f"lost {row['lost']} added {row['added']}")
        return " ".join(words + [row[name] for name in ("part", "signature") if name in row])

    return sorted(f"{name}: {line(row)}" for name in LISTS for row in getattr(difference, name))


def lines(difference: compare.Difference, known: set, expected: list) -> list:
    """What a difference says, to set against `expected`: its rows, and its class when a line of `expected` asks for it."""
    return sorted(told(difference, known) + [f"coverage: {difference.coverage}"] * any(line.startswith("coverage") for line in expected))


class Case:
    """One row of a table: `base`, then pairs of an answer of the new build and the lines expected for it. A line
    "coverage: <class>" among them asks for the class of the probe too. `declared` are the fields of the probe."""

    def __init__(self, name: str, base: object, *steps: tuple, **declared: object):
        self.name, self.base, self.steps, self.declared = name, base, steps, declared

    def check(self, make: object = record.probe, judge: object = compare.probe) -> None:
        probe = asked(**self.declared)
        base = observed(self.base, probe, make)
        for number, (build, expected) in enumerate(self.steps, 1):
            got = lines(judge(base, observed(build, probe, make)), {"error", "code"} | names(self.base) | names(build), expected)
            if got != sorted(expected):
                raise AssertionError(f"{self.name}, answer {number}: expected {sorted(expected)}, got {got}")


def only_the_outcome(probe: catalogue.Probe, outcome: str, result: object = None) -> dict:
    """Stub A: an observer that records how the call ended and nothing else."""
    return record.bare(outcome)


def no_rows(base: dict, build: dict) -> compare.Difference:
    """Stub B: a comparison without rows."""
    return compare.Difference()


STUBS = {"A, an observer that keeps only the outcome": {"make": only_the_outcome}, "B, a comparison without rows": {"judge": no_rows}}


def run(test: object, cases: list) -> None:
    for case in cases:
        with test.subTest(case.name):
            case.check()
