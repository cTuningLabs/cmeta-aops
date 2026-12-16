# test-session — a sandbox and a kept log for every test

Every real test, build or benchmark gets one dated place to work in and a record that
stays when the work is cleaned up, the same on every machine. All sessions live in two
cMeta artifacts of the `local` repository, a folder per day and a subfolder per session,
so a session adds no index entry (`--repo=<alias>` and `--artifact=<name>` for others):

```
tmp::cmeta-aops-test-sessions/20261002/0915.llama-drift/   sandbox: scripts, outputs, clones, venvs (deletable)
log::cmeta-aops-test-sessions/20261002/0915.llama-drift/   record (kept):
    session.md        what was done, by whom, results, costs
    session.json      the same as data
    attachments/      attached files
```

The session id is that path, `<YYYYMMDD>/<HHMM>.<type>` (local time; a second session of
the same type in the same minute gets `-2`; `20261002-0915.llama-drift` works too). The two
artifacts are made on first use. What cMeta builds and downloads still goes to its cache,
where the next test reuses it; the sandbox holds everything else a test creates.

## Commands

```bash
# Start: prints the sandbox and the log (--print=id|sandbox|log|json prints only that, last line)
cx task run test-session --start --type=llama-drift --title="llama.cpp release vs source" \
   [--cmd="cx program run llama-cpp cuda"] [--repos=<another repository>]

# While it runs: notes, results, files to keep
cx task run test-session --id=20261002/0915.llama-drift --note="CUDA release done"
cx task run test-session --id=20261002/0915.llama-drift --results.cuda_release_tps=<value> --results_file=bench.json
cx task run test-session --id=20261002/0915.llama-drift --attach=bench.txt,logs/*.log

# Finish: status (default passed), summary; removes a sandbox above 1 GiB unless --keep
cx task run test-session --finish --id=20261002/0915.llama-drift --status=passed --summary="<what was found>"

# List (the default action) and clean up
cx task run test-session [--list] [--date=20261002] [--type=llama-drift] [--status=failed] [--host=<name>]
cx task run test-session --prune [--days=7]   # sandboxes of finished sessions; the logs stay
cx task run test-session --prune --id=20261002/0915.llama-drift --all   # also one finished with --keep
```

Where the two artifacts are:

```bash
cx log find cmeta-aops-test-sessions        # the records
cx tmp find cmeta-aops-test-sessions        # the sandboxes
```

The id is also the first argument: `cx task run test-session 20261002/0915.llama-drift --note=...`.

## The session of a shell

`--start` also prints the line that makes the session the shell's current one, in the shell's
syntax (`--shell=bash|cmd|powershell`; `--print=export` prints only that line):

```bash
export CMETA_TEST_SESSION=20261002/0915.llama-drift      # cmd: set CMETA_TEST_SESSION=...   powershell: $env:CMETA_TEST_SESSION = "..."
```

With the variable set, every `cx program run` attaches its provenance record to the session
(`attachments/provenance--<program>--<build folder>--<HHMMSS>.json`, with a note) and runs with
`--provenance=strict` (the default everywhere since 0.61.1.1; the session made the difference before), so a
run whose explicit configuration was not honoured fails the test
([provenance.md](../../docs/cmeta-aops/provenance.md)). A remote test script exports the id of the
session it runs in. `--attach_as=<name>` stores a single attached file under another name.

Capturing the id in a script (the task banner comes first when `CMETA_VERBOSE` is on):

```bash
ID=$(cx task run test-session --start --type=build --print=id | tail -n 1 | tr -d '\r')   # bash
```
```bat
for /f "delims=" %i in ('cx task run test-session --start --type=build --print=id') do set ID=%i
```
```powershell
$ID = (cx task run test-session --start --type=build --print=id | Select-Object -Last 1).Trim()
```

## What a record holds

| Key | Content |
|---|---|
| `id`, `type`, `title`, `status` | `running` until finished, then `passed`, `failed`, or what `--status` says |
| `started`, `finished` | ISO times with the UTC offset |
| `host` | name, OS, release, architecture, CPUs, RAM, Python |
| `cmeta` | version, `CMETA_HOME`, the engine's path, and its branch and commit for a checkout |
| `repositories` | this repository and each `--repos`: branch, commit, changed tracked files |
| `agent` | from `CMETA_GENERATOR` (agent, model, effort), the Claude Code session (`CLAUDE_CODE_SESSION_ID`), or `--agent`, `--model`, `--effort`, `--session`; a session started with the default model gets its `model` at `--finish` from the transcript (the model that wrote the most output; `model_from: transcript`) |
| `command` | `--cmd` |
| `notes`, `results`, `attachments` | `--note`; `--results.<key>=<value>` and `--results_file`; `--attach` (files up to 20 MiB, `--attach_max_mib`) |
| `costs` | `wall_time_s`, `sandbox_mib`, `agent_usage`, `--tokens` (`agent_tokens`), `--cost_usd` (`agent_cost_usd`), `--costs.<key>=<value>` |

Numbers given on the command line are stored as numbers.

## The agent's costs

With a Claude Code session, finishing sums the tokens of the API requests that the
session and its subagents made while the test session was open, from the transcripts
under `~/.claude/projects` (or `CLAUDE_CONFIG_DIR`): requests, input, output,
cache-write and cache-read tokens, by model. That is all the agent's work in that time,
so a session that overlaps another counts the same tokens; `--skip_usage` leaves it out.

With prices configured (USD per million tokens), the cost is estimated too:

```bash
cx config set task --meta.test_session.prices.<model>.input=<price> \
                   --meta.test_session.prices.<model>.output=<price> \
                   --meta.test_session.prices.<model>.cache_write=<price> \
                   --meta.test_session.prices.<model>.cache_read=<price>
```

Without them, record what the agent reports (Claude Code: `/cost`) with `--cost_usd`.

## Remote machines

Run the session on the machine that does the work, so the sandbox is there, and pass
the agent explicitly (the variables stay on the local machine):

```bash
ssh <host> 'bash -lc "cx task run test-session --start --type=vllm-build --agent=\"Claude Code\" \
  --model=claude-opus-5-5 --effort=max --session=<id> --print=id"'
```

For the agent's costs, open a local session for the same work too; at the end attach the
remote `session.md` to it, so one local log holds the whole story.

## The test place of a machine (2026-12-12)

A machine may declare one folder for all its tests: then every new session is a folder there, the
same on every machine, that holds the test's files and its record. It grows as it needs, outside the
repositories, and it is kept and read without cMeta too.

```
<place>/<YYYYMMDD>/<HHMM>.<type>/                   the files of the test (the sandbox)
<place>/<YYYYMMDD>/<HHMM>.<type>/cmeta-test.json    its record: why, for what, how it went, kept or not
<place>/<YYYYMMDD>/<HHMM>.<type>/cmeta-test.md      the same for a person
<place>/README.md                                   what the place is (written once)
<place>/cmeta-tests-pruned.jsonl                    a line for each entry the retention removed
```

```bash
cx config set task --meta.test_session.place=X:/cmeta-tests    # once per machine (~/cmeta-tests ...)
cx task run test-session --where                                 # this machine's place and its limits

cx task run test-session --start --type=sign-in-page --why="the one sign-in form" [--for=<cRef>] [--record=<repo>]
cx task run test-session --id=<id> --validated+="1273 passed on Windows" --went_wrong+="the phone's checkbox wrapped"
cx task run test-session --id=<id> --keep                        # kept for good (--keep_until=2027-01-31; =no takes it off)
cx task run test-session --finish --id=<id> --status=passed|failed|partial|abandoned [--record=<repository>]

cx task run test-session --prune --dry_run                       # what the retention would remove, and why
cx task run test-session --prune                                 # the same, then asks (No by default); --yes for a script

cx task run test-session --convert --dry_run                     # the folders of before that would become entries
cx task run test-session --convert                               # the same, then asks (No by default); --yes for a script
cx task run test-session --convert --recent                      # the folders changed today or yesterday too
cx task run test-session --was=20261207-g5k-a100                 # where a converted folder is now
```

- **The record** (`cmeta-test.json`, `"format": "cmeta-test/1"`) holds what a record of the two
  artifacts holds (the host, cMeta, the repositories, the agent, the notes, the results, the costs)
  and `why`, `for` (`ai_run`: the project, the conversation and the run of run-ai, taken from
  `CMETA_AI_RUN` by itself; `refs`: what `--for` names), `validated` and `went_wrong` (lists: each
  `+=` adds one), `status`, `keep` (false, true, or a date) and `recorded_to`.
- **The retention** (`--prune`): an entry goes when it is older than `test_session.keep_days` (90),
  then, the oldest finished first, while the place holds more than `test_session.max_drive_percent`
  (30) of its drive. Never an entry marked keep, one of today or yesterday, or one that is running
  and younger than the days; a folder of another shape and an entry without `cmeta-test.json` are
  listed and never removed. Nothing runs in the background: a new session says when the place needs
  a look.
- **Kept for good** (`--record=<repository>`, at the start or the finish): the finished session is
  copied into the experiment artifact `<YYYYMMDD>.test-session.<group>` of that repository (`--group`,
  else its type; made on first use) as the folder `<HHMM>.<type>`, with a `README.md` made of the
  record when it has none. A tool's own folders (`.git`, `node_modules`, venvs ...) and files larger
  than `test_session.record_max_mib` (20; 0 - no limit) are named in the record, not copied.
- **The sessions of before** - in the two artifacts - are still found by their id, listed, and
  pruned with `--prune --old`; a machine without a place keeps working as before.
- **The folders of before in the place** (`--convert`): `<YYYYMMDD>-<topic>` becomes `<YYYYMMDD>/<HHMM>.<topic>` (the
  time the folder was made; `0000` when it was made on another day), a folder without a date goes to the day and time
  it was made, and each gets a record of the status `converted` (one it held already keeps what it says); an entry
  without a record gets one. Never a folder that changed today or yesterday (down to three levels: a session may be
  using it), a file or a link - those are listed and left; a move is a rename within the place, the folder whole or
  not at all. `--recent` takes the folders changed today or yesterday too: said by who knows that no session works
  in them (a note that names an old path still finds the new one with `--was`). `cmeta-tests-converted.jsonl` keeps a line for each, and `--was=<an old name or path>` answers a note
  that names the old place. The retention treats a converted entry as any other.
- **Without cMeta:** `src/cmeta_tests.py` needs nothing but Python 3.8 or newer:

```bash
python cmeta_tests.py --place=~/cmeta-tests new <name> --why="..."      # prints the folder
python cmeta_tests.py --place=~/cmeta-tests finish <YYYYMMDD/HHMM.name> --status=failed --went_wrong="..."
python cmeta_tests.py --place=~/cmeta-tests list
python cmeta_tests.py --place=~/cmeta-tests prune [--days=90] [--percent=30] [--dry_run] [--yes]
python cmeta_tests.py --place=~/cmeta-tests convert [--dry_run] [--yes] [--recent]
python cmeta_tests.py --place=~/cmeta-tests where <an old name>
```

## Configuration

```bash
cx config set task --meta.test_session.place=X:/cmeta-tests   # this machine's test place (above)
cx config set task --meta.test_session.keep_days=90           # the test place: entries go after 90 days ...
cx config set task --meta.test_session.max_drive_percent=30   # ... and while it holds more than 30% of its drive
cx config set task --meta.test_session.max_keep_mib=4096   # finish keeps sandboxes up to 4 GiB
cx config set task --meta.test_session.repo=<alias>        # another repository than local
cx config show task
```

## Sessions kept as folders before 0.42.0

Earlier versions kept the sessions in `<CMETA_HOME>/tmp/cmeta-tests-<YYYYMMDD>/` and
`<CMETA_HOME>/log/cmeta-tests-<YYYYMMDD>/`. This turns them into artifacts (moving the
sandboxes that are still there, and the attachments) and, with `--remove_old`, removes the
old folders:

```bash
cx task run test-session --migrate [--from=<another CMETA_HOME>] [--remove_old]
```
