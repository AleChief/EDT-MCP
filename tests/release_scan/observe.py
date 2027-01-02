#!/usr/bin/env python3
"""Observes one attempt: asks one running EDT every probe of the catalogue once and writes down a record of each
answer. Started by scan.py, not by hand.

One process for one EDT: the e2e harness keeps its session, its timeouts and its latch in module globals, and a call
that never ends can only be stopped together with its process. Every fact is a JSON line written at once, so scan.py
knows what was asked last when it has to stop this process:

    phase   the step that begins: tools, own, load, settle, probes, end
    tools   what tools/list says, as scanner.contract keeps it
    call    a call is about to be sent: the probe, or the step, and the tool
    probe   the record of the answer to a probe; `unready` for an answer that is no observation, `unchecked` for
            one the harness cannot check against its schema
    files   the record of $files: whether the probes wrote into the two projects of the fixture or its folder of files
    log     the record of $log: the errors the plugin logged
    stop    the attempt cannot go on, and why
    end     the last line of an attempt that went to its end

Nothing is changed but the two projects it imports. Every tools/call passes a gate before it is sent: the build itself
declares the tool read-only, or the e2e suite or MIXED names the arguments that make the call a read. When a build is
observed to be compared with another, the same must hold by the tools of that other build, which the first cannot
change. The calls the harness makes on its own pass the same gate.

An answer in which the server itself says that the workspace was not ready is no observation: the probe is asked once
more when both projects read ready, and the second answer is the one recorded. When that one says the same, the probe
has no record in this attempt. The guide to the tools is recorded as it answers: it quotes what the tools say.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import time
import traceback
from pathlib import Path

from scanner import catalogue, contract, record
from scanner.canon import digest
from scanner.e2e import harness, ratchet
from scanner.limits import Limits

DEMO, EXTENSION = FIXTURE = "Demo", "DemoExt"
QUIET = 3  # equal readings in a row that mean the background checks are done
FOUND = re.compile(r"\*\*Found:\*\* (\d+)")  # how get_project_errors begins: the number of all problems, whatever rows it shows
# Tools that also write, by the argument that makes them read. harness.is_read_only_call() knows the model writers.
MIXED = {"template_content": ("method", ("read", "help")), "project_checks": ("action", ("list", "profiles"))}
FIXTURE_IMPORT = "import_configuration_from_xml"  # the one write, into the workspace of the attempt
GUIDE = "get_tool_guide"  # its answer is the server about its tools: it quotes what a tool says of a workspace that is not ready
# What the server says in an answer it gives before the workspace is ready, and the source that words it: each is what
# a string of that source begins with, to its last space or stop. A word or two of these a ready server says too
# ("not ready on this host", a refusal quoted as 'Project is building'), and "**Scan incomplete:**" also opens the
# note about a project whose checks are switched off, which no waiting changes: so none of them is cut shorter.
UNREADY = (
    ("**Extension coverage incomplete:** ", "tools/metadata/details/MetadataDetailsView.java"),
    ("**Scan incomplete:** BSL targets for ", "utils/MetadataReferenceService.java"),
    ("**Scan incomplete:** the BSL code scan for ", "utils/MetadataReferenceService.java"),
    ("**Scan incomplete:** the workspace build that indexes changed BSL modules has not finished, so ", "utils/MetadataReferenceService.java"),
    ("**Scan incomplete:** the search scope of project '", "utils/MetadataReferenceService.java"),
    ("**Scan incomplete:** search-scope project(s) still not ready: ", "utils/MetadataReferenceService.java"),
    ("Still building (markers may be incomplete): ", "tools/problems/ProblemWarnings.java"),
    ("Project is building: ", "utils/ProjectStateChecker.java"),
    ("Please wait and retry.", "utils/BslIndexBuild.java"),
    ("Xtext editor not ready for content assist (resource still loading). Please retry.", "tools/impl/GetContentAssistTool.java"),
    ("This template's content could not be read right now (the project model is not ready); ", "tools/metadata/details/MetadataResolution.java"),
    ("the role's rights model is unavailable (the BM model ", "tools/metadata/details/RoleRightsView.java"),
    ("The project has no configuration loaded, so '", "utils/ConfigurationRoot.java"),
    ("' could not be read - its model is not ready. Wait until list_projects shows ", "tools/fileexport/FileExportTargets.java"),
)


class Stop(Exception):
    """The attempt cannot go on; the argument is the word that says why."""


def early(tool: str, result: object) -> bool:
    """Whether the server says in this answer that the workspace was not ready: in a text or in a value of it, at any
    depth. Never in the answer of the guide."""
    return tool != GUIDE and result is not None and any(said in text for text in _texts(result.raw) for said, _ in UNREADY)  # type: ignore[attr-defined]


def _texts(value: object) -> object:
    """Every string a JSON value holds as a value."""
    if isinstance(value, str):
        yield value
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _texts(item)


def may_call(tool: str, args: dict, entry: object) -> bool:
    """Whether a call only reads, by the entry of a build for the tool (None when the build has no such tool)."""
    key, reads = MIXED.get(tool, ("", ()))
    return entry is not None and contract.reads(entry) or harness.is_read_only_call(tool, args) or args.get(key) in reads  # type: ignore[arg-type]


def admitted(tool: object, args: object, listed: dict, anchor: object) -> bool:
    """Whether the gate lets a call through: the build has the tool, and the call reads by the build and by the anchor."""
    if not isinstance(tool, str) or not isinstance(args, dict) or tool not in listed:
        return False
    return may_call(tool, args, listed[tool]) and (anchor is None or may_call(tool, args, anchor.get(tool)))  # type: ignore[attr-defined]


def askable(probe: catalogue.Probe, listed: dict, anchor: object) -> bool:
    """The build has the tool and every parameter of the probe, and the gate lets the call through. What is missing
    shows in the contract."""
    return probe.tool in listed and contract.takes(listed[probe.tool], probe.args) and admitted(probe.tool, probe.args, listed, anchor)


class Observer:
    def __init__(self, args: argparse.Namespace):
        self.ws, self.files, self.limits = args.workspace, args.files, Limits.read(args.limits)
        self.out = open(args.out, "a", encoding="utf-8", newline="\n")
        self.probes = catalogue.load(args.probes)
        self.anchor = json.loads(args.anchor.read_text(encoding="utf-8")) if args.anchor else None
        self.listed: object = None  # before tools/list is read nothing may be called
        self.step = ""

    def tell(self, kind: str, **facts: object) -> None:
        self.out.write(json.dumps({"kind": kind, **facts}, ensure_ascii=True, separators=(",", ":")) + "\n")
        self.out.flush()

    def phase(self, name: str) -> None:
        self.step = name
        self.tell("phase", name=name)

    def gate(self, method: object, params: object) -> None:
        """Before every message the harness sends: a tools/call that does not only read is not sent."""
        if method != "tools/call":
            return
        tool, args = (params.get("name"), params.get("arguments")) if isinstance(params, dict) else (None, None)
        if tool == FIXTURE_IMPORT and self.step == "load":
            return
        if self.listed is None or not admitted(tool, args, self.listed, self.anchor):  # type: ignore[arg-type]
            raise Stop("call-not-read-only")

    def own(self) -> None:
        """The server that answers must be the EDT started on the workspace of the attempt: it is asked to write a
        line to its log, and the line must show in the log of that workspace."""
        ratchet.RUN_STARTED_AT = 0  # the workspace is new: every entry of its log is of this attempt
        self.tell("call", id="$own", tool="get_project_errors")
        token = ratchet.emit_log_probe()
        end = time.monotonic() + self.limits.own
        while not ratchet.plugin_log_errors(str(self.ws), token)[1]:
            if time.monotonic() > end:
                raise Stop("not-our-server")
            time.sleep(min(self.limits.pause, 1))

    def ready(self, names: tuple, step: str) -> dict:
        """{project: state} once every named project reads ready, or as last read when the limit passed."""
        end = time.monotonic() + self.limits.ready
        while True:
            self.tell("call", id=step, tool="list_projects")
            states = harness.wait_for_named_projects_ready(names, -1, step)  # no time to wait there: one reading
            if all(states.get(name) == "ready" for name in names) or time.monotonic() > end:
                return states
            time.sleep(self.limits.pause)

    def load(self, project: str, folder: str, **more: str) -> None:
        self.tell("call", id="$load", tool=FIXTURE_IMPORT)
        result = harness.import_xml_call({"projectName": project, "importPath": harness.rooted(self.files / folder), "waitSeconds": 45, **more})
        refused = result.rpc_error or result.is_error or isinstance(result.structured, dict) and result.structured.get("success") is False
        if refused or self.ready((project,), "$load").get(project) != "ready":
            raise Stop("fixture-not-loaded")

    def settle(self) -> None:
        """Until the background checks stop adding problems and writing files: QUIET readings in a row, each with both
        projects ready and the same as the one before it."""
        last, same, end = None, 0, time.monotonic() + self.limits.settle
        while same < QUIET:
            if time.monotonic() > end:
                raise Stop("fixture-not-settled")
            now = self.reading()
            same, last = (same + 1 if now is not None and now == last else 0), now
            time.sleep(self.limits.pause)

    def reading(self) -> object:
        """What settle() compares: the summary of the problems and the number of problems of each project, and the
        files. None while list_projects does not say that both projects are ready: nothing else is asked then."""
        self.tell("call", id="$settle", tool="list_projects")
        states = harness.wait_for_named_projects_ready(FIXTURE, -1, "$settle")
        if any(states.get(project) != "ready" for project in FIXTURE):
            return None
        seen = []
        for project in FIXTURE:
            for tool in ("get_problem_summary", "get_project_errors"):
                self.tell("call", id="$settle", tool=tool)
                outcome, result = harness.observe_call(tool, {"projectName": project})
                if outcome != "answer":
                    raise Stop(outcome if outcome in ("no-answer", "no-connection") else "fixture-not-settled")
                # Of get_project_errors the number of problems alone: its rows come in another order every time.
                count = FOUND.search(result.text) if tool == "get_project_errors" else None
                seen.append(int(count[1]) if count else digest(result.result))
        return seen, record.tree(self.projects())

    def projects(self) -> list:
        return [self.ws / DEMO, self.ws / EXTENSION, self.files]

    def ask(self, probe: catalogue.Probe) -> object:
        """(how the call of a probe ended, its answer), or None when the harness cannot check the answer against the
        schema the build declares for it: such an answer is not judged, and the attempt goes on."""
        self.tell("call", id=probe.id, tool=probe.tool)
        try:
            outcome, result = harness.observe_call(probe.tool, probe.args)
        except (harness.SchemaUnsupported, harness.ToolNotDeclared):
            return None
        if outcome in ("no-answer", "no-connection") or harness.calls_aborted():
            raise Stop("no-answer" if outcome == "no-answer" else "no-connection")
        return outcome, result

    def observe(self, probe: catalogue.Probe) -> None:
        if not askable(probe, self.listed, self.anchor):  # type: ignore[arg-type]
            self.tell("probe", id=probe.id, tool=probe.tool, record=record.probe(probe, record.NOT_OFFERED))
            return
        made = self.ask(probe)
        if made and early(probe.tool, made[1]):
            self.ready(FIXTURE, probe.id)
            made = self.ask(probe)
            if made and early(probe.tool, made[1]):
                self.tell("probe", id=probe.id, tool=probe.tool, unready=True)
                return
        if made is None:
            self.tell("probe", id=probe.id, tool=probe.tool, unchecked=True)
            return
        self.tell("probe", id=probe.id, tool=probe.tool, record=record.probe(probe, *made))

    def run(self) -> None:
        harness.on_send(self.gate)
        self.phase("tools")
        harness.initialize()
        # A tool is kept under its name only when the name has the form of one: what is kept may hold nothing else a server said.
        self.listed = {contract.name(entry["name"]): contract.sealed(entry) for entry in harness.list_tools()}
        self.tell("tools", tools=self.listed)
        self.phase("own")
        self.own()
        self.phase("load")
        self.load(DEMO, "cf", platformVersion="8.5.1")
        self.load(EXTENSION, "cfe", baseProjectName=DEMO)
        settings = self.ws / DEMO / ".settings"
        settings.mkdir(exist_ok=True)
        (settings / "metadata-tags.yaml").write_bytes((self.files / "metadata-tags.yaml").read_bytes())
        if any(state != "ready" for state in self.ready(FIXTURE, "$load").values()):
            raise Stop("fixture-not-loaded")
        self.phase("settle")
        self.settle()
        self.phase("probes")
        before = record.tree(self.projects())
        for probe in self.probes:
            self.observe(probe)
        self.phase("end")
        self.tell("files", record=record.files(before, record.tree(self.projects())))
        self.tell("log", record=record.log(list(ratchet.plugin_log_errors(str(self.ws))[0])))
        self.own()  # the same server to the end


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--workspace", "--files", "--probes", "--out"):
        ap.add_argument(name, type=Path, required=True)
    ap.add_argument("--limits", required=True, help="the limits of scanner.limits as JSON")
    ap.add_argument("--anchor", type=Path, help="the tools of the build this one is compared with, as the line `tools` holds them")
    seen = Observer(ap.parse_args())
    try:
        seen.run()
    except Stop as stop:
        seen.tell("stop", code=str(stop))
    except (harness.E2ECallTimeout, TimeoutError):
        seen.tell("stop", code="no-answer")
    except (OSError, http.client.HTTPException):
        seen.tell("stop", code="no-connection")
    except (harness.MalformedAnswer, json.JSONDecodeError, AssertionError, harness.E2EAssertion):
        seen.tell("stop", code="refused")  # an answer the harness does not take: not JSON, not the one asked for, not what a step needs
    except Exception as error:  # noqa: BLE001 - told by type and place: the text may quote an answer or a path
        frame = traceback.extract_tb(error.__traceback__)[-1]
        seen.tell("stop", code="scanner-failed", where=f"{type(error).__name__} at {Path(frame.filename).name}:{frame.lineno}")
    else:
        seen.tell("end")
    finally:
        seen.out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
