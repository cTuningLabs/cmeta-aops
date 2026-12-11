# First commands

```bash
uv tool install "cmeta[server]"                 # the engine (or: pip install cmeta); see the installer for your OS
cx repo get ctuninglabs@cmeta-aops              # this repository, from GitHub
cx tool setup git                               # detect or install a tool into the cache
cx tool run git -- status                       # run it (arguments go after --)
cx tool setup git --status                      # installed version vs the newest its install channel offers
cx tool setup git --upgrade                     # upgrade it there (or install the newest if it is missing)
cx tool upgrade git                             # the same, in short; cx tool install <tool> = setup --install
cx tool setup cuda --check_versions             # re-detect a cached tool whose version changed under cMeta (a driver update)
cx tool upgrade nvidia-driver                   # the newest NVIDIA driver for this GPU (Windows, Linux), then:
cx tool upgrade nvcc                            # the newest CUDA toolkit that driver runs, into the cache
cx task list                                    # browse the reusable workflow steps
cx program run test-nmm-c-cpu cpu               # compile and run a matmul benchmark on CPU
cx program run test-nmm-nvcc-cuda cuda          # ... or on CUDA, if you have it
cx task run test-python -j                      # a task with the full trace: every tool and step it reused
```

cMeta keeps its repositories, index and caches in one folder, its home: `~/CMETA`
(`%USERPROFILE%\CMETA` on Windows). There is nothing to set up. To use another folder, set
`CMETA_HOME`; `cx --version` shows the home in use (`cx --print-home` prints its path alone,
for scripts). Inside an activated Python virtual environment (or conda environment) the home
is `<env>/CMETA` unless `CMETA_HOME` is set.

**Updating** — the engine and this repository are updated separately:

```bash
cx --version                                    # how the engine was installed, and the command that updates it
uv tool upgrade cmeta                           # the engine, if installed with "uv tool install" (or: pip install -U cmeta)
cx repo pull ctuninglabs@cmeta-aops             # this repository: git pull + reindex
```

Every install route, pinning a version, and a zip-fetched copy of this repository:
[Updating cMeta](https://github.com/cTuningLabs/cmeta/blob/main/docs/installation.md#updating-cmeta).

Working from a clone instead? Run `cx repo plug .` in the repository root, then
`cx --reindex`. Handy flags: `-j`/`--verbose` (full step-by-step trace), `--con`,
`--quiet`, `--version=X` (pin a tool version), `--update`/`--clean`/`--new` (cache
control), and `--use.<key>.<param>=<value>` to change any sub-task of a task, however deep:
for example `--use.python.version=3.12.13` for the Python it sets up
([how the keys work](task-engine.md#changing-a-dependency-anywhere-in-a-pipeline)).
To hand this repository to a coding agent (Claude Code, Codex, OpenCode) as
part of its context, see [agent tasks](agent-tasks.md).

**A coding agent on an artifact, with its memory in the artifact.** `cxt run-ai` runs
Claude Code, Codex, OpenCode, Antigravity CLI, Gemini CLI or Hermes Agent on the cMeta artifact around
the current directory and keeps the agent's memory, skills, logs and conversations
inside it, in a folder named `!AI` - so the next run continues where the last one
stopped, with any agent and any model, and the knowledge travels with the project:

```bash
cxt run-ai                                      # continue the latest conversation of this artifact (cxt = cx task run)
cxai                                            # the same, shorter (cMeta 0.37.6+): cxai = cx task run run-ai
cxt run-ai --harness=codex "one prompt"         # one more turn of it, with another agent
cxt run-ai --dry_run                            # what the agent would be given; nothing runs
cxt run-ai --login --harness=codex              # sign the agent in (its tool installed first when missing)
cxt run-ai --project="work::x" -q "..." --on=<host> --on_detach   # on another machine, outliving this one
```

The `!AI` folder travels with the project between machines (a bisync, also of a partial repository: `cx host sync`
with `artifacts:`), and every run records the host it ran on. The reference is
[`task/run-ai/README.md`](../../task/run-ai/README.md).

## Useful configurations

```
cx config set task --meta.file_cache=x:\cmeta-file-cache-windows
cx config set default --meta.default_git=git@github.com:
```

The file cache keeps large downloads and clones (models, datasets, sources) outside the cache entries. It can name
several places, the first one first - a large USB drive, then a folder of the machine's own disk for the days the
drive is away (`;` between them on Windows, `:` elsewhere):

```
cx config set task "--meta.file_cache=x:\cmeta-file-cache-windows;d:\cmeta-file-cache-windows"
```

A place that is away is passed over for the next one and the run says so; what is asked for is taken from the place
that has it already; when no place of the list is there the run stops and says what to do.
