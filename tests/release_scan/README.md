# Release scan

The scan answers one question: which previously observed contracts, answers or fixture effects changed between
`master` and a pull request, and which comparisons could not be completed. It starts a real 1C:EDT with each of the
two builds of the plugin, loads the same small 1C configuration, makes the same reading calls and compares what came
back.

It does not know what a right answer is: that is what the e2e suite (`tests/e2e`) checks. The scan holds no expected
answers. It is advisory everywhere: a finding is a warning and a YAML file, never a red check.

## What is compared

Everything a build says falls into one of three classes.

**Compared.** A difference here is a finding, once it is confirmed (see below).

- The contract, from every page of `tools/list`: a tool or a parameter that is gone, a parameter that became required
  or came as required, a type or an enum value that a parameter no longer takes. Any other change of a schema or of
  the annotations is reported as `changed` with a pointer to the place.
- How every call of `probes.json` ends: an answer, a refusal, a JSON-RPC error, an answer that breaks its own output
  schema, an answer that cannot be read, no answer, no connection.
- The `structuredContent` of an answer: its keys, the type and the value of every field, the items of its arrays. The
  items of an array of objects are told apart by the fields the probe names as their `identity`; the order of an array
  is compared where the probe names it `ordered`.
- The kinds of the elements of `content` (a text, an image, a resource), in their order.
- What the calls leave behind: a file written, changed or removed in the two projects of the fixture or in the folder
  of its files, an error of the plugin in the EDT log.
- Whether EDT and the server start and the two projects load.

**Left out by the probe, with a reason.** `probes.json` may name a field `volatile`, an array `unordered`, a text
`unordered_text`, or leave what is not compared in an answer out altogether (`unread.ignored`). Each of these needs a
reason in the file; the catalogue is refused without one.

**Not assessed.** Nothing here is ever a finding; a change is named under `not_assessed` so that a reader can look.

- The text of an answer: sentences, lists, Markdown tables, code.
- Wording inside `structuredContent`: a string under a key such as `message` or `hint`, or at a place the probe names
  `unjudged`.
- An array of objects for which the probe names no identity.
- What the new build has on top of the base: a tool, an optional parameter, a key, an item, an element of `content`.
- Descriptions and titles in `tools/list`.

## How a difference becomes a finding

Each build is observed in attempts. An attempt is a new EDT on a new workspace with a new copy of the fixture, and
every probe of the catalogue asked once. An attempt that fails is repeated once, and only a complete attempt is
compared; the answers of a failed attempt are not used.

What differs between the base and the new build is reported only when a second observation of each shows the very
same difference: base, build, base, build. Otherwise the probe goes to `not_checked` with the reason: the base differs
from itself (`unstable-on-base`), the new build differs from itself (`not-repeated`), or one of them could not be
observed again (`not-confirmed`). A change of the contract needs no confirmation: `tools/list` does not depend on the
workspace.

On a push to `master` the observation of the build is kept. A pull request on top of that commit uses it as the first
observation of the base, if it was made the same way: the same scanner, catalogue, fixture and e2e harness, the same
EDT and its bundles, the same Java and runner image. The base is then started only to confirm a difference. When the
kept observation cannot be used, the base build is scanned instead.

## In CI

- **On a pull request.** The `scan` job of *E2E 2026.2* (`.github/workflows/e2e-tests.yml`, input `scan`) runs next to
  the shards, on the same plugin build and the same cached EDT base. It compares the build of the merge commit with
  the `master` commit the pull request is merged onto.
- **On a push to `master`.** The same job keeps the observation for those pull requests (artifact
  `release-scan-baseline`, for 14 days).
- **By hand, while a release is being prepared.** The *Release scan* workflow, *Run workflow*
  (`.github/workflows/release-scan.yml`). Both builds are named: a release (`X.Y.Z`) or `master`.

The job reads the repository and the artifacts of the `master` run, and writes nothing. No step of it can fail a
check: whatever happens, the outcome is a warning annotation, the step summary and `result.yaml` in the `release-scan`
artifact. The result says `incomplete` before anything is set up, so a job that was cancelled or ran out of time does
not pass for a clean one.

The scanner's own tests run in that job, and in a job of the *Build* workflow that cannot fail. A scanner that fails
them makes the result `incomplete` (`scanner-tests-failed`) and stops nobody. One check does gate a pull request, with
the e2e runner tests: every workflow that calls the e2e gate must grant what the scan job asks for, or it would not
start at all.

## The result

`result.yaml` is one file, also shown in the step summary. Every value in it is JSON, so any YAML reader takes it.

```yaml
# Release scan: tests/release_scan/README.md
scan: {"base": "5d1c0e7", "head": "9a3f2b4", "result": "problems", "built": "c07be11", "run": "4711-1", "baseline": "kept", "attempts": 4}
broken:
  - {"id": "list_modules.limit", "tool": "list_modules", "expected": "answer", "actual": "refusal", "code": "outcome-changed"}
  - {"id": "validate_query.queryText", "tool": "validate_query", "code": "value-changed", "field": "/errorCount", "count": 1}
lost_fields:
  - {"tool": "validate_query", "field": "/issues", "code": "row-lost", "id": "validate_query.queryText", "lost": 1, "added": 0}
contract_changes:
  - {"tool": "list_modules", "param": "nameFilter", "change": "parameter-removed"}
not_checked:
  - {"code": "not-repeated", "tool": "get_event_log", "count": 2, "id": "get_event_log.severity"}
not_assessed:
  - {"code": "changed", "tool": "get_tool_guide", "part": "text", "count": 3, "id": "get_tool_guide.mode"}
  - {"code": "retried", "side": "head", "reason": "no-answer", "tool": "get_project_errors", "id": "get_project_errors.objects"}
coverage: {"probes": 338, "data": 102, "outcome_only": 236, "unobserved": 0, "not_offered": 0, "not_compared": 0}
complete: true
```

| `result` | Meaning | Exit code of `scan.py` |
|---|---|---|
| `clean` | everything was compared, and the first three lists and `not_checked` are empty | 0 |
| `recorded` | a push to `master`: nothing to compare with, the observation is kept | 0 |
| `problems` | there is a row under `broken`, `lost_fields` or `contract_changes`, whatever else could not be checked | 1 |
| `incomplete` | no such row, but something could not be compared or confirmed: `not_checked` says what | 3 |
| | the scanner itself failed (the result is `incomplete`), or a wrong option | 4 |

`ci.py finish`, the last step of a job, always ends with 0. It warns for every result but `clean` and `recorded`.

How to read the file:

- **`scan`.** `base` and `head` are the commits or versions compared. For a pull request `head` is its own commit and
  `built` the merge commit that was built. `run` repeats the name the workflow gave the run: a file of another run is
  not taken for this one. `baseline` says whether the first observation of the base was `kept` from the `master` run
  or the base was `rescanned`. `attempts` is how many attempts the run made.
- **`broken`, `lost_fields`, `contract_changes`.** The findings: each row is one confirmed difference and says which
  by its `code`. `id` is the probe in `probes.json`, `field` a JSON Pointer into `structuredContent`, with `*` for
  every item of an array. A row of the contract has `change` for its code, `param` for the parameter and `pointer`
  for a place in the entry of the tool.
- **`not_checked`.** What could not be compared or confirmed, or why the whole run could not be.
- **`not_assessed`.** What changed where nothing is compared. These rows never change `result` and give no warning.
- **`coverage`.** Where each probe of the catalogue was counted: `data` (its structured content was compared),
  `outcome_only` (only how the call ended), `unobserved` (it holds an array that is not compared item by item),
  `not_offered` (a build does not have the tool or a parameter of the probe, or may not be asked that),
  `not_compared` (one of the builds has no record of it; all of them, when the run stopped before the comparison).
  The five add up to `probes`.
- **`complete: true`** is the last line. A file without it was cut short, and is read as `incomplete`.

Rows under `not_checked` and `not_assessed` are merged: one row stands for all probes of one tool with the same code,
side, reason and part. It carries the `id` of the first of them in the catalogue and, when they are several, their
number as `count`. In a `value-changed` row `count` is the number of places where the value differs; in a `not-reached`
row it is the number of probes the last attempt left without an answer. A `retried` row is never merged: each is one
attempt that failed once and was repeated, and the step summary has a line for each.

The file holds words of a closed list, probe ids and tool names of the catalogue, names of tools and properties from
`tools/list` that have the form of a name, numbers, digests and the commits or versions the run was given, and
nothing else: no answers, paths, exception texts or log lines. A key of an answer that neither the catalogue nor a
schema of the build names is written as `~` and its digest. The same goes for the job log, the step summary and the
kept observation (`scanner/publish.py`, `scanner/record.py`, `scanner/contract.py`). To see what stands behind a row,
run the scan on your machine with `--evidence`.

## Codes

Under `broken`:

| Code | Meaning |
|---|---|
| `outcome-changed` | the call, or the start of EDT, ends another way: `expected` is the base, `actual` the new build |
| `shape-changed` | `content` no longer holds the elements it held, in their order |
| `type-changed` | a field has another JSON type: `expected` and `actual` |
| `value-changed` | a field has another value |
| `order-changed` | the items of an `ordered` array come in another order |
| `files-written` | the calls of the new build changed the files of the two projects or of the fixture, those of the base did not |
| `error-logged` | the plugin logged an error that the base did not; `signature` is the digest of the error |

Under `lost_fields`:

| Code | Meaning |
|---|---|
| `key-lost` | a key is gone |
| `row-lost` | items of an array are gone: `lost` of them, with `added` new ones |

Under `contract_changes` (the key is `change`):

| Code | Meaning |
|---|---|
| `tool-removed` | a tool is gone |
| `parameter-removed` | a parameter is gone |
| `required-parameter-added` | a new parameter is required |
| `parameter-became-required` | a parameter that was optional is required |
| `type-removed` | a parameter no longer takes a type it took |
| `enum-value-removed` | a parameter no longer takes a value of its enum |
| `changed` | any other change, with a `pointer` to its place in the entry of the tool |

Under `not_assessed`:

| Code | Meaning |
|---|---|
| `changed` | something differs in a `part` that is not compared |
| `added` | the new build has more in a `part` |
| `retried` | an attempt of `side` failed once for `reason` and its repeat was complete |

`part` is one of `text` (the text of an answer), `prose` (wording inside `structuredContent`), `layout` (a binary body
of `content`), `rest` (anything else that is not compared, an array without identity included), `structured`,
`content`, `contract`, `files` and `log`.

Under `not_checked`, when the run could not be set up or was stopped:

| Code | Meaning |
|---|---|
| `not-finished` | the job ended before the scan wrote its result |
| `scanner-tests-failed` | the scanner failed its own tests: its result proves nothing |
| `build-not-found` | a build is neither a release version nor a p2 folder nor a zip |
| `release-not-downloaded` | a published release could not be downloaded |
| `release-checksum-mismatch` | a downloaded release is not the one its `SHA256SUMS` lists |
| `edt-not-given` | there is no EDT to run: none was given, and the scan cannot install one on this machine |
| `edt-not-installed` | EDT could not be downloaded or installed |
| `edt-not-supported` | the EDT is of a line the scan knows no update site of |
| `plugin-not-installed` | a build could not be installed into its copy of EDT |
| `baseline-missing` | no kept observation can be used, and there is no build of the base to scan |
| `bundles-mismatch` | the two builds ran in copies of EDT made of different bundles |
| `time-budget` | the time of the run is over, or too short for one more attempt |
| `workspace-busy` | the folder or the port of the attempts is taken |
| `not-our-server` | the server that answers is not the one the scan started: nothing is imported, nothing is asked |
| `call-not-read-only` | a call of the scan itself is not a read by the tools of the build |
| `scanner-failed` | the scanner itself broke: a failure of its code, not of a build |

Under `not_checked`, for a probe or a side:

| Code | Meaning |
|---|---|
| `not-reached` | `side` has no complete attempt: both failed, the last one for `reason` with `count` probes unanswered |
| `not-confirmed` | a difference was seen, but `side` could not be observed again for `reason` |
| `unstable-on-base` | a difference was seen, but the base differs from itself |
| `not-repeated` | a difference was seen, but the new build did not show it again |
| `server-not-ready` | the server of `side` said twice that the workspace was not ready for this probe |
| `schema-not-supported` | the e2e harness cannot check the answer of `side` against the output schema of the tool |

`expected`, `actual` and `reason` take words of closed lists. How a call ends: `answer`, `refusal`, `protocol-error`,
`schema-violation`, `malformed`, `no-answer`, `no-connection`, `not-offered`. How a start ends: `started`,
`server-not-started`, `tools-list-failed`, `fixture-not-loaded`, `fixture-not-settled`. A JSON type: `null`,
`boolean`, `number`, `string`, `object`, `array`. A `reason` is one of the failures among these or a code of
`not_checked`. The pseudo-probes `$start`, `$files` and `$log` stand for the start of an attempt, the files of the
two projects and of the fixture, and the EDT log.

## On your machine

Python 3.9 or newer, standard library only.

```text
python tests/release_scan/scan.py --edt <EDT folder> --head 2.34.1 --base 2.33.1
python tests/release_scan/scan.py --edt <EDT folder> --head <p2 folder or zip> --base <another one> --evidence <folder>
python tests/release_scan/scan.py --help
```

The result is written to `tests/release_scan/results/result.yaml` (`--out`). The plugin is installed into a copy of
EDT under `tests/release_scan/cache`, never into the given folder. EDT runs on a workspace and a home folder of its
own in the folder for temporary files, and on port 18765. On Linux x86_64 `--edt` can be left out when `--java` names
a JDK 25: the scan then installs EDT from the public update site `edt.1c.ru`, with no account.

`--evidence` keeps what every attempt wrote: `<folder>/<attempt>-<base or head>/` with the log of EDT and the log and
the lines of the observer. They are not filtered; do not publish them. The workflows never pass this option.

Before a finding on your machine is taken for a change, scan the build against itself: the result must be `clean`.

## What the scan may do

- It calls a tool only when the build itself declares the tool read-only, or when the e2e suite or the scan's own
  closed table names the arguments that make the call a read. When a pull request is scanned, the same must hold by
  the tools of the base build, which the pull request cannot change. The only write is the import of its two projects
  into its own workspace.
- Before that it makes the server write a token into its log and looks for the token in the log of its own workspace,
  so the calls cannot reach another EDT.
- EDT is started without `EDT_MCP_DESTRUCTIVE_CONSENT` and without any token of the job.

## What the scan does not do

- No writes, no mutations, no infobase, no launches, no Git probes, no invented arguments.
- No expected answers and no predicates: it compares two builds and nothing else.
- It does not read the text of an answer: sentences, lists, Markdown tables, code.
- No raw diff, no HTML, no map of the Java sources, no drafts of issues. Attempts are never merged, and the records of
  a failed attempt are not used.
- It never runs two builds in one EDT, and has no MCP client of its own: it calls through `tests/e2e/harness.py`.
- No substitutions, templates or regular expressions for values that change from run to run: the probe names such a
  field `volatile` and such a text `unread.ignored`, both with a reason.
- The catalogue is not tied to the golden files of the e2e suite.
- It is not part of `release.yml`, does not run on EDT 2027.1 or with LanguageTool, writes no comment to a pull
  request, asks for no write permission and never turns a check red.
- It does not compare `initialize`.

## Known limits

- A defect that `master` already has is not a finding.
- What is wrong in both builds in the same way is not seen; the e2e suite checks what an answer must hold.
- The text of an answer, Markdown tables included, is not read: a change in it names the probe under `not_assessed`
  and is not a finding. For an answer without `structuredContent` the scan compares how the call ended.
- What the new build holds on top of the baseline (a tool, an optional parameter, a key, an item) is named under
  `not_assessed`; an extra wrong item is not a finding.
- JSON is compared as the e2e harness parses it: a repeated key keeps its last value, `1.0` and `1.00` are one
  number.
- A change that shows only in some starts of EDT is not seen when the first attempt happens to equal the baseline.
  The scan does not make an unstable answer stable: it names it `not-repeated`.
- An attempt that fails (EDT or the server does not start, the fixture does not load, a call gets no answer, the
  server stops) is repeated once. A failure that happens in one attempt of two is named under `not_assessed` and is
  not a finding, even when the pull request introduced it. When the repeat fails too, nothing of that side is
  compared, and the result says which side, why and how many probes were not reached. A build that fails in a
  different place each time is `incomplete`, not a finding.
- A field the probe names as volatile is compared by presence and type only. A field that is sometimes `null` cannot
  be named volatile: its probe is left out.
- An array of objects for which the probe names no identity is not compared item by item: a change in it is named
  under `not_assessed`. Items that share one identity are compared by their number only.
- A probe whose first answer equals the baseline is not looked at again: instability the pull request did not
  introduce is not reported.
- A contract change outside the six named kinds is reported as `changed` with a pointer; the scan does not judge
  whether it breaks a client.
- A text that names a version or a time differs in every scan; its probe carries `unread.ignored` with a reason.
- A string, or a string item of an array, under a key named `message`, `hint`, `note`, `report`, `help`, `error`,
  `reason`, `warning` or `description`, or under the same name with a final `s`, is wording: a change in it is named
  under `not_assessed`, unless the probe asks for an exact comparison.
- Files are watched in the two projects of the fixture and in the folder of its files, as they are before the probes
  and after them: what a call writes anywhere else, the `.metadata` of the workspace included, or writes and takes
  back, is not seen.

## Files

| File | What it is |
|---|---|
| `scan.py` | the run: the attempts, the comparison, the confirmation, the result |
| `observe.py` | asks one EDT every probe, through `tests/e2e/harness.py`; a process of its own |
| `probes.json` | the calls and how the answer to each is compared, as data |
| `ci.py` | begins and finishes the result in a workflow |
| `scanner/catalogue.py` | reads `probes.json` and refuses what it does not know |
| `scanner/record.py` | the record of one answer: digests, numbers and words, never a value |
| `scanner/compare.py`, `scanner/contract.py` | compare two records of a probe; two entries of `tools/list` |
| `scanner/collect.py` | one attempt: starts EDT and `observe.py`, stops both when they hang |
| `scanner/publish.py` | writes and reads the result: the lists of what may be written |
| `scanner/edt.py`, `scanner/release.py`, `scanner/limits.py` | starting EDT; the builds and the EDT they run in; the waits |
| `scanner/fixture.py`, `scanner/fixture.sha256` | the reference configuration and the list of its files |
| `fake_edt/1cedt` | a stand-in for the EDT launcher, for the tests |

To add a call, add an entry to `probes.json`: an `id`, the `tool` and its `args`, and no expected answer. Under
`json` a probe may name the `identity` of its arrays, the arrays that are `ordered` or `unordered`, and the fields
that are `volatile`, `unjudged` or `exact`; `scanner/catalogue.py` explains each. Then scan a build against itself: the
result must be `clean`, with no row in any list.

A change to the scanner, the catalogue, the fixture or the e2e harness makes kept observations unusable, and the base
build is scanned again until `master` keeps a new one. After a deliberate change of the fixture run
`python tests/release_scan/scanner/fixture.py`.

```text
python -m unittest discover -s tests/release_scan -p "test_*.py"
```

The tests that run a whole scan use `fake_edt/1cedt`, a script; they are skipped on Windows, where a script is not a
launcher. `test_reach.py` keeps three lists in step: every code has a test that reaches it, every rule of the
comparison has one test, and every word the scan can write is in `scanner/publish.py`.
