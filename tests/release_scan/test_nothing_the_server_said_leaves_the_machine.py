"""Nothing a server said leaves the machine: not in the result, not in what the job prints, not in the step summary,
not in the observation that is kept. A build that says things nobody may read - paths, a token, the text of an
exception, a piece of a module, a key of its own - is scanned, and none of them is found anywhere. What is written is
a word of publish.WORDS, a string of the catalogue, a name of tools/list that has the form of a name, a number or a
digest; a word that is in no list is an error of the scanner."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import unittest
import unittest.mock
from pathlib import Path

import ci
from scanner import catalogue, contract, publish
from scanner.canon import digest, pointer
from stand import PROBES, Stand, answer, build, needs_launcher, tool
from test_result_file import NAMED

PLANNED = catalogue.check({"probes": PROBES})
# What a server may say and nobody may read. The text of the exception is in the language of the platform.
CANARIES = {
    "a Unix path": "/home/canary/.ssh/id_rsa",
    "a Windows path": "C:\\Users\\canary\\AppData\\Local\\token.txt",
    "a token": "ghp_canary0123456789ABCDEFGHIJKLMNOPQRSTU",
    "the text of an exception": "\u041e\u0448\u0438\u0431\u043a\u0430 \u0447\u0442\u0435\u043d\u0438\u044f \u043c\u043e\u0434\u0443\u043b\u044f: canary \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d",
    "a piece of a module": "Procedure CanaryOfAModule() Export\n\tReturn Undefined;\nEndProcedure",
    "a key of an answer": "canaryKeyOfAnAnswer",
}
ALL = " | ".join(CANARIES.values())
NO_NAMES = [said for said in CANARIES.values() if not contract.NAME.fullmatch(said)]  # a build may name a tool or a property so, and the name is not written
SECRET = {said: {"nested": [said, {said: said}]} for said in CANARIES.values()}
# A build that says them wherever a build can say anything.
LOUD = build(
    tools=[tool("alpha", description=ALL, title=ALL, outputSchema={"type": "object", "description": ALL, "properties": {"n": {"type": "integer", "title": ALL}}}),
           tool("beta", inputSchema={"type": "object", "properties": {"name": {"type": "string", "description": ALL, "enum": list(CANARIES.values()), "default": ALL, "examples": [ALL]},
                                                                      **{said: {"type": "string"} for said in NO_NAMES}}, "required": NO_NAMES, ALL: ALL}),
           tool("gamma", annotations={"readOnlyHint": True, "title": ALL, ALL: ALL}),
           *(tool(said) for said in NO_NAMES)],
    calls={"alpha": answer({"n": 2, "message": ALL, "rows": [{"id": said, said: said} for said in CANARIES.values()], **SECRET}, text=ALL),
           "beta": {"error": {"code": -32000, "message": ALL, "data": SECRET}},
           "gamma": {**answer(text=ALL, _meta=SECRET), "writes": "canary/canaryKeyOfAnAnswer.txt", "logs": ALL}})
QUIET = build(calls={"alpha": answer({"n": 1, "message": "a message", "rows": [], "gone": 1})})


@contextlib.contextmanager
def printed(file: Path):
    """Everything this process and the processes it starts print, as a job log gets it, goes to the file."""
    sys.stdout.flush(), sys.stderr.flush()
    kept = os.dup(1), os.dup(2)
    try:
        with open(file, "wb") as log:
            os.dup2(log.fileno(), 1), os.dup2(log.fileno(), 2)
            yield
    finally:
        sys.stdout.flush(), sys.stderr.flush()
        for number, before in enumerate(kept, 1):
            os.dup2(before, number)
            os.close(before)


def rows(**lists: list) -> dict:
    return {"scan": {**NAMED, "result": "problems"}, **dict.fromkeys(publish.LISTS, []), **lists, "coverage": publish.uncompared(3)}


ALPHA = {"id": "alpha.count", "tool": "alpha"}
FIELD = (digest("n"),)
# (what is wrong with the row, the list, the row)
UNLISTED = [
    ("a code that is no code", "broken", {**ALPHA, "code": "value-altered"}),
    ("a code of another list", "lost_fields", {**ALPHA, "code": "value-changed", "field": FIELD}),
    ("a code that is not a text", "broken", {**ALPHA, "code": ["value-changed"]}),
    ("an outcome that is no outcome", "broken", {**ALPHA, "code": "outcome-changed", "expected": "answer", "actual": "HTTP 500: /home/ci"}),
    ("a type that is no type", "broken", {**ALPHA, "code": "type-changed", "field": FIELD, "expected": "number", "actual": "integer"}),
    ("an outcome beside a code that has none", "broken", {**ALPHA, "code": "value-changed", "field": FIELD, "count": 1, "expected": "answer"}),
    ("a side that is no side", "not_checked", {**ALPHA, "code": "not-reached", "side": "master", "reason": "no-answer", "count": 3}),
    ("a reason that is no reason", "not_assessed", {**ALPHA, "code": "retried", "side": "head", "reason": "Connection refused"}),
    ("a part that is no part", "not_assessed", {**ALPHA, "code": "changed", "part": "description"}),
    ("a probe that the catalogue does not have", "broken", {"id": "alpha.other", "tool": "alpha", "code": "shape-changed"}),
    ("a key that no row has", "broken", {**ALPHA, "code": "shape-changed", "message": "a message"}),
    ("a count that is not a number", "broken", {**ALPHA, "code": "value-changed", "field": FIELD, "count": "1"}),
    ("a signature that is not a digest", "broken", {"id": "$log", "tool": "$log", "code": "error-logged", "signature": "NullPointerException"}),
    ("a place in an answer that is told by its keys", "broken", {**ALPHA, "code": "value-changed", "field": ("n",), "count": 1}),
    ("a place in a contract that is no pointer", "contract_changes", {"tool": "alpha", "change": "changed", "pointer": "inputSchema"}),
    ("a parameter that is not a text", "contract_changes", {"tool": "alpha", "change": "parameter-removed", "param": {"name": "x"}}),
]


class NothingTheServerSaidLeavesTheMachine(unittest.TestCase):
    def test_a_word_that_is_in_no_list_is_an_error_of_the_scanner(self):
        for name, place, row in UNLISTED:
            with self.subTest(name), self.assertRaises(publish.Unprintable) as refused:
                publish.text(rows(**{place: [row]}), publish.known(PLANNED))
            self.assertFalse([said for said in map(str, row.values()) if len(said) > 8 and said in str(refused.exception)], "the error does not quote what it refuses")
        for name, told in (("a result that is no result", {"result": "passed"}), ("a baseline that is neither kept nor rescanned", {"baseline": "cached"}),
                           ("a commit that is named by a path", {"head": "../head"}), ("a run that is named by a sentence", {"run": "the first run"}),
                           ("attempts that are not a number", {"attempts": "two"}), ("a key that no scan has", {"time": "12:00"})):
            with self.subTest(name), self.assertRaises(publish.Unprintable):
                publish.text({**rows(), "scan": {**NAMED, "result": "clean", **told}})
        with self.subTest("a list that no result has"), self.assertRaises(publish.Unprintable):
            publish.text({**rows(), "notes": []})
        self.assertEqual(sorted(set(publish.WORDS)), sorted(publish.WORDS), "a word is listed once")

    def test_a_name_is_written_only_when_it_has_the_form_of_a_name(self):
        for name, said in CANARIES.items():
            if said in NO_NAMES:
                with self.subTest(name):
                    text = publish.text(rows(contract_changes=[{"tool": said, "change": "tool-removed"}, {"tool": "alpha", "change": "parameter-removed", "param": said},
                                                               {"tool": "alpha", "change": "changed", "pointer": pointer(("inputSchema", "properties", said, "enum"))}],
                                             not_assessed=[{"code": "added", "tool": said, "part": "contract"}]), publish.known(PLANNED, {said: contract.sealed(tool(said))}))
                    self.assertNotIn(said, text)
                    self.assertEqual(4, text.count("~" + digest(said)), text)
        listed = {"alpha": contract.sealed(tool("alpha", outputSchema={"type": "object", "properties": {"total": {"type": "object", "properties": {"inner": {}, "/home/canary": {}}}}}))}
        for name, key, expected in (("a key the output schema of a build names", "total", "/total"), ("a key it names deeper", "inner", "/inner"),
                                    ("a key that the catalogue names", "alpha.count", "/alpha.count"), ("a key that is a word of the scan", "answer", "/answer"),
                                    ("a key that a schema names, and that has not the form of a name", "/home/canary", "/~" + digest("/home/canary")),
                                    ("a key nothing names", "canaryKeyOfAnAnswer", "/~" + digest("canaryKeyOfAnAnswer"))):
            with self.subTest(name):
                text = publish.text(rows(lost_fields=[{**ALPHA, "code": "key-lost", "field": (digest(key),)}]), publish.known(PLANNED, listed))
                self.assertIn('"field": "%s"' % expected, text)
        with self.subTest("every item of an array, and the answer itself"):
            text = publish.text(rows(broken=[{**ALPHA, "code": "type-changed", "field": (), "expected": "object", "actual": "array"},
                                             {**ALPHA, "code": "order-changed", "field": (digest("rows"), None, digest("n"))}]), publish.known(PLANNED))
            self.assertIn('"field": "/"', text)
            self.assertIn('"field": "/~%s/*/~%s"' % (digest("rows"), digest("n")), text)

    @needs_launcher
    def test_nothing_the_server_said_leaves_the_machine(self):
        with Stand() as stand:
            log, kept, summary = stand.root / "job.log", stand.root / "kept.json", stand.root / "summary.md"
            with printed(log):
                compared = stand.scan(LOUD, QUIET, "--head-name", "4ead", "--base-name", "b0b0", "--run", "77-1")
                recorded = stand.scan(LOUD, None, "--record", str(kept), "--head-name", "c0ffee", "--run", "77-1")
            self.assertEqual((1, "problems", 0, "recorded"), (compared.code, compared.result, recorded.code, recorded.result))
            found = {name: len(compared.document[name]) for name in publish.LISTS}
            self.assertTrue(all(found[name] for name in ("broken", "lost_fields", "contract_changes", "not_assessed")), f"the scan saw the build change in every way: {found}")
            summary.write_text("", encoding="utf-8")
            out = stand.root / "result-1.yaml"
            with contextlib.redirect_stdout(io.StringIO()) as shown, unittest.mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
                ci.main(["finish", "--out", str(out), "--run", "77-1", "--head-name", "4ead", "--base-name", "b0b0"])
            self.assertEqual(compared.text, out.read_text(encoding="utf-8"), "finish took the result for the one of its run")
            channels = {
                "the result": compared.text,
                "the result of the build that is kept": recorded.text,
                "what the scan prints": compared.said + recorded.said,
                "what its processes print": log.read_text(encoding="utf-8"),
                "the observation that is kept": kept.read_text(encoding="utf-8"),
                "what finish prints": shown.getvalue(),
                "the step summary": summary.read_text(encoding="utf-8"),
                "the names of the files beside the result": " ".join(sorted(entry.name for entry in stand.root.iterdir())),
            }
            unreadable = {**CANARIES, "a word of the build": "canary", "the folder of the run": str(stand.root), "that folder as a URL has it": stand.root.as_posix()}
            for channel, text in channels.items():
                for name, said in unreadable.items():
                    with self.subTest(channel=channel, said=name):
                        self.assertNotIn(said.lower(), text.lower())
            for channel in ("the result", "the observation that is kept", "the step summary"):
                self.assertTrue(channels[channel].isascii(), f"{channel}: the text of the build is nowhere, so every letter is of a word of the scan")


if __name__ == "__main__":
    unittest.main()
