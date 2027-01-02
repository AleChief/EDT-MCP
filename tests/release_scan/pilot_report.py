#!/usr/bin/env python3
"""Reads the records of the pilot (pilot.py) and tells whether the seven criteria of its first step hold.

  python pilot_report.py DIR [--attempts 60] [--probes FILE] [--diff PROBE[,PROBE...] | --diff-all]

DIR holds the extracted artifacts of the jobs, in any layout: every pilot-*.jsonl below it is one job. Nothing is
downloaded and nothing is started. Only complete attempts are compared; a failed one counts for criterion 1 alone.
The exit code is 0 when every criterion passes, else 1.

Below the criteria the report says, and no criterion counts it: in how many attempts an answer said the workspace
was not ready, and, for every probe that differs, whether its set digests are the same, which means that only the
order of its lines or items differs. Records made before the pilot wrote these down are read as they are.

Two fields of the catalogue (--probes, probes.json beside this file) excuse a difference, each with a reason: under
"unordered_text" a probe is compared by its set digests, under "unread": {"ignored": ...} its text is not compared.
An answer the pilot marked not_checked, because the server said twice that it was not ready, is compared with nothing.

Records made with pilot.py --keep-texts hold the answers themselves. The report then says, for every probe whose
text or structure differs, what kind of difference it is, and --diff shows the two most frequent values of a probe
against each other.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

LIMITS = {"start": 420, "ready": 420, "probe": 180}  # seconds; the worst measured time may take half of its limit
BUDGET, SHARE = 4200, 0.6  # seconds of one scan; the part of them 2I + 4A may take
FAILED = 3  # attempts that may fail, of all that were asked for
GONE = 0.10  # the part of the catalogue that may end in more than one way
COMPARABLE = 0.90  # the part of the probes with structure a comparison must be able to read
KEPT = ("repeats", "text", "values", "order")  # the states a probe may stay in the catalogue with
WHAT = {
    "repeats": "the same in every attempt",
    "text": "only the text differs: unread.ignored",
    "values": "values differ at the same places: volatile",
    "order": "the same values at other places: unordered",
    "shape": "the places themselves differ: a parent is volatile, or the probe leaves",
    "type": "a value changes its type: the probe leaves",
    "unstable": "the structure is there in some attempts only: the probe leaves",
    "unread": "the leaves of an attempt are missing from the records",
}
NEXT = {
    1: "fix the start or the readiness and repeat the step",
    2: "no-go: the readiness of the fixture comes first",
    3: "these probes leave the catalogue; runs in both orders are needed to tell",
    4: "no-go: what the first delivery compares is reviewed with the owner",
    5: "each of them needs effects.ignored with a reason",
    6: "a pull request gets the short catalogue, the whole one runs by hand",
    7: "raise the limit and count criterion 6 again, or the probe leaves",
}
# A date with or without a time, a time of day, an ISO 8601 duration, a number with a unit of time.
STAMP = re.compile(r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?|\b\d{1,2}:\d\d:\d\d(?:[.,]\d+)?"
                   r"|\bP(?=\d|T\d)(?:\d+[YMWD])*(?:T(?:\d+(?:\.\d+)?[HMS])+)?|\b\d+(?:[.,]\d+)?\s?(?:ns|us|ms|s|sec|seconds?|min|minutes?)\b")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
PARTS = {"text": "rest", "structure": "data"}  # a kept value and the digest of the whole it was cut from
WIDE, SHOWN = 200, 60  # characters of a line before it is split or cut; lines of one diff
NAMES = {1: "attempts", 2: "outcome", 3: "order", 4: "fingerprints", 5: "effects", 6: "time", 7: "margins"}
HERE = Path(__file__).resolve().parent
EXCUSES = ("unordered_text", "unread.ignored")  # the fields of the catalogue that excuse a difference; each is its reason


def load(folder: Path) -> list[dict]:
    """A dict per job: {"name", "job": its first line, "installed": seconds or None, "attempts", "stops"}."""
    jobs = []
    for path in sorted(folder.rglob("pilot-*.jsonl")):
        job: dict = {"name": path.relative_to(folder).as_posix(), "job": {}, "installed": None, "attempts": [], "stops": []}
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                fact = json.loads(line)
            except ValueError:
                continue  # the job was stopped in the middle of a line
            kind = fact.get("kind") if isinstance(fact, dict) else None
            if kind == "job":
                job["job"] = fact
            elif kind == "installed":
                job["installed"] = fact["seconds"]
            elif kind == "attempt":
                job["attempts"].append(fact)
            elif kind == "stop":
                job["stops"].append(fact)
        job["attempts"].sort(key=lambda a: a["n"])
        jobs.append(job)
    return jobs


def excused(path: Path) -> dict[str, dict[str, str]]:
    """{id: {field of EXCUSES: its reason}} of the probes of the catalogue that carry one. A field without a reason,
    or an "unread" that is anything but {"ignored": reason}, is refused."""
    found: dict[str, dict[str, str]] = {}
    for probe in json.loads(path.read_text(encoding="utf-8")):
        given = {"unordered_text": probe["unordered_text"]} if "unordered_text" in probe else {}
        if "unread" in probe:
            unread = probe["unread"]
            given["unread.ignored"] = unread["ignored"] if isinstance(unread, dict) and set(unread) == {"ignored"} else None
        for field, reason in given.items():
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"{probe['id']}: {field} must be a reason in words")
        if given:
            found[probe["id"]] = given
    return found


def excuse(jobs: list[dict], given: dict[str, dict[str, str]]) -> str:
    """Takes out of the answers what the catalogue excuses, and says how much that was. Under "unordered_text" the
    remainder and the structure of an answer become their set digests; one recorded without them stays as it is.
    Under "unread.ignored" the remainder is the same in every answer."""
    was: dict[str, set] = {}
    for job in jobs:
        for a in job["attempts"]:
            for name, probe in a["probes"].items():
                fields = given.get(name, {})
                if fields and a["status"] == "complete" and not probe.get("not_checked"):
                    was.setdefault(name, set()).add((probe.get("data"), probe.get("rest")))
                if "unordered_text" in fields:
                    probe.update({part: probe[part + "_set"] for part in ("rest", "data") if probe.get(part + "_set") is not None})
                if "unread.ignored" in fields and probe.get("rest") is not None:
                    probe["rest"] = "ignored"
    return "Excused by the catalogue, each with a reason: " + "; ".join(
        f"{field} {sum(field in given[name] for name in was)} probes, {sum(field in given[name] and len(values) > 1 for name, values in was.items())} of them would differ without it"
        for field in EXCUSES)


def fill_leaves(jobs: list[dict]) -> None:
    """A record holds the leaves of an answer only when it differs from the first complete attempt of its job."""
    for job in jobs:
        whole = [a for a in job["attempts"] if a["status"] == "complete"]
        for a in whole[1:]:
            for name, probe in a["probes"].items():
                first = whole[0]["probes"].get(name, {})
                if "leaves" not in probe and "leaves" in first and first.get("data") == probe.get("data"):
                    probe["leaves"] = first["leaves"]


def wild(pointer: str) -> str:
    return re.sub(r"/\d+(?=/|$)", "/*", pointer)


def state(answers: list[dict]) -> tuple[str, list[str]]:
    """(a key of WHAT, the places that differ) for the answers one probe got in the complete attempts."""
    data, rest = {p.get("data") for p in answers}, {p.get("rest") for p in answers}
    if len(data) == 1:
        return ("repeats" if len(rest) == 1 else "text"), []
    if None in data:
        return "unstable", []
    if not all("leaves" in p for p in answers):
        return "unread", []
    known = [p["leaves"] for p in answers]
    if any(set(leaves) != set(known[0]) for leaves in known):
        return "shape", sorted({wild(p) for leaves in known for p in set(leaves) ^ set(known[0])})
    moving = [p for p in known[0] if len({leaves[p] for leaves in known}) > 1]
    retyped = sorted({wild(p) for p in moving if len({leaves[p][0] for leaves in known}) > 1})
    if retyped:
        return "type", retyped
    same_values = len({tuple(sorted((wild(p), d) for p, d in leaves.items())) for leaves in known}) == 1
    return ("order" if same_values else "values"), sorted({wild(p) for p in moving})


def order(answers: list[dict], part: str) -> tuple[bool, str]:
    """(whether the order alone differs, what the set digests say) of one part, rest or data, of the answers of a
    probe; nothing is said of a part that does not differ."""
    values = {p.get(part) for p in answers}
    if len(values) == 1:
        return False, ""
    if None in values:
        return False, f"{part} is there in some attempts only"
    if any(p.get(part + "_set") is None for p in answers):
        return False, f"{part} has no set digest in these records"
    sets = len({p[part + "_set"] for p in answers})
    return sets == 1, f"{part} order-only: one set digest for {len(values)} values" if sets == 1 else f"{part} not order-only: {sets} set digests for {len(values)} values"


def study(jobs: list[dict], expected: int = 60, given: dict[str, dict[str, str]] | None = None) -> dict:
    """{"criteria": {number: (passed, numbers)}, "lines": what the report says below the criteria}. `given` is what
    the catalogue excuses, as excused() reads it."""
    fill_leaves(jobs)
    pardon = excuse(jobs, given or {})
    every = [a for job in jobs for a in job["attempts"]]
    complete, failed, stopped = ([a for a in every if a["status"] == s] for s in ("complete", "failed", "stopped"))
    made, measured = len(complete) + len(failed), len(complete) >= 2
    twice = sum(a["status"] == b["status"] == "failed" for job in jobs for a, b in zip(job["attempts"], job["attempts"][1:]))
    seen: dict[str, list[tuple[dict, dict]]] = {}
    for a in complete:
        for name, probe in a["probes"].items():
            if not probe.get("not_checked"):  # the server was not ready for it twice: no observation of this attempt
                seen.setdefault(name, []).append((a, probe))
    catalogue = max([job["job"].get("probes", 0) for job in jobs] + [len(seen)])
    criteria: dict[int, tuple[bool, str]] = {}
    lines = [f"Pilot step 1: {len(jobs)} jobs, {len(every)} attempts: {len(complete)} complete, {len(failed)} failed, {len(stopped)} stopped ({expected} expected)"]

    criteria[1] = (made >= expected and len(failed) <= FAILED and not twice,
                   f"{len(failed)} of {made} attempts failed (at most {FAILED}), two in a row {twice} times, {made} of {expected} made")

    two = sorted(name for name, rows in seen.items() if len({p["outcome"] for _, p in rows}) > 1)
    limit = math.ceil(GONE * catalogue)
    criteria[2] = (measured and len(two) <= limit, f"{len(two)} probes of {catalogue} end in more than one way (no-go above {limit})")

    def prints(name: str, order: str) -> set:
        return {(p["outcome"], p.get("data"), p.get("rest")) for a, p in seen[name] if a["order"] == order}
    both = {a["order"] for a in complete} >= {"forward", "reverse"}
    strays = [name for name in seen if both and name not in two and prints(name, "reverse") - prints(name, "forward")]
    ordered = sorted(name for name in strays if len(prints(name, "forward")) == 1)
    criteria[3] = (both and not ordered, f"{len(ordered)} probes answer otherwise when asked in reverse, {len(strays) - len(ordered)} more differ in forward runs too"
                   if both else "not measured: complete attempts in both orders are needed")

    states = {name: state([p for _, p in rows]) for name, rows in seen.items()}
    stays = {name for name in seen if name not in two and name not in ordered and states[name][0] in KEPT}
    structured = sorted(name for name, rows in seen.items() if any(p.get("data") is not None for _, p in rows))
    loose = {name: sorted({u for _, p in seen[name] for u in p.get("unkeyed", [])}) for name in structured}
    comparable = [name for name in structured if name in stays and all(p.get("class") == "data" for _, p in seen[name])]
    share = len(comparable) / len(structured) if structured else 0.0
    counts = Counter(states[name][0] for name in seen if name not in two and name not in ordered)
    criteria[4] = (measured and share >= COMPARABLE,
                   f"comparable {len(comparable)} of {len(structured)} probes with structure ({share:.1%}, at least {COMPARABLE:.0%}); "
                   + ", ".join(f"{word} {counts[word]}" for word in WHAT if counts[word] or word == "repeats"))

    logged = Counter(s for a in complete for s in set((a.get("log") or {}).get("signatures", [])))
    written = Counter(p for a in complete for p in set((a.get("files") or {}).get("wrote", [])))
    some = [(kind, what, n) for kind, found in (("log", logged), ("file", written)) for what, n in sorted(found.items()) if n < len(complete)]
    criteria[5] = (measured and not some,
                   f"log signatures: {sum(n == len(complete) for n in logged.values())} in every attempt, {sum(k == 'log' for k, _, _ in some)} in some; "
                   f"written files: {sum(n == len(complete) for n in written.values())} in every attempt, {sum(k == 'file' for k, _, _ in some)} in some")

    install = max((job["installed"] for job in jobs if job["installed"] is not None), default=None)
    longest = max((a["seconds"]["attempt"] for a in complete if "attempt" in a["seconds"]), default=None)
    if install is None or longest is None:
        criteria[6] = (False, "not measured: no installed build or no complete attempt")
    else:
        cost = 2 * install + 4 * longest
        criteria[6] = (cost <= SHARE * BUDGET, f"2I + 4A = 2 x {install:.0f} + 4 x {longest:.0f} = {cost:.0f} s of {SHARE * BUDGET:.0f} s ({SHARE:.0%} of {BUDGET} s)")

    slowest = {name: max(p.get("seconds", 0) for _, p in rows) for name, rows in seen.items()}
    slow = max(slowest, key=lambda name: slowest[name], default="")
    worst = {"start": max((a["seconds"].get("start", 0) for a in complete), default=0), "ready": max((a["seconds"].get("ready", 0) for a in complete), default=0),
             "probe": slowest.get(slow, 0)}
    late = sorted(name for name, seconds in slowest.items() if seconds > LIMITS["probe"] / 2)
    criteria[7] = (bool(complete) and all(worst[k] <= LIMITS[k] / 2 for k in LIMITS),
                   ", ".join(f"{k} {worst[k]:.1f} s of {LIMITS[k] / 2:.0f} s" for k in LIMITS) + (f" ({slow})" if slow else ""))

    kinds = Counter((a["failure"]["kind"], a["failure"].get("at", "")) for a in failed)
    lines.append(f"Failures ({len(failed)}): " + ("; ".join(f"{kind} at {at} x{n}" for (kind, at), n in sorted(kinds.items())) or "none"))
    halts = Counter(s["code"] for job in jobs for s in job["stops"])  # pilot.py writes one whenever a job ends early
    lines.append(f"Stops of the pilot ({sum(halts.values())}): " + ("; ".join(f"{code} x{n}" for code, n in sorted(halts.items())) or "none"))
    lines.append(pardon)
    differ = sorted(name for name, rows in seen.items() if len({(p["outcome"], p.get("data"), p.get("rest")) for _, p in rows}) > 1)
    lines.append(f"Probes that differ between attempts ({len(differ)} of {len(seen)}), with the number of distinct values:")
    for name in differ:
        answers = [p for _, p in seen[name]]
        word, places = ("outcome", []) if name in two else states[name]
        lines.append(f"  {name}: outcome {len({p['outcome'] for p in answers})}, data {len({p.get('data') for p in answers})}, rest {len({p.get('rest') for p in answers})}"
                     f" - {WHAT.get(word, 'more than one outcome: the probe leaves')}" + (": " + ", ".join(places[:12]) + (" ..." if len(places) > 12 else "") if places else ""))
    if any(key in p for rows in seen.values() for _, p in rows for key in ("rest_set", "data_set")):
        told = {name: [found for found in (order([p for _, p in seen[name]], part) for part in ("rest", "data")) if found[1]] for name in differ}
        alone = sum(bool(found) and all(only for only, _ in found) for found in told.values())
        lines.append(f"Of them, {alone} differ by the order of lines or items alone, by the set digests; such a probe is a candidate for a comparison that ignores the order:")
        lines += [f"  {name}: " + ("; ".join(said for _, said in found) or "the outcome alone differs") for name, found in told.items()]
    else:
        lines.append("Set digests: none in these records, so a difference of order alone cannot be told from any other")
    checked = [a for a in complete if "unready" in a]
    unready = Counter(name for a in checked for name in set(a["unready"]))
    lines.append(f"Answers in which the server says the workspace was not ready (unready): in {sum(bool(a['unready']) for a in checked)} of {len(checked)} complete attempts, "
                 f"{len(unready)} probes" + (f"; {len(complete) - len(checked)} attempts were recorded without this check" if len(checked) < len(complete) else "")
                 if checked else "Answers in which the server says the workspace was not ready (unready): not recorded in these records")
    lines += [f"  {name}: in {n} of {len(checked)}" + (" - in every attempt: the answer quotes the words, or the fixture is never ready" if n == len(checked) > 1 else "")
              for name, n in sorted(unready.items())]
    asked = [a for a in complete if "reasked" in a]
    again = Counter(name for a in asked for name in set(a["reasked"]))
    still = Counter(name for a in complete for name, p in a["probes"].items() if p.get("not_checked"))
    lines.append(f"Probes asked once more after such an answer (reasked): in {sum(bool(a['reasked']) for a in asked)} of {len(asked)} complete attempts, {len(again)} probes; "
                 f"not ready the second time either (not_checked, compared with nothing): in {sum(any(p.get('not_checked') for p in a['probes'].values()) for a in complete)} attempts, "
                 f"{len(still)} probes" if asked else "Probes asked once more after such an answer (reasked): not recorded in these records")
    lines += [f"  {name}: asked once more in {again[name]}, not ready either in {still[name]}" for name in sorted(again.keys() | still.keys())]
    gone = sorted(set(two) | set(ordered) | {name for name in seen if states[name][0] not in KEPT})
    lines.append(f"Probes that leave the catalogue or need a look ({len(gone)}): " + (", ".join(gone) or "none"))
    if ordered:
        lines.append("  answer otherwise when asked in reverse: " + ", ".join(ordered))
    lines.append(f"Probes with structure a comparison cannot read item by item ({sum(bool(v) for v in loose.values())}):")
    lines += [f"  {name}: {', '.join(places)}" for name, places in loose.items() if places]
    lines.append(f"Effects seen in some complete attempts only ({len(some)}):")
    lines += [f"  {kind} {what}: {n} of {len(complete)}" for kind, what, n in some]
    lines.append("Worst timings of the complete attempts: " + ", ".join(f"{k} {worst[k]:.1f} s (limit {LIMITS[k]} s)" for k in LIMITS)
                 + f"; settle {max((a['seconds'].get('settle', 0) for a in complete), default=0):.1f} s (no criterion)"
                 + (f"; install {install:.0f} s" if install is not None else "") + (f"; attempt {longest:.0f} s" if longest is not None else ""))
    if late:
        lines.append("  probes slower than half the limit: " + ", ".join(f"{name} {slowest[name]:.1f} s" for name in late))
    classes = Counter("outcome_only" if name not in structured else "data" if name in comparable else "not_comparable" for name in seen)
    lines.append(f"Comparable probes: {len(comparable)} of {len(structured)} with structure ({share:.1%}), {len(comparable)} of {len(seen)} of all; "
                 + ", ".join(f"{word} {n}" for word, n in sorted(classes.items())))
    return {"criteria": criteria, "lines": lines}


def rows(value: str, part: str) -> list[str]:
    """The lines two values are compared by: of a structure, a line per key and per item; a long line in its clauses."""
    if part == "structure":
        try:
            value = json.dumps(json.loads(value), indent=1, sort_keys=True, ensure_ascii=False)
        except ValueError:  # cut in the middle
            value = value.replace(',"', ',\n"').replace("},{", "},\n{")
    return [piece for line in value.splitlines() for piece in (re.split(r"(?<=[,;|.]) ", line) if len(line) > WIDE else [line])]


def differs_by(values: list[list[str]]) -> str:
    """What makes the values of one probe differ, by the first of these that explains every one of them."""
    def same(change) -> bool:  # type: ignore[no-untyped-def]
        return len({tuple(change(lines)) for lines in values}) == 1
    if same(lambda lines: sorted(line.rstrip(",") for line in lines)):
        return "only the order of lines"
    if same(lambda lines: [STAMP.sub("<time>", line) for line in lines]):
        return "only timestamps or durations"
    if same(lambda lines: [NUMBER.sub("<n>", STAMP.sub("<time>", line)) for line in lines]):
        return "only numbers"
    return "otherwise"


def compare(jobs: list[dict], wanted: list[str] | None) -> list[str]:
    """How the kept texts and structures differ between the complete attempts; `wanted` names the probes to show a
    diff of, an empty list every probe that differs, None no probe."""
    seen: dict[str, list[dict]] = {}
    for job in jobs:
        for a in job["attempts"]:
            if a["status"] == "complete":
                for name, probe in a["probes"].items():
                    if not probe.get("not_checked"):
                        seen.setdefault(name, []).append(probe)
    if not any(part in probe for answers in seen.values() for probe in answers for part in PARTS):
        return ["No answer is kept in these records: --diff needs a pilot run with --keep-texts"] if wanted is not None else []
    found: dict[str, list[str]] = {}
    for name, answers in sorted(seen.items()):
        for part, whole in PARTS.items():
            values = Counter(probe[part] for probe in answers if part in probe)
            digests = len({probe.get(whole) for probe in answers})
            cut = max((probe.get("cut", {}).get(part, 0) for probe in answers), default=0)
            note = f", cut from up to {cut} characters" if cut else ""
            if digests == 1:
                continue  # the same, or what differs in the kept values is excused by the catalogue
            if len(values) < 2:
                found.setdefault(name, []).append(f"  {name} {part}: {digests} digests of one kept value{note}")
                continue
            (first, n), (second, m) = values.most_common(2)
            found.setdefault(name, []).append(f"  {name} {part}: {len(values)} values, {differs_by([rows(v, part) for v in values])}{note}")
            diff = list(difflib.unified_diff(rows(first, part), rows(second, part), f"{name} {part}, in {n} attempts", f"{name} {part}, in {m} attempts", n=1, lineterm=""))
            found[name] += [f"      {line[:WIDE]}" + (f" ... (+{len(line) - WIDE})" if len(line) > WIDE else "") for line in diff[:SHOWN]]
            if len(diff) > SHOWN:
                found[name].append(f"      ... {len(diff) - SHOWN} more lines")
    lines = [f"How the kept answers differ ({len(found)} probes), by all their values:"]
    lines += [line for told in found.values() for line in told if not line.startswith("      ")]
    if wanted is not None:
        lines.append("The two most frequent values of a probe against each other:")
        for name in wanted or sorted(found):
            lines += found.get(name) or [f"  {name}: " + ("the same in every complete attempt" if name in seen else "no such probe in the records")]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="the extracted artifacts of the pilot jobs")
    ap.add_argument("--attempts", type=int, default=60, help="how many attempts the pilot was asked for")
    ap.add_argument("--probes", type=Path, default=HERE / "probes.json", help="the catalogue whose unordered_text and unread.ignored are applied")
    ap.add_argument("--diff", metavar="PROBE[,PROBE...]", help="show how the kept values of these probes differ")
    ap.add_argument("--diff-all", action="store_true", help="show it for every probe whose kept values differ")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a written file may have a name the console cannot show
    try:
        given = excused(args.probes)
    except ValueError as e:
        ap.error(f"the catalogue is refused: {e}")
    jobs = load(args.folder)
    found = study(jobs, args.attempts, given)
    found["lines"] += compare(jobs, [] if args.diff_all else [name for name in args.diff.split(",") if name] if args.diff else None)
    print(found["lines"][0])
    for number, (passed, numbers) in sorted(found["criteria"].items()):
        print(f"{number} {NAMES[number]:<13}{'PASS' if passed else 'FAIL'}  {numbers}" + ("" if passed else f" -> {NEXT[number]}"))
    print("\n".join(found["lines"][1:]))
    return 0 if all(passed for passed, _ in found["criteria"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
