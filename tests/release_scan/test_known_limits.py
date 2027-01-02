"""The limits the scan is known to have: README.md lists them under "Known limits", one sentence each, and every
sentence has a row here that shows the scan doing what the sentence says. A limit that is lifted fails its row, and
the sentence goes with it; a sentence without a row, or a row without a sentence, fails the list."""

from __future__ import annotations

import re
import tempfile
import time
import types
import unittest
import unittest.mock
from pathlib import Path

import observe
import scan
from scanner import catalogue, collect, compare, contract, record
from stand import LIMITS, lines, tool
from tables import answer, asked, names, observed, refusal, said, text, told
from test_confirmation import BETA, GAMMA, PLANNED, failed, second, seen, tools
from test_confirmation import told as confirmed

README = Path(__file__).resolve().parent / "README.md"
TABLE = "| Name | Type |\n|---|---|\n| Goods | Catalog |\n"
RAW = '{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"ok"}],"isError":false,"structuredContent":%s}}'
BY_ID = {"json": {"identity": {"/rows": ["id"]}}}
STAMP = {"json": {"volatile": {"/stamp": "another one in every start"}}}


def listed(title: str) -> list:
    """The items of the list under a heading of the README, each as one line."""
    found = re.search(rf"(?m)^## {re.escape(title)}\n(.*?)(?=^## |\Z)", README.read_text(encoding="utf-8"), re.S)
    assert found, f"README.md has no section {title!r}"
    return [" ".join(item.split()) for item in re.findall(r"(?m)^- (.*(?:\n  .*)*)", found[1])]


def rows(base: object, build: object, **declared: object) -> list:
    """What the comparison says of two answers to one probe."""
    probe = asked(**declared)
    return told(compare.probe(observed(base, probe), observed(build, probe)), {"error", "code"} | names(base) | names(build))


def contracts(base: list, build: list) -> list:
    """What the comparison says of two lists of tools."""
    found = contract.compare(tools(*base), tools(*build))
    return lines({**dict.fromkeys(scan.LISTS, []), "contract_changes": found.contract_changes, "not_assessed": found.not_assessed})


def attempted(*attempts: collect.Attempt) -> tuple:
    """(the rows, the result, how many attempts were made) for a build whose attempts end like this, one after another."""
    run, left = scan.Scan(scan.parsed(["--head", "head", "--base", "base"]), LIMITS, time.monotonic), list(attempts)
    with unittest.mock.patch.object(scan.Scan, "attempt", lambda self, side, anchor: left.pop(0)):
        made = run.observe("head")
    run.retried("head", made)
    if made.observation is None:
        run.unreached("head", made)
    return lines(run.rows), scan.verdict(run.rows), len(attempts) - len(left)


def schema(**properties: dict) -> dict:
    return {"type": "object", "properties": properties}


COMPLETE = collect.Attempt("complete", observation=seen())


def already_on_master(test: unittest.TestCase) -> None:
    test.assertEqual([], rows(refusal("Cannot read the module"), refusal("Cannot read the module")))
    test.assertEqual([], rows('{"jsonrpc":"2.0","id":1,"error":{"code":-32603,"message":"Internal error"}}', '{"jsonrpc":"2.0","id":1,"error":{"code":-32603,"message":"Internal error"}}'))


def wrong_in_both(test: unittest.TestCase) -> None:
    test.assertEqual([], rows(answer({"count": -1, "rows": [{"id": None}]}), answer({"count": -1, "rows": [{"id": None}]}), **BY_ID))
    test.assertEqual([], rows(said(text("2 + 2 = 5")), said(text("2 + 2 = 5"))))


def text_is_not_read(test: unittest.TestCase) -> None:
    test.assertEqual(["not_assessed: changed text"], rows(said(text(TABLE)), said(text(TABLE.replace("Catalog", "Document")))), "a cell of a table")
    test.assertEqual(["not_assessed: changed text"], rows(answer({"n": 1}, text("one row")), answer({"n": 1}, text("no rows"))), "beside structured content that is the same")
    test.assertEqual(["not_assessed: changed text"], rows(said(text("Everything is in order.")), said(text("java.lang.NullPointerException"))), "the call ended the same way: an answer")
    test.assertEqual(["broken: outcome-changed answer -> refusal"], rows(said(text(TABLE)), said(text(TABLE), isError=True)))
    test.assertEqual("outcome_only", compare.probe(observed(said(text(TABLE)), asked()), observed(said(text("another")), asked())).coverage)


def additions(test: unittest.TestCase) -> None:
    test.assertEqual(["not_assessed: added alpha contract", "not_assessed: added beta contract"],
                     contracts([tool("alpha")], [tool("alpha", inputSchema=schema(name={"type": "string"}, more={"type": "string"})), tool("beta")]), "a tool and an optional parameter")
    test.assertEqual(["not_assessed: added structured"], rows(answer({"n": 1}), answer({"n": 1, "wrong": -1})), "a key")
    test.assertEqual(["not_assessed: added structured"], rows(answer({"rows": [{"id": "a"}]}), answer({"rows": [{"id": "a"}, {"id": "wrong"}]}), **BY_ID), "an item")
    test.assertEqual(["not_assessed: added structured"], rows(answer({"names": ["a"]}), answer({"names": ["a", "wrong"]})))


def below_json(test: unittest.TestCase) -> None:
    test.assertEqual([], rows(RAW % '{"n":1,"n":2}', RAW % '{"n":2}'), "a key that comes twice keeps its last value")
    test.assertEqual([], rows(RAW % '{"n":1.0}', RAW % '{"n":1.00}'))
    test.assertEqual(["broken: value-changed /n x1"], rows(RAW % '{"n":1,"n":2}', RAW % '{"n":1}'), "the last value is the one compared")


def some_starts_only(test: unittest.TestCase) -> None:
    found, _ = scan.differences(seen(1), seen(1), PLANNED)
    test.assertEqual(([], "clean"), (scan.candidates(found), scan.verdict(found)), "the first attempt equals the baseline: nothing is looked at again")
    test.assertEqual(["not_checked: not-repeated alpha alpha.count"], confirmed(seen(1), seen(2), second(seen(1)), second(seen(1))), "a change the second attempt does not show")
    test.assertEqual(["not_checked: not-repeated alpha alpha.count"], confirmed(seen(1), seen(2), second(seen(1)), second(seen(3))), "two attempts of the build that differ")


def a_failed_attempt(test: unittest.TestCase) -> None:
    once, elsewhere = failed("no-answer", BETA), failed("no-answer", GAMMA)
    test.assertEqual((["not_assessed: retried head no-answer beta beta.named"], "clean", 2), attempted(once, COMPLETE), "one failure of two is named, and is no finding")
    test.assertEqual(([], "clean", 1), attempted(COMPLETE, once), "an attempt that did not fail is not repeated")
    for name, failures in (("server-not-started", (failed("server-not-started"),) * 2), ("fixture-not-loaded", (failed("fixture-not-loaded"),) * 2),
                           ("no-answer", (once, once)), ("no-connection", (failed("no-connection", BETA),) * 2)):
        found, result, made = attempted(*failures, COMPLETE)
        test.assertEqual(("incomplete", 2), (result, made), f"{name}: the repeat failed too, and there is no third attempt")
        test.assertRegex(found[0], rf"^not_checked: not-reached head {name} \S+ \d+ \S+$", "the side, why, and how many probes were not reached")
    test.assertEqual((["not_checked: not-reached head no-answer gamma 0 gamma.all"], "incomplete"), attempted(once, elsewhere)[:2])
    test.assertIsNone(scan.repeated(seen(), (once, elsewhere)), "two failures in other places are no difference to confirm")
    test.assertIsNone(scan.repeated(seen(), (once, failed("no-connection", BETA))), "nor are two failures of other kinds")


def volatile(test: unittest.TestCase) -> None:
    test.assertEqual([], rows(answer({"stamp": "a", "n": 1}), answer({"stamp": "b", "n": 1}), **STAMP), "its value is not compared")
    test.assertEqual(["lost_fields: key-lost /stamp"], rows(answer({"stamp": "a"}), answer({}), **STAMP), "its presence is")
    test.assertEqual(["broken: type-changed /stamp string -> number"], rows(answer({"stamp": "a"}), answer({"stamp": 1}), **STAMP), "and its type")
    test.assertEqual(["broken: type-changed /stamp null -> string"], rows(answer({"stamp": None}), answer({"stamp": "b"}), **STAMP), "so a field that is null at times would be a finding at times")


def arrays_without_identity(test: unittest.TestCase) -> None:
    one, two = {"id": "a", "n": 1}, {"id": "b", "n": 2}
    test.assertEqual(["not_assessed: changed rest"], rows(answer({"rows": [one, two]}), answer({"rows": [one, {**two, "n": 3}]})), "no identity: an item changed")
    test.assertEqual(["not_assessed: changed rest"], rows(answer({"rows": [one, two]}), answer({"rows": [one]})), "no identity: an item is gone")
    test.assertEqual(["broken: value-changed /rows/*/n x1"], rows(answer({"rows": [one, two]}), answer({"rows": [one, {**two, "n": 3}]}), **BY_ID), "with an identity it is a finding")
    shared = [{"id": "a", "n": 1}, {"id": "a", "n": 2}]
    test.assertEqual(["not_assessed: changed rest"], rows(answer({"rows": shared}), answer({"rows": [shared[0], {"id": "a", "n": 3}]}), **BY_ID), "one identity for two items: what they hold")
    test.assertEqual(["lost_fields: row-lost /rows lost 1 added 0"], rows(answer({"rows": shared}), answer({"rows": shared[:1]}), **BY_ID), "one identity for two items: their number")
    test.assertEqual("unobserved", compare.probe(observed(answer({"rows": [one]}), asked()), observed(answer({"rows": [one]}), asked())).coverage, "such a probe is counted apart")


def instability_of_the_base(test: unittest.TestCase) -> None:
    same = seen(1, beta="a name")
    found, _ = scan.differences(same, seen(2, beta="a name"), PLANNED)
    test.assertEqual(["alpha.count"], scan.candidates(found), "beta equals the baseline: it is not looked at again")
    got = confirmed(same, seen(2, beta="a name"), second(seen(1, beta="another name")), second(seen(2, beta="one more name")))
    test.assertEqual(["broken: value-changed alpha 1 alpha.count /n"], got, "what beta answers the second time, in the base and in the build, is not reported")


def other_contract_changes(test: unittest.TestCase) -> None:
    test.assertEqual(6, len(contract.KINDS), "the six named kinds")
    for keyword, base, build in (("maximum", 10, 5), ("default", 10, 5), ("pattern", "a+", "b+"), ("format", "date", "uri")):
        before, after = (tools(tool("alpha", inputSchema=schema(limit={"type": "integer", keyword: value}))) for value in (base, build))
        found = contract.compare(before, after).contract_changes
        test.assertEqual([{"tool": "alpha", "change": "changed", "pointer": f"/inputSchema/properties/limit/{keyword}"}], list(found))


def version_and_time(test: unittest.TestCase) -> None:
    before, after = said(text("Server 2.34.1, 12:00:01")), said(text("Server 2.34.2, 12:07:45"))
    test.assertEqual(["not_assessed: changed text"], rows(before, after), "without the declaration the probe is named in every scan")
    test.assertEqual([], rows(before, after, unread={"ignored": "the text names the version and the time"}))
    test.assertEqual(["broken: outcome-changed answer -> refusal"], rows(before, said(text("No"), isError=True), unread={"ignored": "the text names the version and the time"}),
                     "how the call ended is still compared")
    for reason in ("", "   ", None):
        with test.assertRaises(catalogue.Refused):
            asked(unread={"ignored": reason})


def wording(test: unittest.TestCase) -> None:
    sentence = next(item for item in listed("Known limits") if "is wording" in item)
    test.assertEqual(list(catalogue.WORDING), [name for name in re.findall(r"`(\w+)`", sentence) if name not in ("s", "not_assessed")], "the names the sentence gives are the ones of the code")
    for key in (*catalogue.WORDING, *(name + "s" for name in catalogue.WORDING)):
        test.assertEqual(["not_assessed: changed prose"], rows(answer({key: "One thing."}), answer({key: "Another thing."})), key)
        test.assertEqual(["not_assessed: changed prose"], rows(answer({"deep": {key: ["One thing.", "Two."]}}), answer({"deep": {key: ["Another thing.", "Two."]}})), f"an item under {key}")
    test.assertEqual(["broken: value-changed /message x1"], rows(answer({"message": "A"}), answer({"message": "B"}), json={"exact": ["/message"]}), "the probe asks for an exact comparison")
    test.assertEqual(["broken: value-changed /message x1"], rows(answer({"message": 1}), answer({"message": 2})), "a number under such a name is no wording")
    test.assertEqual(["broken: value-changed /messaged x1"], rows(answer({"messaged": "A"}), answer({"messaged": "B"})), "another name is no wording")


def files_elsewhere(test: unittest.TestCase) -> None:
    with tempfile.TemporaryDirectory() as folder:
        ws, files, home = Path(folder) / "ws", Path(folder) / "files", Path(folder) / "home"
        for made in (ws / "Demo" / "src", ws / "DemoExt" / "src", ws / ".metadata", ws / "Other", files / "cf", home):
            made.mkdir(parents=True)
        module = ws / "Demo" / "src" / "Module.bsl"
        module.write_bytes(b"one")
        watched = observe.Observer.projects(types.SimpleNamespace(ws=ws, files=files))  # type: ignore[arg-type]
        test.assertEqual([ws / "Demo", ws / "DemoExt", files], watched, "the two projects and the folder of the files of the fixture")
        before = record.tree(watched)

        def told() -> list:
            found = compare.files(record.files(before, before), record.files(before, record.tree(watched)))
            return [row["code"] for row in found.broken]
        for place in (ws / ".metadata" / ".log", ws / "Other" / "Module.bsl", home / "settings", Path(folder) / "anywhere"):
            place.write_bytes(b"written")
        test.assertEqual([], told(), "a file anywhere else")
        (ws / "Demo" / "src" / "New.bsl").write_bytes(b"new")
        (ws / "Demo" / "src" / "New.bsl").unlink()
        module.write_bytes(b"two")
        module.write_bytes(b"one")
        test.assertEqual([], told(), "a file that is written and taken back")
        for place in (ws / "DemoExt" / "src" / "New.bsl", files / "cf" / "New.xml"):
            place.write_bytes(b"new")
            test.assertEqual(["files-written"], told(), "a file of what is watched")
            place.unlink()


# (the sentence of the README, what shows the scan doing so)
KNOWN = [
    ("A defect that `master` already has is not a finding.", already_on_master),
    ("What is wrong in both builds in the same way is not seen; the e2e suite checks what an answer must hold.", wrong_in_both),
    ("The text of an answer, Markdown tables included, is not read: a change in it names the probe under `not_assessed` and is not a finding. "
     "For an answer without `structuredContent` the scan compares how the call ended.", text_is_not_read),
    ("What the new build holds on top of the baseline (a tool, an optional parameter, a key, an item) is named under `not_assessed`; an extra wrong item is not a finding.", additions),
    ("JSON is compared as the e2e harness parses it: a repeated key keeps its last value, `1.0` and `1.00` are one number.", below_json),
    ("A change that shows only in some starts of EDT is not seen when the first attempt happens to equal the baseline. "
     "The scan does not make an unstable answer stable: it names it `not-repeated`.", some_starts_only),
    ("An attempt that fails (EDT or the server does not start, the fixture does not load, a call gets no answer, the server stops) is repeated once. "
     "A failure that happens in one attempt of two is named under `not_assessed` and is not a finding, even when the pull request introduced it. "
     "When the repeat fails too, nothing of that side is compared, and the result says which side, why and how many probes were not reached. "
     "A build that fails in a different place each time is `incomplete`, not a finding.", a_failed_attempt),
    ("A field the probe names as volatile is compared by presence and type only. A field that is sometimes `null` cannot be named volatile: its probe is left out.", volatile),
    ("An array of objects for which the probe names no identity is not compared item by item: a change in it is named under `not_assessed`. "
     "Items that share one identity are compared by their number only.", arrays_without_identity),
    ("A probe whose first answer equals the baseline is not looked at again: instability the pull request did not introduce is not reported.", instability_of_the_base),
    ("A contract change outside the six named kinds is reported as `changed` with a pointer; the scan does not judge whether it breaks a client.", other_contract_changes),
    ("A text that names a version or a time differs in every scan; its probe carries `unread.ignored` with a reason.", version_and_time),
    ("A string, or a string item of an array, under a key named `message`, `hint`, `note`, `report`, `help`, `error`, `reason`, `warning` or `description`, "
     "or under the same name with a final `s`, is wording: a change in it is named under `not_assessed`, unless the probe asks for an exact comparison.", wording),
    ("Files are watched in the two projects of the fixture and in the folder of its files, as they are before the probes and after them: "
     "what a call writes anywhere else, the `.metadata` of the workspace included, or writes and takes back, is not seen.", files_elsewhere),
]


class KnownLimits(unittest.TestCase):
    def test_known_limits(self):
        self.assertEqual([sentence for sentence, _ in KNOWN], listed("Known limits"), "README.md lists the known limits, each as the sentence that is checked here")
        for sentence, shown in KNOWN:
            with self.subTest(sentence.split(":")[0].split(";")[0][:80]):
                shown(self)


if __name__ == "__main__":
    unittest.main()
