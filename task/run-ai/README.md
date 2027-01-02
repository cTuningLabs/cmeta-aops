# `task::run-ai` - one front door to the coding-agent harnesses, with the memory, skills and conversations kept in the project

`run-ai` runs a coding agent **on a cMeta artifact** through a **harness** (`--harness`: the CLI that runs the model -
Claude Code by default; Codex, OpenCode, OpenClaw, Google's Antigravity CLI and Gemini CLI, Nous Research's Hermes
Agent, or any `run-<harness>` task), and keeps
everything the agent learns and produces inside that artifact, in a folder named `!AI`: the memory, the skills, the
logs, the token use and the **conversations**. A run continues where the last one stopped, with any harness and any
model; `--new` starts afresh. The knowledge travels with the project - another folder, another machine, an archive -
with no path in the way and nothing to install in the user's home.

```bash
cxt run-ai                                           # continue the latest conversation of the project around the cwd, interactively
cxai                                                 # the same, shorter (cMeta 0.37.6+): cxai = cx task run run-ai; ucxai puts a bare --home first
cxt run-ai -l                                        # a fresh dated scratch workspace in the local log artifact
cxt run-ai -l="quick question"                       # label its directory YYYYMMDD-HHMM.quick question
cxt run-ai -l="quick question" --prompt="Explain this idea"    # optional label and prompt are separate
cxt run-ai "one prompt"                              # one more turn of that conversation, then exit
cxt run-ai --new "a fresh start"                     # a new conversation (the memory and the skills stay)
cxt run-ai --conversations                           # the conversations of the project: id, title, and each run with its
                                                     # harness, model and effort (short: --cs)
cxt run-ai --conversation=20261004-18 -i             # continue a given one (id or prefix)
cxt run-ai --harness=codex --model=gpt-6.1-sol,high  # the same conversation with codex: the transcript is handed over
cxt run-ai --cx "..."                                # --harness=codex in short
cxt run-ai --harness -i                              # a bare --harness: the harnesses of this machine listed, one chosen
                                                     # (Enter: the project's last; nobody to ask: as without the flag)
cxt run-ai --project="project::my-app" -i            # the project named explicitly (category::artifact)
cxt run-ai --project=. "..."                         # the current directory itself, no artifact detection
cxt run-ai --harness=claude --model=claude-opus-5-5,high "..."     # or --model=claude-opus-5-5 --effort=high
cxt run-ai --harness=codex --list_models             # the models and efforts of a harness, one --model=<model>,<effort> line each
cxt run-ai --list_models                             # the same for every harness, compact
cxt run-ai --harness=antigravity "..."               # Google's agy (also --harness=agy); sign in once with "cx tool run agy"
cxt run-ai --harness=gemini "..."                    # Gemini CLI: a Code Assist Standard/Enterprise licence or an API key
cxt run-ai --harness=hermes --model=anthropic/claude-sonnet-4.6,high "..."   # Hermes Agent; connect a provider once with "cx tool run hermes -- model"
cxt run-ai --context="organization::my-org" "..."    # read one more artifact's memory and skills for this run
cxt run-ai --dry_run                                 # the project, its !AI, the context, the conversation and the command - nothing runs
cxt run-ai -w "..."                                  # no questions, write anywhere (--write=all); --write=project|none|ask; the config sets the default
cxt run-ai --pending                                 # the changes staged for the artifacts this project uses
cxt run-ai --apply_pending                           # show each of them and apply it on your word
cxt run-ai --info                                    # every flag of this task, one line each
cxt run-ai --send="..." --to=<UID or cRef>           # a message typed into the live run of another project (Windows)
cxt import-ai --project="project::my-app" --plan=import-plan.yaml   # bring memories and skills into a project's !AI
```

The prompt is the first argument, `--prompt="..."`, or the text of `--prompt_file=<file>` (the file first, then
`--prompt`). **A prompt that contains `=` goes through `--prompt=`**: cMeta's command line reads a bare argument with
an `=` in it as a parameter (`key=value`), so `cxt run-ai "set x=1 in the config"` is not taken as a prompt, while
`cxt run-ai --prompt="set x=1 in the config"` is. Without a prompt the run is an interactive session.

## Help from the command line

```bash
cxt run-ai --info       # the flags of this task: its run() signature with a comment per flag; nothing runs
cxt run-ai --help       # (or -h) the flags every cMeta command takes: -v, -q, -j, --repro, --dump, --home, --debug, ...
cx task --help          # the commands of the task category (run, use) and the common ones (find, list, info, ...)
cx task find run-ai     # the folder of the task: this README is in it
```

`cxt <task>` is short for `cx task run <task>`, and `--info` works for every task. The switches of the task engine
itself (`--update`, `--new`, `--clean`, `--cache_repo`, `--use.<key>.<param>`) are in `docs/cmeta-aops/task-engine.md`
of cmeta-aops. The read-only views of this task: `--dry_run`, `--conversations`, `--pending`, `--list_models`.

## The project

| Given | The project is |
|---|---|
| `--project=<cref>` | that artifact: `category::artifact`, alias or `alias,UID` on either side; it must resolve to exactly one |
| nothing, and an existing `!AI` nearby | the nearest directory containing `!AI`, searching from the current directory upwards within the detected cMeta artifact (or up to a repository boundary) |
| nothing, and no existing workspace | the cMeta artifact the current directory is in - any folder inside it; the detection behind `cx . <command>`, which knows the plugged repositories (a nested artifact wins: the innermost folder with a `_cmeta.*`) |
| nothing, and no artifact | the current directory itself |
| `--project=.` | the current directory itself, no detection |
| `-l` / `--log_project` | a new dated scratch workspace under `log::local:task-run-ai` in the active cMeta home |
| `-l="quick question"` | the same, with the directory suffix `.quick question` |

The task engine changes into the project folder for the agent's task (its `path` control parameter) and comes back
afterwards, so the agent works in the artifact's root and finds the project's own `CLAUDE.md` or `AGENTS.md`, exactly
as if it had been started there. A plain `claude` or `codex` started in a folder never detects artifacts: only
`run-ai` does.

### Scratch sessions and new folders outside cMeta

Use `cxt run-ai -l` for a quick session that keeps its files away from the launch directory. The first use
creates a `task-run-ai` artifact in the active home's local `log` category. Each invocation makes a workspace
`YYYYMMDD-HHMM`, or `YYYYMMDD-HHMM.quick question` with `-l="quick question"`. The value after `=` is the
directory label; use `--prompt="..."` separately for a one-prompt run. `--log_project` is the long form.

Spaces in labels are retained. Characters invalid in portable filenames are replaced with underscores;
leading/trailing spaces and periods are trimmed and labels are limited to 80 characters. If a name already
exists, `-2`, `-3`, etc. are appended. The agent works in that workspace and keeps its memory, skills, logs
and conversations in its `!AI`. The resolved workspace and `!AI` paths are printed at startup, and the workspace
path is printed again after the agent finishes. Records remain until explicitly cleaned.

To continue a scratch session, enter its printed directory (or a subdirectory) and run `cxt run-ai`.
Its existing `!AI` identifies the workspace automatically, so it resumes that workspace's latest conversation
without a question or another flag. Ordinary folders with an existing `!AI` work the same way. Detection does
not cross a known cMeta artifact boundary or climb above a repository root; an explicit `--project` still wins.
If `--ai_dir` names a different relative state folder, that name is used for workspace detection.
A fresh `-l` invocation always creates another workspace;
do not combine it with `--project` or `--conversation` / `--resume`. `--dry_run` prints a proposed workspace
without creating it or the log artifact. With `--on=<host>`, it is made in that host's active cMeta home.

Without `-l`, a first real run in a directory outside any cMeta repository prints the directory and the new
`!AI` path and asks `Continue? [Y/n]`. Enter or `y` proceeds; declining creates no `!AI`. `-q` proceeds without
asking, preserving unattended usage. A closed input without `-q` gives an error naming `-q` and `-l`. Existing
`!AI` folders, cMeta projects, login/model-list commands and read-only views do not get this new question.

## `!AI/` - what the project keeps

```
<project>/!AI/
    memory/MEMORY.md                   the index the agent loads first
    memory/<name>.md                   one file per memory, as the agent writes it
    skills/<name>/SKILL.md             the project's skills (import-ai brings them; claude loads them as a plugin)
    skills/.sources.json               where import-ai copied each skill from (run-ai warns when a copy and its source went apart)
    .claude-plugin/plugin.json         the manifest that makes !AI a claude plugin (written by run-ai or import-ai)
    log/<stamp>.<harness>.run.md       how this run was made: harness, task, project, model, effort, conversation, session, flags, result
    log/<stamp>.<harness>.output.txt   the agent's output (the header names the prompt and the command)
    log/<stamp>.<harness>.stats.json   token use and cost (one-prompt runs)
    log/<stamp>.claude.settings.json   the settings file given to claude for this run (the memory folder)
    log/<stamp>.<harness>.context.md   what the agent was told first: the orientation and the context (other artifacts' memory and skills)
    log/<stamp>.<harness>.prompt.md    the prompt, when it was too long for a command line argument (an interactive session; opencode and
                                       openclaw always): the harness is asked to read it first, then goes on as before
    log/<id>.conversation.json         a conversation: its runs and, per harness, the native session it continues
    log/<id>.transcript.md             the whole conversation, re-exported from the harnesses' own stores after every run
    log/<id>.summary.md                its summary, written on request (--summarize) and read first at a hand-over
    log/<stamp>.running                while a run lives: its conversation, harness, host and pid, and the folders it may write
                                       (areas) - a run of the project on another machine sees it once the sync carried it, and a
                                       two-way sync leaves those folders out meanwhile (the section "Several machines")
    log/<stamp>.import.md              what import-ai brought in, from where
    log/<stamp>.apply_pending.md       what --apply_pending applied to the artifacts this project uses
    log/<stamp>.applied.json           what was applied to THIS artifact from a project that uses it (or kept by the guard)
    pending/<alias>--<UID>/            changes proposed for an artifact this project uses, until --apply_pending (below)
    sessions/<harness>/                a copy of each native session of Claude Code and Codex, under the unique name the harness
                                       gave it: made after a run, put back where the harness looks before a resume elsewhere
    codex/                             only with --codex_state=project, or left by runs before 2026-11-17: Codex's SQLite state
                                       (read for those sessions, not written by default - "Codex's own state" below)
```

The folders are created on the first real run; `--dry_run` creates nothing. `--no_log` creates no folder either:
`log/` is left out, and a `memory/` that does not exist yet is not made (the settings file then goes to the temp
directory, no conversation is recorded or continued, and outside cMeta the run does not ask before it starts, since
it makes nothing; a harness that writes a memory makes `memory/` by that write). `--record_prompt`
keeps the text submitted to the harness as `log/<stamp>.<harness>.prompt.md` and answers with `prompt_file` - for a
caller that wants the exact prompt beside the run record without carrying it in every result.

## Conversations: continue by default, `--new`, `--conversation`, the transcript

A **conversation** is a thread of runs on one project. Without a flag, a run continues the conversation with the
latest activity; `--new` starts another; `--conversation=<id or prefix>` picks one (`--resume=` is the same flag);
`--conversations` lists them. The id is the stamp of the first run (`20261004-181659`; a run started within the
same second as another of the same project gets `-2`, `-3`, ...: the stamp is reserved with an exclusive
`log/<stamp>.lock`, removed once the run record holds it).

Each harness keeps its own **native session** for a conversation, and `run-ai` remembers it in
`!AI/log/<id>.conversation.json`:

| Harness | New session | Continue | The id comes from |
|---|---|---|---|
| `claude` | `--session-id <uuid>` (run-ai chooses it) and `--name "run-ai <id> <project>"` | `--resume <uuid>` | run-ai |
| `codex` | - | `run-codex --resume=<id>` -> `codex resume <id>` (interactive) / `codex exec resume <id> -` (one prompt) | the `thread.started` event, else `state_*.sqlite` (the newest thread of the folder) in Codex's store - `CODEX_HOME`, as every harness keeps its own (`--codex_state=project`: the project's `!AI/codex`, `CODEX_SQLITE_HOME`); the rollout file is in `CODEX_HOME` and, as a copy, in `!AI/sessions/codex` |
| `antigravity` (`agy`) | - | `--conversation <id>` | the `result` event's `conversation_id`, else `~/.gemini/antigravity-cli/cache/last_conversations.json` (the folder's entry), else the newest `conversations/*.db` |
| `opencode` | - | `--session <id>` | `~/.local/share/opencode/opencode.db` (the newest session of the folder) |
| `openclaw` | `--session-id <uuid>` (run-ai chooses it); the terminal UI: `--session agent:main:explicit:<uuid>` | `--session-id <uuid>`; the UI: `--session <key>` | run-ai; for a new session of the UI, OpenClaw's `sessions.json` (the id it filed the key under) |
| `gemini` | `--session-id <uuid>` (run-ai chooses it) | `--resume <uuid>` (a session of the project folder) | run-ai |
| `hermes` | - | `--resume <id>` | the `init` / `result` events of the stream (`session_id`), else the `session_id:` line a quiet run prints, else the newest entry of `hermes sessions list`; the transcript comes from `hermes sessions export --format jsonl` |
| `vibe` | - | `--resume <id>` | the session of the export Vibe writes into its `--output-dir` (`export.json`); the transcript is the run's output (the session journal is in `<VIBE_HOME>/logs`, not read yet) |
| `pi` | `--session-id <uuid>` (run-ai chooses it; Pi 0.76.0 and newer) | `--session <uuid>` | run-ai; the session is a file of Pi's own folder (`~/.pi/agent/sessions/--<folder>--/<time>_<id>.jsonl`; `PI_CODING_AGENT_DIR` moves it), read for the transcript |

So `cxt run-ai` after `cxt run-ai` is `claude --resume` of the same session, with the memory folder and the records as
before - and the model may change (`--model=claude-opus-5-5,high` on a conversation started with another model
works). When the harness changes (`--harness=codex` on a conversation held with claude), or when a harness's session
is gone from its store, the new harness starts a new native session and is **handed the transcript** in the prompt:
"You continue conversation <id> ... Before anything else, read its transcript: `!AI/log/<id>.transcript.md` ... then
answer the request at the end of this message". From then on that harness has its own session in the conversation
too, and both are resumed natively. (How a conversation began is not quoted there: in front of a prompt the first
words of an old request read like an instruction.) A conversation
whose earlier runs left nothing to hand over (a session quit before its first message) gets a fresh session and no
hand-over text.

A long conversation can be **summarized**: `cxt run-ai --summarize` (the latest conversation, or
`--conversation=<id>`) gives the transcript to the harness in one prompt - claude with its `haiku` unless `--model`
says otherwise; a transcript over 120,000 characters is read by the agent from its file - and writes the answer to
`!AI/log/<id>.summary.md` (goal, what was done, the state, open items, facts to keep). The conversation itself is not
continued and keeps its place in the list. From then on a hand-over says "read its summary ... (written after run N of
M), then its transcript as far as you need", and `--conversations` marks it `[summary after run N]`. Run it again
when the conversation has gone on.

The **transcript** `!AI/log/<id>.transcript.md` is re-exported after every run from the harnesses' own stores
(Claude's `~/.claude/projects/<slug>/<id>.jsonl`; Codex's `thread_history_*.sqlite`, the rollout files for older
versions; OpenCode's database; Gemini's `~/.gemini/tmp/<project>/chats/session-*.jsonl`; OpenClaw's
`~/.openclaw/agents/<agent>/sessions/<id>.jsonl`): one segment per harness session, the user and assistant texts,
tool calls as one line each, tool results and thinking left out. What run-ai puts in front of a request for the
harnesses that take it in the prompt (a hand-over, the orientation, the context) ends with the line
`<!-- run-ai: the request of this run follows -->`; the transcript keeps what follows it and says that the rest is
in the run's records. Antigravity keeps protobuf blobs:
the readable runs are recovered as a best effort (the prompts, the model's reasoning, the tool calls with their
arguments; a short final answer may be lost), and run-ai's own record of each run (the prompt and the output) follows.
A segment whose store is gone keeps the text of the previous export. The transcript is the portable record: it is
what another harness, another machine or a reader gets.

Every harness is told first **where it is**: an orientation at the top of the system prompt (claude), the
instructions (opencode) or the prompt (the others) names the project's memory and skills folders, says which
conversation this run starts or continues, lists the earlier conversations of the project with their transcripts,
says that a question about a previous conversation is answered from those transcripts and not from the harness's own
session history, and states the rule for the artifacts the project uses (read-only; a change is proposed, below).
Without it, an agent asked "what was our last conversation?" goes looking in its own session store.

It also names **the session file of the artifact**, `_info_cxai_session.md` in the artifact's own folder (since
2026-12-20): one Markdown file for all the conversations and days with that artifact - a heading `# AI session -
YYYY-MM-DD` opens each new day and the file is only added to - where a record of the sessions goes when the user's
rules ask for one (their messages, notes, summaries). run-ai names it and never writes it; a file per day is not made
any more.

No resume scripts are needed: `run-ai` is the way back. Codex is told in the prompt that run-ai keeps the record, so
instructions that ask it for session files of its own do not apply.

`conversations.py` next to this file holds the adapters (new, resume, discover, exists, export) and the transcript
writer; `api_v1.py` picks the conversation, writes the record before the run and closes it after.

### `--conversations` (`--cs`): what a project has

`cxt run-ai --conversations` - or the short `cxt run-ai --cs` - lists the conversations of the project and stops: no
harness starts and nothing is written - it reads `!AI/log/*.conversation.json`. The one with the latest activity comes
first; that is the one a plain `cxt run-ai` continues. Under each conversation, every run is listed with its harness
and with the model and the effort it was given.

```
RUN-AI: conversations of <project> (<project>/!AI/log)
  20260101-120000  2 run(s), claude, last 2026-01-01T12:30 with claude  - interactive session 20260101-120000
      claude session <uuid> (2 run(s), started 2026-01-01T12:00)
      run 20260101-120000  claude  model: default  effort: default  interactive  2026-01-01T12:00 - 2026-01-01T12:10
      run 20260101-122000  claude  model: opus  effort: high  interactive  2026-01-01T12:20 - 2026-01-01T12:30
      files: 20260101-120000.conversation.json, 20260101-120000.transcript.md
  20260101-110000  2 run(s), codex/claude, last 2026-01-01T11:40 with claude  - fix the tests
      codex session <uuid> (1 run(s), started 2026-01-01T11:00)
      claude session <uuid> (1 run(s), started 2026-01-01T11:35)
      run 20260101-110000  codex  model: default  effort: default  prompt  2026-01-01T11:00 - 2026-01-01T11:05
      run 20260101-113500  claude  model: default  effort: default  interactive  2026-01-01T11:35 - 2026-01-01T11:40
      files: 20260101-110000.conversation.json, 20260101-110000.transcript.md

  model, effort: what a run was given (--model=<model>,<effort>); "default" = none given, the harness chose
  cxt run-ai                      continues the first one listed (the latest activity)
  cxt run-ai --conversation=<id>  continues that one;  cxt run-ai --new  starts another
```

| In the listing | Meaning |
|---|---|
| `20260101-120000` | the id: the stamp of the first run, and the name of the two files. `--conversation=` takes it or any prefix that matches one conversation only |
| `4 run(s)` | every `cxt run-ai` on this conversation, interactive or one prompt - also a session quit before its first message |
| `claude/codex` | the harnesses that took part, in the order they joined |
| `last ... with claude` | when the latest run ended (or started, while it is running) and with which harness |
| `- interactive session ...` | the title: the first prompt (90 characters), or "interactive session <stamp>" / "run <stamp>" without one |
| `claude session <id> (1 run(s), started ...)` | the native session of that harness, which the next run with it resumes. Its count starts again when the harness gets a new native session; the earlier ids stay in the file under `previous` |
| `run <stamp>  claude  model: opus  effort: high  interactive  <start> - <end>` | one run: its stamp (the name of its files in `!AI/log`), the harness - named also when it was the default one -, the model and the effort the run was given with `--model=<model>,<effort>` or `--effort` (`default`: none was given and the harness used its own; a model chosen inside an interactive session is not known to run-ai), `interactive` or `prompt`, when it started and ended (`(no end yet)`: it is running, or it ended without closing its record), and `(return N)` when it failed |
| `files:` | in `!AI/log`: the record run-ai keeps, and the transcript - the portable copy to read or hand to another harness |

```bash
cxt run-ai --conversations --project="project::my-app"   # the conversations of another project
cxt run-ai --conversations -j                            # the same as JSON: "conversations" (id, title, started, updated,
                                                         # cref, project, runs[], sessions{}) and "text"
cxt run-ai --conversation=20260101-12                    # continue one by a prefix of its id
```

A `--conversation` value that matches nothing is an error that names the folder; one that matches several lists them.
A conversation is never deleted by run-ai: to drop one, remove its two files from `!AI/log` (the harness's own session
stays in the harness's store).

## Where new memories and skills go

Claude's memory goes into the project by **mechanism**: `autoMemoryDirectory` points at `!AI/memory` for the run, so
whatever Claude decides to remember lands there, and nothing is written to `~/.claude/projects/<slug>/memory` (that
folder then holds the session transcript only). The other harnesses have no memory of their own that run-ai could
redirect (agy and OpenCode have none; OpenClaw and Gemini keep theirs in their homes; Codex's own memory across
sessions is switched off for a run); for them, and for **skills** with every harness, it is a **convention stated in the orientation**: a new
memory is a Markdown file in `!AI/memory/` plus a line in `MEMORY.md`, a new skill is `!AI/skills/<name>/SKILL.md`,
never `~/.claude/skills` or `.claude/skills`. A skill made during a session is loaded on the next run (plugins are read
at start). Outside run-ai's reach: Claude Code's own `#` shortcut and `/init`, which write `CLAUDE.md` files, and a
plain `claude` started in the folder, which uses its own memory folder again.

## Skills in `!AI/skills`

A skill is a folder with a `SKILL.md` (the Claude Code / agent-skills layout; `import-ai` copies them from a
repository's `.claude/skills`, for instance). For **claude**, `!AI` is loaded as a plugin: `run-ai` writes
`!AI/.claude-plugin/plugin.json` when it is missing and passes `--plugin-dir <project>/!AI`, so the skills appear as
`<project>:<skill>`. The other harnesses get the list of skills - name, description, path of the `SKILL.md` - in the
prompt, and read a skill when they need it. The skills of the **context** artifacts (below) come along the same way:
`--plugin-dir` on each `!AI` that has a manifest, the list in the context text otherwise.

A skill copied into `!AI/skills` from a repository is a copy: when the repository's skill changes, import it again
with `--overwrite`. `import-ai` records where each skill came from, when, and a hash of what it copied in
`!AI/skills/.sources.json`; every run compares each copy with its source when that source is on this machine and
says which side changed since the import - the source (a WARNING with the `import-ai ... --overwrite` command that
renews the copy), the copy (a note: carry the change over to the source if it should stay), or both.

## How each harness is pointed at `!AI` - the tool's own settings, no API keys

| Harness | Mechanism | Memory |
|---|---|---|
| `claude` | a settings file per run, `--settings <!AI/log/<stamp>.claude.settings.json>`: `autoMemoryDirectory = <project>/!AI/memory`; `--plugin-dir <project>/!AI` for the skills; `--session-id` / `--resume` for the conversation; `--append-system-prompt-file` and `--add-dir` for the context | **read and written** there |
| `opencode` | `OPENCODE_CONFIG_CONTENT = {"instructions": ["!AI/memory/MEMORY.md", "!AI/memory/*.md", the context file]}` - the variable is merged with the user's config | read only: OpenCode has no memory of its own |
| `codex` | the `!AI/memory` index and the skills are prepended to the prompt; one-prompt runs get `--skip-git-repo-check`, because `codex exec` refuses a folder that is neither a git repository nor a trusted project; `--disable memories`: Codex's own memory across sessions, drawn from every session of the machine, stays off (`-- --enable memories` on your word); its SQLite state stays in `CODEX_HOME` (`--codex_state=project`: `CODEX_SQLITE_HOME=<project>/!AI/codex`, an interactive session then with `--no-daemon`) | read only through the prompt; Codex's own memory is off |
| `antigravity` (also `agy`) | `task/run-agy` with `tool/agy`: the index and the skills are prepended to the prompt; context folders join the workspace with `--add-dir`. agy is Google's successor of Gemini CLI for personal Google accounts. The `stream-json` events give the answer, the token counters and the conversation id, and `--conversation <id>` resumes it. Without a login agy prints the login URL and waits; `run-agy` then fails with a sign-in hint - sign in once with `cx tool run agy` | read only; agy has no memory of its own, only conversations (`~/.gemini/antigravity-cli`) |
| `gemini` | `task/run-gemini` with `tool/gemini`: the index and the skills are prepended to the prompt; context folders join the workspace with `--include-directories`; headless runs get `--skip-trust` and never open a browser (`NO_BROWSER`). Gemini CLI serves Gemini Code Assist Standard/Enterprise licences, paid API keys (`GEMINI_API_KEY`) and Vertex AI; a personal Google account is refused, and the run then fails with a hint that says so - use `--harness=antigravity` for those | read only; Gemini's own memory is its global `GEMINI.md` |
| `openclaw` | `task/run-openclaw` (`openclaw agent --local --json`): the index and the skills are prepended to the prompt; `--session-id` names the session and resumes it. OpenClaw works in its own workspace (`~/.openclaw/workspace`, from its config, with its persona files `AGENTS.md`, `SOUL.md`, ...) whatever the current directory is, so the orientation tells it the project folder and it uses absolute paths there. Its default model (`openai/gpt-5.5`) needs an OpenAI key; `--model=claude-cli/<model>` runs through the local Claude Code login, and the token counts of such a turn are read from Claude Code's own session (OpenClaw reports only the last model call). The terminal UI (`--interactive`) takes the session's key, `--session agent:main:explicit:<id>`, and no `--model`: run-ai leaves it out and says so - type `/model <provider/model>` in the UI, or set the default once with `cx tool run openclaw -- models set <provider/model>` (drive OpenClaw through the tool: cMeta installs it when missing, a bare `openclaw` may be another copy or none). The UI files a new session under an id of its own; run-ai reads it from OpenClaw's index afterwards, so that the next turn continues that session | read only; OpenClaw's own memory lives in its workspace |
| `hermes` | `task/run-hermes` with `tool/hermes` (`hermes chat -Q -q`, one shot; the JSON event stream with `--stats`): the index and the skills are prepended to the prompt. Hermes reads `AGENTS.md` from the project folder by itself, and keeps its own memory (`memories/MEMORY.md`, `USER.md`) and skills under `HERMES_HOME` (`~/.hermes`); the session ids come back from its events and `--resume <id>` continues them. A provider is connected once by hand (`cx tool run hermes -- model`); without one a headless run fails with the ways to connect | read only through the prompt; Hermes's own memory lives in `HERMES_HOME` |
| `vibe` | `task/run-vibe` with `tool/vibe` (`vibe -p` or `--prompt-file`, one shot; `export.json` of an `--output-dir` for the tokens, the cost and the session): the index and the skills are prepended to the prompt. Vibe reads `AGENTS.md` from the project folder, keeps its config, keys and session logs under `VIBE_HOME` (`~/.vibe`); cMeta installs it with uv into the cache entry (Python 3.12, nothing in the user's Python); `--login` runs `vibe --setup` (a Mistral account in the browser, or an API key) |
| `pi` | `task/run-pi` with `tool/pi` (`pi -p` with the prompt on stdin, one shot; the JSON event stream with `--stats`): the index and the skills are prepended to the prompt. Pi reads `AGENTS.md` / `CLAUDE.md` from the project folder by itself and keeps its logins, settings and sessions in its own folder (`~/.pi/agent`); cMeta installs its npm package into the cache entry with its own Node.js and, on Windows, sets up Git for Windows with it (Pi runs its bash tool through Git Bash); `--login` starts Pi for its `/login`; through a gateway its task registers the gateway's providers for the run alone | read only through the prompt; Pi has no memory of its own |
| others | the task `run-<harness>` with the shared parameters (`--yes` and `--reproducible` are forwarded only when given); the index is prepended to the prompt | - |

A prompt that tells the agent to *search* for something makes OpenCode and Codex reach for tools, and a tool that
needs a permission then hangs a one-prompt run until the timeout. Ask them to answer from the prompt or their
instructions; the interactive mode is the place for tool use.

Everything else goes to `run-<harness>` unchanged: the prompt (positional or `--prompt_file`), `-i`, `--yes`,
`--stats` (on by default; the cost lands in `!AI/log`), `--reproducible`, `--add_repos` (claude), and every flag after
`--`. A `--settings` of your own after `--` is read and merged: your keys and hooks stay, the memory folder is added.
Without a prompt the run is interactive; with one it is a single turn unless `-i` says otherwise.

## Harnesses as artifacts

A harness is a task of the graph, not a name in this task's code: a task that runs one carries the tag `ai-harness`
in its `_cmeta.yaml` and declares the harness in the block `harness` of its `_desc.yaml`. The task category finds them
in every plugged repository - run-ai's own, a user's own harness in a private one - with
`cx task harnesses`; run-ai lists them for a bare `--harness`, resolves `--harness=<name>` with them, and asks each
what it takes and how it goes on with a session:

```yaml
harness:
  name: claude                     # the word of --harness
  # also: [<other words>]          # its other words (optional; agy: [antigravity])
  title: 'Claude Code (Anthropic)' # what it is, in a few words (the lists show it)
  tool: claude,383841b240c74e88    # the tool that holds its models, efforts and flags (_desc_models.yaml)
  sort: 10                         # its place in a list (1000 when not given; then by name)
  takes: ['yes', long_prompt_file, gateway, main_screen, output_file]   # the words its run() takes
  read_only: ['--permission-mode', 'plan']   # its flags for a read-only run (--write=none), when it has such a mode
  cache_ttl_minutes: 5             # how long its provider keeps a prompt cache by default
  wires: [anthropic]               # the APIs it speaks to an AI gateway (cx ai.gateway pick / models / connect)
  login_pass_through: true         # a gateway may pass its own login on (an ai.gateway with auth.header login)
  resume: ['--resume', '{session}']  # its flags that go on with a native session ({session}: the session's id)
  chooses_session_id: true         # cMeta names a new session itself (else the harness does, and run-ai reads it)
```

Quote `'yes'`: an unquoted `yes` is YAML's `true` (run-ai reads it as `yes` all the same). A key the block leaves out
is asked of run-ai's tables, the fallback of a task that declares nothing (an older copy of a repository; any
`--harness=<x>`, which tries the task `run-<x>` and the tool `<x>`); a name two tasks declare is listed by neither and
stops a run that asks for it, with both tasks named. A new harness task is found once it is indexed (`cx task
reindex <alias>` after its `_cmeta.yaml` changed by hand).

Others ask the same declarations, never a list of their own: `cx ai.gateway pick / models / connect` (`wires`,
`login_pass_through`), ai-account-status (which harness takes a gateway, which login a gateway passes on), and a
program that hands a harness more than a prompt asks for the harnesses whose task takes those words - gen-ai of
cmeta-aops-ext2 hands a gateway and an output file: `cx task harnesses --takes=gateway,output_file`. So a harness
added in any repository is offered and taken everywhere at once; the tables in their code are only the fallback of
an older cmeta-aops.

```bash
cxt run-ai --harness -i        # the harnesses of this machine, numbered with their titles; Enter: the project's last
cx task harnesses              # the harnesses the graph declares (cx task harnesses codex: one, every fact; -j: data)
cx task harnesses --takes=gateway,output_file   # only those whose task takes a gateway and an output file
cx task find --tags=ai-harness # the tasks that declare one
```

## The project remembers its harness: `run_ai_config`

A project that is a cMeta artifact keeps the harness, the model, the effort and the gateway of its last run in its
`_desc.yaml`, and a run without those flags takes them again - a plain `cxai` goes on with Codex in a project that
works with Codex, and through the gateway (or on the login) its last run went through:

```yaml
run_ai_config:                     # what cxai / run-ai takes without flags: its last run's (a flag changes it)
  harness: codex
  model: gpt-6.1-sol
  effort: high
  gateway: acme                    # an ai.gateway alias, or "login" (the tool's own account)
```

- **The gateway is kept with its harness** (since 2026-11-18): a session started with `-gw=acme` or with `-ln` goes on
  that way when it is started again without a flag - whatever this machine's config says by then. It is never moved
  to another account by itself. A flag changes it and is recorded in turn. A recorded gateway that is not on this
  machine stops the run with its name and the two ways out (`-ln`, `-gw=<another>`): the record travels with the
  project, and another machine may not have that gateway.
- A flag wins, and the run records what it was made with: `cxai --harness=claude` once, and the project is a Claude
  project from then on. The model and the effort travel together and only with their harness - a recorded Codex model
  is never handed to Claude; `--harness=claude` alone records `harness: claude` without a model.
- A model or an effort nobody gave is not taken again: the harness picks its default itself. What it picked is read
  after the run from the session's own file (Claude Code writes the model and the effort of every reply, Codex of
  every turn) and kept as `last_seen` - shown by the next run ("no model given: the harness picks its own - its last
  run here ran claude-opus-5-5, effort xhigh"), never passed to the harness; a switch inside the session shows as
  the last one, and the block is written only when the harness, the model or the effort changed:

  ```yaml
  run_ai_config:
    harness: claude
    last_seen:                     # what its last run's session says it ran with: shown, never passed on
      harness: claude
      model: claude-opus-5-5
      effort: xhigh
      since: '2026-11-03T15:18:21.114Z'
  ```
- Only the `run_ai_config` block is written (replaced where it is, else appended): the rest of the `_desc.yaml`,
  comments included, stays as it was. A project whose description is a `_desc.json` is not converted - the run says so.
- Nothing is recorded by `--dry_run`, the listing views, `--no_log`, a scratch workspace (`-l`) or a plain folder (no
  `_desc.yaml` to keep it). `ai_gateway`, the key a project declares its gateway with by hand (below), is what its
  first run takes; from then on the record goes before it.

## The model and the effort: `--model`, `--effort`, `--list_models`

The model and the reasoning effort are given **in the harness's own names**, either together or apart:

```bash
cxt run-ai --harness=claude --model=claude-opus-5-5,xhigh "..."     # <model>,<effort>
cxt run-ai --harness=codex --model=gpt-6.1-sol --effort=high "..."  # the same, apart (--effort wins when both say an effort)
cxt run-ai --harness=codex --list_models                            # what this harness knows, every combination ready to copy
cxt run-ai --list_models                                            # every harness, compact
```

`run-ai` turns them into the harness's flags, so that the run task records them as `generator.model` /
`generator.effort` (`CMETA_GENERATOR`, stamped on what the session creates) and `--reproducible` sees a pinned model:

| Harness | `--model=m` | `--effort=e` |
|---|---|---|
| `claude` | `--model m` | `--effort e` (`low`, `medium`, `high`, `xhigh`, `max`) |
| `codex` | `--model m` | `-c model_reasoning_effort=e` (`low` ... `xhigh`, `max`, `ultra`; per model) |
| `opencode` | `--model provider/m` | `--variant e` (the provider's: Anthropic `high`, `max`; OpenAI `none` ... `xhigh`) |
| `openclaw` | `--model provider/m` | `--thinking e` (`off` ... `xhigh`, `adaptive`, `max`) |
| `antigravity` (`agy`) | `--model m` | `--effort e` (`low`, `medium`, `high`; `xhigh`, `max` accepted by the flag) |
| `gemini` | `--model m` | none: Gemini CLI has no effort flag, so `--effort` is dropped with a note |
| `hermes` | `--model provider/m` | `--reasoning e` (`none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `ultra`) |
| `vibe` | `--model <alias>` (an alias of `~/.vibe/config.toml`; headless only) | none (Vibe has no effort setting) |
| `pi` | `--model provider/m` (through a gateway: a model as the gateway names it) | `--thinking e` (`off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`; Pi clamps it to what the model takes) |

Without `--model` the harness runs its default model, which run-ai cannot know in advance: the run's stats name the
model afterwards, and a test session (`cx task run test-session`) takes it from the session's transcript.

The knowledge lives **with each tool**, in `tool/<harness>/_desc_models.yaml` (`tool/claude`, `tool/codex`,
`tool/opencode`, `tool/openclaw`, `tool/agy`, `tool/gemini`, `tool/hermes`): the `flags` templates above, the `efforts` vocabulary with a line of
advice each, and one entry per model with a description, the context window, the default effort, the API price, the
plans, the `aliases` the harness also accepts, and the efforts the model takes when they differ from the vocabulary.
The files are hand-maintained (`updated`, `checked_with`, `sources`) and keep history: a model that went away stays
with `disabled: true`, so that an old `generator.model` can still be read and the run repeated on purpose;
`legacy: true` marks a previous generation that is still served; `until` the announced end; `unverified: true` a name
not yet confirmed with the tool itself. `--list_models` prints all of it, retired entries last. The harness's own
listing (`opencode models`, `cx tool run openclaw -- models list`, `agy models`, `/model` inside claude and codex) is the truth of
the day; the files are the memory of what was true when.

The checks are **warnings, never errors**: an unknown model or effort is passed through as it is (the list may be
behind the vendor), a retired one says "the harness may refuse it", an effort a model does not list says so. A
`--model`/`--effort`-type flag given after `--` as well is replaced by the `--model`/`--effort` of `run-ai`, with a
note. The old name `--agent` of `--harness` still works and says so.

## The first run of a project: the seed, `--no_seed`, and `import-ai`

When `!AI/memory` holds no memory yet and Claude Code's own memory folder for this path
(`~/.claude/projects/<slug>/memory`, the slug being the path with every non-alphanumeric character turned into `-`,
both spellings of the drive letter tried; a slug longer than 200 characters is cut there by Claude Code and followed
by a hash, so the folders with that prefix are taken whose sessions ran in this path; `CLAUDE_CONFIG_DIR` moves
`~/.claude`) does, the files are **copied** in.
Nothing is lost, the original folder is left as it is, and the project starts with the memories it already had. A
folder that holds only a `MEMORY.md` index (a pointer left behind when the memories moved elsewhere) has nothing to
copy. From then on `run-ai` reads and writes `!AI/memory` only; a plain `claude` started in the same folder still uses
its own folder, so the two drift apart until that folder is cleaned or redirected too (a `.claude/settings.local.json`
with `autoMemoryDirectory`; not written by run-ai). `--dry_run` says what would be copied; **`--no_seed`** copies
nothing and the project starts with an empty memory (the dry run then says what was left out).

Memories that live elsewhere - the Claude folders of other directories, a repository's skills - are brought in with
the sister task **`import-ai`**:

```bash
cxt import-ai --project="project::my-app" --plan=import-plan.yaml       # memories: [files or folders], skills: [folders]
cxt import-ai --project="project::my-app" --memories="<file>;<folder>" --skills="<repo>/.claude/skills"
cxt import-ai --project="project::my-app" --claude_folder="<folder>"    # the memory Claude Code keeps for that folder
cxt import-ai ... --overwrite                                           # replace what is there (e.g. a skill that changed at its source)
cxt import-ai ... --dry_run
```

Files are copied as they are (identical ones skipped, the newer one wins, `--overwrite` forces). `MEMORY.md` keeps its
lines, their order and its headings: a memory without an entry gets one at the end (its line of the source index when
there is one, else one made from the file's front matter), the entry of a memory replaced with `--overwrite` is
renewed where it stands, and an import of skills only does not touch the index. Skills land in `!AI/skills/<name>/`
with the plugin manifest (one that is there and differs is replaced with `--overwrite` only); and
`!AI/log/<stamp>.import.md` records what came from where. Paths are separated by `;`, since folder names may contain
commas. A set of rules shared by several projects is better kept in one artifact that the others read through
`ai_uses` (next section) than copied into each.

## Context from other artifacts: `ai_uses` and `--context`

Other artifacts' memory and skills can be read by the agent, never written by it - a change to them is proposed and
applied on the user's word (the section after next). The sources, in this order:

| Source | Where it is written | Kind in the dry run |
|---|---|---|
| `--context` | the command line, for this run: entries separated by `;` - a cRef, the alias of a declared AI context (`template: ai_uses: {alias, title, sort}` in an artifact's meta: `cx utils ai_context` lists them, the rule of `cx <category> add -ai`; an artifact alias in any category too; an ambiguity is an error naming the candidates), or `claude:<folder>` for the memory Claude Code keeps for a folder | `context`, `claude` |
| the project's `ai_uses` | its `_desc.yaml` | `ai_uses` |
| the repository default | an `ai_uses` list in the `_cmr.yaml` of the project's repository: every artifact of that repository reads it, on top of its own list | `ai_uses, repository default` |
| this machine's mapping | the config artifact `task-run-ai` of this machine, key `local_ai_uses` (next section) | `ai_uses, machine-local: <key>` |

```yaml
# _desc.yaml of the project: whose memory and skills its AI sessions read (one list, one direction, like `uses` in tasks)
ai_uses:
  - project,1d3c5e7f9a2b4c6d::shared-rules,0a1b2c3d4e5f6a7b
  - cref: organization::my-org                  # the dict form takes a note
    note: the project belongs to this organisation
```

```bash
cxt run-ai --context="organization::my-org"                       # one more source for this run
cxt run-ai --context="organization::my-org;claude:<folder>"       # several: ";" separates (cRefs and folder names contain commas)
cxt run-ai --context_depth=2                                      # follow ai_uses transitively (default 1: the lists are what you get)
cxt run-ai --skip_ai_uses                                         # this run reads none of the ai_uses sources (the project's, the repository's, this machine's)
cxt run-ai --context_limit=5                                      # at most 5 sources (default 20)
cxt run-ai --max_context_tokens=20000                             # the limit of the estimate below (default: the config, else 30,000)
cxt run-ai --trim_context                                         # over that limit, leave sources out (the last first) instead of stopping
```

- **`ai_uses`** is the directed counterpart of `connections`: `connections` say "these two have something to do with
  each other" and stay the undirected links of the knowledge graph; `ai_uses` says "my AI sessions read these" - a
  task its project, a plugin the engine, a work folder its organisation - and is written once, at the artifact that
  reads. Nothing flows the other way: an engine does not read the memory of its plugins. An explicit empty list
  (`ai_uses: []`) is a decision too: this artifact has no list of its own (a repository default and this machine's
  mapping still apply). `cserver.browse` draws an `ai_uses` edge as a dashed arrow and lists "AI uses" in the detail.
  An entry is a cRef string (`category,UID::artifact,UID`; UIDs optional) or a dict with `cref` and an optional `note`.
- **A repository-wide default** (`ai_uses` in `_cmr.yaml`, the first one found walking up from the project folder):
  all the work folders, notes and meetings of a private repository read their organisation's memory without a list
  of their own. A shared repository should not point at a private artifact this way - its `_cmr.yaml` travels with
  every clone; that is what this machine's mapping is for.
- **`--context`** entries count like `ai_uses` entries (they are read-only, guarded, and followed with
  `--context_depth`); `claude:<folder>` is useful until such memories are moved into artifacts.
- A source with memory (`!AI/memory/*.md`) or skills (`!AI/skills/*/SKILL.md`) gives the agent its index and its
  skills. A source without them - a page's category, a tool, a data artifact the project works with - is a **plain
  source** (since 2026-11-10): the agent is told what it is (the `name` and `desc` of its `_cmeta`) and where its folder
  is on this machine, and may read it, so it goes there instead of searching for it; nothing of it is staged or guarded
  (`plain: true` in the dry run). What is not found, not a cRef or over `--context_limit` is listed as skipped, with
  the reason.
- **The estimate:** before the run, the orientation, the memory index, the skills, the context sources, the hand-over
  and the prompt are counted (chars / 4, within about 25%) and printed with the limit; over the limit the run fails
  under `-q`, `--yes` or without a terminal, and asks otherwise. With `--trim_context` (or `trim_context: true` in the
  config, for every run of this machine) the context sources are left out instead, from the last - this machine's
  mapping, the repository default and the deeper levels come after the project's own list and `--context` - until
  the estimate fits; the notes and the skipped sources name them. When the project's own part alone is over the
  limit, the run stops or asks as before. The estimate goes into the run record and the
  conversation file, next to the harness's own counters afterwards; "last turn N min ago" says whether the harness's
  prompt cache (Claude: 5 min, 60 with extended caching) is probably still warm.
- **What the agent gets:** one rendered file, `!AI/log/<stamp>.<harness>.context.md` (always written: the orientation,
  then per source its `MEMORY.md` index with the links turned into absolute paths, and its skills). Claude receives it
  with `--append-system-prompt-file`, gets `--add-dir` on each source folder (so it can read a memory on demand) and
  `--plugin-dir` on each source `!AI` that has a manifest (so the skills are native); agy gets the text in front of
  the prompt and `--add-dir` (its workspace mount), gemini the same with `--include-directories`; Codex gets the text only - its `--add-dir` means *more writable
  roots*, and Codex refuses to start with it under its read-only sandbox, while reading the files named in the text
  needs nothing; OpenCode gets the file in its `instructions`. A `--append-system-prompt[-file]` of your own is kept in
  front of the context.

## This machine's mapping: `local_ai_uses`

A repository that is **shared** (cloned by colleagues, synced to servers) must not name a private artifact - not in
its artifacts' `ai_uses`, not in its `_cmr.yaml`. Yet on your own machine a session started in it may well need your
private memory: the rules of your organisation, your notes on the project. The mapping says so **on this machine
only**: it lives in the config artifact `task-run-ai` of the `local` repository (`<CMETA_HOME>/repos/local/config/
task-run-ai/data.json`), which is never synced, and run-ai reads it after the project's own list and the repository
default.

```bash
# every artifact of a shared repository reads a private artifact here (the key: the repository's alias,UID from its _cmr.yaml)
cx config set task-run-ai "--meta.local_ai_uses.shared-repo,1111222233334444=organization,f3c0a1b2c3d4e5f6::my-org,59a0b1c2d3e4f5a6"

# one artifact only (its UID, or its cRef - UIDs optional), and two sources at once (";" between them)
cx config set task-run-ai "--meta.local_ai_uses.0123456789abcdef=organization::my-org;project::my-notes"

cx config show task-run-ai                                  # what is set, and the data.json it lives in
cxt run-ai --project=<an artifact of that repository> --dry_run   # the source shows with the kind "ai_uses, machine-local: <key>"
```

| A key | matches |
|---|---|
| `<repository alias>,<UID>`, `<alias>` or `<UID>` | every artifact of that repository (its `_cmr.yaml`, the first one walking up from the project folder) |
| an artifact cRef (`category::artifact`, UIDs optional) or the artifact's UID | that artifact only |

- The value is one cRef, several separated by `;` (cRefs contain commas, so the CLI's list syntax cannot carry them),
  or - written into `data.json` by hand - a list of cRefs or `{cref, note}` dicts.
- The CLI turns the dots of a `--meta.` key into levels (`--meta.local_ai_uses.cserver.page::x=...` is stored as
  `cserver` -> `page::x`); run-ai joins them back, so a cRef with dots works as a key.
- The config artifact is named after the task because config artifacts are global: `task-run-ai` cannot collide with
  another tool's settings. Reading it never creates it (`cx config get` would).
- The mapped artifacts are used artifacts like the others: read-only, guarded, followed with `--context_depth`,
  skipped with `--skip_ai_uses`, counted in the estimate.
- To remove a key, delete it from the `data.json` that `cx config show task-run-ai` names.
- A small `.bat` or shell script next to the private artifact, with one `cx config set` line per shared repository,
  is an easy way to remember the setup and to repeat it on another machine. Keep it on the private side: a script in
  the shared repository would name the private artifact there.

## Configuration: `cx config ... task-run-ai`

| Key | Meaning |
|---|---|
| `local_ai_uses` | this machine's mapping (the section above) |
| `max_context_tokens` | the limit of the context estimate when `--max_context_tokens` is not given (default 30,000); the older key `run_ai_max_context_tokens` of the config `default` is still read |
| `trim_context` | `true`: every run leaves context sources out to fit the limit, as `--trim_context` does |
| `write` | what a run may write when no flag says so: `ask` (the default), `project`, `all` or `none` (the next section) |
| `other_runs` | a run of this project recorded as running on another machine: `report` (the default: one line, no question), `ask` or `refuse` (the section "Several machines") |
| `prompt_cache_minutes` | how long the provider is asked to keep the prompt cache of a run on a key when `--prompt_cache_minutes` is not given: 60 when the key is not there, `0` to leave it to the harness (the section "The prompt cache") |
| `after_run` | this machine's commands after each run with a conversation (the next section) |

```bash
cx config set task-run-ai --meta.max_context_tokens=40000
cx config set task-run-ai --meta.trim_context=true
cx config set task-run-ai --meta.write=all
cx config set task-run-ai --meta.other_runs=ask
cx config set task-run-ai --meta.prompt_cache_minutes=5
cx config set task-run-ai --meta.main_screen=yes
cx config set task-run-ai --meta.autocompact=400k
cx config show task-run-ai
```

## This machine's commands after a run: `after_run`

After each run with a conversation (not `--scratch`, not `--no_log`), when its transcript is written, run-ai runs the
commands of the key `after_run` - for example one that keeps a record of the project whole whatever the harness did
(2027-01-02). Each entry has a name of its own:

| Word | Meaning |
|---|---|
| `command` | the program and its words; a word may hold `{project}` (the project's folder), `{conversation}`, `{harness}`, `{session}` (the harness's session id), `{log}` (the project's `!AI/log`), `{python}` (the Python run-ai runs on), and a path `{{{<cRef>}}}/<path>` found through the engine as `cx utils find_by_cid` finds it |
| `when_context` | optional: only after a run whose project or context (`ai_uses`, `--context`) is one of these artifacts - each named with its UID, compared by the UID |
| `timeout` | seconds it may take (default 300) |

The command runs in the project's folder with no input; its last line goes into the run's record (`- after_run <name>:
done in 0.6 s - ...`), and it never changes how the run ended. A path that is not on this machine, or an artifact of
`when_context` without its UID, runs nothing and says so.

```bash
cx config set task-run-ai "--meta.after_run.keep-notes.command+={python}" \
  "--meta.after_run.keep-notes.command+={{{my.project::notes,0123456789abcdef}}}/scripts/keep.py" \
  "--meta.after_run.keep-notes.command+={project}" "--meta.after_run.keep-notes.command+=--conversation={conversation}" \
  "--meta.after_run.keep-notes.when_context+=my.project::notes,0123456789abcdef"
```

## What a run may write: `--write`, `-w`, and the config

Two things decide what a session can change: the harness's own approvals and sandbox, and run-ai's guard of the
artifacts the project uses. One switch sets both:

```bash
cxt run-ai -w "..."                           # --write=all: no questions, write anywhere, the used artifacts' memory too
cxt run-ai --write=project "..."              # no questions; the used artifacts still take proposals only (what --yes does)
cxt run-ai --write=none "..."                 # read-only
cx config set task-run-ai --meta.write=all    # this machine's default, for every run and harness
cxt run-ai --write=ask "..."                  # one careful run on a machine whose default is all
```

| `--write=` | The harness | The project | Memory and skills of the used artifacts |
|---|---|---|---|
| `ask` (default) | asks before it edits a file or runs a command; a one-prompt run has nobody to ask, so there it mostly cannot write | after your approval | proposals only; you are asked about a direct change |
| `project` (also `--yes`) | asks nothing | free | proposals only; a direct change is put back and staged |
| `all` (also `-w`) | asks nothing | free | may be changed directly: kept, recorded, the versions before the run saved |
| `none` | runs in its plan / read-only mode | no writes | no writes; a direct change is put back and staged |

A flag wins over the config, and the config is read only when neither `--write`, `-w` nor `--yes` is given. The config
artifact lives in the `local` repository, so the default of one machine travels nowhere: whoever clones a repository
starts from `ask`.

| Harness | `project` and `all` (its task's `--yes`) | `none` |
|---|---|---|
| `claude` | `--permission-mode bypassPermissions` | `--permission-mode plan` |
| `codex` | `--dangerously-bypass-approvals-and-sandbox` | `-c sandbox_mode="read-only"` |
| `opencode` | `--auto` | `--agent plan` |
| `antigravity` | `--dangerously-skip-permissions` | `--mode plan` |
| `gemini` | `--yolo` | `--approval-mode plan` |
| `hermes` | `--yolo` | none that run-ai knows (Hermes has approval modes, no read-only mode): told to change nothing |
| `vibe` | `--auto-approve` | none that run-ai knows (Vibe's agents are approval modes): told to change nothing |
| `pi` | nothing to add: Pi asks nothing before a tool call | `--tools read,grep,find,ls` (no bash, edit or write tool) |
| `openclaw`, others | none that run-ai knows: the harness follows its own settings (a task `run-<x>` gets `yes` from `--yes` itself) | told to change nothing; nothing enforces it |

The same setting given after `--` (`-- --permission-mode acceptEdits`) is your own choice for that run and is left
alone.

**With `all`**, the session is told that it may change the memory and skills of the used artifacts where they are.
After the run, run-ai lists what changed there, writes `<artifact>/!AI/log/<stamp>.applied.json` (what, when, from
which project - the same record an applied proposal leaves) and saves the version every changed or deleted file had
before the run under the project's `!AI/log/<stamp>.before/<alias>--<UID>/`. To take a change back, copy the file from
there. This is the guard's mode `keep`; `--context_guard=<mode>` still overrides it (`--write=all
--context_guard=restore` lifts the harness's questions and keeps the proposals).

**What it means.** With `project` and `all` nothing technical stands between the session and any command the harness
can run - a push, a delete outside the project, an installation - and with `all` a weak model can spoil a memory that
many projects read (the saved versions are the way back). Rules such as "commit only on my word" then hold as
instructions in the memory, not as a barrier. `none` relies on the harness's own read-only mode where it has one.

## Changing a used artifact: proposals in `!AI/pending`, `--apply_pending`, the context guard

Unless a run is given write access to them (`--write=all`, the section above), the memory and skills of the artifacts
a project uses stay **read-only for a run** and are changed **only on the user's word**. run-ai does this itself, with plain files and the standard library, so it is the same for every
harness, platform and permission mode and for whoever runs the project on another machine - no setting of a harness
or of one PC is involved (a harness's own permission rule covers one harness, its path syntax one OS).

Why it is needed. A project that uses another artifact (`ai_uses`, `--context`) is given that artifact's memory and
skills to read. Nothing writes there by itself - run-ai writes only into the project's own `!AI`, Claude's memory goes
to the project's `!AI/memory`, Codex's own memory is off and its state is in its home, OpenCode has no memory - but the
session can decide to edit a file there, and what stands in its way depends on the harness and on how it was started:

| Harness | How it gets the used artifacts | What stops a direct edit there, without the guard |
|---|---|---|
| `claude` | the context text in the system prompt; `--add-dir` on each artifact (to read a memory on demand); `--plugin-dir` for their skills | `--add-dir` makes them working directories: asked in the default mode, accepted without a question in accept-edits mode and under `--yes`, left to a classifier in auto mode |
| `codex` | the context text in front of the prompt; it opens the files itself. No `--add-dir` | its sandbox keeps writes inside the project - unless `--yes` (`--dangerously-bypass-approvals-and-sandbox`), often the only way it can write at all on Windows |
| `opencode` | the context file among its `instructions` | nothing: no sandbox, and `--yes` (`--auto`) approves what is not denied |
| `antigravity`, `gemini` | the context text in front of the prompt; the artifacts join the workspace (`--add-dir`, `--include-directories`) | their own approval modes |
| `hermes` | the context text in front of the prompt; it opens the files itself | its approval modes (`smart` by default; `--yes` is `--yolo`) |
| `vibe` | the context text in front of the prompt; it opens the files itself | its default agent's approvals (`--yes` is `--auto-approve`) |
| `pi` | the context text in front of the prompt; it opens the files itself | nothing: Pi has no approvals and no sandbox |

So the rule cannot rest on the harnesses. It rests on three steps that run-ai takes for all of them.

**1. A session proposes.** Every harness is told the rule in the orientation, and each used artifact is listed with
its staging folder. The session writes the new version under the project's own `!AI/pending/<alias>--<UID>/`, with the
path the file has under the artifact's `!AI`:

| Staged file | Meaning |
|---|---|
| `memory/<name>.md`, `skills/<skill>/SKILL.md` | the whole file: a new one, or the replacement of one |
| `<file>.append` (e.g. `memory/MEMORY.md.append`) | lines to add to an existing file; lines it already has are skipped, its line ends are kept |
| `<file>.delete` (empty) | remove that file |
| `_note.md` | why - shown before applying, never applied |

Only `memory/` and `skills/` can be proposed; anything else is listed as refused. The folder name is
`<alias>--<artifact UID>` from the cRef, so it is the same on every machine.

**2. The user applies.**

```bash
cxt run-ai --pending            # what is staged, with the difference each proposal would make; nothing changes
cxt run-ai --apply_pending      # the same, then one question per artifact: Apply N change(s) to <artifact>? [y]es, all / [e]ach, one by one / [N]o
cxt run-ai --apply_pending -q   # without the question (also --yes); with nobody to ask and neither flag, nothing is applied
```

Applying writes the files into the artifact, leaves `<artifact>/!AI/log/<stamp>.applied.json` there (what, when, from
which project) and `!AI/log/<stamp>.apply_pending.md` in the project, and removes what it applied from the staging
folder. A folder under `!AI/pending` that matches no artifact the project uses is named and left alone.

**3. The guard checks every run.** Before the harness starts, `memory/` and `skills/` of each used artifact are
snapshotted; when it is back they are compared. For what changed without going through a proposal:

| `--context_guard=` | A direct change |
|---|---|
| `ask` (default with `--write=ask`) | you are asked, per artifact: *Keep them? [y/N]*. Yes: kept, and recorded like an applied proposal. No - or nobody to ask (`-q`, `--yes`, no terminal, an API call): as `restore` |
| `restore` (default with `--write=project` and `none`) | is turned into a proposal under `!AI/pending` (nothing is lost) and the file is put back as it was before the run |
| `report` | is listed in the run record and on the console; nothing is touched |
| `keep` (default with `--write=all`) | stays: listed, recorded in the artifact like an applied proposal, the version before the run saved in the project's `!AI/log/<stamp>.before/` |
| `off` | is not looked for |

Why a question and not a silent restore: a run cannot tell *who* changed a file. A `git pull`, a sync or your own edit
during a long interactive session looks exactly like an edit of the session, and putting such a file back would hand
the older version to the next sync. Two cases are recognised and left alone: what `--apply_pending` wrote in the
meantime (its record says so), and the changes of an artifact that was itself run as a project during that time (its
conversation records) - its own session writes its own memory. A direct change to a file that already has a staged
proposal is kept aside in `_direct-<stamp>/` instead of replacing the proposal. The run record and the task result
(`context_changes`, `pending`) carry what was found.

How "in the meantime" is told: by the records, the way the changes are - not by file times or by the clock. With the
files, the snapshot keeps the artifact's `applied` records (their names and content) and the runs of its conversation
records. After the run, a record that is new or reads differently was written since, and the changes it names have
your word; a run that is new was started since, and one that had no end at the snapshot and has one now ended since.
A record that was there before the run approves nothing the run does: the same change made again is a new change.
This holds where the files of a project are stamped by another clock than the one of the machine that runs run-ai -
a Windows drive inside WSL2, a network share, a folder mounted into a container - in another time zone, or only to
the whole second.

**An example.** A project `project::my-app` uses `project::shared-rules`. Its session learnt something that belongs to
the shared rules, and wrote three files under its own `!AI`:

```
!AI/pending/shared-rules--0a1b2c3d4e5f6a7b/_note.md
!AI/pending/shared-rules--0a1b2c3d4e5f6a7b/memory/release-checklist.md
!AI/pending/shared-rules--0a1b2c3d4e5f6a7b/memory/MEMORY.md.append
```

```
> cxt run-ai --pending
RUN-AI: changes staged for the artifacts this project uses (<my-app>/!AI/pending)

  project,1d3c5e7f9a2b4c6d::shared-rules,0a1b2c3d4e5f6a7b
    in <shared-rules>/!AI
    note: the release checklist the team agreed on ...
    APPEND  memory/MEMORY.md
        + - [Release checklist](release-checklist.md) — the steps before a release ...
    NEW     memory/release-checklist.md
        + ---
        + name: release-checklist
        ...

  "cxt run-ai --apply_pending" shows them again and applies them on your word
```

`cxt run-ai --apply_pending` shows the same, asks *Apply 2 change(s) to ...shared-rules...? [y]es, all / [e]ach, one
by one / [N]o* and applies on "y": the memory and the index line are in `shared-rules`, an `applied.json` is in its
`!AI/log`, an `apply_pending.md` in the project's, and the staging folder is gone. "e" asks for each change
(*NEW memory/two.md? [y/N]*), and what is not applied stays staged.

**The words of a listing:** `NEW` a file the artifact does not have; `CHANGE` a replacement, shown as a unified
difference; `APPEND` the lines that would be added; `DELETE` a removal; `SAME` the artifact has it already (cleared
when applying); `REFUSED` a path outside `memory/` and `skills/`.

**What is left behind, and where:**

| Record | Where | Says |
|---|---|---|
| `<stamp>.applied.json` | `!AI/log` of the artifact that was changed | what was applied (path, action, sha1), when, from which project; also what the guard kept on your word |
| `<stamp>.apply_pending.md` | `!AI/log` of the project that proposed | which artifact got which change |
| the lines "context guard: ..." | the run record `!AI/log/<stamp>.<harness>.run.md` and the console | the guard's mode at the start; after the run every direct change and what was done about it; how many proposals wait |
| `context_guard`, `context_changes`, `pending` | the task's result (`-j`) | the mode, the direct changes found, the number of waiting proposals |
| `write`, `write_from` | the task's result (`-j`) and the row "write" of the run record | what the run could write, and whether a flag, `--yes` or the config said so |
| `<stamp>.before/<alias>--<UID>/` | `!AI/log` of the project | with `--write=all`: the version each directly changed or deleted file of a used artifact had before the run |

**Questions that come up:**

- *Reject a proposal?* Delete its file under `!AI/pending` (or the whole `<alias>--<UID>` folder). Nothing else knows about it.
- *Change it before applying?* Edit the staged file; `--pending` shows the new difference.
- *Apply only some?* The question is per artifact, for all its proposals: move the others out of the folder first.
- *Where is it run?* In the project that staged them - the proposals live in that project's `!AI/pending` - or from
  anywhere with `--project=<cref>`.
- *A used artifact I do want changed by hand, or by a pull, during a session?* Answer "y" to the guard's question, or
  run with `--context_guard=report` / `off`.
- *The project's own memory?* Never guarded: a session writes its own `!AI/memory` and `!AI/skills` freely.

**Limits:**

- The guard looks when the harness is back, not while it runs: a direct change exists until then, and a run-ai that
  is killed never looks.
- It covers `memory/` and `skills/` of the used artifacts, nothing else in them: their `log/`, `codex/` and the
  artifact's other files are not compared.
- A file above 8 MB is fingerprinted but not kept, so it is reported and cannot be put back.
- An artifact counts as "running its own session" for 48 hours after a run of it that has no end (a crash leaves
  none); its changes are then reported and left. This is the one place where a recorded time is compared with the
  clock of the machine, with two days to spare.
- An `--apply_pending` that is writing its files at the very moment a run ends can be seen half done: the files are
  there, their record is not yet. The run then treats them like any direct change (asks, or puts them back and
  stages them again - nothing is lost).
- `--add-dir` still gives Claude write access to the used artifacts; the guard is what undoes a write, not what
  prevents it.

## Login or a gateway: `--gateway`, `-gw`, `-ln`, the project, the config

A harness reaches its models through the tool's own account (a Claude subscription, a ChatGPT login: `login`) or
through an `ai.gateway` artifact - a company's gateway (Azure API Management in front of OpenAI and Anthropic), a
vendor's API key, a llama.cpp or vLLM server here or on a host (`cx ai.gateway ls`). The same Claude Code, Codex or
OpenCode; the bill moves, or the model is local. The choice for a run, in order:

1. the flag: `--gateway=<alias>` (`-gw=<alias>`), `-ln` = login. A bare `-gw` shows the gateways of this machine
   and asks which one (Enter = this machine's default); where nobody can be asked (`-q`, no terminal) it takes this
   machine's default. `-ln` together with a gateway flag is an error;
2. what the project ran with last: `run_ai_config.gateway` of its `_desc.yaml` (above), with its harness;
3. what the project declares: `ai_gateway: <alias> | login` in its `_desc.yaml` - a company's work item says its
   gateway, a task that needs the claude.ai connectors (a CRM, Microsoft 365) says `login`;
4. this machine's `config::default`: `run_ai_gateway_<harness>: login | <alias>` per harness, else `run_ai_gateway:
   true` with `run_ai_gateway_name: <alias>`;
5. `login`.

This machine's default is set and removed from the command line (`cx ai.gateway default` shows it):

```
cxai --gw_default=acme "..."      # through acme, and acme becomes this machine's default (bare: choose from the list)
cxai --gw_unset "..."             # this machine has no default gateway any more; the run goes on with what then applies
cx ai.gateway default acme        # the same without a run;  cx ai.gateway default --unset
```

A gateway that is not on this machine - named by a flag, recorded or configured - stops the run before anything is
started; it is never replaced by another one or by the login.

Every run says what it talks to, and why, in its header before the harness starts (since 2026-11-19):

```
        gateway: none - codex on its own login, its own account pays (config run_ai_gateway_codex)
        gateway: local-acme (the flag --gateway) - http://127.0.0.1:8401/local-acme -> acme; a key: x-api-key
```

A pass-through shows where it sends the traffic (`-> <upstream>`) and who pays: a key's gateway, or the harness's own
login through it (`auth.header: login`).

Only Claude Code, Codex, OpenCode and Pi take a gateway. The general default (`run_ai_gateway`) is for them: another
harness (vibe, gemini, agy, hermes, openclaw) runs on its own login then, with a note, and `--list_models` shows its
own models. A gateway chosen for the run, the project or the harness is an error for it (`-ln` for its own login).

A gateway run of Claude Code drops the user's own Anthropic credentials first (`ANTHROPIC_*`, `CLAUDE_CODE_OAUTH_TOKEN`,
the provider switches `CLAUDE_CODE_USE_*`), which would compete with the gateway's key; Codex, OpenCode and Pi keep the
user's keys in a gateway run (they name the gateway's provider, where those keys do not compete).

```
cxai -gw "..."                                   # the gateways of this machine to choose from (nobody to ask: its default)
cxai -ln "..."                                   # the tool's own account, whatever the config says
cxai --gateway=llama-cpp-local "..."             # a local model (cx task run run-llama-cpp-server starts the server)
cxai --harness=codex --gateway=acme --list_models   # what Codex can use through that gateway, every model of its catalog
```

The task `set-ai-gateway` makes the choice and gives the harness task what it needs (the environment, Codex's
provider words, OpenCode's providers, the default model); the key comes from the `secret` artifact the gateway names
and goes into the tool's environment only. Every run record carries the gateway beside the harness, the model and the
effort. Claude Code takes a gateway's key through an `apiKeyHelper` in its `--settings` (never as `ANTHROPIC_API_KEY`,
which beside a claude.ai login made it warn at every start), and has no claude.ai connectors on a key: they are
switched off in the same settings and a gateway session says so in its notes - `-ln` for a session that needs them. Claude Code speaks the Anthropic wire only, Codex the Responses wire, OpenCode both; a
gateway's catalog is filtered by the wire the harness speaks.

**Which run a request comes from (since 2026-11-19).** run-ai puts the cMeta artifact it runs from, its conversation
and its run into `CMETA_AI_RUN` (`project=<cRef>;conversation=<id>;run=<stamp>`). A gateway that asks for it with
`run_header` - a server of one's own that keeps a line per request - is sent it by the harness with every request, so
that each line names the session it belongs to ([ai.gateway](../../category/ai.gateway/README.md)); no other gateway
ever is.

**What the run was started with (since 2026-11-22).** The same reference goes on with the settings of the run, each
`key=value` and percent-encoded like the three before them, so that such a server's lines can be compared by them:
`cache_minutes` (the lifetime of the prompt cache the run asked for; left out when the harness decides), `mode`
(`interactive` or `prompt`), `cmeta` and `aops` (the versions of the engine and of this repository), `context` (the
estimate of what run-ai hands the harness, in tokens), `harness`, `model` and `effort` (as given to run-ai; left out
when the harness chooses), `write`, `resumed` (`yes`, `handover` or `no`), `uses` (the number of context sources) and
`host`. They are in the order of what matters most: a reader that keeps only the first pairs keeps those. A key is
lower-case letters and `_`, at most 16.

**What a run inherits (since 2026-10-30).** A session that runs through a gateway and starts another agent no longer
hands it the gateway. A gateway run names the variables it puts into its process (`CMETA_AI_GATEWAY_VARS`), and every
harness task - Claude Code, Codex, OpenCode, OpenClaw, Gemini CLI, agy, Hermes, Mistral Vibe, Pi - drops those of a
parent's gateway first. A login run of Claude Code, Codex, OpenCode or Pi also drops what that harness reaches its models with, wherever it
came from: Claude Code the `ANTHROPIC_*` variables (keys, URL, the `DEFAULT_*_MODEL` names) and its provider switches
(`CLAUDE_CODE_USE_BEDROCK`, `_VERTEX`, ...), Codex `OPENAI_*` and
`AZURE_OPENAI_*`, OpenCode and Pi those of every provider they read (Anthropic, OpenAI, Azure, Mistral, Gemini and Google API
keys, OpenRouter, Groq, DeepSeek, xAI, Together, Fireworks, Cerebras). The run says which names left (names only). The
user's own keys stay for the other harnesses, whose keys are one of their ways in (`GEMINI_API_KEY` for Gemini CLI,
Hermes' providers); `GOOGLE_CLOUD_PROJECT` stays everywhere (Gemini's Code Assist login needs it). The list lives in
one place: `category/task/api/ctask.py` (`drop_provider_variables`).

## The prompt cache: `--prompt_cache_minutes`

Every request of a harness sends the whole conversation again. The model's provider keeps what it has read in a
prompt cache and bills the repeat as a cache read, a small part of the input price. The cache lives for a time that
starts again with every request: a request that comes later pays for the whole conversation once more, as a cache
write. How long it lives is the harness's to ask. Claude Code asks for 1 hour on a Claude subscription and for 5
minutes on a key (an API key, a gateway, a cloud provider), where a 1-hour write costs more than a 5-minute one.

```bash
cxai --prompt_cache_minutes=60          # ask for the 1-hour cache
cxai --prompt_cache_minutes=5           # ask for the 5-minute cache
```

What a run asks for, in this order:

1. `--prompt_cache_minutes=<minutes>`;
2. a variable of the environment that decides it for the harness (Claude Code: `CLAUDE_CODE_PROMPT_CACHE_TTL`,
   `FORCE_PROMPT_CACHING_5M`, `ENABLE_PROMPT_CACHING_1H`) - one's own choice: the harness follows it, run-ai sets
   nothing;
3. what the last run of the conversation with this harness asked for: a conversation keeps its lifetime, since a
   provider writes the whole conversation again when the lifetime changes - choose it when the conversation starts;
4. on a key - a gateway that sends one - the key `prompt_cache_minutes` of the config `task-run-ai`: 60 when it is not
   there, `0` to leave it to the harness;
5. else - a run on the harness's own login, also through a gateway that passes the login on - the harness decides.

Every run says which it is, under the gateway's line:

```
        prompt cache: 60 min - the default of a run on a key (cx config set task-run-ai --meta.prompt_cache_minutes=<minutes> changes it, 0 leaves it to the harness)
        prompt cache: 5 min - the flag --prompt_cache_minutes
        prompt cache: 5 min - the conversation keeps what its last run asked for (--prompt_cache_minutes changes it)
        prompt cache: the harness decides (a run on its own login)
```

- **A lifetime is one the harness takes, never rounded.** Claude Code takes 5 or 60: `--prompt_cache_minutes=30`
  stops the run and names them, before anything is written. So does such a value in the config.
- **A harness is told the way its own task declares, by its version.** `run-claude` has the block `prompt_cache` in
  its `_desc.yaml`: the ways, the newest first, each with the first version that has it. Claude Code 2.1.243 and later
  takes the setting `promptCacheTtl`, which goes into the session's `--settings`; 2.1.108 to 2.1.242 takes one
  lifetime for the whole session through a variable; an older one cannot be told, so the flag is an error for it. The
  version is the one the program itself reports, since Claude Code updates itself in place.
- **A flag wins over one's own variables**: they are not passed on to the session, and the run says which.
- **A harness whose task declares no way keeps its own lifetime** - Codex, OpenCode and the others today. The flag is
  an error for it; this machine's default is simply not applied.
- **It is the lifetime of the session's own conversation.** What a harness starts beside it (Claude Code's subagents)
  keeps the harness's own.
- **Where it is kept:** the run record (`prompt cache`), the run in the conversation (`prompt_cache_minutes`), the
  answer of the task (`prompt_cache_minutes`, `prompt_cache_from`) and the run reference a gateway of one's own is
  sent (`cache_minutes`). The line "the harness's prompt cache is probably still warm" of the next run reads the
  lifetime the last run asked for.
- **Which to choose.** The long lifetime pays when the requests of one conversation are often more than 5 minutes
  apart: a person who reads and answers, a command that runs for ten minutes, a wait for a background task. The short
  one is cheaper for a run that is one uninterrupted loop. With the 1-hour cache Claude Code (2.1.314 and later, on a
  key too) also summarises a long conversation that is left idle, shortly before its cache would expire - its own
  setting `idleCompaction`, on by default.

`cx task run run-claude --prompt_cache_minutes=<5|60>` sets it for a run of that task alone; there nothing is set
without the flag.

## The screen and the auto-compact window: `--main_screen`, `--autocompact`

```bat
cxai --main_screen                  rem the harness on the terminal's main screen: what it shows stays in the history
cxai --main_screen=no               rem the harness's own choice, also in a terminal that asks for the main screen
cxai --autocompact=400k             rem the harness summarises its conversation at 400k tokens (auto: its own window)
```

**The screen.** A harness on the terminal's alternate screen (Claude Code's fullscreen renderer, Codex's TUI) redraws
its window in place: nothing it shows reaches the history one scrolls back to. What an interactive run asks for, in
this order: the flag; else the terminal itself (`CMETA_NO_ALT_SCREEN`: every session of `/ai.sessions` sets it, and the
page adds `--main_screen` to the run-ai lines of the sessions this machine holds); else the key `main_screen` of the
config `task-run-ai`; else the harness's own setting. The harness tasks keep claude (its classic renderer), codex
(`--no-alt-screen`) and hermes (`--native` with `--tui`) there; another harness is said to have no known way. A prompt
run has no screen. The header says it (`screen: main - the flag --main_screen`), the run record and the conversation's
run entry (`main_screen`) keep it.

**The auto-compact window.** The size at which the harness summarises its conversation: every request reads the whole
conversation again, so a smaller window makes each one cheaper - and summarises more. The flag, else the key
`autocompact` of the config `task-run-ai` (not set or `0`: the harness's own window). A harness is told the way its
task declares (the block `autocompact` of its `_desc.yaml`): run-claude gives Claude Code its own `--autocompact` from
version 2.1.304 (at least 100k tokens; an older one cannot be told: an error). A value below the harness's
`min_tokens`, or a harness whose task declares no way, stops the run before anything is written (the config is then
not applied). The header, the run record and the conversation's run entry (`autocompact`) say what was asked.

**The harness's own settings in the run reference.** After the run's own settings (`cache_minutes`, `mode`, ...)
`CMETA_AI_RUN` carries `screen`, `autocompact` and what the harness itself is set to - the block `run_settings` of its
task's `_desc.yaml` names its settings file (`CLAUDE_CONFIG_DIR`, `CODEX_HOME` when set), the keys read there and the
variables of the run's environment, each with its key in the reference (`h_compact`, `h_idle_compact`, `h_sub_cache`,
`h_effort`, `h_tui`, `h_sub_effort`, ...). Nothing else of the file is read; a value is cut at 40 characters. So a
gateway of one's own that keeps the reference can compare requests by the settings they were made under.

## Signing a harness in: `--login`, `--login_status`

```
cxt run-ai --login                                  # claude: its tool set up when missing, then "claude auth login"
cxt run-ai --login --harness=codex                  # codex login --device-auth: a URL and a code, any browser
cxt run-ai --login --on=<host>                      # on another machine, from a terminal here
cxt run-ai --login_status [--harness=...] [--on=<host>]    # is it signed in there?
```

A login goes through the harness's tool (`cx tool run <tool> -- <words>`), so a machine without the tool gets it
first (`-q`: without asking). The words are facts of each tool's `_desc.yaml`: `login:` and `login_status:`.

| Harness | `login:` | `login_status:` |
|---|---|---|
| claude | `auth login` (a URL to open, a code to paste back) | `auth status` |
| codex | `login --device-auth` (a URL and a one-time code: no local callback port, so it works over ssh, the code can be entered on a phone) | `login status` |
| opencode | `auth login` (a provider's key) | `auth list` |
| openclaw | `onboard` (its guided setup) | `models status` |
| hermes | `model` (an inference provider) | - |
| antigravity, gemini | an interactive start: sign in, then quit | - |

A login needs a terminal (it asks, or shows a code): run in a background or without one, `--login` refuses with
the way to do it. Through `--on=<host>` from a terminal, the terminal goes along (ssh -t).

Codex's device code needs "device code sign-in" turned on in ChatGPT's Settings > Security (a workspace: by its
admin); until then ChatGPT answers "Enable device code sign-in for Codex ... in ChatGPT Security Settings". Without
that setting, sign in with Codex's browser login through a forwarded port: `cx host ssh <host> --forward=1455`, then
there `cx tool run codex -- login`, and open the URL it prints in this machine's browser.

## A message to another session: `--send`, `--to`

```bash
cxt run-ai --send="Please re-read the notes of D5" --to=0123456789abcdef          # the UID of the other project
cxt run-ai --send="..." --to="project::my-app"                                    # or any cRef: alias, alias,UID, the UID
cxt run-ai --send="..." --to="{{{project::my-app,0123456789abcdef}}}"             # ... {{{...}}} too
cxt run-ai --send="..." --to=<UID> --conversation=20261221-0900                   # two live runs of it: which one
cxt run-ai --send="/compact" --to=<UID> --as_typed                                # the text alone (a slash command, an answer)
```

The text is typed into the console of the live run of that project on this machine, as if typed there, and Enter a
moment later (a harness that reads a fast burst of keys as a paste takes the text whole first; a newline in the text
adds a line in Claude Code's prompt). Made for the user's sessions to hand each other a message on the user's word -
"send xyz to session <UID>" - by the UID of the project, which stays when its name changes (2026-12-21).

- **Which project.** `--to` is resolved as the engine resolves a cRef (`cx utils find_by_cid`): the UID alone,
  `category::artifact` with an alias, `alias,UID` or the UID on either side, `{{{...}}}`. Exactly one artifact, else
  an error that names them.
- **Which run.** run-ai's own marker of a run (`!AI/log/<stamp>.running`) of this machine whose process is still the
  one that wrote it - the run this command runs in left out (`CMETA_RUN_AI_MARKER`). None: an error, naming the runs
  other machines recorded. Two: an error that names them; `--conversation=<id or prefix>` chooses. A run started with
  a prompt reads no input: refused. Never the first or the newest of several.
- **Who sends it.** In front of the text: `[a message from the AI session of <cRef> (conversation <id>, <harness>, on
  <host>), sent with cxt run-ai --send]` - the run this command runs in, from its `CMETA_AI_RUN` - or `a terminal of
  <host>, not an AI session`. `--as_typed`: the text alone.
- **How.** `console_input.py`, started with no console of its own, attaches to the run's console for a moment
  (AttachConsole), writes key events into its input (WriteConsoleInputW) and leaves; characters for a program that
  asked for VT input (Claude Code), each character's key on this keyboard for one that reads key records. Standard
  library only. The same way as the page cserver.ai.sessions types into such a console.
- **Not covered.** A run of Linux or macOS (a terminal cannot be typed into from outside; a run in GNU Screen could
  be, not built), a run of another machine. From Git Bash a text that starts with `/` is turned into a path by the
  shell: `MSYS_NO_PATHCONV=1 cxt run-ai --send="/compact" ...`.

## Several machines: the `!AI` folder in a sync

`!AI` travels with the project (a bisync between two machines, a copy to another): run-ai resolves the project and
its `ai_uses` by cRef on every run, the per-run files that name paths are rewritten by every run, and a
conversation continues on any machine (the native sessions of Claude Code and Codex travel as copies in
`!AI/sessions` and are resumed natively; a session of another harness exists on the machine that made it, and
elsewhere the transcript is handed over). What run-ai does about two machines on one project:

- **The host in every record.** Each run of a conversation says on which machine it was made (`runs[].host`, the
  hostname; `--conversations` shows `on <host>`); the run record has a `host` row.
- **A marker while a run lives.** `log/<stamp>.running` (the conversation, the harness, the host, the pid) exists
  from the moment the records are written to the end of the run, also when the harness dies. It also says where the
  run writes: `project` and `areas`, the project's folder and the `!AI` of the artifacts it uses. `cx host sync` leaves
  those folders out of a two-way sync while the run lives, on this machine and on the host, and says so; the next
  sync after the run carries them. The session itself gets `CMETA_RUN_AI_MARKER`, the path of its own marker, so a
  sync started inside it does not leave its own folders out. A marker of this machine is a live run only while its
  process is the one that wrote it - the marker is from after the machine's last start, and the process did not begin
  after the marker was written: a process number is given out again, and a marker left by a run that was killed
  would otherwise say "running" for good. The next run of the
  project looks at the markers: one of this machine whose run is gone is removed; one of another machine is
  reported - "a run of this project is recorded as running on <host> since ..." - in the console, the run record and
  the orientation (the agent is told to add to the memories rather than rewrite them). No question by default:
  `--other_runs=ask` asks (`-q` or no terminal: refuses; `--yes` goes on), `--other_runs=refuse` refuses; the config
  key `other_runs` is this machine's default. A marker older than two days is reported as probably over (delete it
  if so) and never refuses.
- **The two copies the sync keeps.** rclone bisync keeps a file changed on both sides as `<name>.conflict1` and
  `<name>.conflict2` and takes the name itself away. For run-ai's own records this is folded back at the start of
  every run and of `--conversations`: the copies of `<id>.conversation.json` are merged into one (the runs by stamp -
  a run with an end wins - every session of every harness, the one started last current) and removed; the copies of
  `<id>.transcript.md` are read for the segments this machine cannot export (the longest copy of each) when the
  transcript is written again, then removed. For memories and skills the copies are listed - in the console, the
  run record and the orientation - and the agent is asked to merge each pair into the file's own name and delete
  the copies (`MEMORY.md`: rebuilt from the memory files).
- **A run on another machine, from here.** `--project=<cRef>` resolves the project on whichever machine runs it, so
  the task engine's delegation starts a run-ai there and, with `--on_detach`, leaves it running after this
  machine sleeps or goes away (a session of its own, its output in `~/cmeta-detached/<run id>.log` there):

  ```
  cxt run-ai --project="work::<item>" --new --write=project -q "<the request>" --on=<host> --on_detach
  cx host run <host> "tail -n 30 ~/cmeta-detached/<run id>.log"      # how it goes
  cx host sync <host> --repos=<repository> -q                          # its records, transcript and files back here
  ```

  The project's repository travels by a bisync (a partial one: `artifacts:` in the host's sync entry); the harness
  is signed in on that machine once.
- **Locations are written as references.** The orientation tells every harness to write a location inside a cMeta
  artifact as `{{{<category>::<artifact alias>,<artifact UID>}}}/<relative path, forward slashes>` - the braces
  stand for that artifact's folder on whichever machine reads the text (`cx utils find_by_cid` resolves them; a
  repository root is `{{{repo::<alias>,<UID>}}}`) - and a path outside cMeta as a full path that names its machine.

### Codex's own state: at home

The rule for every harness: **a synced `!AI` holds files with unique names that one run writes; a harness's live
databases stay in its own store on each machine.** Codex keeps two things. Its sessions are the *rollout* files of
`CODEX_HOME/sessions/<year>/<month>/<day>/`, one per session, uniquely named - run-ai copies a session's rollout to
`!AI/sessions/codex/` after each run and puts it back before a resume on another machine, which is all
`codex resume` needs: Codex resumes a session its store never listed and lists it again, history whole. On top of
them Codex builds an index and working state in SQLite, under fixed names (`state_5.sqlite`, `thread_history_1.sqlite`,
`logs_2.sqlite` ...). That state stays in `CODEX_HOME`.

Until 2026-11-17 run-ai put it into the project by default (`CODEX_SQLITE_HOME=<project>/!AI/codex`). It did not do
what was meant:

- Pointed at a new folder, Codex rebuilds the index from every rollout of the machine: each project got the list of
  all the machine's sessions, with folder, title and first message (299 threads in one project, 2 of them its own).
- Codex's shared background server (`codex app-server`, one per `CODEX_HOME`, alive for days, used by interactive
  sessions) keeps the folder it was started with: the sessions of every project were then recorded in one project's
  folder, and its files stayed open.
- A database of a fixed name that two machines change is a conflict in a sync, and on Windows an open one cannot be
  moved.

What is left of it and what to do once:

- An `!AI/codex` folder of those runs is read for their sessions (the transcript of one never resumed since) and no
  longer written. It can be deleted when its conversations are over: the rollouts and the transcripts hold them.
- On a machine where interactive Codex sessions ran under the old default, stop the background server once, with no
  Codex session open: `codex app-server daemon stop`. An interactive run says so when it finds its session in no store
  run-ai reads ("its background server keeps its state in another folder").
- `--codex_state=project` still keeps the state in the project - a self-contained folder for a test; an interactive
  session then runs with `--no-daemon`, so that it owns that folder and lets go of it.

Codex's own memory across sessions (its feature `memories`) is drawn from every session of the machine: run-ai's
runs pass `--disable memories` (`-- --enable memories` switches it on, on your word).

### Interactive sessions that survive an SSH disconnect

```console
cxt run-ai --project="work::my-project" --on=my-host --on_screen
cxt run-ai --project="work::another-project" --on=my-host --on_screen=another-task
```

The bare flag or `--on_screen=` names the screen `run-ai`. An explicit name selects another session. Repeat the same command
to reconnect after closing SSH or hibernating the client. An existing screen keeps its original run-ai,
project and prompt; reconnecting does not start another process or submit the prompt again. Existing window
titles show the project before attaching. Use separate names for independent projects.

`Ctrl-a d` detaches; the harness's normal quit command lets run-ai save its records and finish, ending the
screen when its last window closes. A later invocation starts run-ai again with its usual conversation rules.
Screen names identify live terminals, not conversation IDs. For a persistent shell instead, use
`cx host ssh my-host --screen` (default name `cx-host`) or `--screen=my-shell`.

GNU Screen runs on the target POSIX host and is detected or installed through cMeta. A client terminal is
required; native Windows targets are refused. Do not combine `--on_screen` with `--on_detach`, `--on_pull`,
`--on_rm` or `--on_isolated`. The project's normal sync brings its files and records back afterward.

## What stays as it is

- **`CLAUDE.md` discovery is Claude's own**, and `run-ai` leaves it alone: `~/.claude/CLAUDE.md`, the `CLAUDE.md`
  files from the project folder upwards, `--add-dir` folders. `--settings '{"claudeMdExcludes":[...]}'` after `--`
  drops a named file for one run while keeping every other setting and the hooks. The rules of a machine are **not**
  duplicated into `!AI`.
- **One memory folder per run.** With the memory in the project, the memories of `~/.claude/projects/<slug>/` are not
  loaded for that run (except through the seed). A shared set (who you are, how you work, the rules of a codebase) is
  what `ai_uses` gives.
- **Native sessions** stay in the harnesses' own stores on this machine, in the home - Codex's too since 2026-11-17;
  Claude Code's and Codex's are also copied into `!AI/sessions`, so they travel; the conversation file names them and
  the transcript is the portable copy.

## Git

`run-ai` never runs git. `!AI` is a folder inside the artifact: in a private repository you may commit it (the
knowledge travels with the project); in a public or shared one, ignore it with the `.gitignore` line `\!AI/` - escaped,
because a leading `!` means "negate" in gitignore (cmeta-aops ignores it). `codex exec` refuses to run in a folder that
is neither a git repository nor a trusted project, so `run-ai` adds `--skip-git-repo-check` to one-prompt Codex runs.

## Tests

```bash
python -m pytest tests -q -p no:cacheprovider -k "run_ai or import_ai or run_agy or run_openclaw"
```

In the repository's hermetic suite (`tests/cmeta_aops_basic_tests/`; no network, no harness, a throwaway
`CMETA_HOME`):

| File | What it covers |
|---|---|
| `test_run_ai_pending.py` | the proposals and the guard, on plain folders |
| `test_run_ai_screen_compact.py` | `--main_screen` and `--autocompact`: where each decision comes from, Claude Code's window by its version, the settings of Claude Code and Codex a run records (nothing else of their files) |
| `test_run_ai_prompt_cache.py` | `--prompt_cache_minutes`: what a run asks for and where that comes from, what Claude Code is told by its version, the run's settings in the run reference |
| `test_run_ai_context.py` | the `--context` entries, cRef matching, the `ai_uses` values, this machine's mapping, the seed, folder names with brackets, the harnesses and their model lists |
| `test_run_ai_conversations.py` | the conversation files, how each harness starts and resumes a session, the Claude and Gemini session readers, the transcript, the hand-over |
| `test_run_ai_engine.py` | the task through the engine with a stand-in harness that calls no model: records, conversations, context sources, the config artifact, the seed, the write modes, proposals and the guard end to end |
| `test_run_agy_gemini.py` | the event streams of Antigravity CLI and Gemini CLI turned into text and token counts; what a failed Gemini run is told |
| `test_run_openclaw.py` | OpenClaw's `--json` result turned into the reply and the token counts (from Claude Code's own session for the `claude-cli` provider) |
| `test_import_ai.py` | import-ai: what is copied, skipped and replaced, the index, the manifest, the record |
| `test_run_ai_send.py` | `--send`: the keys as a console takes them; the run found by the UID or any cRef, two live runs refused and chosen by `--conversation`, a run with a prompt refused; on Windows a message typed into a throwaway console for real |

A dry run (`--dry_run -j`) shows a real setup without starting a harness: the context with the kind of each
source, the estimate and the limit, the flags, the notes.

## Not covered

- OpenClaw is checked live with the `claude-cli` provider (OpenClaw 2026.6.10: new sessions, resume, the
  transcript, hand-overs both ways), not with an API-key provider, whose tool calls may be written differently in
  its session file. Its terminal UI (`--interactive`) was started on a run-ai session key (it attaches to that
  session) but not used for a whole conversation, since it takes no `--model` and the default model of the test
  machine had no key. Antigravity's transcript is a best
  effort (protobuf store). Gemini CLI's flags, event stream and session files are checked against the CLI itself and
  runs that fail on purpose, not against a session with a licensed account.
- The write modes are checked live with Claude Code (`ask`, `project`, `all`, `none`), Codex (`ask`, `all`, `none`),
  OpenCode and Antigravity (`all`, `none`). Gemini's plan mode is taken from the CLI's own help and not run;
  OpenClaw has no switch. In its plan mode a one-prompt Antigravity run writes nothing but may also give
  no answer (it stops at the first tool it cannot ask about).
- Only Claude writes `!AI/memory` by itself; the other harnesses write memories there by following the orientation.
- No check yet that a used artifact's layer allows it to be read from the project (a shared repository reading a
  private artifact through its own files is prevented by convention and by the mapping living on one machine).
