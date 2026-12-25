# Release scan

The scan starts a real 1C:EDT with the plugin installed and calls its MCP tools on a small 1C configuration that the
scanner creates. It checks each answer against what the configuration is known to contain, and compares the result
with the previous release. It looks for these problems:

- a tool, a parameter or an enum value disappeared, a parameter changed its type or became required;
- a check that passed in the previous release fails now, or a failure the previous release did not have (a property
  that is no longer written, a Java error shown to the user, a call that hangs) appears in a tool it already had;
- the reference configuration does not load, so almost nothing could be checked;
- a part of an answer (a JSON field, a front matter key, a section, a table column) disappeared from every answer;
- the server does not start, stops answering, or crashes.

Answers that only got longer or reworded do not stop a release. They are listed in the report for a person to read.

## In CI

`.github/workflows/release-scan.yml` runs the scan two ways.

- **Before a release is published.** `release.yml` calls it between `build` and `publish`. The scan installs the
  `MCP-EDT.<tag>.zip` built in that run into EDT 2026.2 and compares it with the latest published release.
  `publish` waits for it.
- **By hand.** Actions → *Release scan* → *Run workflow*. It scans any published version against any other.
  Leave both fields empty to scan the latest release against the one before it.

The `release-scan` artifact holds `report.html`, `report.json`, `summary.txt` and the log. It is uploaded whatever
the result; if the scanner itself crashed (code 4), only the log may be there.

EDT comes from the public update site `edt.1c.ru`, with no account, and is kept in the Actions cache. A run started
by a tag cannot read a cache saved by another tag, so a release run installs EDT again unless the scan was run by
hand on the default branch with the same EDT build. A run takes 12 to 20 minutes: longer on a cold cache and when a
problem needs its second run. The 1C platform is not installed, so the scan does not cover tools that need it.

## Exit codes

| Code | Meaning | Release |
|---|---|---|
| 0 | nothing broke | continues |
| 1 | a regression: see "Stops the release" in the log | stops |
| 2 | the server did not start, stopped answering, or crashed | stops |
| 3 | not everything was checked: nothing broke in what ran, but a part of the scan did not run (a step or the scanner's self-check broke, or with nothing to compare a check could not read an answer) or the build could not be compared (the previous release did not download, or twice did not run to the end or failed the self-check). The map names the reason at the top | continues with a warning |
| 4 | the scanner itself crashed | stops |

A check that the previous release passed and that now cannot read its answer counts as a regression: a changed answer
that the scanner cannot read is a regression too. With nothing to compare, it is a gap (code 3).

Every problem that would stop the release is confirmed by a second run of the same build. Some checks depend on
timing, and a problem that does not repeat is reported but does not stop the release. This covers every kind of
problem: a failed check, a check that passed before and now did not run or was skipped, a lost part of an answer, and
a tool or parameter missing from `tools/list`. A server crash stops the release even if it happened once.

## When a change is intended

When a release removes a parameter on purpose, add an entry to `accepted_changes.json`:

```json
[
  {"id": "schema.get_markers.filePath", "baseline": "2.32.1", "reason": "replaced by fqn in #1374"}
]
```

`id` is the id from the "Stops the release" line, and `baseline` is the version the change is compared against.
An entry has no effect on comparisons with other versions, so after the next release it can be deleted.

`known_issues.json` links known failures to their issues (`checks` takes `*` as a wildcard, an optional `actual` is a regular expression the failure text must match). A linked failure is
still reported, but the report shows the link. Failures that are not linked to an issue get a draft text in
`new_issues/`, one file per cause.

## Locally

Python 3.9 or newer, standard library only.

```text
python tests/release_scan/scan.py --edt <EDT folder> --release 2.33.0 --baseline 2.32.1
python tests/release_scan/scan.py --edt <EDT folder> --site mcp/repositories/com.ditrix.edt.mcp.server.repository/target/repository --name local
python tests/release_scan/scan.py --help
```

On Linux x86_64 `--edt` can be left out: the scanner downloads EDT into `tests/release_scan/cache`. The plugin is
always installed into a copy of EDT, never into the given folder, and a build given by `--site` is installed again on
every run. Reports go to `tests/release_scan/results/<name>/`, with `-quick` added for `--quick` runs.

The report of the previous version is reused from that folder only if the same version of the scanner saved it.
After a change to the scanner the previous version is scanned again, because the two reports would run different
checks. A report given as `--baseline <file>.json` is used as it is, with a warning when another version saved it.
The scan runs git, and EDT, without the user's git settings, so options such as commit signing or colours change no
answer.

The stop rules have unit tests that need no EDT:

```text
cd tests/release_scan
python -m unittest discover -s . -p "test_*.py"
```
