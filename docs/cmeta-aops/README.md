<!--
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs. Licensed under Apache-2.0 (see LICENSE).
-->

# cmeta-aops — architecture & internals

Developer/agent documentation for the **`cmeta-aops`** content repository: what the
artifacts are, how the `task` workflow engine executes them, how `tool` and `program`
delegate into it, and how the **`compute`** abstraction ties compilers, libraries and
targets together across OSes (Linux / Windows / macOS / Android; CPU / CUDA / …).

> This documents the *content repo*, **not** the engine. The engine (the `cmeta`
> Python package, CLI `cx`) is pip-installed and symlinked at `__symlinks/cmeta/`;
> read `__symlinks/cmeta/AGENTS.md` for engine internals. See the repo-root
> `AGENTS.md` for the short canonical brief.
>
> The engine is open source and its reference docs are public:
> [cTuningLabs/cmeta](https://github.com/cTuningLabs/cmeta) — in particular
> [`docs/using-cmeta.md`](https://github.com/cTuningLabs/cmeta/blob/main/docs/using-cmeta.md)
> and [`docs/error-handling.md`](https://github.com/cTuningLabs/cmeta/blob/main/docs/error-handling.md).

## Contents

| Doc | Topic |
|-----|-------|
| [first-commands.md](first-commands.md) | **The first commands**: install, pull this repository, set up tools, run a program and a task, the home folder, updating, the handy flags, `run-ai`, useful configurations. |
| [status-and-goals.md](status-and-goals.md) | **Project status and goals**: what to expect of a recipe here (maturity, adapting, interfaces), and what the repository is for. |
| [python-api.md](python-api.md) | **The cMeta Python API in artifacts** — the single `access()` dispatch, what hook code is handed (`self.cm`, `ctx`), the `CTask` hook signatures, the dict **return contract**, and **error handling** (`catch_error`, soft error `16`, `fail16`). Start here before writing any `api_v1.py`. |
| [compatibility.md](compatibility.md) | **What every tool, task, program and page keeps**: a connector and adaptor (never a replacement), backwards compatible by extension, following the version of what is wrapped (a worked case: `task/ai-account-status`), working on old and unseen systems (reduced functionality rather than a failure), never guessing. Read it before writing or changing an artifact. |
| [task-engine.md](task-engine.md) | The `task` category — the workflow engine: `run()` lifecycle, `uses` pipelines, `ctx`, `store_global`/cache, `CTask` hooks. |
| [tool-abstraction.md](tool-abstraction.md) | The `tool` category — detect / install / build / run an external CLI portably; version listing; `install_cmd_version`. |
| [tool-sizes.md](tool-sizes.md) | Disk sizes of tools: `_desc_sizes.yaml` rules, the free-space check before an install or build, `min_free_gb`, `cx tool setup <tool> --sizes`. |
| [tool-hardware.md](tool-hardware.md) | The hardware a tool needs: `hardware` rules in `_desc.yaml` (CPU features by version, from `task::target--cpu`), checked before an install or build; "not supported here" in `explore-tool-versions`; `--skip_hardware_check`. |
| [program-and-compute.md](program-and-compute.md) | The `program` category — template inheritance, the **compute** abstraction, the compile/run task machinery, libraries, and 4 deep dives (repro-cache recompile, Android remote exec, `updates_cmd`, `build-*` vs template). |
| [versions-and-reproducibility.md](versions-and-reproducibility.md) | **Versions of tools and the reproduction of a run** - `default_version` in a tool's `_desc.yaml`, the words `known` and `latest`, the policy of a request without a version (flag, variable, config, the tool's meta), the fallback with a warning, the cached lookup of the newest version, the limits of `latest` (`latest_limits`), `cx tool check-updates`, `cx task run explore-tool-versions` and its proposals, `cx ... -r` and `cx @repro/<stamp>/repro.json`, the configuration keys cmeta-aops reads, what is planned. |
| [provenance.md](provenance.md) | **Provenance of a program run** — the `provenance.json` record (requested / resolved / loaded, the checks between them), the modes `--provenance=on|off|loaded|strict`, the per-target static policy, and `cx program provenance` (`--all`, `--diff`, `--as_flags`). |
| [llm-stacks.md](llm-stacks.md) | **LLM inference stacks** — install, build from source and run llama.cpp, vLLM, Ollama and PyTorch on CPU, CUDA, Vulkan and Metal (Windows, Linux/WSL2, macOS): the commands, how each picks its build for the target and driver, the build variables (`TORCH_CUDA_ARCH_LIST`, `MAX_JOBS`, …), and the build tools per OS. |
| [agent-tasks.md](agent-tasks.md) | **Coding agents and cloud CLIs as tasks** — `run-ai` (one front door to the agents on a cMeta artifact: memory, skills and conversations kept in the artifact's `!AI` folder, also across machines; `--login`; `import-ai`), `run-claude` / `run-codex` / `run-opencode` / `run-openclaw` / `run-agy` / `run-gemini` / `run-hermes` (headless or interactive, transcript + token statistics), the repositories they add to the agent's context (`--add_repos`, the `agent_add_repos` config key), `tool/paperclip` + `run-paperclip`, `tool/az` + `run-az`, and which model / reasoning effort to pass to each agent. The reference of `run-ai` is [`task/run-ai/README.md`](../../task/run-ai/README.md). |

See also `AGENTS.md` (canonical brief for AI agents), `CLAUDE.md`, and the authoring
[skills](../../.claude/skills/) (`add-tool`, `add-task`, `add-program`).

## Core concepts

Four ideas cover almost everything here. Top-level folders are **categories**; each
subfolder is an **artifact** described by `_cmeta.*` (identity) + `_desc.yaml`
(automation) + optional `api_v1.py` (hooks).

- **`task` — the workflow engine.** A task is one reusable, composable, cacheable step.
  Tasks call other tasks in `uses:` pipelines and share a context, so complex workflows
  are just small steps wired together. Everything else is built on tasks.
  → `cx task run <name>`

- **`tool` — external programs, made portable.** A tool artifact knows how to **detect,
  install, build and run** one CLI (git, cmake, clang, cuda, python, node-js, …) across
  OSes, how to list its available versions, and how to check for and install upgrades.
  Set one up once and reuse it everywhere.
  → `cx tool setup <name>` · `cx tool run <name> -- <args>` · `cx tool setup <name> --versions` ·
  `cx tool setup <name> --status` · `cx tool setup <name> --upgrade`

- **`program` — build & run benchmarks and apps.** A program is a compilable/runnable
  artifact (matmul micro-benchmarks, PyTorch/llama.cpp builds, image classification, …).
  You pick a **compute** target (`cpu`, `cuda`, `android-cpu`, …) and the program
  automatically selects the right compiler, libraries and run wrapping for that target.
  → `cx program run <name> <compute>` · `cx program compile <name> <compute>`

- **`cache` — reuse across runs.** Installs, downloads and builds are stored as cache
  entries matched *semantically* by tags and parameters, so multiple versions coexist and
  are reused across runs and artifacts instead of being rebuilt. Control it with
  `--update` (rebuild), `--clean` (wipe), `--new` (force a fresh entry).
  → `cx cache show | clean | delete`

Putting it together: `cx program run` uses **tasks** to set up the **tools** and
libraries a program needs for the chosen compute target, and stores everything in the
**cache** so the next run is fast.

## One-paragraph mental model

Everything funnels through a single dispatch surface — `cx <category> <command>`
(CLI) / `cm.access({'category','command',...})` (Python). Top-level folders are
**categories**; artifacts live at `category/<name>/<alias>/` as `_cmeta.yaml|json`
(identity) + `_desc.yaml` (declarative automation) + optional `api_v1.py` (hooks).
The **`task`** category is the workflow engine; **`tool`** and **`program`** are
thin delegators into it. Artifacts reference each other by `alias,UID` (UID is
authoritative → rename-safe). A shared **`ctx`** dict is threaded through every
nested call, carrying `global` (per-run memo), `local` (per-task), `aggregated`
(accumulated env), and `params`.

## The three layers

```
        cx tool run X            cx program run P cpu
             │                          │
   ┌─────────▼─────────┐      ┌─────────▼──────────────────┐
   │  tool  (delegator)│      │  program (delegator)       │
   │  setup + cmd      │      │  compile-and-run-program   │
   └─────────┬─────────┘      └─────────┬──────────────────┘
             │                          │
   ┌─────────▼──────────────────────────▼─────────────────┐
   │                    task  (engine)                     │
   │  select_artifact → uses_before_init → init → uses →   │
   │  cache → uses2 → run → cache write → finish_dynamic   │
   │  shared ctx['tasks']: global / local / aggregated     │
   └───────────────────────────────────────────────────────┘
             │  builds on / pulls in
   ┌─────────▼─────────┐   ┌──────────────┐   ┌────────────┐
   │  cache  category  │   │ config/utils │   │ dataset/…  │
   └───────────────────┘   └──────────────┘   └────────────┘
```

## Quick command reference

```bash
cx repo plug .                      # register this repo with the engine (once)
cx <cat> index <repo>:<alias>       # register ONE hand-authored artifact  (prefer)
cx <cat> update <repo>:<alias>      # refresh after editing an artifact's _cmeta.* meta
cx --reindex                        # rebuild EVERY category — slow; moves/renames, bulk pull

cx task run <alias> [--info]        # run a task (or show its run() help)
cx tool setup <name> [--version=X]  # detect/install a tool into the category cache
cx tool setup <name> --versions     # list available versions (from GitHub/npm)
cx tool run <name> -- <args>        # set up then run a tool (args after --)
cx program run <name> <compute>     # compile + run a program for a compute target
cx program compile <name> <compute> # compile only (skip_run)
cx program clean <name>             # remove the program's build folders (its cache entry; --all: every program)
cx program provenance <name>        # what a run requested, resolved and loaded (--all, --diff, --as_flags)

# Global flags: -j/--verbose (full nested trace), --con, --quiet, --install,
#               --update / --clean / --new (cache control), --save.
```

## Conventions (load-bearing)

- **New files carry no copyright line**: a `.py` starts with the licence pointer only, metadata names
  `authors:` (see [`AGENTS.md`](../../AGENTS.md)); a file that exists keeps the notice it has.
  The vendored third-party sources in [`THIRD-PARTY.md`](../../THIRD-PARTY.md) are the
  exception — keep their upstream notices verbatim and never relicense them.
- Reference artifacts/categories by **`alias,UID`**; cross-category code deps go through
  `self.cmeta['uses_categories']['<name>']`, never a hard-coded alias.
- After editing an artifact's `_cmeta.*` meta, refresh the index with the narrowest
  command — `cx <cat> index <ref>` for a hand-made folder, `cx <cat> update <ref>`
  after a meta edit. `cx --reindex` rebuilds every category and is slow; keep it for
  moves/renames and bulk `git pull`. A **`_desc.yaml`-only** edit needs no reindex.
  (One documented exception: editing `_cmeta.json` *after* `cx program add` already
  indexed it — see the [`add-program`](../../.claude/skills/add-program/SKILL.md)
  skill.)
- Leave author scratch/backup siblings alone: `*.yaml2`, `*.py2`, `*.arc1`, `tmp*/`,
  `cmeta-task-saved-*.json`.
