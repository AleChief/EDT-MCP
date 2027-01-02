"""One attempt: a new EDT with a build, in the folder and on the port of every attempt, observed by a process of its
own, and what that process left as one observation.

The folder, the port and the profile of tools are the same in every attempt of every scan, so an answer that names one
of them does not differ between two builds for that reason. Attempts therefore come strictly one after another: the
folder is made anew for each, and a folder or a port that another process holds stops the scan. Nothing is removed
that this process did not make, a link in the place of the folder is not followed, and no free port is looked for.
Only a test gives a scan another folder and port.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from scanner import disk, fixture
from scanner.canon import digest
from scanner.edt import PORT, Edt, NoLauncher, NoServer, build_of, bundles_of, java_of, listening, stop_tree
from scanner.limits import Limits

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT.parent / "e2e"
BOX = "release-scan-box"
FORMAT = 2  # of a kept observation
# The lists of an observation that name the probes it has no record of, and the code that says why.
UNRECORDED = {"unready": "server-not-ready", "unchecked": "schema-not-supported"}
# The word for an attempt that ended before its first probe, by the step it ended on.
STARTS = {"tools": "tools-list-failed", "own": "server-not-started", "load": "fixture-not-loaded", "settle": "fixture-not-settled"}
# Not failures of a build: the scan itself cannot go on, and such an attempt is not repeated.
STOPS = ("not-our-server", "call-not-read-only", "workspace-busy", "scanner-failed", "time-budget")
IDENTITY = ("scanner", "edt", "bundles", "java", "machine", "image")
_OURS: dict = {}  # the folders this process made and has not removed yet, each with what tells it from another in its place


@dataclass(frozen=True)
class Attempt:
    """How one attempt ended. `status` is "complete" (it went to its end and a probe got an answer), "failed" (the
    build or EDT: such an attempt is repeated once) or "stopped" (the scan cannot go on).

    A complete attempt has its `observation`. Of any other one only this is kept: the `word` that says why, the place
    (`id` and `tool` of the probe, or $start) and how many probes of the catalogue were left `unanswered`."""

    status: str
    word: str = ""
    id: str = "$start"
    tool: str = "$start"
    unanswered: int = 0
    observation: object = None


@dataclass(frozen=True)
class Place:
    """Where every attempt of a scan runs: the folder each of them makes anew, and the port. A scan has the ones of
    the code, on every machine. A test gives a scan its own, so that two runs of the tests on one machine do not take
    the folder and the port from each other."""

    folder: object = None  # None: BOX in the folder for temporary files of the machine
    port: int = PORT

    @property
    def box(self) -> Path:
        """The folder by its name in the folder that holds it. Only the way to that one is resolved: a link in the
        place of the folder itself is something that stands there, and what it leads to is not the folder."""
        named = Path(tempfile.gettempdir()) / BOX if self.folder is None else Path(self.folder)  # type: ignore[arg-type]
        return named.parent.resolve() / named.name


def free(limits: Limits, left: float, place: Place = Place()) -> bool:
    """Waits, no longer than the limit, until nothing listens on the port and nothing stands in the place of the
    folder. A folder this process left there is removed; anything else, a link included, is not touched."""
    box, end = place.box, time.monotonic() + min(limits.free, left)
    while True:
        busy = listening(place.port)  # while something answers there, the folder may be in use
        if not busy and box in _OURS:
            leave(box)
        if not busy and not os.path.lexists(box):
            return True
        if time.monotonic() > end:
            return False
        time.sleep(min(limits.pause, 1))


def take(place: Place = Place()) -> Path:
    """Makes the folder of an attempt; FileExistsError when something stands in its place, a link too."""
    box = place.box
    os.mkdir(box, 0o700)
    _OURS[box] = disk.folder(box)
    return box


def leave(box: Path) -> None:
    """Removes the folder this process made for an attempt. What stands in its place and is not that folder, a link
    or a folder of another process, is left as it is."""
    if _OURS.get(box) is not None and disk.folder(box) == _OURS[box]:
        shutil.rmtree(box, ignore_errors=True)
    if not os.path.lexists(box):
        _OURS.pop(box, None)


def copy_out(box: Path, evidence: Path) -> None:
    """Copies what an attempt wrote into its folder of the evidence. A link in the place of that folder is not
    written behind: FileExistsError. A link in the place of a copy is replaced by the copy."""
    evidence.parent.mkdir(parents=True, exist_ok=True)
    if disk.folder(evidence) is None:
        os.mkdir(evidence)
    for name in ("edt.log", "worker.log", "observed.jsonl"):
        if (box / name).is_file():
            disk.put(evidence / name, (box / name).read_bytes())


def scanner_id(probes: Path) -> str:
    """A digest of what asks the questions and reads the answers: the code of the scan, its catalogue, the list of
    files of its fixture, and the harness and the log ratchet of the e2e suite. The port, the profile of tools and the
    format of an observation are constants of that code."""
    own = [ROOT / "scan.py", ROOT / "observe.py", *sorted((ROOT / "scanner").glob("*.py")), ROOT / "scanner" / "fixture.sha256",
           E2E / "harness.py", E2E / "tools" / "test_edt_log_ratchet.py"]
    h = hashlib.sha256()
    for name, path in [*((path.relative_to(ROOT.parent).as_posix(), path) for path in own), ("probes.json", Path(probes))]:
        h.update(f"{name}\0".encode() + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]


def identity(home: Path, java: Path | None, probes: Path, place: Place = Place()) -> dict:
    """Everything but the build that shapes an answer. Two observations are compared only when each field is the same."""
    return {"scanner": scanner_id(probes), "edt": build_of(home), "bundles": bundles_of(home), "java": java_of(java),
            "machine": digest([platform.system(), platform.machine(), str(place.box), place.port]),
            "image": digest([os.environ.get("ImageOS", ""), os.environ.get("ImageVersion", "")])}


def observation(tools: dict, probes: dict, unready: list, files: dict, log: dict, unchecked: object = ()) -> dict:
    """What a complete attempt leaves to compare: the tools as scanner.contract keeps them, the record of every probe
    by its id, the ids of the probes the server was not ready for and of those whose answer could not be checked
    against its schema, and the records of $files and $log."""
    return {"tools": tools, "probes": probes, "unready": sorted(unready), "unchecked": sorted(unchecked), "files": files, "log": log}  # type: ignore[call-overload]


def unrecorded(seen: dict, place: str) -> str:
    """The code that says why an observation has no record of a probe; empty when it has one."""
    return next((code for name, code in UNRECORDED.items() if place in seen[name]), "")


def kept(seen: dict, identity: dict, revision: str) -> dict:
    """An observation as it is kept for later scans: with what made it and the commit it is of."""
    return {"format": FORMAT, "complete": True, "revision": revision, "identity": identity, **seen}


def named(revision: object) -> bool:
    """Whether this names a commit. Two observations of no commit are not observations of the same one."""
    return isinstance(revision, str) and bool(revision.strip())


def refused(saved: object, identity: dict, revision: str, planned: list) -> tuple:
    """Why a kept observation cannot stand for the base of this scan: the names of what does not fit, none when it
    can. It must be the observation of a complete attempt, of the commit the scan compares with, made the same way:
    every field of the identity the same. And the server must have been ready for every probe of it: one it was not
    ready for may answer in a scan of the base made now."""
    if not isinstance(saved, dict) or saved.get("format") != FORMAT:
        return ("format",)
    made = saved.get("identity") if isinstance(saved.get("identity"), dict) else {}
    found = [name for name in IDENTITY if made.get(name) != identity[name]]
    if not named(revision) or saved.get("revision") != revision:
        found.append("revision")
    if saved.get("complete") is not True or not whole(saved, planned):
        found.append("complete")
    elif saved["unready"]:
        found.append("unready")
    return tuple(found)


def whole(seen: dict, planned: list) -> bool:
    """Whether an observation holds what a complete attempt leaves: the tools, a record or the reason it has none for
    every probe of the catalogue and for no other, an answer among them, and the two records of the side effects."""
    tools, probes, without = seen.get("tools"), seen.get("probes"), [seen.get(name) for name in UNRECORDED]
    if not isinstance(tools, dict) or not tools or not isinstance(probes, dict) or not all(isinstance(ids, list) for ids in without):
        return False
    if not all(isinstance(entry, dict) and isinstance(entry.get("tree"), dict) and all(isinstance(entry.get(name), str) for name in ("fc", "fr")) for entry in tools.values()):
        return False
    if sorted([*probes, *(place for ids in without for place in ids)]) != sorted(probe.id for probe in planned):
        return False
    if not all(isinstance(made, dict) and {"outcome", "kinds", "data", "unread", "fc", "fr"} <= made.keys() for made in probes.values()):
        return False
    files, log = seen.get("files"), seen.get("log")
    if not isinstance(files, dict) or not {"wrote", "fc"} <= files.keys() or not isinstance(log, dict) or not isinstance(log.get("signatures"), list) or "fc" not in log:
        return False
    return any(made["outcome"] == "answer" for made in probes.values())


def warm_up(home: Path, java: Path | None, planned: list, limits: Limits, left: float, place: Place = Place()) -> Attempt | None:
    """Lets a freshly installed EDT resolve its bundles before its first attempt; None when it did.

    The start that resolves them fills the registry of extensions in another order than the later ones, and the first
    attempt would differ from the rest. What was resolved is kept only for a start with the same command and
    environment, so this is the start of an attempt with one option more, in the same folder."""
    if not free(limits, left, place):
        return Attempt("stopped", "workspace-busy")
    try:
        box = take(place)
    except FileExistsError:
        return Attempt("stopped", "workspace-busy")
    edt, code, waited = None, None, max(0.0, min(limits.start, left))
    try:
        edt = Edt(home, box, java, only_initialize=True, port=place.port)
        code = edt.proc.wait(waited)
    except (NoLauncher, subprocess.TimeoutExpired):
        pass
    finally:
        if edt:
            edt.stop()
        leave(box)
    if code == 0:
        return None
    return Attempt("stopped", "time-budget") if code is None and waited < limits.start else Attempt("failed", "server-not-started", unanswered=len(planned))


def attempt(home: Path, java: Path | None, probes: Path, planned: list, limits: Limits, left: float, anchor: dict | None = None, evidence: Path | None = None,
            place: Place = Place(), clock: object = time.monotonic) -> Attempt:
    """One attempt: EDT on a new workspace with a new copy of the fixture, and one process that observes it.

    `left` is what the budget of the run still allows, `anchor` the tools of the build this one is compared with.
    `evidence` is a folder for what the attempt wrote, for the person at this machine: nothing of it is filtered.
    `clock` tells the time the attempt is cut short by; only a test gives another than the one of the machine."""
    end = clock() + left  # type: ignore[operator]
    if not free(limits, left, place):
        return Attempt("stopped", "workspace-busy")
    try:
        box = take(place)
    except FileExistsError:
        return Attempt("stopped", "workspace-busy")
    edt = None
    try:
        try:
            edt = Edt(home, box, java, port=place.port)
            edt.wait(max(0.0, min(limits.start, end - clock())), limits.pause)  # type: ignore[operator]
        except (NoLauncher, NoServer):
            # The budget ended while the server was waited for: whether this build starts is not known.
            return Attempt("stopped", "time-budget") if clock() >= end else Attempt("failed", "server-not-started", unanswered=len(planned))  # type: ignore[operator]
        fixture.write(edt.files)
        return observed(edt, probes, planned, limits, end, anchor, clock)
    finally:
        if edt:
            edt.stop()
        try:
            if evidence:
                copy_out(box, evidence)
        finally:
            leave(box)


def observed(edt: Edt, probes: Path, planned: list, limits: Limits, end: float, anchor: dict | None, clock: object = time.monotonic) -> Attempt:
    """What the observing process wrote about this EDT, read as one attempt."""
    lines = edt.box / "observed.jsonl"
    lines.touch()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MCP_", "EDT_MCP_", "E2E_"))}
    env.update(MCP_HOST="127.0.0.1", MCP_PORT=str(edt.port), MCP_CALL_TIMEOUT=str(limits.call), E2E_BUILDING_RETRY_TIMEOUT=str(math.ceil(limits.building)),
               EDT_MCP_EDT_WORKSPACE=str(edt.ws), EDT_MCP_ALLOWED_ROOTS=edt.roots, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    cmd = [sys.executable, str(ROOT / "observe.py"), "--workspace", str(edt.ws), "--files", str(edt.files), "--probes", str(probes), "--out", str(lines), "--limits", limits.told()]
    if anchor is not None:
        (edt.box / "anchor.json").write_text(json.dumps(anchor), encoding="utf-8")
        cmd += ["--anchor", str(edt.box / "anchor.json")]
    with open(edt.box / "worker.log", "wb") as log:  # never printed: a traceback may quote an answer
        worker = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, start_new_session=os.name != "nt")
    try:
        why = watch(worker, lines, end, limits, clock)
    finally:
        if worker.poll() is None:
            stop_tree(worker)
    return read(lines.read_text(encoding="utf-8"), why, planned)


def watch(worker: subprocess.Popen, lines: Path, end: float, limits: Limits, clock: object = time.monotonic) -> str:
    """Waits for the observing process. The word that says why it has to be stopped, or an empty one when it ended by
    itself: it wrote nothing for longer than a call, its repeats and the job it became may take, or the budget is out.
    `end` is a time of `clock`."""
    size, moved = -1, clock()  # type: ignore[operator]
    while True:
        try:
            worker.wait(min(0.5, max(limits.pause, 0.01)))
            return "" if worker.returncode == 0 else "scanner-failed"
        except subprocess.TimeoutExpired:
            pass
        now = clock()  # type: ignore[operator]
        if lines.stat().st_size != size:
            size, moved = lines.stat().st_size, now
        if now > end:
            return "time-budget"
        if now - moved > limits.stall:
            return "no-answer"


def read(text: str, why: str, planned: list) -> Attempt:
    """The lines of the observing process as one attempt. It is complete only with its last line and an answered
    probe: nothing is concluded from the absence of a line that says it failed.

    An attempt that ended before the step of its probes failed on $start, with the word of the step; one that got no
    answer at all did not load its fixture either. Later the place is the probe asked last: the first probe of the
    catalogue when none was asked yet, and the last one after the last probe. The word is `no-answer` when a call ran
    out of time and `no-connection` for anything else that cut the attempt."""
    tools, probes, unready, unchecked, files, log = {}, {}, [], [], None, None
    phase, asked, stop, ended, told = "tools", "", "", False, 0
    for line in text.splitlines():
        try:
            fact = json.loads(line)
        except ValueError:
            break  # the process was stopped in the middle of a line
        kind = fact.get("kind")
        if kind == "phase":
            phase = fact["name"]
        elif kind == "tools":
            tools = fact["tools"]
        elif kind == "call":
            asked = fact["id"]
        elif kind == "probe":
            told += 1
            if fact.get("unready"):
                unready.append(fact["id"])
            elif fact.get("unchecked"):
                unchecked.append(fact["id"])
            else:
                probes[fact["id"]] = fact["record"]
        elif kind == "files":
            files = fact["record"]
        elif kind == "log":
            log = fact["record"]
        elif kind == "stop":
            stop = fact["code"]
        ended = kind == "end"
    code = why or stop or ("" if ended else "scanner-failed")
    if code in STOPS:
        return Attempt("stopped", code)
    if not code:
        seen = observation(tools, probes, unready, files or {}, log or {}, unchecked)
        if whole(seen, planned):
            return Attempt("complete", observation=seen)
        if files is None or log is None or sorted([*probes, *unready, *unchecked]) != sorted(probe.id for probe in planned):
            return Attempt("stopped", "scanner-failed")  # the process said it ended and did not write what an attempt leaves
        return Attempt("failed", "fixture-not-loaded", unanswered=len(planned))
    if phase in STARTS:
        return Attempt("failed", STARTS[phase], unanswered=len(planned))
    by_id = {probe.id: probe for probe in planned}
    last = planned[-1] if phase == "end" else by_id.get(asked, planned[0])
    return Attempt("failed", "no-answer" if code == "no-answer" else "no-connection", last.id, last.tool, len(planned) - told)
