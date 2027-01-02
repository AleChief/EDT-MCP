#!/usr/bin/env python3
"""Release scan: what a build of the plugin changed compared with another one, in a real EDT.

  python scan.py --edt DIR --head ./pr-p2 --base ./master-p2            a build against another build
  python scan.py --edt DIR --head 2.34.1 --base 2.33.1                  a release against a release
  python scan.py --edt DIR --head ./master-p2 --head-name SHA --record master.json
                                                                        keep what a build answers, to compare with later
  python scan.py --edt DIR --head ./pr-p2 --saved-base master.json --base-name SHA --base ./master-p2
                                                                        compare with what was kept of that commit

A build is a version of a published release, a p2 folder or a zip.

Each build is observed in attempts: a new EDT on a new workspace, every probe of the catalogue asked once. An attempt
that fails is repeated once, and only a complete attempt is compared. What differs between the base and the new build
is reported only when a second observation of each shows the same: base, build, base, build. The kept observation of
the base stands for its first observation when it was made the same way; the base is observed again only to confirm.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import sys
import time
import traceback
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

if sys.version_info < (3, 9):
    sys.exit("Python 3.9 or newer is required.")

from scanner import catalogue, collect, compare, contract, disk, publish, record, release
from scanner.edt import NoLauncher, bundles_of
from scanner.limits import Limits

HERE = Path(__file__).resolve().parent
LISTS = publish.LISTS
CLASSES = publish.COVERAGE[1:]  # what a probe is counted in
EXIT = {"clean": 0, "recorded": 0, "problems": 1, "incomplete": 3}
PLENTY = 1.5  # an attempt is not begun with less of the budget left than this many of the longest attempt so far


class Stopped(Exception):
    """The scan cannot go on; the argument is the code the result names the reason by. Not a failure of a build."""


@contextlib.contextmanager
def stops() -> Iterator[None]:
    """Whatever goes wrong inside and is not a failure of a build stops the scan: Stopped with its code."""
    try:
        yield
    except Stopped:
        raise
    except release.Unavailable as unavailable:
        raise Stopped(str(unavailable)) from None
    except NoLauncher:
        raise Stopped("edt-not-given") from None
    except Exception as error:  # noqa: BLE001 - told by type and place: the text may quote an answer or a path
        raise Stopped(failure(error)) from None


@dataclass(frozen=True)
class Seen:
    """One observation of a side: what its complete attempt left. Without one, `observation` is None and `reason`
    says why: the word of the repeat that failed too, or the code of what stopped the scan. `failed` are the attempts
    that failed on the way: one when its repeat was complete, two when it was not."""

    observation: object = None
    failed: tuple = ()
    reason: str = ""


def differences(base: dict, head: dict, planned: list) -> tuple:
    """(rows by list, coverage) of two observations: the contract, every probe of the catalogue, $files and $log.
    A row of a probe has its `id` and `tool`; a pseudo-probe is its own tool."""
    rows: dict = {name: [] for name in LISTS}
    counted = dict.fromkeys(CLASSES, 0)
    _add(rows, contract.compare(base["tools"], head["tools"]))
    for probe in planned:
        # A side has no record of the probe: the server was not ready for it, or its answer could not be checked.
        without = [(code, side) for side, seen in (("base", base), ("head", head)) if (code := collect.unrecorded(seen, probe.id))]
        if without:
            rows["not_checked"].append({"code": without[0][0], "side": without[0][1], "tool": probe.tool, "id": probe.id})
            counted["not_compared"] += 1
            continue
        found = compare.probe(base["probes"][probe.id], head["probes"][probe.id])
        counted[found.coverage] += 1
        _add(rows, found, probe.id, probe.tool)
    _add(rows, compare.files(base["files"], head["files"]), "$files", "$files")
    _add(rows, compare.log(base["log"], head["log"]), "$log", "$log")
    return rows, {"probes": len(planned), **counted}


def _add(rows: dict, found: compare.Difference, place: str = "", tool: str = "") -> None:
    for name in ("broken", "lost_fields", "contract_changes", "not_assessed"):
        rows[name] += [{**row, **({"id": place, "tool": tool} if place else {})} for row in getattr(found, name)]


def candidates(rows: dict) -> list:
    """The places whose difference is to be confirmed: every probe and pseudo-probe with a row that says the new
    build broke or lost something. A row of the contract and a row under not_assessed are never confirmed."""
    return sorted({row["id"] for name in ("broken", "lost_fields") for row in rows[name]})


def mark(seen: dict, place: str, signature: str = "") -> object:
    """What two observations are the same by in one place: the digest of what is compared there. None for a probe
    the observation has no record of. Every error of $log is a place of its own: it was logged or it was not."""
    if signature:
        return signature in seen["log"]["signatures"]
    if place in ("$files", "$log"):
        return seen[place[1:]]["fc"]
    return seen["probes"][place]["fc"] if place in seen["probes"] else None


def outcome(seen: dict, place: str) -> object:
    """How the call of a place ended in an observation, `started` for $start. None where it has nothing to set a
    failure against: the probe was not offered, or the observation has no record of it."""
    if place == "$start":
        return "started"
    made = seen["probes"].get(place)
    return None if made is None or made["outcome"] == record.NOT_OFFERED else made["outcome"]


def unconfirmed(place: str, base: dict, head: dict, again: Seen, repeat: object, signature: str = "") -> object:
    """For a place whose difference between `base` and `head` is to be confirmed by a second observation of each: the
    row that says why it is not, by the first line that fits, or None when it is.

        the base or the build has no second observation    not-confirmed, with the side and the reason
        the base differs from itself                        unstable-on-base
        the build differs from itself                       not-repeated

    The same place in two observations means the same digest there, so a confirmed difference is the very same one.
    With a `signature` the place is that one error of $log: the build logged it both times and the base never.
    `repeat` is None when the build was not observed again because the base alone settled every place (`settled`)."""
    for side, seen in (("base", again), ("head", repeat)):
        if seen is None:
            continue
        if seen.observation is None:  # type: ignore[attr-defined]
            return {"code": "not-confirmed", "side": side, "reason": seen.reason}  # type: ignore[attr-defined]
        if mark(seen.observation, place, signature) is None:  # type: ignore[attr-defined]
            return {"code": "not-confirmed", "side": side, "reason": collect.unrecorded(seen.observation, place)}  # type: ignore[attr-defined]
    if mark(base, place, signature) != mark(again.observation, place, signature):
        return {"code": "unstable-on-base"}
    return {"code": "not-repeated"} if repeat is None or mark(head, place, signature) != mark(repeat.observation, place, signature) else None  # type: ignore[attr-defined]


def units(rows: dict) -> list:
    """What is confirmed one by one: (place, signature) of every row that says the new build broke or lost something.
    The signature is empty but for an error the build logged, which is a place of its own."""
    return sorted({(row["id"], row.get("signature", "")) for name in ("broken", "lost_fields") for row in rows[name]})


def settled(rows: dict, base: dict, again: Seen) -> bool:
    """Whether the second observation of the base alone says of every place to confirm that it is not confirmed: the
    base has none, has no record there, or differs from itself. The build is not observed again then: whatever it
    would show changes no row, and an attempt is not spent on it."""
    return all(unconfirmed(place, base, base, again, None, signature) != {"code": "not-repeated"} for place, signature in units(rows))


def unconfirmed_failure(place: str, base: dict, again: Seen) -> object:
    """The same for a place on which the build failed twice in the same way: its two failures are the same by what
    they are, and the base is the same as itself when its call there ended the same way. A second observation of the
    base without a record of that probe says nothing of how its call ends."""
    if again.observation is None:
        return {"code": "not-confirmed", "side": "base", "reason": again.reason}
    if collect.unrecorded(again.observation, place):
        return {"code": "not-confirmed", "side": "base", "reason": collect.unrecorded(again.observation, place)}
    return {"code": "unstable-on-base"} if outcome(base, place) != outcome(again.observation, place) else None


def confirmed(rows: dict, base: dict, head: dict, again: Seen, repeat: object) -> dict:
    """The rows of a comparison once its candidates were observed again: a candidate that is not confirmed has one row
    under not_checked in place of its rows under broken and lost_fields. No other row is touched.

    An error the build logged is a candidate of its own, by its signature: one that came once does not take away
    another that came both times."""
    found = [row for name in ("broken", "lost_fields") for row in rows[name]]
    todo, rows = units(rows), {name: list(found) for name, found in rows.items()}
    for place, signature in todo:
        row = unconfirmed(place, base, head, again, repeat, signature)
        if row is not None:
            tool = next(one["tool"] for one in found if one["id"] == place)
            rows["not_checked"].append({**row, "tool": tool, **({"signature": signature} if signature else {}), "id": place})
            for name in ("broken", "lost_fields"):
                rows[name] = [one for one in rows[name] if (one["id"], one.get("signature", "")) != (place, signature)]
    return rows


def repeated(base: dict, failed: tuple) -> object:
    """For a build without a complete attempt: how the call of the base ended in the place where the build failed
    twice, when it failed there twice with the same word and the base has something to set that against. Else None:
    two failures that are not the same are no difference to confirm."""
    if len(failed) != 2 or (failed[0].word, failed[0].id) != (failed[1].word, failed[1].id):
        return None
    return outcome(base, failed[0].id)


def failing(base: dict, failed: tuple, again: Seen) -> tuple:
    """(the list, the row) for a build that fails twice in one place where the base answered, once the base was
    observed again: the build broke that call, or why that is not confirmed."""
    place = failed[0]
    row = unconfirmed_failure(place.id, base, again)
    if row is not None:
        return "not_checked", {**row, "tool": place.tool, "id": place.id}
    return "broken", {"id": place.id, "tool": place.tool, "code": "outcome-changed", "expected": outcome(base, place.id), "actual": place.word}


def verdict(rows: dict, recorded: bool = False) -> str:
    """The result of a run by its rows. Nothing under not_assessed changes it."""
    if any(rows[name] for name in ("broken", "lost_fields", "contract_changes")):
        return "problems"
    if rows["not_checked"]:
        return "incomplete"
    return "recorded" if recorded else "clean"


@dataclass
class Side:
    name: str
    build: object  # X.Y.Z, a p2 folder or a zip; None when the run was given no such build
    home: object = None  # the copy of EDT with the build, once it is installed
    bundles: str = ""  # what that copy is made of beside the build
    warm: bool = False


class Scan:
    def __init__(self, args: argparse.Namespace, limits: Limits, clock: object, place: collect.Place = collect.Place()):
        self.args, self.limits, self.clock, self.place = args, limits, clock, place
        self.end = clock() + limits.budget  # type: ignore[operator]
        self.java = args.java.resolve() if args.java else None
        self.cache = args.cache.resolve()
        self.sides = {"base": Side("base", args.base), "head": Side("head", args.head)}
        self.planned: list = []
        self.contracts: list = []  # the tools of the builds that were observed: their names may be written
        self.wanted: dict = {}
        self.rows: dict = {name: [] for name in LISTS}
        self.coverage: object = None
        self.attempts, self.longest, self.baseline = 0, 0.0, ""

    def write(self, result: str) -> None:
        """The result, put in the place of the one before it at once. A build that is kept is both sides of its scan;
        `built` is told only when the run names the commit the build was made of."""
        base, built = (self.args.head_name, self.args.head_name) if self.args.record else (self.args.base_name, self.args.built)
        told = {"base": base, "head": self.args.head_name, "result": result, **({"built": built} if built else {}), "run": self.args.run,
                **({"baseline": self.baseline} if self.baseline else {}), "attempts": self.attempts}
        document = {"scan": told, **{name: self.rows[name] for name in LISTS}, "coverage": self.coverage or publish.uncompared(len(self.planned))}
        publish.write(self.args.out, publish.text(document, publish.known(self.planned, *self.contracts)))

    def left(self) -> float:
        """What is left of the budget; Stopped when it is not enough for one more attempt."""
        left = self.end - self.clock()  # type: ignore[operator]
        if left <= 0 or left < PLENTY * self.longest:
            raise Stopped("time-budget")
        return left

    def copy(self, side: Side) -> Side:
        """The side with its copy of EDT, the build installed in it; made once. What EDT is made of is read in the
        copy: installing a build, the p2 director may swap bundles of EDT itself, and not the same ones for each."""
        if side.home is None:
            site, _ = release.plugin(side.build, self.cache)  # type: ignore[arg-type]
            side.home = release.with_plugin(self.edt, site, self.cache / f"run-{side.name}", self.java, time.monotonic() + self.left(), self.limits)
            side.bundles = bundles_of(side.home)  # type: ignore[arg-type]
        return side

    def made(self) -> dict:
        """What makes an observation of this scan beside the build: `wanted`, with EDT as it is made in the copy the
        build under test runs in."""
        with stops():
            return {**self.wanted, "bundles": self.copy(self.sides["head"]).bundles}

    def attempt(self, side: Side, anchor: object) -> collect.Attempt:
        """One attempt of a side. Each of its steps is told what is left of the budget when it begins, and none is
        begun with too little: the installation of the plugin, the start that warms EDT up, the attempt itself."""
        self.copy(side)
        left = self.left()
        self.attempts += 1
        began = self.clock()  # type: ignore[operator]
        seen = None if side.warm else collect.warm_up(side.home, self.java, self.planned, self.limits, left, self.place)
        if seen is None:
            if not side.warm:
                side.warm, left = True, self.left()
            evidence = self.args.evidence / f"{self.attempts}-{side.name}" if self.args.evidence else None
            seen = collect.attempt(side.home, self.java, self.args.probes, self.planned, self.limits, left, anchor, evidence, self.place)  # type: ignore[arg-type]
        took = self.clock() - began  # type: ignore[operator]
        self.longest = max(self.longest, took)
        print(f"Attempt {self.attempts}, {side.name}: {seen.status}{' ' + seen.word if seen.word else ''}, {took:.0f} s", flush=True)
        return seen

    def observe(self, name: str, anchor: object = None) -> Seen:
        """One observation of a side: an attempt, and one more when it failed. Whatever is not a failure of the build
        stops the scan: Stopped with its code."""
        failed: list = []
        with stops():
            while len(failed) < 2:
                seen = self.attempt(self.sides[name], anchor)
                if seen.status == "stopped":
                    raise Stopped(seen.word)
                if seen.status == "complete":
                    return Seen(seen.observation, tuple(failed))
                failed.append(seen)
        return Seen(None, tuple(failed), failed[-1].word)

    def retried(self, name: str, seen: Seen) -> None:
        """A failure that was followed by a complete repeat is named, and changes nothing."""
        if seen.observation is not None:
            self.rows["not_assessed"] += [{"code": "retried", "side": name, "reason": once.word, "tool": once.tool, "id": once.id} for once in seen.failed]

    def unreached(self, name: str, seen: Seen) -> None:
        last = seen.failed[-1]
        self.rows["not_checked"].append({"code": "not-reached", "side": name, "reason": last.word, "tool": last.tool, "count": last.unanswered, "id": last.id})

    def run(self) -> str:
        self.planned = catalogue.load(self.args.probes)
        self.rows["not_checked"] = [{"code": "not-finished"}]
        self.write("incomplete")  # stays when the machine or the job goes away
        self.rows["not_checked"] = []
        try:
            self.edt = self.args.edt.resolve() if self.args.edt else release.base(self.args.edt_version, self.java, self.cache, time.monotonic() + self.left(), self.limits)
            self.wanted = collect.identity(self.edt, self.java, self.args.probes, self.place)
            recorded = self.record() if self.args.record else self.compare()
        except release.Unavailable as unavailable:
            self.rows["not_checked"].append({"code": str(unavailable)})
            recorded = False
        except Stopped as stopped:
            self.rows["not_checked"].append({"code": str(stopped)})
            recorded = False
        if len({side.bundles for side in self.sides.values() if side.home is not None}) > 1:
            self.rows["not_checked"].append({"code": "bundles-mismatch"})  # the two builds ran in EDTs made of different bundles
        result = verdict(self.rows, recorded)
        self.write(result)
        return result

    def record(self) -> bool:
        """Keeps the observation of a build for later scans; only a complete attempt is kept."""
        seen = self.observe("head")
        self.retried("head", seen)
        if seen.observation is None:
            self.unreached("head", seen)
            return False
        kept = json.dumps(collect.kept(seen.observation, self.made(), self.args.head_name), separators=(",", ":"), sort_keys=True)
        self.args.record.parent.mkdir(parents=True, exist_ok=True)
        disk.replace(self.args.record, kept.encode("utf-8"))  # whole or not at all: a scan that is cut short keeps nothing
        return True

    def base(self) -> object:
        """The first observation of the base: the kept one when it can stand for a scan made now, else a scan of the
        base build. None when the base has no complete observation: nothing is compared then."""
        if self.args.saved_base:
            try:
                saved = json.loads(self.args.saved_base.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError):
                saved = None
            why = collect.refused(saved, self.made(), self.args.base_name, self.planned)
            if not why:
                self.baseline = "kept"
                return saved
            print("The kept observation of the base is not used: " + ", ".join(why), flush=True)
        if not self.args.base:
            raise Stopped("baseline-missing")
        self.baseline = "rescanned"
        seen = self.observe("base")
        self.retried("base", seen)
        if seen.observation is None:
            self.unreached("base", seen)
        return seen.observation

    def compare(self) -> bool:
        base = self.base()
        if base is None:
            return False
        self.contracts.append(base["tools"])  # type: ignore[index]
        head = self.observe("head", base["tools"])  # type: ignore[index]
        self.retried("head", head)
        if head.observation is None:
            self.unreached("head", head)
            if repeated(base, head.failed) is not None:  # type: ignore[arg-type]
                name, row = failing(base, head.failed, self.again())  # type: ignore[arg-type]
                self.rows[name].append(row)
            return False
        self.contracts.append(head.observation["tools"])  # type: ignore[index]
        rows, self.coverage = differences(base, head.observation, self.planned)  # type: ignore[arg-type]
        if candidates(rows):
            again = self.again()
            repeat = None if settled(rows, base, again) else self.again("head", base["tools"])  # type: ignore[arg-type, index]
            rows = confirmed(rows, base, head.observation, again, repeat)  # type: ignore[arg-type]
        for name in LISTS:
            self.rows[name] += rows[name]
        return False

    def again(self, name: str = "base", anchor: object = None) -> Seen:
        """A second observation of a side, to confirm with. What stops the scan on the way is named by its row, and
        the side stays without the observation."""
        if self.sides[name].build is None:
            return Seen(reason="baseline-missing")
        try:
            seen = self.observe(name, anchor)
        except Stopped as stopped:
            self.rows["not_checked"].append({"code": str(stopped)})
            return Seen(reason=str(stopped))
        self.retried(name, seen)
        return seen


def failure(error: BaseException) -> str:
    """Says where the scanner failed, by type and place, and gives the code of that."""
    frame = traceback.extract_tb(error.__traceback__)[-1]
    print(f"The scanner failed: {type(error).__name__} at {Path(frame.filename).name}:{frame.lineno}", flush=True)
    return "scanner-failed"


def parsed(argv: list | None) -> argparse.Namespace:
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edt", type=Path, help="folder of the installed 1C:EDT that contains 1cedt; optional on Linux x86_64")
    ap.add_argument("--edt-version", default="2026.2", metavar="2026.2", help="which EDT to download if --edt is not given")
    ap.add_argument("--java", type=Path, help="JDK 25 folder; needed only if EDT is built on top of plain Eclipse")
    ap.add_argument("--head", required=True, metavar="BUILD", help="the build under test: X.Y.Z, a p2 folder or a zip")
    ap.add_argument("--base", metavar="BUILD", help="the build to compare with")
    ap.add_argument("--saved-base", type=Path, metavar="FILE", help="an observation written by --record; --base is scanned when it cannot be used, and to confirm a difference")
    ap.add_argument("--record", type=Path, metavar="FILE", help="compare nothing, keep the observation of --head in this file")
    ap.add_argument("--head-name", default="", help="the commit or the version of the build under test")
    ap.add_argument("--base-name", default="", help="the commit or the version of the build to compare with; a kept observation must be of it")
    ap.add_argument("--built", default="", help="the commit the build under test was made of, when it is not --head-name")
    ap.add_argument("--run", default="", help="an identifier the result repeats, so that a result of another run is not taken for this one")
    ap.add_argument("--probes", type=Path, default=catalogue.FILE, metavar="FILE", help="the catalogue of probes")
    ap.add_argument("--out", type=Path, default=HERE / "results" / "result.yaml", help="the result")
    ap.add_argument("--evidence", type=Path, metavar="DIR", help="keep what each attempt wrote here, for this machine only: it is not filtered")
    ap.add_argument("--cache", type=Path, default=HERE / "cache", help="folder for downloads and copies of EDT")
    ap.add_argument("--budget", type=float, metavar="SECONDS", help="time for all attempts")
    args = ap.parse_args(argv)
    if not (args.record or args.base or args.saved_base):
        ap.error("nothing to compare with: give --base or --saved-base, or --record to keep the observation")
    if args.record and not collect.named(args.head_name):
        ap.error("--record keeps the observation of a commit: name the commit with --head-name")
    if args.saved_base and not collect.named(args.base_name):
        ap.error("--saved-base is the observation of a commit: name the commit to compare with by --base-name")
    for option in ("head_name", "base_name", "built", "run"):  # they are written into the result as they are given
        if getattr(args, option) and not publish.revision(getattr(args, option)):
            ap.error(f"--{option.replace('_', '-')} names a commit, a version or a run: letters, digits and _ . + - only")
    return args


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # argparse ends with 2, which no result of a scan uses
        self.print_usage(sys.stderr)
        self.exit(4, f"{self.prog}: error: {message}\n")


def main(argv: list | None = None, limits: Limits = Limits(), *, clock: object = time.monotonic, place: collect.Place = collect.Place()) -> int:
    """Runs a scan and returns its exit code: 0 clean or recorded, 1 problems, 3 incomplete, 4 the scanner failed.

    `limits` are the waits of the run; `clock` tells the time the budget is counted in; `place` is the folder and the
    port of its attempts, which only a test gives."""
    args = parsed(argv)
    if args.budget is not None:
        limits = dataclasses.replace(limits, budget=args.budget)
    scan = Scan(args, limits, clock, place)
    try:
        result = scan.run()
    except Exception as error:  # noqa: BLE001 - see failure()
        scan.rows = {**{name: [] for name in LISTS}, "not_checked": [{"code": failure(error)}]}
        scan.coverage = None
        scan.write("incomplete")
        return 4
    print(f"Result: {result}", flush=True)
    return 4 if any(row["code"] == "scanner-failed" for row in scan.rows["not_checked"]) else EXIT[result]


if __name__ == "__main__":
    import signal

    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # otherwise EDT keeps running
    sys.exit(main())
