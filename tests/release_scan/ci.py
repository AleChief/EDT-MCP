#!/usr/bin/env python3
"""The two ends of a scan in GitHub Actions. Both workflows call it, so that a job that is cut short leaves a result.

  ci.py begin  --out result.yaml --run ID [--head-name SHA] [--base-name SHA] [--built SHA]
        before anything is set up: the result says "incomplete, not finished"
  ci.py finish --out result.yaml --run ID [the same names] [--tests OUTCOME]
        always, last: takes the result only if it is whole and of this run, shows it and warns

finish ends with 0 whatever the result is: the scan is advisory. Nothing here needs a token, and nothing here prints
what a server said: the result holds none of it (scanner/publish.py).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from scanner import catalogue, publish

TITLE = "Release scan"
FINDINGS = publish.LISTS[:3]  # a row in one of these makes the result `problems`
PASSED = ("", "success")  # what the step that ran the tests of the scanner ended with, when they did not fail


def probes() -> int:
    """How many probes the catalogue has; 0 when it cannot be read, which the scan itself reports."""
    try:
        return len(catalogue.load(catalogue.FILE))
    except Exception:  # noqa: BLE001 - whatever is wrong with the catalogue, a result must still be written
        return 0


def unfinished(args: argparse.Namespace, code: str) -> str:
    """The result of a run that compared nothing, with the one reason for that."""
    named = {key: value for key, value in (("base", args.base_name), ("head", args.head_name), ("built", args.built)) if key != "built" or value}
    document = {"scan": {**named, "result": "incomplete", "run": args.run, "attempts": 0}, **dict.fromkeys(publish.LISTS, []),
                "not_checked": [{"code": code}], "coverage": publish.uncompared(probes())}
    return publish.text(document)


def begin(args: argparse.Namespace) -> None:
    publish.write(args.out, unfinished(args, "not-finished"))


def finish(args: argparse.Namespace) -> None:
    found = publish.read(args.out, args.run)
    if found is None:  # missing, cut short, damaged, or left by another run: it must not pass for this one
        begin(args)
    if args.tests not in PASSED:  # written again, not amended: a scanner that fails its own tests proves nothing
        publish.write(args.out, unfinished(args, "scanner-tests-failed"))
    found = publish.read(args.out, args.run)
    assert found is not None
    result = found["scan"]["result"]
    if result not in ("clean", "recorded"):
        counted = ", ".join(f"{name} {len(found[name])}" for name in (*FINDINGS, "not_checked") if found[name])
        print(f"::warning title={TITLE}::{result}" + (f" ({counted})" if counted else "") + ": see result.yaml in the release-scan artifact and tests/release_scan/README.md")
    print(f"{TITLE}: {result}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8", newline="\n") as out:
            out.write(f"### {TITLE}: {result}\n\n" + "".join(repeated(found)) + f"```yaml\n{args.out.read_text(encoding='utf-8')}```\n")


def repeated(found: dict) -> list:
    """A line for each attempt that failed once and was repeated: it changes no result and gives no warning."""
    lines = [f"- An attempt of `{row.get('side')}` failed once (`{row.get('reason')}` at `{row.get('id')}`) and was repeated. This is not a finding: "
             "see \"Known limits\" in tests/release_scan/README.md.\n" for row in found["not_assessed"] if row["code"] == "retried"]
    return [*lines, "\n"] if lines else []


def parsed(argv: list | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("end", choices=("begin", "finish"))
    ap.add_argument("--out", type=Path, required=True, help="the result")
    ap.add_argument("--run", required=True, help="the identifier of this run: a result of another run is not taken")
    ap.add_argument("--head-name", default="", help="the commit or the version of the build under test")
    ap.add_argument("--base-name", default="", help="the commit or the version of the build to compare with")
    ap.add_argument("--built", default="", help="the commit the build under test was made of, when it is not --head-name")
    ap.add_argument("--tests", default="", help="the outcome of the step that ran the tests of the scanner")
    args = ap.parse_args(argv)
    for option in ("run", "head_name", "base_name", "built"):
        if getattr(args, option) and not publish.revision(getattr(args, option)):
            ap.error(f"--{option.replace('_', '-')} names a commit, a version or a run: letters, digits and _ . + - only")
    return args


def main(argv: list | None = None) -> int:
    args = parsed(argv)
    (begin if args.end == "begin" else finish)(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
