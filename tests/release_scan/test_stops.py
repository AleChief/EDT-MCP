"""What stops a release and what does not. No EDT or network needed: python -m unittest discover tests/release_scan"""

from __future__ import annotations

import copy
import unittest

import scan
from scanner import report
from scanner.client import Answer
from scanner.lab import fields, shape


def check(cid: str, status: str = "pass", **kw) -> dict:
    return {"id": cid, "title": cid, "status": status, "tool": None, "param": None, "area": "answer", "sev": "major", "cause": cid, "actual": "", **kw}


def rep(version: str, *checks: dict) -> dict:
    schema = {"t": {"description": "", "required": ["q"], "write": False, "params": {p: {"type": "string", "description": "", "enum": []} for p in ("q", "tz")}}}
    answer = {"tool": "t", "args": {}, "answer": "{}", "fields": ["rows", "rows[].line", "rows[].path"]}
    return {"version": version, "edt": "2026.2", "calls": 1, "seconds": 1, "checks": [check("server.alive"), *checks], "schema": schema, "answers": {"t {}": answer}}


CRASH = dict(status="fail", cause="scanner-crash", actual="AttributeError", area="tool")


class Stops(unittest.TestCase):
    def setUp(self) -> None:
        self.old = rep("1.0.0", check("a"), check("b"), check("t.tz.type", tool="t", param="tz"))
        self.new = copy.deepcopy(self.old)
        self.new["version"] = "build"

    def why(self, accept: tuple = ()) -> dict:
        return scan.stops(self.new, self.old, report.compare(self.new, self.old), list(accept))[1]

    def drop(self, cid: str) -> None:
        self.new["checks"] = [c for c in self.new["checks"] if c["id"] != cid]

    def test_same(self) -> None:
        self.assertEqual(self.why(), {})

    def test_regressed(self) -> None:
        self.new["checks"][1]["status"] = "fail"
        self.assertEqual(set(self.why()), {"a"})

    def test_old_failure_does_not_stop(self) -> None:
        for r in (self.old, self.new):
            r["checks"][1]["status"] = "fail"
        self.assertEqual(self.why(), {})

    def test_timing_checks_do_not_stop(self) -> None:
        for r in (self.old, self.new):
            r["checks"].append(check("timeout.t"))
        self.new["checks"][-1]["status"] = "fail"
        self.assertEqual(self.why(), {})
        self.drop("timeout.t")
        self.assertEqual(self.why(), {})

    def test_vanished(self) -> None:
        self.drop("b")
        self.assertEqual(set(self.why()), {"b"})

    def test_param_gone_is_named_once(self) -> None:
        del self.new["schema"]["t"]["params"]["tz"]
        self.drop("t.tz.type")
        self.assertEqual(set(self.why()), {"schema.t.tz"})

    def test_type_and_required(self) -> None:
        self.new["schema"]["t"]["params"]["tz"]["type"] = "integer"
        self.new["schema"]["t"]["required"].append("tz")
        self.assertEqual(self.why(), {"schema.t.tz": "changed: type; became required"})

    def test_enum(self) -> None:
        was, now = (r["schema"]["t"]["params"]["tz"] for r in (self.old, self.new))
        was["enum"], now["enum"] = ["a", "b"], ["a", "b", "c"]
        self.assertEqual(self.why(), {}, "a new value does no harm")
        now["enum"] = ["a"]
        self.assertEqual(self.why(), {"schema.t.tz": "no longer accepts: b"})

    def test_tool_gone(self) -> None:
        self.new["schema"] = {}
        self.drop("t.tz.type")
        self.assertEqual(set(self.why()), {"schema.t"})

    def test_new_optional_param_does_not_stop(self) -> None:
        self.new["schema"]["t"]["params"]["extra"] = {"type": "string", "description": "", "enum": []}
        self.assertEqual(self.why(), {})

    def test_field_gone(self) -> None:
        self.new["answers"]["t {}"]["fields"] = ["rows", "rows[].path"]
        self.assertEqual(set(self.why()), {"field.t.rows[].line"})
        self.new["answers"]["t {}"]["fields"] = []
        self.assertEqual(set(self.why()), {"field.t.rows"})

    def test_failed_answer_has_no_fields(self) -> None:
        self.new["answers"]["t {}"]["fields"] = None
        self.assertEqual(self.why(), {})

    def test_step_broken_by_answer(self) -> None:
        self.new["checks"].append(check("scanner.answers.3", **CRASH))
        self.assertEqual(set(self.why()), {"scanner.answers.3"})
        self.old["checks"].append(check("scanner.answers.3", **CRASH))
        self.assertEqual(self.why(), {}, "broken on the previous version too: the scanner is at fault")

    def test_server_down_stops_without_naming_every_lost_check(self) -> None:
        self.new["checks"] = [check("server.hung", "fail")]
        down, why = scan.stops(self.new, self.old, report.compare(self.new, self.old), [])
        self.assertEqual((down, why), (["server.hung"], {}))
        self.old["checks"] = [check("server.hung", "fail")]
        down, why = scan.stops(self.new, self.old, report.compare(self.new, self.old), [])
        self.assertEqual(down, ["server.hung"], "a server that went down before is no excuse")

    def test_accepted(self) -> None:
        del self.new["schema"]["t"]["params"]["tz"]
        self.drop("t.tz.type")
        entry = {"id": "schema.t.tz", "baseline": "1.0.0", "reason": "not needed"}
        self.assertEqual(self.why((entry,)), {})
        self.assertEqual(self.new["verdict"]["accepted"], {"schema.t.tz": "not needed"})
        self.assertEqual(set(self.why(({**entry, "baseline": "0.9.0"},))), {"schema.t.tz"}, "an entry for another version")


class TwoRuns(unittest.TestCase):
    def test_flaky_is_marked(self) -> None:
        old = rep("1.0.0", check("a"), check("b", "fail"))
        one, two = rep("1.1.0", check("a", "fail"), check("b", "fail")), rep("1.1.0", check("a"), check("b"))
        report.confirm(one, two)
        self.assertEqual({c["id"] for c in one["checks"] if c.get("flaky")}, {"a", "b"})
        self.assertEqual(report.compare(one, old)["regressed"], [])

    def test_skip_does_not_excuse(self) -> None:
        one, two = rep("1.1.0", check("a", "fail")), rep("1.1.0", check("a", "skip"))
        report.confirm(one, two)
        self.assertEqual(next(c["status"] for c in one["checks"] if c["id"] == "a"), "fail")

    def test_broken_once_takes_checks_from_second_run(self) -> None:
        old = rep("1.0.0", check("a"), check("b"))
        one, two = rep("1.1.0", check("scanner.answers.3", **CRASH)), rep("1.1.0", check("a"), check("b"))
        report.confirm(one, two)
        self.assertEqual(scan.stops(one, old, report.compare(one, old), [])[1], {})

    def test_server_crash_stays(self) -> None:
        old, full, cut = rep("1.0.0", check("a")), rep("1.1.0", check("a")), rep("1.1.0")
        cut["checks"][0]["status"] = "fail"
        report.crashed(full, cut)
        down, why = scan.stops(full, old, report.compare(full, old), [])
        self.assertEqual((down, why), (["server.alive"], {}))


class Shape(unittest.TestCase):
    def answer(self, text: str, data: object = None) -> Answer:
        return Answer({"result": {"content": [{"type": "text", "text": text}], **({"structuredContent": data} if data is not None else {})}})

    def test_json(self) -> None:
        self.assertEqual(fields({"files": {"src/a.bsl": ["1: x"]}, "rows": [{"a": 1}, {"b": {"c": None}}]}),
                         {"files", "files.*", "rows", "rows[].a", "rows[].b", "rows[].b.c"})

    def test_markdown(self) -> None:
        text = "---\ntool: t\nstatus: success\n---\n# Catalog.Products\n\n## Attributes\n\n| Name | Type |\n|---|---|\n| Code | String |\n\n```\n## not a heading\n```\n"
        self.assertEqual(shape(self.answer(text)), ["column 'Name'", "column 'Type'", "header status", "header tool", "section '*'", "section 'Attributes'"])


if __name__ == "__main__":
    unittest.main()
