# AGENTS.md — Working context for AI agents on `cmeta-aops`

> Canonical brief for AI coding agents. Keep it short, factual and current.
> This is a **cMeta content/plugin repository**, not the engine.

## 1. What this repository is

**`cmeta-aops`** is a **cMeta content/plugin repository** for AI Operations
(AIOps): a collection of *artifacts* that install and run tools, datasets,
models and multi-step workflows in a portable, unified way across OSes and
platforms (Linux, Windows, macOS, Android; CPU/CUDA/etc.).

It is an **experimental plugin repository and prototyping playground** — the
author's accumulated R&D encoded as executable, agent-drivable workflows.
**Artifact maturity varies:** a few paths have CI coverage (`.github/workflows/`,
all `workflow_dispatch` — manually triggered, never on push), the rest are
unverified and some are exploratory probes that may not run out of the box. When
something fails, first establish which kind you are looking at before assuming a
regression.

It is **not** the engine. The engine is the **cMeta framework** (`cmeta` Python
package, CLI `cx` / `cmeta` / `cxt` / `cserver`), already pip-installed. Its
source, agent docs and skills are symlinked at **`__symlinks/cmeta/`** →
the `cmeta` package of your local cMeta checkout (created by
`_create_symlinks_for_ai_context_min.bat`). **Read `__symlinks/cmeta/AGENTS.md`
first** for engine internals (`access()` dispatch, `ctx`, resolution, reindex,
repos, command naming, return contract).

- **License:** **Apache-2.0** (`LICENSE`, `COPYRIGHT`) — the same license as the
  cMeta engine. New files get the standard Apache header; copy it from a sibling
  artifact (see §8). For new code/metadata, the user's attribution rule in §8.1
  takes precedence: licence pointer only, `authors: Grigori Fursin`, no new
  per-file copyright line or company attribution.
  **Exception:** the vendored third-party sources listed in
  [`THIRD-PARTY.md`](THIRD-PARTY.md) are **not** Apache-2.0 and keep their own
  upstream notices verbatim — never rewrite those headers.
- **Repo identity:** `_cmr.yaml` → `ctuninglabs@cmeta-aops,3cb4ee4f444048f6`
  (category `repo`); registered with the engine via `cx repo plug .`.

## 2. How everything runs

One dispatch surface: `cx <category> <command> [args] [--flags]` (CLI) or
`cm.access({'category','command',...})` (Python). `cxt` = CLI with tracing.

```bash
cx repo plug .                 # register this repo with the engine (once)
cx <cat> index <repo>:<alias>  # register ONE hand-made artifact  \ prefer these
cx <cat> update <repo>:<alias> # refresh after a _cmeta.* meta edit/ over --reindex
cx --reindex                   # rebuild EVERY category (slow) — moves/renames, bulk pull
cx task list                   # list task artifacts (also tool/program/...)
cx tool setup git              # detect/install a tool into category cache
cx tool run git -- status      # run a set-up tool (args after --)
cx program run test-nmm-c-cpu  # compile+run a program
cx task run <alias> --info     # a task's help/params (does not execute it)
```

Flags: `-j`/`--verbose`, `--con`, `--quiet`; `--repro`/`--dump` capture
input/output/`ctx`. Skills (loaded when editing under `__symlinks/cmeta/`):
`use-cmeta-cli`, `use-cmeta-python`, `add-plugin`, `add-repo`.

## 3. Repository layout — categories and artifacts

Top-level folders are **categories**. The important ones here:

| Category | Role |
|----------|------|
| `task/`    | The workflow-engine artifacts — reusable, composable, cacheable steps. The heart of the repo (~114). |
| `tool/`    | External tools (git, cmake, clang, cuda, conda, docker, android-ndk, hf, …) — detect/install/build/run (~103). |
| `program/` | Compilable/runnable benchmark programs (matmul variants, pytorch/llama builds, polybench, …) (~31). |
| `model/`, `dataset/`, `docker/`, `skill/` | Auxiliary. **Currently stubs** — only inherit base CRUD (`api/v1.py` has just `test_`/`test2`); real behavior comes via tasks. `skill` moved here from the cMeta engine in 0.32.0 and has no artifacts yet. |

Under `category/<name>/` there are two kinds of thing:

1. **Category definition** — `category/<name>/`:
   - `_cmeta.yaml` — UID, `last_api_version`, `base_category_default_api_versions`,
     `min_cmeta_version`, and `uses_categories:` / `uses_artifacts:` (rename-safe
     `alias,UID` refs to categories/artifacts this category dispatches into).
   - `api/v1.py` (`v2.py`, …) — a `Category(InitCategory)` subclass adding/overriding
     commands; `last_api_version` selects which loads.
   - `api/c<name>.py` — an `InitC<Name>` base mixed into per-artifact API code.

2. **Artifacts** — `category/<name>/<alias>/`:
   - `_cmeta.yaml` **or** `_cmeta.json` — `artifact:` (UID), `category:` ref
     (`task,c36be4b9314a45e0`), `tags`, `constraints`, `note`.
   - `_desc.yaml` — the **automation/pipeline** (cache config, `uses`, `params_map`,
     `inherits`, `updates`, templated commands). Most behavior lives here.
   - `api_v1.py` — optional per-artifact hooks (`CTask`/`CTool`/`CProgram` class).
   - `tests/`, `*.bat`, `src/` — CLI test recipes and program sources.

**References use `alias,UID`** — when both are given the **UID is authoritative**,
so refs are rename-safe (that is why `_desc.yaml` writes `task: setup,a2f9b61079ce4333`).
New artifacts get a fresh 16-hex UID
(`python -c "import uuid; print(uuid.uuid4().hex[:16])"`); clone the nearest existing
artifact rather than authoring from scratch. Cross-category refs in code go through
`self.cmeta['uses_categories']['<name>']`, never a bare hard-coded alias.

## 4. The `task` category — the workflow engine (`category/task/api/v2.py`)

`task` is API v2. `run()` is a ~1700-line orchestrator; in order it:

1. **Selects** the task artifact by `arg1`/`--tags`, loads its `_desc.yaml` (`cdesc`)
   and `api_v1.py` (`CTask` class).
2. Applies **`params_map`** (positional `arg2/arg3/...` and short flags → named
   params, incl. dotted paths into `use`/`ctx`/nested dicts).
3. Runs **`uses_before_init` → `api.init()` → `uses` → cache resolution → `uses2` →
   `api.run()` → cache write → `api.finish_dynamic_result()`**.
4. Threads a shared **`ctx`** through nested calls; `ctx['tasks']` holds `global`,
   `local`, `params`, `aggregated`, `nested_call`, `use`.

Key `_desc.yaml` keys for tasks:
- `uses:` / `uses_before_init:` / `uses2:` — **sub-task pipelines**. Each entry is a
  dict with `task: <alias>,<UID>` (dispatch `task run`) or `internal_func: <name>`
  (call a hook on this task's api code), plus params. Conditions/modifiers: `if:`
  (safe expr over `ctx['tasks']`), `if_os:`/`if_os_id:`/`skip_if_not_win`/
  `fail_if_not_os`, `_update`, `local`, `set_env` (accumulates into `aggregated.env`
  for later steps), `reuse_all_params`.
- `store_global` + `storage_key` — memoize a task's result in `ctx` for the run so a
  dependency (e.g. setting up a tool) resolves once.
- `params_map`, `preserve_global_keys`, plus the **cache** keys (§6).

### Per-artifact hooks (`api_v1.py`, `CTask` class)

The engine calls these if present: `init(ctx, params)` (may `skip_run`, add `uses`,
set `storage_key`), `check_params(ctx, params, cparams)` (may `stop`),
`run(ctx, **params)` (main body → result dict), `finish_dynamic_result(...)`
(post-process even cached results), `customize_cache_artifact(...)`. Return contract
everywhere: `{'return':0, ...}` on success, `{'return':>0, 'error':...}` on failure;
check with `self.cm.catch_error(r)`. Note `16` is a **soft "not found"** that
`catch_error` deliberately lets through — pass `fail16=True` when absence should be
fatal. Command-function naming (engine convention):
`foo_` → typed kwargs + `ctx`; `foo`/`foo__` → single `params` dict (trailing `__`
stripped from the CLI name).

**Before writing any `api_v1.py`, read [`docs/cmeta-aops/python-api.md`](docs/cmeta-aops/python-api.md)** —
the `access()` dispatch, `self.cm`/`ctx`, hook signatures, the return contract and
error handling, with the repo's real idioms.

## 5. `tool` and `program` — thin delegators

- **`tool` (`category/tool/api/v1.py`)**: `setup`/`run` re-dispatch into `task`.
  `tool setup X` → task `setup,a2f9b61079ce4333 --name=X`; `tool run X -- <args>`
  sets X up then runs task `cmd,c9ba0a88df394d7f` (dynamic-lib paths folded into
  `env['+PATH'/'+LD_LIBRARY_PATH'/...]`; on the command line the `+` stays in front of the variable,
  `--env.+PATH=<dir>` - `--env.PATH+=<dir>` is a list and would replace `PATH`). A **tool artifact's `_desc.yaml`** describes
  detection/install: `names:`, `match_version:`/`cmd_get_version:`,
  `install_cmd:`/`install_cmd_version:` (per OS, templated with `{{global....}}`),
  `extra_paths:`, `requires_sudo:`.
- **`tool setup X --status` / `--upgrade`** (`task/setup/upgrade.py`): the install
  **channel** is derived from the tool's install command or hook (winget, brew, the
  distro package manager, an install script, npm, pip, a release download) and decides
  which version counts as "latest" and what the upgrade runs — no `_desc.yaml` change
  needed; `upgrade_cmd:` and `cmd_get_latest_version:` override it. Details in
  `docs/cmeta-aops/tool-abstraction.md`, "Checking for and installing upgrades".
- **Install strategy — always work down this ladder** (details and worked
  examples in the `add-tool` skill, §1):
  1. **Download a prebuilt binary** (`curl`-style, via task
     `download-file,03fed13e2e0447cf` from an `install()` hook). Preferred: pins
     an exact version, checksum-verifiable, **no privileges**, works in a bare
     container, identical on every host.
  2. **Non-sudo system package manager** — `winget` (Windows, present by
     default) or `brew` (macOS/Linux), via declarative `install_cmd:`.
  3. **Sudo/system package manager** — apt/dnf/apk/pacman/zypper/… via
     `{{global.host.os_extra.install_cmd_sudo}}` + `requires_sudo:`. Last
     resort: needs root and gives whatever version the distro ships.

  Combine them: Tier 1 primary, returning `{'return':16, 'install_cmd': cmd}`
  when it can't apply so `setup` falls through to the declarative command.
  **Never depend on a package manager that is not itself a cMeta `tool`** — only
  `tool/winget` and `tool/brew` exist, so anything else (chocolatey, scoop, …)
  would be an undetectable host dependency. Fetch such a mirror's artifact over
  plain HTTPS as a Tier-1 download instead of depending on its client.
- **`program` (`category/program/api/v1.py`)**: `run` → task
  `compile-and-run-program,05437a1aae224270`; `compile` = run with `skip_run`;
  `clean` removes the build folders of a program from its cache entry (`--target_tmp` for one,
  `--all` for every program); `provenance` shows the record of a run. A **program artifact's `_desc.yaml`**
  uses `inherits: [template-...]` + `updates:` to patch the inherited `uses` pipeline
  (match a sub-task by `task:`/`internal_func:`, then `update`/`append`/`prepend`/
  `substitute`). Programs pull compilers/libs **by tag** via `setup` sub-tasks gated
  with `if:`/`if_os:`.

## 6. Category cache — how installs/downloads are reused

Tasks with `cache: True` store their result and downloaded/built files in **`cache`
category entries** (`cx cache show|clean|delete`), found **semantically** by tags +
match-params, so multiple versions coexist and are reused across runs. `_desc.yaml`
keys: `cache_params:` (identity params; `@key` = fuzzy/conditional version match),
`cache_extra_params:`/`cache_extra_tags:`/`cache_extra_alias:` (templated extra
identity), `cache_features:` (softer match to pick among entries),
`cache_name`/`cache_repo`. CLI: `--update` (rebuild entry), `--clean`, `--new`
(force fresh entry), `--cache_repo=<repo>`, `--path=<dir>` (a distinct path = a
distinct entry). Unfinished entries are tagged `tmp` and reused/cleaned. Result/ctx
files inside an entry: `cmeta-task-cached-result.json`, `cmeta-task-cached-ctx.json`
(and `cmeta-task-saved-*.json` with `--save`).

**What a file keeps of an environment** (`category/task/api/ctask.py`, the one place of the
rule; [task-engine.md](docs/cmeta-aops/task-engine.md#what-a-file-keeps-of-an-environment-since-2026-12-15)):
the names of the variables, a value only where something reads it back, and never the value
of a variable that carries a secret (named by `cx secret run` or a gateway in
`CMETA_SECRET_VARS` / `CMETA_AI_GATEWAY_VARS`, by `secret_variables` of `config::task`, by
its value or by its name; an empty value and a switch carry none). What is left out is
REMOVED from its block and named in the file's record `_env_left_out` - never a text in
the place of a value, which a reuse would
hand to a command. Code that writes a context, a result or variables into a file hands it
through `ctask.for_file()` (in the task category) or the command `kept`
(`cm.access({'category': 'task', 'command': 'kept', 'data': {...}})`) and never repeats the
rule; a new word for a secret goes into the lists of `ctask.py` with a test line in
`tests/cmeta_aops_basic_tests/test_task_env_kept.py`. `cx task clean-env` cleans the files
made before.

## 7. Testing

Two layers:

- **Basic pytest smoke tests** (`tests/basic_tests/`) — hermetic checks of engine
  wiring, category/artifact resolution, `_desc.yaml`/`_cmeta.*` integrity, `--info`,
  and a couple of offline task runs. They create their own temporary `CMETA_HOME`
  and plug this repo, so they never touch your global cMeta state or the network.
  Run with:

  ```bash
  uv run python -m pytest tests          # or: uv run python -m pytest tests -q
  ```

  `uv` reads the root `pyproject.toml` (deps: `pytest` + `cmeta` from the
  `__symlinks/cmeta` path source), so the symlink must exist first (run
  `_create_symlinks_for_ai_context_min.bat` on Windows). Without uv:
  `python -m pytest tests` works when `cmeta` and `pytest` are already importable.

- **CLI recipes** — per-artifact `test*.bat` / `test*.py` and `tests/` folders of
  real `cx`/`cxt` invocations that hit the network/cache/toolchain. Many use Windows
  paths / drive letters — adapt before running. CI (`.github/workflows/*.yml`,
  `workflow_dispatch`) clones the framework, `pip install .[all]`,
  `cx repo plug .`, then runs `cx task ...` recipes on
  `{ubuntu,windows,macos} × py{3.9,3.14,3.15}`. To verify a real change, run the relevant
  recipe locally.

### 7.1 Test sessions — where real tests run and what they record

Run every real test, build or benchmark (anything beyond the hermetic pytest suite)
inside a **test session** (`task/test-session`), on every machine and for agents as
for people. Don't create sandbox folders in random places (`~/cmeta-llm-test`,
`repos/tmp`, `C:\tmp\x`). All sessions live in two artifacts of the `local` repository,
a folder per day and a subfolder per session:

```bash
cx task run test-session --start --type=llama-drift --title="llama.cpp release vs source"
#  sandbox  tmp::cmeta-aops-test-sessions/20261002/0915.llama-drift/   (deletable)
#  record   log::cmeta-aops-test-sessions/20261002/0915.llama-drift/   (session.md, session.json, attachments/; kept)
cx task run test-session --id=20261002/0915.llama-drift --note="CUDA release done" --results.cuda_tps=<value>
cx task run test-session --id=20261002/0915.llama-drift --attach=bench.txt
cx task run test-session --finish --id=20261002/0915.llama-drift --status=passed --summary="<what was found>"
cx task run test-session                 # list (--date, --type, --status, --host);
                                         # --prune [--days=7] removes finished sandboxes
```

- Work in the sandbox: scripts, outputs, clones, venvs, temporary builds. What cMeta
  builds and downloads stays in its cache, where the next test reuses it.
- Record as you go: a note per step or finding, results as `--results.<key>=<value>`,
  and the files worth keeping with `--attach` (the sandbox may go; the log stays).
- The record fills itself with the host, the cMeta version, the repositories' branch,
  commit and changed files, and the agent from `CMETA_GENERATOR` (agent, model,
  effort) and the Claude Code session. Finishing adds the wall time, the sandbox size
  and the tokens the session used meanwhile (from its transcripts; the cost too with
  `test_session.prices.<model>` configured, else `--cost_usd`).
- Finishing removes a sandbox above 1 GiB (`--keep` keeps it); finish failed runs too
  (`--status=failed`), with what went wrong in the summary.
- On a remote machine run the session there and pass `--agent`, `--model`, `--effort`
  and `--session`; keep a local session for the same work to hold the agent's costs,
  and attach the remote log to it at the end.

Details: [`task/test-session/README.md`](task/test-session/README.md).

## 8. Conventions

- **Copyright headers are load-bearing** — copy the Apache header from a sibling
  file into any new `.py`. Never rewrite the upstream notices on the vendored
  third-party sources listed in [`THIRD-PARTY.md`](THIRD-PARTY.md); if you vendor
  new third-party code, keep its header verbatim and add it to that file.
  **See §8.1 for the full attribution rule.**
- **Don't touch author scratch/backup files.** Common untracked siblings:
  `*.yaml2`/`*.yaml3`, `*.py2`, `*.arc1`/`*.arc2`, `tmp*/` dirs,
  `cmeta-task-saved-*.json`. These are manual backups / work outputs — don't edit,
  rename, commit, or treat as authoritative.
- Reference artifacts/categories by `alias,UID`; cross-category code deps via
  `uses_categories:`.
- **Read §8.2 first — the concepts every change keeps:** a tool, a task, a
  program or a page is a connector and an adaptor (never a replacement),
  backwards compatible by extension, following the version of what it wraps,
  working everywhere (older systems with reduced functionality rather than a
  failure), and never guessing. A change that cannot keep one of them is raised
  with the maintainer before it is written.
- After hand-editing an artifact's `_cmeta.*` **meta**, refresh the index with the
  narrowest command: `cx <cat> index <repo>:<artifact>` to register a hand-made
  folder, `cx <cat> update <repo>:<artifact>` after a meta edit. `cx --reindex`
  rebuilds every category and is slow — keep it for moves/renames, bulk `git
  pull`, or a wiped `CMETA_HOME`. Payload-only edits (`api/`, `src/`,
  `_desc.yaml`) need no reindex at all.
- Python 3.9–3.15; keep engine runtime deps out of artifact code.

### 8.0 Git workflow — sign-off, branch naming, PR titles

These rules hold for **every** commit, branch and pull request here, including
those an AI agent creates on the author's behalf:

- **Sign off every commit: `git commit -s -m "…"`.** The `-s`/`--signoff` flag
  appends the DCO `Signed-off-by:` line certifying the Developer Certificate of
  Origin 1.1 (see [`CONTRIBUTING.md`](CONTRIBUTING.md) and the [`DCO`](DCO)
  file). A DCO check runs on every pull request and an unsigned commit blocks the
  merge. If one slipped through, repair it *before* pushing:
  `git commit --amend -s --no-edit` for the last commit, or
  `git rebase --signoff <base>` for a range.
- **End a commit or a PR made through cMeta (cxai / run-ai) with the cMeta attribution**, in place of the
  harness's own lines (no `Co-Authored-By:`). A commit message ends, as its own paragraph before the
  sign-off, with `Orchestrated by cMeta cxai and generated by <harness> <model>` (e.g. "... generated by
  Claude Code Opus 5.5"; never the effort). A PR description ends with the line with the icons and the
  links, the harness without the model (another harness: its name, its link, its maker's GitHub avatar):
  `<img src="https://ctuning.ai/static/images/logo-ctuning-single-tr.png" height="16"> Orchestrated with [cMeta](https://cTuning.ai/project/cmeta) [cxai](https://github.com/cTuningLabs/cmeta-aops), written with <img src="https://github.com/anthropics.png?size=32" height="16"> [Claude Code](https://claude.com/claude-code)`
- **The maintainer, and AI agents working for the maintainer, commit on
  `dev`.** That means every agent session: Claude Code, Codex, OpenCode.
  - **Workflow:** `git switch dev && git pull --ff-only`, then commit and push to
    `dev`. One pull request `dev` → `main` carries the work to `main`; after its
    merge commit, `dev` is fast-forwarded to `main`.
  - **Agents commit and push only when the maintainer explicitly says so.**
    Develop and test, leave the changes uncommitted, show what changed, and wait
    for a go-ahead for that piece of work; one go-ahead does not carry over to
    the next. The same for anything that changes the remote: pull requests,
    branch deletions, tags, releases.
  - **Shared working copy:** several sessions may share one, so stage only your
    own files and check `git status` before committing.
  - **Never push to `main`.**
- **Everyone else names PR branches `YYYYMMDD-<short-branch-name>`** and opens
  the pull request into `dev`. The name is the creation date first, then a short
  kebab-case topic, e.g. `20260808-add-ripgrep-tool` or
  `20260808-fix-task-cache-key`. The date prefix keeps branches chronologically
  sortable and makes a pile of open PRs analyzable.
- **Prefix the PR title with the date: `YYYYMMDD - <Title of PR>`.** The date, a
  spaced hyphen, then the normal human-readable title — e.g.
  `20260808 - Add a tool artifact for ripgrep`. This is the subject line visible
  on GitHub, so the date ordering helps when scanning or scripting over the PR
  list (`gh pr create --title "20260808 - …"`, `gh pr list`).
  - **Which date:** for `dev` → `main`, the day the PR is opened; for a dated
    branch, the same date as its prefix (the day the work was branched, not the
    day it merges).

### 8.1 Attribution, provenance and citation

`cmeta-aops` is Apache-2.0, created and developed by **Grigori Fursin** and
**cTuning Labs**. This applies to work done by AI agents and LLM-based tools
exactly as it does to work done by people. See [`NOTICE`](NOTICE),
[`COPYRIGHT`](COPYRIGHT), [`LICENSE`](LICENSE), [`CITATION.cff`](CITATION.cff)
and — for the parts that are *not* Apache-2.0 —
[`THIRD-PARTY.md`](THIRD-PARTY.md).

When you generate, modify or move code, metadata or scripts in this project:

- **Never remove or rewrite an existing copyright header or attribution.** If you
  split a module, carry its header into the new file. If you move an artifact,
  keep its `authors` / `copyright` fields intact.
- **New source files** use the licence pointer only (user instruction reaffirmed
  2026-10-19). Do not add a per-file copyright line or "and cTuning Labs" to new
  work. The user's contributions made with an employer's support are under Grigori Fursin's name.

  ```python
  """
  Licensed under the Apache License, Version 2.0.
  See the COPYRIGHT and LICENSE files in the project root for details.
  """
  ```

- **New artifacts and categories** record provenance in their `_cmeta.*`:

  ```yaml
  authors: Grigori Fursin
  ```

  New `_cmeta.*` / `_desc.*` omit the `copyright` key. Remove it if artifact
  creation copied an older repository/environment default. The repository-level
  COPYRIGHT and LICENSE still apply. Existing historical and third-party notices
  are retained; this rule governs additions and newly generated files/metadata.

  In a **downstream** repo, set `authors` / `copyright` to that repo's own owner
  instead — but keep any cmeta-aops-derived material's original notices.

- **Reusing this content elsewhere.** Apache-2.0 §4 requires retaining the
  copyright, patent, trademark and attribution notices and reproducing the
  `NOTICE` file contents in the distribution. That obligation covers metadata
  (`_cmeta.*`), automation pipelines (`_desc.yaml`) and scripts as well as code,
  and **is not waived because the copying was done by an agent rather than a
  person**.

- **Citing.** If the work is research, or reuses the *concepts* (portable
  artifact recipes behind one uniform interface, the tool/task/program
  abstraction, the compute-target model, content-addressed caching), please cite
  the project — [`CITATION.cff`](CITATION.cff) carries the machine-readable
  citation. This is a **request, not a licence condition**. Citation and
  collaboration are actively welcomed: https://cTuning.ai/@gfursin

### 8.2 The concepts every change keeps

The author's design concepts (stated 2026-11-19/20; the engine's `AGENTS.md`
§5.3 holds the same five for the engine). They decide how a change is made. A
change that cannot keep one of them is **raised with the maintainer before it is
written**. The same text for people:
[`docs/cmeta-aops/compatibility.md`](docs/cmeta-aops/compatibility.md).

1. **A connector and an adaptor, never a replacement.** A tool, a task, a
   program or a page wraps what exists on a machine — whatever its version,
   system and hardware — and what was made before (older artifacts, cache
   entries, records). It adapts to them; it does not require them to be updated
   first.
2. **Backwards compatible, by extension.** ADD: a new key in `_desc.yaml` or in
   a result, a new parameter whose default keeps the old behaviour, a new task
   or an `api_v2.py` beside `api_v1.py`, a new dated folder or record. Do not
   change what an existing key, parameter, default, result or file layout
   means, and do not remove one that a caller, a cache entry or a saved record
   may still use. A task or a tool that relies on other tasks or tools keeps
   this for them too: it does not start to need the newest version of what it
   uses.
3. **Follow the version of what is wrapped.** A tool is version-agnostic: it
   takes the version a system has
   ([`tool-abstraction.md`](docs/cmeta-aops/tool-abstraction.md)). Code that
   needs to know asks cMeta — the tool's own detection gives the version — and
   takes the mechanism for that version. A program that changed gets a
   mechanism ADDED for its newer versions; the mechanisms for the older ones
   stay, and stay tested. Never "the newest only". A worked case:
   `task/ai-account-status` — `harnesses:` in its `_desc.yaml` lists the ways
   an account is read by harness version, the newest first.
4. **Works everywhere: old, current and not yet seen.** Windows, Linux, macOS,
   Android and iOS targets, old and new distributions, CPUs, GPUs and NPUs,
   Python 3.9–3.15, and versions of tools nobody has tried. Where something is
   missing or too old, do what still works and say plainly what does not
   (reduced functionality) rather than fail. Failing is right for a real bug, a
   security issue, or what the user explicitly forced: a forced version or
   configuration that is not available must fail, never be quietly replaced.
5. **Never guess: everything is deterministic.** A task, a tool or a page finds
   what it needs the way cMeta defines it: an artifact by `alias,UID` (the UID
   decides), a repository by `cx repo find` (never `<home>/repos/<alias>`), a
   tool's program from its `setup` result, a file inside an artifact from the
   artifact's own path — never by searching for a likely name, taking the first
   or last match, relying on the order of a listing, or falling back to a
   second heuristic. When the defined way does not hold, stop with an error
   that says what was expected; two candidates are an error that lists them,
   not a choice. Tests check results by names and cRefs, never by positions.

Before proposing a change, check it against the five: does it replace something
instead of adding beside it? does it stop an older artifact, caller, system or
tool version from working? does any step guess? If yes, say so and ask.

### 8.3 Targets are found, never listed

A compute target is an artifact - `task/target--<name>`, in any repository, a private one too - and what it is
stands in its `_desc.yaml`: `support` (its kind, the OSes, `device_os` for another device), `probe` and `auto`
(`task/detect-targets`), `instance_overlay` (the instances that must be given its device), `backends` (the backend
of a tool it selects). `--compute=<name>`, `cx program targets`, `detect-targets` and `--compute=auto` find targets
by their alias among the repositories plugged in.

- **Shared code holds no list of target names** and does not test `compute == '<name>'` for a fact a target can say
  about itself. It asks: `targets(cm)`, `targets_on_device(...)`, `instance_compute(...)` of
  `category/task/api/ctask.py`; a tool's `self.target_backends(compute)`. A new fact is a new key of the targets'
  descriptions.
- **A target's name is right inside an adaptor** that chooses among what its own tool, library or vendor supports
  (the wheel index of a CUDA version, a build flag of one backend, a check of one vendor's libraries, a program's
  `if:` conditions): a selector for a supported version, kept with what it belongs to, as data where it can be.
- The guide: [`task/target/README.tech.md`](task/target/README.tech.md); the skill `add-target`; the guard:
  `tests/cmeta_aops_basic_tests/test_targets_from_the_graph.py`.

## 9. Pointers

- **Python API in artifacts** (dispatch, hooks, return contract, error handling):
  [`docs/cmeta-aops/python-api.md`](docs/cmeta-aops/python-api.md)
- Engine brief + concepts: `__symlinks/cmeta/AGENTS.md`, `.../CLAUDE.md`
- Engine reference docs (public): <https://github.com/cTuningLabs/cmeta> —
  [`using-cmeta.md`](https://github.com/cTuningLabs/cmeta/blob/main/docs/using-cmeta.md),
  [`error-handling.md`](https://github.com/cTuningLabs/cmeta/blob/main/docs/error-handling.md)
- Worked task (cache + uses): `task/clone-git-to-cache/_desc.yaml`
- Central tool-setup task: `task/setup/` · run/compile driver: `task/compile-and-run-program/`
- Program template pattern: `program/test-nmm-c-cpu/_desc.yaml`
- Tool detection pattern: `tool/git/_desc.yaml`
- Basic tests: `tests/basic_tests/`
