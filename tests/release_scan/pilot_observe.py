#!/usr/bin/env python3
"""The worker of the pilot: asks one running EDT every probe once and keeps digests of the answers. Started by pilot.py.

It is observe.py with three differences: one pass over the catalogue, in its order or backwards; no answer is read,
only its fingerprints are written down; every step of the attempt is timed. Nothing is replaced in an answer: the
folder and the port are the same in every attempt, and what still differs from attempt to attempt is what the pilot
is there to find. One thing is put in order: the keys the server's generic summary of a structure lists. Beside the
digest of the remainder and of the structure stands one that does not see the order of lines and of items, so that
a difference of order alone can be told. With --keep-texts the answers themselves are written down too, each value
up to KEEP characters.

An answer in which the server itself says the workspace was not ready is no observation. The worker waits until both
projects read ready and asks the probe once more; the second answer is the one kept, and "reasked" names the probe.
When that answer says the same, the probe is not_checked: server-not-ready in this attempt, and "unready" names it.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import sys
import time
import traceback
from pathlib import Path

from observe import DEMO, EXTENSION, READY, Malformed, Observer, Stop, admitted, askable, strict, tools
from scanner.digest import digest
from scanner.e2e import harness, ratchet

KEEP = 20_000  # characters of one kept value; the record says how long a longer one was
TYPES = ((type(None), "n"), (bool, "b"), (int, "i"), (float, "i"), (str, "s"), (dict, "o"), (list, "a"))  # bool before int
# The text ToolContentText.describeObject makes of a structure: "OK - checks: 50 - keys: total, checks". It lists the keys
# in the order the object happens to hold them, which is not the same in every EDT.
SUMMARY = re.compile(r"(OK(?: - \w+: \d+)? - keys: )(\w+(?:, \w+)*)")
# What the server says in an answer it gives before the workspace is ready, as its sources word it: MetadataDetailsView,
# MetadataReferenceService, ProblemWarnings, ProjectStateChecker. A guide that quotes a label has it in backticks.
UNREADY = re.compile(r"(?<!`)\*\*(?:Extension coverage|Scan) incomplete:\*\*|Still building \(markers may be incomplete\)|Project is building"
                     r"|Please wait and retry|[Rr]etry once list_projects reports|not ready")


def canon(value: object) -> str:
    """The canonical form: two values are the same when these bytes are."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def mark(value: object) -> str:
    return hashlib.sha256(canon(value).encode("ascii")).hexdigest()[:16]


def step(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def leaves(value: object, path: str = "") -> dict[str, str]:
    """{JSON Pointer: type letter and digest} of every scalar and every empty container."""
    if isinstance(value, dict) and value:
        return {p: d for k, v in value.items() for p, d in leaves(v, f"{path}/{step(k)}").items()}
    if isinstance(value, list) and value:
        return {p: d for i, v in enumerate(value) for p, d in leaves(v, f"{path}/{i}").items()}
    return {path: next(letter for kind, letter in TYPES if isinstance(value, kind)) + mark(value)[:8]}


def unkeyed(value: object, path: str = "") -> list[str]:
    """Pointers of the arrays no declared identity can compare item by item: two items are the same in every scalar field.

    An array of scalars is not among them: it is compared as a set of values. Indexes are written as *."""
    found: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            found.update(unkeyed(v, f"{path}/{step(k)}"))
    elif isinstance(value, list):
        if any(isinstance(v, (dict, list)) for v in value):
            keys = [canon({k: x for k, x in v.items() if not isinstance(x, (dict, list))} if isinstance(v, dict) else v) for v in value]
            if len(set(keys)) < len(keys):
                found.add(path)
        for v in value:
            found.update(unkeyed(v, f"{path}/*"))
    return sorted(found)


def remainder(result: dict, structured: object) -> dict:
    """The answer without its structured content and without a text that is an exact JSON copy of it. A text that is
    the generic summary of this structure lists its keys in their alphabetical order."""
    rest = {k: v for k, v in result.items() if k != "structuredContent"}
    if structured is not None and isinstance(rest.get("content"), list):
        rest["content"] = [summed(item, structured) for item in rest["content"] if not copy_of(item, structured)]
    return rest


def summed(item: object, structured: object) -> object:
    found = SUMMARY.fullmatch(item["text"]) if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str) else None
    if not found or not isinstance(structured, dict) or sorted(found[2].split(", ")) != sorted(structured):
        return item
    return {**item, "text": found[1] + ", ".join(sorted(structured))}  # type: ignore[union-attr]


def copy_of(item: object, structured: object) -> bool:
    try:
        return isinstance(item, dict) and item.get("type") == "text" and canon(json.loads(item["text"])) == canon(structured)
    except (KeyError, TypeError, ValueError):
        return False


def readable(rest: object) -> str:
    """The remainder as lines a person can compare: every text as it is, anything else in its canonical form."""
    if not isinstance(rest, dict):
        return canon(rest)
    content = rest.get("content") if isinstance(rest.get("content"), list) else None
    lines = [f"{k}: {canon(v)}" for k, v in sorted(rest.items()) if k != "content" or content is None]
    lines += [item["text"] if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str) else canon(item) for item in content or []]
    return "\n".join(lines).encode("utf-8", "replace").decode()


def lines(rest: object) -> list[str]:
    """The remainder as a heap of lines: those of every text and of the text of every embedded resource, anything else
    in its canonical form. Two remainders that differ by the order of their lines alone give the same heap."""
    if not isinstance(rest, dict) or not isinstance(rest.get("content"), list):
        return sorted(readable(rest).split("\n"))
    found = [f"{k}: {canon(v)}" for k, v in rest.items() if k != "content"]
    for item in rest["content"]:
        inner = item.get("resource") if isinstance(item, dict) else None
        if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
            found += item["text"].split("\n")
        elif isinstance(inner, dict) and isinstance(inner.get("text"), str):
            found += [canon({**item, "resource": {k: v for k, v in inner.items() if k != "text"}}), *inner["text"].split("\n")]
        else:
            found.append(canon(item))
    return sorted(found)


def any_order(value: object) -> object:
    """The value with every array of objects, at any depth, in one order: that of the canonical forms of its items.
    A text of several lines, such as a report a structure carries beside its rows, is the heap of its lines."""
    if isinstance(value, dict):
        return {k: any_order(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [any_order(v) for v in value]
        return sorted(items, key=canon) if items and all(isinstance(v, dict) for v in items) else items
    return sorted(value.split("\n")) if isinstance(value, str) and "\n" in value else value


def whole(kept: dict, **values: str) -> dict:
    """Adds the values themselves to what is kept of an answer, and the length of each that had to be cut."""
    for name, value in values.items():
        kept[name] = value[:KEEP]
        if len(value) > KEEP:
            kept.setdefault("cut", {})[name] = len(value)
    return kept


def facts(result: object, keep: bool = False) -> dict:
    """What is kept of one answer. `class` is how a comparison could treat it: by its data, by its outcome only, or
    as data with an array that cannot be compared item by item. "rest_set" and "data_set" are the digests of the
    remainder as a heap of lines and of the structure with its arrays of objects in one order and its texts as heaps
    of lines: they stay the same where "rest" and "data" differ by an order alone. With `keep`, "text" is the
    remainder as readable() gives it and "structure" the canonical JSON of the structured content."""
    none = {"data": None, "rest": None, "class": "outcome_only"}
    if result is None:
        return none
    if result.rpc_error:  # type: ignore[attr-defined]
        kept = {**none, "rest": mark(result.rpc_error), "rest_set": mark(lines(result.rpc_error))}  # type: ignore[attr-defined]
        return whole(kept, text=readable(result.rpc_error)) if keep else kept  # type: ignore[attr-defined]
    structured = result.result.get("structuredContent")  # type: ignore[attr-defined]
    rest = remainder(result.result, structured)  # type: ignore[attr-defined]
    kept = {**none, "rest": mark(rest), "rest_set": mark(lines(rest))}
    if keep:
        whole(kept, text=readable(rest))
    if structured is not None:
        loose = unkeyed(structured)
        kept.update({"data": mark(structured), "data_set": mark(any_order(structured)), "class": "unobserved" if loose else "data", "unkeyed": loose, "leaves": leaves(structured)})
        if keep:
            whole(kept, structure=canon(structured))
    return kept


def files(folders: list[Path]) -> dict[str, str]:
    """{path: digest} of every file the attempt put into the workspace."""
    found = {}
    for folder in folders:
        for path in folder.rglob("*"):
            try:
                if path.is_file():
                    found[path.relative_to(folder.parent).as_posix().encode("utf-8", "replace").decode()] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            except OSError:  # EDT took the file away between the listing and the reading
                found[path.relative_to(folder.parent).as_posix().encode("utf-8", "replace").decode()] = "gone"
    return found


class Pilot(Observer):
    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.reverse, self.texts, self.doing, self.since, self.waits = args.reverse, args.keep_texts, "", 0.0, []
        self.reasked: list[str] = []  # the probes whose first answer says the workspace was not ready
        self.unready: list[str] = []  # those of them whose second answer says so too

    def phase(self, name: str) -> None:
        """Says which step of the attempt begins, and how long the one before it took."""
        now = time.monotonic()
        if self.doing:
            self.tell("took", name=self.doing, seconds=round(now - self.since, 3))
        self.doing, self.since = name, now
        if name:
            self.tell("phase", name=name)

    def timed(self, wait):  # type: ignore[no-untyped-def]
        def waited(*args: object, **more: object) -> object:
            began = time.monotonic()
            try:
                return wait(*args, **more)
            finally:
                self.waits.append(round(time.monotonic() - began, 3))
        return waited

    def settle(self) -> int:
        readings = super().settle()
        self.tell("settled", readings=readings)
        return readings

    def problems(self, result: object) -> object:
        return mark(result.result)  # type: ignore[attr-defined]

    def written(self) -> object:
        return mark(files(self.projects()))

    def once(self, probe: dict) -> tuple[dict, bool]:
        """(what is kept of one answer to the probe, whether the server says in it that the workspace was not ready)"""
        began = time.monotonic()
        outcome, result = self.ask(probe["tool"], probe["args"])
        seconds = round(time.monotonic() - began, 3)
        early = result is not None and bool(UNREADY.search(json.dumps(result.raw, ensure_ascii=False)))  # type: ignore[attr-defined]
        try:
            return {"outcome": outcome, "seconds": seconds, **facts(result, self.texts)}, early
        except ValueError:  # NaN or Infinity: not JSON
            return {"outcome": "malformed", "seconds": seconds, **facts(None)}, early

    def seen(self, probe: dict) -> dict:
        """What is kept of the probe: its answer, or the second one when the first came before the workspace was ready."""
        kept, early = self.once(probe)
        if early:
            self.reasked.append(probe["id"])
            self.tell("wait", id=probe["id"], tool=probe["tool"])  # a line before and after the wait: a worker that writes nothing is stopped
            harness.wait_for_named_projects_ready([DEMO, EXTENSION], READY)
            self.tell("call", id=probe["id"], tool=probe["tool"])
            kept, early = self.once(probe)
            if early:
                self.unready.append(probe["id"])
                kept["not_checked"] = "server-not-ready"
        return kept

    def run(self) -> None:
        harness._post = strict(harness._post)
        harness.wait_for_named_projects_ready = self.timed(harness.wait_for_named_projects_ready)
        self.phase("tools")
        harness.initialize()
        listed = tools()
        self.tell("tools", count=len(listed), names=mark(sorted(listed)), entries=mark(listed))
        harness._post = admitted(harness._post, listed)
        self.phase("own")
        self.own()
        self.phase("load")
        self.load(DEMO, "cf", platformVersion="8.5.1")
        self.load(EXTENSION, "cfe", baseProjectName=DEMO)
        settings = self.ws / DEMO / ".settings"
        settings.mkdir(exist_ok=True)
        (settings / "metadata-tags.yaml").write_bytes((self.files / "metadata-tags.yaml").read_bytes())
        if harness.wait_for_named_projects_ready([DEMO, EXTENSION], READY).get(DEMO) != "ready":
            raise Stop("fixture-not-loaded")
        self.tell("waits", ready=self.waits)
        self.phase("settle")
        self.settle()
        self.phase("probes")
        before = files(self.projects())
        for probe in reversed(self.probes) if self.reverse else self.probes:
            if not askable(probe, listed):
                self.tell("probe", id=probe["id"], tool=probe["tool"], outcome="not-offered", seconds=0, **facts(None))
                continue
            self.tell("call", id=probe["id"], tool=probe["tool"])
            kept = self.seen(probe)
            self.tell("probe", id=probe["id"], tool=probe["tool"], **kept)
            if kept["outcome"] == "no-connection" or harness.calls_aborted():
                raise Stop("no-answer" if kept["outcome"] == "no-answer" else "no-connection")
        self.phase("end")
        self.tell("unready", probes=self.unready)
        self.tell("reasked", probes=self.reasked)
        after = files(self.projects())
        self.tell("files", before=mark(before), after=mark(after), wrote=sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p)))
        self.tell("log", signatures=sorted(digest(m) for m in ratchet._collect_our_errors(str(self.ws), None)[0]))
        self.own()  # the same server to the end
        self.phase("")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--workspace", "--files", "--probes", "--out"):
        ap.add_argument(name, type=Path, required=True)
    ap.add_argument("--reverse", action="store_true", help="ask the probes from the last to the first")
    ap.add_argument("--keep-texts", action="store_true", help=f"write down the answers themselves too, up to {KEEP} characters of each value")
    ap.set_defaults(evidence=None)
    seen = Pilot(ap.parse_args())
    try:
        seen.run()
    except Stop as e:
        seen.tell("stop", code=str(e))
    except (Malformed, json.JSONDecodeError):
        seen.tell("stop", code="malformed")
    except (harness.E2ECallTimeout, TimeoutError):
        seen.tell("stop", code="no-answer")
    except (OSError, http.client.HTTPException):
        seen.tell("stop", code="no-connection")
    except (AssertionError, harness.E2EAssertion):
        seen.tell("stop", code="refused")
    except Exception as e:  # noqa: BLE001 - told by type and place: the text may quote an answer or a path
        frame = traceback.extract_tb(e.__traceback__)[-1]
        seen.tell("stop", code="scanner-failed", where=f"{type(e).__name__} at {Path(frame.filename).name}:{frame.lineno}")
    else:
        seen.tell("end")
    finally:
        seen.out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
