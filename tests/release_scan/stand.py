"""The stand of the tests that run scan.main() from end to end, with the fake launcher of fake_edt in place of 1C:EDT.

A build is a scenario of the fake launcher: what its server lists and answers, start by start. The code of the scan
runs as it is: it installs the build into a copy of the fake EDT, starts that copy in the folder and on the port of
its attempts, and observes it with a process of its own. A test gives limits of a second and a clock of its own, and
reads the result the scan wrote and the journal the fake launcher kept. The folder and the port are the stand's own:
two runs of the tests on one machine do not take them from each other.

The launcher is a script, so these tests run where a script can be started as a program: on Linux and macOS.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

import scan
from scanner import collect, publish
from scanner.canon import digest, pointer
from scanner.edt import NoLauncher, launcher
from scanner.limits import Limits

HERE = Path(__file__).resolve().parent
FAKE = HERE / "fake_edt"
# Enough for a slow machine, and never waited for: nothing of the fake launcher takes time unless a test asks for it.
LIMITS = Limits(start=30, own=5, ready=10, settle=10, call=10, building=1, stall=30, free=5, install=60, budget=4200, pause=0.01)
PROBES = [{"id": "alpha.count", "tool": "alpha", "args": {}}, {"id": "beta.named", "tool": "beta", "args": {"name": "x"}}, {"id": "gamma.all", "tool": "gamma", "args": {}}]
KEYS = ("code", "side", "reason", "expected", "actual", "tool", "param", "change", "part", "count", "id")
NAMES = {digest(name): name for name in ("n", "rows", "id")}
UNNAMED = re.compile(r"~([0-9a-f]{16})")  # a key of an answer as a result writes it when nothing names the key


def runnable() -> bool:
    try:
        launcher(FAKE)
    except NoLauncher:
        return False
    return True


needs_launcher = unittest.skipUnless(runnable(), "the fake launcher is a script: it starts as a program on Linux and macOS only")


def link(target: Path, place: Path) -> bool:
    """Puts a link to `target` in `place`, whether or not anything is there to lead to; False where none can be made.
    Windows asks a privilege for a symbolic link and none for a junction, its link to a folder."""
    try:
        os.symlink(target, place, target_is_directory=not target.is_file())
    except OSError:
        return os.name == "nt" and not target.is_file() and subprocess.run(["cmd", "/c", "mklink", "/J", str(place), str(target)], capture_output=True).returncode == 0
    return True


def linked(path: Path) -> bool:
    """Whether a link stands here, a junction too."""
    try:
        os.readlink(path)
    except OSError:
        return False
    return True


def tool(name: str, reads: bool = True, **more: object) -> dict:
    """An entry of tools/list."""
    return {"name": name, "annotations": {"readOnlyHint": reads}, "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}}, **more}


def answer(structured: object = None, text: str = "ok", **more: object) -> dict:
    """What a call does: it answers with a text and, when given, a structured content."""
    return {"result": {"content": [{"type": "text", "text": text}], "isError": False, **({} if structured is None else {"structuredContent": structured}), **more}}


def build(*turns: dict, **said: object) -> dict:
    """The scenario of a build: three tools, each with an answer. `said` replaces keys of it; `calls` are merged tool
    by tool. `turns` are what differs in its first start, its second, and so on."""
    calls = {"alpha": answer({"n": 1}), "beta": answer(text="a name"), "gamma": answer(text="all"), **said.pop("calls", {})}  # type: ignore[dict-item]
    return {"tools": [tool("alpha"), tool("beta"), tool("gamma")], "calls": calls, **copy.deepcopy(said),
            "attempts": {str(number): turn for number, turn in enumerate(turns, 1) if turn}}


def lines(document: dict) -> list:
    """The rows as lines: the list, then what the row says, in one order. The rows are those of a result that was
    read, or the ones the scan makes; a key of an answer is spelled by NAMES either way."""
    found = []
    for name in scan.LISTS:
        for row in document[name]:
            words = [str(row[key]) for key in KEYS if key in row]
            if isinstance(row.get("field"), str):
                words.append(UNNAMED.sub(lambda unnamed: NAMES.get(unnamed[1], unnamed[0]), row["field"]))
            elif "field" in row:
                words.append(pointer(tuple(NAMES.get(step, step) if step is not None else None for step in row["field"])) or "/")
            found.append(f"{name}: " + " ".join(words))
    return sorted(found)


class Run:
    """What one scan left: its exit code, the result it wrote and the journals of the fake launcher."""

    def __init__(self, code: int, out: Path, cache: Path, said: str):
        self.code, self.cache, self.said = code, cache, said
        self.text = out.read_text(encoding="utf-8")
        self.document = publish.read(out)
        assert self.document is not None, "the scan left a file that is no result"
        self.result, self.lines, self.coverage = self.document["scan"]["result"], lines(self.document), self.document["coverage"]

    def journal(self, side: str, kind: str = "") -> list:
        """The lines the fake launcher wrote in the copy of EDT of a side, of one kind when given."""
        try:
            text = (self.cache / f"run-{side}" / "edt" / "journal.jsonl").read_text(encoding="utf-8")
        except OSError:
            return []
        return [fact for fact in map(json.loads, text.splitlines()) if not kind or fact["kind"] == kind]

    def called(self, side: str) -> list:
        """The tools the build of a side was called with, in order."""
        return [fact["tool"] for fact in self.journal(side, "call")]


class Stand:
    """A folder of its own for everything a scan touches: the builds, the cache, the results and the folder of the
    attempts; and a port of its own for them."""

    def __enter__(self) -> "Stand":
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name).resolve()
        self.before = os.environ.get("DISPLAY")
        (self.root / "tmp").mkdir()
        with socket.socket() as asked:  # a port nothing listens on: the scan is given it and looks for no other
            asked.bind(("127.0.0.1", 0))
            self.place = collect.Place(self.root / "tmp" / collect.BOX, asked.getsockname()[1])
        os.environ.setdefault("DISPLAY", ":0")  # the fake launcher shows nothing: no virtual display is started for it
        self.runs = 0
        (self.root / "probes.json").write_text(json.dumps({"probes": PROBES}), encoding="utf-8")
        return self

    def __exit__(self, *exc: object) -> None:
        if self.before is None:
            os.environ.pop("DISPLAY", None)
        collect._OURS.clear()
        self.folder.cleanup()

    @property
    def box(self) -> Path:
        return self.place.box

    def site(self, name: str, scenario: dict) -> Path:
        """The p2 folder of a build."""
        site = self.root / "builds" / name
        site.mkdir(parents=True, exist_ok=True)
        (site / "p2.index").write_text("version=1\n", encoding="utf-8")
        (site / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
        return site

    def clock(self, step: float = 1000) -> object:
        """A clock for the budget: every start of EDT takes `step` seconds, and nothing else takes any."""
        def now() -> float:
            journals = (self.root / "cache").glob("run-*/edt/journal.jsonl")
            return step * sum(line.count('"kind": "start"') for journal in journals for line in journal.read_text(encoding="utf-8").splitlines())
        return now

    def scan(self, head: dict, base: object = None, *options: str, limits: Limits = LIMITS, clock: object = None, probes: object = None) -> Run:
        """Runs scan.main() for the build `head`, against the build `base` when given."""
        self.runs += 1
        out, cache = self.root / f"result-{self.runs}.yaml", self.root / "cache"
        if probes is not None:
            (self.root / "probes.json").write_text(json.dumps({"probes": probes}), encoding="utf-8")
        argv = ["--edt", str(FAKE), "--head", str(self.site(f"head-{self.runs}", head)), "--probes", str(self.root / "probes.json"), "--out", str(out), "--cache", str(cache), *options]
        if base is not None:
            argv += ["--base", str(self.site(f"base-{self.runs}", base))]  # type: ignore[arg-type]
        for side in ("base", "head"):  # the copies of EDT of the scan before, with their journals
            shutil.rmtree(cache / f"run-{side}", ignore_errors=True)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = scan.main(argv, limits, place=self.place, **({} if clock is None else {"clock": clock}))
        return Run(code, out, cache, said.getvalue())

    def recorded(self, build: dict, revision: str = "b0") -> Path:
        """The observation of a build, kept by a scan of its own as a push to master keeps it."""
        kept = self.root / f"kept-{self.runs + 1}.json"
        run = self.scan(build, None, "--record", str(kept), "--head-name", revision)
        assert run.result == "recorded", run.lines
        return kept
