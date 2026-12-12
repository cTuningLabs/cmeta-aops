---
name: use-test-places
description: Keep every test, build, benchmark, prompt experiment or scratch run of an AI session or a tool in the machine's test place, the same way on every machine - one folder <place>/<YYYYMMDD>/<HHMM>.<name>/ with its record cmeta-test.json (why, for which project / work item / AI conversation, what was validated, what went wrong, kept or not) - through the task test-session, or by hand with src/cmeta_tests.py on a machine without cMeta; prune it (90 days, a part of the drive) and record a result for good into a repository. Use before creating any test folder, sandbox, throwaway home or scratch file, and when asked to find, aggregate, clean or keep tests.
---

# use-test-places - one folder per test, the same on every machine

A machine declares **one test place** (`cx config set task --meta.test_session.place=<folder>`; `cxt test-session
--where` says it). Every test of that machine is a folder there:

```
<place>/<YYYYMMDD>/<HHMM>.<name>/                   the files of the test: scripts, outputs, clones, throwaway homes
<place>/<YYYYMMDD>/<HHMM>.<name>/cmeta-test.json    its record ("format": "cmeta-test/1")
<place>/<YYYYMMDD>/<HHMM>.<name>/cmeta-test.md      the same for a person
<place>/README.md                                   what the place is
<place>/cmeta-tests-pruned.jsonl                    a line for each entry the retention removed
```

The place is outside every repository (it grows freely and is never indexed or synced), so the record is what makes
an entry findable and comparable across machines: `find <place> -maxdepth 3 -name cmeta-test.json`.

## Making an entry - never a folder by hand beside it

```bash
cxt test-session --start --type=<name> --why="<the question>" [--for=<cRef>] [--title="..."] --print=sandbox
#   -> the folder; its record names the AI run by itself (CMETA_AI_RUN of run-ai: the project, the conversation)
cxt test-session --id=<YYYYMMDD/HHMM.name> --note="..." --validated+="<what held>" --went_wrong+="<what failed>"
cxt test-session --id=<id> --results.<key>=<value> --attach=<file>
cxt test-session --finish --id=<id> --status=passed|failed|partial|abandoned [--summary="..."]
```

- **One entry per test**, named by what it tests (`--type`): `1500.d350-test-places`, `1412.suite-15bae98`.
- **Everything of the test inside its folder**: copies of code, throwaway cMeta homes, pytest's `--basetemp`, logs.
- **`--validated+=` and `--went_wrong+=`** each add one line: say what held with its numbers ("1273 passed on
  Windows") and what failed, so the record answers later without the transcript.
- `cxt` is `cx task run`; `--print=export` gives the line that makes the entry the shell's session
  (`CMETA_TEST_SESSION`: every `cx program run` then attaches its provenance record to it).

## A machine without cMeta

`task/test-session/src/cmeta_tests.py` of cmeta-aops needs nothing but Python 3.8+; copy it there (or `cx host push`):

```bash
python cmeta_tests.py --place=~/cmeta-tests new <name> --why="..."           # prints the folder
python cmeta_tests.py --place=~/cmeta-tests finish <YYYYMMDD/HHMM.name> --status=failed --went_wrong="..."
python cmeta_tests.py --place=~/cmeta-tests list
python cmeta_tests.py --place=~/cmeta-tests prune --dry_run
python cmeta_tests.py --place=~/cmeta-tests convert --dry_run
python cmeta_tests.py --place=~/cmeta-tests where <an old folder name>
```

## Keeping and cleaning

- **Retention** (`cxt test-session --prune`, `--dry_run` to only list): an entry goes after `test_session.keep_days`
  (90), and the oldest finished first while the place holds more than `test_session.max_drive_percent` (30) of its
  drive. Never one marked keep, of today or yesterday, or running and younger than the days. Folders of another
  shape and entries without a record are listed, never removed. It asks (No by default); `--yes` only on the
  owner's word. Nothing runs in the background: a new entry says when the place needs a look.
- **Kept longer in the place:** `--keep` (for good) or `--keep_until=YYYY-MM-DD`.
- **Folders of before** (another shape: `<YYYYMMDD>-<topic>`, no date at all): `cxt test-session --convert`
  (`--dry_run` first; it asks, No by default) makes each an entry with a record of the status `converted`, never one
  that changed today or yesterday; a note that names an old path is answered by `cxt test-session --was=<old name>`
  (or `cmeta_tests.py where <old name>`), from `cmeta-tests-converted.jsonl`.
- **Kept for good, for reproducibility:** `--record=<repository>` (at the start or the finish) copies the finished
  entry into the experiment artifact `<YYYYMMDD>.test-session.<group>` of that repository (`--group`, else its
  type), folder `<HHMM>.<name>`, with a README.md made of the record when it has none. Tools' own folders (`.git`,
  venvs, `node_modules`) and files above `--record_max_mib` (20) are named in the record, not copied - put what a
  rerun needs (scripts, inputs, logs, results) in the folder, not only in a cache.

## Do not

- make test folders anywhere else (the home, a repository, a drive's root, `/tmp`), or a folder of the older shape
  (`<YYYYMMDD>-<topic>`) in the place - `--convert` turns those of before into entries;
- remove entries by hand or prune with `--yes` unasked; the ledger is the history;
- copy a large tree into a repository to keep it: `--record` copies the light part and names the rest.
