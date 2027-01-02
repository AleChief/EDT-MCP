"""The kept observation of the base stands for a scan made now only when it is the observation of a complete attempt,
of the commit the scan compares with, made in the same way. Otherwise the base is observed in the run itself, and
without a build of it nothing is compared."""

import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import scan
from scanner import catalogue, collect, edt
from stand import FAKE, PROBES, Stand, answer, build, lines, needs_launcher, tool
from test_an_attempt_and_its_stops import EARLY
from test_confirmation import seen

PLANNED = catalogue.check({"probes": PROBES})
IDENTITY = {"scanner": "5ca11e5ca11e0001", "edt": "2026.2.1", "bundles": "b0bb1e5b0bb1e500", "java": "25", "machine": "ac1d0ac1d0ac1d00", "image": "1a6e1a6e1a6e1a6e"}
KEPT = collect.kept(seen(), IDENTITY, "b0")


# What an EDT is made of, as bundles.info lists it: the name and the version of each bundle.
EDT = ["org.eclipse.core.runtime,3.30.0", "com._1c.g5.v8.dt.core,28.0.0", "org.apache.lucene.core,9.1.0"]
SWAPPED = [*EDT[:2], "org.apache.lucene.core,9.2.0"]  # the p2 director took another version of a third-party bundle
CHANGED = "broken: value-changed alpha 1 alpha.count /n"
MISMATCH = "not_checked: bundles-mismatch"


def with_build(version: str, made_of: list = EDT) -> list:
    """The bundles of a copy of EDT with a build of the plugin in it."""
    return [*made_of, *(f"{name},{version}" for name in ("com.ditrix.edt.mcp.server", "com.ditrix.edt.mcp.server.semantic", "com.ditrix.edt.mcp.server.semantic.api"))]


def listed(home: Path, bundles: list) -> Path:
    """An EDT in `home` with these bundles in its bundles.info."""
    info = home / "configuration" / "org.eclipse.equinox.simpleconfigurator" / "bundles.info"
    info.parent.mkdir(parents=True)
    info.write_text("#version=1\n" + "".join(f"{bundle},plugins/a.jar,4,false\n" for bundle in bundles), encoding="utf-8")
    return home


def played(folder: Path, options: list, copies: dict, attempts: dict) -> tuple:
    """(the result, what was printed) of scan.main() with the test in place of the p2 director and of EDT: `copies`
    are the bundles the director leaves in the copy of EDT of a side, `attempts` the observations of a side, one for
    each attempt of it. Nothing is started."""
    def installed(home: Path, site: Path, dest: Path, *more: object) -> Path:
        shutil.copytree(home / "plugins", dest / "edt" / "plugins")
        return listed(dest / "edt", copies[dest.name[len("run-"):]])

    def attempted(home: Path, *more: object) -> collect.Attempt:
        return collect.Attempt("complete", observation=attempts[home.parent.name[len("run-"):]].pop(0))

    folder.mkdir()
    (folder / "probes.json").write_text(json.dumps({"probes": PROBES}), encoding="utf-8")
    argv = ["--edt", str(FAKE), "--head", "p2", "--probes", str(folder / "probes.json"), "--out", str(folder / "result.json"), "--cache", str(folder / "cache"), *options]
    with contextlib.redirect_stdout(io.StringIO()) as said, unittest.mock.patch.object(scan.release, "plugin", lambda spec, cache: (Path(spec), "")), \
            unittest.mock.patch.object(scan.release, "with_plugin", installed), unittest.mock.patch.object(scan.collect, "warm_up", lambda *steps: None), \
            unittest.mock.patch.object(scan.collect, "attempt", attempted):
        scan.main(argv)
    return json.loads((folder / "result.json").read_text(encoding="utf-8")), said.getvalue()


def but(change: object) -> dict:
    """The kept observation with one thing about it changed."""
    kept = copy.deepcopy(KEPT)
    change(kept)
    return kept


def without_answers(kept: dict) -> None:
    kept.update(collect.kept(seen(beta=None, gamma=None, alpha=None), IDENTITY, "b0"))


# (what is wrong with the kept observation, the observation, what does not fit)
REFUSED = [
    *((f"made with another {name}", but(lambda kept, name=name: kept["identity"].update({name: "another"})), (name,)) for name in collect.IDENTITY),
    ("made without a field of the identity", but(lambda kept: kept["identity"].pop("image")), ("image",)),
    ("of another commit", but(lambda kept: kept.update(revision="b1")), ("revision",)),
    ("of no commit", but(lambda kept: kept.pop("revision")), ("revision",)),
    ("with a probe the server was not ready for", but(lambda kept: (kept["probes"].pop("beta.named"), kept["unready"].append("beta.named"))), ("unready",)),
    ("of an attempt that was not complete", but(lambda kept: kept.update(complete=False)), ("complete",)),
    ("not said to be complete", but(lambda kept: kept.pop("complete")), ("complete",)),
    ("without the record of a probe", but(lambda kept: kept["probes"].pop("beta.named")), ("complete",)),
    ("with the record of a probe the catalogue does not have", but(lambda kept: kept["probes"].update({"delta.one": kept["probes"]["beta.named"]})), ("complete",)),
    ("with a probe both recorded and not ready", but(lambda kept: kept["unready"].append("beta.named")), ("complete",)),
    ("with a probe both recorded and not checked", but(lambda kept: kept["unchecked"].append("beta.named")), ("complete",)),
    ("without the probes that were not checked", but(lambda kept: kept.pop("unchecked")), ("complete",)),
    ("with no probe that got an answer", but(without_answers), ("complete",)),
    ("without its tools", but(lambda kept: kept.update(tools={})), ("complete",)),
    ("without what the attempt wrote", but(lambda kept: kept.pop("files")), ("complete",)),
    ("without what the attempt logged", but(lambda kept: kept.update(log={})), ("complete",)),
    ("with a record that is no record", but(lambda kept: kept["probes"].update({"beta.named": "answer"})), ("complete",)),
    ("of another commit and made with another Java", but(lambda kept: (kept.update(revision="b1"), kept["identity"].update(java="21"))), ("java", "revision")),
    ("in another format", but(lambda kept: kept.update(format=0)), ("format",)),
    ("not an observation", ["b0"], ("format",)),
    ("a file that could not be read", None, ("format",)),
]


class ABaselineIsRefused(unittest.TestCase):
    def test_a_baseline_is_refused(self):
        self.assertEqual((), collect.refused(KEPT, IDENTITY, "b0", PLANNED))
        self.assertEqual((), collect.refused(json.loads(json.dumps(KEPT)), dict(reversed(IDENTITY.items())), "b0", PLANNED), "as it is read from its file")
        unchecked = but(lambda kept: (kept["probes"].pop("beta.named"), kept["unchecked"].append("beta.named")))
        self.assertEqual((), collect.refused(unchecked, IDENTITY, "b0", PLANNED), "an answer that cannot be checked will be the same one in a scan made now")
        for name, kept, expected in REFUSED:
            with self.subTest(name):
                self.assertEqual(expected, collect.refused(kept, IDENTITY, "b0", PLANNED))

    def test_a_commit_without_a_name_is_no_commit(self):
        for name in ("", " ", None):
            with self.subTest(repr(name)):
                unnamed = but(lambda kept, name=name: kept.update(revision=name))
                self.assertEqual(("revision",), collect.refused(unnamed, IDENTITY, name, PLANNED), "two commits without a name are not the same commit")
                self.assertEqual(("revision",), collect.refused(KEPT, IDENTITY, name, PLANNED))
        # (the options, whether they are taken)
        for options, taken in (
                (["--record", "kept.json", "--head-name", "c0ffee"], True),
                (["--record", "kept.json"], False),
                (["--record", "kept.json", "--head-name", " "], False),
                (["--saved-base", "kept.json", "--base", "p2", "--base-name", "b0"], True),
                (["--saved-base", "kept.json", "--base", "p2"], False),
                (["--saved-base", "kept.json", "--base-name", ""], False),
                (["--base", "p2"], True)):
            with self.subTest(" ".join(options)), contextlib.redirect_stderr(io.StringIO()) as said:
                try:
                    scan.parsed(["--head", "p2", *options])
                except SystemExit as stop:
                    self.assertEqual((4, False), (stop.code, taken), said.getvalue())
                else:
                    self.assertTrue(taken)

    def test_what_an_edt_is_made_of_beside_the_build(self):
        with tempfile.TemporaryDirectory() as folder:
            made = {name: edt.bundles_of(listed(Path(folder) / name, bundles)) for name, bundles in (
                ("the EDT", EDT), ("with a build", with_build("1.0.0")), ("with another build", with_build("1.0.1")), ("with a swapped bundle", with_build("1.0.0", SWAPPED)),
                ("with one bundle more", with_build("1.0.0", [*EDT, "org.apache.commons.io,2.15.0"])), ("with a bundle named almost as the build", [*EDT, "com.ditrix.edt.mcp.serverless,1.0.0"]))}
            self.assertEqual(1, len({made[name] for name in ("the EDT", "with a build", "with another build")}), "a build changes nothing of what EDT is made of beside it")
            self.assertEqual(4, len(set(made.values())), "a bundle of EDT or of a third party that is another one does")
            self.assertEqual(edt.bundles_of(Path(folder) / "no such EDT"), edt.bundles_of(FAKE))

    def test_what_edt_is_made_of_is_read_in_the_copy_with_the_build(self):
        with tempfile.TemporaryDirectory() as folder:
            root, kept = Path(folder), Path(folder) / "kept.json"
            with self.subTest("a push to master keeps what its copy of EDT is made of"):
                document, _ = played(root / "kept", ["--record", str(kept), "--head-name", "b0"], {"head": with_build("1.0.0")}, {"head": [seen()]})
                self.assertEqual(("recorded", []), (document["scan"]["result"], lines(document)))
                self.assertEqual(edt.bundles_of(listed(root / "edt", EDT)), json.loads(kept.read_text(encoding="utf-8"))["identity"]["bundles"])
            saved = ["--saved-base", str(kept), "--base-name", "b0"]
            # (the scan, its options, the bundles of each copy, the observations, the result, whether the kept one stood for the base, the rows)
            for number, (name, options, copies, attempts, result, baseline, expected) in enumerate((
                    ("another build in a copy made of the same", saved, {"head": with_build("1.0.1")}, {"head": [seen()]}, "clean", "kept", []),
                    ("the director swapped a bundle in the copy of the build", [*saved, "--base", "p2"], {"head": with_build("1.0.1", SWAPPED), "base": with_build("1.0.0")},
                     {"head": [seen()], "base": [seen()]}, "incomplete", "rescanned", [MISMATCH]),
                    ("and in the copy of the base too", [*saved, "--base", "p2"], {"head": with_build("1.0.1", SWAPPED), "base": with_build("1.0.0", SWAPPED)},
                     {"head": [seen()], "base": [seen()]}, "clean", "rescanned", []),
                    ("and there is no build of the base", saved, {"head": with_build("1.0.1", SWAPPED)}, {"head": [seen()]}, "incomplete", "", ["not_checked: baseline-missing"]),
                    ("two builds in copies that differ: what was compared stays", ["--base", "p2"], {"head": with_build("1.0.1", SWAPPED), "base": with_build("1.0.0")},
                     {"head": [seen(2), seen(2)], "base": [seen(1), seen(1)]}, "problems", "rescanned", [CHANGED, MISMATCH]),
                    ("the copy of the base, made only to confirm, differs", [*saved, "--base", "p2"], {"head": with_build("1.0.1"), "base": with_build("1.0.0", SWAPPED)},
                     {"head": [seen(2), seen(2)], "base": [seen(1)]}, "problems", "kept", [CHANGED, MISMATCH]))):
                with self.subTest(name):
                    document, said = played(root / str(number), options, copies, attempts)
                    self.assertEqual((result, baseline, expected), (document["scan"]["result"], document["scan"].get("baseline", ""), lines(document)))
                    self.assertEqual(baseline != "kept" and "--saved-base" in options, "not used: bundles" in said)

    def test_what_makes_an_observation(self):
        with tempfile.TemporaryDirectory() as folder:
            probes, other = Path(folder) / "probes.json", Path(folder) / "other.json"
            probes.write_text(json.dumps({"probes": PROBES}), encoding="utf-8")
            other.write_text(json.dumps({"probes": PROBES[:2]}), encoding="utf-8")
            made = collect.identity(FAKE, None, probes)
            self.assertEqual(collect.IDENTITY, tuple(made))
            self.assertEqual(("28.0.0", "bundled"), (made["edt"], made["java"]))
            self.assertTrue(all(isinstance(value, str) and value for value in made.values()))
            self.assertEqual(made, collect.identity(FAKE, None, probes))
            self.assertEqual(["scanner"], [name for name, value in collect.identity(FAKE, None, other).items() if value != made[name]], "another catalogue asks other questions")
            elsewhere = collect.identity(FAKE, None, probes, collect.Place(Path(folder) / "box"))
            self.assertEqual(["machine"], [name for name, value in elsewhere.items() if value != made[name]], "another folder of the attempts shows in the answers")
            self.assertNotIn(folder, json.dumps(elsewhere))


@needs_launcher
class ABaselineInAScan(unittest.TestCase):
    def test_a_baseline_in_a_scan(self):
        with Stand() as stand:
            kept = stand.recorded(build(), "b0")
            saved = json.loads(kept.read_text(encoding="utf-8"))
            self.assertEqual((True, "b0", collect.FORMAT), (saved["complete"], saved["revision"], saved["format"]))
            with self.subTest("the kept observation is of the commit the scan compares with"):
                run = stand.scan(build(), None, "--saved-base", str(kept), "--base-name", "b0")
                self.assertEqual((0, "clean", [], "kept"), (run.code, run.result, run.lines, run.document["scan"]["baseline"]))
                self.assertEqual((0, 1), (len(run.journal("base", "start")), run.document["scan"]["attempts"]), "the base is not observed")
            with self.subTest("it is of another commit: the base is observed in the run"):
                # The base of this run has no tool gamma: its probe is not asked of it, and the contract says what came.
                older = build(tools=[tool("alpha"), tool("beta")])
                run = stand.scan(build(), older, "--saved-base", str(kept), "--base-name", "b1")
                self.assertEqual((0, "clean", ["not_assessed: added gamma contract"], "rescanned"), (run.code, run.result, run.lines, run.document["scan"]["baseline"]))
                self.assertIn("revision", run.said)
                self.assertEqual({"probes": 3, "data": 1, "outcome_only": 1, "unobserved": 0, "not_offered": 1, "not_compared": 0}, run.coverage)
                self.assertNotIn("gamma", run.called("base"))
            with self.subTest("it is of another commit and there is no build of the base"):
                run = stand.scan(build(), None, "--saved-base", str(kept), "--base-name", "b1")
                self.assertEqual((3, "incomplete", ["not_checked: baseline-missing"]), (run.code, run.result, run.lines))
                self.assertEqual([], run.journal("head"), "nothing is observed")
                self.assertEqual(3, run.coverage["not_compared"])
            with self.subTest("the server was not ready for a probe of it: the base is observed in the run"):
                early = stand.recorded(build(calls={"gamma": answer(text=EARLY)}), "b0")
                self.assertEqual(["gamma.all"], json.loads(early.read_text(encoding="utf-8"))["unready"])
                run = stand.scan(build(), build(), "--saved-base", str(early), "--base-name", "b0")
                self.assertEqual((0, "clean", [], "rescanned"), (run.code, run.result, run.lines, run.document["scan"]["baseline"]))
                self.assertIn("unready", run.said)
                self.assertEqual(1, len(run.journal("base", "start")))
            with self.subTest("the director left the copy of the build made of something else than the copy of the base"):
                run = stand.scan(build(bundles=["org.apache.lucene.core,9.2.0", "com.ditrix.edt.mcp.server,1.0.1"]), build(bundles=["org.apache.lucene.core,9.1.0", "com.ditrix.edt.mcp.server,1.0.0"]))
                self.assertEqual((3, "incomplete", ["not_checked: bundles-mismatch"]), (run.code, run.result, run.lines))
                run = stand.scan(build(bundles=["org.apache.lucene.core,9.1.0", "com.ditrix.edt.mcp.server,1.0.1"]), build(bundles=["org.apache.lucene.core,9.1.0", "com.ditrix.edt.mcp.server,1.0.0"]))
                self.assertEqual((0, "clean", []), (run.code, run.result, run.lines), "the build itself is not what EDT is made of")
            with self.subTest("there is no kept observation and no build of the base"):
                run = stand.scan(build(), None, "--saved-base", str(stand.root / "none.json"), "--base-name", "b0")
                self.assertEqual((3, "incomplete", ["not_checked: baseline-missing"]), (run.code, run.result, run.lines))


if __name__ == "__main__":
    unittest.main()
