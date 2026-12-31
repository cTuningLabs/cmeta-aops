<!--
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs. Licensed under Apache-2.0 (see LICENSE).
-->

# The `tool` category — portable detect / install / build / run

A **tool** artifact (`tool/<name>/`, category `tool,c393ba5c6fa14f66`) describes how to
**detect**, **install**, **build** and **run** one external CLI (git, cmake, ninja, go,
python, cuda, nvcc, node-js, claude, codex, openclaw, …) portably across OSes. It is a
*thin delegator*: `cx tool setup X` and `cx tool run X -- <args>` both re-dispatch into
the central task **`setup,a2f9b61079ce4333`** (`task/setup/`), which orchestrates
**detect → install → build**; `tool run` additionally runs the resolved binary via task
`cmd,c9ba0a88df394d7f`, folding dynamic-lib dirs into
`env['+PATH' | '+LD_LIBRARY_PATH' | '+DYLD_LIBRARY_PATH']`. On the command line the `+` stays
in front of the variable: `cx tool run X --env.+PATH=<dir> -- <args>` adds `<dir>` after the
tool's own folders, and `--env.+PATH+=<d1> --env.+PATH+=<d2>` adds several, each whole
(cMeta 0.45.3+). `--env.PATH+=<dir>` is a list, not an addition: `PATH` would be `<dir>` alone.

Authoring = one or two files (see the **`add-tool`** skill for the full guide):

| File | Role | Required |
|------|------|----------|
| `_desc.yaml` | detection + version + declarative install (per-OS) | yes |
| `api_v1.py` | optional `CTool` hooks — custom install (download a release binary), cmd tweaks | only if declarative install can't express it |

## `setup` result stored in `global.<name>`

After `setup name:X`, `ctx['tasks']['global'][X]` holds (among others):
`path` (binary), `qpath` (quoted path), `path_bin` / `qpath_bin` (its dir, quoted),
`version`, `features` (from the tool's `features:` block), and — for cached tools —
`path_cmeta_cache`/`qpath_cmeta_cache`. Downstream `_desc.yaml` templates reference
`{{global.X.qpath}}` etc. `setup` forces `store_global`, `storage_key: "{{$params.name}}"`,
`cache: True`, `cache_params: [name, @version, tool_path]` — so a tool is set up once per
run and reused across runs from the category cache.

### Builds told apart by `--with` words: `with_defaults`

A tool whose builds differ by `--with` words (`cache_params_with: True`: a library built with OpenMP or pthreads, from
one source or another) keeps one cache entry per set of words. The cache takes an entry whose words *include* the
request's, so a request that leaves a word out would take an entry made with any value of it: a plain `lib-blis` took
AMD's AOCL build. Declare the words that make another build, each with the value a request without it gets:

```yaml
cache_params_with: True
with_defaults:
  source: flame          # --with.source: flame | aocl
  threads: pthreads
  tuners: False          # a yes/no word: no, false, off, 0 and an absent word are the same
```

For these words `task/setup` counts a word left out as its default, on both sides: a plain request takes only an
entry made without `source` or with `source: flame`, and `--with.source=flame` is the same request as none (the
query leaves out a word asked with its default value). Words the tool does not declare keep the cache's own match;
leave out a word every build shares, such as `accept_eula` (an entry made after the licence was accepted serves a
plain request) or `sha256`. A tool's own `filter_tool_cache_artifacts` (api_v1.py) still runs after this, on the
entries left.

## `_desc.yaml` — detection (always)

```yaml
names:
  - git{{global.host.vars.file_ext_exe}}   # .exe on Windows, "" elsewhere
match_version:
  - regex: '...'                            # applied to cmd_get_version output; `group` picks the capture
    group: 1
cmd_get_version: '{{tool_path}} --version'  # {{tool_path}} = the found binary
cmd_get_version_exit_codes: [0, 1]          # optional: exit codes that still carry the version (default [0])
extra_paths:                                # extra dirs to search beyond PATH (per OS, glob ** allowed)
  windows: [ "{{global.host.os_env.APPDATA}}\\npm" ]
default_version: '4.3.0'                    # the version installed when none is asked for (a quoted string)
```

`default_version` is the one place that says which version cMeta installs by default: the shared installers
(`common_release.py`, `common_pyvenv.py`, `common_static_lib.py`) and a custom `install()` hook
(`self.cdesc['default_version']`) read it from the description, never from a copy in the code, so that
`cx tool show <tool>` answers the question and a bump is one edit.

A tool is version-agnostic: it takes whatever version a system has, and the code that needs a feature asks for a
version (`--version=">=X"`) or adapts. A program whose version command exits non-zero although it printed its version
declares the codes in `cmd_get_version_exit_codes` (Apple's GNU Screen 4.00.03 answers `-v` with 1); otherwise a
non-zero exit drops that copy.

`setup/detect.py` searches each `names` filename on `aggregated.env.PATH` + `os_env.PATH`
+ `extra_paths`, runs `cmd_get_version` on each hit, and regex-matches the version
(`re.IGNORECASE | re.MULTILINE`, first `match_version` entry that matches wins). It filters
by requested `--version`, sorts (`@detected_version-`), and returns `path`/`version`/
`path_bin`/`features`. **npm-shim tools** need every candidate name (e.g.
`[openclaw{{file_ext_exe}}, openclaw.cmd]`) because on Windows the binary is `X.cmd`, not
`X.exe`.

Two `api_v1.py` hooks replace the search when a name on a path cannot find the tool:

- `find_paths(ctx, params)` returns `{'found_paths': [...]}`, and the version check above
  runs on them. `tool/microsoft.visual-studio` asks `vswhere` for every installation;
  `tool/clang-cpp` looks next to the detected `clang`. A forced path (`--tool_path`, or the
  path an `install()` reported) skips the hook and is checked as given.
- `detect(ctx, params)` returns `{'parsed_paths_with_versions': [...]}`, i.e. paths with
  their versions and features, for tools that no `--version` output describes.
  `tool/vulkan` asks the Vulkan loader for its devices, and `tool/vulkan-sdk` checks SDK
  folders for headers and `glslc`. `params` includes `tool_path`/`paths` when they are given.

## `_desc.yaml` — version listing (`cx tool setup X --versions`)

The setup `--versions` path runs `cmd_get_versions`, first setting up any
`cmd_get_versions_uses`, then extracting versions with `cmd_get_versions_regex`
(per-line `re.search`, **first match per line only**, sorted `@version-`).

Two idioms in this repo:

```yaml
# GitHub tags (claude, codex, llvm, gcc, node-js, ...)
cmd_get_versions: '{{global.git.qpath}} ls-remote --tags https://github.com/anthropics/claude-code'
cmd_get_versions_uses:
  - task: setup,a2f9b61079ce4333
    name: git,959d8c0fbc004bd0
cmd_get_versions_regex: 'refs/tags/v([\d.]+)(?:\^\{\})?$'
```

```yaml
# npm registry (openclaw) — GitHub tags weren't semver; --json prints one per line
cmd_get_versions: 'npm view openclaw versions --json'
cmd_get_versions_uses:
  - task: setup,a2f9b61079ce4333
    name: node-js,238f15e1d6184359
    with:
      add_tool_path_to_env: True   # put node/npm on PATH for the command
cmd_get_versions_regex: '"([0-9][^"]*)"'
```

Anchor GitHub-tag regexes tightly to exclude junk tag schemes — e.g. codex has
`rust-vv…`, `rusty-v8-…`, `winget-test-…` noise, so it anchors on `rust-v` + a digit:
`'refs/tags/rust-v(\d[\w.\-]*?)(?:\^\{\})?$'`.

## Checking for and installing upgrades (`--status`, `--upgrade`)

Two flags of `setup` work for every tool, with no new keys in its `_desc.yaml`
(`task/setup/upgrade.py`):

```bash
cx tool setup opencode --status              # installed vs newest; installs nothing, writes nothing
cx tool status opencode                      # the same, in short (since 2026-11-24)
cx tool setup opencode --upgrade             # upgrade through the tool's channel; install the newest if absent
cx tool upgrade opencode                     # the same, in short (since 2026-10-30)
cx tool install opencode                     # cx tool setup opencode --install: cMeta installs it, without looking for a copy first
cx tool setup jq --upgrade --version=1.8.2   # to a specific version, where the channel allows it
cx tool run opencode --upgrade -- --help     # upgrade, then run
```

`--status` prints every copy it finds — the cMeta cache entries `setup` replays first,
then the PATH — the **channel** the tool is installed through on this OS, the newest
version **that channel** offers, the newest **upstream** version, the command `--upgrade`
would run, and a verdict. Python callers get the same as `result['status']`
(`installed`, `path`, `version`, `detected`, `channel`, `latest_version`,
`upstream_version`, `verdict` ∈ `up-to-date | outdated | newer | not-installed | unknown`,
`upgrade_cmd`, `notes`).

The channel is derived from the tool's install command (or `install()` hook) for this
OS. It decides what "latest" means and what `--upgrade` runs:

| Channel (from `install_cmd` / `api_v1.py`) | newest version for `--status` | `--upgrade` runs |
|---|---|---|
| winget — `{{global.winget.qpath}} install --id=X …` | `winget show --id X --versions` | the install command with `install` → `upgrade` and `--no-upgrade` dropped |
| Homebrew — `brew install X` (casks too) | `brew info --json=v2` → `versions.stable` | `brew upgrade X` |
| system package manager — `{{global.host.os_extra.install_cmd_sudo}}` | the candidate: `apt-cache policy`, `dnf info`, `apk policy`, `pacman -Si`, `zypper info` | `{{global.host.os_extra.upgrade_cmd_sudo}}`: `apt-get install --only-upgrade`, `dnf upgrade`, `apk add --upgrade`, … |
| install script — `curl … \| bash`, `irm … \| iex`, `install.cmd` | upstream | the script again (they install the newest release) |
| npm — `npm install -g X` | upstream | `npm install -g X@latest` |
| pip | `pip index versions` | pip's own update logic (as `--update` does) |
| release download — `install()` in `api_v1.py`, pinned by default | upstream | the normal install with `--version=<newest upstream>`, into the same cache entry |
| any other command | upstream | the command again (`rustup toolchain install` → `rustup update`, `snap install` → `snap refresh`) |

**Upstream** is the release GitHub marks as *latest*, read from the redirect of
`/releases/latest` of the repository named in `cmd_get_versions` (no API, no quota) —
not the newest tag, which may be a pre-release or an unreleased line (opencode had
`v2.0.21` tags while `v1.18.34` was the latest release). Without releases it is the newest
non-pre-release of `cmd_get_versions`. The verdict compares against the channel that
provides the installed copy (judged by its path): opencode installed by winget is "up to
date" at 1.18.33 while upstream has 1.18.34, because winget cannot install what its source
does not have yet — `--status` shows both. Distro revisions (`1:2.53.0-1ubuntu1`) are
compared by their upstream part.

`--upgrade` does not let the lookup decide: it runs the channel's upgrade command, detects
the tool again and reports `before -> after` (winget's "No available upgrade found" exit
code counts as "already the newest"). Only release downloads need the lookup, to know which
version to fetch. Several copies found → the usual selection prompt, `-q` takes the newest.
The cache entry `setup` replays is the one upgraded; it records the new version and a
`last_upgrade` entry (`from`, `to`, `changed`, `cmd`, `timestamp`). `--update` is unchanged:
it rebuilds the cache entry from whatever is installed, it does not upgrade the tool.

Two optional keys override the derivation when it is wrong for a tool:

```yaml
upgrade_cmd:                                          # per OS, like install_cmd
  linux: 'rustup update'
cmd_get_latest_version: 'npm view openclaw version'   # a command that prints the newest version
cmd_get_latest_version_regex: '(\d+\.\d+\.\d+)'       # default: the first version-like token
cmd_get_latest_version_uses: [...]                    # set up first, as for cmd_get_versions
```

Tools that only detect (cuda, msvc, …) or delegate to a parent (clang → llvm) report their
status and say that there is no upgrade procedure, naming the parent to upgrade.

## `_desc.yaml` — install (declarative)

Per-OS (or a single `all:`), templated against `ctx['tasks']`:

```yaml
install_cmd:
  windows: 'powershell -ExecutionPolicy ByPass -c "irm https://.../install.ps1 | iex"'
  linux:   '{{global.curl.qpath}} -fsSL https://.../install.sh | bash'
install_cmd_version:                 # used ONLY when --version=X is passed AND that version isn't already present
  linux:   '{{global.curl.qpath}} -fsSL https://.../install.sh | bash -s -- {{simple_version}}'
install_uses:                        # extra tools to set up first (added to setup's common winget/curl/brew)
  all:
    - task: setup,a2f9b61079ce4333
      name: node-js,238f15e1d6184359
install_help_text: |                 # shown if every strategy fails (use a | block scalar to avoid YAML `key:` traps)
  Install manually per https://...
extra_paths: { ... }                 # npm/global-bin dirs so re-detect finds it after install
```

Version placeholders the engine substitutes into `install_cmd_version` (see
`task/setup/install.py`, selected only `if version and install_cmd_ver`):
`{{simple_version}}` (comparators stripped; only for exact versions — fuzzy ranges fall
back to plain `install_cmd`), `{{version}}`, `{{major_version}}`, `{{pip_version}}`
(adds `==`). `{{name}}` → the resolved package name; per-distro names via `package_name`
/ `package_name_os_id`.

### Cross-platform install patterns actually used here

- **npm global package** (`openclaw`): `install_cmd: {all: 'npm install -g openclaw'}`,
  `install_cmd_version: {all: 'npm install -g openclaw@{{simple_version}}'}`, dep `node-js`.
- **Official script that accepts a version arg** (`claude`, `codex`): read the script to
  confirm the arg — claude's `install.sh`/`install.cmd` take `[stable|latest|VERSION]`
  (`bash -s -- {{simple_version}}` / `install.cmd {{simple_version}}`); codex's takes
  `--release VERSION` (sh) or `$env:CODEX_RELEASE` (ps1).
- **Package manager** (`gcc`): `install_cmd: {linux: '{{global.host.os_extra.install_cmd_sudo}}'}`,
  `install_cmd_version: {linux: '{{global.host.os_extra.install_cmd_sudo_version}}'}`.
- **Download a prebuilt binary** (`ninja`, `go`, `cmake`, bazel-style): implement the
  `install()` hook in `api_v1.py` calling task `download-file,03fed13e2e0447cf`
  (`filename` to rename to the plain tool name, `make_check_file_executable`), and return
  `{'return':0, 'install_cmd': None, 'found_path': <abs path>}` (or `{'return':16,
  'install_cmd': cmd}` to fall back to the declarative command). The task checks the size
  the server announced, compares `md5sum` when given, and continues an interrupted download
  on the next attempt (the partial file stays in the entry, outside `directory`, so
  `clean: True` does not remove it) - see [task-engine.md](task-engine.md).

## `_desc.yaml` — compiler tools carry `features.flags`

Compiler tools (gcc, clang, clang-cpp, msvc, nvcc, icx/icpx, android-ndk clang) are
tagged `lang-c` / `lang-cpp` / `lang-cuda` and expose a per-OS **`features.flags`**
dictionary that the `program` compile machinery consumes — `dynamic_build`/`static_build`,
`openmp`, `fast: -O3`, `d: -D`, `include_path: -I`, `lib_path: -L`, `lib_prefix: -l`,
`lib_file: -o`, `static_lib1: rcs`, plus `vars.file_ext_{exe,lib,dlib,obj}`. See
[program-and-compute.md](program-and-compute.md).

## Verifying safely

- `cx tool setup X --versions` — no side effects (lists versions).
- `cx tool setup X --status` — no side effects (installed vs newest, and what `--upgrade` would run).
- `cx tool setup X --detect` — detect only (never installs; `detect=True` forces
  `install=build=False`).
- `cx tool setup X --version=<already-installed>` — detection matches, no install.
- `cx tool run X -- --version` — full set-up-then-run path.
- Real installs and versioned installs mutate the machine (global CLIs get overwritten) —
  do them deliberately. In non-interactive shells pass `--install`/`--quiet`: without a
  terminal the setup's question is an error that names these flags (nothing is installed,
  the attempt is `failed` and the same request with the flag resumes it).
