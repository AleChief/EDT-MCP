#!/usr/bin/env python3
"""Pilot of the release scan, step 1: one build against itself, attempt after attempt, and nothing is compared.

  python pilot.py --java DIR --only-edt                                   install the EDT base into the cache and stop
  python pilot.py --java DIR --build ./plugin-p2 --attempts 10 --out DIR  ten attempts in a row, a record of each

An attempt is a new EDT on a new copy of the fixture, always in the same folder and on the same port, with the tool
profile of the golden contract; every probe is asked once. A record holds how the attempt ended, how long its steps
took and, per probe, how the call ended and digests of the answer. A probe whose answer says the workspace was not
ready is asked once more: "reasked" names it, and the second answer is the one kept; "unready" names the probes whose
second answer says so too, and each of them is not_checked: server-not-ready. pilot_report.py reads the records of
all jobs.
With --keep-texts (or PILOT_KEEP_TEXTS=1) a record also holds the answers themselves, for pilot_report.py --diff.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from scanner import collect, fixture, release
from scanner.edt import START, Edt, NoLauncher, NoServer

HERE = Path(__file__).resolve().parent
BOX = Path(tempfile.gettempdir()).resolve() / "release-scan-box"  # the folder of every attempt
PORT = 18765
PROFILE = "eclipse.preferences.version=1\nmcpDisabledTools=git,ask_workmate\nmcpToolPrefsMigration=15\n"
FREE = 60  # seconds for the folder and the port of the attempt before to become free
BUDGET = 85 * 60
# The step an attempt ended on before its first probe, as the result of a scan would name it.
STARTS = {"tools": "tools-list-failed", "own": "server-not-started", "load": "fixture-not-loaded", "settle": "fixture-not-settled"}
# Not failures of the build: the pilot itself cannot go on, and such an attempt is not repeated.
STOPS = ("not-our-server", "call-not-read-only", "workspace-busy", "scanner-failed", "time-budget", "build-not-found")
LIMITS = {"start": START, "ready": 420, "settle": 240, "probe": collect.CALL, "stall": collect.STALL, "free": FREE}  # ready, settle: observe.py


def listening() -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def free(limit: float = FREE) -> bool:
    """Waits until nothing listens on the port and the folder of the attempt before is gone. A link is not removed."""
    end = time.monotonic() + limit
    while True:
        busy = listening()  # while something answers there, the folder may be in use
        if not busy and BOX.is_dir() and not BOX.is_symlink():
            shutil.rmtree(BOX, ignore_errors=True)
        if not busy and not os.path.lexists(BOX):
            return True
        if time.monotonic() > end:
            return False
        time.sleep(1)


def warm_up(home: Path, java: Path | None, end: float) -> None:
    """collect.initialize in the folder of the attempts: a freshly installed EDT resolves its bundles before the first one."""
    if not free():
        return
    os.mkdir(BOX, 0o700)
    edt = None
    try:
        edt = Edt(home, BOX, java, only_initialize=True, port=PORT, profile=PROFILE)
        edt.proc.wait(max(0, min(START, end - time.monotonic())))
    except (NoLauncher, subprocess.TimeoutExpired):
        pass  # the attempt that follows meets the same and tells it
    finally:
        if edt:
            edt.stop()
        shutil.rmtree(BOX, ignore_errors=True)


def ended(status: str, kind: str, at: str = "$start", tool: str = "$start", **more: object) -> dict:
    return {"status": status, "failure": {"kind": kind, "at": at, "tool": tool, **more}, "seconds": {}, "probes": {}}


def attempt(home: Path, java: Path | None, end: float, reverse: bool, planned: list[dict], keep: bool = False) -> dict:
    """One attempt as a record: "status" is complete, failed (the build or EDT) or stopped (the pilot cannot go on)."""
    began = time.monotonic()
    if not free():
        return ended("stopped", "workspace-busy")
    os.mkdir(BOX, 0o700)
    waited = time.monotonic()
    edt = None
    try:
        try:
            edt = Edt(home, BOX, java, port=PORT, profile=PROFILE)
            edt.wait(min(START, end - time.monotonic()))
        except NoLauncher:
            return ended("stopped", "build-not-found")
        except NoServer:
            seen = ended("stopped", "time-budget") if time.monotonic() > end else ended("failed", "server-not-started", unanswered=len(planned))
            if edt and edt.log.is_file():  # the console of an EDT that did not start: it answered nothing yet
                print("".join(edt.log.read_text(encoding="utf-8", errors="replace").splitlines(True)[-40:]), flush=True)
        else:
            up = time.monotonic()
            fixture.write(edt.files)
            seen = collect.observed(edt, end, None, "pilot_observe.py", ("--reverse",) * reverse + ("--keep-texts",) * keep, lambda lines, why, alive: record(lines, why, alive(), planned))
            seen["seconds"]["start"] = round(up - waited, 3)
    finally:
        if edt:
            edt.stop()
        shutil.rmtree(BOX, ignore_errors=True)
    seen["seconds"].update(free=round(waited - began, 3), attempt=round(time.monotonic() - began, 3))
    return seen


def record(lines: Path, why: str, alive: bool, planned: list[dict]) -> dict:
    """The worker's lines as one record. An attempt is whole only with its last line and at least one answered probe."""
    seen: dict = {"status": "complete", "seconds": {}, "probes": {}}
    phase, asked, stop, where, whole = "tools", {}, "", "", False
    for line in lines.read_text(encoding="utf-8").splitlines():
        try:
            fact = json.loads(line)
        except ValueError:
            break  # the worker was stopped in the middle of a line
        kind = fact.pop("kind")
        if kind == "phase":
            phase = fact["name"]
        elif kind == "took":
            seen["seconds"][fact["name"]] = fact["seconds"]
        elif kind == "waits":
            seen["seconds"]["ready"] = max(fact["ready"], default=0)
        elif kind == "call":
            asked = fact
        elif kind == "probe":
            seen["probes"][fact.pop("id")] = fact
        elif kind in ("tools", "files", "log", "settled"):
            seen[kind] = fact
        elif kind in ("unready", "reasked"):
            seen[kind] = fact["probes"]
        elif kind == "stop":
            stop, where = fact["code"], fact.get("where", "")
        whole = kind == "end"
    answered = sum(p["outcome"] not in ("no-answer", "no-connection") for p in seen["probes"].values())
    finished = whole and not why
    if finished and any(p["outcome"] == "ok" for p in seen["probes"].values()):
        return seen
    code = why or stop or ("nothing-answered" if whole else "scanner-failed")
    if code in STOPS:
        failure = ended("stopped", code, **({"where": where} if where else {}))
    elif finished or phase in STARTS:  # an attempt that got no answer at all did not load its fixture either
        failure = ended("failed", "fixture-not-loaded" if finished else STARTS[phase], unanswered=len(planned))
    else:
        # After the last probe the place is the probe asked last.
        failure = ended("failed", "no-answer" if code == "no-answer" else "no-connection", asked.get("id", ""), asked.get("tool", ""), unanswered=len(planned) - answered)
    failure["failure"].update(phase=phase, code=code, alive=alive)
    return {**seen, "status": failure["status"], "failure": failure["failure"]}


def compact(seen: dict, reference: dict) -> None:
    """Keeps the leaves of the first complete attempt of the job and, after it, of the answers that differ from it."""
    whole = seen["status"] == "complete"
    for name, probe in seen["probes"].items():
        if not whole or name in reference and reference[name] == probe.get("data"):
            probe.pop("leaves", None)
    if whole and not reference:
        reference.update({name: probe.get("data") for name, probe in seen["probes"].items()})


def tell(out: Path, **fact: object) -> None:
    with open(out, "a", encoding="utf-8", newline="\n") as lines:
        lines.write(json.dumps(fact, ensure_ascii=True, separators=(",", ":")) + "\n")


def parsed(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edt", type=Path, help="folder of the installed 1C:EDT that contains 1cedt; optional on Linux x86_64")
    ap.add_argument("--edt-version", default="2026.2", metavar="2026.2", help="which EDT to download if --edt is not given")
    ap.add_argument("--java", type=Path, help="JDK 25 folder; needed only if EDT is built on top of plain Eclipse")
    ap.add_argument("--only-edt", action="store_true", help="install the EDT base into the cache and stop")
    ap.add_argument("--build", metavar="BUILD", help="the build to observe: X.Y.Z, a p2 folder or a zip")
    ap.add_argument("--attempts", type=int, default=10, help="attempts in a row; one more is made when the last of them fails")
    ap.add_argument("--reverse", action="store_true", help="ask the probes from the last to the first")
    ap.add_argument("--keep-texts", action="store_true", default=os.environ.get("PILOT_KEEP_TEXTS", "").lower() in ("1", "true"),
                    help="keep the text and the structure of every answer in the records, not only their digests; PILOT_KEEP_TEXTS=1 does the same")
    ap.add_argument("--job", default="1", help="how the records name this job")
    ap.add_argument("--run", default="", help="an identifier the records repeat")
    ap.add_argument("--out", type=Path, default=HERE / "results" / "pilot", help="folder for the records")
    ap.add_argument("--cache", type=Path, default=HERE / "cache", help="folder for downloads and copies of EDT")
    ap.add_argument("--budget", type=int, default=BUDGET, metavar="SECONDS", help="time for the setup and all attempts")
    args = ap.parse_args(argv)
    if not (args.only_edt or args.build):
        ap.error("give --build, or --only-edt")
    return args


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # otherwise EDT keeps running
    args = parsed(argv)
    end = time.monotonic() + args.budget
    java, cache = args.java.resolve() if args.java else None, args.cache.resolve()
    try:
        edt = args.edt.resolve() if args.edt else release.base(args.edt_version, java, cache, end)
    except release.Unavailable as e:
        print(f"No EDT: {e}", flush=True)
        return 1
    if args.only_edt:
        return 0
    planned = json.loads((HERE / "probes.json").read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"pilot-{args.job}.jsonl"
    order = "reverse" if args.reverse else "forward"
    tell(out, kind="job", job=args.job, run=args.run, order=order, attempts=args.attempts, probes=len(planned), budget=args.budget, limits=LIMITS, texts=args.keep_texts,
         box=str(BOX), port=PORT, identity=collect.identity(edt, java))
    began = time.monotonic()
    try:
        site, build = release.plugin(args.build, cache)
        home = release.with_plugin(edt, site, cache / "run-pilot", java, end)
    except release.Unavailable as e:
        tell(out, kind="stop", code=str(e), made=0)
        print(f"The build is not installed: {e}", flush=True)
        return 1
    warm_up(home, java, end)
    tell(out, kind="installed", seconds=round(time.monotonic() - began, 3), build=build[:16])
    print(f"Installed and warmed up in {time.monotonic() - began:.0f} s", flush=True)
    made, longest, failed, reference = 0, 0.0, False, {}
    while made < args.attempts or failed and made == args.attempts:  # a failed attempt is followed by one more, the last too
        if end - time.monotonic() < 1.5 * longest:
            tell(out, kind="stop", code="time-budget", made=made)
            print(f"No time for attempt {made + 1}", flush=True)
            return 1
        made += 1
        seen = attempt(home, java, end, args.reverse, planned, args.keep_texts)
        longest = max(longest, seen["seconds"].get("attempt", 0))
        compact(seen, reference)
        tell(out, kind="attempt", job=args.job, n=made, order=order, **seen)
        how = seen["status"] if seen["status"] == "complete" else f"{seen['status']}, {seen['failure']['kind']} at {seen['failure']['at']} {seen['failure'].get('where', '')}".rstrip()
        print(f"Attempt {made}: {how}, {len(seen['probes'])} probes, {seen['seconds'].get('attempt', 0):.0f} s", flush=True)
        if seen["status"] == "stopped":
            tell(out, kind="stop", code=seen["failure"]["kind"], made=made)
            return 1
        failed = seen["status"] == "failed"
    return 0


if __name__ == "__main__":
    sys.exit(main())
