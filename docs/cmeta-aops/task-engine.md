<!--
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs. Licensed under Apache-2.0 (see LICENSE).
-->

# The `task` category — the workflow engine

`task` (category UID `c36be4b9314a45e0`, **API v2**, orchestrator
`category/task/api/v2.py`) is cMeta's workflow engine. A *task artifact* is one
reusable, composable, cacheable step. Everything higher-level delegates into tasks
(`tool setup/run` → `setup`/`cmd`; `program run` → `compile-and-run-program`). There
are ~114 task artifacts. The category declares only two cross-category deps
(`category/task/_cmeta.yaml`): `cache` and `utils`.

## Task artifact anatomy

`task/<name>/`:

| File | Role | Required |
|------|------|----------|
| `_cmeta.yaml/json` | identity (`artifact:` UID, `category: task,c36be4b9314a45e0`, `tags`, `constraints`, `note`) | yes |
| `_desc.yaml` | the **declarative pipeline** — `uses`, `params_map`, cache + `store_global` config, templated commands. Most tasks are only this. | yes |
| `api_v1.py` | optional `CTask(InitCTask)` hooks for imperative logic | ~66 of 114 |

## The `run()` lifecycle (`v2.py`, ~1400 lines)

Every `cx task run X` and every nested sub-task re-enters this one function. Ordered
phases:

1. **Select artifact** — `utils.select_artifact` resolves `arg1`/`--tags`, loads
   `_desc.yaml` → `cdesc` and the `CTask` class → `task_api_code`.
2. **`--info`** — prints `run()`'s signature/docstring and returns **only if the task
   has `api_v1.py`** (the info branch needs api code). For a pure-`_desc.yaml` task,
   `--info` does *not* short-circuit — it executes the pipeline.
3. **`params_map`** — maps positional `arg2/arg3/...` and short flags to named params,
   including dotted paths into nested dicts / `use.*` / `ctx.*`.
4. **Save/blank state** — `params`, `cparams`, `local` are saved and reset;
   `preserve_global_keys` (glob-aware) snapshots+removes matching global keys so a task
   is atomic w.r.t. shared context (restored in `_finish_run`).
5. **`uses_before_init`** pipeline → **`api.init()`** (may `skip_run`, inject `uses`,
   override `storage_key`).
6. **Resolve `storage_key`** (templated, `.`→`-`) and default `store_global`.
7. **Global-memo short-circuit** — if `store_global` and `storage_key` already in
   `ctx['tasks']['global']`, reuse the stored result (running `finish_dynamic_result`
   even on the cached copy) and return.
8. **Apply `--use.<key>`** overrides → **`api.check_params()`** (may `stop`).
9. **`uses`** pipeline (main deps).
10. **Cache resolution** — may return an on-disk cached result.
11. **`uses2`** pipeline (after cache dir chosen, before python; reuses `local` — used
    for `cmd`-type finalizers).
12. **`api.run(ctx, **uparams)`** → result dict.
13. **Cache write + `finish_dynamic_result`** — persist result/ctx JSON, apply dynamic
    post-processing (runs even on cache/memo reuse).
14. **`_finish_run`** — aggregate `_aggregate` into `aggregated`, optional `--save`,
    `chdir` back, restore saved params/local/global.

Return contract everywhere: `{'return':0, ...}` ok; `{'return':>0,'error':...}` fail;
`{'return':16}` soft "not found". Check with `self.cm.catch_error(r)` (`fail16=True` to
treat 16 as error).

## The shared `ctx['tasks']` context

The single thread of state through all nested calls:

- **`global`** — survives the whole run; keyed by `storage_key` (`host`, `runner`,
  `init`, `compiler-<lang>`, `<tool-name>`, `target`, `target--<c>`, `lib-*`). The
  in-memory memoization store.
- **`local`** — scoped to one invocation; blanked on entry, restored on exit.
- **`params` / `cparams`** — the current task's user params vs. control params.
- **`aggregated`** — accumulator across the pipeline, chiefly **`aggregated.env`** (the
  `+PATH`/`+LD_LIBRARY_PATH` lists a later `cmd` task consumes; on the command line the `+`
  stays in front of the variable, `--env.+PATH=<dir>`, one folder per `--env.+PATH+=<dir>` with
  cMeta 0.45.3+ - `--env.PATH+=<dir>` is a list and would replace `PATH`).
- **`use`** — `--use.<storage_key>.<param>` overrides injected into a specific task.
- **`nested_call`** — depth counter (verbose indentation).
- **`run_control`** — per-run scratch (`cur_dir`, `work_dir`, `task_path`,
  `clean`/`update`/`new`, `cache_params`, `cache`) handed to `api.run()`.

## Sub-task pipelines — `uses` / `uses_before_init` / `uses2`

Lists of dicts resolved by `use_()`. Each entry dispatches **either**:

- `task: <alias>,<UID>` — recurse into `task run`. Extra keys become that sub-task's params.
- `internal_func: <name>` — call a method on this task's api code (or, with
  `internal_func_from_local_key`/`_from_global_key`, on api code stored in ctx);
  `internal_func_safe: True` = don't error if missing.

Which list:
- **`uses_before_init`** — before `api.init()` (prerequisites `init` needs).
- **`uses`** — the main pipeline (after `init`, before cache + `run`).
- **`uses2`** — after cache dir chosen, right before `api.run()`; reuses `local`.

Per-entry modifiers (all optional, all values templated against `ctx['tasks']`):
`if:` (safe expr), `if_os:` / `if_os_id:` / `fail_if_not_os` / `skip_if_not_win`,
`set_env:` (accumulate into `aggregated.env`), `_update:` (deep-merge a computed dict),
`local:` (merge into local ctx), `reuse_all_params: True`, and per-entry
`store_global`/`storage_key`/`cache` overrides.

## Changing a dependency anywhere in a pipeline

`--use.<storage_key>.<param>=<value>` changes a parameter of **any** sub-task of a run, however deep
it sits, without editing a `_desc.yaml`:

```bash
cxt test-mojo-life --use.python.version=3.12.13            # the python that some sub-task sets up
cxt <task> --use.uv.version=0.12.16                         # the uv that setup,name=uv installs or detects
cxt <task> --use.clang.version=22.1.7 --use.clang-cpp.version=22.1.7
cxt <task> --use.get-hf-model.repo=<org>/<model> --use.get-hf-model.update   # a param and a control switch of one sub-task
```

How it works (`v2.py`: `use` is parsed with the other dotted keys, kept in `ctx['tasks']['use']`, and
applied in "UPDATE PARAMS FROM USE BASED ON STORAGE KEY"):
- **One dict for the whole run.** `--use.uv.version=0.12.16` becomes `use: {uv: {version: 0.12.16}}`,
  deep-merged into `ctx['tasks']['use']`, so it reaches every nesting level.
- **Matched by storage key.** When a task starts, its params are deep-merged with `use[<its storage
  key>]`, **overriding** what its parent passed in the `uses:` entry.
- **The words are read by what `run()` expects (cMeta 0.37+).** On a run started from the command line,
  a word given to a task - `--x=no` on its own command line or `--use.<key>.x=no` for a sub-task - becomes
  a boolean when `run()` annotates the parameter `bool` (`x: bool = False`): yes/no, true/false, on/off,
  1/0, any case; any other word stops the run with a message naming the parameter and the task. A task
  can describe its sensitive parameters in its `_desc.yaml` and the task category converts and checks
  exactly those: `cli_params: {count: int, mode: {values: [fast, full]}, ratio: {type: float, min: 0,
  max: 1}}`. A parameter without annotation or description gets the text as it is; the Python API and the
  values a task's code passes to a sub-task are never read (the task category reads only the words the
  command line literally holds for the task: `--x=no`, `-x=no`, `x=no`, `--use.<key>.x=no`). A task whose
  `run()` reads `**kwargs` has no annotations to read against: it names its switches in `cli_params`
  (`task/setup` does, for `detect`, `install`, `skip_install`, `versions`, ...). `cli_types: false` in a
  task's `_desc.yaml` and `CMETA_CLI_TYPES=off` keep the words text.
- **An option that takes a value, given without one, stops the run with a message** (`--version` instead of
  `--version=13.4`): an option described as `str`, `int` or `float` or with `values`, annotated so in `run()`,
  or with a text or a number as its default. The message names the option and its values, and the `hint` of
  its description (`version: {type: str, hint: "a version (13.4.92), a prefix (13.4) ..."}`). An option that
  also means something without a value says what, and may then come bare: `gw: {type: str, bare: "the gateways
  of this machine to choose from"}` (run-ai's `-gw`) - the task's code reads `True` for the bare form.
- **Control switches travel too.** `path`, `skip`, `cache`, `cache_repo`, `cache_name`,
  `cache_extra_alias`, `cache_extra_params`, `cache_extra_tags`, `update`, `clean`, `new` go to that
  task's control params: `--use.get-hf-model.update` redoes only that step.
- **The cache repo of a whole run.** `--use.init.default_cache_repo=<repo>` (or the key
  `default_cache_repo` of `config::task`, for every run) makes every task of the run, dependencies
  included, find and create its cache entries in that repo instead of `local`; an unknown repo is an
  error. `--cache_repo=<repo>` on a task (`--use.<key>.cache_repo=<repo>` on a sub-task) does it for
  that task alone, and the run-wide repo wins over it.

The storage key of a sub-task:

| Sub-task | Storage key | Example |
|---|---|---|
| `setup` (a tool) | the tool's alias (`{{$params.name}}`): `python`, `uv`, `git`, `clang`, ... | `--use.python.version=3.12.13` |
| `clone-git-to-cache` | `clone-git-to-cache-<name>` | `--use.clone-git-to-cache-src-<x>.depth=1` |
| `runner`, `host`, `init` | fixed: `runner`, `host`, `init` | |
| a compiler | `compiler-<lang>` | `--use.compiler-c.name=gcc,...` |
| any other task | its `storage_key` in `_desc.yaml`, else its alias | `--use.get-hf-model.repo=<org>/<model>` |

Dots inside a key become `-`. To see the keys of a run, read the names under `tasks.global` in a
task's `cmeta-task-cached-ctx.json`, or run with `-v`.

**Aim at the key the pipeline actually sets up.** `program/llama-cpp` sets up `clang` and `clang-cpp`,
so `--use.llvm.version=...` changes nothing there. A version given through `--use` also enters the
cache identity of that sub-task, so it gets its own cache entry and the default one stays.

### How the pins reach the tasks a task starts: the same stack, a run of its own, another process

A pin given at the top of a command (`--use.<storage key>.<param>=<value>`) holds for everything the command
starts. A task starts another one in three ways (`category/task/api/ctask.py`: `pins`, `run_pins`,
`use_words`):

| The sub-run is | The call | What it shares with the caller |
|---|---|---|
| of the **same stack** - a tool set up for the run, a compiler, a step of the pipeline | `self.cm.access({'ctx': ctx, ...})` | everything of the run: the pins, the results by storage key (`ctx['tasks']['global']`), what is added to the run's environment |
| a **run of its own** in this process - one variant of an exploration, one host of many, a sub-run whose tools must not be the caller's | no `ctx` in the call; its own `'use': {...}` for what it adds or changes | the pins the caller's run was given, and nothing else: the engine hands them on, below the call's own `use` (a list of its own replaces the list it would take). It starts as an outermost run - nothing chosen before is seen by it. `-v` says `PINS: ...`; `ctx['use_inherited']` keeps what was taken. (A sub-run started in another thread takes nothing: the runs are known per thread - its pins go in its `use`) |
| in **another process**, here or on another machine - `cx host run`, a pod, a Slurm job, a container | the pins as words of its command line: `ctask.use_words(ctask.run_pins(ctx))` after `cx task run <task>` / `cx program run <program>` / `cx tool setup <tool>` | the pins given for the run (`ctx['tasks']['use_run']`) - not this machine's own defaults (`use` of `config::task`), which every machine, and every process, reads for itself |

What one context shares, and what the engine does about it:

- **One storage key is one choice in a run.** The first result of a storage key is kept in
  `ctx['tasks']['global']` and reused: a second request of the same key gets it, whatever it asks. That keeps
  a stack coherent - every step sees the same Python, the same compiler. When the second request **asks
  another version** than the first one, the engine says so and keeps it
  (`ctx['tasks']['reuse_conflicts']`: the storage key, the version in use, what was asked, what the first
  request asked):

  ```text
  cMeta warning: "python" was already chosen in this run (version 3.13.15) and is used again, though this request asks version=3.14.8 (the first request: 3.13.15) - in one run a storage key is one choice; another version needs a storage key of its own, or a run of its own
  ```

  A version asked where the first request left it open is no conflict when the result has it (3.13 for
  3.13.15); a word or a range (`latest`, `<3.14`) is not judged. `reuse_conflict` decides what happens -
  the key of `config::task` (every run of a machine), `--use.init.reuse_conflict=<mode>` (one run) or
  `CMETA_REUSE_CONFLICT` (a process): `warn` (the default), `all` (any other parameter asked differently is
  said too), `error` (the run stops: what an exploration wants - a variant must not measure another version
  than the one it names), `ignore`. Two versions of a tool in one run need two storage keys (a `uses:` entry
  with its own `storage_key`, for a tool that does not name one in its `_desc.yaml`); two versions of a
  tool **with dependencies of its own** need two runs - its dependencies have their storage keys too.
- **A pin stays for the rest of the run**: `use` is one dict, merged in place - a pin a sub-task was given
  holds for the tasks after it.
- **A pin nothing took is said.** A pin under a key that is no task's storage key changes nothing, silently
  (`--use.llvm.version=...` where the pipeline sets up `clang`). At the end of the outermost run that ended
  well, the engine keeps the keys given to it that no task of the run had - the runs of their own it started
  included - in `ctx['tasks']['use_unused']` and says each, with the storage keys that did run:

  ```text
  cMeta info: --use.pyhton was given, and no task of this run has the storage key "pyhton" - the storage keys of this run: host, init, python, runner
  ```

  Not judged: a run that handed its pins to another process (`ctask.run_pins`), went to another host
  (`--on`), or stopped before its sub-tasks (help, `--versions`); the machine's own defaults; what a task
  pins for its own sub-tasks. The line says what the engine knows - that no task of that key ran: a task
  that reads the pin of another key itself (a compiler looks at the pin of the other language's compiler
  to stay in its family) has used it all the same. `CMETA_TASK_UNUSED_PINS=off`: nothing is kept or said.
- **What a tool really is decides whether two versions can stand side by side.** The cache keeps an entry
  per version, and a version given through `--use` enters the cache identity of its sub-task - a tool that
  is installed into its entry (a downloaded release, a source build, a Python of `uv`) has every version
  beside the others. A Python **package** lives in a Python environment: two versions of one package in the
  same environment replace each other, and the entry of the first then names a version that is no longer
  there. A tool of the system (apt, winget, brew) is one version on a machine.
- **A sub-task that fails gives its caller's state back.** The engine gives the caller its own `params`,
  `cparams`, `local` values and `control` back when a sub-task ends - also when it fails (a failure used
  to leave the sub-task's parameters in the shared context), with the results the sub-task
  took out of the run to choose its own (`preserve_global_keys`) and the folder the caller was in. A
  pipeline stops at a failure anyway; a caller that goes on - an exploration - finds what it had. The
  outermost run of a command keeps what its failure left (what a person looks at). `CMETA_TASK_RESTORE=off`:
  as before.

The switches, all on unless they say `off` (`no`, `false`, `0`): `CMETA_TASK_INHERIT_PINS` (a run of its own
takes the pins of the run that started it), `CMETA_TASK_RESTORE`, `CMETA_TASK_UNUSED_PINS`; and
`reuse_conflict` / `CMETA_REUSE_CONFLICT` above.

### Exploring versions side by side

An exploration - the same task or program with several versions of a tool, a model, a compiler, to compare
what works, what it gives and how fast - is a caller that runs every variant as **a run of its own**:

```python
for variant in ({'python': {'version': '3.12'}}, {'python': {'version': '3.14'}}, {}):      # {}: what the machine has
    r = self.cm.access({'category': TASK_CATEGORY, 'command': 'run', 'arg1': task, 'use': variant,   # no ctx
                        'con': con, 'quiet': True})
```

- **Each variant chooses anew.** Without the caller's `ctx` nothing a variant chose is seen by the next one;
  the pins the exploration itself was given (`cx task run <exploration> --use.compiler-c.name=clang`) hold
  for every variant, below the variant's own. From a shell the same is one command per variant:
  `cx task run <task> --use.python.version=3.12`.
- **The versions stay, and a variant switches between them by asking.** A version asked for is set up once,
  into an entry of its own, and found again by every later request of that version (a tool installed into
  its entry: the second version of `yq` stands beside the first, and asking the first again takes it from
  its entry). So the newest version of a tool, the one most people use and an older one stand side by
  side, and the same task runs with each: `--use.<key>.version=<v>` is the switch.
- **What an exploration leaves is seen by the requests after it.** A request without a version takes the
  highest version among the entries it sees ("Several usable entries" below), in every plugged repository -
  on purpose: a plain request reuses what fits. An exploration that keeps its versions so changes what such
  requests get. To keep the day-to-day runs as they were: remove the entries (`explore-tool-versions` does,
  unless `--keep`); or pin the machine's own version (`cx config set task --meta.use.<key>.version=<v>`);
  or give the exploration **a cache repository of its own** - `--use.init.default_cache_repo=<repository>`
  makes every entry of a run, its dependencies included, found and made there - and unplug that repository
  (`cx repo unplug`), or hide it from a call (`--hide_repos=<repository>`), outside the explorations.
- **A variant that changes a Python package gets an environment of its own**, so that the versions do not
  replace each other: `--use.python.with.venv_path=<folder>` (the venv `<folder>/.venv`, made if missing).
  A folder **inside a cache entry** - the exploration's own - keeps the venv the variant's; a venv at
  another place of one's choice is offered to later plain requests whose version fits
  ([tool/python](../../tool/python/README.md), "Which Python a request gets"). Another version of Python
  (`--use.python.version=<v>`) is another environment too - the one every request of that version shares.
- **A variant must run what it names.** With `--use.init.reuse_conflict=error` (or `CMETA_REUSE_CONFLICT=error`
  for the exploration's process) a variant whose pin meets an earlier choice stops instead of measuring
  that one; `use_unused` of the variant's context names a pin nothing took; a version a tool cannot give is
  an error of its setup.
- **Another machine, the same words.** `ctask.use_words(variant)` after `cx task run <task>` in
  `cx host run`, a pod or a Slurm job.

`cx task run explore-tool-versions <tool> --versions=... [--program=<program>]` does this for one tool
and records a verdict per version; `--use.<key>.version=<v>` on any command is one variant by hand.

## Running the same words elsewhere: `--on`

Docker/Podman instances have their own cMeta engine, home, index and local tool cache. Selected
recipe repositories are live bind mounts of the caller's filesystem, not duplicate clones: ordinary
edits are visible on both sides without a sync operation. `--on_repos=a,b` selects those repositories;
the default is the public AOps repository. The caller's whole `local` repository and repositories
flagged `secrets` are not mounted. Configured data repositories can also be shared (`--on_data=none`
disables them); individual state/result artifacts can be shared with `--on_artifacts`.
There is no automatic whole-CMETA copy or bisync. Windows Python environments/tool binaries are not
reused as Linux tools; the image's engine resolves its own tools and cache.

Protected state subpaths can use `--on_artifacts.state.storage=volume` together with
`--on_artifacts.state.cref=state::local:my-app/volumes/app`; the host retains an ownership registration,
and the files physically live in a Linux engine volume. See the resolver guide for backup/lifecycle.
With no `--on`, execution stays local unless an artifact's `on:` block supplies a route.
`--on=here` forces local execution. A template requires its engine prefix, such as `docker:ubuntu`,
`podman:debian` or `wsl:ubuntu`; a bare name denotes an existing host artifact.

`--on=<host>` on any `cx task run` / `cx program run` / `cx tool setup` / `cx app run` hands the whole
command line, as typed, to a host and returns its result:

```bash
cx program run test-nmm-c-cpu cpu -q --on=docker            # an instance of the container template ubuntu on this machine's docker, made on first use
cx program run test-nmm-c-cpu cpu -q --on=docker:debian     # another template; --on=podman[:<template>] the same with podman
cx program run test-nmm-nvcc-cuda cuda -q --on=docker --on_template.cuda_flavour=devel   # the template's CUDA overlay (the GPU through the engine)
cx task run test-python -q --on=wsl                          # a WSL distribution made from the same template (Windows)
cx tool setup gcc --install -q --on=lab-thinkpad-ubuntu      # a fleet host (cx host ls); a Windows host needs "access: shell: powershell"
cx task run test-python --on=docker --on_template.os_version=24.04 --on_repos=ctuninglabs@cmeta-aops,my-repo
```

How it works (`v2.py`, `_run_on`): the outermost task of a command line started from the CLI sees the word,
resolves the host - a host artifact, `get-host--docker` for `docker` / `podman`, `get-host--wsl` for `wsl`
(`--on_instance`, `--on_repos`, `--on_data`, `--on_arch`, `--on_new_host`, `--on_refresh_cmeta` (the image's uv and
cMeta built again, a newer release) and `--on_template.<key>` go to them; the compute word of the run picks the
template's overlay when it has one: `cuda`, `rocm`) - and runs
`CMETA_ON=here cx <the words minus --on and --on_*>` there through `cx host run`, quoted for the host's
shell (POSIX, or PowerShell). The inner run never delegates again. `-q` and `-v` travel as typed; a terminal
here is a terminal there (`ssh -t`, `docker exec -it`), so the inner run asks its questions as a local run
would, and a run without one (a script) stays without one. The result is the inner exit code plus `run_on`
(host, words, engine, image, whether the instance was made now, the terminal, the data repositories), also
in `ctx['on']`; the inner run's provenance and repro records carry `run_on` too (host, from, engine, image;
`cx program provenance --as_flags` adds `--on=<host>`); one closing line says where it ran and how to open
a shell there. An instance's cMeta home and cache are its own, never the machine's; the repositories mounted
into it are the machine's, live. `--on_pull` makes the run work in `~/work/<run id>` there (its repro records,
what `--save_here` writes) and brings that folder back into `on-runs/<run id>` here; `--on_rm` makes a
throwaway instance for the run and destroys it after. `--on_detach` keeps the run going there after the command
returns - a server: it runs in a session of its own, its output in `~/cmeta-detached/<run id>.log`, its process group
and the start time of its process in the `.pid` file next to it, and the closing line says how to read the output and
how to stop it - `<run id>.stop`, a script that stops the group only while that process is the one started (after a
restart of the host the number may belong to another program); `--on_ports=8080`
(or `8080:80`, comma-separated) publishes ports of a new instance on 127.0.0.1 (a container cannot publish a port later:
an instance made without it says so):

```text
cx tool run python --on=docker --on_instance=web --on_ports=8765 --on_detach -- -m http.server 8765
cx host run web "tail -n 50 ~/cmeta-detached/<run id>.log"            # what it prints
cx host run web "sh ~/cmeta-detached/<run id>.stop"                 # stop it
```

POSIX hosts and instances only for now (a Windows host refuses `--on_detach`). Started from a terminal on a
Windows machine, a detached run asks for no terminal: its words reach the host on stdin, from a temporary script,
where cmd.exe cannot strip their quotes (a run that keeps its terminal gets a quoted command base64-encoded). A coding
agent on another machine is the same: `cxt run-ai --project=<cRef> --new -q "<request>" --on=<host> --on_detach` - the
project named by its cRef resolves there, and its records come back with the project's sync.

For an interactive terminal that can be reattached after a disconnect, use GNU Screen:

```console
cxt run-ai --project="work::my-project" --on=my-host --on_screen
cxt run-ai --project="work::another-project" --on=my-host --on_screen=another-task
```

The bare flag uses the command's artifact alias as the screen name (`run-ai` here). Repeating the same name
reattaches to the existing command without submitting its prompt again; its original window title shows the
project. Use different names for independent tasks. Closing SSH leaves the remote task running; quitting the
harness normally lets run-ai finish and closes the screen. A later launch follows run-ai's usual conversation
rules. `--on_screen` requires a client terminal and a POSIX target with GNU Screen, detected or installed through
the cMeta tool. It cannot be combined with `--on_detach`, `--on_pull`, `--on_rm` or `--on_isolated`.

Docker templates can declare `instance_artifacts` to bind individual host cache/result roots, or a run
can select them with `--on_artifacts.state=result::local:my-application-state`. A writable result is
created when absent; the container sees it at `<home>/artifacts/state` and receives its reference,
inside/host paths, mode and source OS in `CMETA_ARTIFACT_MOUNTS`. The host's entire local repository
remains private. This supports durable application data shared between native and container execution
without keeping that data in the container's writable layer. Mounts persist in recreation arguments;
an existing instance refuses changed mount selections. Existing instances without artifact mounts keep
their previous mounts. See [get-host--docker](../../task/get-host--docker/README.md) for declarations
and filesystem requirements.

An ssh host runs the words on its own clones and home. `--on_isolated` runs them on THIS machine's repositories
instead (`ctuninglabs@cmeta-aops`, or `--on_isolated=<repo>,<repo>`): they are copied to `~/cmeta-tests/on-<run id>`,
a throwaway cMeta home there plugs them, the run uses it (the host's own engine, its own home untouched) and the
folder goes afterwards (`--on_keep` keeps it). A repository flagged `secrets: true` never leaves this machine.

An artifact can carry its own route, so that no word is needed - a task's `_desc.yaml`, or a program's (the
program category hands it to the task):

```yaml
'on':                           # quoted: YAML 1.1 reads a bare on as the boolean true
  requires_os: [linux]          # the pipeline needs a Linux userland (test-sglang, OpenShell, TGI)
  windows: docker:sglang        # the route on a Windows machine (an instance of the stack template sglang)
  darwin: docker:sglang         # and on a Mac
  default: docker:vllm-cuda     # the route everywhere when the command line names none (a stable stack image)
```

The real ones: test-sglang (Linux only: Windows and macOS go into the SGLang stack, whose compute variant follows
the run's `--compute`) and test-vllm (Linux and macOS natively, Windows into the ubuntu template's instance).

The OS's own route wins, else `default`; nothing happens when this OS satisfies `requires_os` and no route is
forced for it; an OS that is not allowed and has no route stops the run with the options. `--on=here` on the
command line keeps a run local whatever the block says; `--on=<ref>` wins over it.

Instances are kept and managed by the host category: `cx host ls --made`, `cx host snapshot <instance>
[--name=..]` (docker: a committed image; WSL: an exported tar) and `cx host restore <instance> [--name=..]`,
`cx host push / pull <instance> ...` (docker cp, or cp through wsl.exe), `cx host destroy <instance>`. A
test-on-hosts round takes instance refs in `--hosts` (`docker:ubuntu,docker:debian,wsl`): the matrix of OS
images runs on the carriers that have an engine, with the tree where the instance mounts it.

### An artifact's own route: the `on:` block

A program (or a task) whose pipeline runs on some OSes only can say so in its `_desc.yaml`, and where it should
run instead; a command line that names no `--on` then takes that route by itself:

```yaml
# the key is quoted: PyYAML (YAML 1.1) reads a bare "on" as the boolean true (the readers take both)
'on':
  requires_os: [linux]        # the OSes the pipeline supports (windows, linux, darwin)
  windows: docker:sglang      # the route on a Windows machine: a container of that template (the GPU through the engine)
  darwin: docker:sglang       # on macOS
  default: here               # optional: the route when the machine's OS has none above (here | <any --on ref>)
```

The machine's own OS picks its route, else `default`; `here` (or no route) means a local run. An OS that is not in
`requires_os` and has no route is refused with the cure (`--on=docker`, `--on=wsl`, `--on=<host>`, or a route for
it in the block). `--on` on the command line always wins (`--on=here` forces a local run), and the inner run of a
delegation never reads the block again (`CMETA_ON=here`). The program category reads the block when
`cx program run` starts and hands it to the task category as `on_block`; a task's own block is read by the task
category once its `_desc.yaml` is loaded. `program/test-sglang` and `program/test-vllm` carry one: on Windows they
run in a container, on Linux here, as before. Tests: `test_run_on.py` (the route), `test_program_on_block.py` (the
hand-over).

## A step run by hand: `--cmd_prepare`, `--cmd_resume`, `--cmd_shell` (since 2026-12-26)

Any task, tool, program or benchmark that runs its commands through the task `cmd` can stop at one of them, let a
person run it by hand (changed, under a profiler or a debugger, on the same machine without cMeta), and then go on as
if cMeta had run it: the outputs collected, the checks, the summary, the records. Three control words of the task
category, read by the outermost task of a call; they never enter a cache's identity, so nothing is rebuilt:

| Word | What happens at the step |
|---|---|
| `--cmd_prepare[=<step>]` | The step's folder gets `_run_before.bat\|sh` (its folder, its variables quoted for the shell, its commands, stopping at the first that fails, the return code into `_run_rc.txt`), `_run_after.bat\|sh` (the same command line with `--cmd_resume`, from the folder it was typed in) and `_run_state.json`. Nothing of the step runs, and nothing after it: the call ends with what to run. |
| `--cmd_resume[=<step>]` | The same call again. The steps before come from their caches; the step takes `_run_rc.txt` (and `_run_stdout.txt` / `_run_stderr.txt` of a step whose output is read) instead of running; the outputs the run by hand made are kept; the rest runs as usual. A step that was not prepared, a `_run_before` that did not finish, or another command than the one prepared is refused with the reason. |
| `--cmd_shell[=<step>\|all]` | A shell INSTEAD of the step's command(s), in its folder with its variables, its prompt marked `(cmeta)` and `CMETA_SHELL=cmeta` set; the commands and `_run_before` are printed. When the shell exits the call goes on: the return code is `_run_rc.txt` when `_run_before` ran in the shell, else the shell's exit code (`exit 3` says it failed). `all`: a shell at every cmd step. It does not go with `-q`. |

**Which step.** `<step>` is the storage key of a cmd step (`-v` shows the TASK lines of a run). Without one, the step
the outermost task names with `decoupled_step:` in its `_desc.yaml`: `compile-and-run-program` names `run-program` (the
program's run command; `--cmd_shell=compile-program` gives the compiler's), the task `cmd` itself names `cmd`. A task
that names none asks for the word. A step that never ran in the call is said at the end (prepare, resume: an error -
the call ran whole).

```bash
cx program run test-nmm-c-cpu cpu --cmd_prepare      # compiles, writes the run step into its folder, stops
<folder>/_run_before.sh                              # the run, by hand (or nsys profile ... the command in it)
<folder>/_run_after.sh                               # = the same line with --cmd_resume: outputs, stats, summary
cx program run test-nmm-c-cpu cpu --cmd_shell        # a shell instead of the run; exit goes on
```

**What it is made of.** The category keeps the mode in `ctx['tasks']['decoupled']` and gives each task's code its
storage key (`ctx['tasks']['run_control']['storage_key']`). The task `cmd` acts at its step (`decoupled_run`); when it
prepared one it marks the call stopped: `use_` runs no later entry, a task runs no more code (an error its code returns
after the stop is a consequence, not a failure), an attempt in a cache entry ends as `failed` (never served as a result,
resumed in the same folder by the same request), and the outermost task says what to run. `compile-and-run-program`
returns at once after a pipeline that stopped (it keeps no `_repro_ctx_*` file for it); `setup-run` keeps the outputs
of a run made by hand. The engine's `utils.sys.run` writes the variables quoted (`set "K=V"`, `%` doubled; `export
K='V'`) and opens the shell (`open_shell_instead`, `shell_prompt`; cMeta after 0.49.0 - an older engine refuses
`--cmd_shell` with a message and writes the older quoting).

**Limits.** A step a task runs with `utils.sys.run` or `subprocess` itself, not through the task `cmd`, is not met.
Variables that carry a secret are not written into `_run_before`; its first lines name them, to set by hand. A library
built on the way by its own `compile-and-run-program` compiles only (`skip_run`), so `run-program` is the program's own.
`cx cbench measure --out=<folder> --cmd_prepare -- <command>` writes the harness with the command the same way, and
`--cmd_resume` records the run made by hand.

## Data repositories: models and datasets apart from the tools

A data task says where its entries belong with `cache_repo_key` in its `_desc.yaml` (`get-hf-model` and
`get-hf-dataset`: `data`); a caller can say it for a generic step in the `uses` entry (`cache_repo_key: data`
on a `download-file` or `clone-git-to-cache` step). The key is resolved through `cache_repos` of
`config::task` - `cx config set task --meta.cache_repos.data=my-models` after `cx repo init my-models
--path=D:\models` - or for one run with `--use.init.cache_repos.data=my-models`; an explicit `--cache_repo`
or the run-wide `default_cache_repo` still wins. Nothing set: the entries stay in `local`, as before. A lookup
spans every plugged repository, so an entry is found wherever it lives.

With `--on`, every repository of `cache_repos` is mounted into the instance under `$HOME/data/<alias>` and
plugged there, the config inside gets the same keys (`--on_data=data,models` restricts the set,
`--on_data=data=my-models` names one without the config key, `--on_data=none` mounts nothing), and after the
run each data repository is indexed here again: a model fetched inside lands where one fetched here does,
and the entry made on one OS is reused on another (the cached result's paths are rewritten to the entry's
current place at reuse). The tools of a run never go there: each environment keeps its own.

## Two reuse layers

- **In-memory memo (per run):** `store_global: True` + `storage_key: <key>`. A later
  task asking for the same key gets the stored result instantly. `setup` forces
  `storage_key: "{{$params.name}}"` so `python` is set up once; `init`/`runner`/`host`
  pin fixed keys.
- **On-disk cache (across runs):** `cache: True` stores result + built/downloaded files
  in a `cache`-category entry, matched semantically by tags + params:
  - `cache_params:` — identity params; `@key` = fuzzy/conditional version match;
    `{{...}}` entries are templated.
  - `cache_extra_params:` / `cache_extra_tags:` / `cache_extra_alias:` — templated extras.
  - `cache_features:` — softer match to disambiguate multiple entries.
  - `cache_name:` — force an explicit entry name.
  - CLI: `--update` (rebuild), `--clean` (wipe), `--new` (fresh entry), `--path=<dir>`
    (distinct path = distinct entry). Unfinished entries carry a `tmp` tag;
    `--check_versions` on the command line re-detects the cached version of THAT tool and
    invalidates a stale entry (a driver replaced under the cache); nested tools and the
    `check_versions` config are not checked (since 2026-10-30; before, nothing was).
    `--update` rebuilds an entry from what is installed; upgrading the *tool* itself is
    `cx tool setup <tool> --upgrade` (see [tool-abstraction.md](tool-abstraction.md)),
    which switches `update` on for its run so the entry records the new version.
  - A reused tool entry is completed from the tool's *current* `_desc.yaml`: `task/setup`
    lays the declarative `features` block of the meta (the `all` / host-OS / `linux` block the
    detection also starts from) under the cached features in `finish_dynamic_result`, so a key
    the meta gained after the entry was cached (a compiler flag, for example) is there on every
    use without `--update`; what was detected keeps its value, and the entry's files are not
    rewritten — they stay the record of what was detected.
  - Files in an entry: `cmeta-task-cached-result.json`, `cmeta-task-cached-ctx.json`
    (and `cmeta-task-saved-*.json` with `--save`), and `cmeta-task-running.json` while an
    attempt runs (who, since when, for which request). The result is what a reuse reads; the
    ctx file is a record for people, which no code reads back. Neither keeps a secret of the
    environment: see [What a file keeps of an environment](#what-a-file-keeps-of-an-environment-since-2026-12-15).

## The cache entry of a run (since cmeta-aops 0.45.0, cMeta 0.34.2)

An entry is in one of five **states**, derived from its tags, its files and the lock of its
folder - nothing to configure (`cx cache show` prints them, `cx cache classify` is the API):

| state | what it means | served as a result? | a matching request |
|---|---|---|---|
| `ok` | result with `return 0`, recorded paths present | yes | uses it |
| `running` | the folder's lock is held: another process builds it | no | waits for it, then uses its result |
| `crashed` | the `tmp` tag of an attempt whose process is gone | no | resumes it in place |
| `failed` | the last attempt ended with an error (`failed` tag, the error in the result file) | no | resumes it in place |
| `broken` | the result file cannot be read, or is missing from an entry the task engine made (its request record or ctx file is there), or the recorded `tool_path` / `git_path` is gone | no | resumes it in place |

(A cache artifact that never carries a result - a program's build workspace, a folder used as storage - is
`ok`: nothing of the states applies to it and `clean` leaves it alone.)

The rules, in the order the engine applies them:

- **A retry of the same configuration resumes the same entry.** A heavy task (a 1 GB
  download and a 10 GB build) that fails is restarted *in its entry*: the download is
  there, the attempt counts up. "The same configuration" = the parameters the request was
  made with (`request_params`, recorded in the entry at its creation) and the same `--path`.
  A request with another configuration - a different version, or none where the failed
  attempt had one - gets its **own, new entry**; the failed one stays, resumable by its own
  configuration, until `cx cache clean --failed`. Nothing of a failed attempt leaks into
  another request. (Entries made before the record existed are matched by the parameter
  subset rule of before.)
- **The request drives a resumed run.** The task gets the request's parameters; at the end
  the entry's `params` are **replaced** by them (plus what the task reports in
  `_update_params`), never merged with the old ones. A task that wants to check what it
  resumes reads `ctx['tasks']['run_control']['cache_resumed']` (`state`, the entry's old
  `params`); whether the content of the entry is still right for the request (is the source
  tree complete, is it the right version) is the task's business.
- **`failed` is an attempt, not a result.** A cached failure is never returned to a later
  request; the request resumes the entry and the task runs again.
- **Identical requests at once make one entry.** The find-then-create of the lookup runs
  under the lock of the cache repository's category folder (`<repo>/cache.lock`, held for
  milliseconds); the attempt holds the lock of its entry's folder (`<entry>.lock`, the same
  lock a `delete` of the folder takes) from the choice of the entry until its result and
  tags are written. A second identical request finds the entry `running`, waits for it (a
  notice after 3 s naming the process; up to `CMETA_CACHE_WAIT_TIMEOUT` seconds, 86400) and
  then uses its result. A different configuration does not wait: it makes its own entry.
- **The result before the tags.** A successful attempt writes its result and ctx files
  (atomically) *first*, then clears the `tmp` / `failed` tags: no entry is ever "finished"
  without its result. A failed attempt writes its result (the error) and sets `failed`. A
  killed process leaves `tmp` and the running file: the entry is `crashed` and resumable; its
  lock died with the process.
- **Nothing is deleted on its own.** `cx cache clean` removes the crashed entries by default
  and takes `--failed`, `--broken`, `--unfinished` (all three) and `--all --force`; a running
  entry is never removed: `clean` skips it, and `cx cache delete` of it waits for the attempt
  (`CMETA_LOCK_TIMEOUT`, 30 s) and fails as a whole while it goes on - record and folder stay.
- `--update` and `--clean` rebuild the selected usable entry in place, as before, as an
  attempt under its lock (the explicit overwrite); `--new` makes a fresh entry.

### Several usable entries: which one a request takes

A request often matches more than one usable entry: three versions of a tool, the same version
built for two targets. They are offered in this order, and a quiet run (`-q`) takes the first:

1. the task's own `sort_keys` (`_desc.yaml`), or by default the highest version
   (`@cmeta.params.version-`), then the lowest `priority`, then the `path`;
2. the entry's `sort` value, when it has one;
3. **the time of creation, the newest first** (`creation_timestamp` of the entry's meta);
4. the alias, then the UID.

Step 3 is what makes the choice the same on every machine. Two entries that are equal on steps 1
and 2 - a second entry made with `--new`, the two entries that identical requests at once made
before 0.45 - used to fall to their aliases, which end in a random UID: one machine took the older
entry, the next one the newer. Now the entry made last is taken everywhere; an entry without a
time of creation comes after the ones that have one.

When the time of creation decided, a quiet run says so in one line:

```text
NOTE: 2 cache entries have the same version, priority, path: the newest is used - task--setup--jq--5f0c..., made 2026-10-12T10:07:10+00:00
```

and a run that asks adds "(entries with the same version, priority, path are listed newest first)"
to its question. Without the console (`--con-`, the API) nothing is printed. `cx cache show
--duplicates` lists the usable entries that no request can tell apart, group by group, and `cx
cache clean --duplicates` keeps the newest of each group (cMeta 0.35.1 and later).

What a resumed attempt finds in its entry, for the three things most entries hold:

- **A download** (`task/download-file`). A file gets its name only when it is complete: the
  engine compares what arrived with the size the server announced, so a transfer that the
  network cuts is an error, and a checksum (`md5sum`), when the tool gives one, is compared
  before the name is given. Until then the bytes are in `<name>.download` in the working
  directory, with a small record next to it (`<name>.download.resume`: the URL, the file's
  ETag or date on the server, its size). The next attempt asks only for the rest, with an HTTP
  range request that the server answers only if the file is still the same one; it starts
  over when that cannot be guaranteed (no record, another URL or mirror, a server without
  ranges or validators, a file that changed). The partial file lives outside `directory`
  because the tools ask for a clean `directory` on every attempt. An archive is downloaded
  again when the run was stopped while unpacking it (the unpacked tree and the archive are
  in that folder). `--resume-` starts every download at its first byte.
- **A folder named by the request** (`--path`, the venv path of a python). cMeta records a
  folder under the name the request gave it and resolves no link: a venv made at
  `<link>/venv` is found again at `<link>/venv`, whatever disk the link points to today.
  The same folder named by another path (its physical path, a second link) is another name
  and gets its own entry. Tasks that report a path from the current directory use
  `folder_as_named()` of the task API for it (`os.getcwd()` is the physical path on Linux
  and macOS).
- **A question.** A run without a terminal (a detached job, `nohup`, CI) cannot be asked
  anything: a question is then an error that names the flag which answers it in advance
  (`-q`, `--install`, `--build`, `--update`, `--skip_size_check`, `-f`), the attempt ends
  `failed`, and the same request with the flag resumes it. No answer is ever made up. Tasks
  ask through `ask()` of the task API, never through `input()`.

## What a file keeps of an environment (since 2026-12-15)

A context holds the environment of the process that ran the task - the host task's `os_env`, the
`cur_env` of every command - with whatever was in it: the key of an AI gateway a session runs
through, a token that `cx secret run` gave the process, the secrets a server holds. A cache
repository is copied by backups and syncs, so the files of a run keep less than the run has. The
rule lives in one place for every writer (`category/task/api/ctask.py`, "What a file keeps of an
environment"):

- **Names are kept; a value only where something reads it back.** A copy of a whole environment
  (`os_env`, `cur_env`, `collected_env_before`, `collected_env_after`) keeps no value: nothing reads
  one back. The one exception is the `os_env` of a file whose content is used again (a cached
  result, the compile context of a program's build), which keeps the values that carry no secret.
  The variables a task, a tool or a caller sets (`env`, `envs`, `genv`, `environ`, `environment`,
  `_aggregate.env`, a key `env_<...>`, `<...>_env` or `<...>_envs`, in any case; a list of
  `NAME=value` texts under such a key too) keep their values - a reused result hands them to the
  next commands - unless the variable carries a secret. What was handed over as secrets (`secrets`,
  `env_secrets`) keeps no value. An empty value carries nothing and stays: a variable that a run
  blanked on purpose is blank at the reuse too.
- **A variable carries a secret** when one of these says so, in this order:
  the secret category or a gateway put it into the environment - they name their variables in
  `CMETA_SECRET_VARS` and `CMETA_AI_GATEWAY_VARS`, lists of names that travel with the environment
  to every process below; this machine names it (`secret_variables` of `config::task`); its value
  says it - a URL with a password inside (`scheme://user:password@host`, the password may be empty)
  or with a long text alone before the `@`, a credential among the parameters of a URL (`?sig=`,
  `&access_token=`, a name that ends with such a word; a long `?key=`, `?auth=`, `?code=`) or of a
  connection string (`AccountKey=`, `Password=`), an authorization header, a private key; its name
  says so and it is no false friend.
  The words of a name (compared in upper case; a part is what stands between `_`, `-`, `.`):
  `SECRET`, `PASSWORD`, `PASSWD`, `PASSPHRASE`, `PASSCODE`, `CREDENTIAL`, `COOKIE`, `BEARER`,
  `SIGNATURE`, `AUTHORIZATION`, `WEBHOOK`, `CONNECTION_STRING` anywhere in it; `KEYS`, `PAT`, `DSN`,
  `PASS`, `PWD`, `PSK`, `JWT`, `PRIVATE` as a whole part; `KEY`, `TOKEN`, `AUTH`, `SESSID`,
  `SESSIONID` as a part or the end of one (`API_KEY`, `APIKEY`, `GH_TOKEN`, `OAUTH`); `SESSION` and
  `HEADERS` as the last part; the names `SSHPASS` and `OPENCODE_CONFIG_CONTENT`.
  The false friends that stay: `PWD`, `SSH_AUTH_SOCK`, `DESKTOP_SESSION`, `WT_SESSION`,
  `SECURITYSESSIONID`, `CMETA_TEST_SESSION`, the lists of names themselves, the name of a setting
  of git (`GIT_CONFIG_KEY_<n>`), a public key (`..._PUBLIC_KEY`, `..._PUBKEY`), the file
  `GOOGLE_APPLICATION_CREDENTIALS` names, a few settings of tools; a name that ends with a word for
  a place or a setting (`..._PATH`, `..._FILE`, `..._DIR`, `..._FOLDER`, `..._HOME`, `..._PREFIX`,
  `..._PORT`, `..._ALIAS`, `..._MODE`, `..._TYPE`, `..._TTL`, `..._TIMEOUT`: `SSH_KEY_PATH` says
  where a key is); a switch, whatever it is called (its value is `0`, `1`, `true`, `false`, `yes`,
  `no`, `on` or `off`: `HF_HUB_DISABLE_IMPLICIT_TOKEN=1`) - and `not_secret_variables` of
  `config::task` for one of your own (`CACHE_KEY` and `GPG_KEY` are taken for secrets by their
  names). `OLDPWD`, `GPG_TTY`, `XAUTHORITY`, `KEYBOARD_LAYOUT`, `MAX_TOKENS`,
  `TOKENIZERS_PARALLELISM`, `GIT_ASKPASS`, `XDG_SESSION_ID`, `SESSION_MANAGER` are no secrets by the
  words themselves. A key that holds a credential by its very name (`apiKey`, among the providers of
  a harness) is left out wherever it stands, in a block of variables or not.
- **What is left out is removed, and named.** The variable is not in its block any more, and the
  file says so in its record `_env_left_out`: `{<path of the block>: {<variable>: <the length of
  its value>}}`. Nothing stands in the place of a value: a kept context is merged back into a
  running one (a program's build) and a kept result gives its variables to the next commands, so a
  text left there would become a command's environment - in this code and in every older one that
  reads the file. Only the words of a command line (`origin.cli.cmd`, the `command_line` of a
  reproduction folder, the line of a run delegated with `--on`) keep the name with a text in the
  place of the value - `--env.HF_TOKEN=<left out: 37 characters>` - because words are a text for
  people, never an environment. They are read as the engine reads them: `--env-secrets.X=`,
  `--env.X,=`, `--env.linux.X=` set a variable too.
- **Reuse.** A reused entry gives the next commands what its result kept. A variable that was left
  out comes from the environment of the reusing process when it has one (under both task engines:
  the host task gives it back, and every command takes it from the process), and is absent otherwise:
  a token is never taken from a cache, and a renewed one is used at once. The key of an entry
  (`cache_params`, `cache_features`, the request record) never held a value of an environment, so
  the same entry is found whatever the variables are. A tool that needs a secret at every use takes
  it from the process (`cx secret run`, the `secret_env` of a task), not from the `_aggregate.env`
  of a cached result.
- **The files this covers:** a cache entry (`cmeta-task-cached-ctx.json`,
  `cmeta-task-cached-result.json`), `--save` and `--save_here` (`cmeta-task-saved-*.json`), a
  program's build folder (`_repro_ctx_*.json`), a reproduction folder (`repro/<stamp>/`: the request
  has no such variable, `run.json` names them in `env_left_out`), `cx container render --out`
  (`cmeta-params.json`), and the script a command keeps of itself (`save_script`: such a variable is
  named in the last line of the script, not set). A file made before is read as it is.
- **Not covered:** what the cMeta engine itself writes on request - `-r` beside the reproduction
  folder (`cmeta-repro-input.json`, `cmeta-repro-output.json`), `--dump` (`cmeta-ctx.json`), `-j` and
  `--json_file` - is the request, the context and the result as they are; a secret given as an
  ordinary parameter or typed into a command (`--token=...`, the words after `--`) is a parameter
  like any other; what a command prints and a task keeps (`stdout`) is kept. Give a secret to a
  run in a variable.

A writer of your own does not repeat the rule - it asks the task category for the copy a file may
keep:

```python
r = cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'kept', 'data': {'env': env, 'run': run}, 'con': False})
# r['data']: the copy, with its record _env_left_out; r['left_out']: {<path of a block>: {<variable>: <length>}}
```

This machine's own words are two keys of `config::task` (names or wildcards, with commas), or
`--use.init.<key>=<names>` for one run:

```bash
cx config set task "--meta.secret_variables=CORP_LICENSE,MYAPP_*"    # carry a secret here, whatever their names say
cx config set task --meta.not_secret_variables=KEY_OF_THE_MAP         # only looks like one: its value may be kept
cx config set task --meta.secret_variables --unset                    # the key away again
```

### The files made before: `cx task clean-env`

The files written before the rule keep what they kept. `cx task clean-env` leaves out, in place,
what the rule no longer keeps - a plan by default, the change only with `--apply`:

```bash
cx task clean-env                          # the plan for the cache entries of this home: nothing is changed
cx task clean-env --apply                  # ... and the change
cx task clean-env --path=<folder>          # the plan for every such file in a folder, at any depth
cx task clean-env --path=<folder> --apply
```

Without `--path` it walks every cache entry of every repository of the home (`cx cache show`): the
files of the entry's own folder, of the folders inside it two levels down (a program's build
folders) and of the folder its meta names as its path. An entry that a process is building is
passed over and said (by its repository and its name, `<repository>:<entry>` - a command that is
given a bare name of an entry looks for it in the repository `local` alone), and the change is made
under the lock of the entry's folder - the one an attempt of the task engine holds, one entry at a
time - so no run starts to build in an entry while its files are changed. With `--path` it takes
every file with one of the names below anywhere under the folder - a copy of a cache repository, a
folder where `--save_here`, `-r` or `--dump` wrote, a program's build folder outside the cache - and
the reproduction folders (`repro/<stamp>/`: the request, `run.json` and the README, each a file of
its own in the plan). A file that is a link is never followed or replaced, and a folder that is a
link is not entered: each is cleaned where it really lies, and the command says how many it passed
(`-v` names them). The names:
`cmeta-task-cached-ctx.json`, `cmeta-task-cached-result.json`, `cmeta-task-saved-ctx.json`,
`cmeta-task-saved-result.json`, `_repro_ctx_all.json`, `_repro_ctx_compile.json`,
`_repro_ctx_run.json`, `cmeta-params.json`, `cmeta-ctx.json`, `cmeta-repro-input.json`,
`cmeta-repro-output.json`.

The plan counts files by their kind and variables by their NAMES (with why each one carries a
secret; `-v` names the others too); a value is never shown, on the screen or in the returned
dictionary. A changed file is written beside itself (`<file>.new`) and put in place with one
replace; the rest of its text stays byte for byte what it was (a file that was not written the way
cMeta writes JSON is written again that way, and counted). A cleaned file needs nothing more: a
second run finds nothing in it, and a clean-up that was stopped is finished by the next one. The
entries stay usable - the next run reuses them. One thing changes for an entry made before: a
variable that its result handed to the next commands and that the rule takes for a secret is no
longer handed on - the command gets it from its process. Name a false friend in
`not_secret_variables` BEFORE the clean-up (the plan names every such variable, and why).

What it does **not** reach: the copies of these files elsewhere - a backup, another machine, a zip,
the history of a cache repository kept in git - and the engine's files listed above outside the
folders it walks. A secret that was in such a file is renewed, not cleaned.

## `CTask` hooks (`api_v1.py`)

> For the calling convention, the dict **return contract** and **error handling**
> (`self.cm.catch_error`, soft error `16`, `fail16=True`), see
> [python-api.md](python-api.md).

`InitCTask` (`category/task/api/ctask.py`) is the tiny base. Concrete tasks override,
all optional; the engine calls each if present, in order:
`uses_before_init → init → uses → cache → uses2 → run → cache write → finish_dynamic_result`.

- `init(ctx, params)` → may `{'skip_run':True}`, inject `{'uses':[...]}`, override
  `{'storage_key':...}`.
- `check_params(ctx, params, cparams)` → validate; may `{'stop':True}`.
- `run(ctx, **params)` → the work. Special result keys: `_aggregate` (merged into
  `aggregated`, e.g. `{'env':{'+PATH':[...]}}`), `_update_params` (added to cache
  identity), `add_to_local`; `_impact` timings added for you. A variable of `_aggregate.env`
  that carries a secret reaches the commands of this run and is not kept in the cached
  result ([What a file keeps of an environment](#what-a-file-keeps-of-an-environment-since-2026-12-15)).
- `finish_dynamic_result(ctx, result, params)` → post-process **even cached/memoized**
  results (do PATH/env injection here so it survives caching).
- `customize_cache_artifact(...)` → shape cache alias/tags/params before lookup.

Import: `from task_c36be4b9314a45e0.api.ctask import InitCTask` (the **category** UID —
identical in every task's api code). Command-function naming: `run(self, ctx, foo="")`
→ typed kwargs + `ctx`; a single-`params`-dict form (`foo`/`foo__`, trailing `__`
stripped from the CLI name) is used where the signature is dynamic.

The same module holds the two helpers every task uses instead of the Python built-ins:
`ask(question, how, optional=False)` for a question to the person who runs the command
(`{'return': 0, 'answer': ...}`, or an error that names `how` - the flag that makes the
question unnecessary - when there is no terminal; `optional=True` for a pause, which is
then skipped), and `folder_as_named(named, base)` for the current directory under the
name the request gave it (see "The cache entry of a run").

It also holds `MAX_PROMPT_ARG_CHARS`, `prompt_via_file()` and
`prompt_via_file_done()`: a task that must hand a program a long text as a command
line argument (the agent tasks' interactive sessions, `opencode run`, `openclaw agent`)
writes it to a file above that length and passes a one-line request to read it
first — see [agent-tasks.md](agent-tasks.md#flags-shared-by-run-claude--run-codex--run-opencode--run-agy--run-gemini--run-hermes).

And `file_cache_folder(places, sub_folder, key, con, space)`: the folder of the file cache a task
keeps a large download or a clone in (`global.init.file_cache`, the key `file_cache` of the
`task` config: one place, or several separated as `PATH` is). A task never chooses the place
itself: a place that is away - a USB drive that is not connected - is passed over for the
next one and the run says so, what is asked for (`sub_folder`) is taken from the place that
has it already, and no place of the list stops the run with what to do
(`{'return': 1, 'error': ...}`). `get-hf-model`, `get-hf-dataset`, `clone-git-to-cache` and
`tool/hf` (`hf.cache`) ask it.

## Bootstrap chain & key building-block tasks

| Task | UID | Role |
|------|-----|------|
| `init`   | `ee7466d402654266` | loads `config,task`; fixed global key `init`; no cache |
| `runner` | `1e48cc0c5f6041a5` | `uses: host`; fixed key `runner` |
| `host`   | `96ac7118439c4490` | detects OS/arch/bits, package manager, per-OS var table (`file_ext_*`, `cmd_sep`, `os_sep`), seeds `aggregated.env`; fixed key `host` |
| `setup`  | `a2f9b61079ce4333` | detect/install/build any tool (delegates to `tool` artifacts) — see [tool-abstraction.md](tool-abstraction.md) |
| `cmd`    | `c9ba0a88df394d7f` | the command runner (`utils.sys.run` with merged env; `capture_output=False`+no-timeout ⇒ interactive) |
| `target` | `94decb2ddd28441f` | the **compute** selector — see [program-and-compute.md](program-and-compute.md) |
| `download-file` | `03fed13e2e0447cf` | fetch a file/archive into the cache |

`cx task run test-python` = `uses: [runner, setup name=python]` → `runner` pulls `host`
→ `host` pulls `init`. The second time anything asks for `python`, the global memo
short-circuits before cache is even touched — yet `finish_dynamic_result` still
re-injects PATH so downstream `cmd` tasks stay correct.

## Authoring a task

Use the **`add-task`** skill (`.claude/skills/add-task/`). In short: scaffold with
`cx task add ctuninglabs@cmeta-aops:<name> --yaml`, fix the copyright, write `_desc.yaml`
(clone the nearest sibling), add `api_v1.py` only if you need imperative logic, then
`cx task index <ref>` (or `cx --reindex`). Verify pipeline-only tasks with a real run
(a safe passthrough), not `--info`.
