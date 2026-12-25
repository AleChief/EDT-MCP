# Release scan

The scan starts a real 1C:EDT with the plugin installed and calls its MCP tools on a small 1C configuration that the
scanner creates. It checks each answer against what the configuration is known to contain, and compares the result
with the previous release. It looks for these problems:

- a tool, a parameter or an enum value disappeared, a parameter changed its type or became required;
- a check that passed in the previous release fails now;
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

The `release-scan` artifact holds `report.html`, `report.json`, `summary.txt` and the log. The run keeps it whatever
the result, so it is there when the scan fails.

EDT comes from the public update site `edt.1c.ru`, with no account. The runner keeps it in the Actions cache. A run
takes 12 to 20 minutes: longer on a cold cache and when a failure needs its second run. The 1C platform is not installed, so the scan does not cover
tools that need it.

## Exit codes

| Code | Meaning | Release |
|---|---|---|
| 0 | nothing broke | continues |
| 1 | a regression: see "Stops the release" in the log | stops |
| 2 | the server did not start, stopped answering, or crashed | stops |
| 3 | not everything was checked: nothing broke in what ran, but the build could not be compared (the previous release did not download or did not run to the end twice) or the scanner's self-check failed | continues with a warning |
| 4 | the scanner itself crashed | stops |

A check that crashes on an answer counts as a failure: a changed answer that the scanner cannot read is a regression
too.

Every failure is confirmed by a second run of the same build. Some checks depend on timing, and a failure that does
not repeat is reported but does not stop the release. A server crash stops the release even if it happened once.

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
always installed into a copy of EDT, never into the given folder. Reports go to `tests/release_scan/results/<name>/`.

The stop rules have unit tests that need no EDT:

```text
cd tests/release_scan
python -m unittest discover -s . -p "test_*.py"
```
