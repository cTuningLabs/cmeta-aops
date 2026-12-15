<!--
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs. Licensed under Apache-2.0 (see LICENSE).
-->

# The `program` category & the `compute` abstraction

A **program** artifact (`program/<name>/`, category `program,22788f3c30d04e6d`,
API v1) is a compilable/runnable benchmark or app. Like `tool`, the category is a
**thin delegator**; the real work is in each program's `_desc.yaml` (patched onto a
shared template) executed by the `task` engine.

## 1. The `program` category (delegator)

`category/program/api/v1.py`:

| Command | Behaviour |
|---------|-----------|
| `run`     | → task `compile-and-run-program,05437a1aae224270`, mapping `arg1→name`, `arg2→compute` |
| `compile` | `run` + `skip_run: True` |
| `clean`   | remove the build folders of a program from its cache entry (`--target_tmp=<name>` for one, `--all` for every program); folders left inside artifacts before 2026-06 are listed, not removed |
| `provenance` | the provenance record of a run (`--target_tmp`, `--all`, `--diff`, `--as_flags`, `--as_json`): [provenance.md](provenance.md) |
| `update_desc_` | the **inheritance patcher** (the engine behind `inherits`/`updates`) |

So `cx program run test-nmm-c-cpu cpu` = `cx task run compile-and-run-program
--name=test-nmm-c-cpu --compute=cpu`.

## 2. Program artifact anatomy

A program is a data description patched onto a template:

- **`inherits: [template-c-cpu,649899ef3f004e4a]`** — the base pipeline to clone.
- **`local_vars:`** — per-program facts threaded through `ctx['tasks']['local']`:
  `lang`, `src_dir`, `src_file_names`, `target_file_name`, `input_files`,
  `output_files` / `result_files` / `print_files`, `run_time_env`.
- **`params:`** — defaults (`compute: cuda`, `compile: {openmp: True, d: {XOPENME:}}`);
  `params_os:` for per-OS overrides.
- **`use:`** — `--use.<storage_key>` injections into downstream tasks.
- **`updates:`** — patches to the inherited `all`/`compile`/`run` pipelines.
- **`updates_cmd:`** — per-command-line variants (deep dive #3).
- **`'on':`** — where the program runs when the command line names no `--on`: `requires_os` (the OSes
  its pipeline supports), a route per OS of the machine (`windows: docker:sglang`), `default`. The key is
  quoted because PyYAML (YAML 1.1) reads a bare `on` as the boolean `true`; the readers take both. See
  "An artifact's own route" in `task-engine.md`; `program/test-sglang` and `program/test-vllm` carry one.
- **`api_v1.py`** — optional `CProgram(InitCProgram)` with `customize` / `customize1` /
  `customize2` / `customize_run` / `customize_pre` (and program-specific) hooks, invoked
  from the template via `internal_func … internal_func_from_local_key: selected-program`.
  Import: `from program_22788f3c30d04e6d.api.cprogram import InitCProgram`.
  A program **without** an `api_v1.py` takes the hooks of the first artifact in its `inherits`
  list that has one (`select-program`, added 2026-11-15): a family of programs shares one module in a
  template - e.g. `template-ck-program`, the hooks of the programs converted from CK
  (`inherits: [template-c-cpu, template-ck-program]`). A program with its own hooks keeps them;
  `template-c-cpu` has none, so programs that inherit only it are unchanged.
- **Datasets** — the `dataset` task returns, with `path`, the dataset's `files` in its own order
  (the `files:` list of the dataset's `_desc.yaml`, else by name; the first is the default file),
  `path_files`, `number` (the `number:` of its `_desc.yaml`, for a dataset that is a number) and
  `artifact_au` (added 2026-11-15): a program can take several files of one dataset
  (`{{local.dataset.files}}`) or the number on its command line (`{{local.dataset.number}}`).
  A dataset can be a whole set of inputs (added 2026-11-16): `sub_datasets:` of its `_desc.yaml`
  names them in order with their files, number, tags and a description; the files of a sub-dataset
  are in `files/<name>/` when kept with the artifact, else in the folder the `uses:` task prepares
  (`path_root` of its result). `--dataset=<dataset>/<name>` or `--dataset_file=<name>` takes one;
  the result adds `sub_dataset` and `sub_datasets`. See `task/dataset/README.md`.

### The `updates` patcher (`update_desc_`)

Each entry matches a sub-task in a target `uses` list by key (`task:` or
`internal_func:`), then applies one of: `update:` (deep-merge into the match),
`append:` / `prepend:` (splice sub-tasks after/before), `substitute:` (replace).
A `+key` prepends `+` to append to a list value. This is how `test-nmm-nvcc-cuda` flips
the C template to CUDA (`update` compiler/setup-compile to `lang: cuda`, `append`
`lib-cuda`) and how `build-*` programs append their whole toolchain+build chain.

## 3. The template (`program/template-c-cpu/_desc.yaml`)

Defines three sub-pipelines the driver runs in order, plus `local_vars`:

- **`all.uses`** — always: `customize` hook → **`target` task** → `customize1` hook.
- **`compile.uses`** — `target-sdk` → **`compiler` task** (`lang`+`compute`) →
  `customize2` hook → **`setup-compile`** (builds the compile command) →
  `setup-dynamic-libs` → **`cmd`** (runs `local.compile_cmds`, `storage_key:
  compile-program`).
- **`run.uses`** — `customize_run` hook → conditional profiler setups (perf / nsys / ncu
  / simpleperf / WPR, gated by compute + `profile*`) → `setup-dynamic-libs` →
  **`setup-run`** (builds the run command) → **`cmd`** (runs `local.run_time_cmds`,
  `storage_key: run-program`) → **`finish-run`** (collects `result_files`).

## 4. The `compute` abstraction — the pivot

`compute` is a **list**: `["cpu"]`, `["cuda"]`, `["vulkan"]`, `["android-cpu"]`,
`["metal"]`, or hybrids. On the command line it is `--compute=cpu,cuda`, `--target=cpu,cuda`
(the same option), or the second argument of `cx program run <program> cpu,cuda`; a bare
`--compute` asks, and `cx program targets` lists the targets. How programs use several targets,
how builds for different targets stay apart (`--target_tmp=auto`) and what the results record:
[task/target/README.tech.md](../../task/target/README.tech.md).

The **`target` task** (`task/target/api_v1.py`) resolves it:

1. Normalise (string→list; or interactively pick `target--*` artifacts if `ask`).
2. For each `c`, run sub-task **`target--<c>`** (e.g. `target--cuda` sets up the `cuda`
   tool, exposes `global.cuda.features`, emits env `CMETA_TARGET_CUDA=1`, and has an
   `sdk:` sub-pipeline that sets up `nvcc`: the newest CUDA toolkit that suits the GPU and the
   driver, installed from NVIDIA's archives without root when the system has none, with the
   host compiler the toolkit supports, see
   [tool/nvcc/README.tech.md](../../tool/nvcc/README.tech.md); `target--vulkan` lists the devices of the
   Vulkan loader (`tool/vulkan`) and its SDK step sets up `tool/vulkan-sdk`;
   `target--cpu` records the CPU inventory and sets `CMETA_TARGET_CPU=1`;
   `target--android-cpu` detects the device — deep dive #2).

   Targets are cached, but a cached target still describes the machine it runs on:
   `target--cuda`, `target--rocm` and `target--vulkan` take the features of the tool set
   up in this call, `target--metal` and `target--xpu` parse the probe that ran in this
   call (`uses`), and `target--cpu` probes again when its host fingerprint (name,
   architecture, CPU count) changed. A `CMETA_HOME` copied or shared between machines
   would otherwise build for another machine's GPU.
3. Aggregate each target's `env` / `cmake_vars` — using `env_if_not_used` /
   `cmake_vars_if_not_used` so *unused* targets still set `CMETA_TARGET_*=0`.
4. Store **`global.target = {compute, features, cmeta_targets, cmake_vars}`** and push
   `CMETA_TARGETS` / `CMETA_TARGET_*` into `aggregated.env`.

Every downstream `if:` reads `{{global.target.compute}}` — the single switch selecting
libraries, compilers, profilers and run wrapping. Two consumers filter on it:

- **`select-program`** sets `select_match: {constraints: {supported_compute: <compute>}}` —
  a program is selected only if its `_cmeta` `constraints.supported_compute` matches
  (AND-match; hybrids need all). It then resolves `inherits`, applies `updates` /
  `updates_cmd`, and stores the merged desc in `local['selected-program']`.
- **`compiler`** turns `lang`+`compute` into tool tags `lang-<lang>` + constraints
  `supports_compute`/`supports_os`, then selects + sets up the matching compiler tool
  → `global.compiler-<lang>`.

## 5. Compile machinery — tools → a compile command

1. **`compiler` task** selects a tool tagged `lang-<lang>` supporting the current
   OS+compute (gcc / clang / msvc / nvcc / icx / android-ndk clang), sets it up, stores
   it under `global.compiler-<lang>`. Its `finish_dynamic_result` derives `compiler_flags`
   from the tool's `features.flags`. When several compilers suit a request that names none
   (several tools on the machine, or several cached compilers), it takes the preferred
   compiler of the OS (`preferred_compilers` in `task/compiler/_desc.yaml`: MSVC on
   Windows, GCC on Linux, clang on macOS), then the tool the repository ranks first, then
   the newest version - no question asked, an INFO line names the others;
   `--use.compiler-<lang>.name=<tool>` picks another compiler,
   `--use.compiler-<lang>.version=<version>` another version, and a choice that cannot be
   honoured stops the run. With two Visual Studios installed, the installation follows the
   compiler's version; when none decides it (clang's dependency `msvc`), the newest is taken
   without a question (`--use.microsoft-visual-studio.version=<version>` picks another).

   **One compiler family per build.** The C and the C++ compiler of one run come from the same
   family (`compiler_families` in `task/compiler/_desc.yaml`: gcc and gcc-cpp, clang and
   clang-cpp, MSVC, icx and icpx, aocc and aocc-cpp, the NDK's clang and clang-cpp). A request
   that names no compiler follows the other language's compiler of the run: the one already set
   up, else the one asked for with `--use.compiler-<lang>.name`. So
   `--use.compiler-c.name=clang` alone builds the C++ sources with clang-cpp too, whichever
   language the program sets up first; an INFO line says so, and `--use.compiler-cpp.name=<tool>`
   picks another. When the family has no tool that suits the request, the preferred order
   applies and the INFO line says that too. A request that names no compiler is cached as
   `selected: auto`, and it never takes an entry made by a request that named one: a run that
   asked for clang does not make clang the default compiler of the later runs of the same cMeta
   home.
2. **The compiler tool** carries per-OS `features.flags` (see
   [tool-abstraction.md](tool-abstraction.md)) — the abstraction that makes one template
   work across toolchains. A cached compiler entry carries the flags of the time it was
   detected, so task `setup` lays the tool's *current* `_desc.yaml` features block under the
   cached features on every reuse: a flag added to the meta afterwards is there without
   `--update`, a detected value keeps its own, and the cache entry itself is not rewritten
   (`--update` re-detects).
3. **`setup-compile` task** (`task/setup-compile/api_v1.py`) is the assembler: reads
   `global['compiler-<lang>'].features.flags`, translates `params.compile`
   (`openmp`/`static`/`debug`/`d:{...}`/`fast`) into concrete flags, **scans every
   `global['lib-*']` entry** for include paths / lib paths / lib names / dynamic-lib
   paths, resolves `target_exe`/`target_path_exe`, and emits `local.compile_cmds`
   (compiler cmd + optional `ar` static-lib cmd). The template's `cmd` step runs it.
   A lib name that is the path of a library file goes to the linker as it is (the static
   archives of `lib-openssl` and of the static `lib-*` tools, which a link without `-static`
   would otherwise resolve to a shared library of that name), and a `lib-*` entry whose
   `features.static_unavailable` says why it cannot serve a static build stops a static build
   with that reason (`tool/lib-openssl/README.md`).
   A static build with OpenMP and gcc links the compiler's own static runtime by its path too
   (`libgomp.a`, which the compiler reports with `-print-file-name`; `openmp_static_archive` in
   `tool/gcc`/`tool/gcc-cpp` - the host compiler's when nvcc runs the link), with `-lpthread -ldl`
   and `--as-needed` after it so that the `-lgomp` gcc appends adds no shared library; a compiler
   without the archive stops the static build with what provides it (`tool/lib-openmp/README.md`).
   `libstdc++` and `libgcc_s` stay shared in a static CUDA build on purpose: the shared libraries
   NVIDIA ships (cuBLAS, cuDNN, the dynamic runtime) depend on the shared `libstdc++`, and a second,
   static copy in the executable would put two C++ runtimes in one process; a static CPU build
   (`-static`) links them statically.
   A static link on Linux takes the system's static C library (`libc.a`), which Fedora, the RHEL
   family, Amazon Linux, Azure Linux and openSUSE keep in a package that is not installed by default
   (`ld: cannot find -lc`): a program that links statically sets up `tool/libc-static` before its
   compile - it asks the compiler where its `libc.a` is and installs the distribution's package when
   there is none (`tool/libc-static/README.md`).

## 6. Run machinery

**`setup-run`** (`task/setup-run/api_v1.py`) assembles `local.run_time_cmds`: substitutes
the run-cmd template (`{target_xpath_exe}`, `{run_flags_after_exe}`, `{cmd_main}`,
`{input_files.*}` / `{qinput_files.*}`), folds dynamic-lib dirs into the right per-OS env
var, and wires profiling (perf/WPR/xctrace CPU, nsys/ncu CUDA, cProfile python) and the
Android remote path (deep dive #2). **`finish-run`** collects declared `result_files`
into the result and prints `print_files`.

**Timeouts.** `cx program run <program> --timeout=<seconds>` limits each run command (the
template passes it to its `cmd` step `run-program`). A command that runs past the limit is
stopped with all its subprocesses (a process group on Linux and macOS, a Job Object on Windows)
and the run fails with "timed out". The default is no limit. On an Android target the limit
stops the local `adb` command, not necessarily the process on the device.
`cx task run cmd --timeout=<seconds>` and `cx tool run <tool> --timeout=<seconds> -- <args>`
work the same way.

`--compile_timeout=<seconds>` is a **deadline for the whole compile phase**: from the start of
the compile pipeline, every command that runs before it ends gets at most the time left, the
builds that tools run inside the phase included (a LibTorch or OpenMPI built from source by a
`tool` the program sets up). The program's own compile command is also limited to that many
seconds, as before. A command stopped by the deadline fails with "stopped after N s: the compile
deadline of M s (--compile_timeout) passed"; a command that would start after the deadline is not
started. The deadline ends with the compile phase, so the run phase is governed by `--timeout`
only, and a reused build is not affected. Without the option nothing is limited: a long build is
never stopped by default, so the option is for automations that know how long a build may take
(`compile-and-run-program` opens the deadline in `ctx['tasks']['deadlines']`, `task/cmd` reads it;
pure Python, no external tools).

## 7. Libraries are programs too (`lib-*`)

`lib-xopenme` inherits `template-c-cpu` with `params.compile.lib: True, install: True`
and `skip_run: True` — it compiles a static/shared lib (setup-compile's `lib_*` branch)
and copies headers. Its build result lands in `global['lib-xopenme']` with
`features.paths.{includes,libs,found_dynamic_lib*}` and `lib_names`. Programs pull it via
a `setup name: lib-xopenme` step (appended in `updates`), and `setup-compile`
auto-discovers it by scanning `global['lib-*']`. Same for `lib-polybench`, `lib-milepost`,
and OS/compute libs `lib-openssl`, `lib-openmp`, `lib-cuda`, `lib-cudnn`,
`lib-sysroot-android`, `lib-openmp-android`, `lib-opencl` (added 2026-11-15: the Khronos
OpenCL headers and the library to link for the `opencl` target - Windows `OpenCL.lib` made
from the Khronos ICD loader's export list, Linux the system's ICD loader, macOS the SDK's
OpenCL framework; set it up with `if: '"opencl" in {{global.target.compute|$[]}}'`).
`lib-sodium` (libsodium's pinned release with the static and the shared library in one cache entry, the
same way on Linux, macOS and Windows) and `lib-sodium-android` (the same release built with the NDK for
the device's ABI) follow the same pattern: one for `{{global.target.compute|$[]}} == ["cpu"]`, the other
for `"android-cpu" in {{global.target.compute|$[]}}`.

## 8. Program taxonomy (all ~31)

- **Template:** `template-c-cpu`.
- **Android application template:** `template-android-gradle-app` builds a Gradle
  APK and installs/launches its activity with ADB. See deep dive E below.
- **`test-nmm-*` micro-benchmarks** (naive matmul, one per language/target):
  `c/cpp/go/java/mojo/python/rust/swift`-cpu, `objc-metal`, `nvcc-cuda`, `torch-cpp` —
  the canonical demonstration of the compute×language matrix over one template.
- **`lib-*`:** `lib-xopenme`, `lib-polybench`, `lib-milepost`.
- **Classic benchmarks:** `polybench-cpu-gemm`, `polybench-gemm-cpu-cuda`,
  `cbench-automotive-susan`, `milepost-codelet-…-susan-codelet-10-1`.
  Several of these vendor third-party sources under terms that are **not**
  Apache-2.0 — see [`THIRD-PARTY.md`](../../THIRD-PARTY.md) before reusing them.
- **`build-*`** (real source builds via compile-cmd override): `build-pytorch`,
  `build-pytorchvision`, `build-torch-cpp`, `build-llama-cpp`, `build-vllm`.
- **Inference / run apps:** `llama-cpp`, `image-classification-pytorch`,
  `image-classification-onnx`, `model-cnn-ylecun-mnist-pytorch`, `test-pytorch-with-audio`,
  `test-pytorch-with-vision`, `test-vllm`, `test-ollama`. How to run the LLM stacks
  (llama.cpp, vLLM, Ollama, PyTorch) per OS and target: [llm-stacks.md](llm-stacks.md).

## 9. End-to-end flow (`cx program run test-nmm-c-cpu cpu`)

```
program.run  →  task compile-and-run-program (--name=test-nmm-c-cpu --compute=cpu)
  uses_before_init: select-program
      → pick test-nmm-c-cpu (constraints.supported_compute ⊇ [cpu])
      → resolve inherits(template-c-cpu) + apply updates/updates_cmd
      → local['selected-program'] = merged desc
  api.run() drives the merged desc:
   ALL:     customize → target(cpu)  [global.target.compute=["cpu"], CMETA_TARGET_CPU=1] → customize1
   COMPILE: target-sdk → compiler(lang=c,compute=cpu)  [global.compiler-c = gcc/clang + features.flags]
            → customize2 → setup(lib-openssl, lib-xopenme, lib-openmp…)  [global.lib-*]
            → setup-compile  [flags + lib-* includes/libs → local.compile_cmds]
            → cmd(compile-program)   [writes tmp-cmeta-compile-program.bat, runs it]
   RUN:     customize_run → setup-run  [local.run_time_cmds, dyn-lib env]
            → cmd(run-program) → finish-run  [collect tmp-cmeta-program-stats.json]
```

---

# Deep dives

## A. Repro-context recompile caching (`compile-and-run-program/api_v1.py`)

The driver persists three JSON snapshots in `target_path` and reuses them to skip work:
`_repro_ctx_all.json`, `_repro_ctx_compile.json`, `_repro_ctx_run.json` — each is
`{'ctx': <ctx>, 'result': <r>}` (written `safe_dump`) as a file keeps them
([task-engine.md](task-engine.md#what-a-file-keeps-of-an-environment-since-2026-12-15)): the copies of
the whole environment keep their names and no value, and no variable that carries a secret is
kept - the file names them in its record `_env_left_out`. The compile context is the one that is
read back (merged into the context of the next run that reuses the build), so its `os_env` keeps
the values that carry no secret, as that reuse always had them; a variable that was left out comes
from the environment of the reusing process.

**target_path** is where compile+run happen and where these files live. The program artifact
stays clean: by default every build goes to the program's cache entry. Resolution:
- `--target_path=<folder>` ⇒ that folder, as given.
- else `config task` → `compile_and_run_program.skip_cache: True` (the layout before 2026-06, kept
  for old setups) ⇒ `target_path = <program_dir>/<target_tmp>`.
- else ⇒ the **build entry of the request**: a `cache` entry of the task (tags `[task,
  c36be4b9314a45e0, compile-and-run-program, 05437a1aae224270]`) found by its params, like every
  other task entry — the program and the request: the explicit `--use` choices (tool names, versions,
  variants), `--compile.*`, `--with.*`, and the compute targets the run resolved
  (`category/task/api/build_identity.py`). Two requests that differ build in two entries, so
  `--use.nvcc.version=12.9` and `--use.nvcc.version=13.3` coexist and compare; the same request
  comes back to its entry, where the build stamp guards the folder against a changed resolution
  and, since 0.43.3, records the digests of the program's sources: an edited source (or header, CMake
  list, manifest under `src/`) recompiles by itself, with an `INFO` line naming the files.
  The plain request (no explicit choice, cpu) keeps the name `task--program--<name>` every program had
  before and adopts such an entry when it exists without params; the others are
  `task--program--<name>--<uid>`. The folder name says nothing: the entry's `_cmeta` does —
  `params.request`, `params.request_digest` (the key the lookup matches) and, after a run,
  `params.resolved` (name, version and path of every tool). `target_path = <entry>/<target_tmp>`.
  Another `--target_tmp` (or `--target_path`) gives another build in the same entry; `--path` is an
  engine control parameter and does not.
- The folder `tmp` is `--target_tmp=<name>` when given, else the config default
  (`cx config set task --meta.compile_and_run_program.target_tmp=<name>`). `auto` makes it
  `tmp-<targets>` (`tmp-cuda`, `tmp-cpu-cuda`): one build per set of targets, side by side.

`work_path` (the run's cwd) defaults to `target_path`; `--work_path=<folder>` runs there, `--here` in
the current directory. A program's `local_vars: work_path: '{pwd}'` (llama-cpp) maps to
`<cur_dir>/<target_tmp>`, so a run started inside the program's own folder writes its outputs into
`program/<name>/<target_tmp>` — the one way a run still writes into an artifact.

**Cleaning:** `cx program clean <name> [--target_tmp=<name>] [--entry=<alias|uid|digest>]` removes the
build folders of the program's entries (`--all`: every program); `cx program run <name> --clean` wipes
one build folder before rebuilding; `cx cache delete <entry>` removes a whole entry, with any venv
inside it; `cx program provenance <name> --all` lists the entries with their requests and records.
Folders that runs before 2026-06 left inside program artifacts are listed by `clean` and left alone.

**The summary of a run** (added 2026-11-16). After every run, `compile-and-run-program` prints a block
of sections set apart by a rule of `=`: the standard output of the run when the run kept it (the cmd task's
capture, or the file a program family redirected it to), the standard error when there is one, the summary,
and the stats the program collected - its result files as `finish-run` read them (xOpenME's
`tmp-ck-timer.json`: `execution_time`, `execution_time_kernel_0` ...), key by key. An output longer than
60 lines is cut, with the file that holds the whole named. The summary itself: the program and its
command, the targets, OK / FAILED / TIMED OUT with the exit code, the run time and the kernel time, the
host and its CPU (a CUDA run: the GPU, its driver and CUDA; an OpenCL run: the devices), the tools with
their versions (the compilers first, then the libraries), the input (the dataset and sub-dataset, its file
and size), the command line, the outputs with their sizes and the folder they are in, the build folder
(built now or reused) and its scripts, the checks (the provenance record; what a program family adds), and
on a failure the error. The same is in the result as `summary` (`--json_file`: `stdout`, `stderr`, `stats`
included); `--summary=no` keeps the console quiet. A program's hooks add to it with
`customize_summary(ctx, summary)` - `template-ck-program` adds the CPU comparison of PolyBench/GPU, the
OpenCL device of the run, PolyBench's size, and the output CK redirected into `tmp-output1.tmp` and
`tmp-output2.tmp`.

**Reference outputs** (added 2026-11-16): `cx program run <name> <compute> --check_output` compares the run's
output files with the reference case of the same command, dataset, sub-dataset, file and parameters, kept in a
`program.output` artifact named after the program in any plugged repository, or records one when there is none
(`--output_repo=<repo>`, `local` by default; `=validate`, `=record` with `--overwrite_output`, `=no`). The cases
are UID folders with `case.json` (the key as data, the facts of the recording, every file with its digests) and
the small files themselves; a file is the same by digest, or but for the line ends or NaN's spelling, or within
the program's `tolerance` for the numbers of a text file; a difference fails the run. The rules: `output_check:`
of the program's `_desc.yaml` (`files`, `key_params`, `key_values`, `invariant_of_repeat`, `tolerance`, `skip`,
`artifact`) and the `customize_output_check` hook - `template-ck-program` keys the cases by the defines the
program was built with (`compile.d.<NAME>`: PolyBench's sizes and `DATA_TYPE`, with `--compile.size`, `n`,
`precision` and `dump` applied) and by the kernel's `repeat`; the facts of a recording keep the request's
parameters, the calibration and the times. See `category/program.output/README.md`.

**The kernel's repeat and its calibration.** A program that repeats its kernel (CK's `CT_REPEAT_MAIN` from
`--repeat`, or what its `local_vars.repeat_param` names) takes `--calibrate[=<seconds>]`: the run is made again
with a higher repeat until it lasts about the target (4 s, as CK's calibration_time; at most `--calibrate_max`
rounds, 10 as CK's calibration_max; a given `--repeat` is the start) - CK's rule: under half a second the repeat
grows tenfold, within 0.8 and 1.4 of the target it is done, else it is scaled by target / time; the time is
`execution_time` of a result file (xOpenME's timer) when it is not zero, else the run's wall time. The summary
prints the rounds and the repeat it settled on (`calibration:`), the result and the case recorded carry
`calibration`, and a calibration that does not settle fails the run, as it did for CK. `params:` of the summary
names the parameters of the request (`--repeat`, `--compile.size` ...).

**The Python of a program.** A program's `setup` step for `python` (see `tool/python/README.md`)
gets, in this order: cx's own interpreter when it is a venv with pip (extended by design), else a
shared venv per Python version in the cache (`task--setup--python--<uid>/.venv`, made by uv), or,
when the step asks for it with `with: venv_path: '{{local.target_path}}/venv-{{global.target.cmeta_targets_tag}}'`,
a private venv inside the program's own build folder (`task--program--<name>/<target_tmp>/venv-<targets>/.venv`;
test-vllm, build-vllm, build-pytorch, test-onnxruntime, image-classification-onnx, test-openvino) that no
other run picks up. No venv is ever created inside a program artifact. `--clean` wipes a venv that
lives in the build folder (build-executorch-android keeps its venv in a sibling folder for that reason).
A venv is recorded under the name the request gave its folder, with no link resolved: one venv is one
python entry and one entry per package also when the home or the folder is reached through a link (a home
moved to another disk); the same folder named by another path is another name (see
[task-engine.md](task-engine.md)). The pip steps for torch and the packages built against it keep the
CUDA or ROCm line of a torch that is already in the venv when the request names none
(`--use.pip-torch.with.ver=<version>` names one).

**Compile reuse decision** (`recompile` starts False unless `--recompile`):
1. Read `_repro_ctx_compile.json`. Missing ⇒ `recompile=True`. Present but
   `result.return != 0` ⇒ `recompile=True`.
2. Otherwise compare the cached compile context against the current run and force
   `recompile=True` if **any** differs:
   - the selected targets differ from the cached `target.compute` (in either direction:
     `cuda` → `cpu,cuda` and `cpu,cuda` → `cuda`). They are read after the `all`
     pipeline, where the target task resolves them; read before (until 0.40.1), the list was
     empty and a change of targets reused the other target's build and run flags;
   - `android-cpu` in compute **and** the cached `target--android-cpu.serial` differs
     from the current device serial;
   - the cached `host.os.uname` differs from the current one (Docker / WSL on a shared
     disk);
   - the cached `target_path_exe` no longer exists on disk.
3. If **no** recompile: `deep_merge` the cached `global` / `local` / `aggregated` and the
   cached `origin.params.compile` back into the live `ctx` (so later steps see the same
   toolchain/flags), **re-attach the non-serializable `selected-program.api_code`** from
   this run (it can't be JSON-round-tripped), and mark `_compiled=True` → the `compile`
   `uses` pipeline is skipped entirely.
4. If recompile: delete `_repro_ctx_compile.json`, run the `compile.uses` pipeline, then
   write a fresh snapshot. `_impact` records `self_time_compile[_with_cmeta]`.

The `run` step is analogous but simpler (writes `_repro_ctx_run.json` each run;
compilation invalidation removes the stale run snapshot first). The `all` step writes
`_repro_ctx_all.json`. Net effect: re-running a program re-uses the compiled binary and
its resolved context unless the target/host/serial/binary changed — while still
re-running the program each invocation.

## B. Android-CPU remote execution

Two tasks cooperate:

**`target--android-cpu`** (`store_global`, key `target--android-cpu`, `cache: True`,
`uses_before_init: setup adb`):
- `init` runs `adb devices`, filters by optional `--serial` (`arg2`), and — if several —
  prompts (or quietly picks 0). Stores the chosen serial/state in `local` and cache-keys
  the entry on `serial` (`cache_extra_params.serial`).
- `run` collects a rich device fingerprint over `adb -s <serial> shell` (`getprop`
  `ro.product.*`/`ro.soc.*`/`ro.board.*`, `uname -m`, `/proc/cpuinfo`,
  `/sys/devices/system/cpu/{online,possible}`), normalizes arch (arm64/arm/x86_64/x86),
  derives CPU feature flags (neon/asimd/sve/aes/… or sse/avx/…), core counts and
  perf-levels, and returns it as `features` (stored in `global['target--android-cpu']`).

**`setup-run`** builds the remote command sequence when `android-cpu` is in compute:
`adb -s <serial>` is the prefix for everything. Preparation `cmds` (run first, via a
`cmd` sub-call): wipe+`mkdir /data/local/tmp/lib`, `push` the exe to
`/data/local/tmp/<exe>`, `chmod 755`, `push` each `input_file` and each dynamic lib
(from `setup-compile.found_dynamic_libs`) into the tmp lib dir. The run command becomes
`adb -s <serial> shell "cd /data/local/tmp && export LD_LIBRARY_PATH=... && <exe> <args>"`
(with `simpleperf record -g --` inserted when `profile`). Output files are `pull`ed back
to the host (`adb ... pull`), and profile reports are generated (`simpleperf report`).
The compiler for the exe itself comes from the android-ndk clang tool + `lib-sysroot-android`
/ `lib-openmp-android` libs (appended by programs' `updates` under an `android-cpu` `if:`).

## B2. iOS remote execution

iOS runs no plain executable, so the chain differs from Android's at every step after the compile:

**`target--ios-cpu`** (`store_global`, key `target--ios-cpu`, `cache: True` per device and bundle id,
`uses_before_init: setup apple.xcode`): `init` lists the paired devices (`xcrun devicectl list devices
--json-output`) and selects one (`--device`: a name, UDID, serial or model; a question when several
remain). `run` records the device as devicectl describes it and what signing needs: the identity
(`security find-identity -p codesigning`, the first "Apple Development"), its team (the certificate's
OU), a development profile of that team for the bundle id (`org.ctuning.cmeta.runner`) that provisions
the device - found among Xcode's, or made by building a minimal runner project with `xcodebuild
-allowProvisioningUpdates -allowProvisioningDeviceRegistration` (Xcode's own route: it registers the
device in the team) - and the profile's entitlements (`entitlements.plist` in the cache entry). Every
program runs under that one bundle id: a free personal team allows ten app ids a week. A cached target
whose profile expired (seven days for a free team) or disappeared is made again (`filter_cache_artifacts`).
`target--ios-gpu` and `target--ios-npu` depend on it and ask the device with a probe app (`ios.probe`:
an Objective-C source built for the device, signed, installed, launched, one JSON line back).

**The compile**: `tool/apple.xcode.clang` / `-cpp` (the `apple-xcode` family) add `-isysroot <iOS SDK>
-arch arm64 -miphoneos-version-min=<min_os> -Dmain=cmeta_program_main` to every command and link the
target's launcher (`task/target--ios-cpu/src/cmeta_ios_main.c`) into every executable (`exe_extra_sources`,
never into a library): its `main` enters the app's Documents folder, removes last run's output files
(`CMETA_IOS_CLEAN`), calls the program's main and writes the exit code into `tmp-cmeta-ios-exit.txt`.
iOS has no static executables (`static_build: ''`): a "static" build links `.a` archives into a dynamically
linked executable. Apple's clang has no OpenMP runtime for iOS: its `openmp` flag is declared empty and
`setup-compile` builds such a program without OpenMP (an INFO line, `_OPENMP` undefined); a compiler that
declares no `openmp` flag at all is still an error.

**`setup-run`** (`category/task/api/ios.py`) makes `<program>.app` around the executable (Info.plist, the
embedded profile), signs it (`codesign --entitlements`; through the user's GUI session with `launchctl
asuser` and passwordless sudo when the session's login keychain is locked - an ssh session) and installs it
(`devicectl device install app`); the run is `devicectl device process launch --console
--terminate-existing --environment-variables <JSON> <bundle id> <arguments> < /dev/null` (stdin closed: with
the console attached devicectl forwards it to the app); the output files and the exit file come back with
`devicectl device copy from --domain-type appDataContainer`, and `grep -qx 0 tmp-cmeta-ios-exit.txt` fails
the run as the program did. The build stamp records the device's UDID; `compile-and-run-program` rebuilds
when it changes.

## C. `updates_cmd` — multi-command-line programs

A program can expose several *named command lines* via `updates_cmd:`; each is a patch
block (same match/update/append grammar as `updates`) applied **on top of** `updates`.
`cbench-automotive-susan` defines three (`corners` `-c`, `edges` `-e`, `smoothing` `-s`),
each overriding `setup-run`'s `cmd_main` and adding `tmp-output.pgm` to `output_files`
(`+output_files`):

```yaml
updates_cmd:
  corners:
    run: {uses: [{match: {task: setup-run,148f6c1fdb4247df},
                  update: {cmd_main: '{qinput_files.data} tmp-output.pgm -c'}}]}
    local_vars: {+output_files: ['tmp-output.pgm']}
  edges:    { ... -e ... }
  smoothing:{ ... -s ... }
```

Selection (in `select-program`): the command line comes from `arg4`/`--cmd`. If omitted
and multiple exist, it prompts (`updates_cmd_keys` sets/overrides the ordering; otherwise
sorted keys, default index 0). The chosen block is applied via the program category's
`update_desc`. So `cx program run cbench-automotive-susan cpu edges` runs the `-e` variant.
(`model-cnn-ylecun-mnist-pytorch` also uses `updates_cmd`, e.g. train vs infer.)

## D. `build-*` programs vs the compile template

`build-*` programs (`build-pytorch`, `build-pytorchvision`, `build-torch-cpp`,
`build-llama-cpp`, `build-vllm`) reuse the **same** template skeleton (target → compiler →
cache → repro), but their `updates.compile.uses` **append** a full real-build chain after
`customize2` and **replace the compile `cmd`** with an actual build:

- Set up the build toolchain by tag/name: extra `compiler lang: c`, `cmake`, `ninja`,
  host `msvc` (Windows), `python`, plus build-time `pip` packages, and compute libs
  (`lib-cuda`/`lib-cudnn`/`lib-openmp`) under `if:` compute gates.
- **Clone source into its own cache entry** via `clone-git-to-cache,86919b3cfdd443d2`
  (keyed by `url`/`checkout`; result at `global.clone-git-to-cache-<name>.path_to_git_repo`)
  — the source cache is **separate** from the program's `task--program--<name>` build
  cache. Submodules are initialised with a `cmd` sub-task, or by `clone-git` working in that
  clone (`repo:`), which can fetch them shallow and some without their own (section D2).
- A program-specific `internal_func` (`customize_pytorch` / `customize_llama_cpp` /
  `customize_vllm`) computes build env / cmake vars / check-file paths. The CUDA
  architecture list comes from the detected GPUs, and `MAX_JOBS` from the RAM free now
  (`category/program/api/common_build.py`: 4 GiB per CUDA job, 3 GiB per C++ job, 2 GiB
  kept for the system), since the Python build systems otherwise start one job per CPU and
  run out of memory.
- The build itself is a `cmd` with `storage_key: compile-program` (so the repro-cache in
  deep dive #A still governs it) running e.g.
  `python -m pip install --no-build-isolation -v .` (pytorch, vllm) or
  `cmake … -G Ninja … && cmake --build .` (llama.cpp) in the cloned source / target dir.
- `run` swaps `setup-run`'s cmd to run the built artifact — `python program.py` for the
  Python builds, `llama-completion -m {model} -f {input}` for llama.cpp (`llama-cli` in
  trees without `tools/completion`) — pulling models/datasets via the
  `model,86f0effd07ad454d` and `dataset,30e20c7489f14f84` category tasks.

So the difference from a `test-nmm-*` program is **only in the compile step's content**
(a real multi-tool build vs a single compiler invocation) and the **extra source-clone
cache**; the driver, compute abstraction, repro-caching and run/finish machinery are
identical.

---

## D2. The optional parts of a build: `components` and `variations`

A large build has parts that only some targets, systems or uses need: kernels for one GPU
vendor, a profiler, a transport for distributed runs, the tests. A `build-*` program can declare
them in its `_desc.yaml`, and a request then says which build it wants instead of knowing the
build system's variables:

```
cx program run build-pytorch --compute=cpu --compile.variation=lean
cx program run build-pytorch --compute=cuda --compile.variation=minimal --compile.components.kineto
cx program run build-pytorch --compile.components.distributed            # one part on;  <part>-  off
```

```yaml
components:                               # in the order they are shown
  kineto:
    desc: the library behind torch.profiler
    flags: {USE_KINETO: ['ON', 'OFF']}    # <build variable>: [when on, when off]
    submodules: [third_party/kineto]      # the git submodules of the source this part alone reads
    os: [linux, darwin, windows]          # where it can be built; none: everywhere
    targets: [cuda]                       # the compute targets it is for; none: all
    requires: [another-part]              # parts it needs on
    default: {windows: 'off', '*': auto}  # on | off | auto, or by system; none: auto

variations:                               # named sets
  minimal:
    desc: the smallest build for a target
    components: {kineto: 'off'}
```

`auto` leaves a part to the build's own choice: no variable is set and its submodules are
fetched whole.

**The rule** is one function of the program category,
`common_build.resolve_components(components, variations, variation, asked, facts, given_flags)`.
For each part, the first of these that speaks decides:

1. the part cannot be built here (the system, the targets) - off;
2. the request asked the part (`--compile.components.<part>`, `<part>-`);
3. the request set one of the part's build variables itself (`--compile.d.<VAR>=...`) - that is
   its word for the part, and the variable stays as given;
4. the variation;
5. the part's default.

Then a part whose required part is off is off. What cannot be honoured is an error, never a
silent change: an unknown part or variation, a part asked on where it cannot be built or without
the part it needs, a part asked one way and its build variable set the other way.

It returns the state of every part with the reason, the build variables that follow (only for
parts that are on or off, and never one the request set), the submodules of the parts that are
off (`not_recursive`), those of them this version of the source does not have (`not_in_source`,
when the program passes the source's own list: `common_build.source_submodules(<clone>)`), and
the table for the console.

**What the program does with it** (`build-pytorch`: `plan_components`, an `internal_func` between
the clone and the submodules): it keeps the build variables for its build step, and hands the
clone step a plan -

```yaml
- task: clone-git,af9422df6ea241ec
  repo: '{{global.clone-git-to-cache-src-<name>.path_to_git_repo}}'      # the clone made above: nothing is cloned again
  update_submodules: True
  submodules_depth: '{{local.<name>_submodules_depth|$None}}'            # shallow: the pinned commit, no history
  submodules_not_recursive: '{{local.<name>_submodules_not_recursive|$[]}}'
```

`submodules_not_recursive` fetches those submodules without their own: their folders are there
(a superproject's checks often want them), what is under them is not. A path that is no
submodule of the clone is an error of `clone-git`.

A build may still name single files inside such a submodule's own submodules - the licence texts
a Python package lists in its metadata (`project.license-files` of `pyproject.toml`, PEP 639: a
back-end stops when a listed file is missing). `common_build.declared_license_files(<clone>)`
reads that list, and the clone step takes it as `submodules_files`: the nested submodule that
holds each file is fetched, and the ones on the way to it; nothing else under the named
submodule. A Python that cannot read the list (before 3.11) leaves nothing out.

### A build's own limits on its host compiler

A newer compiler can break one build while it is right for everything else. Such a build declares
the compilers it does not configure with, by system and tool, and leaves the tool's default
alone:

```yaml
compiler_limits:
  windows:
    msvc:
      - exclude: '>=19.51,<19.52'      # a version range, as a request writes it
        reason: what happens with it
        since: '2026-11-24'
```

The program applies them in its `customize` hook - the first step of the template's pipeline,
before the compiler is set up: `common_build.msvc_installed()` lists the machine's compilers
(the newest first), `common_build.compiler_outside_limits(installed, limits, matches)` gives the
newest one no limit excludes, and the hook makes it the compiler of this run (a pin of the run,
as `--use.msvc.version=<it>` would be). The machine's newest compiler stays the default of every
other request; a compiler the request names is taken as asked; a machine without a compiler
outside the limits stops with the reason. First program: `build-pytorch`.

### The toolkit release a target needs

A target may need its vendor's toolkit in the release that goes with the version of the program
that is built: Intel names one release of oneAPI per PyTorch release, and a PyTorch built for
Intel GPUs with another one may stop in the middle of the compilation. The program declares the
pairs, by target and tool:

```yaml
toolkits:
  xpu:
    oneapi:
      - program_version: '>=2.15,<2.16'   # the versions of the program the line is for
        version: '2026.1'                 # the release its vendor names for them
        works_with: '>=2026.0'            # optional: what the build is seen to work with
        reason: what happens outside it
        source: the vendor's page
```

The program applies them once the targets are known and before the compiler is set up (its
`customize1` hook): `common_build.toolkit_request(rules, built, asked, matches)` gives the release
to ask the tool for, and the hook makes it the request of this run (a pin of the run, as
`--use.<tool>.version=<it>` would be) and says so. The tool finds that release on the machine or
installs it; a release that comes under a vendor's licence is installed only with the user's
word (`--use.oneapi.with.accept_eula=yes`). A release the request names is taken as asked, with
a warning when it is outside what the build works with; a version of the program no line names
asks nothing, and the build goes on with what the machine has. First program: `build-pytorch`.

**Rules for an author**

- Without a variation and without a part asked, the program must build exactly what it built
  before the parts were declared.
- Declare a part with the evidence: the option of the build system and the place that reads the
  part's submodule (a comment beside it).
- Name a submodule under a part only when that part alone reads it; a submodule two parts read is
  fetched whole unless both are off.
- `--compile.*` is part of a build's identity: each variation is a build entry of its own.
- A tool that builds through the program passes `--with.variation` and `--with.components` on as
  `compile` (tool/pytorch), and names both in its cache identity.

---

## The through-line

`_desc.yaml` **data + template inheritance** describe *what*; the **`task` engine**
(select-program, target, compiler, setup-compile, setup-run, cmd, finish-run) executes
*how*; the **`compute` list in `global.target`** is the switch that selects tools,
libraries, compilers and profilers; and **`tool` artifacts** supply both the toolchains
(via `compiler`'s `lang-*` tags + `features.flags`) and the libraries/runtimes/datasets
(via `setup name:` and the `dataset`/`model` categories).

## E. Android Gradle applications (`android-app`)

An application program inherits
`template-android-gradle-app,7c64f1611d5c4353`, declares the source project's cRef,
application module, package and activity in `local_vars`, and subclasses
`InitAndroidGradleProgram` from `category/program/api/common_android_gradle.py`.
The [template README](../../program/template-android-gradle-app/README.md)
contains the complete scaffold.

The additive `android-app` target describes the Android application runtime
without requiring a connected device during compilation. The normal program
driver runs the template's `all`/`compile`/`run` pipelines: prepare source inputs,
build with `task::android-gradle-app`, then install/launch through the same task.
It retains the usual build entries, source tracking, compile reuse, clean and
provenance commands. The native `android-cpu` executable workflow remains available.

```bash
cx program compile my-android-app -q
cx program run my-android-app -q
cx program run my-android-app --cmd=deploy --serial=DEVICE -q
cx program run my-android-app --cmd=launch --serial=DEVICE -q
cx program provenance my-android-app
cx program clean my-android-app
```

Default run builds when needed, installs and launches. `deploy` installs without
launching; `launch` skips compilation and opens an already installed activity.
Compile choices use `--compile.*`, such as `--compile.variant=release` or
`--compile.project_dir=<snapshot>`, so different builds have separate cache
identities. Android XML/icons/Gradle files are declared as source inputs and
participate in automatic rebuilds. All generated files live in the program cache;
the source remains in its project artifact. The current binary provenance
inspector covers ELF/PE/Mach-O, so it records an APK as outside that inspection.
