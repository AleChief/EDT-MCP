"""The loader of probes.json: what it takes and every way it refuses a catalogue."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from scanner import catalogue
from scanner.canon import EACH, pointer

# The fields that tell the items of an array of objects apart: one tool, one place, one key in every probe that has it.
KEYS = {
    ("export_common_picture", "/variants"): ("name",),
    ("get_content_assist", "/proposals"): ("displayString",),
    ("get_event_log", "/events"): ("date", "event"),
    ("get_outgoing_structures", "/structures"): ("method", "line", "arg"),
    ("get_project_errors", "/problems"): ("fqn", "line", "offset", "checkId"),
    ("list_projects", "/projects"): ("name",),
    ("list_toolsets", "/toolsets"): ("id",),
    ("project_checks", "/checks"): ("contributorId", "checkId"),
    ("project_checks", "/profiles"): ("name",),
    ("sort_metadata", "/collections"): ("fqn",),
    ("template_content", "/template/areas"): ("name",),
    ("template_content", "/template/cells"): ("row", "col"),
    ("validate_query", "/issues"): ("line", "column", "code"),
    ("validate_query", "/queries"): ("method", "line", "column"),
    ("validate_query", "/queries/*/sources"): ("source", "offset"),
    ("validate_query", "/sources"): ("source", "offset"),
    ("validate_query", "/sources/*/availableFields"): ("name",),
    ("validate_query", "/unresolvedSources"): ("source", "offset"),
}
# The arrays whose order is compared. In every attempt of the pilot, sixty of them with the probes asked forward and
# backward, each came in one order, and some probe of its tool filled it with two items or more.
ORDERED = {
    ("get_content_assist", "/proposals"), ("get_event_log", "/events"), ("get_outgoing_structures", "/structures"), ("list_projects", "/projects"),
    ("list_toolsets", "/toolsets"), ("project_checks", "/checks"), ("template_content", "/template/areas"), ("template_content", "/template/cells"),
    ("validate_query", "/issues"), ("validate_query", "/sources"), ("validate_query", "/sources/*/availableFields"),
}
UNORDERED = {("get_project_errors", "/problems")}  # another order in almost every attempt
# The rest never held two items in the pilot: no order of theirs was seen, so none is asked of a build.
UNSEEN = set(KEYS) - ORDERED - UNORDERED

GOOD = {"probes": [
    {"id": "validate_query.queryText", "tool": "validate_query", "args": {"projectName": "Demo", "queryText": "SELECT 1"},
     "json": {"identity": {"/issues": ["line", "column", "code"]}, "ordered": ["/issues"], "unordered": {"/sources": "a set of tables"},
              "volatile": {"/elapsedMs": "a duration"}, "unjudged": ["/summary"], "exact": ["/sources/*/reason"]}},
    {"id": "semantic_search.one", "tool": "semantic_search", "args": {"query": "totals"}, "unread": {"ignored": "a note that names a time"}},
    {"id": "errors", "tool": "get_project_errors", "args": {}, "unordered_text": "the rows come in any order"},
]}


def first(document):
    return document["probes"][0]


def declared(document):
    return first(document)["json"]


# (what is wrong, how the good catalogue is spoiled, what the refusal names)
REFUSED = [
    ("a field beside probes", lambda d: d.update(effects={"ignored": {}}), "effects"),
    ("no probes", lambda d: d.pop("probes"), "probes"),
    ("probes that are no list", lambda d: d.update(probes={}), "probes"),
    ("a probe that is no object", lambda d: d["probes"].append("validate_query"), "probe 4"),
    ("an unknown field of a probe", lambda d: first(d).update(expected="ok"), "expected"),
    ("the old field form", lambda d: first(d).update(form="prose"), "form"),
    ("the old field varies", lambda d: first(d).update(varies=["occurrenceId"]), "varies"),
    ("an unknown field under json", lambda d: declared(d).update(unkeyed=["/rows"]), "unkeyed"),
    ("an unknown field under unread", lambda d: d["probes"][1]["unread"].update(text="ignored"), "text"),
    ("json that is no object", lambda d: first(d).update(json=["/issues"]), "json"),
    ("unread that is no object", lambda d: d["probes"][1].update(unread="a note"), "unread"),
    ("no id", lambda d: first(d).pop("id"), "id"),
    ("an empty id", lambda d: first(d).update(id=""), "id"),
    ("an id that is no text", lambda d: first(d).update(id=7), "id"),
    ("no tool", lambda d: first(d).pop("tool"), "tool"),
    ("no args", lambda d: first(d).pop("args"), "args"),
    ("args that are no object", lambda d: first(d).update(args=["Demo"]), "args"),
    ("an id twice", lambda d: d["probes"][1].update(id="errors"), "errors"),
    ("a volatile field without a reason", lambda d: declared(d).update(volatile={"/elapsedMs": ""}), "volatile"),
    ("a volatile field with a blank reason", lambda d: declared(d).update(volatile={"/elapsedMs": "  "}), "volatile"),
    ("a volatile field with a reason that is no text", lambda d: declared(d).update(volatile={"/elapsedMs": True}), "volatile"),
    ("volatile fields as a bare list", lambda d: declared(d).update(volatile=["/elapsedMs"]), "volatile"),
    ("an unordered array without a reason", lambda d: declared(d).update(unordered={"/sources": ""}), "unordered"),
    ("unordered arrays as a bare list", lambda d: declared(d).update(unordered=["/sources"]), "unordered"),
    ("an ignored remainder without a reason", lambda d: d["probes"][1].update(unread={"ignored": ""}), "ignored"),
    ("an ignored remainder with a flag for a reason", lambda d: d["probes"][1].update(unread={"ignored": True}), "ignored"),
    ("unread that ignores nothing", lambda d: d["probes"][1].update(unread={}), "ignored"),
    ("an unordered text without a reason", lambda d: d["probes"][2].update(unordered_text=""), "unordered_text"),
    ("an unordered text with a flag for a reason", lambda d: d["probes"][2].update(unordered_text=True), "unordered_text"),
    ("an identity pointer without a slash", lambda d: declared(d).update(identity={"issues": ["line"]}), "issues"),
    ("an ordered pointer with an unknown escape", lambda d: declared(d).update(ordered=["/a~2b"]), "/a~2b"),
    ("an unordered pointer with a lone tilde", lambda d: declared(d).update(unordered={"/a~": "a set"}), "/a~"),
    ("a volatile pointer without a slash", lambda d: declared(d).update(volatile={"elapsedMs": "a duration"}), "elapsedMs"),
    ("an unjudged pointer that is no text", lambda d: declared(d).update(unjudged=[5]), "unjudged"),
    ("an exact pointer without a slash", lambda d: declared(d).update(exact=["sources/*/reason"]), "sources"),
    ("ordered pointers that are no list", lambda d: declared(d).update(ordered="/issues"), "ordered"),
    ("an identity that is no object", lambda d: declared(d).update(identity=["/issues"]), "identity"),
    ("an identity of no fields", lambda d: declared(d).update(identity={"/issues": []}), "/issues"),
    ("an identity field that is no text", lambda d: declared(d).update(identity={"/issues": ["line", 2]}), "/issues"),
    ("an identity field named twice", lambda d: declared(d).update(identity={"/issues": ["line", "line"]}), "/issues"),
    ("an identity field that is volatile", lambda d: declared(d)["volatile"].update({"/issues/*/line": "moves"}), "/issues/*/line"),
    ("an identity field that is unjudged", lambda d: declared(d)["unjudged"].append("/issues/*/code"), "/issues/*/code"),
    ("an identity field with the name of wording", lambda d: declared(d).update(identity={"/issues": ["message"]}), "/issues/*/message"),
    ("the same name in the plural", lambda d: declared(d).update(identity={"/issues": ["warnings"]}), "/issues/*/warnings"),
    ("a key inside an array", lambda d: declared(d)["unjudged"].append("/issues/line"), "/issues"),
    ("a star and a key in one place", lambda d: declared(d)["volatile"].update({"/a/*/b": "moves", "/a/b": "moves"}), "/a"),
    ("an array both ordered and unordered", lambda d: declared(d)["ordered"].append("/sources"), "/sources"),
    ("a place both exact and unjudged", lambda d: declared(d)["exact"].append("/summary"), "/summary"),
]


class Catalogue(unittest.TestCase):
    def test_a_good_catalogue_is_read(self):
        query, search, errors = catalogue.check(copy.deepcopy(GOOD))
        self.assertEqual(("validate_query.queryText", "validate_query", {"projectName": "Demo", "queryText": "SELECT 1"}), (query.id, query.tool, query.args))
        self.assertEqual({("issues",): ("line", "column", "code")}, query.identity)
        self.assertEqual(({("issues",)}, {("sources",)}, {("elapsedMs",)}, {("summary",)}, {("sources", EACH, "reason")}),
                         (query.ordered, query.unordered, query.volatile, query.unjudged, query.exact))
        self.assertEqual([(False, False), (True, False), (False, True)], [(p.unread_ignored, p.unordered_text) for p in (query, search, errors)])
        self.assertEqual(({}, frozenset()), (search.identity, search.volatile))
        wording = copy.deepcopy(GOOD)
        declared(wording).update(identity={"/issues": ["message"]}, exact=["/issues/*/message"])
        self.assertEqual({("issues",): ("message",)}, catalogue.check(wording)[0].identity)  # asked to be compared exactly

    def test_a_catalogue_is_refused(self):
        for name, spoil, named in REFUSED:
            with self.subTest(name):
                document = copy.deepcopy(GOOD)
                spoil(document)
                with self.assertRaises(catalogue.Refused) as refusal:
                    catalogue.check(document)
                self.assertIn(named, str(refusal.exception))
        with self.subTest("the list of the old catalogue"), self.assertRaises(catalogue.Refused):
            catalogue.check(GOOD["probes"])

    def test_a_file_is_read_as_its_document(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "probes.json"
            file.write_text(json.dumps(GOOD), encoding="utf-8")
            self.assertEqual(catalogue.check(copy.deepcopy(GOOD)), catalogue.load(file))
            file.write_text("{", encoding="utf-8")
            with self.assertRaises(catalogue.Refused):
                catalogue.load(file)

    def test_the_catalogue_of_the_scan(self):
        probes = catalogue.load()
        self.assertEqual(338, len(probes))
        self.assertEqual({"get_project_errors", "get_project_errors.modules", "get_project_errors.objects", "get_project_errors.objectFqns",
                          "get_project_errors.severity", "extension/errors"}, {p.id for p in probes if p.unordered_text})
        self.assertEqual({"get_project_errors.limit", "get_project_errors.offset", "get_project_errors.responseFormat"},
                         {p.id for p in probes if p.unread_ignored})
        self.assertEqual({"get_project_errors.objectFqns": {("problems",)}}, {p.id: set(p.unordered) for p in probes if p.unordered})
        self.assertFalse([p.id for p in probes if p.volatile or p.unjudged or p.exact])

    def test_one_place_of_a_tool_has_one_key(self):
        declared = {}
        for probe in catalogue.load():
            for place, fields in probe.identity.items():
                declared.setdefault((probe.tool, pointer(place)), set()).add(fields)
        self.assertEqual({at: {fields} for at, fields in KEYS.items()}, declared)

    def test_one_place_of_a_tool_has_one_order(self):
        declared = {}
        for probe in catalogue.load():
            self.assertLessEqual(probe.ordered | probe.unordered, set(probe.identity), probe.id)
            for place in probe.identity:
                said = "ordered" if place in probe.ordered else "unordered" if place in probe.unordered else "unseen"
                declared.setdefault((probe.tool, pointer(place)), set()).add(said)
        self.assertEqual(6, len(UNSEEN))
        self.assertEqual({**{at: {"ordered"} for at in ORDERED}, **{at: {"unordered"} for at in UNORDERED}, **{at: {"unseen"} for at in UNSEEN}}, declared)


if __name__ == "__main__":
    unittest.main()
