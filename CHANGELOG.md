# Changelog

All notable changes to cMeta AOps are documented here, newest first.

## DEV VERSION (0.93.0.1)
- **tool/fstrim and task/trim-disk: the free blocks of the disks given back to the disks (TRIM).** After files are
  deleted, a trim makes an SSD erase them, a virtual disk give the space back to its host, and the data really go from
  the disk. `cx task run trim-disk` reports the file systems, whether their disks take a trim and what the system does by
  itself; `cx task run trim-disk run [--volume=<one>]` trims now: `fstrim` of util-linux through sudo on Linux,
  `defrag.exe /L` as an administrator on Windows; macOS does it by itself and the task says so. The tool finds or
  installs `fstrim` (util-linux, Linux alone). `tests/cmeta_aops_basic_tests/test_trim_disk.py` (12 tests).
- **`with_defaults` of a tool: a request that leaves a `--with` word out no longer takes a build made with another
  value of it.** The cache takes an entry whose `--with` words include the request's, so a plain request took any
  build of a tool that keeps one entry per set of words (a plain lib-blis took AMD's AOCL build). A tool now declares
  in its `_desc.yaml` the words that make another build, each with the value a request without it gets
  (`with_defaults: {source: flame, threads: pthreads}`); for those words `task/setup` counts a word left out as its
  default on both sides, and a word asked with its default value is the same request as none. Words a tool does not
  declare, and tools without the block, behave as before; a tool's own `filter_tool_cache_artifacts` runs after it.
  `task/setup` (`with_word`, `same_build_words`, `without_defaults`, `filter_cache_artifacts`),
  `docs/cmeta-aops/tool-abstraction.md`, `tests/cmeta_aops_basic_tests/test_setup_with_defaults.py` (6 tests).
- **`tool/pip`: a setup of the tool alone takes `--with.cuda_build`**, which tool/pip-vllm reads since 2026-12-28 (the
  test of the words the pip tools read failed on dev). The test of durations on the monotonic clock lists the one-off
  scripts' clean-up of `cx host` (a limit compared with files' modification times) as a place the wall clock is right.
- **A reused build of a program is linked again when one of its libraries comes from another cache entry now.**
  Before, a build kept the library it was linked with until `--recompile`: a plain request went on running with a
  tuned build of OpenBLAS after lib-openblas had learnt to tell its builds apart. Before a build is reused,
  `compile-and-run-program` now resolves the program's setup steps again (from the cache, as a compile would) and
  compares each tool's cache entry with the one the build took; one that differs (the tool chooses otherwise, an
  entry removed or made again) rebuilds the program and says which library and which entries. What those steps put
  into the context is taken back before the build's own context is restored. `--check_libraries=no` reuses the build
  as it is. `task/compile-and-run-program` (`libraries_changed`, `setup_steps`, `changed_entries`),
  `tests/cmeta_aops_basic_tests/test_reused_build_libraries.py` (6 tests, one of the method with a stand-in cMeta).
- **`target--opencl`: `--compute=auto` and `detect-targets` find a GPU that only Mesa's rusticl serves.** A branch of
  the Linux probe: rusticl registered (`/etc/OpenCL/vendors/rusticl*.icd`) and a render device bound to one of the
  kernel drivers of `rusticl_drivers` (the device is named by its render node, `renderD128` on a Raspberry Pi 5). Data
  only; a test keeps the probe's drivers and `rusticl_drivers` the same. `task/target--opencl/_desc.yaml`,
  `tests/cmeta_aops_basic_tests/test_detect_targets.py`.
- **`target--opencl`: a GPU that only Mesa's rusticl serves is found without setting anything by hand.** rusticl lists
  no device until `RUSTICL_ENABLE` names the GPU's driver, so on a Raspberry Pi 5 (V3D) an OpenCL run found none. The
  target now sets it, before tool opencl lists the devices, for the render devices whose kernel driver is in the new
  table `rusticl_drivers` of its `_desc.yaml` (v3d, panfrost, panthor, msm, etnaviv, asahi, nouveau: GPUs without a
  vendor runtime; i915, xe, amdgpu and nvidia are left out so that no GPU is listed twice), when the system registers
  rusticl (`/etc/OpenCL/vendors/rusticl*.icd`). A `RUSTICL_ENABLE` set already is kept;
  `--use.target--opencl.skip_rusticl` skips it; a render node this user cannot open is said. `task/target--opencl`
  (`mesa_rusticl`).
- **GitHub's tests run on Linux and Windows alone.** GitHub often had no macOS machine for a job, and the whole run then
  counted as failed. The maintainers' machines test macOS before a release. `.github/workflows/test-*.yml`.
- **`cx host`: a chain of jump hosts.** A host's `access: jump` may now name a jump host that has a jump of its own (a
  bastion on the internet, then a machine of an office network behind it, then the host), up to 8 of them; a loop is
  refused. One ProxyCommand inside another would need quotes inside quotes, which cmd.exe cannot nest, so cMeta
  writes the jump hosts into an ssh config file of the machine (the state artifact `local:host-jump-chains`, made
  again from the records at every use), each one opening the one before it from that file, and the host's own ssh
  opens the last one. Each jump host keeps its key, user, port, its `-o Key=Value` options (HostKeyAlias, ...) and
  its gate. Status follows the chain hop by hop. One jump host works as before. `category/host/api/v1.py`
  (`_jump_chain`, `_chain_command`, `_hop_options`), README, `tests/test_jump_chain.py` (8 tests, Windows and Linux).
- **`cx host`: the one-off script of a command is removed at exit even when a jump host's ssh still holds it.** On
  Windows the ssh of a jump host, started by the ProxyCommand of the host's own ssh, inherits that ssh's input - the
  script - and holds it a moment after the command ended: every exit through a jump host said "[WinError 32] ... being
  used by another process" and left the script in the temp folder. The removal now waits for it quietly (3 s at most)
  and takes along the scripts of this kind older than a day that an earlier process could not remove.
  `category/host/api/v1.py` (`_remove_temp_script`), `tests/test_temp_script.py` (4 tests).
- **`cx host`: `access: relay` - a host that lets in some public addresses only, reached from elsewhere.** A bastion
  whose owner allows one address (an office's, a home line's) is reached from any other network through a machine
  that has that address: `relay: {host: <host>, unless_from: [<address>, ...]}`. The relay forwards only (ssh -W),
  the keys stay on this machine. It counts as the host's jump host when this machine's public address is none of
  `unless_from` (read once per process from `address_url`, https://api.ipify.org by default; an address that cannot be
  read is an error saying to write `use: yes` or `use: no`), always with `use: yes` or no list, never with `use: no`.
  It makes a chain of jump hosts when the host is itself a jump host of others; status asks the relay, then reads
  the host's banner through it (a bastion lets no login run a command). Not together with `jump` or `share`.
  `category/host/api/v1.py` (`_jump_of`, `_relay_jump`, `_public_address`, `_banner_through`), README,
  `tests/test_jump_chain.py` (6 tests more, 14 in all).
- **`cx host push --dirs=<folder>` without its `/` pushes the folder.** As a rule of rclone the word matched a file of
  that name only, and the push copied nothing and said nothing; a `--dirs` entry that names a folder of the local side
  (no wildcard) now gets its `/`. `category/host/api/v1.py` (`push_`), `tests/test_projects.py` (1 test).
- **`tool/pip-vllm`: the CUDA build of a release is read from vLLM's index and chosen for the driver.** The rule was
  "a driver of CUDA 13+ takes PyPI's wheel (CUDA 13.0), CUDA 12 the cu129 build", but PyPI's build moves with the
  releases (CUDA 13.0 to 0.34, CUDA 13.2 from 0.35) and 0.33+ has no cu129 build: a CUDA 13.0 driver (580) got vLLM
  0.36, whose kernels would not load ("the provided PTX was compiled with an unsupported toolchain"). Now the builds
  are read from `https://wheels.vllm.ai/<version>/` and the newest one whose CUDA the driver supports is taken - the
  one whose wheels carry no local version is PyPI's, any other comes from its folder with its torch and its local
  version pinned (0.32.0+cu129); a release with no build for the driver is refused before anything is installed, and
  `--with.cuda_build=<build>` forces one. `tool/pip-vllm/api_v1.py`, README.tech.md,
  `tests/cmeta_aops_basic_tests/test_pip_vllm_cuda_build.py` (4 tests); tried on a GB10 (driver 580, CUDA 13.0):
  0.36.0 refused, 0.34.0 installed from PyPI with torch 2.14.0+cu130 and generated.
- **`tool/kubectl-oidc-login`: the OpenID Connect credential plugin of kubectl.** int128/kubelogin, the plugin a
  kubeconfig names as `kubectl oidc-login get-token --oidc-issuer-url=... --oidc-client-id=...` to sign in to a
  Kubernetes API through any OIDC provider (a browser sign-in, then a cached token) - for instance an API behind an
  access gateway. Detected on the PATH, else installed from the pinned release 1.36.5 (install ladder tier 1, the
  asset's SHA-256 checked against its `.sha256` file) as `kubectl-oidc_login`, the name kubectl looks for; kept apart
  from Azure's `tool/kubelogin`, whose upstream binary has the same name. Its release binaries print no version, so
  the version an installation of cMeta made is kept beside the binary. `tool/kubectl-oidc-login/` (`_desc.yaml`,
  `api_v1.py`); installed and used for a sign-in on Windows.

## 0.93.0
- **The test of `run-ai --send` on Windows reads the process of the run from the run's own marker.** In a virtual
  environment on Windows the python that a test starts is a launcher and the run is its child: the test compared
  the answer with the launcher and failed there, while the message reached the run. `tests/cmeta_aops_basic_tests/
  test_run_ai_send.py`; nothing of the task changes.
- **Three tests mended for macOS** (the code was right in each): `test_android_gradle_app.py` compares the APK folder
  as the same folder (a volume that does not tell capitals apart finds `Vulkan` for `vulkan`); `test_upgrade_os.py`
  runs the Jetson script's sed line with GNU sed (`sed` when it is GNU's, else `gsed`, else skipped: BSD sed reads
  `-i -E` otherwise); `test_screens_without_cx.py` lists "neither cMeta nor GNU Screen" with a PATH of the empty
  folder alone (`/usr/bin` of macOS has a Screen).
- **One approved connection for every command: `access: share`** - for a host behind a gateway that asks for an
  approval at every login (a link to open in a browser). `cx host connect <host>` opens the connection in a window of
  its own (approve there, keep the window open; `--check`, `--stop`); every ssh of cMeta to the host then goes through
  it - `run`, `run --script`, `status`, `push`, `pull`, `sync` - and none logs in by itself: a command stops at once
  with what to do while the connection is not open. `share: auto` takes the system ssh's sharing on Linux and macOS,
  on Windows the ssh of a WSL distro (`wsl`, `wsl:<distro>`), else PuTTY's `plink -share` (`plink`; commands only -
  rclone's sftp for push / pull / sync needs `wsl` or `ssh`). Windows' own ssh cannot share a connection. The task
  `rclone-to-ssh` takes `--ssh_command` (the ssh of such a connection). Not with `access: jump`.
  Tests: `test_share.py`.
- **A Windows path given for a host that is not Windows is refused** (`cx host push --to=`, `cx host pull`): Git Bash
  turns a path that starts with `/` into `C:/Program Files/Git/...`, which would be made as a folder of that name in
  the login's home; the message says `MSYS_NO_PATHCONV=1`.
- **tool/python: a `venv_path` that is a venv itself is refused** (`venv_path` is the folder that holds `.venv`): such a
  request would make a second venv inside the first, gigabytes with PyTorch.
- **A step run by hand: `--cmd_prepare`, `--cmd_resume`, `--cmd_shell`** for every task, tool, program and benchmark
  that runs its commands through the task `cmd`. `--cmd_prepare` writes `_run_before` (the step with its folder, its
  variables and its commands - it runs without cMeta, its return code into `_run_rc.txt`), `_run_after` (the same
  command line with `--cmd_resume`) and `_run_state.json` into the step's folder and stops the call there;
  `--cmd_resume` takes what the run by hand left and the call goes on (outputs, checks, summary, records);
  `--cmd_shell` opens a shell instead of the step and goes on when it exits. The step: `--cmd_<word>=<storage key>`,
  else `decoupled_step:` of the outermost task (`compile-and-run-program`: `run-program`). Control words: no cache
  identity changes, nothing is rebuilt. `setup-run` keeps the outputs of a run made by hand; the test helper
  `task_namespace` loads a task that imports a module of the task category API whole. Docs: `task-engine.md`, "A step
  run by hand". Tests: `test_cmd_decoupled_run.py`; `test_task_isolation` counts the third place that marks the pins of
  a run as not judged (a step that is prepared).
- **A USB host without a serial number, or with other ids before its firmware is loaded** (an accelerator stick):
  `access: usb: serial: none` with its product id - `up` when one device with these ids is plugged in, two cannot
  be told apart - and `also:` with the other ids of the same device (`{vendor, product, state}`); the probe records
  by which ids it found it. A declaration with a serial number works as before. Tests: `test_host_usb_device.py`.
- **The line `Duration:` at the end of a run of an AI harness says days, hours and minutes** (`6d05h07m11s`,
  `2h34m20s`, `45s`) in place of bare seconds - for Claude Code, agy, Gemini CLI, Hermes, OpenClaw, OpenCode, Pi
  and Vibe as Codex said it already, and with days for all nine (`duration_text` of the task category).
  Tests: `test_duration_text.py`.
- **build-pytorch with an older system compiler (gcc 7 of a Jetson with Jetson Linux R32).**
  - setuptools compiles the C files of `torch._C` with `CC` and always adds the flags the venv's Python recorded for
    itself; uv's Pythons are built with clang and record `-fstack-clash-protection`, which gcc knows from version 8, so
    the build failed at its last step. `common_build.python_flags_for_compiler` tries those flags with the build's C
    compiler and, when it refuses some, gives that Python a copy of its settings without them
    (`<build folder>/python-settings`, read through `_PYTHON_SYSCONFIGDATA_NAME`); a compiler that takes every flag
    changes nothing.
  - Fixes of a source as data: `source_fixes:` in the program's `_desc.yaml` (files, rules as regular expressions,
    `uarch` / `system` it is for), applied by `common_build.apply_source_fixes` only while a file still holds the text.
    The first: `neon-x2-operand-sizes` - the `vld1*_x2` / `vst1*_x2` that PyTorch brings for a gcc without them named
    one element as the memory their assembly moves, and gcc 7.5 at -O3 kept zeros in the other lanes of a store, so
    the CPU's float sums lost values; each operand is now the pair of vectors moved. Tests:
    `test_python_flags_for_compiler.py`, `test_build_source_fixes.py`.
- **A USB device is a host: `type: usb`** (a development board, a debug probe, an accelerator stick), declared by
  `access: usb: {vendor, serial, product}` and reached through the machine it is plugged into - one `via:` or a list
  of candidates for a board that moves, asked all at once as for a phone. `status` and `probe` read the parent's USB
  listing (Windows `Get-PnpDevice -PresentOnly`, Linux `/sys/bus/usb/devices`, macOS `ioreg -p IOUSB`), once per
  parent for a whole table: `up ... via <parent> (moves)`, `down`, or `no serial declared (connected: ...)`. The
  listing of a parent follows its shell, its probed kernel, its declared `os:` - never a guess; an id must be written
  quoted. `run`, `ssh` and `restart` refuse it: a program reaches the board through its compute target. Tests:
  `test_host_usb_device.py`.
- **pip-torch on a Jetson says when NVIDIA's wheel has no GPU code for the board.** NVIDIA's torch 1.11 wheel for
  JetPack 4.6.1 (the row of R32) is built for sm_62 and sm_72 only: on a Jetson Nano or TX1 (sm_53) a matrix product
  runs through cuBLAS and PyTorch's own kernels fail ("no kernel image is available"). The row says its `archs:` and the
  container that carries sm_53 (NVIDIA's `l4t-pytorch` of R32.7.1), `soc_gpu:` the GPU of each Tegra, and the message
  of a Jetson whose GPU the wheel lacks says it. Tests: `test_jetson_cuda.py`.
- **A Jetson with Jetson Linux R32 (JetPack 4.6.x: the original Jetson Nano, TX1, TX2, Xavier).**
  - nvcc before CUDA 11.0 has no `--list-gpu-arch`, so the CUDA 10.2 of Jetson Linux R32 was skipped and setup went on
    to install another toolkit. Such an nvcc is read from its `--help` now (the allowed values of
    `--gpu-architecture`; `redist.listed_from_help`).
  - `tegra:` of tool/nvcc has R32 (CUDA 10.2, no CUDA upgrade package - NVIDIA's App Note starts it with JetPack 5),
    and `jetson:` of tool/pip-torch has NVIDIA's last wheel for it (torch 1.11, Python 3.6, without torch.distributed).
  - `upgrade-os --release` on Jetson Linux follows NVIDIA's way instead of `do-release-upgrade` (which NVIDIA
    disables there): the newest release of the same major that NVIDIA's apt server publishes (r32.7 for R32), written
    into `nvidia-l4t-apt-source.list`, then apt with NVIDIA's configuration files for NVIDIA's packages
    (`jetson-upgrade.sh`, detached and followed), and a reboot. A newer major is a new image, never apt.
  - target--vulkan finds a Jetson: its GPU is no PCI device, so the probe of NVIDIA's driver (a drm vendor) missed it;
    Jetson Linux and `/etc/vulkan/icd.d/nvidia_icd.json` say it now.
  - Tests: `test_jetson_cuda.py`, `test_upgrade_os.py` (the release tests no longer read a real Jetson's file).
- **A storage key reused in one run warns only of another version.** A plain version the first result has is no
  conflict, whatever the first request of that key asked: gcc 7.5.0 asked after `<9` (the first result 7.5.0) was said
  as "was already chosen ... though this request asks version=7.5.0" (`request_differences`, `test_task_isolation.py`).
- **test-on-hosts: the runner and the round's venv on the Python the host's cx runs on**, the system `python3` only when
  cx names none. On a Jetson with Ubuntu 18.04 the system `python3` is 3.6: the round's venv was 3.6, and a step that
  imported cMeta failed. Tests: `test_test_on_hosts_rounds.py`.
- **pip: a PyTorch package set up alone takes the words of its helpers; torchaudio takes torch's CUDA lines.**
  - `cx tool setup pip --with.package=torch --with.compute=cuda` was refused (`unknown input parameter "compute"`):
    the pip tool checked `--with.` against 11 words, and the helpers of PyTorch, JAX, MLX, ONNX Runtime and vLLM read
    12 more (`compute`, `ver`, `url_extra`, `any_arch`, `any_intel_gpu`, `rocm_channel`, `rocm_lines`, `rocm_source`,
    `rocm_build`, `jax_extras`, `mlx_extras`, `ort_package`); a program run reached them only through
    `--use.pip-<package>.with.<word>`. The check takes them all now.
  - pip-torchaudio's CUDA list stopped at 13.0: torchaudio set up alone (or before torch) took cu130 - and a cu130
    torch with it - on a driver of CUDA 13.4. It is torch's list now (13.4 first); torchaudio 2.11.1 has cu132 and
    cu134 builds. The CUDA 13.5 line is not added: PyTorch's cu135 index has torch only, no torchvision or torchaudio.
  - Tests: `test_pip_torch_wheel_line.py` (the four lists stay equal; every word a helper reads is taken).
- **Tool versions: each pip package has its own list of versions.** A range of a pip package (`pillow<12`) was
  matched in the list of versions of the package asked before it (numpy's: `2.0.2`), because the lookup kept one
  list per tool and every pip package is the tool `pip`. The list is now kept per tool and per `--with.<x>` word its
  version commands use (`versions_key` of `task/setup/upgrade.py`), in memory and in `tmp::tool-versions`. Tests:
  `test_tool_versions.py`.
- **Targets: `built_like` and `auto: never`** (read by the compiler task and detect-targets; `task/target/README.tech.md`).
  - `built_like: <target>` in a target's `_desc.yaml`: its programs are built like that target's, so the compiler of
    that target is chosen (a DSP of an Android device: Android programs that call it). No compiler tool has to list the
    new target. The helper is `built_like(found, compute)` of the task category.
  - `auto: never`: `--compute=auto` never takes the target by itself (an emulator: it runs anywhere, and slowly). It is
    listed with its command line, as another device is.
  - Tests: `test_targets_from_the_graph.py`, `test_detect_targets.py`, `test_compiler_host_selection.py`.
- **select-program: `updates` and `updates_cmd` of a program that inherits nothing.** Before, they were read only after
  an inheritance, so `--cmd=launch` of such a program (an Android app of its own) ran its default command. Tests:
  `test_android_gradle_app.py`.
- **android-gradle-app: a refused install says how to go on.** An app on the device signed with another key
  (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`) is kept with its data, and the error names it: start the installed one
  (`--cmd=launch`), or uninstall it and deploy again (the `adb uninstall` command).
- **android-gradle-app: native build files outside the source tree, the application of the receipt.**
  - `--native_dir=file-cache` (or a folder) puts the CMake / ndk-build files of every Android project into
    `<file cache>/android-native/<12 hex of the workspace>` through the init script. In the project's own `.cxx` the
    object paths of sources outside the project grew too long for Ninja on Windows.
  - A Windows build that fails with a `.cxx` folder in the project names `--native_dir`.
  - A deploy without `--package` launches the application ID the build's receipt names.
  - A failed build or sdkmanager run in an SDK without accepted licences names the word below.
- **google.android-sdk.command-line-tools: the SDK's licences accepted on the user's word.**
  - `--with.accept_eula=yes` (for a program run: `--use.google-android-sdk-command-line-tools.with.accept_eula=yes`)
    runs `sdkmanager --licenses` once in cMeta's own SDK, whose missing licences stop Gradle from fetching the platform,
    build-tools and CMake.
  - An SDK of the machine is never changed: the word is refused there.
  - Tests: `test_android_command_line_tools_download.py`.
- **PyTorch's CUDA 13.4 line (tool pip, pip-torch, pip-torchvision).** `13.4` heads the CUDA lists, so a driver of
  CUDA 13.4 takes the cu134 wheels. A version asked for takes the newest line of PyTorch's index that has it (torch
  2.14.1 is on cu132 at most); an index that cannot be read keeps the list's line. Tests: `test_pip_torch_wheel_line.py`.
- **detect-targets: a `machine` check takes cMeta's names and the system's own.** `amd64` / `arm64` and `x86_64` /
  `aarch64` / `AMD64` name the same machines; before, `{machine: [arm64]}` missed Linux on ARM. Tests:
  `test_detect_targets.py`.
- **tests: test_nvcc.py passes alone** (a stand-in for the task category's helpers when no other test loaded them).
- **android-gradle-app: a root project, a product flavor, an NDK of cMeta's, a user home of its own** (for Khronos's
  hello_xr).
  - `--module=:` builds a project whose root is the application.
  - `--flavor=<name>` builds a product flavor of the variant (`assembleVulkanDebug`). The flavor is part of the
    workspace's identity only when given.
  - `--ndk=<version>` sets up that NDK through tool google.android-ndk (Google's zip, no sdkmanager) and gives it to
    every Android project as `android.ndkPath` through the init script.
  - `--user_home=<folder>` keeps Gradle's caches (`GRADLE_USER_HOME`) and the Android tools' settings and debug key
    (`ANDROID_USER_HOME`) there; without it they stay in the user's own folders, as before.
  - A launch the device did not report asks the device whether the app's process runs: when it does (a headset
    places a 2D app's window later), the start is taken, said as not confirmed; when it does not (a dialog of the device
    holding launches back), the error says so; the app is installed.
  - Tests: `test_android_gradle_app.py`.
- **PyTorch's CUDA line follows the GPU (tool pip: pip-torch, -torchvision, -torchaudio, -flash-attn).**
  - A line whose CUDA builds for newer GPUs than the machine's oldest is passed over (CUDA 13 builds for sm_75 and
    newer). When the driver runs such lines, the line is read from PyTorch's index: the line of the newest version for
    this GPU, driver and Python. A version that no line has for the GPU is an error that names the newest one and the
    CPU.
  - Before, a GeForce 940MX (sm_50) with a driver of CUDA 13.0 got the cu130 wheels, without kernels for it. A GPU
    that every line the driver runs builds for reads no index, as before. `--with.any_arch` leaves the GPU out.
  - An installed torch of a line without kernels for the GPU no longer decides the line.
  - Tests: `test_pip_torch_wheel_line.py`.
- **lib-cudnn: a GPU too old for the cuDNN asked is refused before the download** (about 1 GB), not after it.
  Tests: `test_lib_cudnn.py`.
- **build-torch-cpp: the CUDA libraries PyTorch links, and the toolkit named to CMake.** LibTorch from source asks
  lib-cuda for the same libraries as build-pytorch (CUPTI for Kineto among them; before: cuBLAS and cuDNN only, and
  the configure stopped at "CUPTI was not found"), and names nvcc's toolkit as `CUDAToolkit_ROOT` and
  `CUDA_TOOLKIT_ROOT_DIR`. Tests: `test_build_torch_cpp_cuda.py`.
- **target--android-cpu: the core clusters of the device.** Each core's capacity and frequency range (sysfs) and
  its CPU part (`/proc/cpuinfo`) give `nperflevels`, `performance_levels` and `core_classes` (kind `perflevel`), the
  most capable cluster first, each with its `cpus`, `capacity`, `max_freq_khz`, `min_freq_khz` and `cpu_parts`.
  Before, every device had one level with every core; a device that tells nothing of its cores still has that. The
  facts are read on the device by one script given to adb as one argument, so no shell of this machine reads it.
  Tests: `test_android_cpu_clusters.py`.
- **llama-cpp: llama.cpp's Snapdragon release for Android** (`--compute=android-cpu
  --use.llama-cpp.with.backend=snapdragon`).
  - Its binaries are in `bin/` and its libraries in `lib/`: the tool finds `llama-cli` at the top of a release or
    in its `bin/`. Before, the install stopped ("couldn't find check file").
  - A run pushes the libraries of `lib/` with the binary, into a device folder of its own
    (`release-b<N>-snapdragon`), and sets `ADSP_LIBRARY_PATH` there for the Hexagon libraries.
  - A backend named is part of the cache entry a request may take. Before, a request for the Snapdragon build
    silently reused the CPU release's entry. A request that names no backend takes the CPU release or a source
    build, as before, and never the Snapdragon one.
  - The device folder of a release now comes from the backend in its entry's params: before, every release went into
    the folder of the CPU one.
  - Tests: `test_android.py`.
- **test-on-hosts: every round runs its steps in an activated venv of its own** (`<root>/venv`).
  - A program that installs Python packages without a venv of its own (test-pytorch-with-vision and others) installs
    them there, never into the Python the host's cx runs on.
  - It is made with the runner's Python, else with uv. It is kept only when cx answers with it active, and is said
    in `steps.txt`.
  - `--venv=no` leaves it out.
- **intel-npu-runtime: Intel's Linux NPU driver 1.39.1 is the default.** 1.38.0 stays, taken with
  `--version=1.38.0`; a version that is not pinned is an error that names the ones that are. The releases are a
  table, each with the SHA-256 of its two Ubuntu archives (GitHub's digests).
- **Newer default versions, after `explore-tool-versions` on Linux, macOS and Windows (where each tool is set up)** -
  each newer version worked wherever the one before did: aiperf 0.15.0, aks-flex-node 0.6.0, ansible 2.21.7, cmeta
  0.49.0, conda 26.11.0 (Miniforge), docker 29.10.2, docker-compose 5.8.1, elasticsearch 9.6.0, executorch-android
  1.7.0, flux 2.10.2, golangci-lint 2.16.0, grafana 13.4.1, grafana-alloy 1.23.0, helm 4.3.3, kubectl 1.38.0,
  kubelogin 0.2.23, lima 2.3.2, obsidian 1.16.2 (the pin is its Linux AppImage's; Windows and macOS follow the
  system's channel), openshell 0.1.14, opentofu 1.13.13, paperclip 2026.1221.0, pi 1.11.0, prometheus 3.17.0, ray
  2.61.0, rclone 1.76.1, sccache 0.23.0, temporal 1.11.0, tensorboard 2.22.0, terraform 1.17.3, yq 4.55.1, and
  llama-cpp 13368 - its stable release 1.2.0 - with build-llama-cpp's default checkout b13368 (the releases the tool
  knows by name gain 1.1.1 = 12977 and 1.2.0 = 13368).
- **New versions pinned by their SHA-256** - the publisher's own digest where it publishes one, checked against
  downloads on two systems, else the digest of those downloads, which agree: cloudflared 2026.12.2 (its five files),
  flatc 26.12.11 (the four archives), lib-sodium and lib-sodium-android 1.0.23 (the source; the MSVC build for
  Windows), lib-level-zero 1.37.0 (Intel's SDK for Windows), lib-opencl 2026.12.21 (the Khronos headers and ICD
  loader), rar 7.30. They are the defaults now, as is lib-openssl-android 4.1.1 (built and run on an Android phone).
  The tests of flatc read the pinned version from `_desc.yaml` and check that it has digests, instead of naming a
  version.
- **rar: a release may name its own files (`release.files_by_version`).** RARLAB renamed the macOS package of 7.30
  (`rarmacos-arm64-<version>.tar.gz`) and publishes it for ARM64 only. `files_by_version.<version>` in `_desc.yaml`
  names a file of that version, or says with null that it has none for a system; `install_rarlab` of
  `category/tool/api/common_release.py` reads it, and a missing package names the version. A Mac with an Intel CPU
  keeps 7.23 (`--version=7.23`). Tests: `test_tool_rar_unrar.py`.
- **nemoclaw 0.1: NVIDIA's release archives.** NemoClaw 0.1 is a new program, published as an archive per system
  with a SHA256SUMS file: 0.1.x is installed from it (`install_release`, each archive checked against that list) on
  Linux (amd64, arm64), macOS (arm64) and Windows (amd64); 0.0.x is still built from its tag with Node.js on Linux
  and macOS (`--version=0.0.145`), and Windows is told to take 0.1. The default is 0.1.2. Tests:
  `test_openshell_nemoclaw.py`.
- **perl on Windows: Strawberry Perl 5.42.3.2**, the newer build of perl 5.42.3, pinned by its SHA-256 (`builds:`
  of `tool/perl/_desc.yaml`).
- **Tools that install into the system, tried in throwaway Ubuntu 26.04 containers** (one per tool and version):
  az 2.94.1 (Microsoft's Linux repository no longer serves 2.93.0; on Windows both install), certbot 5.12.1,
  nvidia-container-toolkit 1.20.3, ollama 0.40.25, vulkan-sdk 1.4.370.0 (also on Windows, into its cache entry).
  macOS was not tried for them (Homebrew installs into the system).
- **LibTorch 2.16.0 prebuilt** (`torch-cpp-prebuilt`, and the prebuilt default of `torch-cpp`; its source build keeps
  the tag v2.15.0): the archives of Linux (cpu, cu132, cu134, cu135, rocm10.1, rocm10.2), Windows x64 (cpu, cu132,
  cu134, cu135), Windows ARM64 (cpu) and macOS (arm64) pinned by their SHA-256, the GPU architectures of each CUDA
  build read with `cuobjdump --list-elf` (those of 2.15.0). 2.15.0 stays pinned (`--version=2.15.0`); 2.16.0 has no
  rocm7.14 / rocm10.0 build.
- **PyTorch 2.16.0 from source by default:** `tool/pytorch` and the default checkout of `build-pytorch` (v2.16.0),
  after a lean CPU build of build-pytorch at that tag on Linux. Its CMake rule (3.27) is that of 2.15. The test of
  tool/pytorch checks that its pin is the release build-pytorch checks out, instead of naming a version.
- **`cx tool check-updates --all` sees the accelerator stacks.**
  - The pip-<package> tools (pip-torch, pip-jax, pip-mlx ...), which are never set up by themselves, are asked
    as `setup pip <package>`: before, they answered with their own error.
  - `intel-gpu-runtime`, `intel-npu-runtime` and `torch-cpp-prebuilt` list their released versions from their
    upstream tags (`cmd_get_versions`).
  - The tools that follow the machine say why they have no pin (`unpinned`): cuda (the driver's), lib-cuda and
    ncu (the toolkit's), hipcc and rocm (ROCm's), opencl and vulkan (the system's), apple.xcode and
    apple.xcode.clang (Xcode's).
- **Intel GPU runtime 26.44.40734.8** is the default line for Gen12 and later GPUs: compute-runtime 26.44.40734.8,
  graphics compiler 2.43.9, gmmlib 22.10.2, the Level Zero loader 1.34.0.
  - Each package is pinned by its SHA-256 (Intel's checksum list, and GitHub's digests for the compiler).
  - 26.35.39758.10 stays (`--version=26.35.39758.10`).
  - The test of the lines checks the default and the legacy line, and lets a line before the default stay.
- **cuDNN 9.29.0.40** is what an install takes: NVIDIA's archives pinned by the SHA-256 of its
  `redistrib_9.29.0.json`. 9.27.0 remains available with `--version=9.27.0`. `--status` and check-updates name the
  newest release NVIDIA lists (a `latest_version` hook).
- **PyTorch 2.16 on Intel GPUs:** `build-pytorch` names Deep Learning Essentials 2026.2 and a Windows graphics driver
  of at least 32.0.101.9175 for PyTorch 2.16 (Intel's page "PyTorch Prerequisites for Intel GPUs", 2.16).
  `tool/oneapi`'s default line follows the PyTorch that build-pytorch builds by default: 2026.2 (2026.1 before).
- **test-openvino:** the error a device may make follows the precision it computed in: 1e-2 of the largest output,
  or twice what rounding a dot product of n terms to that precision gives (2 sqrt(n) units of its last place) when
  that is more. An ARM CPU that computes in f16 by default failed the fixed 1e-2 before.
- **LibTorch 2.16 with CUDA on Windows starts again** (`torch-cpp-prebuilt`, and `torch-cpp --with.build=prebuilt`).
  - From 2.16, PyTorch's Windows archives of a CUDA build hold LibTorch's own DLLs only: no cuBLAS, cuFFT,
    cuSOLVER, cuSPARSE, nvrtc, CUPTI or cuDNN. 2.15 held them. A program stopped at its start with STATUS_DLL_NOT_FOUND.
  - The setup now takes the CUDA toolkit of the build's own CUDA version (cu134 gives 13.4) from tool nvcc, with
    those libraries, in a run of its own, so the compiler a program builds with stays as chosen. It takes cuDNN
    from tool lib-cudnn.
  - It adds the folders of the DLLs that LibTorch imports to the run time library paths. It reads those names from
    the DLLs' import tables, and it names a missing one before the program runs.
  - The DLL names carry the CUDA minor version: CUPTI's DLL of 13.4 is not the one of 13.3. Another toolkit
    therefore does not do.
  - `cuda_libs_apart` in its `_desc.yaml` says from which release on, per system. The Linux archives still carry
    the libraries.
- **`setup-run`: the dynamic library folders of a program's tools are added to the run's PATH, not replaced.**
  Before, when the run had any dynamic library of its own (setup-dynamic-libs), the folders of
  `global_keys_with_dynamic_libs` (torch-cpp's) were dropped on Windows.
- **tool python: an activated venv is taken again when cMeta itself runs in a venv of the same Python.**
  - cMeta as a uv tool and a `uv venv` activated in the shell are both venvs of uv's Python. On Linux and macOS
    their pythons are links to one file.
  - The two were compared by that file, so the activated venv counted as cMeta's own environment. A plain
    request then installed a program's packages (torch, numpy ...) into the uv tool's environment.
  - A venv is now compared by its folder.

## 0.92.0
- **run-website: a new repository of a state names the person who prepares it.** The first preparation of a
  website state creates its source and input repositories; their `_cmr.yaml` carried one fixed author's name,
  whoever ran the task. It now names the person at work - `CMETA_AUTHORS`, as for the artifacts cMeta creates (or
  the variable the engine's configuration names for it) - and has no `authors` line when nobody is named
  (`tests/cmeta_aops_basic_tests/test_website_repo_authors.py`).
- **No record begins with a byte-order mark.** 29 records (the `_cmeta.yaml` of three categories, of the containers
  and of three tasks; the `_desc*.yaml` of four datasets and of the models) and 9 READMEs began with the UTF-8
  byte-order mark that an editor on Windows adds; it is removed (the readers skipped it: nothing in behaviour
  changes), and `tests/cmeta_aops_basic_tests/test_records_have_no_bom.py` keeps every record without one. The
  sources of the test tasks (C, C++, CUDA, Objective-C++, Go, Rust, Swift) keep theirs.
- **Neutral names in examples, tests, docs and comments.** The example scripts, the tests, the docs, the comments
  and past entries of this file use made-up repositories, people, machines and devices (`my-repo`, `my.keys`,
  `alice`, `lab-*` ...) in place of real ones, neutral words for the machines where something was seen (a Linux
  laptop, a Mac, a mini PC), and neutral technical comments in place of personal notes. Renamed:
  the digit pictures of `dataset/ctuning-image-png-digits` and of `program/model-cnn-ylecun-mnist-pytorch`
  (`digit3.png`, `digit4.png`, `digit9.png`) and `task/get-mlperf-inference-results/test_get_v6.0_from_a_fork.bat`;
  the v6.0 example scripts that clone the MLPerf results from a fork take its owner from `MLPERF_FORK`. Nothing in
  behaviour changes.
- **task: the files of a run no longer keep the values of the environment, and never a secret.** A context holds the
  environment of the process that ran a task - the host task's `os_env`, the `cur_env` of every command - and the task
  engine wrote it whole, values included, into every cache entry (`cmeta-task-cached-ctx.json`), into what `--save`
  and `--save_here` write and into a program's build folder (`_repro_ctx_*.json`): the key of an AI gateway a session
  runs through, a token that `cx secret run` gave the process, the secrets a server holds - in files that backups and
  syncs copy. Nothing read those values back: a reuse reads the result of an entry, and the key of an entry never held
  a value of an environment. The rule is now in one place for every writer (`category/task/api/ctask.py`, "What a file
  keeps of an environment"): the NAMES are kept; a VALUE only where something reads it back (the variables a task sets
  for the commands after it, the `os_env` of a file that is used again), and never when the variable carries a secret
  - because the secret category or a gateway put it into the environment (`cx secret run` now names the variables it
  fills in `CMETA_SECRET_VARS`, as a gateway run does in `CMETA_AI_GATEWAY_VARS`: lists of names that travel with the
  environment), because this machine names it (`secret_variables` of `config::task`,
  `--use.init.secret_variables=<names>` for one run), because its value is a URL with a password or a credential
  inside or a private key, or because its name says so (`KEY`, `TOKEN`, `AUTH`, `SECRET`, `PASSWORD`, `PASSPHRASE`,
  `CREDENTIAL`, `COOKIE`, `SESSION`, `PRIVATE`, `SIGNATURE`, `BEARER`, `PAT`, `DSN` ... as a part of the name; `PWD`,
  `SSH_AUTH_SOCK`, `GPG_TTY`, `XAUTHORITY`, `KEYBOARD_LAYOUT`, the sessions of a desktop, a name that ends with a
  word for a place (`..._PATH`, `..._FILE`, `..._DIR`) and a switch stay, and `not_secret_variables` names a false
  friend of your own). A variable that is left out is REMOVED from its block
  and named, with the length of its value, in the file's record `_env_left_out`; nothing stands in the place of a
  value, because a kept result hands its variables to the next commands and a program's compile context is merged back
  into the next run - only the words of a command line keep `--env.<NAME>=<left out: N characters>`. A reused entry
  gives the commands what its result kept; a variable that was left out comes from the environment of the reusing
  process, so a token is never taken from a cache and a renewed one is used at once; the same entry is found whatever
  the variables are. The same rule for a reproduction folder (`-r`: the request has no such variable, `run.json` names
  them in `env_left_out`), for `cx container render --out` (`cmeta-params.json`: the run secrets by name alone), for
  the script a command keeps of itself (`save_script`: such a variable is named in its last line, not set - before,
  `hide_in_env` hid a value on the screen and still wrote it into the script) and for the result of the gateway task,
  which no longer stays in the context of the harness task that asked for it. A writer of its own asks the task
  category (`cm.access({'category': 'task', 'command': 'kept', 'data': {...}})`). The files made before are read as
  they are, and **`cx task clean-env`** cleans them in place: a plan by default (counts of files by kind and of
  variables by NAME, never a value), the change with `--apply` (each file written beside itself and put in place, the
  rest of its text byte for byte, once), for the cache entries of the home (under the lock of each entry; one that a
  process is building is passed over) or with `--path=<folder>` for a copy elsewhere, a folder where `--save_here`,
  `-r` or `--dump` wrote, a program's build folder. It does not reach backups, other machines and the git history of a
  cache repository: a secret that was in such a file is renewed, not cleaned. Not covered: what the cMeta engine
  itself writes on request (`cmeta-repro-input.json` and `cmeta-repro-output.json` of `-r`, `--dump`, `-j`) until
  `clean-env` is run there, a secret given as an ordinary parameter, what a command prints. An independent review
  of the first version found more, all closed with tests that fail on that version: the words of a command line
  as the engine reads them (`--env-secrets.X=`, `--env.X,=`, `--env.linux.X=`) and the line of a run delegated with
  `--on` kept a value; so did a key that holds a credential outside any block (`apiKey` among a harness's
  providers), a variable given as a structure, bytes, or a list of `NAME=value`; a variable blanked on purpose was
  dropped, so a reuse let the command inherit the real one (an empty value stays now); the task engine v1 never gave
  the left-out variables of a kept host result back (every command takes them from the process now); names that are
  no secrets were taken for some (`GIT_CONFIG_KEY_<n>`, `..._PATH` / `..._FILE` / `..._DIR` after `KEY` or `TOKEN`,
  the identifier of a session, a switch); `clean-env --apply` held the lock - an open file - of every entry until the
  end and cleaned nothing in a home with more entries than a process may hold open files (one entry at a time now),
  replaced a file that is a link by a plain one, wrote through a link planted as `<file>.new`, and cleaned the
  README of a reproduction folder only together with `run.json` (a file of its own now). Measured: the context file
  of a tool's entry 22536 -> 14231 bytes with a 36-name environment; a program build kept a made-up token in 8 files
  before (5 cache entries, 3 `_repro_ctx_*.json`) and in none after, and reuses its build before, after, and after the
  clean-up of the entries of before. `category/task/api/` (`ctask.py`, `v2.py`, `v1.py`, `provenance.py`),
  `category/secret/api/v1.py`, `category/container/api/v1.py`, `task/cmd`, `task/host`, `task/init`,
  `task/compile-and-run-program`; [docs/cmeta-aops/task-engine.md](docs/cmeta-aops/task-engine.md); 44 tests in
  `tests/cmeta_aops_basic_tests/` (`test_task_env_kept.py`, `test_task_clean_env.py`, `test_task_env_kept_runs.py`).
- **ai.gateway: a gateway that answers with an error is a refusal with its reason, never "start it".** A gateway
  whose account ran out of its monthly budget answered `http 403` with its own code and words, and `cx ai.gateway
  connect` (and so every run through that gateway) said "the gateway does not answer; start it: cx task run
  run-ai-gateway-server ..." - a server to start on this machine, for a gateway that runs somewhere else and said
  why it refused. A gateway that ANSWERS is now told from one that does not: the message says "the gateway answers
  and refuses", what that usually means (a used-up quota or budget of the account behind it, a key it does not take
  - with the command that renews the secret -, a rate limit, a service behind it that does not answer), the status,
  the address, and the gateway's own code and words (an OpenAI- or Anthropic-style `error` block, or plain text, cut
  at 300 characters). The start command is kept for what it is for: nothing listens, or no answer at all.
  `category/ai.gateway/api/v1.py` (`_refusal`, `_catalog(..., answer=)`); one test with a stand-in on 127.0.0.1 in
  `tests/cmeta_aops_basic_tests/test_ai_gateway.py`.
- **secret: a token sealed for keys - no plain file, opened by a machine by itself.** A token was a plain owner-only
  file (`files/token`), readable in every copy of the repository that holds it, or a password-protected one that a
  person opens at each use - which a server cannot. `cx secret store <alias> --for=<key> --for+=<key>` keeps the
  value sealed FOR keys of the engine's category `protection.key` in `files/token.fpk` and keeps no plain file: this
  machine's own key (a person's key kept without a passphrase) opens it by itself, a person's or a team's key with
  its passphrase. Only the engine seals and opens (`seal_for_stream` with public halves, in memory; `cx protection
  open` in this process). The keys are kept in `_desc.yaml` (`token.for`, as `alias,UID`): `store --force` seals a
  renewed value for the same keys, found by their UIDs. `--for` without `--force` takes in the value that is kept -
  a plain token of before, a value sealed for other keys - and removes the plain file only after the sealed one was
  written and proven to open with this machine's own key; with keys that open here with a passphrase only, the
  command says what was proven (the file is whole and names the keys) and what was not (that it opens). `--for`
  alone is the default key of this machine, as `cx protection encode` and the task `lock-file` take it (the key to
  lock for, else who I am); `--plain` is the way back; `cx secret add ... --for=...` makes the artifact and its
  sealed value in one step. Every reader of a token goes through one function: `run`, `call` and the tasks that use
  them (`upload-to-pypi`, `upload-to-hf`, `check-secret`) open a sealed value by itself or - with a person at a
  terminal - ask the passphrase the engine's way, and refuse without a terminal before the command starts; `check`
  (and so the table at the end of `cx host push --secrets`) says "sealed for N key(s)" and whether it opens here,
  never a mode that is wrong; `show` and `ls` say for how many keys; `generate` leaves such a token alone. An engine
  without `cx protection open` (cMeta 0.48.1 and before) refuses `--for` and the reading of a sealed value in so
  many words; everything else is unchanged on it. A plain and a password-protected token are what they were.
  `category/secret/` (`api/v1.py`, README); 15 tests in `tests/cmeta_aops_basic_tests/test_secret_for_keys.py` (13
  need the newer engine and a libsodium).
- **sync: a pair of `mode: git` carries the tags of the branch too.** The mode (new in this DEV VERSION, in no
  release yet) fetched with `--no-tags`: a release named on one machine (`git tag v1.4.0`) never reached the clone on
  the far side, and a site whose git door serves that clone had no version with a name. A run now carries, by
  default, the tags that point into the history of the carried branch - annotated and lightweight, at the head or at
  an older commit; a tag of a commit that only another branch holds stays. `tags: no` in the pair switches it off (the
  word is refused in a file pair). `--plan` says how many tags the history has and which are new since the last run;
  `--dry-run` reads the far side and names them (`<old>..<new> (main): 1 commit, 2 files, 1 tag (v1.4.0) would
  travel`). A run with nothing but a new tag still runs (`0 commits, 1 tag (v1.4.0) carried`; a lightweight tag
  alone sends no bundle). A tag the far side has at another commit - or as another tag object of the same commit - is
  refused before any change, with what to do, and never moved silently; `--force` moves it and keeps the old one
  there as `refs/cmeta-sync/tags-before-<run id>/<tag>` (a folder of its own: git cannot keep names under
  `refs/cmeta-sync/before-<run id>`, the far head a forced run keeps). A tag deleted here is NOT deleted there, and a
  tag made there is left. The far side sets the tags of a run in one `git update-ref --stdin`, all or none, each from
  the object that was read. A tag is carried when its name is letters, digits and `. _ / + @ -`; another one stays,
  and the run says so. Two things a trial of releases through a site's git door showed: a far branch that was set
  back there since the last run is fast-forwarded again, and the dry run and the verdict now say so (to take commits
  back, revert them at the source); a far clone parked at a commit or a tag by hand (a detached HEAD) is refused with
  words that fit - it said "or name its branch in the pair (branch: a detached HEAD)". `task/sync/api_v1.py`, its
  README; 29 tests in `tests/cmeta_aops_basic_tests/test_sync_mode_git_tags.py`.
- **sync: a pair of `mode: git` carries a git clone's history to a clone on the far side.** A file sync never
  carries a `.git`, so a repository without a git remote reached another machine as files without history, and a
  site's git door (served from a real clone) could not serve it. A named sync pair of mode git takes the commits of a
  branch (`branch:`, default the source's current one) of a clone here to a folder on a host or here: a missing or
  empty folder becomes a new clone, a clone of the same history at an older commit is fast-forwarded. The transport is
  git's own: `git bundle create` of what the far side lacks, copied into its `.git/` as the file modes copy (rclone over
  the host's ssh, key and jump host), then `git fetch` and `merge --ff-only` there through `cx host run`; the far side
  needs git and a POSIX shell, no remote and no config change. Uncommitted changes of the source are not carried (the
  plan and the verdict say how many). `--plan` shows the branch, the head and the range since the last run;
  `--dry-run` reads the far side and says the range (`<old>..<new> (main): 3 commits, 7 files would travel`).
  Refused, with what to do: uncommitted changes there, commits the source lacks (ahead or diverged), a folder of
  files without a clone, another branch checked out, another history (no common first commit), a bare repository.
  `--force` (a new word of the task, for mode git only) takes over the first three and keeps what was there: the far
  head as `refs/cmeta-sync/before-<run id>`, its changes in a stash. SUCCESS / FAILED in large letters, the record in
  the pair's result (`state.json` with the far head, `last-result.json`, `runs/<run id>.log`), the far repository
  reindexed after a change (with the endpoint's `cx:`). A pair of mode git and a file pair over one folder (one
  inside the other) are refused, whichever runs - the source may sit in a file pair that leaves `.git` out. Existing
  pairs are unchanged. `task/sync/` (`api_v1.py`, `_desc.yaml`, README); 42 tests in
  `tests/cmeta_aops_basic_tests/test_sync_mode_git.py` (the far side's script run by a local POSIX shell).
- **cx host archive: a path inside another account's home of mode 700 is archived.** tar reads the paths through
  sudo, but the script asked whether each one exists as the login user, who cannot enter such a home: a part made of
  such a path was "none of the paths exists on the host" and nothing was sent (beside other paths, it was left out as
  missing). A path is there now when the user sees it or `sudo -n test -e` does - as tar will find it; the estimate
  tests an excluded path so too. Where sudo does not answer without a password, or there is none, the user's own test
  decides, as before. `category/host/api/v1.py`, its README; two tests in
  `tests/cmeta_aops_basic_tests/test_host_archive.py` (one runs the script in bash with a folder the user cannot
  enter and a stand-in sudo, on Linux and macOS).

## 0.91.0
- **lock-file `--repeat=<n>`: a passphrase mistyped at the console is asked again.** cMeta 0.48.1 asks a passphrase
  typed at the console three times in all when it does not open the key; `--repeat` of an unlock (one file or
  several) says how many. Without it nothing changes for an older engine; with it an engine before 0.48.1 refuses the
  word. `task/lock-file/`; one test (skipped with an engine that asks once).
- **A password-protected secret sealed with an `à` in its password still opens.** On Windows cMeta before 2026-12-15
  left out every `à` typed at its masked prompt with the key after it; cMeta 0.48.1 keeps it. `cx secret run` and
  `check --unlock` try the password typed today and then as it was kept then (the engine's `hidden_as_before`), with
  a warning. `category/secret/`; one test (skipped with an engine before 0.48.1).
- **tool/swaks and tool/perl: swaks, the "Swiss Army Knife for SMTP", on Windows, Linux and macOS.**
  `cx tool run swaks -- --server <host>:587 --tls --auth LOGIN --auth-user <user> --from ... --to ...` tests a mail
  service by hand (STARTTLS, AUTH, any header and body). The pinned swaks release (its SHA-256 in `_desc.yaml`) is
  unpacked into the cache as `swaks.pl` beside a launcher (`swaks.bat` on Windows, `swaks` elsewhere) that runs it
  with tool/perl. The launcher gives swaks `--protect-prompt` and `--auth-hide-password` before the user's options:
  swaks otherwise prints the AUTH LOGIN / PLAIN password in its transcript (base64) and shows a prompted one as it is
  typed (`--no-auth-hide-password` / `--no-protect-prompt` after them undo it). On Windows it also sets
  `SSL_CERT_FILE` (when unset) to the CA bundle of the perl's Mozilla::CA, so that `--tls-verify` can check a server's
  certificate. Where the perl cannot run swaks with STARTTLS (no Net::SSLeay or Pod::Usage - a Debian / Ubuntu perl
  without libnet-ssleay-perl), Linux falls back to the system's swaks package (with sudo) and macOS to brew.
  tool/perl is the system perl on Linux and macOS; on Windows Strawberry Perl, found in `C:\Strawberry` or its
  pinned portable edition (SHA-256 checked, about 300 MB) unpacked into the cache, with its `c\bin` and
  `perl\site\bin` on PATH. Git for Windows' perl is not used: it lacks Pod::Usage. `tool/perl`, `tool/swaks`;
  13 offline tests in `tests/cmeta_aops_basic_tests/test_tool_swaks_perl.py`.
- **sync: a block another tool reads is left as it is.** A sync's `_desc.yaml` may carry a block (a mapping) that
  another tool reads from the same artifact - such as `replica:`, by which a site's replica finds the syncs it runs,
  with their tag. The sync refused it as an unknown field, before anything was done; now a block it does not know
  is left alone, and a plain word it does not know is still refused (most likely one of its own words mistyped).
  `task/sync/api_v1.py`; a test in `tests/cmeta_aops_basic_tests/test_sync_definitions.py`.
- **cx host archive: each step says its number, the check its share done and time left; `--check=no`.** A run names
  each step when it starts (`step 2 of 4: checking ...`): the stream, the check, and a copy and its read-back per
  further drive. The check of the new archive - read back to its end, through its lock when it is locked - now says
  every 10 s, from a thread of its own, the share of the archive's file it has read, the speed and the time left (it
  said only its entries before, and a large file inside kept it quiet). `--check=no` leaves that read-back out: the
  archive is recorded as not checked (`checked: false`, `not_checked` in its `.json`, in the run and in the answer) and
  the older archives of the host stay on every drive beside it, so an archive nobody read back never replaces one
  that was. The copies are still compared by their sha256. A machine that archives itself is given the word; a word
  other than yes or no is refused. The line after the stream says "checking it" only when it checks. `--verify=no` is
  the same word as `--check=no` (what the /backups page calls it, the common name in backup programs).
  `category/host/api/v1.py`, its README; four tests in `tests/cmeta_aops_basic_tests/test_host_archive.py`.
- **lock-file: a lock with no `--key` is for the default key to lock for, when the machine says one.** cMeta after 0.48.0
  keeps a key to lock for apart from who I am (`cx protection.key lock_for <key>`: `protection_lock_for` of the
  default config, as `alias,UID`) - a person's or a team's key, such as a team held by one's own key and a recovery
  key. A lock with no `--key` takes, in this order: `--identity` on the command, the key to lock for, who I am - and
  its warning says which ("the key to lock for on this machine, said by ..."). A team's key is locked for its holders
  and for the team itself, as with `--key=<team>`; a team without its public half, for its holders. The key is found
  by its UID: renamed since, it is the same key; another key that took its old alias is not. One that is no key of
  this machine refuses the lock and locks nothing - never for who I am instead. `cxt list-keys` shows it under
  `Default key to lock for:` with what it means here, marks its line, and `--key` alone offers it as `0)`; the answer
  of a lock with no `--key` gains `default_key` and `default_key_from`, that of `--action=keys` `lock_for` and
  `lock_for_from`. The default key of the listing is found by the UID its name carries. With an engine without it,
  or with none said, nothing changes. `task/lock-file/` (`task/list-keys/` shows it); four tests.
- **lock-file: a file locked for a team is sealed for the team itself too, so a holder given the team's key later
  opens it.** A team made by cMeta 0.48 or newer keeps its public half: `lock` writes, after each holder's box, one box
  for that half (`kind: team` in the description, with the fingerprint of the half), and locks for a team whose public
  half alone is on the machine (`cx protection.key team <team> --public=<half>` - a machine that holds no secret key);
  before, it refused there ("nobody could open it"). `unlock` and `describe` open through a person's own box first,
  else through the team's key the person holds on this machine (opened by `cx protection.key open`, no second
  passphrase) and say `through`; a file the engine sealed with `cx protection encode --for=<team>` opens too. A file
  of lock-file before is read as before, and lock-file 0.90.0 still opens a new file through a holder's box. With an
  engine before 0.48 nothing changes. `task/lock-file/`, `tests/cmeta_aops_basic_tests/test_host_archive.py`.

## 0.90.0
- **The default AI gateway and a project's gateway survive a rename of the gateway.** `cx ai.gateway default <alias>`
  writes `<alias>,<UID>` into `config::default` (`run_ai_gateway_name`, `run_ai_gateway_<harness>`), and run-ai
  records `run_ai_config.gateway` of a project the same way; both are found again by the UID (set-ai-gateway, `pick`,
  the next run of the project), so a gateway renamed since stays the default and the project's - before, every run
  that took the default said "cannot connect". A bare alias of before is read as before and written again as
  `<alias>,<UID>` when `cx ai.gateway default` next shows the default (`converted`); a gateway that is gone is an
  error as before, never another gateway that took its alias (`gone`). set-ai-gateway names the gateway as it is
  called today (`gateway`) and as it is kept (`gateway_ref`); `connect` returns the gateway's `uid`. `cx host archives`
  gives each row the host's `uid`, and for a part of an archive its host (`of`) and its `part`, for a page to keep
  instead of the row's name. `category/ai.gateway/`, `task/set-ai-gateway/`, `task/run-ai/`, `category/host/`; five
  tests (`test_ai_gateway_kept_by_uid.py`) and two changed.
- **lock-file: a key renamed since keeps its old name working.** `cx protection.key rename` keeps a key's UID; a
  name written before - `<alias of before>,<UID>` in `--key`, a host's `protect:`, `--identity` or the identity of
  the default config - names the same key now, found by the UID it carries (`keys_named()`); before, a lock said
  "no key ... on this machine" and an unlock "not one person's key on this machine (0 found)" while `cxt list-keys`
  showed the key under its new name. A name without a UID is never matched that way. `task/lock-file/`, two tests.
- **tool far: far2l on Linux and macOS.** `cx tool setup far` also finds `far2l`, the port of Far Manager to Linux and
  macOS, and reads its version (`FAR2L Version: 2.8.0-beta` -> 2.8.0); it installs it with the system's packages on
  Linux (`far2l`, with sudo: Debian 13 / Ubuntu 25.04 and later) and with Homebrew on macOS (`far2l-tty`: Homebrew's
  window version, the cask `far2l`, has been disabled since 2026-09-01 - it does not pass Gatekeeper). Checked on
  Ubuntu 26.04 (far2l 2.8.0) and macOS 27 (far2l-tty 2.9.1). `tool/far/`.
- **A tool for Far Manager.** `cx tool setup far` finds `Far.exe` on PATH or where its installer puts it
  (`Program Files\Far Manager`) and reads its version from `Far.exe -?`; on a Windows machine without it, it installs
  it with winget (`FarManager.FarManager`) - Windows asks for an administrator, the package installs for the whole
  machine. `--status` and `--upgrade` follow winget. `tool/far/`.
- **test-on-hosts: a round is an entry of each host's test place.** A new round runs in
  `~/cmeta-tests/<YYYYMMDD>/<HHMM>.test-on-hosts-<id>/` on a host (before: `~/cmeta-tests/test-on-hosts-<id>/`) with
  the record `cmeta-test.json` of the task test-session (`"type": "test-on-hosts"`, the commands as `why`, the AI run
  of `CMETA_AI_RUN`, a `round` block; its status stays `running` - `steps.txt` says how the round ended), so
  `cxt test-session --prune` and `--list` see it like every other test;
  `round.json` keeps the folder (`remote`), so peek, collect and remove find a round launched before where it is.
  This machine's part (`here`) goes into `<here_dir>/<YYYYMMDD>/<HHMM>.test-on-hosts-<id>`, `here_dir` falling back
  to `test_session.place` of the config `task`. `collect --files+=a --files+=b` takes the list (it was read as its
  own text and matched nothing). `task/test-on-hosts/`, `tests/cmeta_aops_basic_tests/test_test_on_hosts_rounds.py`.
- **test-session: `--convert --recent`** takes the folders changed today or yesterday too (a plain `--convert`
  leaves them: a session may be using them) - said by who knows that no session works in them; `cmeta_tests.py
  convert --recent` without cMeta. `task/test-session/`, `tests/cmeta_aops_basic_tests/test_test_place.py`.
- **The tests that seal a secret under a password are skipped on a Python without `hashlib.scrypt`.** Such a Python
  (Apple's Python 3.9 of Xcode, built on LibreSSL 2.8) cannot seal: the category `secret` refuses there with a clear
  message and writes nothing, as before - five tests expected a sealed value and failed. They are marked
  `needs_scrypt` now; the eight tests that seal nothing run there too. No code of the category changed.
  `tests/cmeta_aops_basic_tests/test_secret_generate_print_key.py`, `test_secret_sealed.py`.

## 0.89.0
- **The test place of a machine: one folder per test, the same on every machine, with a record that says what it
  is.** With `test_session.place` set in the config `task` (or `--place`), `test-session --start` makes
  `<place>/<YYYYMMDD>/<HHMM>.<type>/`, which is the sandbox and holds the record `cmeta-test.json`
  (`"format": "cmeta-test/1"`: what a record held before, and `why`, `for` - the AI run of `CMETA_AI_RUN` and
  `--for` cRefs -, `validated` and `went_wrong` lists, `status`, `keep`, `recorded_to`) and `cmeta-test.md`. The
  folder stays at the finish; `--prune` keeps `test_session.keep_days` (90) and at most
  `test_session.max_drive_percent` (30) of the drive - never an entry marked keep, of today or yesterday, running, of
  another shape or without its record - listing first, then asking (No by default; `--yes`, `--dry_run`), a line per
  removed entry in `cmeta-tests-pruned.jsonl`. `--record=<repository>` copies a finished session into the experiment
  `<YYYYMMDD>.test-session.<group>` there (large files and tools' folders named, not copied). `--where` says the
  place; `src/cmeta_tests.py` does the same without cMeta. A machine without a place works as before; sessions of the
  two artifacts are still found, listed and pruned (`--prune --old`). run-ai tells every harness the machine's place.
  `--convert` makes the folders of before entries (`<YYYYMMDD>-<topic>` -> `<YYYYMMDD>/<HHMM>.<topic>`, a folder
  without a date to the day and time it was made, each with a record of the status `converted`; an entry without a
  record gets one; never what changed today or yesterday, a file or a link), a line each in
  `cmeta-tests-converted.jsonl`; `--was=<an old name>` says where such a folder is now.
  `task/test-session/`, `task/run-ai/api_v1.py`, `.claude/skills/use-test-places/SKILL.md`,
  `tests/cmeta_aops_basic_tests/test_test_place.py`, a test in `test_run_ai_engine.py`.
- **lock-file: several files at once, the default key, `--key` alone, a line per file; the tasks unlock-file and
  list-keys.** A name with `*`, `?` or `[` is a pattern when no file has that name (Windows: the task expands it;
  elsewhere the shell does) - everything is checked before the first file is touched and an unlock asks ONE
  passphrase for all of them; a failure of one does not stop the others. A lock without `--key` is for the default
  key - who I am on this machine (`--identity`, `CMETA_PROTECTION_IDENTITY`, or `protection_identity` of the default
  config, written by `cx protection.key identity`) - and says so with a `WARNING:` line; `--key` alone offers the keys
  at the console (`0)` the default one). Each file is one line: after 3 s a bar redrawn in place (an unlock measures
  what it reads, so a stream shows it too), then the file's last word. The task's own lines carry no `cMeta info:`
  prefix. `cxt unlock-file <files>` is `lock-file --action=unlock`, `cxt list-keys` is `lock-file --action=keys` (the
  default key first, then one line per key). `task/lock-file/` (README, `_desc.yaml`, `api_v1.py`,
  `src/cmeta_lock_file.py`, tests), `task/unlock-file/`, `task/list-keys/`.
- **`cx host archive`: the parts of a host's archive.** `archive: parts: {<part>: {paths: [...], every: 1d, keep: 7}}`
  in a host record makes `<host>-<part>` an archive of its own - its folder and files on the drives, its runs, its row
  on /backups - with the host's connection and, for what the part does not say, the host's block (`to`, `protect`,
  `keep`, `every`, `level`, `on_host`); a part without paths is no part. A part is named exactly, never guessed.
  `category/host/api/v1.py`, `tests/cmeta_aops_basic_tests/test_host_archive.py`.
- **`cxt sync` and its list leave out the syncs of an archive repository** (`archive: true` in its `_cmr.yaml`): a
  retired sync is still run by its exact name. `task/sync/api_v1.py`.
- **`{{sys.executable}}` - the Python cMeta runs on - in a task's `uses`, and taken as it is.** A task may now say
  `tool_path: '{{sys.executable}}'` beside `name: python`: the task engine passes the word on as the command line
  does (it stopped with 'Missing key "sys.executable"'), and in a `set_env` it is that Python's path. The python
  tool takes that very Python, in a venv or not; a venv is made ON it only when the request asks for one
  (`with.venv`) - before, the default venv rejected a Python that is no venv and made one on another (a uv-managed)
  Python. A plain request is unchanged. `category/task/api/v2.py`, `tool/python/api_v1.py` and its README,
  `tests/cmeta_aops_basic_tests/test_python_this_python.py`.
- **`cx host archive` writes into `<drive>/cmeta-backup/<host>/`** (the owner: one way of writing names). A drive
  that has only the folder of before, `cmeta_backup`, keeps it: its archives are listed, restored and added to where
  they are; renamed by hand, nothing else changes (an archive and its `.json` do not name the folder). A drive with
  both is refused by a run and a restore with what to do; `cx host archives` lists both. `_archive_dir` in
  `category/host/api/v1.py`, `tests/cmeta_aops_basic_tests/test_host_archive.py`.

## 0.88.0
- **A release archive unpacks on a Python without tarfile's data filter.** `_unpack_tree`
  (`category/tool/api/common_release.py`) applied a folder member's own mode there: a folder without x (TarInfo's
  default 0o644) made every file after it unwritable - the macOS Python 3.9 of CI. A folder is now made as the data
  filter makes it, its mode not applied. `tests/cmeta_aops_basic_tests/test_tool_rar_unrar.py` plays such a Python.
- **upgrade-os reads the DKMS modules before an apt upgrade, says why after a failed one, and removes their packages
  first when asked (`--remove_dkms`); `cx host upgrade --complete` runs it until no reboot is asked.** A module that
  DKMS cannot build for a new kernel stops that kernel's package and the whole upgrade (a release upgrade did not
  happen so). The probe `dkms?` (no root, never a failure) names the modules, their packages and kernels; `dkms why?`,
  only after a failed step, names the modules missing for a kernel whose headers are there, the last build log and its
  errors, and what next (`dkms_missing`, `dkms_make_log`, `next`). `--remove_dkms` (apt, never by default) removes the
  packages owning a module's sources before `old kernels` / `configure`; a module added by hand is left. `--release`:
  `release_done`, a release upgrade that leaves the release as it was fails, and the reboot probe runs after "no new
  release is offered" too. A run in a terminal ends with `upgrade-os state: {...}` (JSON). `cx host upgrade` passes
  `--release`, `--old_kernels`, `--remove_dkms` on (with `--system`), and `--complete` (never by default) reboots the
  host and runs upgrade-os again while a run asks for a reboot - stopped by a failed run (never tried again), a reboot
  that changed nothing, or `--rounds` (5). `task/upgrade-os` README, `tests/cmeta_aops_basic_tests/test_upgrade_os.py`.
- **The clock guard lists the jump-host gate's lock age.** `category/host/files/gate.py` compares the wall clock with
  the time the file system wrote for another process's lock folder - allowed by the rule (a time written somewhere),
  missing from the guard's list since 2026-12-06 (`test_durations_use_the_monotonic_clock.py` failed on it).
- **upgrade-os `--old_kernels`: the kernel packages apt can no longer download are purged before a driver's module is
  built.** After a release upgrade the previous release's kernel and headers stayed while their compiler went, so
  DKMS failed on the old kernel and left the driver's package half configured. What is old is read (a versioned
  `linux-*` package that `apt-cache policy` finds only in dpkg's status), the running kernel's packages are never
  touched, nothing is removed when the running kernel is no package of the system; the step comes before
  `configure` (and, with `--release`, before the release step). Apt only; refused with `--check` and `--system=no`.
  `tests/cmeta_aops_basic_tests/test_upgrade_os.py` (+3).
- **task/library-caches (new): the cache folders of a run's GPU libraries away from the home.** flashinfer, Triton,
  TorchInductor, vLLM and CUDA's JIT compiler each have a variable for their cache folder, and a run on a shared
  network home left them there. `cx task run library-caches [--place=auto|cmeta|tmp|home]` sets them for the steps
  after it (`auto`: a cache entry of the task, or the temporary folder when cMeta's home is on a network file system -
  read from /proc/mounts, `mount` or the drive type); `show` lists each folder and its size; `clean` empties only the
  folders the task set (asked first, or `--yes`). The libraries, their variables and the network file systems are
  data in its `_desc.yaml`. `tests/cmeta_aops_basic_tests/test_library_caches.py` (11).
- **The README is short; two moved guides and SECURITY.md.** About 70 lines instead of 290: what the repository is,
  the first commands ("Try it" keeps its name), and a table of where everything is. Nothing is lost:
  `docs/cmeta-aops/first-commands.md` and `docs/cmeta-aops/status-and-goals.md` take the moved parts word for word;
  the docs index takes the core concepts and the rule of new files (no copyright line); `SECURITY.md` says how to
  report a vulnerability or a leaked secret (by e-mail, never a public issue); `llms.txt` and `CONTRIBUTING.md`
  name them and the optional development log. Documentation only.
- **Named syncs: a pair may say what it carries (`sensitivity:`), and a sensitive one is said, asked and kept one
  way.** The word takes cMeta's labels (public, general, confidential, highly-confidential, personal; another word is
  refused). Above general the pair is sensitive - a copy of what a site keeps for its people to a machine where a
  person works with it - and five rules hold: before every run, a dry run too, the sync says what the pair carries,
  from where to where, one way; at a console it asks `[y/N]`, No by default, and a quiet run or one with nobody to
  ask goes only with `--sensitive`; it never runs in another pair's `also:` chain; it is one way (copy or mirror);
  its destination is never inside a cMeta repository (not `repos:`, not a repository of this home or inside one, no
  `_cmr.yaml` above a local destination, not inside a host's repositories folder). A pair without the word is as
  before, and the word is not part of a pair's identity (no resync). `task/sync` README and
  `tests/cmeta_aops_basic_tests/test_sync_sensitive.py` (18).
- **Named syncs: an endpoint on a host may name the cx that serves its cMeta home (`cx:`).** After a run that
  changed a home's repositories the sync reindexes them on that side; on a host it took the home's own
  `.venv/bin/cx`, else the machine's `cx`. A home served by a Python of its own elsewhere - a site with its own
  environment beside its home - now says `cx: <its path>` in the endpoint, and that cx alone reindexes the home:
  an index written by another engine names that engine's internal categories, and a site that runs only its own
  engine's code then refuses them at its next start. A named cx that is not there is a warning of the run, never
  another engine. `task/sync` README and `tests/cmeta_aops_basic_tests/test_sync_run_summary.py`.
- **Development logs: the category `devlog` is here - from a private repository, with its UID.** The long text of a
  commit or the description of a pull request is kept as an entry of a log - an artifact of this category, in a
  cMeta repository of its owner's choice - and git gets a short message: one line about the change and a reference
  to the entry. `cx devlog commit <log> --title=... --text_file=...` makes the entry and gives the message for
  `git commit -s -F`; `cx devlog pr` does the same for the description of a pull request; `show` and `entries` read;
  `check` says, before a push, which of the commits not yet pushed are in the short form, and changes nothing;
  `bind` writes each commit's hash, or a pull request's number, into its entry. No git hook is installed anywhere:
  a commit made without the command is an ordinary commit. The form of the short message is a setting - the log's
  own `message:` block, else the config artifact `devlog` of the machine, else what is built in; the keys are
  described in the category's `_desc.yaml`. Entries are only added, each in a folder of its own name, so two
  machines never write the same file and a sync that carries files carries a log. Standard library and PyYAML only.
  Nothing changed but the metadata (no copyright line; a generator record without the identifiers of the run).
  Tests: `category/devlog/tests` (16).
- **cMeta for AI harnesses and programs: the category `mcp` and its first server, `mcp::cmeta`, are here - from the
  private extension cmeta-aops-ext, with their UIDs.** One set of read actions over the artifacts of a cMeta home
  (`whoami`, `repositories`, `categories`, `search`, `artifacts`, `get`, `files`, `file`, `graph`, `records`) behind
  three doors: MCP over stdio (`cx mcp serve`: what a harness starts as its own child program - no port, nothing
  listens), MCP over HTTP (the command `message`, for a site that answers at its own `/mcp` address) and plain calls
  (`cx mcp tools`, `cx mcp call <action>`). Read-only. The actions read through the engine's browse category, inside
  the scope of their caller (cMeta 0.44) and under the ceiling of the door: the highest label that door serves,
  whoever asks. Both protocol eras are answered, the revision 2026-07-28 and the ones with an `initialize` handshake.
  An artifact of the category describes a server: `mcp::cmeta` is this cMeta itself - its guide, its tools, the
  highest label a plain session reads (`general`) and a small skill; `cx mcp connect` / `status` / `disconnect`
  register it in the harnesses found on a machine (Claude Code, Codex, OpenCode, OpenClaw: each by its own way,
  declared per version in the category's `_desc.yaml`), prove it by starting it, and install nothing. A prototype:
  write actions, tools declared by other categories and the check of the harness ways on Linux and macOS are not
  there yet (the category's README). Nothing changed but the metadata (no copyright line; a generator record
  without the identifiers of the run), a few words of its texts, and one test, which now asks cMeta for the
  repository that holds the category instead of naming it. Tests: `category/mcp/tests` (53).
- **Pi is a harness of run-ai out of the box: task/run-pi and tool/pi are here, and with them tool/posix-base and
  tool/lib-archive - four more artifacts from a private extension (cmeta-aops-ext2), with their UIDs.** `run-pi` runs
  Pi (https://pi.dev, MIT: a minimal terminal coding agent) on a prompt, headless (`pi -p`, the prompt on stdin) or
  interactive, on Pi's own logins or through a cMeta AI gateway, whose providers it registers for that run alone, and
  records the output, the session and the token statistics; `pi` installs Pi's npm package into the tool's cache entry
  with cMeta's Node.js - nothing in the system - and, on Windows, sets up Git for Windows with it (Pi runs its bash
  tool through Git Bash). `cxt run-ai --harness=pi` needed a plugged repository for both until now. run-ai's table of
  harnesses, the fallback of a task that declares nothing, has Pi's entry (`run-pi,e09024944b584215`,
  `pi,b9da93b6b4094df3`), as for every harness whose task and tool are here; `cx task harnesses` lists Pi from the
  declaration of its task, as before. `posix-base` - the base programs of a POSIX system a cMeta script relies on
  (bash, sudo, the coreutils, procps, sed, grep, awk ...): checked, never installed, the path of each and what is
  missing reported, so that a script sent to a host never stops half way at "command not found"; `lib-archive` -
  libarchive.so.13, found in the system or installed from the distribution's package (AWS's Neuron compiler links
  against it). Nothing of the four changed but their metadata: no copyright line (this repository's COPYRIGHT
  applies) and a generator record without the identifiers of the run that made the artifact - `task/check-secret`,
  which came the same day, gets the same record. Tests: `task/run-pi/tests` (42), `test_run_ai_pi.py`,
  `test_run_ai_context.py`; the basic suite (4,306).
- **Four artifacts from the private extension cmeta-aops-ext, with their UIDs: tool/temporal, tool/grafana-alloy,
  tool/sushy-tools and task/check-secret.** `temporal` - Temporal's CLI (MIT) from its GitHub release, checked against
  the release's checksums, which also runs a whole development server on one machine; `grafana-alloy` - Grafana Alloy
  (Apache-2.0), the OpenTelemetry collector a node runs, any release from GitHub, checked against its SHA256SUMS;
  `sushy-tools` - OpenStack's Redfish emulator (Apache-2.0) in a Python environment of its own: fake management
  controllers of servers for provisioning tests (Linux, macOS); `check-secret` - whether the key of a cMeta secret works
  and what it may do, asked of its service in cMeta's own process (Hugging Face: the account, the permissions, each gated
  model; NGC: the key and the registry nvcr.io), the value never printed or on a command line. Nothing of them changed
  but their metadata: no copyright line (this repository's COPYRIGHT applies), and the temporal tool no longer names a
  task that was never written. Tests: `task/check-secret/tests` (5); the guard and metadata tests (1,351).
- **cx host sync: a folder the host's blacklist keeps on one side is never moved aside.** After a two-way run, the
  folders it emptied of every file it carries are moved aside, with the files the sync leaves out that hold them
  (SQLite side files, __pycache__/ ...). When a host's blacklist gained an area (`- some/area/**`) and the area was
  then removed on the host by hand, the next run took it for a folder it had emptied and moved it aside on THIS
  machine too, where it was kept on purpose - a whole organisation's folders, more than a gigabyte, went into the
  run's sync-backup artifact. Now the blacklist's own lines (the host's or a named sync's, not the junk of the default
  blacklist) name areas each side keeps: a folder they leave out whole - any file in it, at any depth - stays, and so
  does a folder that holds one; the junk-held folders go as before. Tests: `test_host_sync_leftovers.py`.
- **run-vllm-server: an image that starts no program of its own gets vLLM's serve command in front.** vLLM's images
  start `vllm serve` and the task hands them the server's words alone; AMD's vLLM images (`rocm/vllm`) have no
  entrypoint, so docker took `--model` for the program to start and the server never came up. The task now asks
  docker how the image starts (`Config.Entrypoint`, the image pulled first when it is not here): none - the
  `serve_command` of its `_desc.yaml` (`[vllm, serve]`) goes in front, and the start says so; an entrypoint of any
  kind, or no answer - as before. Tests: `test_run_vllm_server_gpus.py`.
- **tool/pip: the ROCm line of PyTorch's wheels is read from PyTorch's index, never left out.** A request for torch
  (torchvision ...) on `rocm` that names no line compared the machine's ROCm with a fixed list (7.2 ... 6.3). A
  machine whose number was older than every line - a distribution's `rocm-smi` 6.1.2 on an Instinct node with a
  newer driver - added no index, and pip installed PyPI's torch for CUDA without a word; the run then went on the
  CPU. And a torch the list's lines did not carry (2.15.0: rocm10.0 and rocm7.14 only) could not be had. Now the
  page of the package on PyTorch's index (it lists the wheels of every line) gives the lines that have the package -
  the version asked - for this Python (its tags, free-threaded too) on this machine; of them the newest not newer
  than the machine's ROCm is taken, as before, else the newest (PyTorch's ROCm wheels carry their own ROCm runtime and
  need the kernel's driver alone) - and the choice is said. No line with such a wheel, or an index that cannot be
  read: an error that says the lines there are and how to go on (`--use.pip-torch.with.ver=<line>`,
  `--with.rocm_source=amd`). A line that is named, an index of one's own, the installed torch's line: as before.
  `--with.rocm_lines=10.0,7.2` limits the lines a run may take. Tests: `test_pip_torch_wheel_line.py`.
- **setup: a range's version chosen goes into the request's words.** A range (`">=3.12"`) gets one version, chosen
  by cMeta, but a tool's own install steps still read the range from the request's words: tool/python handed it to
  the venv task, uv chose another Python, and the first run in a new home stopped with "version ... not found".
  `upgrade.use_version_in_words` now puts the version chosen (or fallen back to) into the words before the install,
  only when they still say what was asked. `tests/cmeta_aops_basic_tests/test_setup_range_in_words.py` (2).
- **host: a public address may say which answers are right (`server: public_expected_status`).** A site behind a
  sign-in proxy answers 401 to a request without a sign-in; `cx host status` read it as `http 401`. With the key -
  one status or a list - those answers and only those read `works` (a 200 too reads `http 200` if it is not listed);
  the row keeps `http_status`. A server without the key is checked as before; `expected_status` stays the check on
  the host itself. `tests/cmeta_aops_basic_tests/test_host_public_urls.py`.
- **upgrade-os `--release`: the next release of Ubuntu with do-release-upgrade, detached and followed.**
  `--release` (or `=lts`) the next LTS, `--release=normal` the next release; the release is first brought up to date
  (a reboot due stops the run there, or reboots with `--reboot`), then `do-release-upgrade -f
  DistUpgradeViewNonInteractive` runs in a session of its own (setsid + nohup, its log in /var/log, its pid and exit
  code in /run) so that a dropped ssh does not stop it; the task follows it, and a second run follows the same run.
  No new release offered: said, not a failure. Ubuntu only; not with `--check`. `test_upgrade_os.py` (+5), the
  README's "The next release".
- **host: a gate for the connections through a jump host; why a login failed; `cx host wait`; screens without
  cMeta.** `access: gate:` in a jump host's record (gap, per_minute, max_wait) paces cMeta's new connections through
  it (`files/gate.py` before the jump's ssh in the ProxyCommand, one lock for every cx process of the machine) - an
  access machine had shut out a burst of logins for ten minutes. A status of many hosts behind one jump asks the
  jump's status once; a failed login keeps ssh's own last line (`why`). `cx host wait <host> --until="<condition>"`
  loops on the host itself (one login, retried when lost; exit 3 at the timeout). `cx host screens` on a host without
  cMeta lists the system Screen's sessions, or says neither is there (exit 2). `tests/test_gate.py`,
  `tests/test_host_wait.py`, `tests/test_screens_without_cx.py`, `test_jump_host.py` (+3).
- **CUDA on a Jetson; setup installs one version for a range; build-pytorch asks for its CMake.** tool/cuda reads a
  driver without nvidia-smi from its CUDA library and the Jetson Linux release and SoC from the system (`tegra`);
  tool/nvcc takes NVIDIA's linux-aarch64 archives for a Jetson and knows, as data, which CUDA versions each Jetson
  Linux runs (with cuda_compat), refusing the others with the reason; tool/lib-cuda prefers cuda_compat's libraries;
  targets name their device files (`devices:`) and detect-targets says which refuse the user and what to do;
  tool/pip-torch stops a CUDA run on a Jetson before installing server wheels and names NVIDIA's wheels and the other
  ways. task/setup installs ONE version for a range (the tool's default when in it, else the newest listed, the
  choice said). program/build-pytorch takes the CMake each PyTorch release asks for (data). `test_jetson_cuda.py`
  (new), `test_build_components.py`, `test_tool_versions.py`.
- **host: a command whose output is captured gets no input.** On Windows, two `ssh.exe` at once that read one
  console do not end when their remote commands have ended. A server that runs in a console window (the cserver)
  handed that console to every command the host category started with captured output - `cx host run --capture`,
  the start and stop lines of a project's server, `autostart` - so a page that asked several hosts at once saw
  each command run to its time limit: a server's stop "did not return" although it had stopped, and its start was
  never tried. Such a command now gets the null device as its input, as the status checks already had. A command
  that names its input in its own text (a script for the host's shell, an archive) keeps it; a command at a
  terminal is unchanged. Tests: `test_host_captured_command_has_no_input.py`.
- **host: `access: jump:` - a host reached through another ssh host.** A bastion that lets no shell in (a
  testbed's access machine answers every login with "use ssh -J") is named by the host's record; every command that
  builds its ssh from the host (run, ssh, probe, push, sync) goes through a `ProxyCommand` made from the jump host's
  own record (its key resolved here, its user, port and options) - `ssh -J` gives the jump no key. Its status: the
  jump's first, then a login through it. Refused with the reason: a jump not found, not ssh, with a jump of its own,
  or a path that needs quotes. `tests/test_jump_host.py` (4).
- **tool/cuda: the versions of a driver whose nvidia-smi has no `--version`.** NVIDIA driver 535 does not know the
  option, so the detection read nothing and a run on `cuda` stopped with "no NVIDIA GPU". The detection now falls
  back to nvidia-smi's plain table, and the driver's and CUDA's versions are read from its header line
  (`header_versions`); a driver that has `--version` is read as before. Tests: `test_cuda_smi_header.py`.
- **tool/gcc-cpp: the C++ compiler of the run's own gcc.** On Debian and Ubuntu a version range for g++ installed
  the newest `g++-<major>` package of the range. On a system with gcc 15 and no g++, a request for `<17` therefore
  installed g++-16, which is not the C++ compiler of that gcc - and the tool, which looks for g++ beside the run's
  gcc, then found none ("failed to setup tool gcc-cpp"). Now the package of the gcc's own major is taken when that
  gcc is in the range asked (`g++-15`), and a plain `gcc` is also matched with the `g++-<its major>` beside it. A
  range the run's gcc is not in (`<12` for nvcc with an older CUDA) installs the newest package of the range, as
  before. Tests: `test_gcc_versioned_packages.py`.
- **task/fix-ssh-key-permissions: `--owner_only` for a folder.** The folder itself is made its owner's alone, and
  so what is made in it afterwards: on Linux and macOS no group or other bits, on Windows the rules of a private
  key passed on to what is inside. For a folder of private files that are no ssh keys (the state of a server): on
  Windows a new file takes the rights of the folder above it, which often let every account of the machine read
  it. Without the switch nothing changes. Tests: `test_fix_ssh_key_permissions.py`.
- **cx host archive: `protect: <key>` - an archive locked for the holders of a key as it arrives.** With
  `protect:` in a host's `archive:` block (or `--protect=<key>`) the stream is sealed on this machine while it comes
  in, for a person's key or for every holder of a team's key of `cx protection.key`:
  `<host>-<when>.tar.zst.locked`. Nothing plain is written here and nothing is asked - the holders' public halves
  are enough - so an unattended run locks its archive. The read-back check goes through the lock while the key of
  that one archive is in memory; copies, pruning, listings and incremental chains work as before (a chain is of
  one kind; a locked chain's snapshot, which lists every name of the host, stays in this machine's state, never
  on a drive; the `.json` beside a locked archive names no file of the host). `cx host restore --archive` and
  `cx task run untar --chain` open a locked chain with a holder's own key and one passphrase, each part opened
  piece by piece and handed on, never written plain; a part whose key is not the one this machine recorded for
  that name is refused. Without `protect:` nothing changes. Tests: `test_host_archive.py`.
- **task/lock-file.** A file or a folder locked for the holders of a key (`cx task run lock-file <file>
  --key=<a person's or a team's key>`), with no passphrase to lock and one to unlock; `--action=keys` lists what
  something can be locked for on this machine, a locked file says what it holds and whether a key here opens it.
  One file (`<name>.locked`: a short description, then the content in the form of `cx protection`); the plain one
  goes only after the locked file was read back whole. Its module also locks a stream as it comes and opens a
  chain of locked files with one passphrase - what `cx host archive` uses. cMeta 0.46 or newer with libsodium.
- **A declared server with a certificate of its own: `server: ca`.** A project's server that answers over https
  with a certificate no authority signed (a site behind a proxy that pins its key) read `down` in `cx host status`,
  though it was up: the check on the host trusts the host's authorities alone. Such a server now names its
  certificate - `ca: <file on the host>` beside `url` - and the check trusts that file, and nothing else, for that
  server. A file that cannot be read as a certificate reads `ca file unreadable`; without `ca`, and for an http
  address, nothing changes. Tests: `test_host_server_check.py` (the check as a host runs it, which had no test).
- **cx host push / pull: a container that another machine carries.** It was refused ("push to that machine, then
  copy there"), so a `test-on-hosts` round could not use a container of another machine. The copy is now one stream
  through that machine: the engine's own `cp -` there reads a tar archive from its input (a push) or writes one to
  its output (a pull) and the connection carries it - nothing is written on the machine in between. The paths, the
  folder and the file forms, `--files` and the owner of what lands are those of a container of this machine; a push
  keeps a file's mode (from Windows every entry may be run, as the engine's own client does there), a pull brings
  plain files and folders and counts what it leaves out (links). For a container (docker, podman) on a machine with
  a POSIX login shell: a WSL instance of another machine, a carrier with a Windows shell and a path that holds a
  quote, `$`, `%`, `^` or a backquote are refused in plain words. Tests: `test_host_copy_carried.py`.
- **tool/tensorboard.** TensorBoard, the viewer of the event files a training writes (scalars, histograms, images,
  text), as the pinned PyPI package in a Python environment of its own (`common_pyvenv`); it runs without
  TensorFlow. `cx tool run tensorboard -- --logdir <folder of event files>`.
- **tool/pip-torchvision: the pair is what the releases say when the numbering's is not released.** torch 2.15.0
  came with torchvision 0.29.2 (whose metadata says `torch>=2.14.0`), not with the 0.30.0 that PyTorch's numbering
  gives, so a torch step followed by a torchvision step asked pip for a version that does not exist. For a released
  torch (`2.15.0`, `2.15.0+cu132`, `2.15.0+cpu`) the tool now asks PyPI which releases there are: the numbering's
  pair when it is among them (nothing else is asked), else the newest release whose own requirement admits the
  installed torch - said in an INFO line; when PyPI cannot be read or no release says it takes this torch, the
  numbering as before. A source build, a pre-release and AMD's wheels keep their own ways. Tests:
  `test_pip_torchvision.py`.
- **tool/fail2ban.** fail2ban, the service that shuts an address out for a while after repeated failed logins, as
  the package of the system (apt, dnf, zypper, pacman, apk; Homebrew on macOS; not for Windows):
  `cx tool setup fail2ban --install` detects or installs it - its client `fail2ban-client` is what is found - and,
  on a Linux with systemd, enables and starts the service. No version is pinned: a package manager installs the
  one it carries.
- **A target's tool caches in the cMeta home (`tool_caches:`).** A target names the caches its tools keep outside
  cMeta (`env`: the variable that places the cache, `folder`, and `failed`: the tool's record of a failure -
  `{file, in, unless}`); task/target gives each a folder of the target's cache entry (listed and removed with it)
  and, before each run, puts aside the failure records a tool would replay instead of trying again (renamed
  `<file>.failed-<time>`). A variable the user has set wins; a target without a cache entry leaves the tools their
  own places. The first user: AWS's Neuron plugin, which kept a failed compilation in /var/tmp and repeated it after
  its cause was gone. Tests: `test_target_tool_caches.py`.
- **tool/python: `path_libpython`.** The folder of the base interpreter's shared libpython when the interpreter keeps
  one in its own lib folder (uv's Pythons are linked statically and keep `libpython3.x.so.1.0` there, out of the
  loader's path), '' otherwise: a program whose wheels link against libpython (torch-xla) says
  `+LD_LIBRARY_PATH: ['{{global.python.path_libpython|}}']`. Tests: `test_python_libpython_folder.py`.
- **tool/opencl: a reused entry asks OpenCL again.** What OpenCL lists depends on the runtimes of the machine now and
  on the environment of the run (an ICD a step before exported), so the platforms and devices of a reused entry are
  probed again on every use (`finish_dynamic_result`; the entry's own stay when the library cannot be read). An entry
  made before AMD's runtime was exported kept "no platform", and the opencl target failed until it was removed.
- **target--opencl: detect-targets counts an AMD GPU of the kernel's ROCm interface on x86_64**, as it counts an Intel
  GPU: `amd_gpu_runtime` brings AMD's runtime (the ROCm the rocm target uses); `--compute=auto` takes opencl only for a
  program that supports no rocm. Tests: `test_amd_opencl_runtime.py`.
- **OpenCL on an AMD GPU without a system OpenCL runtime.** `target--opencl` sets up AMD's OpenCL runtime of AMD's
  Python distribution of ROCm (`amd_gpu_runtime`: tool/rocm 10 or newer, without root) on Linux x86_64 when an
  amdgpu GPU has no `/etc/OpenCL/vendors/amdocl*.icd` (a distribution's partial ROCm brings none); tool/rocm finds
  the runtime of an installation in AMD's layouts (`features.opencl`) and, set up with `--with.opencl`, exports a
  folder of ICD files beside it in OCL_ICD_VENDORS - the runtime and copies of the system's ICDs (Ubuntu's ocl-icd
  ignored OCL_ICD_FILENAMES without /etc/OpenCL/vendors) - and its libraries on LD_LIBRARY_PATH.
  `--use.target--opencl.skip_amd_runtime` skips it. Tests:
  `test_amd_opencl_runtime.py`.
- **`pip jax` on an AMD GPU without /opt/rocm: `jax[rocm10-device-<gfx>]`.** `rocm7-local` loads an AMD ROCm 7 from
  /opt/rocm and is kept there; elsewhere (AMD's Python distribution of ROCm 10, a distribution's partial ROCm) JAX's
  own ROCm 10 extra of the GPU family, with AMD's index added for the ROCm libraries it pulls
  (`--with.rocm_channel`). Tests: `test_pip_jax_rocm10.py`.
- **`pip vllm` on an AMD GPU family its ROCm wheels lack.** tool/pip-vllm shows the ROCm runtime the family they run
  as (`rocm_runs_as:` of its `_desc.yaml`, only pairings seen to work: gfx1152 as gfx1151) through
  HSA_OVERRIDE_GFX_VERSION, also when its entry is reused; the user's own override wins, `--with.gfx_override=no`
  sets none. task/setup now calls `finish_dynamic_result` of a package's own tool (as `init2`, `check_params2`).
  Tests: `test_pip_vllm_rocm_runs_as.py`.
- **program/test-ollama: a GPU run is a run on that GPU.** On an integrated GPU Ollama computed on the CPU and the
  runs on `rocm` and `vulkan` said ok: its ROCm build had no rocBLAS for the GPU family and its Vulkan path drops an
  integrated GPU unless `OLLAMA_IGPU_ENABLE` is set. The program now sets it for a GPU target (the GPU was asked
  for), and fails when the model stays on the CPU (`size_vram` 0) or when the library of the target is not one
  Ollama computes with (its "inference compute" lines) - with Ollama's own "dropping ..." reasons. An Ollama that
  prints no such lines is not refused. Tests: `test_ollama_gpu_or_cpu.py`.
- **task/set-wsl-network: the mode in use read from wslinfo's own line.** `wsl.exe` enters the caller's folder first and
  says so when that folder is gone for WSL (a USB drive that dropped out and came back: "chdir(/mnt/x/...) failed 19");
  that line was taken for the networking mode, and make-slurm-cluster stopped with "WSL is not in mirrored mode". Only a
  line that is a mode counts now (`mode_in_use_of`), `wsl.exe` starts in the home folder, and a mode that cannot be read
  is `?` with what WSL said (`mode_error`, a warning on the console). Tests: `test_set_wsl_network.py`.
- **tool/aocc, tool/aocc-cpp: AOCC's archiver.** A program whose build makes a static library (lib-xopenme, which the
  nmm test programs link) stopped with AOCC at "tool_lib is not specified in compiler.features.paths": both tools now
  give `llvm-ar` of the installation (else its `ar`) as tool/clang does - tool/aocc-cpp gets an `api_v1.py` of its own
  for it. Tests: `test_tool_aocc_archiver.py`.
- **task/run-llama-cpp-server: `--compute=vulkan` and `--compute=rocm`.** The server of an AMD (or any Vulkan) GPU:
  tool/llama-cpp already takes the Vulkan and ROCm release builds for these targets, only the server's values did not.
- **tool/rocm: a distribution's ROCm known by its release.** A ROCm from a distribution's packages (Ubuntu 26.04's
  ROCm 7.1.1: no `.info`, amd-smi says "ROCm version: N/A") was known by rocm-smi's own version, `4.0.0+unknown` -
  what every run summary showed, and what pinned AMD's MIGraphX wheels to a release that does not exist. After the
  installation's own words, the release is now what the package manager that installed the program records (dpkg,
  then rpm: `package_release` in `api_v1.py`, run without a shell); a rocm-smi no package owns keeps its own version,
  as before. Tests: `test_tool_rocm_release.py`.
- **A version a setup falls back to is taken from its cache entry.** When the version a word chose ("latest",
  "known") cannot be installed and setup falls back to the other one, an entry that holds exactly that version is
  detected again - no new download and no new copy at every run (FastFlowLM's "latest" was a release tool/flm did not
  know, and its pinned release went into a new entry at each run). `cached_installation` in `task/setup/upgrade.py`;
  tests: `test_setup_fallback_reuse.py`.
- **tool/flm: FastFlowLM 1.0.14** (2026-11-25), with the digests GitHub publishes for its Linux and Windows archives:
  `--version=latest` takes it again.
- **target--rocm: `gfx_first`**, the GPU family of GPU 0 as one word a `_desc.yaml` can name
  (`{{global.target.features.rocm.gfx_first}}`: AMD's pip extras `device-<gfx>`), beside the list `gfx`.
- **task/run-vllm-server: found by a benchmark client.** The tag `llm-server` and the block `llm_server:` - the
  frameworks it serves in InferenceX's words (`vllm`), the GPUs, the API, the word of the image, the port, its form
  (`disagg: false`, `multinode: false`: aggregated on one node) and its parts (`roles: [all]`) - so a client finds
  the server task of a configuration in the graph, never in a table.
- **tool/unrar (new) and an install for tool/rar: RARLAB's command-line UnRAR (freeware) and RAR (shareware).** An
  installed copy is found first - PATH, and on Windows the folders of WinRAR (`extra_paths` for `rar`, `unrar` and
  `winrar`): an installed WinRAR is used as it is, its folder and licence never written to. Else RARLAB's package
  of the system goes into the tool's cache entry: `rarlinux-x64`, `rarmacos-arm`, `rarmacos-x64` (`rar` and `unrar`
  with the licence), on Windows x64 the WinRAR package, from which 7-Zip takes `UnRAR.exe`, `Rar.exe` and
  `License.txt` without running it. RARLAB publishes no checksums: the SHA-256 of each file is pinned in tool/rar's
  `release:` block (7.23) and checked at every install; tool/unrar takes the package, version and pins from there.
  `cx tool check-updates rar` reads the newest version from RARLAB's download page. Linux arm64 (no RARLAB package):
  `unrar` from the distribution (sudo). The helper is `install_rarlab` of `category/tool/api/common_release.py`.
- **The target tpu: Google Cloud TPUs found on a TPU VM.** `task/target--tpu` is no longer a placeholder
  that fails: its probe (`probe.py`, `{script: probe.py}`) counts the TPU chips on the PCI bus as JAX counts them - the
  functions ending in `.0` with Google's vendor id and a TPU device id (gVNIC and NVMe disks share the vendor), each
  generation by its id (v4, v5e, v5p, v6e, TPU7x ...; the table `tpu_pci` in its `_desc.yaml`, from JAX's
  `hardware_utils.py`) - from files of `/sys` only, so `cx task run detect-targets` and `--compute=auto` name a TPU
  where there is one. Nothing is set up for the system: libtpu comes with the framework a program installs. Its
  `support.status` is `supported` (checked on Cloud TPU VMs with v6e chips: `detect-targets` names them, JAX runs on them); `cloud_accelerators:` says which accelerators of a cloud it is. Tests: `test_target_tpu_probe.py`.
- **`pip jax` on a TPU: `jax[tpu]`.** `tool/pip-jax` picks the extra `tpu` for the target tpu (Linux only; JAX's install
  page no longer needs a `-f` link), beside cuda13 / cuda12, rocm7-local, oneapi and Metal.
- **`cx host sync` / `push` to a host never probed: no folder named `~`.** With no `repos_path` declared and no cMeta
  home known, the default `~/CMETA/repos` went to rclone's sftp as it was; sftp does not expand `~`, so the files landed
  in `<home>/~/CMETA/repos/...` and the repository was then registered empty. A remote path now goes to sftp without its
  leading `~/` (sftp's paths without a leading `/` start at the login's home). Test: `category/host/tests/test_sftp_path.py`.
- **A container instance on a TPU VM gets the TPU: `--on=docker --compute=tpu`.** The target tpu says
  `instance_overlay: [docker, podman]`, and the ubuntu template has the compute overlay `tpu`: the VFIO device files
  of the chips (`--device /dev/vfio`), locked memory without limit, and where Google's control agent of the VM listens,
  by the engine's name for the machine (`VBAR_CONTROL_SERVICE_URL=host.docker.internal:8353`) - the same image, since
  libtpu comes with the framework a program installs. Checked with docker on a Cloud TPU VM (a JAX program run with
  `--compute=tpu --on=docker`); podman takes the same words and was not checked there. Tests:
  `test_targets_from_the_graph.py`.

## 0.87.0
- **Secrets: a value that cMeta makes, shown once when asked.** `cx secret store <alias> --generate` writes a new
  random 256-bit value instead of asking for one (owner-only, or sealed with `--password_protected`; a plain generated
  value needs no terminal), and `--print_key` shows a generated value once and returns it in the answer - for a key
  that must be backed up elsewhere, as the master key of an encryption tool. `cx secret generate <alias> --print_key`
  does the same for a token secret that names its file. A typed value is never shown: `--print_key` without
  `--generate` is refused. `cx secret add` (and `create`) takes these words beside every word of the common `add`
  and makes the artifact and its value in one step; with none of them it is the common `add`, and a request that
  needs a person at a terminal is refused before the artifact is made. `category/secret/README.md` says when a
  value should be shown. Tests: `test_secret_generate_print_key.py`.
- **Secrets: an add that does not end well leaves nothing behind; a value from a variable of the caller.** `cx secret
  add` with a value (`--password_protected`, `--store`, `--generate`) removes the artifact it made when the value step
  does not end well - cancelled at the prompt, Ctrl-C, two passwords that differ - so the next add of the name works
  (before, an empty artifact stayed and the next add was refused). `--value_env=<NAME>` (store and add) takes the value
  from that environment variable of the calling process: a tool that has the value in hand, checked already, keeps it
  without asking again, and only the name is on a command line. The prompts say what they ask for (the value to keep,
  then a password of your own that protects it).
- **libsodium for programs: `tool/lib-sodium` and `tool/lib-sodium-android`.** `cx tool setup lib-sodium` puts
  upstream's pinned release into the tool's own cache entry the same way on Linux, macOS and Windows, checked against
  the SHA-256 pinned in its `_desc.yaml`, with the static and the shared library side by side: on Linux and macOS the
  source release built with its own configure and make and the C compiler of cMeta, then upstream's test suite
  (`--with.check-` skips it); on Windows upstream's build for MSVC, which clang links too (the oldest toolset of the
  package unless `--with.toolset` names one). Nothing goes into the system and no package manager is asked; a
  libsodium that is already there is used only when its header is named (`--tool_path=<prefix>/include/sodium.h`).
  One entry per version serves a dynamic build (the shared library, its folder on the run-time path) and a static one
  (the static library by its path, with what it needs). `lib-sodium-android` builds the same release for the ABI of
  the attached Android device with the NDK's clang - on a Windows, Linux or macOS host - from what upstream's
  configure decides for Android written as data (`build:` in its `_desc.yaml`), for the lowest API level so that one
  entry serves every device of the ABI, and runs upstream's test suite on the device; `--with.abi=<ABI>` builds
  without a device. A new version of either is an edit of the `release:` block. `fetch_pinned`
  (`category/tool/api/common_release.py`) is the shared part: one file of a release whose addresses, names and
  SHA-256 are data in a tool's `_desc.yaml`, with mirrors. Tests: `test_tool_lib_sodium.py`.
- **A static link on Linux gets the static C library: `tool/libc-static`.** Fedora, the RHEL family, Amazon Linux,
  Azure Linux and openSUSE keep `libc.a` in a package that is not installed by default, and a static link stopped
  there with `ld: cannot find -lc`. The tool asks the C compiler of the run where its `libc.a` is
  (`-print-file-name`) and installs the distribution's package when there is none (`glibc-static`,
  `glibc-devel-static`; on Rocky Linux, AlmaLinux and CentOS Stream from the CRB repository, enabled for that one
  install). Nothing is added to the link. A program that links statically on Linux sets it up before its compile
  (`tool/libc-static/README.md` has the step).
- **A sync says when it brought one artifact in twice.** After a two-way `cx host sync` and after a named sync, the
  reindex of this machine lists every artifact UID that is now in two folders (`duplicates` of `cx repo reindex`, a cMeta
  after 0.45.6; an older engine lists none and nothing changes): the folder that is in the index, the one left out, and
  what to do. A folder moved to another repository on one machine and brought back by a sync entered unseen before,
  and stopped the next full reindex. `cx host sync` also passes on such lines of the host's own reindex. Test:
  `test_sync_says_duplicate_uids.py`.

## 0.86.0
- **Which targets a machine has: `task/detect-targets` and `--compute=auto`.** Each target task declares a cheap probe
  beside its `support:` block (`probe:` in its `_desc.yaml`: files and device classes per OS - the NVIDIA driver's
  /proc file, an AMD GPU in the kernel's ROCm interface with its gfx, an Intel GPU by its PCI vendor and driver, an
  NPU in /dev/accel by its driver, Windows' display and compute-accelerator devices by vendor, Apple silicon); the
  task asks them in well under a second, nothing installed, and keeps the findings in `state::local:detect-targets`
  with a fingerprint (the OS, the kernel, the devices, the driver versions). A changed fingerprint means the targets
  are detected again and what changed is said; `--redetect` asks again, `--full` also runs the target tasks of the
  targets found. `cx program run <program> --compute=auto` takes the target the machine has and the program supports
  when there is one accelerator kind; with two it stops and lists the command lines (never a guess); with none, the
  CPU. `cx program targets <program> --detect [--only=gpu]` says what a program can run on here. A target without a
  probe is listed as such. A run without `--compute` is unchanged (the CPU, nothing probed).
  The portable interfaces and Android have probes too: `opencl` and `vulkan` (Linux: a GPU and the file its driver
  gives the loader - a distribution installs the Vulkan manifests of every Mesa driver, so a manifest alone says
  nothing; Windows: a present display device whose driver names its OpenCL library or its Vulkan manifest in its
  driver key, where the Khronos loaders read them; macOS: the system's OpenCL framework, MoltenVK's manifest),
  `openvino` (an Intel CPU, GPU or NPU) and the four Android targets (the devices that the adb server of the machine
  lists as ready, asked on the server's socket: nothing is started). `--compute=auto` takes an accelerator of the
  machine itself first (cuda, rocm, xpu, metal, an NPU); a portable interface over its devices (`auto: portable` in the
  target's description) only when the program supports none of those; and never by itself a target that is another
  device driven from the machine (`support.device_os`: an attached tablet is listed with its command line). A probe
  may combine checks (`all:` / `any:`). The iOS targets have no probe yet.
  **A target is an artifact of any repository, a private one too**: `--compute=<name>`, `cx program targets`,
  `detect-targets` and `--compute=auto` find the targets by their alias among the repositories plugged in, so a
  backend that must not be public is a `task/target--<name>` in a repository of its own, with its `support:`, its
  set-up (`uses:`) and its `probe:`. For a device none of the declared checks describes, the probe may be the target's
  own code (`{script: probe.py}`: `probe(host)` of that file of the artifact; its failure is said in its row, the
  other targets are still probed); `{pci: {vendor, device, drivers}}` matches a PCI device of a Linux machine, and
  Windows is asked for the device classes the probes name (they were three, written in the code). A call that must
  not see a repository (`--hide_repos`, a clearance) neither probes nor names its targets, and the findings are kept
  per set of targets probed - such a call never reads what a call that sees more has found.
  `task/target/README.tech.md` says how a target is added.
- **Targets by query: no list of target names in shared code.** What shared code needs to know of a compute target
  is a fact in the target's own `_desc.yaml`, asked through one query - `targets(cm)` of
  `category/task/api/ctask.py`: every `task::target--<name>` the call sees, from any repository. Three places that
  named targets ask now. **Instances** (`--on=docker`, `--on=podman`, `--on=wsl`): the task category let `cuda` and
  `rocm` through by name; a target now says `instance_overlay: [docker, podman, wsl]` when such an instance must be
  given its device (`cuda`: all three, `rocm`: the two container engines - the behaviour is the one before), and
  `get-host--docker` asks for the NVIDIA Container Toolkit when the overlay's run flags ask the engine for NVIDIA
  GPUs, whatever the overlay is called. **A tool's backends:** the targets that select a backend of llama.cpp's
  release builds are `target_backends:` of `tool/llama-cpp/_desc.yaml`, and a target the tool does not list names its
  backend itself (`backends: {llama-cpp: <backend>}`) - `self.target_backends(compute)` of the tool class gives both
  in one table, for any tool. **Android:** `setup-run` and `compile-and-run-program` listed three targets; an
  Android target is one whose `support.device_os` is `android`. A target's name stays in code where an adaptor
  chooses among what its own tool or vendor supports (the wheel index of a CUDA version, a build flag of one backend).
  For agents: AGENTS.md 8.3 and the skill `add-target`; a test refuses such a list back in those places.
- **llama.cpp's stable releases by their names.** llama.cpp publishes stable releases since v0.1.2 (v1.0.0 in November
  2026) beside its numbered builds: a stable release is the name of a build - it has no binaries of its own, and its
  file `nightly-tag.txt` names the build that has them, at the same commit. `cx tool setup llama-cpp --version=1.1.0`
  (or `v1.1.0`, also as `--use.llama-cpp.version=1.1.0` of a program) now means that build: `tool/llama-cpp` lists the
  stable releases with their builds (`releases:` in its `_desc.yaml`) and reads upstream's file for one it does not
  list; a version that is no release and no build is an error that says so. Builds stay the tool's versions - what
  `llama-cli --version` prints, what the release files and the git tags carry - so cache entries and build numbers are
  unchanged. The pinned build is 12774, the stable release 1.1.0 (it was 12728), also the default checkout of
  `program/build-llama-cpp`; `--checkout=v1.0.0` builds a stable release from its tag. The tool's result lists the
  names of the build it found (`version_names`), and the provenance check of a run takes a version asked by such a
  name as the version resolved - a strict run with `--use.llama-cpp.version=1.1.0` ended as a mismatch otherwise.
- **`get-hf-model` at a revision, by patterns.** `revision` (a commit, a branch or a tag), `include` and `exclude`
  (Hugging Face's own patterns) in a model's description: a whole model at the commit a benchmark names, without the
  copies of its sub-folders (`*.safetensors` matches `original/` too). A pattern is quoted on the command line, so no
  shell turns `*.json` into the names of the entry's own files; the revision and the patterns are part of the cache
  entry. Descriptions without them download as before.
- **`get-hf-model` and `get-hf-dataset`: a download folder with a space in its path.** The folder was written into
  the `hf download` command line as it is: under a file cache whose path holds a space (a user profile such as
  `C:\Users\First Last`), `--local-dir` got the part before the space and `hf` took the rest for a file of the
  repository ("File not found in model"). The folder is now one quoted word of the command line.
- **`run-vllm-server`: a folder of Hugging Face models, a model in a folder.** `--hf_cache=<folder>` mounts a folder
  of Hugging Face models of the machine (a `HF_HOME`) as the container's `/root/.cache/huggingface` - a large model
  downloaded once serves several servers (`run-sglang-server` has the same word); `--model=<folder>` serves a model
  of a folder of the machine (a model artifact's download), mounted read-only, named by `--served_name` or its
  folder's name.

## 0.85.0
- **`tool/lib-level-zero`: Intel's Level Zero SDK.** The headers and, on Windows, `ze_loader.lib` of oneAPI Level Zero
  (Intel's interface to its GPUs and NPUs) from Intel's release (github.com/oneapi-src/level-zero), checked against the
  SHA-256 pinned for the release (Intel publishes a signature, no digest; `--with.sha256` for another) and unpacked
  into the tool's cache entry; `features.paths.root` is what `LEVEL_ZERO_V1_SDK_PATH` names. The launcher of Triton's
  Intel backend links it on Windows: with it Triton's kernels ran on a laptop's Intel GPU. Linux: the distribution's
  development package (`libze-dev`).
- **Several ROCm side by side, each known by its release.** `tool/rocm` knew a ROCm found through rocm-smi by
  rocm-smi's own version (4.0.0 for ROCm 10.2, 3.x for ROCm 6 and 7), and the ROCm it installs from AMD's Python
  distribution by its release: two side by side could not be told apart, and the system's ROCm could not be asked for
  (`--use.rocm.version=10.2.0`). A ROCm is now known by its release as the installation says it (its `.info/version`,
  or amd-smi / rocm-sdk, along the links of the program found: /usr/bin/rocm-smi -> /opt/rocm/core-10.2/bin); its
  `paths.bin` / `paths.home` are the installation's (AMD's rocm-smi is a link into libexec/rocm_smi); a distribution's
  rocm-smi that names no release keeps its own version. `tool/hipcc` takes the hipcc of the ROCm selected (its cache
  entry follows that ROCm): a run with `--use.rocm.version=10.1.0` compiled with the system ROCm's hipcc before. An
  entry made by an older version keeps rocm-smi's version until it is set up again. Checked on an MI300X with ROCm
  10.1 of AMD's Python distribution beside the system's ROCm 10.2.
- **llama.cpp for AMD GPUs.** `build-llama-cpp --compute=rocm`: GGML_HIP, the GPU families of the machine (tool rocm)
  or `--compile.gpu_targets`, HIPCXX and HIP_PATH from the hipconfig of the ROCm selected.
- **vLLM from source for AMD GPUs.** `build-vllm --compute=rocm --checkout=v<release>` builds on top of vLLM's own ROCm
  wheel of the release (its torch, triton and aiter for one ROCm, Python 3.12): the development files of that ROCm
  (`rocm[libraries,devel]` of the wheel's version, AMD's index), vLLM's build requirements of AMD's distribution
  (`requirements/build/rock.txt`) without what the wheel brought, `PYTORCH_ROCM_ARCH` from the machine's GPUs
  (`--gpu_targets`); the source build then replaces the wheel's vLLM. Checked on an MI300X.
- **torchvision builds: AMD GPUs, a CPU build beside a GPU torch, a check of torchvision itself.**
  `build-pytorchvision` compiles for the machine's AMD GPUs only (`PYTORCH_ROCM_ARCH`, not every family of ROCm); a
  build for no GPU hides the GPUs from torch while it builds (torchvision compiles its CUDA sources whenever torch
  sees a GPU: a CPU build next to a CUDA torch called nvcc for an old GPU and failed); the check after the build runs
  torchvision's `nms` on the device the build is for and compares it with the CPU (before, only torch was checked),
  and prints cuDNN only where it works. Checked with torchvision's main against PyTorch 2.15 on CPU, CUDA, Metal and
  XPU, and on ROCm.

## 0.84.0
- **torchaudio for a newer PyTorch.** `tool/pip-torchaudio` asked for the torchaudio of PyTorch's own number
  (`torchaudio==2.14.1`), but torchaudio follows PyTorch's numbers only up to 2.11 and publishes none after (its
  2.11.x asks for `torch>=2.11`): no index had it. It now asks for the newest torchaudio not newer than the PyTorch
  (`torchaudio<=2.14.1`): the pair where it exists, else torchaudio's last release on the target's index (2.11.0 for
  ROCm 7.2 and CUDA 13.0, 2.11.1 for the CPU). `program/test-pytorch-with-audio` asks for a Python torchaudio has
  wheels for (3.10-3.14): with a shared Python 3.15 there was no torchaudio at all.
- **test-sglang on ROCm says the way that works.** SGLang publishes its ROCm build only in its docker image
  (`lmsysorg/sglang:<version>-rocm*`); a native `--compute=rocm` run got PyPI's build with a CUDA PyTorch and stopped
  deep inside SGLang ("No accelerator ... is available"). It now stops at once and names the image route.
- **vLLM's ROCm wheels again: the release's own ROCm build.** `tool/pip-vllm` took vLLM's ROCm wheels from a fixed
  folder (`https://wheels.vllm.ai/rocm/<version>/rocm723`) that vLLM 0.34.0 does not have (its build is `rocm100`):
  pip then installed PyPI's CUDA wheel without a word, and on an AMD GPU vLLM found no platform ("Device string must
  not be empty"). The build folder is now read from the release's listing (`/rocm/<version>/`), the wheel's local
  version is pinned (`vllm==0.34.0+rocm100`, so no other build can be taken), a release with several ROCm builds asks
  for `--with.rocm_build=<build>`, and one without any says so. Checked on an MI300X.
- **run-vllm-server on an AMD GPU: `--gpu=amd`.** vLLM's server in vLLM's ROCm image of the same release
  (`vllm/vllm-openai-rocm:<tag>` for the default `vllm/vllm-openai:<tag>`; an `--image` of the command line stays),
  the GPU passed in the way AMD's GPUs are (`--device /dev/kfd --device /dev/dri --group-add video`,
  `seccomp=unconfined`) instead of `--gpus all`. The kinds of GPU, their image repositories and docker words are data
  (`gpus:` in the task's `_desc.yaml`). Checked on an MI300X: started, answered, measured by MLPerf's Endpoints client
  and vLLM's own `vllm bench serve`.
- **A codex conversation continues through a gateway that passes the login on.** Codex keeps a thread on the model
  provider it began with and refuses another on resume ("Cannot change this thread's model provider from `openai` to
  `local-login` on resume", codex 0.171): `cxai --gw` with `local-login` for a conversation begun on the ChatGPT login
  stopped at once. run-codex reads the provider a thread began with (its rollout's `session_meta`): a thread on the
  ChatGPT login goes through a gateway that passes that login on (`own_login`) as the built-in provider's address
  (`openai_base_url`) - the thread stays on its provider, the requests go through the gateway with the same login;
  any other change (a gateway with a key of its own, back from a gateway to the login) is said before codex starts,
  with the ways that work (`--ln`, `--gateway=<the thread's>`, `--new`).
- **Nsight Compute: no false "administrators only" warning on Windows.** `--profile_cuda_kernels` warned that the
  NVIDIA driver lets only administrators read the GPU's performance counters although they had been opened to
  everybody: the NVIDIA Control Panel of a current driver keeps `RmProfilingAdminOnly` in the registry below
  `Services\nvlddmkm\Parameters\Global\NVTweak`, and cMeta read the older place `Services\nvlddmkm\Global\NVTweak`.
  The current place is read first, then the older one (`nvidia_tweak_value` in `ctask.py`).
- **A cache entry named after a checkout with a slash is one folder.** A task names its cache entries after its
  parameters (`cache_extra_alias`: the name and the checkout of `clone-git-to-cache`), and a checkout such as
  `max/v26.7.0` or `release/2.12` made the entry a folder inside a folder (`...--<name>--max/v26.7.0--<UID>`).
  What would split the alias into folders, or is refused in a file name on some system
  (`/ \ : * ? " < > |`), becomes `-` in a new entry's name; entries made before are found as before (by their
  parameters).
- **A tool without a pin on purpose says why: `unpinned`.** A tool's `_desc.yaml` may say `unpinned: '<the reason>'`
  in place of a `default_version`. `cx tool check-updates` prints the reason under its table (and in its Markdown
  and JSON: the row's `unpinned`), and `explore-tool-versions --promote` proposes no first pin for such a tool - a
  note with the reason instead. tool/python says its reason; **tool/apache2 has no pin any more**: its 2.4.69 was
  taken by no install command (the system's package manager installs its own version on every system), so the
  report called it "ahead" on Ubuntu and "behind" on Windows. Also: the report reads the pin from the tool's
  description at each run (a pin that was moved showed its old value until the cached lookup of the newest version
  expired), and the promotion prints the note of a version a machine's hardware does not support (it stopped with a
  KeyError on such a verdict).
- **A Python tool from a vendor's own package index.** `common_pyvenv.py` (the shared installer of a tool that is a
  Python package in an environment of its own) takes an `index` in a tool's SPEC: the environment is then filled from
  that index instead of PyPI (uv's `--index-url`) - for a vendor whose packages PyPI only has placeholders of, such as
  AMD's ROCm wheels. `--with.exclude_newer=release`, which reads the release day from PyPI, is refused for such a
  tool (a day is given instead); an index that is no plain http(s) address installs nothing. The SPEC's `python` may
  be the path of an interpreter too (a tool that must have the system's own Python).
- **tool/intel-gpu-runtime: the Level Zero loader for a linker too.** A program that links against Level Zero at run
  time (Triton's Intel backend compiles its launcher with `-lze_loader` at its first kernel) stopped with "cannot find
  -lze_loader": the runtime's folder of `libze_loader.so` goes on `LIBRARY_PATH` now, beside the headers on `CPATH`.
  A package of a release line may provide several things (`provides:` takes a list).
- **Nsight Systems: only the part of a run the program marks.** `--profile_cuda_range=cudaProfilerApi` (from
  `cudaProfilerStart` to `cudaProfilerStop`) or `=nvtx:<range>[@<domain>]` (while that NVTX range is open) makes
  `--profile_cuda` record the measured part of a program and not its start-up or warm-up
  (`nsys profile --capture-range`); `--profile_cuda_range_end` is what the end of the range does, in nsys's own words -
  `stop` by default (nsys's own default, `stop-shutdown`, ends the program with the first range, before it writes its
  results), `repeat[:N]` for a report and a summary per range (`cuda_profile.<n>.nsys-rep`). An NVTX range pushed
  with a plain string (`torch.cuda.nvtx.range_push`) is found too (`NSYS_NVTX_PROFILER_REGISTER_ONLY=0` for the
  program); a program that never meets its range fails with "Nsight Systems recorded nothing - the program never met
  the range ..." instead of nsys's "input file does not exist"; the options are asked of the nsys in use. The numbered
  reports of a run before are removed before a profiled run. `program/test-nmm-nvcc-cuda` marks its measured part
  with `--compile.d.CUDA_PROFILER_RANGE`. tool/nsys's README has the section.
- **lib-openssl-android 4.1.0 by default, and set up on its own.** Its setup selects the target android-cpu itself
  (`target--android-cpu`, which reads the ABI of the connected device) where `cx tool setup lib-openssl-android` and
  `explore-tool-versions` stopped with "target compute android-cpu must be selected"; 4.0.0 and 4.1.0 explored, and
  test-nmm-c-cpu built and run with both on a Pixel.
- **LibTorch 2.15.0 by default, from source or prebuilt.** tool/torch-cpp builds the tag `v2.15.0` by default, and
  tool/torch-cpp-prebuilt pins the archives of 2.15.0 (`default_version`): Linux `cpu`, `cu132`, `cu134`, `rocm7.14`,
  `rocm10.0`; Windows `cpu`, `cu132`, `cu134` and ARM64 `cpu`; macOS `cpu` - their SHA-256 as downloaded, and the
  GPU architectures of the CUDA builds (`cuobjdump --list-elf`: compute capability 7.5 to 12.0). 2.15 has no CUDA
  build for Maxwell, Pascal and Volta GPUs: `--version=2.14.1` (cu126) for them.
- **build-pytorch builds Kineto on Windows too** (PyTorch's own default; before, this program turned it off there).
  What it was built with on Windows is data of the part (`proven` in `_desc.yaml`: xpu with PyTorch 2.15, MSVC 19.50,
  oneAPI 2026.1; cpu with PyTorch 2.15 and MSVC 19.50); a build with an older compiler or PyTorch, or for a target
  not built that way yet (cuda), is told before the build that Kineto may fail to build
  (`--compile.components.kineto-` turns it off).
- **test-session --finish goes past what it cannot remove.** A file of the sandbox that could not be deleted (a file
  in use, a file of another account - an installer that had run as an administrator) stopped the engine's removal
  with that file's exception: the sandbox kept everything not reached yet and the session was left unfinished. The
  finish now removes every other entry, notes how many files stayed and is recorded, with any engine (a cMeta after
  0.45.3 goes past such an entry itself and returns an error). The sandbox is measured and removed through the
  extended-length prefix, which lists paths over 260 characters on a Windows without long-path support too.
  **On Linux and macOS a sandbox with a tree made read-only is removed too** (a build system's outputs - Bazel's -,
  a module cache: every folder without the right to write, which stopped the removal with any engine up to 0.45.3),
  a folder that cannot be listed with what it holds; what stays keeps the rights it had. `test-on-hosts
  --action=remove` gives such a tree back to its owner when `rm -rf` leaves something on a host.
- **tool/nsys installs Nsight Systems without root.** When no `nsys` is found, or not the version asked, it takes
  the component `nsight_systems` of a CUDA release from NVIDIA's CUDA redistributable archives (checked against the
  sha256 of NVIDIA's list) into its cache entry: `--version=<nsys version>` the newest release that carries it, else
  the release of the newest CUDA this driver runs; `--status` and `--version=latest` know that newest one. An older
  Nsight Systems can record no CUDA activity on a newer GPU or driver ("does not contain CUDA kernel data"):
  `--use.nsys.version=latest` for the run of `--profile_cuda`.
- **Newer versions by default:** ansible-lint 26.11.1, docker 29.10.1, grafana 13.3.2, kubectl 1.37.3, lib-zlib 1.4,
  lib-zstd 1.6.0 (with the SHA-256 that zstd publishes for its source), llama-cpp 12728 (`program/build-llama-cpp`
  checks out `b12728` by default: built and run on Linux and macOS), opensearch 3.10.1, openshell 0.1.10, sccache
  0.20.1 and zstd 1.6.0, explored on Linux, macOS and Windows (`explore-tool-versions --promote`).
- **A release with no download for this system is said so.** A tool whose own installation declined (its release
  publishes nothing for this system, as opensearch for macOS or openshell for Windows) failed with "failed to setup
  tool ..." alone; the error now ends with the installation's own words ("... publishes no release asset for
  darwin/arm64"), and `explore-tool-versions` classes it "not supported here": a note of `--promote`, not a limit.
- **explore-tool-versions: a version asked by its word is recorded by its number.** `--versions=known` (or
  `latest`) goes to the setup as it is, and the verdict names the version the word stood for: `--promote` weighs a
  failure of the known version (what the machine cannot do at all) by its number.
- **explore-tool-versions: the words of a quoted path are no words of the error.** A failure of
  `lib-openssl-android` was classed a download failure by the "ssl" of the tool's own path in the error; the class
  now comes from the error's words outside its quoted paths, and an SSL error is named by its own words
  (`SSLError`, `[SSL: ...]`, `SSL certificate`).
- **A version that a tool's installation does not offer is said so.** A tool installed through a channel that has
  another version (a distribution's package, an older winget or brew) failed with "failed to setup tool ... with
  version ..." alone. task/setup now ends that error with `version <asked> not available from its installation here
  (it gave <found>)`, and `explore-tool-versions --promote` makes such a failure a note, not a proposed
  `latest_limits` entry: the version is not worse, that machine's channel does not have it.
- **One failing candidate no longer ends a tool's detection.** The environment script of every candidate folder is
  run; when one fails (the 2026.2 folder that a VTune install leaves without a compiler fails oneAPI's
  `icx --version`), task/setup warns and goes on with the other candidates instead of stopping the setup.
- **A tool's environment script on Windows runs as cmd runs it by default.** An AI agent's shell sets
  `NoDefaultCurrentDirectoryInExePath`, and cmd then runs no script of its current folder by name: Intel's
  `oneapi-vars.bat` (`pushd <component>`, `call vars.bat`) failed for every component, and a setup of oneapi in a new
  home stopped ("Capture env output file not found"). task/setup clears that variable for the script and what it
  calls.
- **Nsight Systems: a run again in the same folder, and the right nsys on Linux.** `--profile_cuda` failed on every
  run after the first in a build folder: nsys refused to overwrite the export of the run before ("Use
  --force-export=true to update export file"). Its summary step now passes `--force-export=true` and the capture
  `--force-overwrite=true`, where this nsys's own help lists them. tool/nsys looks for Nsight Systems in its own
  folders on Linux (a toolkit's `bin`, `nsight-systems*/bin`, `/opt/nvidia/nsight-systems/*/bin`): a search of the
  whole toolkit found the nsys that Nsight Compute carries for itself first, by its newer version, and that one has no
  `stats --report`.
- **A shallow clone takes its tag; build-pytorch's variations clone the superproject shallow.** clone-git: with
  `depth` and a checkout the remote has as a tag or a branch (`git ls-remote`), the clone is `git clone --depth N
  --branch <it>` - before, a shallow clone of the default branch did not hold the tag and the checkout after it
  failed. build-pytorch: a build of a variation or of named parts (`plan_clone`, the step before the clone) takes the
  superproject at depth 1 - its tag alone, a small part of a full clone, and a clone of its own beside the full one
  (depth is part of the clone's identity and folder); a build without them clones it whole, as before. Tests:
  `test_clone_git_submodules.py`, `test_build_components.py`.
- **Nsight Compute: who may read the GPU's counters, said before the run.** `--profile_cuda_kernels` (ncu) stops with
  ERR_NVGPUCTRPERM where the NVIDIA driver keeps the GPU's performance counters for administrators - Windows' default.
  setup-run now says so before the run, with the way to allow them (NVIDIA Control Panel on Windows,
  `NVreg_RestrictProfilingToAdminUsers=0` on Linux), from the driver's own setting (`nvidia_counters_for_admins_only`
  of the task category's helpers; an administrator's run is not warned). Tests: `test_build_and_target_helpers.py`.
- **build-pytorchvision: a torchvision that is not released yet is said as such.** The torchvision that pairs with a
  release torch can come out after it (torch 2.15.0 before torchvision 0.30.0): its tag is looked for in the vision
  repository first (cMeta's git) and a missing one stops the run with the newest release and `--checkout=main` as the
  ways on - before, the clone failed at the checkout. Offline the clone decides, as before. Tests:
  `test_build_pytorchvision.py`.
- **tool/pip on its own sets up its target.** `cx tool setup pip --with.package=torch --with.compute=xpu` outside a
  program failed with `KeyError: 'target'` (the compute of a run comes from its target task, which a program sets up):
  the tool now runs the target task itself, with `--with.compute` (cpu without it). Tests: `test_pip_torch_wheel_line.py`
  (its loader now asks cMeta for the tool category first, so the file passes on its own too).
- **run-claude: `--stream_file=<file>`** - every line claude prints, written to that file as it comes and flushed at
  once (with `--stats` its JSON events, with `--include-partial-messages` after `--` the answer word by word), so that
  another thread or process follows the run - a content task shows the answer as it is written. Not used by an
  interactive session.
- **llvm 23.1.5 by default** (was 23.1.3): the newest release with a download for every system (23.1.6 has none for
  macOS, where `latest` stops at 23.1.5); explored on macOS, Linux and Windows (explore-tool-versions --promote).
- **clone-git-to-cache: a shallow or partial clone is a clone of its own.** `depth` and `filter` were not part of its
  cache identity nor of its folder in the file cache, so a full clone and a shallow one of the same tag could be taken
  for each other (nobody asked for one yet). Both are cache parameters now, and such a clone's folder says it
  (`git-<name>/<checkout>-depth1`, `...-filter-blob-none`); a clone without them keeps its key and its folder of before.
  Tests: `test_clone_git_to_cache.py`.
- **upgrade-os says what a plain apt upgrade kept back, and `cx host upgrade --system --full` installs it.** `apt
  upgrade` installs no new package, so a new kernel stayed back until a second round by hand. After a plain upgrade the
  task asks apt what is still upgradable (`apt list --upgradable`, no root), names those packages and says them in its
  last line (`kept back: <n> (--full installs them)`) and its result (`kept_back`); `cx host upgrade` takes `--full`
  and passes it on with `--system` (apt's `dist-upgrade`). Tests: `test_upgrade_os.py`.
- **`latest` on a system where the newest release has no download.** A limit of `latest` (`latest_limits` in a tool's
  `_desc.yaml`) may be for some systems only - `os: [darwin]`, `arch: [arm64]`, the host's names - beside its
  `exclude`, `reason` and `since`: on such a system `latest` takes the newest version no limit excludes, elsewhere the
  newest. llvm, clang and clang-cpp declare 23.1.6 on macOS (the release has no macOS download; 23.1.5 has): `latest`
  there is 23.1.5. Before, `latest` took 23.1.6, the download failed and the setup fell back to the pinned version.
- **A tool follows the fallback of the tool it is set up through.** When a version chosen by a word (`latest`,
  `known`) is handed to a tool this one is set up through (clang and clang-cpp through llvm) and that tool could not
  obtain it and fell back, this tool takes the version obtained, with one warning line, and its cache entry records
  it. Before, llvm fell back while clang still asked for the version that could not be obtained, and its setup failed.
  A version the request names is never changed. Tests: `test_tool_versions.py`.
- **The provenance check: a version asked by a word is what it resolved to.** `--use.<tool>.version=latest` (or
  `known`) was compared with the resolved number and called a mismatch, which failed a run in strict mode after its
  build and its program had worked. The check now says `resolved <version> (the word "latest")`; a version asked by
  number is compared as before. Tests: `test_provenance_record.py`.
- **build-pytorch for CUDA with a toolkit installed from NVIDIA's archives.** Such a toolkit holds the compiler until
  a program asks for its libraries: build-pytorch now asks for the ones PyTorch links (cuBLAS, cuFFT, cuRAND,
  cuSPARSE, cuSOLVER, nvrtc, nvJitLink, CUPTI, NVTX, NVML, cuFile, the runtime) through `lib-cuda`, as build-torch-cpp
  and build-llama-cpp do - before, CMake stopped with `CUDA::cublas ... target was not found`, and the compilation on
  `nvml.h`. And CMake's own CUDA language gets the same compiler (`CUDACXX`): with another toolkit on the PATH it
  compiled with that one while PyTorch read `CUDA_HOME`.
- **The tool `oneapi` installs Intel oneAPI** (it only detected one before): Intel Deep Learning Essentials, the
  package Intel publishes for building PyTorch for its GPUs - the DPC++/C++ compiler with SYCL and the libraries
  around it. `cx tool setup oneapi --install --with.accept_eula=yes`; `--version=2026.0` names a line of oneAPI. On
  Linux Intel's installer runs without root into the tool's cache entry, with an installation instance of its own, so
  several releases stand side by side and nothing of the system changes; on Windows the tool downloads the installer
  and hands the command to the setup task (it needs administrator rights: a quiet run from a plain process prints the
  command), into the folder Intel chooses or the one `--with.install_dir=<folder>` names. Intel's licence is the
  user's to accept: without `--with.accept_eula=yes` the install stops before anything is downloaded. The releases are
  a table in the tool's `_desc.yaml` (per release and system: Intel's file, its address, size and sha256); Intel's
  folders are searched on Linux too. A SYCL extension is no package of its own - it comes with the compiler's release.
  `tool/oneapi/README.tech.md`: what an install leaves and how it is removed. Tests: `test_tool_oneapi.py`.
- **build-pytorch: the toolkit release a target needs, by the PyTorch version that is built** (`toolkits: <target>:
  <tool>` in its `_desc.yaml`; `common_build.toolkit_request`). For Intel GPUs (`xpu`) Intel names one release of
  oneAPI per PyTorch release (2.15: 2026.1, 2.14: 2026.1, 2.13: 2026.0, 2.12: 2025.3): the build asks the `oneapi`
  tool for that line before the compiler is set up, for its own run, and says so - the tool finds it on the machine or
  installs it (`--use.oneapi.with.accept_eula=yes`). Before, the build took whatever oneAPI the machine had, and
  PyTorch 2.15 with oneAPI 2025.3 stopped in the middle of the compilation (`c10/xpu/XPUCachingAllocator.cpp` uses
  SYCL's `ipc_memory`, which that compiler does not have). `--use.oneapi.version=<version>` is taken as asked, with a
  warning when it is outside what the build is known to work with; a PyTorch version the table does not name asks
  nothing. The driver is declared the same way (`drivers: <target>: <system>`,
  `common_build.drivers_older_than_named`): a driver older than the one the vendor names for the PyTorch version is a
  warning, and the build goes on. README.tech.md, "The toolkit of a target".
- **A tool's environment script on Linux and macOS no longer drops what another tool added to a list of paths.** What
  a script (`cmd_call_script`: `oneapi-vars.sh`) leaves in `LD_LIBRARY_PATH`, `LIBRARY_PATH`, `CPATH`,
  `PKG_CONFIG_PATH`, `CMAKE_PREFIX_PATH`, `MANPATH`, `OCL_ICD_FILENAMES` and the like is now added in front of what
  the run has (`add_env_path_keys` of the setup task named the lists of Windows only: `PATH`, `INCLUDE`, `LIB` ...).
  Before, such a variable was taken as the script left it, so a run with oneAPI and the Intel GPU runtime lost the
  runtime's libraries and ICD, and SYCL saw the CPU only. Two tools call such a script: Visual Studio and oneAPI.
- **`test-icpx-sycl-gpu` sets up the Intel GPU's compute runtime first, on Linux with an Intel GPU** (Level Zero and
  OpenCL, without root: `tool/intel-gpu-runtime`), so the SYCL program of the test runs on the GPU where there is one;
  before, it saw the devices of oneAPI alone. Every other machine runs the test as before. The check for an Intel GPU
  on the PCI bus (`intel_gpu_on_pci`) moved from the `opencl` target to `ctask.py`, where both take it.

- **build-pytorch for an Intel GPU on Linux keeps the machine's compiler** (`common_build.host_compute`): the host
  compilers (C and C++) are asked for the targets without `xpu`, so a build takes GCC as Intel's own instructions do,
  and PyTorch's CMake finds icpx of oneAPI for its SYCL kernels in the oneAPI environment, which the build now sets up
  itself (a step of its own, the release its `toolkits` name). Before, the compiler task took the one compiler that
  names xpu - icpx - for everything, and the third-party code built with `-Werror` stopped on icpx's warnings (fbgemm:
  `-qopenmp` recommended over `-fopenmp`). Windows is unchanged (MSVC, with icx named for SYCL).
- **The `oneapi` tool on Windows: `--with.gui=yes` and `--with.vs_integration=no`.** The first starts Intel's wizard
  instead of the silent install (to watch it, or to choose the folder, the licence and the Visual Studio integration
  there); the second installs without the Visual Studio integration - no Visual Studio extensions, no registration of
  Intel's project converter (whose `regsvr32` shows error windows on some machines), and no ending of the programs
  that run from Visual Studio's folder while it updates them (an MSVC build that runs meanwhile stops).
- **A source file's path with a space is quoted in the joined lists of a program** (`src_file_names_str_with_path`,
  `run_src_file_names_str_with_path` of `compile-and-run-program` and `setup-run`): on a machine whose home holds a
  space, `python <program.py>` read the first word only and the run of a finished PyTorch build stopped with "can't
  open file".

- **`tool/intel-gpu-runtime` brings Intel's offline compiler (`ocloc`) with the line of Gen12 and later GPUs**: the
  package `intel-ocloc` of the same compute-runtime release (pinned by its sha256), unpacked without root, named
  `ocloc` by a link beside its `ocloc-<version>` and exported on `PATH`. PyTorch's XPU build on Linux compiles its
  SYCL kernels ahead of time (`icx -fsycl-targets=spir64_gen`, SYCL-TLA for pvc and bmg always) and stopped without it
  ("ocloc tool could not be found and is required for AOT compilation"). The legacy1 line is unchanged.
- **`tool/intel-gpu-runtime`: the release lines are data, with the Level Zero headers.** The lines, their packages
  (GitHub path, sha256), the GPUs a line is for (`device_id_prefixes`, `default`) and what a package provides
  (`provides: file, env, dir` - a file the runtime must have and the variable its folder goes on) are `releases:` of
  the tool's `_desc.yaml`; a new release of Intel's runtime is an entry there. The Gen12+ line adds `libze-dev` of the
  Level Zero loader's release (its headers on `CPATH`): PyTorch's XPU build stopped near its end without
  `level_zero/ze_api.h`. A runtime unpacked before a package was added to its line gets that package on its next use,
  also when reused from the cache (`finish_dynamic_result`), the others kept. Tests: `test_intel_gpu_runtime.py`.
- **`tool/llvm`: the OpenMP runtime of a release that ships none** (`openmp_runtime:` of its `_desc.yaml`). The Linux
  packages of LLVM 21.x have no `omp.h` and no `libomp` (23.x has them), so `clang -fopenmp` failed - and PyTorch's
  CMake with it. After an install, and on every use of an LLVM this tool unpacked into its own cache entry, the
  release is looked at (not its number): one without the runtime gets it, built from the same release's sources with
  its own clang, cmake and ninja (seconds), into the folders where a release with OpenMP keeps it. The source layouts
  are data (the runtime's own source up to 21.x, the whole `llvm-project` from 22.x), checked against a pinned sha256
  (21.1.8) or the one GitHub publishes for the asset; a release with neither is left as it is, with a warning that
  says how to pin it. An LLVM of the system or of another installer is never written. Tests:
  `test_tool_llvm_openmp.py`.
- **build-pytorch on Windows: the Visual Studio installation follows the MSVC of the run.** When the build pins its
  host compiler (MSVC 19.51 is outside its limits) or the request names one, the installation of Visual Studio is
  pinned to the same version: oneAPI, which an `xpu` build sets up before MSVC and which asks for no version, took the
  newest installation, and MSVC then found its version taken (the build stopped at once). Tests:
  `test_build_components.py`.
- **The parts of a build: `required_for`, the targets that cannot do without a part.** A part declared with
  `required_for: {<target>: <why>}` is on whenever one of those targets is built - over its default and over a
  variation, also in a run that asks no part (`common_build.required_flags`) - and asking it off (`<part>-`, or its
  build variable set off) is an error before anything is built. build-pytorch declares it for oneDNN (`mkldnn`) and
  `xpu`: PyTorch compiles its oneDNN sources for XPU always and builds oneDNN for the GPU only with `USE_MKLDNN`, which
  this program turns off on Windows - an `xpu` build there stopped after 2.5 hours on `oneapi/dnnl/dnnl.hpp`. Tests:
  `test_build_components.py`.
- **test-session: a finished session's sandbox goes with its read-only files too.** git makes its objects read-only
  and Windows refuses to delete such a file: a sandbox with a test's git repository kept 1,486 of them while the
  session said "removed". The engine's removal (which clears the flag) does it now, and "removed" is recorded only
  when the folder is gone (else a note says how many files stayed). Tests: `test_test_session.py`.
- **Intel's installers through one helper of the tool category** (`category/tool/api/common_intel.py`): Intel's EULA,
  the silent command on Windows and on Linux (without root, into a folder of its own with an installation instance of
  its own), the instance of a folder and the commands that remove it, now with `components` - only those of a package
  (Intel's online installer then downloads only them). The `oneapi` tool takes them from there (no change of its
  behaviour); a tool of a plugged repository that installs another of Intel's tools uses the same. Tests:
  `test_tool_oneapi.py`.
- **run-ai: the harnesses are artifacts of the graph.** A task that runs a harness carries the tag `ai-harness` and
  declares it in the block `harness` of its `_desc.yaml` (its name and other names, a title, the tool of its model
  list, its place in a list, the words of run-ai it takes, its read-only flags, its prompt-cache lifetime); run-ai
  finds them in every plugged repository and asks them, so a harness of another repository or a user's own needs no
  word in run-ai. The eight harness tasks here declare what run-ai's tables said of them (a test keeps the two
  alike); the tables stay as the fallback of a task that declares nothing. `--list_models` without a harness lists
  the declared ones (agy under its name now, antigravity its other name). README.md, "Harnesses as artifacts".
- **The harnesses, asked of the graph: `cx task harnesses`.** The task category answers with every task that declares
  a harness, in every plugged repository (`cx task harnesses codex`: one, with every fact it declares;
  `--takes=gateway,output_file`: only those whose task takes these words). What chose among harnesses by a list in its
  code asks it now: run-ai, `cx ai.gateway pick / models / connect` (the wires a harness speaks and whether a gateway
  may pass its own login on: `wires`, `login_pass_through` in the block), ai-account-status (which harness takes a
  gateway, which login passes through) and run-ai's native sessions (`resume`, `chooses_session_id`). A harness of
  another repository is offered and taken everywhere at once; the tables stay as the fallback of a task that declares
  nothing. task/run-ai/README.md, "Harnesses as artifacts". Tests: `test_run_ai_engine.py`, `test_ai_account_status.py`.
- **run-ai: a bare `--harness` asks which one**, as a bare `-gw` does for the gateway: at a terminal the harnesses
  the graph declares are listed with their titles, and the answer is a number or a name; Enter takes what a run
  without the flag takes (the project's last harness, else claude). A run nobody watches (`-q`, no terminal) takes
  that too, with a note - before, a bare `--harness` looked for a harness called "true". Not together with `--cx`.
  Tests: `test_run_ai_engine.py`, `test_run_ai_pi.py`, `test_run_ai_prompt_cache.py`.

## 0.83.0
- **The optional parts of a build: `components` and `variations`.** A `build-*` program can declare, in its
  `_desc.yaml`, the parts only some targets, systems or uses need - for each the build variables it sets (`flags:
  {VAR: [when on, when off]}`), the git submodules it alone reads, the systems and compute targets it can be built
  for, the parts it needs, its default (`on`, `off`, `auto`, or by system) - and named sets of them. A request then
  says which build it wants: `--compile.variation=<name>`, `--compile.components.<part>` (on), `<part>-` (off). One
  function decides (`common_build.resolve_components`), the first that speaks: the part cannot be built here; the
  request asked it; the request set one of its build variables itself; the variation; the default - then a part whose
  required part is off is off. What cannot be honoured is an error (an unknown part or variation, a part asked where
  it cannot be built or without the part it needs, a part asked one way and its variable set the other way). The run
  prints the table of the parts with the reasons. Without a variation and without a part asked, a program builds what
  it built before. Each variation is a build entry of its own. Docs: `docs/cmeta-aops/program-and-compute.md` (D2).
  Tests: `test_build_components.py`.
- **build-pytorch: its parts declared, `lean` and `minimal`.** Twelve parts (distributed, TensorPipe, Kineto, the ROCm
  kernels, MSLK, oneDNN, FBGEMM, XNNPACK, NNPACK, QNNPACK, flash-attention, the tests) with the place of PyTorch's
  build that reads each. `--compile.variation=lean` builds the same PyTorch from a lean clone: the submodules shallow,
  and the submodules of the parts that are off for this system and these targets without their own (PyTorch's own
  check wants the folder of every submodule; what is under it is fetched only where the part is built). `minimal` also
  turns the optional CPU kernels, the profiler and the GPU attention kernels off. A submodule a version of the source
  no longer has (Kineto is in PyTorch 2.15's own tree) is said and nothing is left out for it. The licence texts the
  package lists (`project.license-files` of its `pyproject.toml`, PEP 639 - the build stops when one is missing) are
  always there: a nested submodule that holds one is fetched also under a part that is off. From the tool: `cx tool
  setup pytorch --with.variation=lean`, `--with.components.<part>`. `README.tech.md`: "The parts of the build".
- **A build's own limits on its host compiler; build-pytorch on Windows.** A program can declare, by system and tool,
  the compilers it does not configure with (`compiler_limits:` in its `_desc.yaml` - a version range, what happens
  with it, since when) and takes the newest installed one outside them for its own run - in its `customize` hook,
  before the template sets the compiler up: `common_build.msvc_installed()` lists the MSVC compilers of a Windows
  machine, `common_build.compiler_outside_limits()` picks. The tool's default stays the newest for every other
  request; a compiler the request names (`--use.msvc.version=`) is taken as asked; a machine with no compiler outside
  the limits stops with the reason and what to install. build-pytorch declares MSVC 19.51 (seen with 19.51.36260): its
  `cl.exe` ends with an internal compiler error on one of SLEEF's configuration probes, which stops CMake; 19.50 and
  the compilers of Visual Studio 2022 and 2019 do not. A limit is lifted by removing its entry. Docs:
  `docs/cmeta-aops/program-and-compute.md` (D2), build-pytorch's `README.tech.md`.
- **clone-git: submodules by a plan, an existing clone, and Git's limit on Windows said.** `--submodules_depth=<n>`
  fetches the submodules shallow; `--submodules_not_recursive=<paths>` fetches those without their own submodules (a
  path that is no submodule of the clone is an error); `--submodules_files=<paths>` names files a build needs inside
  them - the nested submodule that holds each is fetched, nothing else; `--repo=<folder>` works in a clone made before
  and clones nothing (a build's pipeline uses it after `clone-git-to-cache`, which passes the two options on and has
  them in its cache identity). On Windows a failed submodule update is explained: Git for Windows refuses a git folder
  longer than 220 characters - long paths enabled or not - and the error names how many submodules are over the limit,
  the longest, by how much, and the remedy (a shorter folder: the file cache). On Windows its commands also enter a
  clone that is on another drive than the folder the run stands in (`cd /d`). Tests: `test_clone_git_submodules.py`.
- **test-on-hosts: a short file cache on Windows, one step stopped, the commands from a file.** A Windows round gives
  its throwaway home a file cache in the round's root (a step `file-cache`), so that a deep source tree cloned there
  stays under Git's limit. `--action=stop-step` ends the step that runs now - its whole process tree - and the round
  goes on with the next one (`stopped in <n> s (asked)` in `steps.txt`; `work/current.json` says which step runs).
  `--cmds_file=<file>` takes the commands one per line (`#` and empty lines left out) - a command can then hold a `;`.
  Tests: `test_test_on_hosts_stop_step.py`.
- **pip: a resolution date for an old release.** `--with.exclude_newer=<YYYY-MM-DD>` or `release` (the day after the
  asked version was uploaded to PyPI) resolves the dependencies as they were then: pip `--uploaded-prior-to` (pip 26.0
  and newer; an older pip is an error with the reason, never newer packages silently), uv `--exclude-newer` for a
  Python environment. The date is part of the entry's identity; anything but a day or `release` is refused, also when
  the package is already there. Docs: `docs/cmeta-aops/versions-and-reproducibility.md`. Tests:
  `test_tool_options_and_resolution_date.py`.
- **setup-run `--profile_cuda`: the child processes too, where Nsight Systems can.** `nsys profile` gets
  `--trace-fork-before-exec=true` only when this nsys's own help names the option (the Linux one does; the Windows one
  has none). The new `ctask.supported_options(program, help_words, options)` answers which options a program's help
  names - how a task follows the version of what it wraps.
- **run-ai: the harness `pi`** (Pi, https://pi.dev), run by a task `run-pi` and a tool `pi` that a plugged repository
  provides (run-ai finds them by its rule for any other harness). run-ai knows it by name: it takes a gateway (`-gw`),
  a long prompt file and `--yes`; `--write=none` gives it the tools that only read (`--tools read,grep,find,ls`); a
  conversation's session gets run-ai's id (`--session-id`) and is resumed by it (`--session`), found in Pi's own
  folder and exported for the transcript. `ai.gateway connect` and `models` take `--harness=pi` (both wires). Tests:
  `test_run_ai_pi.py`.
- **New tool `powershell`: PowerShell 7 and newer (`pwsh`), through the system's own channel.** Detected where the
  system keeps it; installed and upgraded with winget on Windows (`Microsoft.PowerShell`, its package for the user: no
  administrator rights) and with Homebrew's formula on macOS; on Linux it is detected, not installed (the help says
  how). `cx tool setup powershell --status`, `cx tool install powershell`, `cx tool upgrade powershell`, `cx tool run
  powershell -- ...`. Windows PowerShell 5.1 (`powershell.exe`) is another program and is left alone. Tests:
  `test_tool_powershell.py`.
- **`cx tool status <tool>`**: `cx tool setup <tool> --status` in short, beside `cx tool install` and `cx tool
  upgrade` - the versions cMeta has set up on this machine and where they are, the channel, the newest version there
  and upstream, up to date or not; nothing is installed or changed.
- **Newer default versions, after `explore-tool-versions` on every system each tool is set up on:** elasticsearch
  9.5.7 and ollama 0.40.18 (Linux, macOS, Windows), lima 2.3.0 (Linux, macOS), opensearch 3.10.0 (Linux, Windows),
  obsidian 1.15.1 (the pin is its Linux AppImage's; Windows and macOS follow the system's channel). llvm stays at
  23.1.3: the newer release has no macOS download.

## 0.82.0
- **The hardware a tool needs, checked before anything is downloaded.** A tool's `_desc.yaml` may declare `hardware`
  rules - the CPU features a version needs (`versions: '>=1.0.13'`, `cpu_features: [avx512f]`, `why`), as
  `task::target--cpu` names them. `task/setup` checks them before an install and before a build, for the version set
  up: a machine without such a feature stops at once with "*<tool> <version> is not supported on this machine: it
  needs the CPU feature(s) ..., which this processor (<name>) does not have - <why>*" instead of a download, an install
  and a crash. What the machine's inventory cannot tell (no CPU flags read, a name Windows does not answer for) only
  warns - an unseen system is never refused; an unknown version is never refused; `--skip_hardware_check` skips the
  check. `explore-tool-versions` records such a refusal as **not supported here** - neither a limit of "latest" nor a
  broken version, a note in its proposals. tool/flm declares AVX-512 for 1.0.13 and newer (not the NPU: flm installs
  and answers without one). Docs: `docs/cmeta-aops/tool-hardware.md`, the add-tool skill. Tests: `test_tool_hardware.py`.

## 0.81.1
- **Two runs of a program in one cache entry no longer fail on `_repro_ctx_run.json`.** compile-and-run-program
  removed the file after checking that it was there; a second run in the same cache entry (two pods of a Kubernetes
  job on one node share that node's cMeta home) could remove it in between, and the first stopped with
  `FileNotFoundError`. A file already gone is fine now (before compiling and before running).
- **paperclip installs whatever the user's umask.** npm runs with the umask 022 on Linux and macOS: Ubuntu's 0002 left
  the Copilot executable of 2026.1117.0 group-writable, and its installation stopped on "unsafe permissions".
- **A pip tool that builds a C extension compiles against the libraries cMeta set up for it.** The new SPEC key
  `c_libraries` of `common_pyvenv` names the tools set up first (the tool's `install_uses`) whose include and library
  folders go to the build's `CFLAGS` and `LDFLAGS` - unless the compiler searches them anyway (`/usr/include`,
  `/usr/lib`); lib-augeas reports its library folder too. certbot uses it: python-augeas, which its Apache plugin
  needs, found no `augeas.h` under Homebrew's `/opt/homebrew` on macOS, and certbot could not be installed there;
  5.8.0 and 5.10.0 install on macOS now.
- **flm: release 1.0.13 pinned, and the reason when it cannot start.** Its Linux and Windows assets with the digests
  GitHub publishes. After unpacking, flm is started once, and the setup names the reason instead of only "failed to
  setup tool": on Windows without AMD's NPU driver (0xC0000135, a DLL not found), and on a processor without the
  instructions of the 1.0.13 builds (an illegal instruction: they use AVX-512, which AMD Ryzen AI processors have;
  1.0.7 still runs on such a processor).
- **lib-zlib: 1.4 pinned** by its SHA-256 (the release's signature checked); it builds on Linux and macOS.
- **cloudflared: the digests of 2026.11.1 and 2026.11.2 pinned**, as its rule for a new default version says.
- **Newer default versions, after `explore-tool-versions` on Linux, macOS and Windows** - each newer version worked
  wherever the one before did: aks-flex-node 0.4.0, az 2.93.0 (Microsoft's repository serves it where 2.91.0 failed),
  certbot 5.10.0, cloudflared 2026.11.2, cmeta 0.45.3, llama-cpp 12651 (with build-llama-cpp's default checkout
  b12651), nemoclaw 0.0.145, openshell 0.1.9, opentofu 1.13.10, paperclip 2026.1117.0, pytorch 2.15.0 (with
  build-pytorch's default checkout v2.15.0; torchvision pairs as 0.30.0 by its rule), ray 2.60.1, sccache 0.20.0.

## 0.81.0
- **run-ai: `--main_screen` and `--autocompact`.** `--main_screen` keeps the harness on the terminal's main screen, so
  that what it shows stays in the history one scrolls back to: the flag, else the terminal's own request
  (`CMETA_NO_ALT_SCREEN`), else the key `main_screen` of the config `task-run-ai`; `--main_screen=no` leaves it to the
  harness. `--autocompact=<auto|tokens>` (or the key `autocompact`) sets the size at which the harness summarises its
  conversation, the way its task declares by version: run-claude gives Claude Code its own `--autocompact` from
  2.1.304 (at least 100k). A harness whose task declares no way refuses the flag and is not given the default.
- **The run reference carries the harness's own settings.** After `screen` and `autocompact`, the keys and variables
  that the block `run_settings` of the harness task's `_desc.yaml` names (run-claude: Claude Code's auto-compact
  window, idle compaction, the subagents' cache lifetime and effort, its renderer; run-codex: its effort,
  auto-compact limit and alternate screen) - nothing else of their settings files.
- **Aliases with commas and spaces, wherever aops reads a name.** A name is split at its LAST comma, and the part
  after it is the UID only when it is one (16 hex digits in either case, kept in lower case); otherwise the whole text
  is the alias (`Kim Doe, joined Example Co, 20260922,5ca1ab1e5ca1ab1e`) - as the engine reads it
  (`utils.names.parse_cmeta_name`, in every release). What took the text before the first comma reads the whole alias
  now: a host's `via:` and `machine:` (a parent host with such an alias was not found; `cx machine ls/show` listed no
  hosts for such a machine, and now also lists those that name it by UID alone), the dataset of an output check and
  the tool of `cx tool setup --sizes` (the engine's `artifact_au` is an alias or a UID, never cut now), the models a
  running llama.cpp server is taken to serve, the default `--on_screen` session, the alias of a new build entry, the
  repository of a project in `local_ai_uses`, the repository run-claude adds, a repository mounted or copied into a
  container and one a project bootstraps, the category of a cRef with or without its UID (`state`, `result`, `cache`,
  `website`, `task`, `secret`, `host`, `sync`), the hosts and steps that sync and the project scripts name, and the
  folder of a used artifact under `!AI/pending`. `run-openssh --keys` also takes `;` as its separator when the text
  holds one: each part is then one item and a reference keeps its commas (`--keys="secret::a, b,<UID>;laptop.pub"`,
  one alone with a `;` after it); a list separated by commas reads as before. `test-on-hosts` keeps a YAML list of hosts as a
  list. The generated `___sync_all.bat`/`.sh` and the Containerfile lines of `--copy_repo` quote such a name for their
  shell (a caret, which cmd.exe's `call` cannot pass, is refused). Plain aliases and `alias,UID` read as before.
  Tests: `test_comma_aliases.py`.
- **A task parameter described `type: list` in `cli_params` takes a value.** With cMeta 0.45.3 one plain value of such
  a parameter is one whole item (`--x="a, b; c"` -> `['a, b; c']`) and more come with `--x+=<value>`; a bare `--x`
  now says that it needs a value, as one of type str does. An annotation `list` of `run()` is not read, as before; an
  older engine leaves the value a text.
- **`cx tool run <tool> --env.+PATH=<dir>` for a tool with library folders.** The run puts the folders of the tool's
  dynamic libraries in front of `+PATH` (`+LD_LIBRARY_PATH`, `+DYLD_LIBRARY_PATH`) with `.insert` - on the text the
  command line gives for `--env.+PATH=<dir>` (AttributeError). The text is now read as its folders (split at
  `os.pathsep`, as the engine reads a `+` variable), after the tool's own; a list (`--env.+PATH+=<dir>`, cMeta 0.45.3)
  or a tuple is kept (`add_dynamic_lib_paths` of category/tool/api/v1.py; `test_tool_run_env.py`). AGENTS.md,
  task-engine.md, tool-abstraction.md and the add-tool skill say how the command line writes it: the `+` in front of
  the variable; `--env.PATH+=<dir>` is a list and would replace `PATH`.
- **run-ai: `--prompt_cache_minutes`, how long the provider keeps the prompt cache of a conversation.** A request that
  comes later than that after the one before pays for the whole conversation again, and a harness on a key asks for the
  short lifetime by itself. Without the flag a run on a key (a gateway that sends one) asks for the key
  `prompt_cache_minutes` of the config `task-run-ai` - 60 when it is not there, `0` to leave it to the harness; a run on
  the harness's own login is left to the harness, and so is one whose environment already holds the harness's own
  variable for it. A continued conversation keeps the lifetime its last run asked for (a provider writes a whole
  conversation again when its lifetime changes). A lifetime the harness does not take stops the run (never rounded).
  The header of a run, its record, the conversation and the answer of the task say what was asked and where it came
  from; the "probably still warm" line of the next run reads it.
- **run-claude: `--prompt_cache_minutes=<5|60>`**, and how Claude Code is told, by its version: the block
  `prompt_cache` of the task's `_desc.yaml` - the setting `promptCacheTtl` in the session's `--settings` from 2.1.243,
  a variable for the whole session from 2.1.108, an error before. The version is the one the program reports (it
  updates itself in place, so the tool cache's version can be behind). One's own variables that would decide in the
  flag's place are not passed on to the session. Without the flag nothing changes.
- **The run reference names what a run was started with.** After the project, the conversation and the run,
  `CMETA_AI_RUN` carries `cache_minutes`, `mode`, `cmeta`, `aops`, `context`, `harness`, `model`, `effort`, `write`,
  `resumed`, `uses` and `host`, so that a gateway of one's own that asks for the reference (`run_header`) can keep the
  settings of a run with every line. The three first fields and every reader of them are as before.
- **run-ai declares its two limits of the context estimate as no secrets.** `max_context_tokens` (config
  `task-run-ai`) and the older `run_ai_max_context_tokens` (config `default`) are counts of tokens: only their names
  made the pages of the config keys hide their values. Their `configs` block now says `secret: false`, which an
  engine that knows the word honours (an older one keeps them hidden); `max_context_tokens` is declared there with
  its type and default.
- **`get-host--docker --ports_on=<address>` and UDP ports:** the ports of an instance published on an address of this
  machine instead of 127.0.0.1 - an explicit exposure (a node of a Kubernetes cluster of machines: the API, the
  kubelet, VXLAN), recorded with the instance (another address is another instance); `--ports=8472/udp` a UDP port.
  Without them nothing changes.
- **The pins of a run reach everything the run starts.** A version asked at the top
  (`--use.<storage key>.<param>=<value>`) holds for a sub-task of the same stack (the caller's context, as before),
  for **a run of its own** started inside a task - a call without the caller's context now takes the pins the caller's
  run was given, below its own `use`, and nothing else of that run - and for a run in another process or on another
  machine, as words of its command line: `ctask.use_words(ctask.run_pins(ctx))` (a pod, a host, a Slurm job). The
  engine keeps the pins given for a run apart from the machine's own defaults (`ctx['tasks']['use_run']`): a path of
  this machine's Python does not travel. `ctask.pins(ctx)` gives everything in force.
  `CMETA_TASK_INHERIT_PINS=off`: a run of its own takes nothing, as before.
- **The task engine says what a shared context hides.** In one run a storage key is one choice: a second request gets
  the first result whatever it asks. When it asks **another version**, the run now says so and keeps it
  (`ctx['tasks']['reuse_conflicts']`); `reuse_conflict` - a key of `config::task`, `--use.init.reuse_conflict=<word>`
  for one run, `CMETA_REUSE_CONFLICT` - is `warn` (the default), `all`, `error` (the run stops: an exploration must
  not measure another version than the one a variant names) or `ignore`. **A pin nothing took** - under a key that is
  no task's storage key - is said at the end of the outermost run, with the storage keys that did run
  (`ctx['tasks']['use_unused']`; `CMETA_TASK_UNUSED_PINS=off`). **A sub-task that fails gives its caller's state
  back** (params, local values, control, the results it took out of the run, the folder), as one that ends well
  always did (`CMETA_TASK_RESTORE=off`: as before). `docs/cmeta-aops/task-engine.md`: the three ways a task starts
  another one, and "Exploring versions side by side" - each variant a run of its own, the versions kept as entries of
  their own and switched by asking, what an exploration leaves for the requests after it, an environment of its own
  for a variant that changes a Python package. Tests: `test_task_pins.py`, `test_task_isolation.py`.
- **`set-wsl-network --check=<address> --peers=<addresses>`:** reads, without changing anything, whether other
  machines reach every port of WSL (mirrored mode) at an address of this machine - through cMeta's rule or a rule of
  the host merged into Hyper-V's firewall (Tailscale's `Tailscale-In` on the Tailscale address), for the profile of
  that address' network. A cluster over Tailscale then needs no administrator's prompt.

## 0.80.0
- **run-llama-cpp-server: `--mmproj`, a model that reads pictures.** The projector of a vision model (its second GGUF
  file) is served with it: `auto` takes the one the model's file names (`mmproj:` in its `_desc-<file>.yaml`), or a file
  of the artifact, or a path; the config key `mmproj` too. llama-server takes a projector from build 5331 (May 2025):
  the build cMeta detected decides, an older one is refused with the build to set up, a build without a number is
  asked itself. A projector is never taken as the model's file when none is named; a running server without the
  projector is not taken for one with it (`--swap`). The record and `--action=status` name it.
- **`get-host--docker --network=<name>`:** an instance on a user-defined network of the engine (made when missing),
  where instances reach each other by name - a cluster of instances; recorded in `access.network`, made again by
  `cx host up`.
- **A container template's own `run_flags:`** (every compute; a list, or per engine), before its compute overlay's -
  `get-host--docker` and `cx container run`: what every instance of a template needs (a cluster node's
  `--privileged`).
- **Every row of `cx host ls` / `cx host status` says where a host runs:** `via` (the host it is reached through - the
  machine of a container or a WSL instance, the parent of a phone), a container's `engine` and the `template` an
  instance was made from - what a page needs to show the instances under their machine.
- **The container engines through their cMeta tools:** `get-host--docker`, `cx container ...` and the commands of the
  host category for a container host (run, ssh, up, down, restart, snapshot) run the docker / podman program that
  `tool/docker` / `tool/podman` find on this machine - detected only, never installed from there; a container another
  machine carries keeps the engine's name, which that machine's own shell finds. Before, the engine was looked for by
  name in PATH, then in a list of install places.
- **`get-host--docker --network=host`:** an instance with the machine's own network (the engine's host network is
  never made or removed); `cx host up` starts it again without making a network.
- **`get-host--docker --engine_host=<socket or URL>`:** an instance made by an engine other than the default one of
  the machine (a Mac's colima VM: `unix://$HOME/.colima/<profile>/docker.sock`), through `DOCKER_HOST`; recorded in
  `access.engine_host`, which the host category's commands pass on (`-H` for docker, `--url` for podman).
- **New task `set-wsl-network`:** WSL 2's network mode on Windows - `nat` or `mirrored` (every distribution with the
  machine's own addresses, as a node of a cluster of machines needs) in the user's `.wslconfig`, its other keys kept,
  `--restart`; `--allow_from=<addresses>` lets those machines through the Hyper-V firewall of WSL (one rule, an
  administrator's prompt), `none` removes it - done only when the rule, read back, lets them in (a declined prompt is
  an error, not a success). Without a mode it says what is set, what is in use and what the rule lets in.
- **New tool `socket-vmnet` (macOS):** the network helper that bridges a Lima / colima VM to the Mac's network (its
  release archive, checked against its sha256, unpacked into `/opt/socket_vmnet` with sudo, where Lima looks for it).
- **`tool/open-ssh` reports the programs beside the ssh it found** (`features.paths`: `ssh-keygen`, `ssh-keyscan`,
  `ssh-add`, `ssh-agent`, `scp`, `sftp` - those present): a task takes `ssh-keygen` from there instead of looking for
  it by name.
- **`not_needed_on` in a tool's description:** `cx tool setup <tool> --status` says that the tool is not needed on this
  system, and why, instead of offering an install it would refuse (the NVIDIA container toolkit on Windows, where
  Docker Desktop passes the GPU through WSL2 by itself; on macOS). `--status` also reports the version a program prints
  now when the system's package manager upgraded it since setup cached it ("cached by setup as <version>").
- **`get-mlperf-endpoints-results`:** the rolling MLPerf Endpoints results (v1.0, the default): one branch per cohort
  of `mlcommons/endpoints_results` - `--cohort=<name>`, `--cohort=all`, or the newest by its name; v0.7 as before.
- **`clone-git` on Windows:** a repository holding names Windows refuses (`:` ...) is checked out without them (a
  sparse checkout; `windows_skipped_paths` names them) - git left the whole work tree empty before, and the task did
  not fail.
- **`tool/conda`** installs the `default_version` of its description; a prefix longer than a shebang line gets a
  launcher that runs conda with the prefix's Python.
- **`tool/gcc` on Debian and Ubuntu installs `gcc libc6-dev`:** a system set up without recommended packages (a
  container) had a gcc without the C headers, which the tool then refused, and reinstalling gcc did not help.
- Versions: conda 26.9.4, ray 2.60.0, ansible 2.21.6, llama-cpp 12613 (and `build-llama-cpp` b12613), docker 29.10.0
  (the client of Windows and macOS), nvidia-container-toolkit 1.20.2.

## 0.79.0
- **AI gateways with a key of their own for their clients: `client_key`.** An `ai.gateway` record may say
  `client_key: {header, secret}`: a gateway server reached over a network lets in only the machines that show it
  that key. `cx ai.gateway connect` gives it to each harness its own way (Claude Code a line of
  `ANTHROPIC_CUSTOM_HEADERS`, Codex `env_http_headers` with the variable `CMETA_AI_GATEWAY_CLIENT_KEY`, OpenCode its
  providers' headers) and returns `request_headers` for a task that asks a model itself; the catalog, the
  reachability check and `cx ai.gateway test` send it too; `cx ai.gateway ls` names its secret.
- **An open model's reasoning: `thinking_off`.** A gateway record of a model server says how a request turns the
  model's reasoning off (`{chat_template_kwargs: {enable_thinking: false}}` for llama.cpp, vLLM and SGLang); a
  pass-through inherits it, and `connect` returns it with the resolved `wires` - a task that asks a model itself adds
  it only where it is declared (a vendor's API may refuse a word it does not know).
- **`cx secret generate` on a token secret** gives it a random value (32 bytes, URL-safe) in its token file,
  owner-only, never printed, and prints its SHA-256 - what another machine keeps to check it.
- **`cx secret check` says OPEN** for a key file others can read (it said "ok" beside the note "readable by ...");
  `--fix` tightens it, as before; a status of its own (PLAIN, sealed) stays.
- **A detached server stands in its own state folder** (`run-llama-cpp-server`, `run-prometheus-server`,
  `run-openssh`): it stood in the folder of the command that started it, which could then not be moved or deleted on
  Windows. With words after `--` (they may name files by a relative path) where the command was given, as before;
  `--workdir` says where.
- **run-vllm-server: vLLM v0.34.0 by default** (`vllm/vllm-openai:v0.34.0`). vLLM 0.34 sizes its KV cache itself
  (its notes: best not to set `gpu_memory_utilization`): no share is passed unless the command line or the config
  names one; an earlier release, or an image whose tag names none, gets 0.85 as before. `container/vllm-cuda` on
  vLLM 0.34.0; `run-grafana-server`: vLLM's two boards from the tag v0.34.0.
- **`--swap`** for `run-llama-cpp-server` and `run-vllm-server`: a server that runs another model than the one asked
  for is replaced (without it, it is left as it is, and that is said); `run-llama-cpp-server --models="<a>;<b>"`
  with `--models_max=<n>` serves several models behind one port (llama.cpp's router).
- **The newest version of a tool installed from the files of its GitHub releases** (`latest_needs_assets: true`) is
  the newest tag whose release has them, read from the release page (no API): a build's tag comes minutes before its
  files. `tool/llama-cpp` says so.
- **tool/llama-cpp: 11707 -> 12590** (`program/build-llama-cpp` checks out `b12590` by default). Tools moved to their
  newest version: aiperf 0.14.0, ansible-lint 26.11.0, cloudflared 2026.11.1, docker-compose 5.8.0, flux 2.10.1,
  helm 4.3.2, kubectl 1.37.2, kubelogin 0.2.22, opentofu 1.13.9, rclone 1.76.0, sccache 0.19.0, terraform 1.17.2,
  yq 4.54.3. `tool/ansible`: `latest_limits` keeps `latest` below 2.22 (ansible-core 2.22 needs Python 3.13; the
  tool makes a Python 3.12 environment).
- **`cx host upgrade`** names the servers a host declares, which still run the engine from before the upgrade, and
  how to start them again (`restart_servers` in its result).
- **get-mlperf-training-results**: MLPerf Training v6.1 by default.
- **run-ai**: `--no_log` makes no `!AI` folder at all and asks nothing outside cMeta.
- **model** (task): two models asked for in one run no longer come back as the same file.
- **Tests** for the above; `test_tool_sizes` states the rule of the peak instead of an exact figure.

## 0.78.1
- **`ai-account-status` follows the gateway a run takes.** A gateway that passes the harness's own login on (an
  ai.gateway with `auth: {header: login}`, such as `local-login`) now reads that login - its address, its windows and
  its credits - instead of saying "API": the quota the run spends is the login's (Claude and Codex, the harnesses such
  a gateway serves). A gateway with a key, one without a key and one that is not on the machine are each named in the
  message, never their secrets. `--machine_default` with an empty `--gateway`: the gateway a run-ai run without a
  gateway flag takes on that machine (set-ai-gateway's choice; the general default only for claude, codex and
  opencode, as run-ai), given back as `gateway` and `gateway_how`. Without it an empty gateway is the login, as before.
  The shared browser component says the gateway (`Claude (you@example.com) via local-login: ...`) and, with the new
  optional `where()` of `mount`, the machine it checked.
- **`ai-account-status` reads an account the way the installed harness's version needs.** Its `_desc.yaml` now
  declares, per harness (`harnesses:`), the cMeta tool that finds it and the ways its account is read, the newest
  first, each with the harness version it starts at (`since`) and what was really read with it (`verified`). The
  task asks cMeta's own tool detection for the installed version (the `setup` task, nothing installed; kept in the
  task's log artifact and asked again when the program's file changed), takes the first way that is not above it,
  and says so in its answer: `harness_version`, `mechanism`, `mechanism_note` - new keys; `source` and every other
  key are as they were. A harness cMeta does not find is read the newest way (the answer says so); a version below
  every way is answered "not read for this version" with `return` 0, never an error of the run. The ways that
  start the harness start the program cMeta found. The four readers that existed are the first entries; when a
  harness changes, a way is added above them and they stay for the machines that run the older harness.
- **The concepts every change keeps, written down.** `docs/cmeta-aops/compatibility.md` and `AGENTS.md` §8.2: a
  tool, a task, a program or a page is a connector and an adaptor (never a replacement), backwards compatible by
  extension, following the version of what it wraps, working on old and unseen systems (reduced functionality
  rather than a failure; a forced configuration that is not available still fails), and never guessing. The
  skills `add-tool`, `add-task` and `add-program` end with the same check.

## 0.78.0
- **Prometheus reads a changed list without a restart: `run-prometheus-server --action=reload`.** The targets and the
  interval as the config says now: prometheus.yml written beside the one in use, checked with promtool, put in its
  place and read again by the running server (`/-/reload`); a list promtool refuses leaves the one in use as it was.
- **Grafana: data sources by name, a selector on every board, a sub-path, vLLM's official boards, a reload.**
  `run-grafana-server` draws from the Prometheus of `prometheus` (the default source) and the others of the new key
  `datasources` (`<name>=<URL>,...`: another machine's Prometheus); every board has a "Prometheus" selector over them.
  It is served under `sub_path` (`/grafana/ui` by default: `root_url` + `serve_from_sub_path`; live updates off), so a
  cMeta server can pass it through (cMeta 0.45: `cserver_proxy`). vLLM's own boards ("Performance Statistics", "Query
  Statistics" of vLLM 0.31.0) are declared in its `_desc.yaml` (`upstream_boards`: URL and SHA-256), downloaded once
  into the state artifact, checked and provisioned in a folder vLLM (`vllm_boards: yes|no`). `--action=reload` writes
  the provisioning again and has the running Grafana read it (its admin API; the password from the state artifact).

## 0.77.0
- **`cx host status` brings this machine's versions up to date.** A sync or an upgrade through `cx host` probes the
  host again afterwards, but none ever runs on the machine that runs them: the cMeta and AOps versions of this machine
  in `cx host ls` and on the hosts page stayed those of its last `cx host probe`, whatever was upgraded since. A live
  check now reads the engine and cmeta-aops installed here from their files (not from the running process, nor from
  an editable install's metadata) and probes this machine again - locally, a few seconds - only when they differ from
  what it recorded.

- **An agent that run-ai started says so in the artifacts it makes: `cmeta_task: run-ai`.** The generator record of
  a harness (`CMETA_GENERATOR`: the agent, its version, its model) now also holds, in a run of run-ai (cxai),
  `cmeta_task: run-ai`, the `harness`, and `ai_run`: the project the run started from, its conversation and the run.
  The project is named by its UIDs alone (`<category UID>::<artifact UID>`: `cx utils cref` finds it on any machine
  that has it) - an artifact that carries the record may be public while the project's name is not; a project that
  is a plain folder is left out. One helper (`ai_run_record` in `ctask.py`) for the seven harness tasks.
- **Prometheus and Grafana as tools: `tool/prometheus`, `tool/grafana`.** Each from its official release archive,
  checked (Prometheus against the release's `sha256sums.txt`, Grafana - the open-source edition - against the
  archive's `.sha256`), the whole distribution kept (prometheus and promtool side by side; Grafana's bin/, conf/,
  public/), Windows, Linux and macOS on amd64 and arm64. Nothing is started.
- **The numbers over time: the tasks `run-prometheus-server` and `run-grafana-server`.** Prometheus reads the
  `/metrics` of the servers it is given every few seconds (`--targets=<name>=<host:port>,...`; by default the AI
  gateway server, llama.cpp and vLLM of this machine) and keeps the readings (365 days by default); its configuration
  is written at every start and checked with promtool; `--action=status` shows every target up, or down and why.
  Grafana draws from it: Prometheus is provisioned as its data source and three boards in its folder cMeta - the AI
  gateway server (requests, tokens, the provider's cache, times, by route and model), llama.cpp and vLLM - written
  again at every start. It loads the Prometheus data source alone (each built-in data source is a program of its
  own), fetches no plugin and reports nothing home; on 127.0.0.1 anyone on the machine may look at the boards
  without signing in, the admin's password is made once and kept in the state artifact. Both: 127.0.0.1 by default,
  start / status / stop / restart, `--foreground` for a host that keeps them (`server: run`), their defaults in
  `config::task-run-prometheus-server` and `config::task-run-grafana-server`, everything in a state artifact; on
  Windows they start without a window, and so do the programs they start. `run-prometheus-server --action=import
  --file=<OpenMetrics with timestamps>` adds the past (promtool's blocks joined to its data, the server restarted, the
  import recorded); its status says since when it reads live (`scraped_since`), where an import must end.
- **A release kept whole may name its launcher in several places** (`common_release`: `member` as a list, the one
  under the archive's top folder taken): Grafana's folder was `grafana-v<version>/` and is `grafana-<version>/`.

## 0.76.0
- **A gateway that passes a harness's own login on: `auth.header: login`, and `upstream`.** An `ai.gateway` artifact
  named a place with a key of its own; it can now also name a pass-through - a server between a harness and the
  address its requests go to, one that logs or forwards them. `auth: {header: login}` says the harness keeps its own
  account and only the address changes: `connect` reads no secret, gives Claude Code the address alone (no key
  variable, no helper, no settings - the session stays a login session) and Codex a provider that asks for its own
  login (`requires_openai_auth`), and marks the run `own_login`; `set-ai-gateway` hands the mark on, and run-claude
  and run-codex then clean the environment as for a login run (a key of the user's own would go in the login's
  place; a login kept as a token stays). OpenCode has no recipe for it and is told so; `test` says it has no login
  to send. `upstream: <alias>` names the gateway a pass-through sends its traffic to: what the artifact does not say
  itself - the wires, the catalog, the secret's name, the models - it takes from that gateway, so they change in one
  place. A pass-through that names the task providing it (`provided_by`) and has no catalog to read must at least
  accept a connection: `connect` fails with the start command when nothing listens there. run-ai's note of a
  gateway session no longer says the claude.ai connectors are unavailable when the gateway passes the login on.
- **A run keeps its login or its gateway: `run_ai_config.gateway`.** A project recorded the harness, the model and
  the effort of its last run, and chose the gateway afresh each time: a session started with `-gw=<alias>` or `-ln`
  and started again without a flag went to this machine's default - another account, without a word. The choice of a
  run (an alias, or `login`) is now recorded with its harness and taken by the next run without a flag, before what
  the project declares (`ai_gateway`) and before the config; a flag changes it and is recorded in turn. A gateway
  that is not on this machine - recorded, named or configured - stops the run before anything is started, with its
  name and, for a recorded one, the two ways out (`-ln`, `-gw=<another>`): never another gateway or the login in its
  place. `-ln` together with a gateway flag is an error (it used to win silently). A bare `-gw` shows the gateways
  the harness can use and asks which one (Enter = this machine's default; `-q`, no console or no terminal: the
  default, as before). `--gw_default[=<alias>]` runs through the gateway and makes it this machine's default,
  `--gw_unset` removes the default; the same without a run: `cx ai.gateway default [<alias>] [--harness=<h>]
  [--unset]`, and `cx ai.gateway pick`. A dry run changes neither the config nor the record.
- **A declared server is stopped as it is started: `server: stop`, `cx host down <host> --project=<name>`.** A
  project of a host declared the command that starts its server (`server: start`, `cx host up <host>
  --project=<name>`); it may now declare the one that stops it. `cx host down <host> --project=<name>` runs it on the
  host unless nothing answers at `server.url` already, then checks that URL every 2 s until nothing answers or
  `--check_timeout` (30 s; 0 = no wait) runs out. The host itself is not touched - without `--project`, `down` stops
  a host, as before. A server that answers with an error, or not in time, counts as running. The rows of `cx host
  ls` / `status` carry `stop` beside `start`.
- **A host keeps the servers it declares: `server: run`, `cx host autostart`, and start-after-restart for any
  server.** The task start-after-restart kept two servers, the cserver and the ssh server. A project of a host
  artifact may now declare its server's command in the foreground - `server: run: <command>` (and `workdir`) - and the
  task keeps that server under the project's name on the machine the artifact is (`cx host whoami`): `--what=<name>`
  starts it, starts it again when it ends, stops it, and starts it after every restart, before anyone logs in. `cx
  host up|down <host> --project=<name>` go through the task for such a server (no `start` or `stop` command; a
  declared `stop` still ends one that was started another way), and `cx host autostart <host> [on|off
  --project=<name> | --ssh]` says and switches what starts after a restart there (`--ssh`: a host whose `access` says
  `server: start-after-restart`). The task has three new things for it:
  - **`off` and `on`, a switch that needs no administrator.** `enable` and `disable` register and remove a startup
    task, which on Windows asks for an administrator each time. `off` keeps the registered start and makes a restart
    pass it over; `on` makes it a restart's again, as registered (and registers what is not registered yet). A start
    that is asked for runs whatever the switch says. `enable` says what to do where Windows cannot ask (the session
    without a login).
  - **A stop the supervisor obeys.** The supervisor now ends its own server when `stop` asks, and goes. Whoever asks
    needs no right over those processes: a console that is not an administrator's, or a page served from another
    session, stops a server that was started without a login - no question for an administrator. A supervisor that
    does not go in 15 s, or one from before this version, is ended as before.
  - **A start by the system, without a window or in one: `start --window`.** On Windows a server that is not
    registered was started as a child of the command, and a command that is run with a time limit (`cx host up
    --project`, the Start of the hosts page) ends its children when it returns: the server was gone a second later.
    It is now started by the system as a process of its own (`start_by_system` in `ctask.py`, for any task that
    starts a server), without a window, with the account's own environment as after a restart. `--window` (`cx host
    up <host> --project=<name> --window`) starts it in a console window of its own, its output in it; closing the
    window stops it.
  `status --quick` says what is registered and runs without asking a port; `status` of a declared server asks it at
  its own URL.
- **A server at login, in a window: `--at=login` (Windows), `cx host autostart <host> login --project=<name>`.** A
  start after a restart runs in the session without a login, where a server has no desktop: what it opens (Far, a
  shell, a folder - from the cserver's pages) shows nowhere. `start-after-restart on|enable --what=<server>
  --at=login` starts the server when the user logs in instead, in a console window of its own in the user's session: a
  value of the user's own Run key (`cMeta <server> at login`) runs `<server>.login.cmd` beside the logs, so no
  administrator is asked, also from a page served in the session without a login. One or the other: the start at
  login switches the start after a restart off, `on` without `--at` removes the start at login, `off --at=login`
  removes only it, `off` both. `status` says `at login: ON`; the rows of `cx host autostart` say `at login`. Linux and
  macOS start a server at the boot (crontab) and refuse `--at=login`.
- **A kept server's cMeta command runs with `-q`, and `down` stops the supervisor of one that is down.** A supervisor
  has no terminal: a declared `run: cxt <task> ...` that asked which of several tools or models to take waited for an
  answer, ended, and was started again every 30 s. The supervisor now adds `-q` to a command that begins with `cx`,
  `cxt` or `cmeta` (not twice). And `cx host down <host> --project=<name>` of a kept server that does not answer still
  stops its supervisor, which may be waiting to start it again; a declared `stop` is then not run.
- **Which run a request comes from: `run_header` and `CMETA_AI_RUN`.** run-ai puts the cMeta artifact it runs from,
  its conversation and its run into `CMETA_AI_RUN` (`project=<cRef>;conversation=<id>;run=<stamp>`, percent-encoded).
  An `ai.gateway` artifact that names a header for it (`run_header: x-cmeta-run`) - a server of one's own that keeps
  a line per request - is sent it with every request: `connect` gives Claude Code `ANTHROPIC_CUSTOM_HEADERS`, Codex
  its provider's `env_http_headers` (the variable's name on the command line, never the value), OpenCode its
  provider's `headers`. A gateway without `run_header` is never sent it. The rows of `cx ai.gateway ls` carry
  `upstream`. The harness tasks ask for their gateway through one helper (`ctask.choose_gateway`): where the task
  set-ai-gateway is not found (a trimmed copy of cmeta-aops) a run is a login run, and a gateway asked for an error.
- **run-ai says what a run talks to.** Every run prints a `gateway:` line in its header before the harness starts:
  `none - <harness> on its own login, its own account pays` or the gateway's alias, its address, where a pass-through
  sends the traffic on (`-> <upstream>`) and who pays - with where the choice came from (a flag, the project's last
  run, its `_desc.yaml`, the config, the default).
- **A bare `-gw` works from the command line: an option may say what it means without a value (`bare`).** Since
  2026-10-30 an option that takes a value stops the run when it comes without one (`--version` instead of
  `--version=13.4`). run-ai's `-gw` and `--gw_default` take an alias and, bare, show the gateways to choose from -
  and stopped with "needs a value" (the tests called run-ai directly, not through the command line); a bare
  `--write` (all) too. A task now describes such an option with what its
  bare form means (`cli_params: {gw: {type: str, bare: "the gateways of this machine to choose from"}}`), and the
  task category lets it come bare: run-ai declares `gw`, `gw_default` and `write`, set-ai-gateway `gw`. And a list of
  gateways that finds its input closed (on Windows a `NUL` input looks like a terminal) takes this machine's default,
  as a run with `-q` does, instead of stopping; an empty line now stands between the list and its question.
- **run-ai's list of models through a gateway (`--list_models`, what the pages' AI context reads).** A gateway that
  passes the harness's own login on (`auth.header: login`) has no catalog of its own: it now lists the harness's own
  models, as the login does, instead of none. A gateway whose catalog does not answer - a model server that is down -
  says why ("no models: the catalog of the anthropic wire: ...") instead of an empty list.
- **A vLLM server on this machine: the task `run-vllm-server`.** vLLM's own container image (`vllm/vllm-openai`,
  v0.31.0 by default) with the GPU passed in (`--gpus all`, through `container-run`), its port published on this
  machine (8868; vLLM's 8000 stays inside), the models and vLLM's compiled kernels kept in the state artifact
  `local:vllm-cache` (mounted as the container's `/root/.cache`), `HF_TOKEN` passed through a temporary env file:
  `--action=start|status|logs|stop|restart`, detached or `--foreground` (a host keeps it so: `server: run`), a start
  that waits for `/health` and shows the container's last line meanwhile, a container of an earlier start that ended
  removed by its name. Its defaults - model, image, context, the share of the GPU's memory, served name, requests at
  once - in `config::task-run-vllm-server` (its `configs:` block).
- **run-llama-cpp-server: its defaults in a config, its numbers, its record in the foreground.** What a start takes
  when its command line does not say - the model, the file, the build (`compute`: the hardware), the context, the GPU
  layers, the alias, the requests at once - comes from `config::task-run-llama-cpp-server` (declared in its `configs:`
  block), else as before: a page of the server, or `cx config set`, changes what the next start serves, also for a
  server a host keeps. The server starts with `--metrics` (llama.cpp's own counters at `/metrics`). A server in the
  foreground writes its record too (`server.json`, gone when it ends), so `--action=status` knows what runs.

## 0.75.0
- **Sensitivity and access: a short course page, `cserver.cmeta.sensitivity`.** Eight lessons with Back / Next: why
  labels, labelling a repository and an artifact, the scope of a call, people and their records, writes under a scope,
  what you can see here, organising repositories, and a check. Lesson 6 is live: it asks the engine, inside the
  request, what the scope the host passed for the reader means for every repository (`cx repo scope`). A reader sees
  the repositories they read and never the names of the others; an administrator of the host
  (`misc.sensitivity_admin`) sees all of them; without a scope the list is shown only to the server's own machine, a
  browser past its password, or an administrator; the write column only where the engine limits writes (a site that
  keeps its own write rules passes none). It follows the shared theme and the cTuning.ai site's shell. Needs cMeta
  0.44 for the live lesson; older engines get a sentence.

## 0.74.0
- **A terminal that keeps its history asks the harnesses for their inline modes: `CMETA_NO_ALT_SCREEN`.** A harness
  on the terminal's alternate screen redraws its window in place, so nothing it shows reaches the history one scrolls
  back to: Claude Code's fullscreen renderer (its setting `"tui": "fullscreen"`, which Claude Code may save by itself
  after offering it) and Codex's TUI (on the alternate screen by default) left only the lines printed before them in a
  terminal that keeps a session's history - the AI sessions page records a session and replays it in every browser
  that attaches. Such a terminal sets `CMETA_NO_ALT_SCREEN=1`, and the interactive runs ask their harness for its
  inline mode: run-claude `CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1` (the classic renderer, whatever its settings say),
  run-codex `--no-alt-screen` (also on `codex resume`), run-hermes `--native` with `--tui` (its REPL is inline
  already) - never against what the run was given (`-c tui.alternate_screen=...`, `CLAUDE_CODE_NO_FLICKER`), and each
  run says it ("INFO: the main screen, as this terminal asks"). How, for each harness, is in one place: `main_screen()`
  of the task category's API; a harness without an inline mode (OpenCode) keeps its history inside itself. The same
  on every OS: `export CMETA_NO_ALT_SCREEN=1` in any terminal whose history should keep everything.

## 0.73.0
- **`cx host sync` looks before it changes anything: a file both sides changed stops the run, with a suggestion.**
  rclone's own rule for a file changed on both sides renames BOTH copies (`<name>.conflict1`, `<name>.conflict2`): the
  name is gone on both machines, and a run that aborts after such renames leaves it that way - with a `--resync` asked
  for, which brings back every file deleted on one side since the pair's last good run. Now a two-way sync:
  - **looks first.** Both sides are asked for the files changed since the pair's last good run (the host by its own
    Python). A file changed on both sides and different now is a conflict. One that loses nothing is settled and
    said: the same bytes, a copy that is the beginning of the other or holds its every line, a memory index (merged
    memory by memory). Any other **stops the run of that repository before anything is changed**, each shown with its
    two copies and a suggestion; the run ends with `STATUS: CONFLICTS` and exit code 1.
  - **`--resolve`** decides and the run goes on: `suggested`, or `here | host | newer | both | later` for every
    conflict shown, or the JSON file the stop wrote with a `choice` per file. What a choice replaces is kept first in
    the `sync-backup--<repository>` artifact of that side; `later` leaves a file as it is on both sides and the next
    sync asks again.
  - **`--conflicts=ask | ask-all | newer`**, or the new key `sync_conflicts` of the config artifact `host` for a
    machine's default: `ask` is the default; `newer` never stops - the newer copy keeps the name and the other stays
    beside it as `<name>.conflict1` on both sides. In every mode rclone is now told that the newer copy keeps the
    name, so a conflict the look could not see never takes the name from both sides.
  - **leaves the folders of open run-ai sessions out**, on this machine and on the host, and says so: a session's
    project and the `!AI` of the artifacts it may write are being written. The next sync after the session carries
    them. `--include_sessions` leaves none out; the session that runs the sync is never left out.
  - **leaves no name missing when a run fails.** What rclone had renamed goes back, each side its own copy; a file
    another process holds - it cannot be renamed or deleted - is left out of a second run and synced next time; the
    listings of the last good run stay the pair's base, also after an abort renamed them. A `--resync` is asked for
    a new pair only. A run that was cut - rclone's process ended from outside, the machine slept - is tried again
    by the same command.
  - **puts aside what an interrupted run left behind**, before it would travel as new files: rclone's temporary
    files of the transfers that were cut (`<name>.<8 hex>.partial`), and the copy such a run had carried of a file
    that was deleted or moved away on its own side afterwards (it was there when the interrupted run began, it is
    gone now, and the copy is unchanged) - that copy follows the file instead of coming back. Both go into the sync
    backup of their side and are named in the verdict (`LEFTOVER: ...`).
  - **`cx host conflicts [host] [--repos=...] [--diff=<path>]`** lists the files a sync stopped at, without
    connecting to any host, and shows what differs in one of them. **`cx host ls`** has a SYNCED column: when a
    host's pairs were last in step, and the repository that is apart.
  - The task `rclone-to-ssh` takes `rules_first` (filter rules put before its two lists) and `conflict_resolve`
    (`newer` by default for a two-way sync; `none` is rclone's own rule).
- **The named syncs (`cx sync`): a file changed on both sides keeps its name.** A two-way pair now runs with
  rclone's `--conflict-resolve newer`: the newer copy has the name on both sides and the other is kept beside it as
  `<name>.conflict1`, where every conflict used to rename both copies and leave no file under the name - a page
  served from it broke. The run still ends with `STATUS: CONFLICTS` and stops a chain, and its verdict says whose
  copy kept each name and what to do; only two copies with the same time have no newer one and are both kept as
  before.
- **run-ai: a session says where it writes, and a marker is trusted only while its process is the one that wrote it.**
  The marker of a live run (`!AI/log/<stamp>.running`) now names the folders the run may write (`areas`: the project
  and the `!AI` of the artifacts it uses) and the session gets `CMETA_RUN_AI_MARKER`, its own marker - what the sync
  above reads. A marker of this machine counts as a live run only when it is from after the machine's last start and
  its process did not begin after it was written: a process number is given out again after a restart, or once a
  run has died, and a marker left behind would otherwise say "another run of this project is running here" for
  good - and keep its folders out of every sync.
- **`cli_help`: what the words of a command line and the commands mean, said by the artifact that owns them.** A block
  of a `_desc.yaml` that the engine never reads, so nothing written there changes a run: `cli_params` stays the one
  place that says how a word is read (its type, its values, its range - checked at every run), and `cli_help` may not
  say otherwise. A task gives a line of help per word, or an entry (`desc`, `group`, `example`, `conflicts`, `needs`,
  `artifact` - the value is an artifact of that category ...); a program template the words its programs read; a
  category the plain words of its commands. Read by the cMeta CLI builder (a page that writes a `cx` command step by
  step) and meant for help. Given now by the categories program, tool and task, the tasks setup (every one of its 28
  words, the 15 that had no description included), compile-and-run-program and run-llama-cpp-server, the templates
  template-c-cpu and template-ck-program (`--repeat`, `--calibrate`, the sizes of PolyBench), and the programs
  llama-cpp, build-llama-cpp, test-ollama, test-flm, test-vllm, test-sglang, test-onnxruntime, test-openvino and
  model-cnn-ylecun-mnist-pytorch; a guard test keeps every `cli_help` readable and in agreement with `cli_params`.
  - **`choice` and `order`: the parameters of an experiment first.** `choice: build | run | [build, run] | true` marks
    a word that changes what is built or what is run (the target, the compiler and its flags, the input, the model,
    the sizes, the tokens to generate ...); a page shows those at once, part by part ("What is built and run", "What
    is built", "What is run"), before the words that say how the command proceeds (build again, skip a step, where
    the files go). `order: <number>` moves a word inside its part; `choice: false` keeps a word a program reads itself
    among the controls. A command's `only: build` ("Build only") leaves out the choices of the run.
  - **The words every program takes, described:** "Which model" (`--use.model.name`, the models with the tags of the
    program's model step), "Which compiler" (`--use.compiler-<language>.name`), `--compile.fast`, `.fastest`,
    `.flags`, `.openmp`, `.static`, `.debug_info`. A template's word can be meant for some of its programs:
    `programs: [<name patterns>]`, `if_read: true` (the programs that read it themselves).
- **`cx task run model --filedesc=<file>` works** (a file of a model artifact, named as its `_desc-<file>.yaml` is,
  with or without `.yaml`): it ended with a NameError. **`cx task run run-llama-cpp-server --filename=<file of the
  model>`** takes that file of the model artifact, as its help says; it handed the name to the model task as the path
  of a local file, which was refused. A GGUF file of the machine given by its path is still served as it is.
- **The file cache with several places: a place that is away is said, never silently replaced.** `file_cache` (and
  `hf.cache`) of the task config can name several folders - a large USB drive first, a folder of the machine's own
  disk after it. While the first was away, a model was downloaded again into the second without a word, and a single
  place that was away ended in a download into a folder called `None`. The rule now, one function for
  `get-hf-model`, `get-hf-dataset`, `clone-git-to-cache` and `tool/hf` (`file_cache_folder` of the task API):
  - a place that is there is used; one whose last folder is missing is made - that folder only, so a path of a drive
    that is away never becomes a folder of the machine's own disk;
  - a place that is away (its drive is not connected, its parent folder does not exist) is passed over for the next
    one, with one line: `WARNING: the file cache X:\... is not available (the drive X: is not connected): using D:\...`;
  - what is asked for - a model, a dataset, a clone - is taken from the place that has it already, before a second
    copy is made in the first one;
  - no place of the list there: the run stops and says what to do (connect the drive, or name a second place).
  A drive that is there but does not answer yet (Windows, after a standby) is given three seconds. The key
  `file_cache` is now described among the keys of the task config, and `--use.init.hf.cache=<folders>` names the
  Hugging Face cache of one run, as `--use.init.file_cache` does for the file cache (the init task refused it).
- **New tool `thunderbird`: Mozilla Thunderbird upgraded through the system's own channel, in the update channel it
  follows (the monthly release or the ESR).** `cx tool setup thunderbird --status` tells the installed version and the
  newest one of its channel, `cx tool upgrade thunderbird` brings it there, `cx tool install thunderbird` installs the
  release (`--with.channel=esr`: the ESR). Nothing is copied into the cMeta cache, and an upgrade never switches the
  channel (a profile is not opened by an older Thunderbird).
  - **The channel** is read from the installation: `channel-prefs.js` and the Uninstall entry on Windows (which also
    gives the language), the cask or the `esr` of `--version` on macOS (Mozilla's app keeps it in
    `ChannelPrefs.framework`), the snap's tracked channel or the distribution's package on Linux.
  - **Linux:** the snap (`snap refresh`, refused while Thunderbird runs; `esr/stable` for the ESR), else the
    distribution's package with apt or dnf. **Windows:** winget, the package of the channel and the language
    (`Mozilla.Thunderbird[.ESR][.<language>]`); a Thunderbird that winget does not link to its package (installed by
    Mozilla's own installer) gets that package installed over it, in its folder. **macOS:** Homebrew's cask
    `thunderbird` or `thunderbird@esr`.
  - **The newest version** is the one the system's channel gives - the snap's channel, apt's candidate, dnf, winget's
    package, the cask - so that an upgrade brings exactly it (setup detects the tool again at that version); Mozilla's
    product details where none answers, and as a note when Mozilla is ahead (on 2026-11-17 Fedora 44 offered 157.0
    and a Windows machine's winget 159.0, Mozilla 160.0). When apt's or dnf's refreshed lists offer another version
    than the one asked for, nothing is installed and the error says to run the upgrade again.
- **`tool/firefox`: an upgrade brings the version `--status` names, on every system.** Its newest version was
  Mozilla's on Windows, macOS and with apt, while setup detects the tool again after an upgrade at the version it
  asked for - so whenever winget, the cask or the distribution was behind Mozilla, the upgrade succeeded and then ended
  "not found after the upgrade". The newest version now comes from the system's channel, as for `thunderbird`
  (`winget show`, `brew info`, apt's candidate, dnf, the snap; Mozilla's as a note when it is ahead), and so do the
  other lessons of that tool: winget's package of the installation's language (and ESR) from its Uninstall entry, a
  Firefox winget does not link to its package installed over in its folder, the cask adopting an app from Mozilla's
  disk image (`brew upgrade` failed on it), Homebrew without its own update before an install, the version on macOS
  from `application.ini` (a quarantined app's `--version` waits for Gatekeeper), apt's refreshed lists checked against
  the version asked for, and dnf (Fedora) beside snap and apt.
- **`tool/google-chrome`: the same.** Its newest version was Google's version history on every system: on 2026-11-17
  it listed 158.0.8127.37 for Windows and macOS while winget and the cask offered 157.0.8103.79, so `--status` called
  an up-to-date Chrome outdated and the upgrade ended "not found after the upgrade". Now the system's channel answers
  (`winget show`, `brew info`, apt's or dnf's candidate from Google's repository), Google's history for a missing
  Chrome on Linux (its current package is installed) and as a note when it is ahead; a Chrome in Program Files that
  winget does not link is installed over (one of the user's own folder is left to update itself); the cask adopts an
  app from Google's disk image; Homebrew without its own update; the version on macOS from `Info.plist`; apt's
  refreshed lists, dnf and the downloaded package checked against the version asked for.
- **`run-ai`: Codex's own state stays in its home, as every harness's store; what travels is the session's file.**
  Until now run-ai put Codex's SQLite state into the project by default (`CODEX_SQLITE_HOME=<project>/!AI/codex`), beside
  the copy of each session's rollout that has travelled in `!AI/sessions/codex` since 0.63.0. The databases did not do
  what was meant: pointed at a new folder, Codex rebuilds its index from every rollout of the machine, so each project
  held the list of all the machine's sessions (299 threads in one project, 2 its own); Codex's shared background server
  writes into the folder it was started with, so for days the sessions of every project were recorded in one project's
  folder, its files open; and a fixed-name database that two machines change is a conflict in a sync (a bisync aborted
  on one on 2026-11-17). Now:
  - **`--codex_state` defaults to `home`.** Nothing is written into `!AI/codex`; a folder of earlier runs is still read
    for their sessions (a thread's history comes from the store that holds the most of it) and can be deleted when its
    conversations are over. Sessions made under the old default go on: Codex resumes a session from its rollout alone
    and lists it in its own store again, history whole (tried: one made with the state in a project, resumed at home).
  - **`--codex_state=project`** still gives a self-contained folder; an interactive session then runs with
    `--no-daemon`, so that it owns the folder and lets go of it. Another value is refused.
  - **Codex's own memory across sessions is off for a run** (`--disable memories`; `-- --enable memories` on your word):
    it is drawn from every session of the machine, and a run's context is what run-ai hands it. Off in Codex
    0.163-0.169 anyway; said so that a changed default cannot switch it on.
  - **An interactive run says when its session is in no store run-ai reads** - Codex's background server filed it
    elsewhere. Once, on a machine where interactive Codex sessions ran under the old default, with none open:
    `codex app-server daemon stop`.
  The other harnesses were already this way: only Codex's store was ever pointed into a project.

## 0.72.2
- **An interactive Claude Code session opens with its prompt again.** `run-claude` puts `--` before the trailing
  prompt of an interactive session (or before the request to read its file). Claude Code's `--add-dir` takes several
  values, so with the directories `run-ai` adds for each artifact of the AI context the prompt was read as one more
  directory, and the session opened without its first message. A non-interactive run is unchanged: its prompt goes
  through stdin.

## 0.72.1
- **A reference recording names neither the machine nor its folders.** The facts a `--check_output` recording keeps
  (`recorded` of `case.json`) no longer hold the host's name, and every absolute path of the recorded command line and
  parameters - a Windows drive path or a POSIX one, quoted or not, after a flag such as `-I` - is reduced to its last
  part (`recorded_facts` and `path_neutral` of compile-and-run-program): a reference is meant to be published. The key
  and the digests of a case are unchanged, so a case recorded before still validates.

## 0.72.0
- **`cx secret call`: a Python function called with the value of a token secret.** `cm.access({'category': 'secret',
  'command': 'call', 'arg1': <alias>, 'func': f})` opens the value (the password asked for a password-protected
  secret, at a terminal), calls `f(value)` inside the command and returns the dictionary `f` returns - the value is
  never printed, written or returned, as with `run`; from the command line there is no function to call. For a cMeta
  component that needs a token in its own process: the engine's `cx repo pull hf://<owner>/<name> --identity=<alias>`
  fetches a private or gated repository of the Hugging Face Hub inside such a call (cMeta 0.43).
- **A dataset can be a whole set of inputs: sub-datasets.** `sub_datasets:` of a dataset's `_desc.yaml` names
  them in order (the first is the default), each with its `files` (all of them, in the order a program takes them;
  a file of the folder that is not listed is not taken), the `number` it stands for, its `tags` and a `desc`.
  The files of a sub-dataset are in `files/<name>/` of the artifact when
  they are kept with it; the others come from the folder the dataset's `uses:` task prepares (`path_root` of its
  result, a folder per sub-dataset - one download for the whole set). The `dataset` task takes one as
  `<dataset>/<name>` (`--dataset=ctuning-adpcm/adpcm-0007`), `<dataset>/<name>/<file>`, or as the file
  (`--dataset_file=adpcm-0007`, `adpcm-0007/data.adpcm`, or a file of the default one); without a name the first,
  or a choice on a console (`-q`: the first). Its result adds `sub_dataset` and `sub_datasets`; `template-ck-program`
  reads the order of a sub-dataset's files too. Datasets without `sub_datasets:` are as before. The task has a
  README now. Made for the cTuning MiDataSets of cmeta-ck-legacy: one dataset per kind of input (`ctuning-adpcm`
  with its 20 inputs) instead of an artifact per input.
- **A summary after every program run.** `compile-and-run-program` prints a block of sections set apart by a rule
  of `=`: the standard output of the run when the run kept it, the standard error when there is one, the summary -
  the program and its command, the targets, OK / FAILED / TIMED OUT with the exit code, the run time and the
  kernel time, the host and its CPU (a CUDA run: the GPU, driver and CUDA; an OpenCL run: the devices), the tools
  with their versions, the input (dataset, sub-dataset, file, size), the command line, the outputs with their sizes
  and their folder, the build folder (built now or reused) and its scripts, the checks, and on a failure the error -
  and the stats the program collected (its result files key by key: xOpenME's times). The same is in the result as
  `summary`; `--summary=no` keeps the console quiet. A program's hooks add to it (`customize_summary(ctx, summary)`):
  `template-ck-program` adds the CPU comparison of PolyBench/GPU, the OpenCL device of the run, PolyBench's size,
  and the output CK redirected into `tmp-output1.tmp` / `tmp-output2.tmp`.
- **`task/upload-to-hf`: a folder or a file uploaded to a Hugging Face Hub repository** (a dataset, a model) with the hf
  CLI - the repository made when it does not exist, the files uploaded (`hf upload`, resumable), the gating set
  (`--gated=manual|auto|no`: made private, filled, then gated and public in one step) - every command with the access
  token of a cMeta secret in its environment alone, through `cx secret run` (`--secret=<alias>`, else the token secret
  that declares `service: huggingface`), as `upload-to-pypi` does for PyPI. `--dry_run` prints the commands.
- **Every program answers to `--dataset` and `--dataset_file`.** A dataset step of a run (`task: dataset,...`) that
  does not name its own `name` and `filename` takes the program's `--dataset=<dataset>[/<sub-dataset>]` and
  `--dataset_file=<file>` (compile-and-run-program adds them when the run's steps are assembled): `cbench-automotive-susan`
  takes `--dataset=ctuning-image-pgm/image-pgm-0007` with no change to it; a step with its own values keeps them.
- **`get-hf-dataset` fetches a folder of a repository** (`filename: adpcm/*`, a glob of `hf download --include`,
  quoted so the shell leaves it alone; the result's `path` is the folder); the dataset task's `sub_datasets_folder:`
  names where the sub-datasets are inside what `uses:` prepares, so one Hub repository with a folder per kind serves
  many datasets, a kind at a time (`ctuning/cTuning-MiDataSets` for the 23 kinds of cmeta-ck-legacy). A README for the
  task (it had none). A gated or private repository needs `hf auth login` once; the cache entry is per repository and
  files, as before.
- **`upload-to-pypi` and `upload-to-hf` with `--window` under `-q`**: a quiet run (no selection asked) that names
  `--window` still gets the console window for the password of a password-protected secret.
- **The reference outputs of a program: the category `program.output` and `cx program run ... --check_output`.** An
  artifact per program (the program's alias; `output_check.artifact` names another program's when shared), a case per
  command, dataset, sub-dataset, file and the parameters that matter - a folder named by a UID with `case.json` (the
  key, the facts of the recording: date, host, CPU/GPU, targets, tools, the command; every output file with its size and
  three digests) and the files themselves when they are small (10 MB). `--check_output` compares the run's outputs with
  the case of the same key found in any repository, or records one when there is none; `=validate` (an error without a
  reference), `=record` (with `--overwrite_output` over an existing case), `=no`; `--output_repo=<repo>` receives a
  recording (`local` by default, as CK did). A file is the same by its digest, or but for the line ends or the spelling
  of NaN, or - with `output_check.tolerance` - when every number of a text file is within it; a file the reference lacks
  is added to it; a difference fails the run (the verdict in the summary's `check:` lines and the result's
  `output_check`). `output_check:` of a program's `_desc.yaml` (and of `updates_cmd.<cmd>`): `files` (default: the
  output files minus what the run printed and its times), `key_params` (dotted, `compile.size`), `tolerance`, `skip`,
  `artifact`; a `customize_output_check(ctx, rules)` hook (`template-ck-program` adds PolyBench's size and dump).
  The references of a repository on the Hugging Face Hub: `cx repo pull hf://...` (cMeta 0.43), `--output_repo` it,
  `upload-to-hf` it back.
- **The parameters of a run in its reference outputs and its summary; CK's calibration of the kernel's repeat.** A
  case's key takes `key_values` too (`output_check.key_values`, or a hook's: values given as they are) and the facts
  of a recording keep the request's parameters (`params`: `--repeat`, `--compile.*` ...), the calibration and the
  times; `output_check.invariant_of_repeat` says the output does not depend on the repeat. `template-ck-program` puts
  in the key the defines the program was built with (`compile.d.<NAME>`, with `--compile.size` / `n` / `precision` /
  `dump` applied - every define it declares but XOPENME and WINDOWS: PolyBench's NI, NJ ..., DATA_TYPE) and the
  kernel's `repeat` (CK's CT_REPEAT_MAIN; after a calibration, the one it settled on), and prints them in the summary
  (`defines:`); `--compile.n=<N>` makes every array dimension N (square arrays, as CK's N did), `--compile.precision=
  float|double` sets DATA_TYPE. `--calibrate[=<seconds>]` of `compile-and-run-program` raises the repeat until the run
  lasts about the target (4 s as CK's calibration_time; `--calibrate_max`, 10 rounds as its calibration_max; a given
  `--repeat` is the start): CK's rule - under half a second tenfold, within 0.8 and 1.4 of the target done, else
  scaled by target / time -, the time from `execution_time` of a result file (xOpenME) else the run's wall time; the
  summary's `calibration:` and `params:` lines, `calibration` in the result and in the case; a calibration that does
  not settle fails the run, as it did for CK. The program's `local_vars.repeat_param` names another parameter than
  `repeat` (9 + 5 tests).
- **Reference outputs that hold across devices, compilers and architectures.** `output_check.ignore_lines`
  (regular expressions): the lines of a text output that match are left out of every comparison - its digests and
  its numbers - while the file is kept whole; the case records the patterns. A file neither the reference nor the run
  made is the same; a recording restores the identity file (`_cmeta.yaml`) of a program's artifact that lost it (a
  folder without it is found by no machine). `output_check.tolerance_abs`: the absolute floor of a numeric
  comparison (default: the tolerance), one step of the last digit a program prints. `template-ck-program`:
  PolyBench's dump is compared only when the arrays are dumped, within a relative `tolerance` of 1e-6 and a
  `tolerance_abs` of 0.01 - the step of the 2 decimals it prints (x86 and arm64 round fused multiply-adds
  differently; a program's own overrides them); the other run parameters of a program's environment (`{{local.params.<name>|<default>}}`, the
  codelet's `--time`) are in the key. The summary tells the files the same from the files added to a reference.

## 0.71.0
- **A program without hooks of its own takes those of the template it inherits: `program/template-ck-program`, the
  hooks of programs converted from the Collective Knowledge format** (cBench, PolyBench/C, PolyBench/GPU, the codelets
  of the CK paper). `select-program` gives a program without an `api_v1.py` the hooks of the first artifact of its
  `inherits` list that has one (`selected-program.api_from` names it), so a family of programs shares one module
  written once. A program with hooks of its own keeps them, and `template-c-cpu`, which every program inherits, has
  none: the programs that inherit only it are unchanged. The template does what CK's pipeline did around the command
  line, on the host CPU, CUDA and Android: the `WINDOWS` define of a Windows build, GNU C89 for sources written before
  C99 with GCC and clang (`ck_legacy_c`), PolyBench's sizes and array dump as compile parameters
  (`--compile.size=mini|small|standard|large|extralarge`, `--compile.dump=yes|no`, each a build of its own), a number
  or several files of the dataset on the command line, files of the program in the run folder (pushed to a device),
  standard output and error into CK's `tmp-output1.tmp` and `tmp-output2.tmp`. Its README lists the `local_vars` it
  reads.
- **The `dataset` task returns a dataset's files in its order and the number it stands for.** Beside `path`: `files`
  (the `files:` list of the dataset's `_desc.yaml` first, then the others by name; the first is the default file -
  without a `files:` list the first by name, as before), `path_files`, `number` (the `number:` of its `_desc.yaml`, for
  a dataset that is a number on a command line) and `artifact_au`. `--filename` also picks one of the files of a
  dataset prepared by its `uses` (a capsule fetched on demand). Datasets without these keys are selected as before.
- Tests: `test_ck_program_template.py` - the template's hooks offline; `select-program` and the `dataset` task
  through the engine.
- **C programs build for the `opencl` target: new `tool/lib-opencl`, the Khronos OpenCL headers and the library to
  link.** The headers of the pinned release of KhronosGroup/OpenCL-Headers go into the tool's cache entry on every
  OS; the library: on Windows `OpenCL.lib`, the import library of the `OpenCL.dll` the GPU drivers install, made from
  the export list of the Khronos ICD loader of the same release (`loader/windows/OpenCL.def`) by the archiver of the
  program's C compiler (MSVC's `lib.exe`, clang's `llvm-lib`) - the loader is not built; on Linux the system's ICD
  loader (the one `tool/opencl` found, `cx tool setup opencl --install`); on macOS the SDK's OpenCL framework
  (`OpenCL.tbd`); for Android (`android-gpu`) a stub `libOpenCL.so` with every function of the same export list,
  built once per target triple by the program's NDK compiler - only to link against: the device loads its own
  `libOpenCL.so` (the same soname) at run time. iOS is refused (no OpenCL). A program sets it up after its compiler.
- **`opencl` is handled like `cuda` for what runs on the host:** `lib-xopenme` and `lib-polybench` take it (and
  define `WINDOWS` for a Windows build), `setup-run` adds the run-time library paths, and `template-ck-program`
  defines `WINDOWS` and gives a CK OpenCL program its platform and device (`ck_opencl_device`:
  `CK_COMPUTE_PLATFORM_ID`, `CK_COMPUTE_DEVICE_ID`) - the first GPU the `opencl` target found, or
  `--opencl_platform=<n>` and `--opencl_device=<n or a word of the device's name>` (`--opencl_device=intel`).
- **`android-gpu` is a device target for the libraries and the CK template too:** `lib-xopenme` and `lib-polybench`
  take it (Android library names), and `template-ck-program` pushes a program's run files (an OpenCL kernel) to the
  device for any `android-*` target.
- **`template-ck-program`: a real check for PolyBench/GPU (`ck_cpu_check`).** The CK versions of the CUDA and OpenCL
  kernels had their CPU reference in a comment, so their "Non-Matching CPU-GPU Outputs" count compared the GPU's
  result with memory never computed; the converted sources put that block under `#ifdef CK_CPU_CHECK`, which the
  hook defines unless `--compile.check=no` (a compile parameter: CK's behaviour is a build of its own).
- **`nvcc` refuses a CUDA before 13 on a Linux system with glibc 2.41 or newer, with the reason.** glibc 2.41 declares
  the C23 functions `cospi` and `sinpi` (2.42 also `rsqrt`) with its exception specification, the headers of CUDA 12
  and older without it, so nvcc stopped on every `.cu` file ("exception specification is incompatible with that of
  previous function cospi"). Such a toolkit is now skipped when found and not installed, as a CUDA 13 on a Maxwell GPU
  is: "CUDA 12 cannot compile against the glibc 2.43 of this system ... CUDA 13 can (or build in a system or container
  with glibc 2.40 or older)". `--use.nvcc.with.any_glibc` keeps it (headers patched, a build for another system).
- **`gcc` and `gcc-cpp` install an older version on Debian and Ubuntu.** A version the system's compiler does not
  have - nvcc takes an older host compiler: CUDA 11.8 gcc < 12, 12.9 gcc < 15 - installs the newest `gcc-N` /
  `g++-N` package of the distribution in it, beside the system's compiler (`common_deb.apt_versioned_package`);
  before, the setup stopped with "failed to setup tool gcc with version <12" ("apt install gcc=<12" means nothing to
  apt). Without a version, or with no package in it, the plain package as before.
- Tests: `test_opencl_programs.py` (lib-opencl's archives, import library, loader, Android stub and refusals; the
  OpenCL device, the CPU check and the device files of the template; the libraries on `opencl`),
  `test_gcc_versioned_packages.py`, `test_nvcc.py` (the glibc rule).

## 0.70.2
- **`ai-account-status` names the account a quota belongs to.** Beside the quota, the identity of the login it was
  read with: `Claude (you@example.com): 5h: 94% remaining`, or `Codex (API): ...` for an API credential or a selected
  gateway; `identity` holds an allowlisted `kind` (login / api) and `label`, `account.authType` says login or api where
  the adapter can establish it, and a missing identity is shown as unavailable or unknown - never guessed from another
  harness or an older saved account. Claude's address comes from the read-only OAuth profile endpoint with the same
  token as the quota request (its local `oauthAccount` cache can belong to a previous login); Codex from its
  app-server's `account/read`; OpenCode from its selected provider's own login (an API credential shows `API`, any
  provider of its store, no longer only openai/anthropic); OpenClaw when its status reports one. No key, prefix or
  credential fingerprint is ever shown.
- **`show_identity` (config `task-ai-account-status`, yes by default): identities off for every app of a cMeta home.**
  `cx config set task-ai-account-status --meta.show_identity=no`, or on /settings; no restart. When off, addresses and
  names are left out of the returned data and of the cache written from then on, not hidden by the page; a call can
  still pass `show_identity=False`. The config takes yes/no as well as true/false.
- **Codex: a login switch in the same `CODEX_HOME` refreshes the cached status** (the cache key follows its
  `auth.json` and `config.toml`), and the app-server it starts never sees the provider variables of an API key.
- **The live display of a named sync no longer loses the last output of a run.** When a command's last lines landed
  as it ended, the display's reader could see the end before reading them and stop - about one run in ten lost its
  final line from the screen (the log always kept it). The reader now reads to the end once more after the stop. A
  test makes that moment deterministic; the existing live-log test failed now and then for the same reason.

## 0.70.1
- **`cx secret settings <alias>`: the git settings of an identity as pairs.** What `cx secret use` writes into a
  clone - `user.name`, `user.email`, `core.sshCommand` (the key's path, `IdentitiesOnly`), the signing key and its
  format, `commit.gpgsign`, the allowed signers - returned and printed as pairs, paths and names only, never a key's
  content; an ssh identity (a key alone) gives `core.sshCommand`. It is what the engine's `cx repo pull
  --identity=<alias>` takes to clone a repository with that identity and keep it in the clone.

## 0.70.0
- **New task `reboot-to`: restart into another system of the firmware's boot menu, once or always, on Windows and
  Linux.** Without `--os` it lists the systems (Windows Boot Manager, ubuntu, ...) numbered and asks which one;
  `--os=<word>` names it (`cxt reboot-to ubuntu`), `--list` shows the word of each (`--all`: every boot entry),
  `--always` puts it first in the boot order, `--cancel` takes back a "once", `--reboot=no`, `--dry_run`.
  - **How:** the firmware's own variables, `BootNext` (once) and `BootOrder` (always), read and written by the
    task's `uefi_boot.py` with the standard library only (Linux: efivarfs; Windows:
    `Get/SetFirmwareEnvironmentVariableExW`) - the same list on both systems, whatever the language of Windows. The
    firmware starts the loader itself, so BitLocker sees nothing new; never GRUB's chainload.
  - **Rights:** only an administrator reads or changes them on Windows: from another console Windows asks (UAC)
    for the helper - once when `--os` names the system. On Linux everyone reads them and `sudo` writes. Only
    `uefi_boot.py` runs with those rights; the restart is the task `reboot`'s, after a question (`--yes` skips it).
- **`reboot-to --grub` (Linux): the choice in GRUB's menu.** Once: `grub-reboot` (GRUB's `next_entry`); `--always`:
  GRUB's saved default (`grub-set-default`, `GRUB_DEFAULT=saved` set once with `update-grub`); `--grub_timeout=<s>`
  shows the menu at every boot; `--cancel`, `--list` (the menu, its default, the next boot), `--dry_run`. Entries by
  their GRUB id. The firmware is set to start GRUB when it would not. `--grub` = `--via=grub`; a machine's own default
  in `config::task-reboot-to` (`via: grub`).
- **New task `system-ssh-server`: the system's own OpenSSH server of a Linux machine, keys only.** `enable` installs it
  when missing, writes `/etc/ssh/sshd_config.d/50-cmeta-keys-only.conf` (checked by `sshd -t`), allows the fleet's key
  of this machine (`cx host whoami`, `cx host key`; or `--host`, `--key`) and starts it at every boot (`ssh.socket` on
  Ubuntu); `status`, `disable`. It runs before any login and without the cMeta repositories - for a machine whose
  repositories are on a drive unlocked later; elsewhere `start-after-restart --what=ssh` stays the way.
- **New tools `firefox` and `google-chrome`: browsers upgraded through the system's own channel.** `cx tool setup
  <tool> --status` tells the installed and the newest version; `cx tool upgrade <tool>` brings it there - nothing is
  copied into the cMeta cache, since a browser's profile and updates follow the system's installation.
  - **Linux:** Firefox through its snap (`snap refresh`, refused while Firefox runs - snap waits until it is closed)
    or the distribution's package (apt); Chrome through Google's apt repository, or Google's `.deb` where Chrome is
    missing (it adds the repository), dnf with the rpm.
  - **Windows:** winget (`Mozilla.Firefox`, `Google.Chrome`); **macOS:** Homebrew's casks.
  - **Versions:** `--version`, or on Windows the files beside the program (Firefox's `application.ini`, Chrome's
    version folder), since there they print nothing to a console. The newest: Mozilla's product details or the snap's
    tracked channel; Google's version history per platform.
- **`tool/nvidia-driver` on Linux: a first install, Secure Boot, and a check of what the build needs.**
  - **A first install:** with no driver running (`nvidia-smi` cannot answer), the GPU is found on the PCI bus and its
    compute capability comes from its chip's code name.
  - **Secure Boot:** no longer refused - the module is signed with a key the firmware has enrolled (Ubuntu's
    `/var/lib/shim-signed/mok` pair, the one its DKMS signs with, or DKMS's own), and the signer is checked after the
    install.
  - **Can it be built here?** Checked before the download and shown by `--status`: the gcc of the kernel's major
    version (`gcc-<major>` used when the default is another one), make, the kernel headers, DKMS, Secure Boot and its
    key, the distribution's driver or its leftover user-space packages (the `apt purge` to run), and the known build
    failures of a branch on a kernel (`known_build_failures`). The install prints the table and stops on a failure.
  - R620 / CUDA 13.5 known for the messages.
- **`tool/tailscale` on Linux through Tailscale's own installer** (its package repository and the system service),
  no longer Homebrew - a VPN daemon needs root and the tun device. **`start-tailscale-service` on Linux:** tailscaled
  enabled at boot, and a first `tailscale up` (the login link printed; `--hostname`, `--operator` - this user runs
  `tailscale` without sudo - and `--timeout`).
- **`--status` shows the notes of a tool's `latest_version`** (task/setup): what the tool found about installing it here.
- **`cx host push` / `sync`: a repository plugged from another drive is taken from where it is registered.** A host's
  sync entry without `local` assumed `<this cMeta home>/repos/<name>`; a home whose repositories are plugged from
  elsewhere (a dual-boot Ubuntu plugging the Windows drive's) got "local directory ... not found". Now the folder of
  the repository registered here under that alias, and the old path when there is none.

## 0.69.1
- **New task `lid-close-action`: what closing a laptop's lid does.** A laptop reached from elsewhere must keep running
  with its lid closed. Actions `status` (the default), `disable` (closing the lid does nothing) and `enable` (what it
  did before); `--power=ac` (the default), `battery` or `both`.
  - **Windows:** the active power plan's `LIDACTION` (powercfg). `disable` keeps the values it replaces in
    `log::local:lid-close-action` and `enable` puts them back; with nothing kept, `--to` (sleep by default).
  - **Linux:** a drop-in of this task for systemd-logind (`/etc/systemd/logind.conf.d/50-cmeta-lid-close-action.conf`,
    sudo), and logind asked to read it again - never restarted, since that may end the graphical session. `enable`
    removes the file. `status` names the programs that hold the lid switch.
  - **macOS:** `pmset disablesleep`, which governs all the sleep of the machine. `enable` puts back only what this
    task's `disable` changed.
- **`start-after-restart`: `stop` from a console that is not an administrator's ends the servers too.** The
  servers of a start without a login run in a session such a console may not reach; the stop failed without a word.
  Windows now asks for an administrator, once for all the servers, and `stop` says when a server still runs.
- **`start-after-restart`: `disable` only removes the start after a restart.** Servers running now keep running, and
  `disable` says so; `stop` ends them. One question for an administrator for all the startup tasks, not one per
  server.
- **`cx host status`: the ssh server of every ssh host, this machine's too, and where a browser opens a server.**
  - **`ssh` in each ssh host's row:** for another machine, its own banner check. For this machine, whose check says
    only "here", its declared address and port are asked for their banner too.
  - **`browse` in each declared server's row:** `server: browse:` when declared; else its `url`, unless that is the
    machine itself (127.0.0.1, localhost); else the root of its first public URL.
  - Fleet pages use them for an SSH and a cServer column.

## 0.69.0
- **New task `start-after-restart`: a machine's cserver and ssh server start after every restart, before anyone
  logs in.** It is for reaching a machine over Tailscale from elsewhere: its pages, a shell, a way to restart things.
  Actions `enable`, `disable`, `status` (the default), `start`, `stop`; servers `--what=cserver,ssh`.
  - **Windows:** a startup task of the Task Scheduler per server, in the folder `\cMeta\`. It runs as the user, with
    no login and no stored password (S4U), on battery too, with no time limit. Registering one needs an
    administrator; Windows asks (UAC) when the console is not one.
  - **Linux and macOS:** a line in the user's crontab, `@reboot`.
  - **The supervisor:** each server runs under one, the task's `run` action. It waits for the Tailscale address,
    since a server started before it would listen on 127.0.0.1 only. It starts the server in the foreground, and
    again when the server ends, until `stop` or `disable`. Its log and records are in `log::local:start-after-restart`.
  - **`--workdir`** sets the folder they start in (default: the user's). A folder gone since the `enable` is logged,
    and the user's folder is used instead.
  - **`--ssh_host`** names the host artifact whose key the fleet uses (default: what `cx host whoami` finds).
  - **`start`** runs what a restart runs: the registered task, or the crontab line.
  - **`status`** says whether a server is enabled, running and answering, and the folder of the registered start.
    It also names what a start without a login needs: Tailscale unattended, the home's drive unlocked (BitLocker),
    the cserver's sign-in. "Answering" means an HTTP status line from the cserver and the banner of the ssh
    server; a connection alone is not an answer.
  - **One supervisor per server:** a second one ends at once. On macOS, cron runs the `@reboot` lines when launchd
    starts it for the first change of a crontab after a boot, so an `enable` starts the server there too.
  - **`disable`** of the last line leaves no crontab, as before the first `enable`.
  - **macOS:** a server run by a Python that does not come with macOS may not get connections on the Tailscale
    address until the system allows that Python on the network; Apple's own programs do. `status` names this case.
- **New task `ai-account-status`: what is left of an AI account's allowance, read without an AI turn.**
  - **Codex:** its app-server's account and rate-limit protocol, with the personal login.
  - **Claude:** a read-only usage request with the existing OAuth login.
  - **OpenCode:** the selected OpenAI or Anthropic OAuth login of its own credential store.
  - **OpenClaw:** `status --usage --json`, for the selected provider.
  - **Vibe, Gemini, Antigravity and Hermes:** a plain explanation and the provider's usage page, never an invented
    percentage. A gateway never shows another account's allowance.
  - **The output** is allowlisted:
    - `available`, the account's display fields;
    - `windows`, with the consumed `usedPercent` and the reset times;
    - `credits` apart, the diagnostics, and `checked_at` / `cached` / `stale`.
  - **A two-minute cache** in the machine's `log::local:ai-account-status`.
  - **`client_script=True`** gives an optional browser component for the pages that show it.
  - **Credentials stay on each machine** and are never logged, returned or written. Only fixed provider HTTPS
    endpoints are asked, with redirects blocked.
  - 23 offline tests (fake credentials and replies, no network).
  - **Session 0:** a Windows start without a login runs there. The ssh server is started without `run-openssh`'s
    hidden desktop, on which sshd cannot start in that session (0xC0000142).
- **A process number in a record is trusted only while it names the process that was started.** This is the rule
  0.68.1 gave the website runtime, now in the task base module (`recorded_process_alive` and `recorded_file_alive`
  in `category/task/api/ctask.py`). Every task that keeps a process number uses it:
  - `run-openssh` (start and stop);
  - `run-llama-cpp-server` (status and stop);
  - `run-paperclip` and `run-openshell-gateway` (start and stop): a stale record made their stop end another
    program's process group;
  - `test-on-hosts`: a round whose runner had ended was reported running.

  After a restart, such a record is never "running" and is never stopped.
- **A detached run (`--on=<host> --on_detach`) is stopped only while it is the run that was started.** Its record
  keeps the process's start time beside its number. The stop is a script beside the record
  (`~/cmeta-detached/<run>.stop`), which ends the process group only while that process is the one started. The
  command printed before, `kill -- -$(cat <run>.pid)`, ended whatever group had the number after a restart of the
  host.

## 0.68.1
- **A website started in the background comes back after a reboot.** The runtime of `manage-cmeta-project` (the
  `--detach` start of a site and the after-restart commands of a host, `__run_server_nohup.sh`, `--status`, `--stop`)
  read the process number its `server.pid` recorded and took any live process of that number for its server. After
  a reboot the numbers are given out again from the start: a process of the new boot could hold the old number, the
  start said "Already running" and returned, and the site stayed down until someone started it by hand
  (2026-11-13); a stop would have killed that unrelated process. Now a record counts only while it names the server
  that was started: written after the machine's last boot (Linux `/proc/stat`, macOS `kern.boottime`, Windows the
  time since the start), the process alive, and not started after the record was written (`/proc/<pid>/stat`,
  `ps -o lstart`, `GetProcessTimes`). A stale record is never "already running" and never stopped.

## 0.68.0
- **Two-way syncs: a folder deleted on one side no longer stays on the other.** A folder deleted on one machine
  stayed on the other one when it still held files the sync leaves out on purpose - SQLite side files and locks
  (`*.sqlite-wal`, `*.sqlite-shm`, `.sqlite-maintenance.lock`), `__pycache__/`, `.venv/`, `tmp*/` ... -, which rclone
  neither lists nor deletes; it removes a folder only once it is empty. After every two-way run (not a first one, not
  a dry run), `cx host sync` and the named syncs (`cx sync`, the /sync page) take the folders the run emptied of every
  file it carries, from rclone's own listings before and after the run, and look at each side: a folder still there
  with nothing but such files goes, whole, into the run's folder of that side's sync-backup artifact (the same place
  as what the run deleted; `cx result ls` finds it), so nothing is lost. A folder whose files changed in the last 10
  minutes (a program may be at work there) is looked at again by the next run; one that holds a file the sync carries
  (outside a partial repository's selection), or a cMeta artifact the sync leaves out (a named sync's own state and
  backups), stays. The host's side is done by its own Python. Each run says what it moved, and its verdict names the
  folders.
- Names in rclone's bisync listings are read as rclone writes them (Go's quoting: `\u00a0` for a no-break space).
- The file index of /browse (cMeta 0.41, `result::local:cserver-browse-files`: a machine's own paths, rebuilt on each
  machine) is never carried by a sync: in the default blacklist of `cx host sync` and in the built-in filters of the
  named syncs (a built-in filter changes no pair's identity: no resync).

## 0.67.0
- **`run-codex` (and so `cxai` with codex): a stale daemon record no longer stops codex without a word.** codex
  0.166 keeps a record of its background daemon (`~/.codex/app-server-daemon/daemon.pid`, `daemon-updater.pid`); one
  that outlived its process - a restart, a crash - names a number the OS may have given to another process, and on
  Windows to a system service: codex cannot open it and stops at once, "failed to open daemon process: Access is
  denied (os error 5)". Before every run, a record that names no running codex (gone, not openable, another program,
  or started after the record) is moved aside as `<name>.stale-<time>` and the run says so; codex starts its daemon
  anew. A codex that still ends within seconds with an error gets a hint of the usual causes and what to do (the
  daemon, `-- --no-daemon`, a login, a session that no longer exists). Durations read `7.4s`, `10m32s`, `2h34m20s`.
- **Durations for a person**: `cx host archive`, `cx host sync` (the table of repositories) and the named syncs'
  verdicts say `7.4s`, `45s`, `10m32s`, `2h34m20s` instead of seconds.
- **Sizes 1000-based, the same on every system**: B, kB, MB, GB, TB (1000 bytes to the kB) in `cx host archive`,
  `archives`, `restore --archive` and the drives' free space, `cx host sync` and the named syncs - rclone's own
  1024-based figures (MiB, GiB/s) converted in their progress lines and verdicts -, `cx task run untar`, the tmp-disk
  task and the docker seed. A 4 TB drive reads 4.0 TB, as on its box. (RAM sizes stay as every system shows them.)
- **`cx host archive`: GNU tar and zstd set up by cMeta.** The machine that runs tar sets them up through cMeta's own
  tools - `cx task run setup gnu-tar` and `zstd` there (found, else installed: the distribution's package, Homebrew) -
  and the archive script gets their paths; no tool is looked for by hand any more. A host whose cMeta lacks one of
  them (no cMeta there, or a cmeta-aops older than this one) takes it from its PATH, with a warning; neither: the run
  stops and says how to get it. Every run and dry run names the tools it uses. The archive check reads zstd through
  Python 3.14, else through the zstd tool of cMeta.
- **New tool `gnu-tar`**: GNU tar alone (its version line says "GNU tar"; macOS's own tar is bsdtar, without
  `--listed-incremental`, `--checkpoint` or `--anchored`) - Linux's `tar`, Homebrew's `gtar`, Git for Windows' tar;
  installed by the distribution or by Homebrew.
- **A Windows machine archives itself: the Python archiver.** Windows has no GNU tar: a host that is this machine
  and runs Windows walks its paths with Python and writes the archive with `tarfile`, compressed by Python 3.14's zstd
  (else the zstd tool of cMeta) - a progress line every 10 s with the files done of those found. The names are the
  paths without the colon of their drive (`C/Users/me/...`); junctions are not followed; OneDrive's online-only files
  are left where they are (reading one would download it); a file in use (the user's registry hive) is a warning. An
  increment keeps the files whose size or time changed since the chain's snapshot (`<host>-<chain>.snar`: gzip JSON of
  every name with its size and time) and lists what was removed since in `.cmeta-archive/deleted.txt`, its first
  member. The chain, the copies to the next drives and the checks are those of the other hosts.
- **`cx host restore <host> --archive`: back from the archives of `cx host archive`.** The chain's parts in order - the
  full archive, then each increment, what each deleted deleted (GNU tar's `--listed-incremental=/dev/null`) - from a
  drive here into the host's `zstd | tar`, both set up by cMeta there, a line every 10 s. `--archive=<part>`: its chain
  up to that part; `--until=YYYYMMDD[-HHMM]`: as it was then; `--paths=~/work,/etc/nginx`: only these;
  `--drive=<label>`; `--dry_run`: the parts and where they would go. `--into=<folder>` (under the host user's home
  unless it starts with /): tar as that user - the files, and the whole folder, are the user's (a look, a file to take
  back). In place only with `--yes`: through sudo, owners and modes as they were. A machine that archives itself
  restores from its own drives (the command runs there); a Windows one through `cx task run untar --chain`.
- **`cx task run untar`: `.tar.zst` and the chains of `cx host archive`.** zstd and tar set up by cMeta;
  `--chain` restores the full archive of the part's chain, then each increment up to that part (`--until=<time>`: up to
  the newest part made at or before it) - GNU tar's deletions through `--listed-incremental=/dev/null` (GNU tar is set
  up for a chain), the Python archiver's parts by Python with their `deleted.txt` applied; `--paths` (names as in the
  archive), `--sudo` (owners and modes, system folders), `--in_place` (the Python archiver's names back to their
  drives). Git for Windows' GNU tar reads a backslash as an escape: it gets forward slashes.
- **`cx host push` into a repository the host bisyncs: a warning.** The pushed files are new on both sides for the
  next bisync - equal there, so no conflict - as long as neither side changes them again before it; a file pushed and
  then edited again became `.conflict1`/`.conflict2` on both sides, its name gone (a category lost its `_cmeta.yaml`
  so, and with it its artifacts dropped out of both indexes until it was put back). The warning says to sync first.
- **`cx host sync --progress` and `cx task run sync <name> --progress`: a line every 10 s while rclone runs** - the files
  and the bytes moved of those to move, the percentage, the speed and the time left, or, while the two sides are still
  listed, how many files are listed and compared - and the errors as they come. rclone's statistics are read from its
  log; the host sync still counts what moved from the same log for its verdict. `--live` of the named syncs (every
  line) wins over `--progress`.
- **`--transfers=N`: how many files are copied at once** (rclone's `--transfers`, and as many checkers, at least 4), for
  one run of `cx host sync` or of a named sync; 4 stays the default, a host may declare its own `sync: transfers:`.
  8 or 16 help with many small files, where each file costs a few round trips.
- **`cx host sync`: a file whose name the host cannot hold no longer stops the repository.** A name longer than 255
  bytes of UTF-8 (the limit of ext4, APFS, btrfs; a Russian title of 160 letters is 319 bytes) is refused through sftp
  ("Bad message") and stopped the whole run - read as a file another process held, retried six times, then FAILED.
  Now it is told apart, left out of that pair for good (remembered beside its listings), named in the verdict
  ("LEFT OUT ... rename it shorter to sync it"), and not counted as a difference by the check; renamed shorter, it
  syncs again.
- **`cx host sync`, push, pull: a path with a comma in a filter stays one filter.** The host category handed its lists
  (the declared blacklist, a partial repository's selection, the files a run leaves out) to rclone-to-ssh inline,
  where every entry is split at its commas (for `--blacklist=a,b,c` on a command line): a folder "War with Nature,
  Russia, etc" became three filters, one of them `- Russia`, which left out every file and folder of that name. They
  now go as files, one entry per line (`whitelist_from` / `blacklist_from` of the task), never split.
- **A named sync ends with its verdict, and a conflict is a failure that stops the sequence.** `cx task run sync
  <name>` now prints STATUS: SUCCESS or STATUS: CONFLICTS in large letters (as `cx host sync` does) with what the
  run did - files moved, bytes, deleted (put aside in the sync backups), errors - read from its rclone log, and keeps
  it in the pair's `last-result.json` (`summary`, `verdict`). A file changed on both sides since the last run is a
  **conflict**: bisync keeps both as `<file>.conflict1` (the first side's) and `<file>.conflict2` (the second's) and
  the name itself disappears on both sides - a page served from such a file breaks. Until now such a run was reported
  as a success; now it is reported as CONFLICTS with the file names and the two sides, the task returns 1, and a
  sequence of syncs (`--names`, a chain) stops there instead of carrying the renamed copies to the next pair - a
  production site. `--dry_run` says "WOULD CONFLICT" with the names before anything is done. The fix is said too: on
  one side copy the right version back under its name and delete the conflict copies, then run the sync again.
- **A named sync reindexes the cMeta repositories it changed, on both sides.** An artifact that arrives by a sync was
  unknown to the index of the home that received it: a page that then asked for it by `get` failed with "artifact
  already exists" (the folder was there, the index said no), and a deleted one was still listed. After a run that
  changed something, `cx task run sync` now reindexes, on each side that can have changed, the repositories the run
  touched: a side that is a home's `repos` folder (`repos:` in the definition) gives the listed repositories that
  changed, a side that is one repository of a home (`<home>/repos/<repo>`, the home known by its `repos.json`) gives
  that repository - this home in this process, another home on this machine by the same engine with its
  `CMETA_HOME`, a home on a host through `cx host run` (the home's own `.venv` cx, else `cx`). A reindex is
  incremental (a second or two when little changed); a failure is a warning, never the sync's. `reindex: false` in a
  definition turns it off; the result keeps what was reindexed (`reindexed`).
- **`cx task run`: a task that fails keeps what it returned beside its error** (the task category, APIv2 and v1): a
  caller of a sequence that stopped at a conflict reads the steps that ran and the conflicting files, not only the
  message. Callers that read `return` and `error` see no change.
- **`cx host archive <host>`: the whole host as one dated file on this machine's backup drives** - for a full
  restore of a server: its home with every cMeta home and site, `/etc`, `/var/www`, root's home, the crontabs (the
  host's `archive:` block says what, where and how many to keep). `sudo tar | zstd` runs on the host and the stream
  comes over ssh straight into `<drive>/cmeta_backup/<host>/<host>-<YYYYMMDD-HHMM>.tar.zst` - one stream instead of
  a round trip per file, nothing written on the host. A line every 10 s gives what was read of the estimated size,
  the speed and the time left. The archive is read back to its end and described in a `.json` beside it (entries,
  sizes, sha256, tar's warnings, the restore command), copied to the next drives (checked by the sha256), and only
  then are the older archives of that host removed (`keep: 1` by default). `--dry_run` gives the sizes and the
  drives; `--copy_only` brings a drive that was away up to date. `cx host archives` lists the drives here and every
  host's archives on them, with the last runs. **Incremental** archives (`incremental: true` or `--incremental=yes`,
  off by default): GNU tar's `--listed-incremental` - a full archive starts a chain, each later run adds only what
  changed (deletions recorded), the snapshot file kept with the chain on the drive; a new full archive after
  `full_every` (30d) or `--full`; `keep` counts chains; a drive that was away gets every part of the chain it lacks.
  Every estimate (a dry run's too) is kept for the page with what to expect - the archive's size and time from the
  host's own last run; the copy to the next drive is read back with a line every 10 s.

## 0.66.0
- **The page of the targets is "Supported compute"** (category `cserver.cmeta.targets`, `/cmeta.targets`; it was
  "cMeta programs everywhere"): its title, its card and its `targets.yaml`. It got the controls of the other pages: a
  dark / light switch that follows the theme every page of the server shares (`cmeta.theme` in the browser), a font
  size (A- / A+, kept), and a search box that stays on top as one scrolls - it prunes the programs and the targets by
  any word of their names, OSes, tools and notes, counts what it keeps, says when nothing matches, "/" focuses it and
  Esc clears it.
- **run-ai: an `ai_uses` entry without an `!AI` folder is a plain context source.** A project can now name the
  artifacts it works with - a page's category, a tool, a data artifact - in its `_desc.yaml` `ai_uses` even when they
  hold no memory or skills: the agent is told what each is (the `name` and `desc` of its `_cmeta`) and where its folder
  is on this machine, so it goes there instead of searching; nothing of it is staged or guarded (`plain: true` in the
  dry run). Sources with memory or skills work as before; what is not found, not a cRef or over `--context_limit` is
  still listed as skipped, with the reason.

## 0.65.3
- **`cx host sync` keeps each run's verdict beside the host's bisync listings** (`<workdir>/cmeta-sync.json`): the last
  run - when, how long, SUCCESS or not, all the repositories of the host's sync block or a part (`--repos`), which ones,
  its problems - and the last full run that succeeded, kept through later partial or failed runs. Nothing is written
  where the host's bisync workdir is missing. A page can tell whether a host was synced after something happened there
  (the AI sessions page shows a red Sync button after a session started on a host that is not a hub, until such a sync).
- **A memory index changed on both sides of a sync is merged per memory file.** When two machines changed one MEMORY.md
  between two syncs, the bisync left two conflict copies and the line-union merge kept a line both sides had changed in
  both versions, so an index could name one memory file two or three times. Now every memory index the bisync listing
  names is kept beside the listings after a run that found both sides equal (`<workdir>/memory-base/<repository>/<path>`),
  and a conflict is merged per memory line against that kept copy: the side that changed a line wins over the side that
  did not, a line one side removed and the other kept unchanged goes, a change wins over a removal, a line both changed
  is the newer copy's; other lines (headings, notes) stay a union, as before.

## 0.65.2
- **`cx host ls` shows the Python each host's cx runs on, next to cMeta and AOPS** (the user, 2026-11-06): a column
  PYTHON - "3.14.7", "3.15.2t" for a free-threaded build (no GIL) - for the host and for each of its projects (a
  server's own environment), and in the project line of `cx host status` ("Python: ..."). The probe records it
  (`cmeta_python` in state.yaml; probe.sh and probe.ps1 ask the interpreter that `cx --version` names for its
  version), so it appears after the next `cx host probe`; "-" until then. Why: the Python decides how a server's
  workers start (cMeta 0.38.11: forkserver on Linux up to 3.13 too, where Python's own default was fork), and the
  night of 2026-11-05/06 showed the fleet runs five different ones. The backup record keeps it with the other
  versions. Test: `tests/cmeta_aops_basic_tests/test_host_table_projects.py` (the column aligned for a host and its
  projects, "-" for a project never probed).

## 0.65.1
- **Every config key cmeta-aops reads is described** - for the engine's page `/cmeta.configs` (cMeta 0.38.7), which
  listed keys that tasks, tools and categories read without saying what they do. Each now has a description,
  written from the code that reads it, in a `configs:` block of the reader's `_desc.yaml`: `run-ai` (default:
  `run_ai_max_context_tokens`; the config `task-run-ai`, this machine's settings of run-ai), `set-ai-gateway`
  (default: `run_ai_gateway`, `run_ai_gateway_name`, `run_ai_gateway_<harness>`), `get-host--docker` and
  `get-host--wsl` (task: `cmeta_version`; task-get-host--wsl: `location`), `compile-and-run-program` (task:
  `compile_and_run_program.skip_cache`), `test-session` (task: `test_session.*`), `test-on-hosts`
  (task-test-on-hosts: `hosts`, `here_dir`), `tool/hf` (task: `hf.cache`); the keys a whole category reads, in a
  new `_desc.yaml` of the category: `task` (`use`, `tool.check_versions`, `cache_repos.<key>`, `cache_repos.data`),
  `tool` (`winget_install_flags`), `container` (`engine`, `cmeta_local_path`; the config a container command names
  with `--secret=<alias>`, whose every key is a secret for the template's build or run). The examples are values,
  as the page builds its "set it" line from them; the types are the page's words (yes/no, dict).
  `cx cserver.cmeta.configs list "repo:ctuninglabs@cmeta-aops is:undocumented"` lists nothing now.
- **`tool/codex`:** the model list of 2026-11-04 (`gpt-6.1-terra` with its efforts; the ChatGPT models page among
  the sources).

## 0.65.0
- **Where each compute target works, declared.** Every `task/target--<name>/_desc.yaml` has a `support` block: the
  kind (cpu, gpu, npu, stack, app), the hardware, `host_os` (the OS of the machine cMeta runs on: linux, windows,
  darwin), `device_os` (android, ios - the program runs on another device, driven from the host) and the status
  (supported, placeholder). `cx program targets` returns it and prints it under each target ("-> Linux, Windows",
  "-> Android devices, driven from Linux, Windows, macOS"). Tests: `test_target_support.py`.
- **The page `cserver.cmeta.targets`** (`/cmeta.targets` on the engine's cserver; the first page category of
  cmeta-aops): the compute targets against Linux, Windows, macOS, Android and iOS, and every program against the
  targets it declares (`constraints.supported_compute`), grouped by family, with an OS filter, the route a program
  names for another OS (`on:`, e.g. a container), a run command per target, and the four things a run gives -
  portable execution, reproducible runs, benchmarking, optimization and co-design. All read live from the plugged
  artifacts; `files/targets.yaml` holds the words, the kinds and their colours (light and dark, colour-blind safe)
  and the families. A host may name the only repositories shown (`only_repos`, as for `cserver.cmeta.configs`);
  `cx cserver.cmeta.targets matrix [--only_repos=...] [--as_json]` prints the first matrix in a terminal.

## 0.64.1
- **run-ai `--record_prompt`.** The text submitted to the harness is kept as `!AI/log/<stamp>.<harness>.prompt.md`
  and the run answers with `prompt_file` - for a headless caller that wants the exact prompt beside the run record
  without a growing `prompt` in every result. Off by default; nothing with `--no_log`.

## 0.64.0
- **A token kept with a password, and given to one command alone.** `cx secret store <alias>` keeps the value of a
  token secret typed at a hidden prompt (never printed), owner-only in `files/token`, or with `--password_protected`
  encrypted with a password you choose in `files/token.sealed` (standard library only: scrypt keys, an HMAC-SHA256
  key stream and tag; a wrong password or a changed file is refused). `cx secret run <alias> --env.<NAME>={secret}
  -- <command>` gives the value to the command's environment and nowhere else, asking for the password first; on
  Windows, from a caller without a terminal (an AI agent) or with `--window`, in a console window of its own that
  shows SUCCESS or FAILED until Enter, the output coming back to the caller. `cx secret check --unlock` says whether
  a password opens a value; `show` tells a password-protected secret. Tests: `test_secret_sealed.py`.
- **`tool/twine` and the task `upload-to-pypi`.** twine 7.0.0 in its own Python 3.12 environment (common_pyvenv);
  `cxt upload-to-pypi <dist folder>` runs `twine check`, then `twine upload --non-interactive` with the API token in
  twine's environment alone - `secret_env` of the task's `_desc.yaml`: `TWINE_USERNAME=__token__`,
  `TWINE_PASSWORD={secret}`, `TWINE_NON_INTERACTIVE=1`. The token comes from `--secret=<alias>`, or from the one token
  secret whose `_desc.yaml` declares `service: pypi` (`service: testpypi` for `--repository=testpypi`; a URL needs
  `--secret`); `--dry_run` checks and shows the command.
- **`cx secret ls` and `cx ai.gateway ls` show their own tables.** The engine turns `ls` into `list` before it looks
  for a command, so both reached the base `list` (bare aliases) instead of the categories' `ls_`; the commands are
  `list_` now, reached as `ls` and as `list`.

## 0.63.1
- **run-ai keeps what a session really ran with: `run_ai_config.last_seen`.** A run without `--model` leaves the
  choice to the harness, and the project never knew it; after a Claude Code or Codex run, the model and the effort of
  the session's last reply (read from the end of its own file) go into `run_ai_config.last_seen` with the time, the
  next run shows them ("no model given: the harness picks its own - its last run here ran ...") and never passes them
  on. Written when the harness, the model or the effort changed; a rewrite of the block keeps it. Tests:
  `test_run_ai_config.py`, `test_run_ai_conversations.py`.
- **The generator record of an agent session no longer names its AI gateway.** run-claude and run-codex put
  `gateway: <alias>` into CMETA_GENERATOR, so every artifact an agent made through a gateway recorded the alias
  in its `_cmeta` - in public repositories too, where an alias may name an organisation; the record names the
  agent and its version, the run's own log keeps the gateway. The records of eleven artifacts here lost the key;
  a changelog line, a comment and a test fixture got neutral names.
- **`cx host upgrade --version=X`: a host that ends on another version failed.** A host that declares its own
  `cmeta: upgrade` command runs it as written, so the version did not reach it, and the round said "already <old>"
  as a success (a WSL distro's `pip install -U cmeta` met pip's cached view of PyPI right after a release). Now such
  a host reads `asked X, has Y`, counts as failed and is not restarted, and a warning says beforehand when a declared
  command does not name the version (also in `--dry-run`). Tests: `test_host_upgrade_version.py`.

## 0.63.0
- **run-ai: a conversation goes on natively on any machine the project is synced to (Claude Code and Codex).** Their
  native session files live in the user's home (Claude Code's `projects/<slug>/<id>.jsonl` and its `<id>/` folder,
  Codex's `sessions/<date>/rollout-*-<id>.jsonl`), so a conversation continued on another machine had to start a new
  native session with the transcript handed over - and for Codex run-ai even tried `codex resume <id>` there, which
  ended at once with "No saved session found" (the project's Codex SQLite store travels, the rollout did not). Now
  run-ai keeps a copy of the session's files in `!AI/sessions/<harness>/` after every run and, before a resume, puts the
  copy back where the harness looks on this machine when the session is missing here or went on elsewhere (the copy
  holds more): the harness resumes it natively. Proven between the laptop and a Linux laptop for both harnesses. A
  Codex session is resumed only where its rollout is; the other harnesses go on with the hand-over as before. Tests:
  `test_run_ai_conversations.py`.
- **run-ai tells the harness where results go**: what the user asks to produce (a document, a message, code, data meant
  as part of the artifact) goes into the artifact's own folder or a sub-folder, not into `!AI`, which keeps the AI's
  own memories, skills, logs and scratch files (a session's final message for the user had landed in `!AI`).
- **A stopped container reads `stopped`, an engine that does not answer `docker engine down`.** `cx host status` said
  `down` for a container that exists and is not running, and `missing` whether the container was gone or Docker Desktop
  was off; a reader took `down` for Docker being off and a fleet round left four stopped test containers out
  (2026-11-02). `cx host up` starts a stopped container as before; the commands that need a running host still skip
  it. `missing` is now only the engine's own "no such container" (Docker or Podman): the wording of a newer Docker CLI
  with Docker Desktop off ("failed to connect to the docker API at npipe:...") reads `docker engine down`, and any
  other failure is `error: <its first line>`, so `cx host up` never creates a container that may still exist.
  Tests: `test_host_docker_status.py`.

## 0.62.0
- **The iPhone as a compute target: `ios-cpu`, `ios-gpu`, `ios-npu`.** `tool/apple.xcode` finds Xcode through
  `xcode-select` (the iOS SDK, the toolchain, devicectl); `tool/apple.xcode.clang` and `-cpp` (the `apple-xcode`
  compiler family) build for the device's architecture, SDK and minimum iOS version. `task/target--ios-cpu` selects a
  paired iPhone or iPad (`--device=<name|UDID>`), finds the signing identity, its team and a development profile for
  one bundle id (`org.ctuning.cmeta.runner`) that provisions the device - made with Xcode's own `xcodebuild
  -allowProvisioningUpdates -allowProvisioningDeviceRegistration` when missing, and again when it expires. A
  program for the device gets the target's launcher as its `main` (it enters the app's Documents folder and records
  the exit code), goes into an app bundle, is signed (through the user's GUI session when an ssh session's keychain
  is locked), installed and launched with `devicectl` with the console attached; its output files come back
  (`category/task/api/ios.py`, the iOS branch of `setup-run`). `target--ios-gpu` (a Metal probe: the GPU families,
  limits, features) and `target--ios-npu` (a Core ML probe: the Neural Engine and its cores) ask the device with a
  probe app. `test-nmm-c-cpu` and `lib-xopenme` run on `ios-cpu` (the OpenSSL test skipped there, static archives,
  no OpenMP runtime on iOS yet). Also: a compiler that declares an empty `openmp` flag builds a program that asks
  for OpenMP without it (an INFO line) instead of failing; the build stamp records the compile parameters as the
  run requested them, before the program's hooks adjust them, and the iOS device's UDID; `exe_extra_sources` of a
  compiler's `target_arch` are linked into executables only. Tests: `test_ios_target.py`.
- **A host of type `ios`**: an iPhone or iPad declared with its UDID and the Mac it hangs on (`via`). `cx host
  status` asks that Mac's `xcrun devicectl list devices` (up when connected, else `down (<state>)`), `cx host probe`
  records what devicectl says of it (name, iOS version, model, CPU type, storage, developer mode) in state.yaml, the
  listing shows `ios <UDID> via <Mac>`; `cx host run` and `restart` say that an iOS device runs no command of its own
  (programs reach it through the ios-cpu target). The rows of `ls`/`status` carry `machine_ref`, the declared cRef of
  the host's machine, for pages that link a machine's record. Tests: `test_host_ios_device.py`.
- **`cx host run` of an adb host no longer lets a command escape to this machine's shell.** The command rides inside
  `"..."` on adb's command line; one that held a double quote of its own - the words after `--` that held a space
  arrive quoted - closed that quoting, and its `&&` and `|` ran HERE (seen on a watch: the part after a `|` started a
  program of this Windows machine). Such a command (on Linux and macOS also one with `$`, a backtick or `\`) now goes
  to the device's `sh` on stdin from a temporary script, as wsl and docker hosts already did; a plain command keeps
  its one line. `host connect` hands the reconnect task a copy of the context, so a second host lookup in the same
  call no longer searches the task category ('host "<watch>" not found'); a run connects a wireless host once.
- **A watch away from home: `cx host connect` says what to do, and asks.** When the address seen before does not
  answer and adb discovery finds nothing (public and office Wi-Fi often block mDNS), the error names the fix -
  `--endpoint=IP:port` from the MAIN Wireless debugging screen - and in a terminal the command asks for that address
  once and connects (`-q` keeps the error, no question). Tests: `test_wireless_adb_hosts.py`.
- **`cx program run ... android-cpu --use.target--android-cpu.device_host=<host>` runs on that device.** The task
  framework merges the `--use` words into a task's parameters after its init, and the Android target chooses its
  device in init: the documented `device_host` (and `serial`) never reached it, and with two devices attached a quiet
  run took the first - a run asked for a watch ran on a USB phone, under the watch's build key. The target now reads
  them from the `--use` words too. A build made that way for the wrong ABI is refused by the strict provenance check
  ("was built for ... asks for armeabi-v7a"); `--clean` starts it over. Tests: `test_wireless_adb_hosts.py`.
- **Archived hosts: a host kept in a repository whose `_cmr.yaml` says `archive: true` leaves every fleet listing.**
  `cx host ls`, `status`, the fleet commands with `--all`/`--tags` and the host pages skip it (a machine given back or
  deleted, moved there with `cx host move <host> <repo>:`); named exactly it is still found. No repository has the
  flag unless it is added. Tests: `test_host_archive_repo.py`.

## 0.61.5
- **`run-ai --context` takes the alias of a declared AI context**: an artifact that declares `template: ai_uses:
  {alias, title, sort}` in its meta is an AI context (cMeta 0.38.0, 2026-11-02: `cx <category> add|update
  <artifact> -ai`, `cx utils ai_context`); `--context=acme` names it as `-ai=acme` would, an artifact alias in
  any category works too, a cRef and `claude:<folder>` as before; an engine without the resolver, or a name it
  cannot resolve, leaves the entry as typed. Test: `test_context_aliases_resolve_through_the_engine`.

## 0.61.4
- **A framework's own report in `--provenance=loaded`**: after an observed run the recorder asks torch
  (`torch.version.cuda`, cuDNN, the CUDA devices it sees, MPS), ONNX Runtime (device, providers) and JAX
  (backend, devices) what they report about themselves - through the run's own interpreter by its full
  path, with the run's environment, in the build folder, one process per framework with a 90 s limit -
  and records it under `runtime.frameworks[<dist>].reports` (the interpreter and the seconds under
  `.probe`). A torch that reports another CUDA than its wheel was built for, or no CUDA device in a `cuda`
  run, is a warning (`framework`); a probe without an answer is a note. `on` and `strict` start no process.
  Tests: `test_framework_probes_use_the_runs_python`, `test_framework_report_checks`.

## 0.61.3
- **The suite passes under a Windows profile with a space in its name** (a mini PC, `C:\Users\Alice Example`,
  with its temp folder under it): four tests had assumed a path without spaces - two expected the program's
  CMake variables unquoted where the engine quotes such a path (and their stand-in engine quoted an already
  quoted path again, which the engine's `quote_path` never does), one the conda prefix unquoted, and one ran a
  generated `.bat` through `cmd /c` with its path split at the space (`/s /c` with the line in one more pair of
  quotes keeps every inner quote). The code was right; the tests follow it.
- **A clang build links and loads the OpenMP runtime of cMeta's LLVM, not the distribution's**: the link line
  put the shared system folder (`/usr/lib/x86_64-linux-gnu`, there for OpenSSL) before the folder of the
  `lib-openmp` entry when that folder lay in another LLVM entry than the run's `llvm` - the "default"
  lib-openmp entry had been made with LLVM 22 and served the LLVM 23 builds - so the linker took the
  distribution's `libomp.so.5` and the program loaded it (the strict-provenance matrix on a Linux laptop,
  2026-11-01: a warning). Now every folder inside cMeta's cache counts as cMeta's for the order of the link
  line and of the run's library path, `lib-openmp` follows the LLVM of the build (`cache_params_use`
  llvm, as tool/clang-cpp: another LLVM gets a lib-openmp entry of its own), and its detection puts the
  runtime found under that LLVM's home first (the candidates are sorted by version, then by the length of
  their path, and every libomp is "default": the distribution's `/usr/lib/llvm-N/lib` won by its short path).

## 0.61.2
- **Provenance is `strict` by default**: a `cx program run` that names no mode, in a shell without
  `CMETA_PROVENANCE`, fails with return code 99 when an error-level check fails - an explicitly requested
  configuration that was not honoured (a `--use.<tool>.version` not the one that ran, a requested accelerator
  not used), never a default that was taken (a warning, as before). Until now that held inside a test session
  only; the passive mode stays a word away (`CMETA_PROVENANCE=on`, `--provenance=on`). Decided after the program
  examples passed strict on every OS: C and C++ with gcc, clang and MSVC, debug, static and static + debug
  info, Go, Rust, Python, Java, Swift, CUDA and ObjC/Metal on Windows, Ubuntu 24.04, Ubuntu 26.04 and macOS
  (session 20261101/2121.provenance-matrix). Docs: `docs/cmeta-aops/provenance.md`.
- **Java programs compile again**: `setup-compile` refused `javac` as "not a compiler tool" since 0.55.0 - the
  guard against a toolchain chosen as the compiler (`--use.compiler-c.name=llvm`) took every tool without
  C-style flags in its features for a toolchain, and javac has none (the program hands its own `-d .`). A tool
  that takes no such flags now declares `features: all: compiler: true` (tool/javac does); the guard's message
  says so. Found by the strict-provenance matrix of the program examples on every host (2026-11-01). Test:
  `test_compiler_tool_guard.py`.
- **A plain Python request takes the environment activated in the shell first**: the Python of `VIRTUAL_ENV`
  (a venv's `activate`) or of `CONDA_PREFIX` (`conda activate <env>`) comes before the Python cMeta itself runs
  on. For a cMeta installed as a uv tool that Python is a venv of its own, and it used to win: `conda activate ml`
  then `cx program run <p>` ran the program on cMeta's Python, without the environment's packages (a Mac,
  2026-11-01; a cMeta installed into the system Python already took the activated environment, it being first
  on the PATH). A conda base does not count as activated (`conda init` activates it in every shell) and is taken
  as before. Test: `test_update_paths_puts_the_activated_environment_first`; live with a conda environment on
  Windows (Miniconda) and macOS (Miniforge).

## 0.61.1
- **`cx host sync`: a file another process holds no longer ends a bisync pair.** A bisync that cannot read a file (a
  SQLite lock, an open document) copies everything else, holds the deletions back and ends with a critical error that
  drops the pair's listings - a dead pair until `--resync`, which would bring deleted files back (2026-10-30, the
  Codex lock). Now the run names the files from rclone's words, puts the pre-run listings back (rclone keeps them as
  `.lst-err`), probes the files a few times (a lock may be short: readable again = a plain run), and when they stay
  held runs again without them, so that the deletions and the rest go through, then returns their pre-run entries to
  the listings (an excluded file would otherwise be "new on both sides" at the next run: conflict copies, the name
  gone - proven on rclone 1.75); the result says `skipped this run, synced next time: <files>`, the check after the
  sync does not count them, the verdict stays SUCCESS with the skipped files listed under it. Without listings to
  put back the pair goes to a person, as before. A sync entry may also name the repository's `local:` folder (a
  repository plugged from outside the repositories folder; default `<repos folder>/<name>` as before). Tests:
  `test_host_sync_locked_files.py`; live on a throwaway pair with a test machine (a byte-range lock here, a file made
  unreadable there).
- **`cx host down <wsl host>` is refused while someone has a session open in the distro**: the stop (`wsl -t`) ends
  every process of the distro, a terminal tab included, and Docker Desktop's WSL integration starts the distro again
  at once - which looks like WSL failing and restarting (2026-11-01). The sessions are the `wsl.exe` processes that
  target the distro, read on the Windows side and named with their parent (a Windows Terminal tab, another shell's
  `cx host run` ...); Docker Desktop's and Podman's integration, the management commands and the asking process
  itself do not count. `--force` ends them with the distro; no session, or a Windows that cannot say, stops as
  before. Tests: `category/host/tests/test_wsl_down_sessions.py`.
- **The `on:` block of a program or task is documented** (`docs/cmeta-aops/task-engine.md`: "An artifact's own route";
  the program anatomy in `program-and-compute.md`): `requires_os`, a route per OS, `default`, the quoted key (PyYAML
  reads a bare `on` as the boolean true; the readers take both), `--on` on the command line always winning. Test of the
  program category's hand-over to the task run: `test_program_on_block.py`.

## 0.61.0
- **`sync-system-clock` measures the clock without a time tool**: a machine with neither `timedatectl` nor `chronyc`
  (a bare container) gets one SNTP request from Python against the time server instead of "no program to measure
  the clock with"; `--check` then answers as everywhere else. Such a clock is the host kernel's and is put right on
  the host, so the task offers no fix there and says so. Nothing to install, nothing skipped. Tests:
  `test_plan_without_a_time_tool_measures_with_python_sntp`, `test_sntp_offset_from_a_server_packet`.
- **The default sync blacklist leaves the live state of a SQLite database alone**: `*.sqlite-wal`, `*.sqlite-shm`,
  `*.sqlite-journal` and `*.sqlite-maintenance.lock` (a running harness holds them; a Codex lock aborted a bisync on
  2026-10-30, after which only that host's blacklist carried them). The `.sqlite` files themselves still travel.
- **A zombie process counts as stopped**: in a container without an init, a detached server (or a test-on-hosts
  runner) that ended is never reaped and `os.kill(pid, 0)` still finds it, so `stop` reported "the server process
  did not stop" and `peek` showed a runner as running; the state in `/proc/<pid>/stat` decides now (Linux).
- **Two tests assumed a non-root user** (`test_reboot_task`, `test_upgrade_os`): they expected the `sudo` prefix the
  tasks rightly omit when the suite itself runs as root (a container); they now run as a user whoever runs them.
- **Claude Code through an AI gateway starts without "Both claude.ai and ANTHROPIC_API_KEY set · auth may not work
  as expected"**: beside a claude.ai login, Claude Code printed that warning at every start of a gateway session (and
  "claude.ai connectors are disabled because ANTHROPIC_API_KEY ... takes precedence"), and asked once whether to use
  the key. `cx ai.gateway connect <gateway> --harness=claude` now puts an x-api-key (or a local server's placeholder)
  into `CMETA_AI_GATEWAY_KEY` instead of `ANTHROPIC_API_KEY` and returns `claude_settings`: an `apiKeyHelper` that
  prints that variable (the key never written anywhere) and `disableClaudeAiConnectors` (the connectors are unavailable
  on a key anyway). `set-ai-gateway` passes them on and `run-claude` merges them into the one `--settings` Claude Code
  reads - run-ai's settings file or the user's own, as a JSON string, no file written. A bearer gateway keeps
  `ANTHROPIC_AUTH_TOKEN`, which Claude Code never warned about. Tests: `test_connect_gives_each_harness_what_it_needs`,
  `test_run_claude_merges_the_gateway_settings_into_one_settings_flag`.
- **A gateway run of Claude Code starts without the user's own Anthropic credentials**: an `ANTHROPIC_API_KEY`,
  `ANTHROPIC_AUTH_TOKEN`, URL or model name in the user's environment went to the gateway in place of its key (401
  "invalid subscription key"); a gateway run now drops the `ANTHROPIC_*` variables, a `CLAUDE_CODE_OAUTH_TOKEN` and the
  provider switches (`CLAUDE_CODE_USE_BEDROCK`, `_VERTEX`, `_FOUNDRY`, ...) before the gateway's own go in, and a login
  run drops the provider switches too (the login given as `CLAUDE_CODE_OAUTH_TOKEN` stays). Codex and OpenCode keep the
  user's keys in a gateway run: they name the gateway's provider, where those keys do not compete.
  (`ctask.drop_provider_variables(..., gateway=True)`; test:
  `test_a_gateway_run_keeps_the_users_keys_where_they_do_not_compete`.)
- **run-ai: this machine's default gateway no longer stops the harnesses without gateway support**: with
  `run_ai_gateway: true` in `config::default`, `cxai --harness=vibe` (or gemini, agy, hermes, openclaw) stopped with "no
  gateway support" and `--list_models` showed the gateway's catalog for it. The general default is for claude, codex
  and opencode: another harness runs on its own login, with a note, and lists its own models. A gateway chosen for the
  run, the project (`ai_gateway`) or the harness (`run_ai_gateway_<harness>`) stays an error there. (`set-ai-gateway`
  marks the general default `general: true`; tests: `test_the_general_default_is_marked`,
  `test_run_ai_runs_a_harness_without_gateway_support_on_its_login_under_the_general_default`.)
- **`test-on-hosts` keeps a round's local folder in `tmp::task-test-on-hosts`** of the local repository when no test
  session is in the shell, never in the current directory: rounds launched from a drive's root left `round.json`, the
  launchers and the tarball of the tree there. A round launched before keeps its folder where it was launched from
  (peek, collect and remove find it there). Test:
  `test_without_a_test_session_the_round_folder_is_a_tmp_artifact_never_the_current_directory`.
- **`remove-conda-from-cmd-autorun-win --shell=cmd|powershell|all`**: besides cmd's AutoRun (the default, as
  before), the "conda initialize" block of the PowerShell profile, which activated conda's base in every PowerShell
  window - over ssh too - and with it a cMeta home of the conda environment instead of the user's. conda is found
  where it is installed (tool/conda, never installed by this task) instead of on PATH, where the removed hook no
  longer puts it.
- **A task without code is read by its `cli_params` too**: a value it does not take (`--shell=bash`) stops the run
  with the values it takes; before, only a task with a `run()` was checked and the run did nothing. Test:
  `test_a_task_without_code_is_read_by_its_cli_params` (fails on the old code).
- **`cx host up <host> --project=<name>` starts the web server of a declared project** on a running host: the
  project's new `server: start` (the command that starts it there, detached like an `after_restart` line) runs unless
  the server already answers, then its `server: url` is checked every 5 s until it answers or `--check_timeout`
  (120 s; 0 = no wait) runs out - a server that does not answer fails the command. The rows of `cx host ls` /
  `status` carry the command as `start`, for a page that offers the button.
- **`cx host probe` no longer stops on a server of the host's global environment**: a project declared without a
  `venv` of its own (a cserver of the host's global cMeta: `path` and `cmeta: home` = the host's) stopped the probe
  with "project ... needs venv"; it is probed with the host now, and a project with a venv as before.
- **`cx host push` of a part of a repository (`--dirs`, `--artifacts`) keeps the repository's identity**: its
  `_cmr.yaml` goes too when the host has none (a host's own is never replaced). Without it the host took the folder
  for a new repository and gave it a UID of its own, so its artifacts were not found by the repository's UID there.
- **`cx host run <host> "<command>"` on a PowerShell host takes PowerShell's syntax**: a `|`, `;`, `&` or quotes in
  the command reach PowerShell as written. The command now travels `-EncodedCommand`, so no shell on the way (cmd.exe
  here, a POSIX shell on a Linux or macOS controller, the host's login shell) can split it - before, the `|` of
  `Get-ChildItem ... | ForEach-Object ...` was cmd.exe's here ("'ForEach-Object' is not recognized") and a POSIX shell
  ran what followed a `;` on the controller. A command too long to go encoded goes as a script on the host's stdin.
  The exit code is the last program's, else 1 when the last command failed (a cmdlet's error exited 0). Tests:
  `PowerShellTransport` and `Push` in the host category's tests (fail on the old code).

## 0.60.1
- **A value option given without its value says so.** `cx tool setup nvcc --version` (no `=13.4`) ended in a
  traceback, `--tool_path` alone looked for a tool at the path "True", and `--version_policy` alone was accepted.
  A task's option that takes a value stops the run with a message instead. That means an option described in
  `cli_params` as `str`, `int` or `float` or with a list of values, annotated so in `run()`, or with a text or a
  number as its default. The message names the option, the values it takes and the hint of its description:
  `"--version" of task "setup" needs a value: --version=<value> - a version (13.4.92), a prefix (13.4), ...;
  "cx tool setup <tool> --status" shows the installed and the newest versions`. The setup task describes its
  `version`, `name`, `tool_path` and `tool_tags`; a word after `--` still belongs to the program.
- **llama.cpp's CUDA release follows the GPU:** a GPU that a CUDA major version dropped gets a build that still
  carries kernels for it (CUDA 13 dropped Maxwell, Pascal and Volta: a GeForce 940MX gets the CUDA 12.8 build, not
  the 13.4 one, whose run failed). A forced `--with.ver` is taken as asked; a GPU no build supports is told to build
  from source.
- **A Linux CUDA source build of llama.cpp links with a toolkit from cMeta's cache:** the folder of its CUDA
  runtime and cuBLAS goes into the build's RPATH and the linker's `-rpath-link`; before, the programs that link
  libggml-cuda failed with "libcudart.so.12 ... not found" wherever the system had no CUDA of the same major.
- **Git clones on Windows have long paths:** `clone-git` clones with `core.longpaths=true` (in the clone's own
  config) and gives it to its fetch, checkout and submodule commands, so a deep cache folder no longer stops a
  checkout with "Filename too long" (llama.cpp's source build on a Windows host). The user's Git configuration is
  not changed.

## 0.60.0
- **`tool/nvidia-driver`: the NVIDIA driver installed and upgraded by cx.** `cx tool setup nvidia-driver --status` shows
  the installed driver and the newest one for this GPU, and `cx tool upgrade nvidia-driver [--version=<branch or
  release>]` installs it with NVIDIA's own packages:
  - **Windows:** the driver NVIDIA's download service lists for the GPU, on both branches (production and new
    feature). Its NVIDIA signature is checked, and it runs silently with administrator rights (a UAC prompt; a quiet run
    asks for nothing, so it refuses in a terminal that is not elevated).
  - **Linux:** the `.run` installer of NVIDIA's archive, checked against its sha256 and built by DKMS with the kernel
    module type in use. It is installed next to the running driver, and the next boot loads it. A driver from the
    distribution's packages, or Secure Boot, is refused.
  - **Older GPUs** stop at their last branch: Maxwell, Pascal and Volta at 580.
  - After an install the cached record of `tool/cuda` is dropped, so `tool/nvcc` reads the new driver. Since CUDA 13.1
    on Windows and 13.4 on Linux the toolkit installers carry no driver.
- **`tool/nvcc` knows its newest version:** the nvcc of the newest CUDA release this driver and GPU run (NVIDIA's
  list of releases), so `cx tool setup nvcc --status` says whether it is outdated and `cx tool upgrade nvcc` installs
  that toolkit into the cache.
- **task/setup asks a tool for its newest version:** a `latest_version()` in the tool's API answers when the newest
  version depends on the machine (the driver of its GPU). A tool with `installs_into_system: true` is not said to
  come from another channel because of where its files are.

## 0.59.0
- **Mistral Vibe, the eighth harness of run-ai.** `tool/vibe` installs the PyPI package `mistral-vibe` with cMeta's uv
  into an environment of its own inside the cache entry (a CPython 3.12; nothing in the user's Python, no PATH change)
  and lists its releases from PyPI, so `cx tool upgrade vibe` works; `task/run-vibe` runs it headless (`-p`, or
  `--prompt-file` for a long prompt) or interactive, `--yes` is `--auto-approve`, and the export of an `--output-dir`
  gives the tokens, the cost and the session; `cxai --harness=vibe` (`--login` = `vibe --setup`).
- **`cx tool install <tool>` and `cx tool upgrade <tool>`:** `cx tool setup <tool> --install` and `--upgrade` in short.
- **`--check_versions` works, for the tool named on the command line:** the cached version is re-detected and a
  stale entry replaced (a driver updated under the cache: the laptop's record said CUDA 13.3 while the driver gave 13.2).
  The reader took a missing `skip_cache_version_check` as true, so nothing was ever checked; the global
  `check_versions` setting and the nested tools stay unchecked on purpose - a check of every reused tool costs seconds
  per run (a CUDA chain) and would throw away the entries of tools that update themselves.

## 0.58.0
- **A project remembers its harness: `run_ai_config`.** A project that is a cMeta artifact keeps the harness, the model
  and the effort of its last run in its `_desc.yaml`, and `cxai` / run-ai without those flags takes them again; a flag
  changes them. The model and the effort travel together and only with their harness. Only that block is written (the
  rest of the file, comments included, stays); nothing is recorded by a dry run, the listing views, `--no_log`, a
  scratch workspace or a plain folder.
- **A run no longer inherits a parent's gateway, for every harness.** A gateway run names the variables it puts into its
  process (`CMETA_AI_GATEWAY_VARS`); every harness task run-ai drives (Claude Code, Codex, OpenCode, OpenClaw, Gemini
  CLI, agy, Hermes) drops those of a parent's gateway first - OpenClaw's claude-cli backend went through the parent's
  gateway, OpenCode and Hermes saw its key. A login run of Claude Code, Codex or OpenCode also drops the variables that
  harness reaches its models with, wherever they came from: `ANTHROPIC_*` (also the `DEFAULT_*_MODEL` names a login
  kept until now), `OPENAI_*` / `AZURE_OPENAI_*`, and for OpenCode every provider it reads (OpenAI, Mistral, Google,
  OpenRouter, ...). The user's own keys stay for the harnesses whose keys are one of their ways in. One list:
  `drop_provider_variables` in the task category's `ctask.py`.
- **`test-on-hosts` starts where there is no system Python, and says when a runner never started.** The POSIX launcher
  takes `python3`, else the Python of the host's `cx` (a bare container has none: its round never started); peek finds
  the runner's process and says `running`, `stopped` (it ended before its last command) or `not started` (with the
  launch's own reason) - such a host was `running` for ever - and a round where nothing runs any more is `finished`;
  collect skips a host where the round did not start.
- **`cx host push` / `pull` into a container or WSL distribution without a declared user** put a relative path under
  the instance's own home (`printenv HOME`), as an ssh host does - a bare ubuntu image runs as root, and the files
  landed under `/` instead of `/root`.

## 0.57.2
- **`upgrade-os --windows_update` works over ssh and asks nothing:** Windows Update installs nothing for a remote
  logon ("Access is denied"), so the install runs as SYSTEM in a scheduled task of its own, which the new
  `windows-update.ps1` of the task registers, waits for, prints the log of and removes. The stock PowerShellGet of
  Windows asked whether to install the NuGet provider before `Install-Module PSWindowsUpdate`, and a run over ssh
  waited for an answer nobody could give: now `-NonInteractive`, TLS 1.2 and the NuGet provider first. Software
  updates only (`-UpdateType Software`: no drivers).
- **`upgrade-os` on WSL and any Linux with files mounted over those of packages:** WSL mounts its kernel's `perf`
  read-only over the `/usr/bin/perf` of `linux-tools-common`, and dpkg could neither back it up ("Invalid
  cross-device link") nor replace it - the upgrade stopped with dozens of packages unpacked and not configured. The
  new `file-mounts.sh` of the task moves such mounts (regular files of packages under the system folders, never
  `/etc`) aside before the upgrade and back after it, also after a failed one; with apt, `dpkg --configure -a`
  first finishes what a run cut short left.
- **Shell scripts are LF in every checkout** (`.gitattributes`: `*.sh text eol=lf`): a Windows clone with Git's
  default `core.autocrlf=true` gave them CRLF, and they run on Linux and macOS - `file-mounts.sh` from the tree
  (WSL reads a Windows clone), the container's `entrypoint.sh`, the host probes.
- **`upgrade-os --check` says how much is pending** on its verdict line (`pending: 12 packages`, the macOS updates by
  name, brew packages, winget apps, Windows updates), since `cx host upgrade --check` shows only the last lines of
  each host (on a Mac the update's label and the `brew outdated` list were lost among brew's own news). After an
  upgrade, a macOS update that is still listed with `Action: restart` means a reboot is due, with the command that
  installs it at its restart.
- **`test-on-hosts` on a Windows host:** the launcher, the peek and the removal were bash scripts for every remote
  host, so a round could not start on a Windows host. A Windows host gets PowerShell: the runner started through
  WMI with the Python of its `cx`, its commands in `commands.json` (`runner.py <root> <tree> @commands.json`).
- **`test-on-hosts` leaves out links that lead out of the tree:** a git-ignored link to another clone went into the
  tarball, and the tarfile of Python 3.14 refuses to unpack a link to an absolute path - the round failed at once.
- **`cx host run --script` on a PowerShell host like a command:** the script runs with `-ExecutionPolicy Bypass`, as
  a command already did (under Windows' default policy an `Import-Module` of a gallery module in a script waited
  without a word), and without progress records. A PowerShell host writes its errors to stderr as a `#< CLIXML` blob
  when it runs what cx sends with `-EncodedCommand`: captured output now shows their text.

## 0.57.1
- **`cx host restart` requires what answered before it:** the projects of the host are checked once just before
  the restart, and only the checks that answered then must answer again; a server started on demand only (down
  before the restart, down after it) is reported with a note instead of failing every restart of its host, as it
  did in 0.57.0. A check that cannot run before the restart counts as required.

## 0.57.0
- **`cx host restart` waits for the servers it brought up.** A host with `projects` is checked after its
  `after_restart` commands as `cx host status` checks it - each server on the host, its public URLs from here -
  every 15 s until all of them answer or `--check_timeout` (300 s) runs out; one that still does not answer makes
  the restart fail (exit code 1, the projects named), and `cx host upgrade --restart` with it. A launcher that
  detaches returns 0 at once, so its exit code said nothing about the servers: a site's backend that failed at
  every start after a reboot went unseen for two days. `--skip_check` restarts without the wait; `--skip_after`
  skips it too.
- **`cx host status` behind a VPN that splits per program:** when this machine refuses Python's own socket
  (WinError 10013 - a local firewall, or a VPN with per-program split tunnelling that lets ssh out and not Python),
  an ssh host is asked through its own ssh command (`exit` there, about a second, and only then): `up`,
  `down (through ssh)` or `timeout (..., through ssh)` instead of every such host shown as down. The status checks
  run with stdin closed: Windows' ssh.exe on a console stdin (a cserver or a `cx` started in cmd.exe) waits for a
  key after the remote command ended.
- **The public URLs of one site tell apart:** `cx host status` names a public URL by its host and the folders before
  its file (`example.org/wiki`, `example.org/cm/repo`; `example.org/healthz` stays `example.org`) instead of the host
  alone; the full URL stays in the ADDRESS column.

## 0.56.1
- **A login run is a login run:** `run-claude` with the login (the flag, a project's `ai_gateway: login`, the config)
  drops the gateway variables inherited from the parent process (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`,
  `ANTHROPIC_BASE_URL`, `ANTHROPIC_CUSTOM_HEADERS`) before starting Claude Code: an import launched from a session that
  runs through an organisation's gateway (CRM and Teams fetches, 2026-10-27) found the claude.ai connectors switched
  off ("ANTHROPIC_API_KEY ... takes precedence over your claude.ai login"); it says which variables it dropped.
- **A stopped website lets its port go:** `__run_server.sh --stop` (manage-cmeta-project `kill_tree`) ends with
  SIGKILL any process of the server's tree that is still alive after the SIGTERM and the wait - the worker processes
  of the site's process pool survived a stop and kept the port, so the next start failed with "address already in
  use" (a web site's server, 2026-10-27).
- **run-ai with OpenCode reads its context folders and finishes a one-prompt run:** the folders handed over with
  `--add-dir` are outside the project, which OpenCode's permission `external_directory` asks about - and refuses in
  `opencode run` - so `OPENCODE_CONFIG_CONTENT` now allows them (subfolders included); a refused tool call ended
  OpenCode's loop with no answer at all (1.18), so a headless run sets `experimental.continue_loop_on_deny` and the
  model is told about the refusal instead. A test covers the configuration.

## 0.56.0
- **`cx host sync` finishes and proves it.** A failing repository no longer stops the run: every repository of every
  selected host is synced, and a failing bisync is repaired where the cure is known and run again - a stale lock
  dropped, rclone's delete guard ("too many deletes") passed with `--force` only when the side that lost the files
  is still a repository (its `_cmr.*` there, not empty; the host keeps its copies in its sync-backup artifact), a
  new pair seeded from this machine, a transient error tried again (`--retries`, 2). A pair that needs a new
  baseline while both sides hold files is reported with the `--resync ... --dry_run` to read: which side wins is a
  person's call. After every sync the two sides are compared name by name and size by size (`rclone check` with the
  sync's filters, one way for a copy): a CHECK column (`identical (2384)` or the differences, the listing kept in the
  bisync workdir), a difference right after a sync - a file changed during the run - synced once more. Conflict
  copies rclone left (`<name>.conflict1/2`) are noted; the ones of a memory index (`MEMORY.md`, two sessions each
  adding a line) are merged by line union and settled on both sides by the run; a conflict made by the run is named
  as a problem. The run ends with `STATUS: SUCCESS` or `STATUS: FAILED` in large letters with the problems under it,
  exits 1 when anything needs a person, and waits for Enter at a terminal on problems (never with `-q` or
  `--pause-`). `--skip_check` turns the check off. A git repository says what its pull did. The task
  `rclone-to-ssh` hands its output back on request (`capture`: no colour, the return code judged by the caller).
- **The indexes follow the files:** after a sync that moved files the repository is reindexed where its files
  changed - the host after a git pull or a copy, each side of a bisync whose rclone listings show a changed meta
  file (`_cmeta.*`, `_cmr.*`): an artifact by itself here, the whole repository when a meta is gone. A sync of
  records only touches no index; `sync: after: [cx --reindex]` is no longer needed.
- **X11 from Windows:** `cx host ssh --x11` forwards with `-Y` and sets `DISPLAY=localhost:0.0` for the client when
  it is unset; `cx host ssh --screen --x11` hands the display to the windows of the session (the attach writes
  `~/.cmeta-screen-display`, the windows' prompt hook sources it), so a window made before the login opens X11
  programs too. `cx host upgrade` of a uv-tool engine installs pip into the tool environment.
- **run-openssh on Windows runs the server on a hidden desktop** (`--hidden_desktop`, on by default), so the console
  window of every command a client runs stays off the screen; the server's output reaches the log through a pipe.
- **Docs and examples** with neutral names for the hosts, the gateway and its secret.

## 0.55.2
- **Login or a gateway for every AI run:** the new category `ai.gateway` - an artifact per place that serves models
  (a company's gateway such as Azure API Management in front of OpenAI and Anthropic, a vendor's own API, a llama.cpp
  or vLLM server here or on a host): the base URL, the wires it speaks (`anthropic`: the Messages API; `openai`: chat
  completions and the Responses API), its catalog, how the key travels and which `secret` artifact holds it, never a
  value (`cx ai.gateway ls | models | test | connect`). The new task `set-ai-gateway` makes the choice for a run - the
  flag, the project's `_desc.yaml` (`ai_gateway: <alias> | login`), this machine's `config::default`
  (`run_ai_gateway_<harness>`, else `run_ai_gateway` with `run_ai_gateway_name`), else the tool's own login - and gives
  the harness what it needs. `--gateway=<alias | login>`, `-gw` (the configured gateway) and `-ln` (login) on
  run-claude, run-codex, run-opencode and run-ai; the same tools, the bill moved to the gateway's credits or a local
  model; run-ai records the gateway of every run and `--list_models --gateway=<alias>` lists the gateway's catalog for
  the harness. Claude Code speaks the Anthropic wire only; Codex the Responses wire (`codex_wire: chat` for a chat-only
  server); OpenCode both. On an API key Claude Code has no claude.ai connectors: run-ai says so at the start of a
  gateway session.
- **An interactive OpenCode session takes its prompt through `--prompt`:** the positional argument of `opencode
  [project]` is the folder to open, so the hand-over prompt run-opencode appended as a positional ended with "Failed
  to change directory to <cwd>/<the prompt>"; `opencode run [message..]` keeps the positional.
- **A gateway that does not answer is an error with its start command:** `cx ai.gateway connect` (and so
  `set-ai-gateway` and every harness run) probes the catalog of the wire the harness speaks and fails naming the URL
  and the `provided_by` command of a local server - a harness is never started without a model towards a dead
  gateway, where OpenCode could fall back to a provider it is logged into.
- **`run-llama-cpp-server`:** a llama.cpp server on this machine, detached, with the Anthropic, chat and Responses wires
  on one port (8686 by default, not llama.cpp's crowded 8080), its record and log in the state artifact
  `local:llama-cpp-server-<port>`; `--action=status|stop`; a 32k context by default (Claude Code's first request alone
  is about 17k tokens) and the GPU layers left to llama.cpp's `--fit` (`--gpu_layers=auto`: a model larger than the
  GPU's memory keeps part of itself on the CPU; a number pins `-ngl`); it runs inside an instance of the run-on-any-host
  design too (`--on=<instance> --host=0.0.0.0`, the port published when the instance is made); the model from a model artifact (`hf-Qwen@Qwen3-8B-GGUF`
  by default, `hf-ggml-org@gpt-oss-20b-GGUF` the larger one), the tool for `--compute=cuda|cpu|metal`. The artifacts
  `ai.gateway::anthropic` and `openai` (key-less examples) are in this repository; a fleet's own gateways and its local
  servers (`llama-cpp-local` on 8686, `vllm-local` on 8868) live in its private repository.

## 0.55.1
- **A server as the world sees it:** `projects: <name>: server: public: [<url>, ...]` names the public URLs of a
  project's server (a site behind a tunnel or a proxy); `cx host status` checks them from this machine, one line
  each under the project - `works` (HTTP 2xx or 3xx, a redirect not followed), `http <code>`, `timeout`,
  `unreachable` - so a site that serves while its host's ssh is down shows as such; a `server.url` that is not a
  local address is checked from here the same way. The rows carry them (`projects[].public`); the host page of the
  cserver shows them as links.
- **The sync backups are result artifacts:** what `cx host sync --backup` and `cxt sync` keep goes to the result
  artifact `sync-backup--<repository>` (`sync-backup--<alias>--<uid>` for a named sync) of each side's `local`
  repository, under `<the other side>/<run id>/` (`<run id>/` for a named sync) - listed by `cx result ls`; the host's
  copy gets its `_cmeta` after a run that put files there (and a reindex of its `local` for `cx host sync`). The
  remote side of a named sync uses the `local` repository of the host's cMeta home (its declared `sync: repos_path`,
  else the probed home; `cx host sync_endpoint` carries it), whatever folder is synced: a web root's parent belongs
  to root, and rclone moves the replaced files, so the synced folder and the home must share a filesystem. Before:
  `.cmeta-sync-backups/` beside the synced folder, which no index knew.
- **A pair's identity is its own definition, not the task's built-in filters:** a built-in state filter added by a
  release (this one added `- **/result/sync-backup--*/**`) made every named sync stop with "endpoints/filters changed;
  review --plan, then explicitly use --resync". The identity now digests the definition's own filters, the mode and the
  endpoints; a state digested the old way (0.55.0 and before) is accepted and rewritten at the next success. The backup
  artifact of a pair carries `backup_of`, not `sync_uid` (which is how the pair's state is found).
- **The step that marks a sync's backup artifact on the host cannot hang:** its rclone calls run with the sftp
  hash check off (an `lsf` through the external ssh never returned without it, and a finished sync hung for ever)
  and a time limit; a failure of that step is a warning on stdout, never an error of the sync that succeeded.

## 0.55.0
- **A machine serves the fleet with the key the fleet reaches it with:** `cx task run run-openssh --host=<the host
  artifact this machine is>` allows the public key of that host's `access: key`, as this machine finds it. New:
  `cx host key <host | <category>::<artifact>/<file>>` - the key file cx uses for a host (the artifact the reference
  names when it is here, else the copy a secret holds, else `~/.ssh`) and the public key beside it; it prints paths,
  never a key. `--keys` of run-openssh takes references too: `secret::<alias>` (the secret's `ssh.public_key`) and
  `<category>::<artifact>/<file>` (a private key named there stands for the `.pub` beside it); a private key file is
  refused. Without `--host` or `--keys` the user's `~/.ssh/authorized_keys` is allowed, as before.
- **`cxai`** (cMeta 0.37.6) is named beside `cxt run-ai` in the documents of run-ai: `cxai ...` = `cx task run run-ai ...`,
  `ucxai` with a bare `--home` first.
- **run-openssh in the foreground, to watch it:** `--foreground` keeps the server attached to the console that started it
  (its log on the screen instead of the log file; Ctrl-C, the window closed or `stop` from another window ends it);
  `--sshd_log_level=INFO|VERBOSE|DEBUG..DEBUG3` is sshd's LogLevel (VERBOSE: every session started - shell, command or
  subsystem - with the client's address; sshd never prints a command's text). The name avoids `--log_level`, cMeta's own
  flag, which swallows a task parameter of that name. Two lines of noise gone from the log: sshd writes its pid file
  into the server's folder on Windows too (no "Couldn't create pid file __PROGRAMDATA__\ssh" - a user cannot write
  there), and the readiness and status probes bind the port instead of connecting to it (OpenSSH 9.8+ wrote a
  "penalty ... connections without attempting authentication" line for each probe).
- **`cxt run-ai --cx`** is `--harness=codex` in short (an error together with another `--harness`).
- **`cx host sync --backup`:** what a run overwrites or deletes is kept in `.cmeta-sync-backups/<repository>/<run id>/`
  beside the `repos` folder of each side (rclone's `--backup-dir1` / `--backup-dir2` for a bisync, `--backup-dir` on the
  host for a copy; nothing for git) - the convention of the named syncs of `cxt sync`, which keep such a backup on every
  run; outside every repository, so never indexed; nothing prunes it.
- **`cx host screens <host> --quit=<name>`** ends that Screen session there (its shell and what ran in it - a cancel for
  a run-ai session started on another machine), then lists what is left; the answer says whether Screen found it.
- **`cx host status` asks sshd for its identification line,** not only for an open port: a host whose port accepts and
  closes at once is `refused`, one that stays silent is `no banner` - neither can run a command, and the table said `up`
  for both (a VM of 2026-10-25: up in the table, every ssh reset). The projects of such a host say `host
  refused` / `host no banner`.
- **A tool without compiler flags is refused as a compiler** by setup-compile (before: `--use.compiler-c.name=llvm` on
  Windows ran `clang program.c` with no flags, built `a.exe` and stopped at "Target file hello was not created"); the
  message names the mistake: the toolchain is `llvm`, the compiler `clang`.

## 0.54.2
- **`cx host screens <host>`:** the GNU Screen sessions of a host's user from here - name, pid, state (attached,
  detached), the start time where Screen prints one and the titles of the windows (a run-ai terminal shows its
  project) where Screen answers `-Q`; read only (nothing installed: no Screen means no screens), exit 0 also when there
  is none, `--tags` / `--machine` / `--type` for several hosts.
- **The persistent terminals work with any GNU Screen** (the user's rule: tools adapt to every version): the launch
  asks for no version any more (0.54.1 asked for 4.2 or later). A Screen with `-Q` (4.2+) lists the windows of an
  existing session before attaching; an older one answers `-Q` with its usage and exit 1, so nothing is listed, and
  creating, detaching and reattaching work the same - checked for real with Screen 4.00.03 (macOS), 4.08, 4.09 and
  5.0. The list of windows now asks the Screen the session runs with (before: the first `screen` on the PATH, Apple's
  4.00.03 on a Mac whose sessions run with Homebrew's). The lifecycle test runs with whatever Screen is installed,
  reads the window title only where `-Q` exists and reconnects as a real client does (Apple's 4.00.03 accepts a
  reattach about a second after a drop, no earlier).
- **`cmd_get_version_exit_codes` in a tool's `_desc.yaml`:** the exit codes of `cmd_get_version` that still carry the
  version (default `[0]`). `tool/screen` declares `[0, 1]`: macOS's own `/usr/bin/screen` (4.00.03) prints its version
  for `-v` and exits 1, so the detection never took it before; of several copies the newest is used (Homebrew's next
  to Apple's).

## 0.54.1
- **The persistent terminals ask for GNU Screen 4.2 or later:** `cx host ssh --screen` and `--on_screen` read a
  session's windows with `-Q` (Screen 4.2), so their launch asks `cx tool run screen --version=">=4.2"`
  (`SCREEN_VERSION` of the host category); `tool/screen` itself still takes any version. macOS ships Screen 4.00.03
  in `/usr/bin`, so on a Mac the setup takes Homebrew's current Screen (it asks before installing; `-q` installs);
  `tool/screen` searches Homebrew's folders on macOS even when a non-login shell lacks them on its PATH.

## 0.54.0
- **run-ai resumes an existing workspace automatically:** plain `cxt run-ai` finds the nearest `!AI` in the
  current directory or its parents and continues that workspace's latest conversation without asking. This
  works inside dated scratch workspaces and their subdirectories, as well as ordinary folders. Detection
  stops at a known cMeta artifact or repository boundary; an explicit `--project` still wins, and `-l` starts
  a fresh workspace.
- **run-ai scratch projects and first-run confirmation:** `-l` / `--log_project` creates a new dated workspace
  under the active home's local `log::task-run-ai` artifact, with its own `!AI`. Its directory is named
  `YYYYMMDD-HHMM`; `-l="quick question"` adds `.quick question`. A prompt uses `--prompt="..."` separately.
  Names are portable and collisions get a numeric suffix. The agent works there, and the directory is printed
  before and after it runs. A first real run outside cMeta asks before creating a new `!AI` (Enter continues);
  `-q` keeps unattended behavior, existing `!AI` folders do not ask again, and dry runs create nothing.
- **Persistent interactive terminals:** `cx host ssh <host> --screen[=<name>]` creates or reconnects a GNU Screen
  shell (`cx-host` by default). `cxt run-ai --project=<cRef> --on=<host> --on_screen[=<name>]` does the same for
  run-ai (default `run-ai`; other task commands use their artifact alias). SSH disconnections leave the command
  running; repeating the name attaches without starting it again or resubmitting the prompt. Existing window
  titles identify the project; normal shell/task exit closes its last window. GNU Screen is a cMeta tool on the
  POSIX target. The flags require an interactive terminal and refuse incompatible cleanup/detach options.
  Explicitly empty values (`--screen=` / `--on_screen=`) also choose the default name, for batch launchers
  with an optional argument; omitting the flag keeps the ordinary behavior.
- **`cx host backup` and `cx host restore`: what only a host holds, kept in its machine artifact.** A host's
  `backup:` block names its config artifacts, state, secrets, start scripts (`paths`, relative to the login home or
  absolute; `{path, files: [globs]}` for a few files of a folder) and root-only files (`sudo_paths`, copied through a
  staging folder with passwordless sudo); `cx host backup <host>` copies them into
  `<machine>/backup/<host>/<YYYYMMDD-HHMM>/` with `backup.yaml` (where each entry came from, its size and the mode of
  every file inside), `keep: N` dated backups. `cx host restore <host>` puts the newest one back - or `--source=<a
  backup folder>`, the backup of the host a rebuilt one replaces - with the recorded modes (sudo for root-only entries),
  makes a folder that was empty on the host again, then runs `backup: commands: after_restore`; `--into=<folder>` lands
  everything under a folder instead (a look, or a test on a disposable host), `--paths=a,b` restores a part, a
  production host needs `--yes`; nothing on the host is deleted by a restore. Tested by restoring a production VM's
  backup into a folder of a test host.
- **run-ai on several machines:** a project's `!AI` folder can be bisynced between machines and worked on from
  either. Every run record names its host (`--conversations` shows `on <host>`); `!AI/log/<stamp>.running` marks a
  live run (removed when it ends, also when the harness dies), and the next run reports one of another machine in
  one line - `--other_runs=ask|refuse` (config key `other_runs`) asks or refuses instead, a marker of this machine
  whose process is gone is removed. The two copies rclone bisync keeps of a file changed on both sides
  (`<name>.conflict1`, `.conflict2`) are folded back at the start of every run and of `--conversations` for run-ai's
  own records (the conversation's runs and sessions merged, the transcript's segments kept) and listed for the agent
  to merge for memories and skills. The orientation tells every harness to write a location inside an artifact as
  `{{{<category>::<alias>,<UID>}}}/<relative path>`, which resolves on any machine; `--project=<cRef>` with the task
  engine's `--on=<host> --on_detach` starts a run on another machine that outlives this one.
- **host: a partial repository (`artifacts:`):** a repository too big to copy travels as a selection of its
  artifacts, two-way like any other: `artifacts:` in its sync entry (or `--artifacts="a;b"` on a push) takes cRef
  patterns - `my.project::cMeta/!AI` (a path inside an artifact, with its `_cmeta` and `_desc`), `work::2026*` (a
  folder glob through the category's shard folders, so an artifact made later on either side is in it). The
  repository's `_cmr.yaml` and the definitions of the categories it holds itself come along (not those of a
  repository nested in its folder), and the first sync or push plugs it on the host. A filtered bisync is kept safe:
  the rules of the last run are recorded beside rclone's listings and a run whose rules changed stops and asks for
  `--resync`. `PARTIAL.md` at the root of the host's copy says what it holds, from where and since when. A partial
  repository is never pushed whole.
- **host: the keys of another orchestrator, and a repository of secrets:** a host key named by a reference whose
  artifact is not on this machine (`key: my.keys::ssh-x/2026/id_ed25519` on a second orchestrator) is the copy a
  `secret` artifact holds (its `files.from` and `files.names`), before the old fallback to `~/.ssh/<name>`, which now
  warns. A repository with `secrets: true` is never synced; `cx host push <host> <repo> --artifacts="secret::a;..."
  --secrets` sends the secrets a host needs, by name, into a folder only its user can read, plugs it and runs
  `cx secret check --fix` there. `cx host push` also takes a repository registered here by its alias.
- **secret: `cx secret which` and `cx secret check --fix`:** `which <category>::<artifact>/<file>` names the secret
  holding a copy of that file and its path; `check --fix` makes a key of the artifact that others can read
  owner-only (a copy over sftp arrives as 664). `cx secret ls` shows the repository of each secret again.
- **tool/paperclip and task/run-paperclip:** [Paperclip](https://github.com/paperclipai/paperclip) (MIT), a
  control plane for teams of AI agents. The tool installs its npm CLI `paperclipai` (2026.1012.0) into the cache
  entry with cMeta's Node.js 24.11+ (an older Node found is replaced by the node-js tool's LTS), with a launcher that
  turns its telemetry off. The task runs a server of this user: onboarded with the quickstart defaults the first time
  (an embedded PostgreSQL), then `paperclipai run`, in a session of its own, its data in `~/.local/state/paperclip`
  (`--data_dir`), loopback by default (`--bind=lan|tailnet` with a login), until `/api/health` answers; `status` and
  `stop`. Linux and macOS (Windows: `--on=wsl` or a host).
- **`--on_detach` and `cx host run` from a Windows terminal keep quoted words intact:** a detached run asks for no
  terminal, so its words reach the host on stdin from a temporary script; a command run WITH a terminal that holds a
  double quote, `^`, `%` or a line break travels base64-encoded to a POSIX host and runs there from a temporary
  script. Before, cmd.exe stripped the double quotes on the way to ssh.exe and bash saw `'''...'''` ("syntax error
  near unexpected token `('").
- **run-ai: `--login` and `--login_status`:** a harness signed in on this machine, in this terminal, through its tool
  (`cx tool run <tool> -- <words>`: the tool set up first when missing) - the words are facts of each tool's
  `_desc.yaml` (`login:`, `login_status:`): claude `auth login` / `auth status`, codex `login --device-auth` (a URL
  and a code, no callback port: works over ssh) / `login status`, opencode `auth login` / `auth list`, openclaw
  `onboard` / `models status`, hermes `model`, antigravity and gemini an interactive start. With `--on=<host>` from a
  terminal it signs the harness in there. `--login_status` needs no terminal.

## 0.53.0
- **Retired hosts and machines:** `retired: true` in a host's or a machine's `_desc.yaml` keeps its record
  without contacting its old endpoint. `cx host ls` and `cx host status` show `retired` (status skips the
  transport and project-server checks; `--active` leaves it out), `cx machine ls` gets a STATUS column, and
  JSON rows and `show` carry `retired` and `status`. Retirement is declared, never inferred from a failed
  connection or an alias; a machine and its hosts are retired separately.
- **run-website: the repositories in place for Docker:** `--repositories=global` now works in Docker too: the
  repositories of the website task, of its inputs and of the tooling are mounted into the instance and
  plugged into its own home, and the worker comes from there. A state prepared that way keeps no `src/`,
  `inputs/` or tooling copy, so an edited or synced recipe is what the next start runs; a state without
  copies refuses an isolated run. Natively, `global` runs the orchestrator's launcher instead of a copy.
  Isolated deployments are unchanged.
- **run-website: `deployment.data`:** a website task may name a result for what the site changes while it
  runs (logs, uploads); it is made on first use, bind-mounted read-write like the backups (a host folder,
  also on Windows) and described in `CMETA_ARTIFACT_MOUNTS` as `data`.

## 0.52.0
- **tool/cmeta: cMeta 0.37.5 by default** (declarative website task adapters in the engine).
- **secret: a secret of kind file names its file as `file: {path: files/<name>}`:** `cx secret show` and
  `cx secret check` see it, and `check` reports any other reader of a token or a file secret the way it did
  for a private key.
- **`cx host status` / `cx host ls`: project rows in the host columns:** the projects of a host are printed
  aligned under its row (status, health URL, versions after the last column). The host rows returned to
  programs also carry the address, the artifact UID, the tags and whether the host was made from a template.
- **Website instances in the invoking cMeta home:** a `project.yaml` with `home: current` describes a site that
  runs in the home that calls it (one site on a machine with its global repositories) instead of in a project
  home of its own. `manage-cmeta-project` checks the declared repositories, creates the instance's `state`
  artifact (data, secrets, runtime) and generates `__info`, `__run_server`, `__run_server_in_docker` and
  `__run_server_nohup.sh`, plus `___sync_all.bat`/`.sh` from a `syncs:` list (`host::` steps run
  `cx host sync`, the others `sync --require-initialized --live`). A native run starts in the background with
  `--detach` and answers `--status`, `--logs` and `--stop` (the whole process tree). A Docker run mounts the
  declared repositories read-only by alias, the state's data read-write (shared with native runs) and its
  secrets read-only, and keeps an empty-seeded persistent local repository in the state. `{state}`,
  `{secrets}` and `{cmeta_home}` in the declared parameters expand per mode. Project homes keep their behavior.
- **sync: optional removal of empty directories:** `remove_empty_dirs: true` in a bisync definition (or
  `--remove-empty-dirs` for one run) removes the included empty directories on both endpoints after a
  successful run, including the empty ancestors of deleted artifacts. Transfer roots, excluded and nonempty
  directories are kept, a dry run only previews, and an established baseline needs no resync. Off by default.
- **Standalone cMeta projects:** `manage-cmeta-project` bootstraps/adopts a project home,
  discovers its repositories and generates thin root shell scripts for setup, reindex,
  Git updates and native/Docker execution. Optional new venvs inherit the invoking
  Python/cMeta unless explicitly overridden; existing environments are preserved.
  `run-website` can use these projects or run natively in the current home. Docker
  data is seeded once into a persistent host local repository; legacy website state
  deployments remain compatible. No automatic remote deployment or sync is added.
- **Windows-owned website deployments:** `run-website --mode=docker` can create protected state in the
  Windows orchestrator while its legacy runtime uses an artifact-owned Linux volume. `get-host--docker`
  supports optional state-volume storage, persistent UID-based ownership records and labels, refusal of
  missing/foreign volumes, and retained volumes across container recreation. Existing bind mounts remain
  compatible. Portable source/diagnostics and completed backup results stay visible in Windows; generated
  Bash launch scripts use LF line endings. Host recreation checks registered volumes before starting.
- **Website deployments inside cMeta:** new protected `state` category holds mutable deployed source,
  private repositories/environments and service volumes. `run-website` stages a movable recipe and its
  checked result inputs once, then runs that same task natively or through Docker with separate result
  backup histories. Private-home paths rebase when state moves; source edits survive preparation.
  Optional declared Linux software capture supports native execution without installing host services.
  Selected Docker mounts now also accept contained state subdirectories; existing result/cache roots
  and named volumes retain their behavior.
- **Selected artifact mounts for Docker instances:** container templates can declare `instance_artifacts`,
  or tasks can pass `--on_artifacts.<key>=result::local:<name>`, to bind individual host cache/result roots.
  Writable results are created if missing; read-only mounts must exist. The container receives paths in
  `CMETA_ARTIFACT_MOUNTS`. Real paths support state on another disk without sharing the host's local repo.
  Existing named-volume instances retain their mounts; saved Docker arguments replay correctly on Windows.
- **Elasticsearch and OpenSearch tools:** detect existing installations or install checked official archives
  with their bundled Java runtimes. Defaults live in each tool's description, with standard explicit-version,
  version-list and update controls. Setup does not start a service or configure security/data storage.
  Windows launchers avoid cmd delayed-expansion damage to paths containing `!`.
- **Complete release distributions:** the shared release installer can retain a full archive tree and check
  per-asset SHA-512 files, alongside its existing single-binary/SHA-256 behavior. Extraction rejects escaping
  paths/links and special files.

## 0.51.0
- **`tool/cmeta` installs cMeta 0.37.4 by default** (was 0.37.1).
- **Optional persistent instance volumes for container templates:** `get-host--docker` accepts
  `instance_volumes` with `{instance}` / `{home}` placeholders. A template can keep its own CMETA on a named
  Linux volume across container recreation, without sharing the orchestrator's local repository or cache.
- **Tools at newer default versions**, after an exploration of the pinned and the newest versions on Windows, Linux
  and macOS (`cx tool check-updates`, `explore-tool-versions` on each machine through `test-on-hosts`, `--promote`):
  ansible 2.21.5, ansible-lint 26.10.1, az 2.91.0, cloudflared 2026.10.1, flux 2.9.6, golangci-lint 2.15.0, helm
  4.3.1, hyperfine 2.0.0, kubelogin 0.2.21, kustomize 5.8.3, llama-cpp 11707 (the release tool, and `b11707` as the
  default checkout of `build-llama-cpp`, built from source on Windows, Linux and macOS; the `llama-cpp` container
  stack follows the tool), llvm 23.1.3 (with the C matmul program through clang), opentofu 1.13.1, rclone 1.75.2,
  terraform 1.16.6. Ansible and ansible-lint stay Linux and macOS tools (no Windows
  control node). `lib-litert-android` keeps 2.2.0: LiteRT 2.3.0 publishes no `litert_npu_runtime_libraries_jit.zip`,
  which its install unpacks - a `latest_limits` entry (`>=2.3.0`) says so, and the install now names the missing file
  instead of guessing that the GitHub API was unreachable. `flm` knows the checksums of 1.0.9 (an unknown release
  failed at once; the default stays 1.0.7 until an NPU machine runs it).
- **Windows installs that need administrator rights say so** (`requires_sudo: windows: True`): git, gh, cloudflared,
  node-js, llvm, microsoft.windows.adk, podman, tailscale, vulkan-sdk and open-ssh, whose winget packages install per
  machine or elevate themselves (read from the winget manifests). A quiet run (`-q`) that is not elevated no longer
  starts their winget fallback with a UAC prompt nobody answers; the release downloads of cloudflared, llvm and
  node-js need no rights and are not affected. open-ssh installs `Microsoft.OpenSSH.Preview` (winget renamed the
  `Microsoft.OpenSSH.Beta` package).
- **`explore-tool-versions --promote`: a failure the known version shares is no limit.** A newer version that failed
  on an OS where the known version fails with the same class of error (Ansible on Windows, a missing system library,
  no NPU) was proposed as a `latest_limits` entry and never as the next default; such a failure now says that the
  machine cannot run the tool at all, and the newer version is promoted where it works. The README shows how to
  explore a tool that another tool sets up with a version of its own (`llvm` under `clang`: `--use_key=compiler-c`).
- **`test-on-hosts --action=peek|collect` from another directory.** The round's local folder is the sandbox of the
  shell's test session, else the current directory: a peek from elsewhere made a `test-on-hosts-<id>` folder there
  for its helper script (also inside a repository) and reported this machine's part as running, a collect copied
  nothing without a word. The helper script now goes to a temporary folder, and both say where they looked. And
  `--action=remove` removes this machine's part on Windows also when its cache holds a git clone (read-only object
  files, which `shutil.rmtree` left: the round stayed on disk) - through the engine's `safe_delete_directory`.
- **One compiler family per build** (task `compiler`). A request that names no compiler takes the family of the
  other language's compiler of the same run - the one already set up, else the one asked for with
  `--use.compiler-<lang>.name` (`compiler_families` in its `_desc.yaml`). `--use.compiler-c.name=clang` alone now
  builds the C++ sources with clang-cpp too, whichever language a program sets up first; before, a build could get C
  by clang and C++ by the OS's preferred compiler (MSVC on Windows: CMake stopped; gcc on Linux: an unresolved OpenMP
  symbol at the link). An INFO line says which compiler leads, set up or asked for. And a request without a name is
  cached as `selected: auto`: it never takes an entry made by a request that named a compiler, so one run with
  clang no longer makes clang the default C compiler of every later run of the home. An entry made before has no
  `selected` and counts as named: the first default request makes its own entry once.
- **certbot 5.8.0 by default, installed on a bare system.** Its Apache plugin needs `python-augeas`, which has no
  wheels: the new tool `lib-augeas` sets up the Augeas development files (the distribution's package with sudo:
  Debian, Ubuntu, Fedora, RHEL, openSUSE, Alpine, Arch; brew on macOS), and the C extension is built with the C
  compiler of cMeta's compiler task. `common_pyvenv` has a new SPEC key for that, `c_compiler: True`: the compiler is
  set up first and passed to the build as `CC`, so a machine without `cc` on its PATH works too.
- **Android NDK 30.0.16248370 by default** (was 29.0.14206865), and its version list reads both forms of
  sdkmanager's package names (`ndk;<version>`, and `ndk/<version>` of the command-line tools 23.0).
- **The Android SDK command-line tools download from Google's repository** (`cmdline-tools;<release>` of
  `repository2-3.xml`, SHA-1 checked, unpacked as `cmdline-tools/latest` in the cache entry, no administrator
  rights): winget no longer has their package, which was the only Windows route, and Linux no longer needs brew for
  them; brew stays the macOS fallback. The default release is 22.0: in 23.0 sdkmanager is a shim of the new Android
  CLI (`android sdk`), with other output and without the Java entry point the tools here use, so a `latest_limits`
  entry keeps it out of `latest` until they are ported. On Windows the tool's command is sdkmanager's Java entry
  point: Google's `sdkmanager.bat` drops every `!` of JAVA_HOME and of its own folder ("Java version 17 or higher is
  required" with a JDK in such a folder). Its versions are listed from the same index (`--versions`, `check-updates`).
- **LibTorch 2.14.1 prebuilt** (`torch-cpp-prebuilt`, and the prebuilt default of `torch-cpp`; was 2.7.1, which stays
  pinned for `--version=2.7.1`): the archives of Linux (cpu, cu126, cu130, cu132, rocm7.2), Windows (cpu, cu126,
  cu130, cu132, ARM64 cpu) and macOS arm64 with their SHA-256 and the GPU architectures of each CUDA build. The CUDA 13
  builds have no code for Maxwell, Pascal and Volta GPUs, which take cu126. The Linux archives lost `cxx11-abi` from
  their names (the C++11 ABI is the only one since 2.8).
- **`test-on-hosts`: this machine's part of a round in a folder of its own choosing** (`cx config set
  task-test-on-hosts --meta.here_dir=<folder>`, default `~/cmeta-tests`, as on the other hosts). On Windows a round
  home under a deep session folder made MSVC fail on paths over 260 characters (C1083 in CMake's test compile of
  build-llama-cpp); `D:\cmeta-tests` keeps them short. `round.json` records the folder, so peek, collect and remove
  find it from any directory.
- **Container images say the cMeta inside** (category `container`). A base built under a moving tag is read once
  after its build and tagged with what it holds: `-cmeta-latest` (the newest PyPI release at its build) also gets
  `-cmeta-0.37.4`, a git install is named apart as `-cmeta-git[-<ref>]` and also gets `-cmeta-git-<commit8>` (before,
  a git build and a PyPI build overwrote each other's `-cmeta-latest`). The version comes from the image itself, not
  from PyPI or a cTuning.ai service. Nothing is rebuilt for a new release: `--refresh_cmeta` (`build`, `run`,
  `start`, `test`; `--on_refresh_cmeta` for an instance) builds the layers of uv and cMeta again with the OS layers
  from the cache, and an image on a base is built again when the base image it was built on changed (label
  `cmeta.base_image_id`). `cx container ps` lists one line per image with the cMeta inside; `cx container clean
  --old` removes the images a newer build replaced (an image a container uses is kept). The refresh lines of
  `Containerfile.base` are no part of a build's identity, so the images built before are used as they are.
- **New tools: NVIDIA OpenShell and NemoClaw.** `tool/openshell` installs OpenShell's CLI and gateway from the pinned
  release (0.1.4: the static CLI and the glibc gateway on Linux, both on macOS on Apple Silicon), each checked against
  the release's SHA-256 list; Windows runs it in WSL2. `task/run-openshell-gateway` runs a gateway of this user
  without upstream's package or service (`start`, `status`, `test`, `stop`, `remove`): its keys, configuration,
  database and log in a folder of its own, plaintext on 127.0.0.1 only, telemetry off, a session of its own, the
  registration with the CLI, a test sandbox. Without `--driver` it takes Docker when its daemon answers, else Podman
  5 or newer (the gateway's own detection tried an old Podman first, and found no Docker Desktop); the Podman driver
  starts the user's Podman socket when it is not running, and a sandbox that cannot reach the gateway through Docker
  Desktop names the cure (its host networking).
  `tool/nemoclaw` builds NemoClaw's CLI from the pinned release tag (0.0.135) with cMeta's git and Node.js, as
  upstream's installer builds it but without its system changes (the npm package `nemoclaw` is a placeholder, not
  NVIDIA's), and points it at cMeta's OpenShell.
- **Fix: `--on=docker`, `--on=podman` and `--on=wsl` did not see an artifact added after the instance was made.**
  The instance sees its repositories live, but its index knew only what it saw when it indexed them, so a tool added
  that afternoon was "not found" inside. An instance that is reused now reindexes inside each repository whose
  folders changed here since (a signature of its first-level folders, `mounted-signatures.json` next to the
  instance's artifact; the repository only, `cx repo reindex <alias>`). `--on=<host>` does the same for a WSL host
  of this machine that plugs this machine's repositories from `/mnt/<drive>`. `--on_refresh_cmeta` on an existing
  instance says that the instance keeps its image.
- **ollama 0.40.5 and obsidian 1.14.4 by default**; nginx keeps its stable line (1.30): a `latest_limits` entry
  leaves out the 1.31 mainline. **Fix: an ollama next to a running Ollama server got the server's version** -
  `ollama --version` names the server first and this binary only on a second line ("client version is"), which now
  wins.

## 0.50.1
- **Fix: `cx host pull --files` from a container or a WSL instance deleted local files.** The whole folder was copied
  into the local folder (the current directory by default) and every file there that did not match the patterns was
  then deleted - also the files that were there before the pull. Now only the matching files come, with their
  sub-folders, and nothing else in the local folder is touched: a container's folder lands in a folder of its own
  first (`docker cp` cannot choose files), a WSL instance copies the matching files alone (`find` + `cp --parents`) -
  its copy of the whole folder also failed on names that differ by case only (NTFS), which broke the collect of
  `test-on-hosts` rounds on WSL hosts. Tests: `test_host_pull_files.py`.
- **Fix: a deadline just opened has its whole length left.** A deadline ends at the monotonic clock + N seconds; with
  the clock just below a power of two (512 s after a boot - a fresh CI runner) the sum takes a coarser exponent and
  rounds up, and a deadline of 60 s just opened had 60.00000000000006 s left, reported as 61 (`test_compile_deadline`
  failed now and then on CI). The time left is rounded to the microsecond before it is rounded up to whole seconds.

## 0.50.0
- **Run any command on another host: `--on`.** `--on=<target>` on any `cx task run`, `cx program run`, `cx tool setup`
  or `cx app run` hands the whole command line, as typed, to another host and returns its result: a fleet host (ssh;
  a Windows host through PowerShell), or an instance made on first use from a container template - `docker[:<template>]`,
  `podman[:<template>]` (rootless, kept alive by lingering), `wsl[:<template>]` (a WSL 2 distribution made from the
  template's image). An instance is a host artifact named after the machine that carries it
  (`<machine>-docker-<template>-<version>`); its cMeta home and cache are its own, the machine's repositories are
  mounted into it live. `--on_template.<key>` (an OS version, another FROM, the cmeta-aops checkout of a stack),
  `--on_distro` (the base of an app template), `--on_instance`, `--on_repos`, `--on_data`, `--on_arch`, `--on_pull`
  (the run's folder comes back), `--on_rm` (a throwaway instance), `--on_detach` with `--on_ports` (a server kept
  running, its ports on 127.0.0.1), `--on_isolated` (this machine's repositories in a throwaway home on an ssh host)
  and `--on=here` (stay local) shape it. The inner run's provenance and repro records carry `run_on`. An artifact may
  carry its own route in an `'on':` block of its `_desc.yaml` (`requires_os`, a route per OS, `default`): test-sglang
  goes into the SGLang stack on Windows and macOS, test-vllm into docker on Windows. `cx host run --interactive` and
  the terminal pass-through let a delegated run ask its questions.
- **Hosts, machines and containers as artifacts.** The `host` and `machine` categories: `cx host ls` (`--made` for
  instances), `show`, `status`, `probe`, `run`, `ssh`, `push`, `pull`, `upgrade`, `restart`, `snapshot` / `restore`
  (docker: a committed image; WSL: an exported tar) and `destroy`. A host knows the machine it runs on by a system id
  (a hash of the OS's machine id, recorded by the probe) before its hostname; `cx host whoami` names this machine's
  host artifact; `cx host push` rescans only the pushed repository. The `container` category builds and runs docker
  and podman containers from templates: base templates `ubuntu` (26.04 by default), `debian`, `fedora`, `rockylinux`,
  `amazonlinux`, `azurelinux` and `opensuse` (zypper), with compute overlays (`cuda`, `rocm`) and the OpenMP runtime
  prebuilt binaries need; app templates on a base (`cmeta-test`, `cmeta-cserver`, `llama-cpp` with llama.cpp set up by
  cMeta in the image); stack bases on a project's own image (`vllm-cuda`, `sglang` per compute) with cMeta on top,
  pointed at the image's Python. The user inside takes the machine user's uid on a Linux engine; a distribution whose
  Python is older than 3.9 gets one from uv; sudo works under rootless podman; podman gets full image names; instances
  run with an init process; Docker Desktop over ssh (macOS, Windows) uses a config without the credential store and
  the classic builder. An app's compute overlay adds to its base's: the keys the base declares (llama-cpp's CUDA
  builds on the devel image), the base's GPU run flags kept; ubuntu's CUDA images name their CUDA version and flavour;
  an instance made with other template keys (another FROM, CUDA version or flavour) has a name of its own.
  `cx container render` needs no engine installed. The `docker` stub category is gone.
- **Matrices with `test-on-hosts`.** `--hosts` takes instance refs (`docker:debian --on_template.os_version=13`,
  `podman:fedora`, `wsl`): each instance runs the commands in a throwaway cMeta home on the tree it mounts. A ref that
  cannot be made is said and left out while the others run; the round is recorded (`round.json`), so `peek`, `collect`
  and `remove` need no `--hosts`; a WSL host starts the round with `setsid`; a host whose `cx` keeps a home of its own
  is said in the round and its home is not plugged into.
- **Data repositories and portable cached results.** A data task (get-hf-model, get-hf-dataset: `cache_repo_key:
  data`) keeps its entries in the repository named by `cache_repos.<key>` of `config::task` (or
  `--use.init.cache_repos.<key>=<repo>`); with `--on` those repositories are mounted into the instance and indexed
  again after the run. A cached result reused from another place (a moved entry, another mount path, another OS) has
  its paths rewritten to the entry's current place.
- **Secrets.** The `secret` category keeps identities and credentials as artifacts with their files inside (a
  repository flagged `secrets: true` is never synced or mounted): `cx secret ls`, `show`, `check`, `import`, and
  `generate` (an ed25519 pair without a passphrase where the identity names it), `use` (a git identity in one clone,
  or `--git_global`), `render` (a git include file). `task fix-ssh-key-permissions` gives a private key the
  permissions OpenSSH wants on any OS (on Windows an ACL of the user, SYSTEM and Administrators by SIDs, rules of
  others set on the file itself removed) and with `--check` says who else can read it.
- **GPU containers and machine defaults.** `tool::nvidia-container-toolkit` (Linux: NVIDIA's repository, the pinned
  packages, docker's `nvidia` runtime and podman's CDI file); a CUDA instance on a Linux engine without it stops with
  that cure. `use` in `config::task` holds a machine's own defaults of `--use` (the command line wins).
- **New tools: `apache2`, `nginx`, `lima`, `colima`.** Apache and nginx from the distribution's packages with their
  service enabled where systemd runs, Homebrew, winget, nginx's own zip on Windows. tool/docker installs the client on
  macOS and Windows from Docker's static release and adds the user to the docker group on Linux;
  tool/microsoft.visual-studio installs on a machine without the Windows SDK.
- **Fixes found by running the matrix across distributions and architectures.** `host.os.uarch` is `arm64` on ARM
  Linux too (it was `aarch64`, which the tools did not know; the OS's own name is in `uarch_native`). A package name
  falls back through the distribution's `ID_LIKE` (Rocky, Alma and Amazon Linux get their family's `gcc-c++` and
  `openssl-devel`); Fedora and openSUSE get their own. A gcc without binutils next to it, or on Linux without the C
  library headers, is not taken, so the setup installs the toolchain. tool/lib-openssl reads OpenSSL 1.1's version.
  tool/llama-cpp builds from source when the release binary does not start (an older C++ runtime), without AVX-VNNI
  where the assembler predates it; build-llama-cpp sizes its parallel compile jobs to the free RAM. `'on':` keys are
  quoted (YAML 1.1 reads a bare `on` as true). The host and container code measures durations on the monotonic clock.
  run-ai orders conversations started in the same second by their id.
- **Wireless Android fleet connections.** `cx host connect` reuses
  `keep-adb-connection-alive` for guided pairing, a verified one-shot connection
  or a foreground reconnect loop. It follows advertised connection ports using
  saved hardware identity, keeps non-secret connection state across fleet probes,
  and can require watch hardware. Wireless host commands and an optional Android
  CPU target `device_host` reconnect before use. Legacy endpoint/period loops and
  USB host behavior remain supported; pairing PINs stay with interactive ADB.
  Host selection also accepts program contexts containing loaded API modules.
- **Android APKs through the program abstraction.** Programs inherit
  `template-android-gradle-app` and use the existing compile/run/cache/source
  tracking/provenance driver. The additive `android-app` target allows compilation
  without a device; command variants install or launch through ADB. Gradle,
  Android XML and resource changes are tracked, and generated files live inside
  the program build workspace. Native Android program targets keep their behavior.
- **Android Gradle app lifecycle through `task::android-gradle-app`.** Build with
  a project's own Gradle wrapper, install an APK with ADB, or launch an installed
  activity. Sources resolve by cRef or an explicit directory; generated files and
  verified build receipts live in cMeta cache. Device selection refuses ambiguity,
  install keeps application data, and a failed build invalidates its deploy receipt.
  Android SDK detection includes Android Studio's standard user directories and
  reads installed package revisions, preserving command detection for older layouts.
- **Apache certificates through `setup-ssl-certificate` and `tool::certbot`.**
  Discover enabled Apache hostnames, issue/install Let's Encrypt certificates,
  renew existing lineages without losing their SANs, and test renewal. Plans and
  staging dry-runs are separate from installation; all-domain selection is distinct
  from wildcard certificates, which require a configured DNS-01 plugin. Certbot
  detects an installed version first or installs a pinned Python environment with
  the matching Apache plugin. Scheduled renewal remains owned by the host.
- **Reusable `sync` definitions and `task::sync`.** Describe local/local or
  local/SSH directory and repository pairs, run ordered batches, and list them
  when no name is given. Bisync initializes on first use and keeps its listings
  in permanent cMeta result artifacts; copy and mirror are also supported.
  Previews, confirmation, backups and explicit recovery protect established state.
  Plans show full selected repository paths; `exclude_categories` optionally omits
  whole category directories across selected repositories without deleting them.
  Optional `initial_mode: mirror` seeds from the source with destination backups
  before the first successful baseline, then automatically uses ordinary bisync.
  Explicit `--initialize` and `--require-initialized` separate first use from
  regular bisync; legacy task-sync cache state is imported without resetting it.
  Optional `--live` displays rclone file operations and statistics during the run,
  retaining the complete log in the result artifact.
  Existing fleet sync and `rclone-to-ssh` entry points retain their behavior.
- **Add `tool::cmeta` for a selected Python.** Detect an existing engine or install
  from PyPI, a Git ref or a local development source. The declared default pin,
  available versions, status, upgrade and check-updates use the shared tool setup
  framework. The runtime command uses the selected interpreter's `-m cmeta`.
- **Fix named task cache lookup.** API v2 now passes `cache_name` to the cache find,
  as API v1 does. Previously a named request could search all cache entries and reuse
  an unrelated result, including when selecting a named Python environment. Regression
  coverage creates two named entries alongside an unrelated entry and verifies independent reuse.
- **Cloudflare Tunnels: `tool::cloudflared` and `task::manage-cloudflare-tunnel`.** The tool detects an installed
  cloudflared (the distribution package, brew, winget) or installs the pinned release, its SHA-256 checked against
  the asset digests of GitHub's release API (upstream lists sums only in the release notes). The task manages the
  remotely managed tunnel of a machine, whose routes are set in the Cloudflare dashboard. `status` (the default,
  no root needed) reads the connector's own metrics server for its connections and routes, tries each route's
  origin and asks each public hostname over HTTPS (a login, a Cloudflare Access redirect and an unreachable origin
  are told apart); `--strict` turns a problem into an error for monitoring. `install --token_file=<file>` runs
  cloudflared as a systemd unit (Linux) or a launchd daemon (macOS) with the token in a root-only file passed by
  `--token-file`, so it never shows on a command line or in a unit file, and copies a release out of the cMeta
  cache to `/usr/local/bin` first. `restart`, `upgrade` (through the channel the binary came from: apt, dnf, brew or
  the release) and `uninstall` complete it; every action has `--plan`, checks `sudo -n` before changing anything
  and waits for the connector, quoting cloudflared's last error when it does not come up. Windows: status only.
- **`cx host probe` forgets a retired project.** A host's `state.yaml` kept the last state of every project the host
  had ever declared, so a project taken out of its `_desc.yaml` went on showing its repositories in `cx host show`.
  The probe now keeps the saved states of the declared projects only.

## 0.47.2
- **A quiet run never answers a prompt of the system, on Windows too.** On Linux and macOS a quiet run (`-q`)
  already runs `sudo` as `sudo -n`, which fails at once instead of waiting at a password prompt nobody sees. Now
  Windows has the same rule: a tool declares `requires_sudo: windows: True` when its Windows install needs
  administrator rights (the installer asks with a UAC prompt), and a quiet run from a process that is not
  elevated does not start it. The UAC prompt would wait on the desktop for nobody, or fail without one. The setup
  ends with an error that names the command to run in an elevated terminal, or says to run the command without
  `-q` and answer the prompt. From an elevated process (an administrator terminal, a CI runner) it runs, as with
  passwordless sudo; without `-q` nothing changes. task/host records `elevated` in the Windows `os_extra`. Visual
  Studio Build Tools, WSL and the MSI fallback of az declare it. Tests: the rule for every OS
  (`test_build_and_target_helpers.py`) and a real quiet setup on Windows (`test_no_terminal_prompts.py`).
- **rclone-to-ssh copies the other way too: `--from_remote`** (copy, copyto, sync from the host to `local_dir`;
  not bisync, which goes both ways already). It is what `cx host pull` of the private fleet category builds on.

## 0.47.1
- **`cx tool check-updates`: the tools behind upstream, as a report.** For every tool with a `default_version`
  (`--all`: every tool; or the tools named, `cx tool check-updates yq,jq`), the version cMeta installs by default
  (the pin in the tool's meta, not what a machine has installed: that is `--status`) against the newest one
  `latest` may take - the cached lookups of `cx tool setup <tool> --versions` (`--refresh_versions` asks again) -
  with a status: `behind` (and its step: major, minor, patch), `current`,
  `ahead` (the pin is newer than the channel's newest), `unknown` (no source of the newest version) or `no pin`;
  `--output=<file>` writes it as Markdown (`.json`: JSON), the Python API returns a row per tool and the counts.
  Nothing is installed or changed: the lookups use only the helpers already on the machine (the rule of
  `--status`; a missing one makes that answer `unknown`). It runs on a new switch of the setup task, `--check_update` (one quiet line per
  tool; a tool's own condition for an install, such as the Android target of lib-openssl-android, is a note there,
  not a stop). lib-zlib, lib-zstd and lib-jitterentropy now list their versions (the release tags on GitHub), so
  their newest version is known too.
- **The limits of `latest` in a tool's meta.** `latest_limits` in a tool's `_desc.yaml` names the versions `latest`
  must not take, each with a reason and a date (`exclude`: a PEP 440 specifier such as `>=3.15`, `reason`,
  `since`); `latest` - the word or the policy - is then the newest version no limit excludes (the versions are
  listed only when the newest one is excluded; with no list, the known version with one warning). A version asked
  for by number is taken as asked, with a warning when a limit excludes it. `--versions` and `check-updates` show
  the limits. tool/python carries the first one: `>=3.15` (PyYAML 6.0.3 has no cp315 wheels for Windows), the cap
  of cMeta's own installer.
- **A new task, `explore-tool-versions`: a tool tried at several versions, a verdict per version, and the
  proposals they support.** `cx task run explore-tool-versions <tool>` tries the tool's known version and the newest
  one `latest` may take (and the newest one, when a limit excludes it); `--versions=a,b,latest` names the versions,
  `--last=<n>` takes the `n` newest released ones of the tool's list (`cmd_get_versions`, the cached lookup of
  `cx tool setup <tool> --versions`; `--refresh_versions` asks again) - never a range by itself, and the first lines
  of a run name each version and why it is tried. Each version is set up in a fresh cache entry (removed afterwards
  unless `--keep`), the program runs with it when asked (`--program`), and a verdict per version is appended to a
  JSONL file (`--output`, by default `explore-tool-versions-<tool>-<host>-<stamp>.jsonl` in the current directory;
  works or fails, why the version was tried, the class of the error - not available, checksum, download, build,
  crash, else the stage -, the machine, the versions of cMeta and cmeta-aops), copied into the test session of the
  shell. A sub-task that raises is a failed verdict of class `crash`, and the exploration goes on.
  `--promote --verdicts=<files or folders>` reads the verdict files of one or many machines (put in one folder; it
  never contacts a machine), prints the evidence - per tool and version, where it worked and where it failed - and
  the proposals as YAML lines: the next `default_version` (the newest version that worked wherever it was tried, on
  at least `--min_os` (2) operating systems), a new limit of `latest` (a newer version that failed somewhere), or a
  note for a version a machine's channel does not offer (an older uv) - a note, not a limit. It never writes a
  tool's meta. Tests: `test_explore_tool_versions.py`.
- **yq: `default_version` 4.53.6 -> 4.54.1**, the first bump made from the verdicts of `explore-tool-versions` (it
  works on Windows, Linux and macOS).
- **Fix: task/venv stopped the run with a traceback for a Python version uv cannot install.** `resolve_with_uv`
  raised `ValueError` ("No matching Python version for '3.14.8'", met with an older uv on Linux and macOS); now it
  is an error that names the version and where the versions come from. Test: `test_venv_python_version.py`.
- **A guard: no `run()` parameter of a task is named like a control word of the task category** (`save`, `path`,
  `new`, `info`, `tags`, ...): such a parameter never reaches `run()` - `--save=<file>` saves the context of the run
  instead. The two existing ones work by their own route and are listed (run-ai's `new`, scan-git-secrets' `path`).
- **The skills for contributors (`.claude/skills/add-task`, `add-program`, `add-tool`) follow the rules of new
  code:** no copyright line in a new file (`authors:` and the Apache-2.0 pointer only; the generated `copyright:`
  key is removed), the life of a cache entry (resumed in place after a failed or killed attempt), the typed words
  of the command line and the control words a `run()` parameter must not take.

## 0.47.0
- **Fix: only the words of the command line are read as what a task's `run()` expects; a value a parent's
  code passes to a sub-task stays as it is.** In 0.46.0 the task category converted every string parameter of
  every task of a run started from the command line, so a path that `common_release.py` handed to
  download-file's `check_file` (then annotated `bool`) stopped the run with "Invalid bool value ... for
  'check_file'": every fresh release download (`cx tool setup jq`, `yq`, `helm`, ...) failed. Now a parameter
  is converted only when the command line holds that word for it (`--key=value`, `-key=value`, `key=value`,
  `--use.<storage key>.key=value`; `cli_words` in `category/task/api/v2.py` and `v1.py`), at any depth: the
  words forwarded by `cx tool setup` and `cx program run` are still read, the Python values of a `uses` list,
  a `cm.access` call or an `@file` are not. `check_file` of download-file is a `str` (it always was a file
  name). Tests: `test_task_cli_types.py` (a parent's code calling the child with a path for a bool parameter;
  the `--use` word read in the same child).
- **Fix (Windows, since 0.42.0): the tools installed in Program Files are found again.** The tool search
  skipped a pattern such as `C:\Program Files**\OpenSSL**\**` as "a recursive search from a filesystem root",
  because it judged a pattern by the text before its first star (`C:\`). Only a whole `**` component recurses
  in Python's glob; `Program Files**` is one level, as `*`. So lib-openssl, openssl, llama-cpp,
  microsoft.windows.adk and windirstat were never found in their Program Files folders: winget answered that
  OpenSSL was already installed, the search found nothing, and every C program that links OpenSSL
  (`cx program run test-nmm-c-cpu`) failed on a fresh Windows cache. Now the folder the recursion starts from
  is what is checked (`glob_pattern_is_safe` in `category/tool/api/v1.py`): a wildcard before it is expanded
  one level and each folder it gives must be a real folder below a root, not a pseudo file system; `/*/**`
  (every folder of a disk) stays refused. Tests: `test_find_path_safety.py`.
- **Fix: the Hugging Face downloads work with huggingface_hub 2.x.** `get-hf-dataset` and `get-hf-model` gave
  `hf download` the file names of a description as `--include` patterns as they were written: the doubled
  separator of `dataset/hf-ylecun@mnist` (`mnist//train-00000-of-00001.parquet`) matched with huggingface_hub
  1.x and matches nothing with 2.2.0 - only the README came, and the MNIST program failed in a fresh cMeta home.
  Each pattern is now a clean POSIX path; the file names of the cache entries stay as described, so the entries
  already made are reused.
- **The switches of seven more tasks whose `run()` reads `**kwargs` are described in `cli_params`**, so a word
  is read as a boolean: `compile-and-run-program` (`here`, `recompile`, `skip_compile`, `skip_run`,
  `skip_size_check`), `setup-compile` and `setup-run` (`profile`, `profile_python`, `profile_cuda`,
  `profile_cuda_kernels`, `run_on_host`), `target` (`ask`, `add_env`), `clone-git-to-cache` (`version_to_dir`,
  `skip_checkout_dir`), `finish-run` (`print_line`) and `test-session` (`start`, `finish`, `prune`, `migrate`,
  `list`, `keep`, `all`, `remove_old`, `skip_usage`). Before, `cx program run <p> --recompile=no` handed on the
  text "no", which is true. The flags (`--recompile`, `--recompile-`) behave as before.
- **Guard tests over the whole repository, for the kinds of bugs found in this release**
  (`test_guards_cli_words_and_search.py`): no parameter annotated `bool` in a task or a category is used as
  text; every switch a `**kwargs` task reads (with a boolean default, or named `skip_*`, `ignore_*`, `force_*`,
  `custom_*`) is described in its `cli_params`, and the known switches stay described as `bool`; every
  `cli_params` description uses a type the engine converts; no search pattern a tool declares (`names`,
  `extra_paths`, `only_paths`, every OS) is refused by the tool search. The words of the command line are also
  tested through the real `cx` and `cxt` in a child process (`test_task_cli_types.py`): `--key=value` in any
  case, `key=value`, the flags `--key` and `--key-`, `--use.<key>.<param>` for a sub-task, a value a parent's code
  passes, an `@file`, the words after `--`, the messages of a wrong word and `CMETA_CLI_TYPES=off`; and
  `task/init` takes `file_cache`, `version_policy` and `versions_ttl_hours` from the flag, the variable and the
  config in that order (`test_init_default_cache_repo.py`).
- **`tool/docker-compose`: Docker Compose as its own binary.** `cx tool setup docker-compose` finds the
  program on the PATH and in Docker's CLI plugin folders (Docker Desktop's included), else installs the pinned
  release of docker/compose (`default_version` 5.6.0) into the cMeta cache with its SHA-256 checked against
  the release's checksums; `--versions` lists the release tags. Installing it does not install or start Docker
  Engine.
- **`tool/wsl` installs and updates the WSL runtime with Microsoft's own commands.** `cx tool setup wsl
  --install` runs `wsl.exe --install --no-distribution --web-download` (no Linux distribution is added),
  `--upgrade` runs `wsl.exe --update --web-download`; the tool's README explains the administrator terminal,
  the restart Windows may ask for, and how to add, import and set up a distribution.
- **Versions by name: `--version=known` and `--version=latest`, a policy for a request without a version,
  and the newest version of every tool looked up once and cached** (`task/setup/upgrade.py`, the setup task's
  `check_params`). `known` is `default_version` of the tool's `_desc.yaml`; `latest` is the newest version the
  tool's channel or upstream offers - the rule of `--status`: the channel's for winget, Homebrew and the system
  package manager, upstream's (the GitHub release marked latest, else the newest tag) for a release download.
  Both words are resolved to a concrete version BEFORE the cache lookup, so the cache entry's key and the
  provenance record hold a real version, and they travel to a sub-task as a version does
  (`--use.python.version=latest`). A request without a version follows a policy: `known` (the default: whatever
  is found first, else the pin - the behaviour before), `latest`, or `ask` (the question "the newest is X, the
  known one is Y: install the newest?", the known one without a terminal or with `-q`); set for one tool by
  `--use.<tool>.version_policy`, for the run by `--use.init.version_policy`, for a shell by
  `CMETA_VERSION_POLICY`, for the machine by the key `version_policy` of `config::task` (the flag wins over the
  variable, the variable over the config; `task/init` carries it as `init.version_policy`), for a tool by
  `version_policy` in its `_desc.yaml` (`latest` for a tool whose newest is always right), else `known`.
  A version chosen by a word that cannot be determined or installed falls back to the other one, once, with one
  `cMeta warning:` line, and the cache entry records the version obtained (`version_fallback` in the result);
  a version the request names is never replaced. The lookup of the newest version is cached per tool in
  `tmp::tool-versions/<tool>.json` of the local repository for `versions_ttl_hours` (24; `--use.init.
  versions_ttl_hours`, `CMETA_VERSIONS_TTL_HOURS`, `config::task`), asked once per run, refreshed with
  `--refresh_versions`; offline, the cached answer, else the known version with a line. `cx tool setup <tool>
  --versions` now also prints the known and the newest version, their source and the policy, works for a tool
  without `cmd_get_versions` (its channel's newest), and returns `known`, `latest`, `latest_source`, `policy`
  and the lookup record for the Python API; the result of a setup carries `version_resolved` (the word and
  the version it became). Tests: `test_tool_versions.py` (the helpers; the words, the policy sources, the two
  fallbacks and the cache end to end on throwaway tools, offline).
- **Reproduce a run: `cx ... -r` writes `repro/<stamp>/` and `cx @repro/<stamp>/repro.json` reruns it with
  every tool pinned to the version it used** (`category/task/api/provenance.py` `write_repro`, called by the
  task category when the outermost task of a run started with `-r` (`--repro`) ends). In the directory the
  command was run from: `repro.json` - the original request with `use.<tool>.version` = the version each tool of
  the run was used at (what the request named for a tool - a word, a partial version such as `3.12`, a range -
  becomes what it resolved to: `3.12.14`), which the engine's `@file` include replays; `tools.json` - every tool
  with its version, path, cache entry and
  parameters; `run.json` - the command line, the directory, the time, the result, the host and the cMeta version;
  `README.md` - how to rerun and how to change one version at a time. A pinned version that is no longer there is
  installed where cMeta can and fails loudly otherwise: remove the pin to let that tool float. The engine's own
  `cmeta-repro-*.json` files are written as before. Tests: `test_repro.py` (the request, the README, a run with
  `-r` and its rerun from the file, a pin that cannot be met).
- **`--use.init.file_cache=<folder>` names the file cache of one run** (the folder of large downloads and
  clones that `clone-git-to-cache`, `get-hf-model` and `get-hf-dataset` keep outside the cache entries), as the
  key `file_cache` of `config::task` does for every run; before, `task/init` refused the parameter.
- **The switches of `cx tool setup` are read as words** (`--skip_install=no`, `--use.<tool>.install=yes`): the
  setup task reads its parameters through `**kwargs`, so its 21 boolean switches are now named in `cli_params`
  of `task/setup/_desc.yaml` - before, `--skip_install=no` kept the text "no", which is true.
- **The version a tool installs by default is declared in its `_desc.yaml` only.** `default_version` of the
  tool's description is the one place that says which version cMeta installs when none is asked for, so that
  `cx tool show <tool>` answers it and a bump is one edit. The shared installers (`common_release.py`,
  `common_pyvenv.py`, `common_static_lib.py`) read it from the description (`common_release.default_version`),
  and the SPEC dicts of the 25 tools on them lose their copy; the three static libraries get the key, and
  `tool/mpi` gets `default_versions`, one per implementation. A SPEC `default_version` of a tool written before
  this version is still read when the description has none; a tool with neither gets an error naming the key.
  No behaviour change: the same versions as before. Test: `test_tool_default_version.py` (every tool on a
  shared installer declares the key, no code copy, the installers read the description). The first step of the
  work on default and latest versions of tools.
- **Prototype `setup-cmeta-host`: optional host services for Windows, Linux and macOS.**
  Terminal runs explain and ask about SSH, Tailscale, sleep settings and Windows BitLocker
  data-volume boot unlock, then ask before applying. `-q` suppresses questions; scripted changes
  require `--apply`, while `--check` and `--dry_run` inspect only. Existing services/configuration
  remain when deselected. Windows setup can keep portable SSH on the OS disk, enable unattended
  Tailscale, and provision a protected SYSTEM startup unlock task using an existing external-key
  protector without exporting key contents to cMeta. `managed`, `slurm`, `kubernetes`, `aks` and
  `mpi` profiles select no services by default; controller registration and workload launchers
  remain separate. Includes safe metadata reports and a usage/maintenance guide. Validation:
  13 focused tests, interactive/quiet Windows CLI checks and read-only inspection of a mini PC;
  generalized live provisioning and Linux/macOS apply still need disposable-host integration tests.

## 0.46.0
- **The words of the command line reach a task as what its `run()` expects (cMeta 0.37+).** On a run started
  from the command line, the words given to a task - on its command line or through `--use.<key>.<param>` for a
  sub-task - become booleans for the parameters `run()` annotates `bool` (`flag: bool = False`): yes/no,
  true/false, on/off and 1/0, any case; any other word stops the run with a message naming the parameter and the
  task. Before, `--x=no` handed the task the string `'no'`, which is true. A task can also describe its sensitive
  parameters in its `_desc.yaml` (`cli_params`: a type among bool, int, float and str, allowed `values`, a `min`
  and a `max`) and the task category converts and checks exactly those. The Python API is not read, nor are the
  parameters a task's own code passes to a sub-task. `cli_types: false` in a task's `_desc.yaml` and
  `CMETA_CLI_TYPES=off` keep the words text; an older engine has no helper and the words stay text too.
  The task category calls the engine's `typed_params_from_cli` before a task's `check_params` hook, in API v1
  and v2. Test: `tests/cmeta_aops_basic_tests/test_task_cli_types.py`.

## 0.45.2
- **A new task, `sync-system-clock`: the system clock measured against a time server and put right with the
  OS's own commands.** `cx task run sync-system-clock` measures the offset (w32tm on Windows, chronyc or
  timedatectl's timesync-status on Linux, sntp on macOS) and the state of the time service, and when the clock
  is off by more than `--max_offset` (1 s) or the service is not running, fixes it: Windows - the Windows Time
  service set to start automatically, started and told to resync (an elevated PowerShell, the administrator
  prompt); Linux - `timedatectl set-ntp true` and systemd-timesyncd restarted or chrony stepped; WSL2 -
  `hwclock -s` (the clock is a copy of the Windows host's; the lasting fix is the host's service); macOS -
  `sntp -sS` and network time on. `--check` reports only, `--force` fixes anyway. Root steps run with `sudo -n`
  unless the run is interactive. Why: a laptop's WSL2 clock was seen stepping by seconds every 30 s because the
  Windows host's time service was stopped - every program that compares timestamps suffers from such a clock.
  Tests: `test_sync_system_clock.py` (the parsers, the plan per OS, a `--check` on the machine).
- **A new task, `reboot`: a reboot of Windows, Linux or macOS scheduled with the OS's own command.**
  `cx task run reboot --dry_run` shows the command (`shutdown.exe /r /t <seconds>` on Windows, `shutdown -r +<minutes>`
  on Linux and macOS, through `sudo -n` unless the user is root); `--yes` schedules it after `--delay_seconds` (60;
  0 to 3600, rounded up to whole minutes on Linux and macOS). Without `--yes` nothing happens. Tests:
  `test_reboot_task.py` (the commands per OS, the limits, no reboot without `--yes`).
- **A timeout stays a timeout when the wall clock is set.** `task/cmd` told a timeout from another failure by the
  time the command took, on the wall clock: a clock set back meanwhile (NTP, a virtual machine's clock sync - WSL2
  was seen stepping it by seconds every 30 s) turned a real timeout into "failed with return code -1". Now the
  engine's own word comes first (`timed_out`, cMeta after 0.35.1), and the elapsed time of an older engine is
  measured on the monotonic clock. The deadline of a phase (`--compile_timeout`, `category/task/api/deadlines.py`)
  is kept on the monotonic clock too. Tests: `test_cmd_timeout.py` (the wall clock set back 10 s on purpose),
  `test_compile_deadline.py`.
- **More tests of timeouts and of the cache attempts.** `test_cmd_timeout.py` allows a slow system its time (the
  child 20 s, the call within 15 s - the 4 s it allowed were eaten by WSL2's clock); `test_task_cache_states.py`:
  three identical requests with the first one killed (one resumes the attempt, the other uses its result - two
  attempts in all, never two at once), a request that waits longer than `CMETA_LOCK_TIMEOUT` (the wait for an
  attempt has its own limit), and one that gives up after a short `CMETA_CACHE_WAIT_TIMEOUT` with a message that
  names it. Durations in these tests are measured on the monotonic clock.
- **`rclone-to-ssh` (and so `cx host push` and `sync`) works with a login name that contains a space.** The ssh
  command handed to rclone (`--sftp-ssh`) is quoted as one argument for the shell, and the login inside it as one
  item for rclone, which splits that value at spaces and keeps a quoted item whole: the login of a Windows account
  such as `First Last` was cut in two. A login without a space gives the same command as before.
- README: `cx --print-home` prints the path of the cMeta home alone, for scripts (cMeta after 0.35.1).
- **Every duration a task measures is on the monotonic clock.** The agent tasks (run-claude, run-codex,
  run-gemini, run-agy, run-hermes, run-opencode, run-openclaw: "Duration" and the `duration` of the result), the
  run time of run-ai, the elapsed time of rclone-to-ssh and the `self_time_*` of compile-and-run-program took the
  difference of two wall-clock times: a clock set meanwhile (NTP, a virtual machine's clock sync) made them wrong,
  even negative. A start that is also a time of day (run-openclaw's session file, run-ai's native session and
  guard) stays on the wall clock next to the monotonic one. The names and units of the results are unchanged; on
  Linux and macOS a run that spans a sleep of the machine now counts the time it was awake. A guard test keeps the
  rule for category/, task/ and tool/ (`test_durations_use_the_monotonic_clock.py`, the twin of the engine's).
  The MNIST benchmark program (`model-cnn-ylecun-mnist-pytorch`) times its imports, epochs and evaluation with
  `time.perf_counter()`.

## 0.45.1
- **Of the usable cache entries that are equal for a request, the one made last is taken - on every
  machine.** A request that matches several usable entries takes the first in this order: the task's own
  `sort_keys` or, by default, the highest version, then the priority, then the path; then the entry's `sort`
  value. Entries that were still equal fell to their aliases, which end in a random UID: a second entry made
  with `--new`, or the two entries that identical requests at once made before 0.45, were taken by chance -
  the older one on one machine, the newer on the next. Now the time of creation decides before the alias,
  the newest first (`cmeta.creation_timestamp-` after the keys above, in `category/task/api/v2.py`); nothing
  changes for entries that differ in version, priority, path or the task's own keys, and an entry without a
  time of creation comes after those that have one, in the order of before. A quiet run says in one line
  when the time decided (`NOTE: 2 cache entries have the same version, priority, path: the newest is used -
  <alias>, made <time>`), a run that asks says that such entries are listed newest first, and without the
  console nothing is printed. `cx cache show --duplicates` and `cx cache clean --duplicates` of the engine
  (cMeta 0.35.1 and later) list and remove the entries that no request can tell apart. Docs: "Several usable
  entries: which one a request takes" in `docs/cmeta-aops/task-engine.md`. Tests:
  `tests/cmeta_aops_basic_tests/test_task_cache_selection.py`.
- **The running file of a short attempt no longer stays in its finished entry on Windows.** The end of an
  attempt removes `cmeta-task-running.json`; Windows refuses to remove a file that another handle has open,
  and the file is read by everyone who classifies the entry - the lookup of another request, `cx cache
  show`. An attempt of a few milliseconds ended while such a reader was there, the refusal was swallowed,
  and the usable entry kept the file of an attempt that was over (no harm to the result; the entry looked
  as if something had run in it). The removal is now tried again until the reader is gone. Found by the
  test of identical requests at once, which failed now and then on Windows; a test holds the file open
  across the end of an attempt.
- **Python 3.15.** The suite runs on Python 3.15 in CI, next to 3.9 and 3.14 (Linux, Windows, macOS); nothing
  in the repository needed a change. Two tests did: `test_tool_upgrade.py` compared a tool's version with
  `platform.python_version()`, which carries the suffix of a pre-release (`3.15.0rc2`), and
  `test_task_cache_states.py` compared the process id on record with the one it had started, which in a
  virtual environment on Windows is the `python.exe` launcher and not the interpreter that runs the task.

## 0.45.0
- **The cache entry of a run: a failed or interrupted attempt is resumed in place by the same request, never
  served as a result, never inherited by another request; identical requests at once make one entry.** The
  task engine (`category/task/api/v2.py`) classifies the entries that match a cache query with the engine's
  `cx cache classify` (ok, running, crashed, failed, broken - cMeta 0.34.2) and: serves the usable ones as
  before; resumes, for a request without a usable entry, the newest crashed, failed or broken entry made for
  THE SAME request (`request_params`, recorded in the entry at its creation: the request's cache meta params
  with the fuzzy `@version` under its plain name and the constant match params a tool adds - a different
  version, or none where the attempt had one, gets its own new entry and the failed one stays); waits for a running one (a
  notice after 3 s, `CMETA_CACHE_WAIT_TIMEOUT`, 86400 s) and then uses its result; creates a new entry
  otherwise - the find-then-create under the lock of the cache repository's category folder, the attempt
  under the lock of its entry's folder (`cmeta-task-running.json` says who runs it). At the end the result
  and ctx files are written first (atomically), then the entry's `params` are REPLACED by the request's full
  cache meta params (the identity keys and the constant match params, what the find of the next request
  matches) plus the task's `_update_params` (before: deep-merged over the old ones, so a stale version of a
  failed attempt survived - the torchvision incident of 2026-10-08), then the `tmp` tag goes (before: the tag
  went before the result existed) or `failed` is set. A task sees what it resumes in
  `ctx['tasks']['run_control']['cache_resumed']`. Legacy entries without the record resume by the subset
  rule of before. `--update`, `--clean`, `--new`, `--path`, `cache_name`, the hooks and the files are
  unchanged. Tests: `tests/cmeta_aops_basic_tests/test_task_cache_states.py` (a synthetic task that
  downloads once, fails on demand and counts its attempts: the retry, the other configuration, the legacy
  entry, the broken entries, a kill and the resume, identical requests at once, `--new`/`--update`,
  `show`/`clean` by state, a running entry neither cleaned nor deleted, a full reindex during a build, and
  the invariants - index == disk, one entry per configuration, no lock or temporary file left, usable
  entries untouched). Needs cMeta 0.34.2 (`min_cmeta_version` of the task category).
- **Source builds size `MAX_JOBS` to the RAM that is free, with 3 GiB per C++ job.**
  `category/program/api/common_build.py` (build-pytorch, build-pytorchvision, build-vllm) counted 2 GiB per
  C++ job of the machine's whole RAM: 15 jobs on a 30 GiB laptop, where PyTorch 2.14's vectorized ATen
  kernels pass that, and the kernel's out-of-memory killer ended a compiler and the user's desktop session
  with it. Now 3 GiB per C++ job (4 GiB per CUDA/ROCm job as before), 2 GiB kept for the system, and the
  budget is the RAM available now (`MemAvailable` on Linux, the free physical memory on Windows, the
  machine's RAM on macOS): a build next to a browser, a VM or another build gets fewer jobs. `--max_jobs`
  overrides as before. Tests: `tests/cmeta_aops_basic_tests/test_build_and_target_helpers.py`.
- **`task/download-file`: a file gets its name only when it is complete, and an interrupted download is
  continued.** A transfer cut by the network is an error now (cMeta 0.34.2 checks the size the server
  announced; before, the short file was renamed and unpacked, and since a failed attempt is resumed in its
  entry the same request would have failed on it every time). The bytes that arrived stay in
  `<name>.download` and the next attempt asks only for the rest (`download(resume=True)` of the engine: a
  range request that the server answers only for the same file; `--resume-` starts over every time; an
  older engine starts over as before). The partial file and its record live in the working directory, not in
  `directory`: the tools ask for a clean `directory` on every attempt, which used to throw the partial
  download away with it. A checksum (`md5sum`) is compared BEFORE the file gets its name, and a file found
  under its name is checked again - before, the check ran only right after a download, so the attempt after a
  failed check (and the second mirror after a bad first one) took the bad file. Mirrors never complete each
  other's files. When an archive left by an earlier attempt cannot be unpacked, the error names the file to
  delete. Tests: `tests/cmeta_aops_basic_tests/test_download_file_resume.py`.
- **One venv is one python: a folder is recorded under the name the request gave it.** `task/venv` reported
  the venv under `os.getcwd()`, which on Linux and macOS is the physical path, while every later request
  looked for it under the path it named: with a link in the path (a home moved to another disk behind a
  link, `/tmp` on every Mac) the run that made a venv and the runs that used it recorded two pythons, each
  with its own entry for every pip package. The venv (and the conda environment of `--conda`) is now
  reported under the name of the folder the task was asked to work in (`folder_as_named` of the task API);
  no link is resolved - a link is what survives when the disk behind it changes. Without a link in the path
  nothing changes, and Windows already kept the name. The same folder named by another path is another
  name, with its own entry. Tests: `tests/cmeta_aops_basic_tests/test_folder_as_named.py`.
- **`tool/pip`: the CUDA or ROCm line of a torch that is installed is kept by requests that name none.**
  When a request names no line (`with.ver`, an index, the target's), torch and the packages built against it
  (torchvision, torchaudio, flash-attn) took the newest line of the machine whatever was installed: a quiet
  run replaced torch 2.14.1+cu130 by 2.14.1+cu132, and a cu130 torch got a cu132 torchvision. Now the torch
  already in the Python of the request decides: its packages come from its index, and a request for torch
  itself keeps it when it is what the request asks for (the same version, or none). A request for another
  torch version takes the line of the machine as before, and a line that is named is taken whatever is
  installed. A CPU wheel, a source build and AMD's builds have no say. Tests:
  `tests/cmeta_aops_basic_tests/test_pip_torch_wheel_line.py`.
- **A question without a terminal is an error that names the flag, not a traceback.** A setup without `-q`
  in a detached job ended in `EOFError` at "would you like to install ... (Y/n)?". Every prompt of the task
  engine, of `task/setup` and of the tasks that select or confirm goes through `ask` of the task API: no
  terminal is an error of the run (`-q` or `--install`, `--build`, `--update`, `--skip_size_check`, `-f`:
  whatever answers the question in advance), never a made-up yes - an install may need sudo; the attempt
  ends `failed` and the same request with the flag resumes it. A pause ("Press Enter to continue") is
  skipped. A quiet run no longer stops at the two questions about an outdated cache entry
  (`--check_versions`): it takes their defaults. A terminal and a piped answer are as before. Tests:
  `tests/cmeta_aops_basic_tests/test_no_terminal_prompts.py`.
- **`program/build-pytorchvision` says before the clone that the torch is for another CUDA.** torch does not
  compile CUDA operators with a toolkit of another major version than the one it was built for; with a torch
  for CUDA 12 in the Python of the run and a CUDA 13 toolkit the build ended inside pip's output with
  "return code 1", after the clone. The program checks it when it pairs the checkout with the torch and
  names the ways out (a Python whose torch fits, `--compute=cpu`). Tests:
  `tests/cmeta_aops_basic_tests/test_build_pytorchvision.py`.
- **`run-ai`: the guard of the used artifacts tells "in the meantime" from the records, not from a clock.**
  Whether an `--apply_pending` record was written during a run was decided by the record's file time against
  the clock of the machine at the run's start, and whether the artifact ran a session of its own by the
  recorded times of its runs against that clock. The files of a project are not always stamped by that clock:
  on a Windows drive inside WSL2, a network share or a folder mounted into a container the times come from
  another machine, recorded times can come from another time zone, and some file systems keep times to the
  whole second. A change the user had just applied could then be taken for a direct change of the session (put
  back and staged again), and a record from before the run could approve the same change made again by the
  session. The snapshot taken before the harness starts now also keeps the artifact's `applied` records (names
  and content) and the runs of its conversation records, read before the files; after the run, a record that
  is new or reads differently was written since, a run that is new was started since, and one that had no end
  and has one now ended since. One time rule is left on purpose: a run without an end counts as running for
  48 hours from its start. With it: the record of a decision takes its name by creating the file (two projects
  started within the same second carry the same stamp and could write one record over the other), a record
  caught while it is being written is read again, and the lock of a starting run (`<stamp>.lock`) is old when
  it is ten minutes older than the lock the new run has just made - by the folder's own file times. Tests:
  `tests/cmeta_aops_basic_tests/test_run_ai_pending.py`, `test_run_ai_engine.py`.
- **`run-ai --conversations` lists every run with its harness, model and effort; `--cs` is its short name.**
  Under each conversation the listing now has one line per run: the stamp, the harness (also when it was the
  default one), the model and the effort the run was given with `--model=<model>,<effort>` or `--effort`
  (`default` when none was given: the harness used its own), the mode and when it started and ended. The
  listing still starts no harness and writes nothing; `-j` gives the same records as before. Tests:
  `tests/cmeta_aops_basic_tests/test_run_ai_engine.py`, `test_run_ai_conversations.py`.

## 0.44.1
- **`tool/pytorchvision`: torchvision as a tool, the mirror of `tool/pytorch`.** Detected when the Python of the
  run has torchvision (built earlier, or PyTorch's wheel), built from source by `program/build-pytorchvision`
  otherwise - against the torch of that Python, at the vision release that pairs with it (`--version=0.29.1`
  names one; `--with.torch=pip` puts PyTorch's wheel torch there first); cached per compute, torch source and
  version. `cx tool setup pytorch ...` then `cx tool setup pytorchvision ...` with the same
  `--use.python.venv_path` give the built pair; verified on a ThinkPad with CUDA 13.3 (detection of the pair
  built before, a build in a fresh venv with the wheel torch, the second call cached, the test program on it).
  **Fixed on the way: `tool/pytorch` never found its own torch.** The generic detection looks for a file of
  each name under the search paths, and the tool named only the package (`torch`), so every setup went to a
  build, even with the torch there. Both tools now name the package's `__init__.py` under the Python's
  site-packages (Linux, macOS, Windows layouts) and set up the Python first, so `--use.python.venv_path`
  selects the venv they look in. And after a build the setup task hands the detection the entry's own build
  folder, where a package installed into the Python never is, so every build of `tool/pytorch` ended with
  "failed to find tool" after hours of compiling: both tools now point the detection that follows a build at
  the Python's home. `tool/pytorch`'s default version is the release its build program checks out (2.14.1; it
  was 2.7.1).
- **`program/build-pytorchvision` pairs itself with the torch of the Python.** torchvision's compiled operators
  must be built against the exact torch they run with. The program now probes the torch in the Python of the
  run, checks out the vision release that pairs with it by PyTorch's numbering (torch 2.14.1 -> `v0.29.1`; a
  development torch takes `main`; `--checkout` overrides), versions the package as that tag (`BUILD_VERSION`) and
  makes it require that torch (`PYTORCH_VERSION`), builds the GPU operators for the target (`FORCE_CUDA`, this
  machine's CUDA architectures) and stops with the two ways to get a torch when the Python has none. `--torch=pip`
  installs PyTorch's wheel for the target first. One venv shared through `--use.python.venv_path=<folder>` ties
  the torch build, this build and the programs that use the pair: the pip steps of `test-pytorch-with-vision`
  then find both satisfied. Before, the program built `main` in the default Python against whatever torch was
  there, and nothing paired or consumed it. Verified on a ThinkPad with CUDA 13.3, all three mixed combinations:
  torch built from source (2.14.1) with torchvision from PyTorch's wheels (0.29.1+cu132: the versions pair and the
  CUDA major versions agree), the built torch with torchvision built against it (v0.29.1, chosen by the program),
  and PyTorch's wheel torch (2.14.1+cu132) with torchvision built against it - each runs its operators on the GPU
  through `test-pytorch-with-vision`. The README has the recipes of the four combinations. Tests:
  `tests/cmeta_aops_basic_tests/test_build_pytorchvision.py`.

## 0.44.0
- **cMeta inside AMD's containers: the ROCm that lives in a Python is detected.** `tool/rocm` also finds AMD's
  Python distribution of ROCm through its CLI `rocm-sdk` (the `rocm` pip package: what the `rocm/vllm` and
  `rocm/pytorch` images hold, or a venv made by hand; there is no rocm-smi there): the folders from
  `rocm-sdk path`, the version from the amd-smi next to hipcc, the GPUs from amd-smi's JSON turned into
  rocm-smi's, and one candidate per installation (an install of this tool has both, its rocm-smi answers).
  With it, cMeta installed in `rocm/vllm:rocm10.1.0_ubuntu24.04_py3.14-pytorch_2.13.0_vllm-0.29.0` (uv is in
  the image: `uv tool install cmeta`, `cx repo pull ctuninglabs@cmeta-aops`) ran `test-vllm --compute=rocm
  --use.python.tool_path=/opt/python/bin/python3 --use.python.with.venv- --python_version='>=3.14'
  --vllm_version=<the image's>` on the image's Python 3.14 and its preinstalled vLLM 0.29.1 on an MI300X: the
  route for vLLM on a ROCm 10 machine, whose wheels are built for ROCm 7.2 (below). Tests:
  `tests/cmeta_aops_basic_tests/test_tool_rocm.py`.
- **`program/test-sglang`: SGLang's offline engine, the way `test-vllm` does vLLM.** One generation with
  `sglang.Engine` after a short warm-up (the first call compiles the attention kernels), recorded with the
  versions, the device, the load, warm-up and generation times and the tokens per second; `--model`, `--n`,
  `--gpu_mem` (`mem_fraction_static`), `--max_len`, `--tp`, `--attention_backend`, `--sglang_version`,
  `--cuda_graph=0` (graphs stay on by default: SGLang's eager decoding is no usable default on ROCm). CUDA takes
  `sglang[all]` from PyPI in the program's venv; SGLang publishes no ROCm wheels, so on ROCm the program runs
  inside SGLang's official image with cMeta installed there and the image's venv as its python
  (`--use.python.tool_path=/opt/venv/bin/python --sglang_version=<the image's>`; README.md has the steps) -
  verified on an MI300X in `lmsysorg/sglang:v0.5.21-rocm10-mi30x`.
- **torchvision paired with torch on AMD's ROCm index, as on PyTorch's.** `tool/pip-torchvision` reads the
  torch that is installed (`pip show torch`, not the version a previous step recorded), computes the pair by
  PyTorch's numbering (2.x.y -> 0.(x+15).y) and, for a torch from AMD's index (`2.14.0+rocm10.1.0`), reads that
  index: the pair when it is there, its pre-release while torchvision's release is pending (`0.29.0a0+rocm10.1.0`
  next to torch 2.14.0 in October 2026: taken, its operators load), else a clear error naming the
  `--use.pip-torch.version` that has a pair; torchvision then comes from the same index and channel as torch
  whatever the auto route would pick. Verified on an MI300X: AMD's index (gfx942 forced onto it) 2.14.0 /
  0.29.0a0, PyTorch's ROCm index 2.13.0+rocm7.2 / 0.28.0+rocm7.2 - the pairing CUDA has had. Tests:
  `tests/cmeta_aops_basic_tests/test_pip_torchvision.py`.
- **`program/test-onnxruntime` records why a provider failed.** ONNX Runtime prints the cause (`EP Error ...
  Failed to load library ... libmigraphx_c.so.3: cannot open shared object file`) and retries on the CPU, which
  the program's disabled fallback refuses; the recorded error was that refusal. The program now captures the
  printed cause and adds what a missing library means. Found on the way: ONNX Runtime's ROCm EP is gone
  (removed in 1.23; `onnxruntime-rocm` on PyPI stops at 1.22.2) and the MIGraphX EP is the AMD provider -
  `onnxruntime-migraphx` 1.27.1 installs from PyPI through `tool/pip-onnxruntime` and needs AMD's MIGraphX
  library, which neither the ROCm 10.1 core apt repository nor AMD's pip distribution carried on 2026-10-08
  (the `migraphx` package of the ROCm 7.x apt repositories and the `rocm/onnxruntime` images have it): on an
  MI300X with ROCm 10.1 the provider could not load, and the program now says exactly that.
- **`task/setup-amd-gpu`: a Linux machine made ready for its AMD GPU and NPU.** A fresh account cannot open the
  nodes the kernel drivers create (`/dev/dri/renderD*`, `/dev/kfd` for ROCm, `/dev/accel/accel*` for a Ryzen AI
  NPU: all `root:render`; a desktop login gets them through its seat, a login over ssh does not), and the NPU
  runtime locks more memory than a login allows. The task adds the user to the groups that own the nodes (and to
  `video` with a GPU), gives the nodes at once with an ACL so that the calling run goes on, and for an NPU writes a
  memory-lock limit file and lifts the limit of the running process. Only what is missing runs; `--check` reports,
  `--dry_run` prints the commands, `--npu-` leaves the NPU alone; `sudo -n` unless the run is interactive, and a
  clear list of commands when sudo needs a password. The `rocm` target runs it first on Linux, so
  `cx program run <program> --compute=rocm` on a fresh machine sets the access up by itself. `tool/rocm` now installs
  its detection tool (`rocm-smi`) from the distribution's archive where it has one (Ubuntu 26.04 and later).
  Tests: `tests/cmeta_aops_basic_tests/test_setup_amd_gpu.py`.
- **ROCm as a first-class target, the way CUDA is.** `tool/rocm` now knows the ROCm version itself (amd-smi,
  the rocm-sdk CLI, `/opt/rocm/.info`), the GPU families from the kernel (`gfx942`, `gfx1152`: `/sys/class/kfd`)
  and the folders of the installation, and installs ROCm without root from AMD's Python distribution (TheRock):
  `cx tool setup rocm --install [--version=10.1.0] [--with.channel=stable|nightly|rc|dev] [--with.gfx=gfx942]`
  puts `rocm[libraries,devel,device-<gfx>]` - libraries, hipcc, headers, the device code of this machine's GPU -
  into a venv of the cache entry (the nightly and dev channels are the way to the development versions). The
  distribution's own packages (Ubuntu 26.04: ROCm 7.1) stay the fallback. `tool/hipcc` is the compiler of the
  `rocm` target (tag `lang-hip`, found next to rocm-smi, in `/opt/rocm*/bin`, `/opt/rocm*/core-*/bin`), and
  `target--rocm` sets it up as the target's SDK. `program/test-nmm-hipcc-rocm` is the CUDA test program carried
  over to HIP with hipify-perl, the first program of the target. `--use.target--rocm.gfx_override=<v>` exports
  `HSA_OVERRIDE_GFX_VERSION` on request (never by itself). PyTorch for ROCm (`tool/pip`): two sources of wheels -
  PyTorch's own index per ROCm line, and AMD's index with torch built against each ROCm 10 release for each GPU
  family (`torch[device-gfx1152]`, the way for a GPU that PyTorch's wheels lack kernels for);
  `--with.rocm_source=auto|pytorch|amd` (auto: AMD's index only for a GPU family PyTorch's wheels do not carry,
  Krackan Point's gfx1152 for one; an MI300X stays on PyTorch's index), `--with.rocm_channel=<channel>`;
  torchvision then comes from the same index, paired (above). `program/llama-cpp` and `program/lib-xopenme` accept the `rocm`
  target (the llama.cpp tool already knew the ROCm release builds).
- **The AMD Ryzen AI NPU as a target: `target--npu-amd`, `tool/flm`, `program/test-flm`.** The target finds the
  NPU without an SDK (Linux: the accel device of the kernel's amdxdna driver with its firmware and board name;
  Windows: AMD's ComputeAccelerator device), names its generation from the PCI ID and revision (1502 = XDNA1
  Phoenix / Hawk Point; 17F0 rev 10/11/20 = XDNA2 Strix Point / Strix Halo / Krackan Point) and runs
  `setup-amd-gpu` first on Linux (the device node's group, the memory-lock limit). `tool/flm` is FastFlowLM
  (MIT), the LLM runtime for the XDNA2 NPU: the portable release from GitHub (it bundles AMD's XRT runtime,
  no root), checked against its sha256; `flm validate --json` becomes the tool's features. `test-flm` runs one
  generation on the NPU through FastFlowLM's private server and records its timings, the way `test-ollama`
  does. Tests: `tests/cmeta_aops_basic_tests/test_target_npu_amd.py`.
- **Ollama on ROCm computes on the GPU now.** `tool/ollama` unpacks Ollama's ROCm runtime archive
  (`ollama-linux-<arch>-rocm.tar.zst`, about 1 GB) over the plain one when the target is rocm or
  `--with.variant=rocm` is asked: without it a `test-ollama --compute=rocm` ran on the CPU (`size_vram_mib: 0`).
- **Prebuilt LibTorch for ROCm.** `tool/torch-cpp-prebuilt` knows PyTorch's ROCm archive of LibTorch 2.7.1
  (`rocm6.3`, with the ROCm runtime inside) and picks the newest ROCm build for the `rocm` target, so
  `test-nmm-torch-cpp --compute=rocm --setup_torch_cpp.build=prebuilt` needs no source build. It downloads,
  configures and builds; at run time the archive's ROCm 6.3 libraries and a system ROCm of another line meet
  (seen with ROCm 10.1: `libamdhip64.so.7: undefined symbol hsa_ext_sampler_create_v2`), so it serves a machine
  whose ROCm is of the archive's line.
- **`tool/docker` and `tool/podman` install on Linux** (the distribution's packages: `docker.io` / `docker`,
  `podman`), Podman on macOS (Homebrew) and Windows (winget) too; before, both only detected.
- **`tool/aocc` and `tool/aocc-cpp`: AMD's optimizing C/C++ compiler as a cMeta compiler.** AOCC (AMD's clang for
  the Zen CPUs, closed source, behind AMD's EULA) is detected in `/opt/AMD/aocc-compiler-*` or installed without
  root from AMD's archive once the user accepts the EULA (`cx tool setup aocc --install --with.accept_eula=yes`;
  the archive's sha256 is checked); `cx program run test-nmm-c-cpu cpu --use.compiler-c.name=aocc
  --use.aocc.with.accept_eula=yes` compiles with it.
- **`task/expand-tmp-to-full-disk`: /tmp on the disk, not in RAM.** Ubuntu 26.04 (like Fedora and Arch) mounts
  `/tmp` as a tmpfs of half the RAM with a per-user quota; a 6 GB wheel that pip unpacks there fails with "Disk
  quota exceeded". The task masks systemd's `tmp.mount` (or comments the fstab line) and unmounts the tmpfs now,
  lazily when a process holds a file there, so `/tmp` is the root filesystem's folder from then on; `--check`,
  `--dry_run`; reports and does nothing on macOS, stops on Windows.
- **Fixed: `test-vllm --compute=rocm` took Python 3.14.** vLLM's ROCm wheels are built for Python 3.12 only; the
  generic range gave 3.14 and pip fell back to a CUDA torch from PyPI ("Device string must not be empty"). The
  program sets up Python 3.12 for the rocm target (`--python_version` still overrides).
- **Fixed: no program could start with `--compute=rocm`.** No C or C++ compiler tool listed the `rocm` target, so
  the compiler step of every such program stopped with "couldn't find tool artifact(s) with tags ['lang-c'] and
  constraints {... 'supports_compute': ['rocm']}". `tool/gcc`, `tool/gcc-cpp`, `tool/clang` and `tool/clang-cpp`
  now list it.
- **`task/select-src-by-tool-version`: one program, sources for several versions of a tool.** A step for a
  program's pipeline that picks the source folder by the version of a tool set up earlier in the run
  (`rules: [{version: '>=1.0.0', src_dir: src-v2}]`, the first match wins, comparators joined by commas), so a
  program follows a language that breaks its old sources and still serves the old tool. First user:
  `program/test-nmm-mojo-cpu`, whose `src/` was written before Mojo 1.0 and no longer compiled with the Mojo that
  pip installs today (`fn` removed, `var` required for new names, no `len()` of a `String`); `src-v2/` is the same
  program in the 1.x syntax, taken for Mojo 1.0.0 and later. Tests:
  `tests/cmeta_aops_basic_tests/test_select_src_by_tool_version.py`.

## 0.43.4
- **Hermes Agent as a harness: `tool/hermes`, `task/run-hermes`, `cxt run-ai --harness=hermes`.** Nous Research's
  open-source agent (MIT) joins Claude Code, Codex, OpenCode, OpenClaw, Antigravity CLI and Gemini CLI. The tool
  installs it with its official installer (downloaded first, non-interactive, without the browser tools and the
  computer-use driver; the code, its own uv, Python and Node, the configuration, keys, skills, memory and the session
  store stay under `HERMES_HOME`: `~/.hermes`, `%LOCALAPPDATA%\hermes` on Windows; the `hermes` command is a shim in
  `~/.local/bin` or `%LOCALAPPDATA%\hermesin`), pins a release (`--version=2026.9.24`, the git tag) and lists them.
  `run-hermes` has the flags of its sister tasks: headless `hermes chat -Q -q <prompt>` (one shot; the prompt on stdin
  with `--query-file -` when it is long or the command is the Windows .cmd shim), `--yes` = `--yolo`, `--stats` =
  `--format stream-json` turned back into text with the token counters and the session id, an interactive session
  seeded with the prompt, `--model <provider>/<model>` and `--reasoning none ... ultra` after `--`, a hint with the ways
  to connect a provider when none is (`cx tool run hermes -- model`, `auth add`, a key, a local server as the `custom`
  provider - which must serve a 64K context window). `run-ai` knows it: the memory index and the skills go in front of
  the prompt (Hermes reads `AGENTS.md` from the project by itself), a session resumes with `--resume <id>`, the id is
  read from the stream or the quiet run's `session_id:` line or `hermes sessions list`, and the transcript is exported
  with `hermes sessions export --format jsonl`. Tests: `tests/cmeta_aops_basic_tests/test_run_hermes.py` (the
  stream, the quiet tail, the sessions list and the export, from what hermes v0.21.5 printed with a local model).
- **`via: cmeta <version>` in the generator record of an agent session.** Every `run-<agent>` task now adds it to the
  `CMETA_GENERATOR` record it sets (`{"method": "agent", "agent": "Claude Code 2.1.292", "via": "cmeta 0.33.1", ...}`),
  so an artifact says whether the agent ran through cMeta (`run-ai`, `run-claude`, ...) or by hand. One constant in the
  task category API (`GENERATOR_VIA_KEY`) holds the word.
- **`tool/node-js` installs Node.js.** Before it only detected a Node and pointed at nodejs.org. Now, when none is
  found, the official release archive of the pinned version (the current LTS by default, 24.21.0 on 2026-10-07;
  `--version=<x>` pins another, `--versions` lists them) is downloaded from nodejs.org for this OS and CPU, its SHA-256
  checked against the SHASUMS256.txt of the release, and the whole tree - node, npm, npx, `lib/node_modules/npm` -
  unpacked into the cache entry, nothing on the PATH and nothing in the system; winget (`OpenJS.NodeJS.LTS`), Homebrew
  and the distribution's `nodejs npm` are the fallbacks. A tool that needs npm declares `node-js` with
  `add_tool_path_to_env`, as `openclaw` does. Tested on Windows, macOS (arm64) and Ubuntu (x64).
- **`tool/nix`: Nix detected and installed.** Found in `/nix/var/nix/profiles/default/bin` or `~/.nix-profile/bin`;
  installed with the Determinate Nix installer (downloaded first, `install --no-confirm`; it elevates with sudo, so a
  host with passwordless sudo installs unattended; multi-user daemon, flakes on); Windows only inside WSL2. Nix as a
  rung of the install ladder (`nix profile install`) is a later step.

## 0.43.3.1
- **`upgrade-os`: the OS packages and firmware, with the OS's own commands.** `cx task run upgrade-os` picks the
  commands from what the host task detected - apt-get/apt, dnf, yum, microdnf, tdnf, zypper, pacman, apk and xbps on
  Linux (index refresh, upgrade, `--full` for apt's dist-upgrade, `--autoremove`), `softwareupdate -ia` and Homebrew
  on macOS, `winget upgrade --all` on Windows (Windows Update only with `--windows_update`, through PSWindowsUpdate) -
  runs the system steps with `sudo -n` (plain `sudo`, which may ask once, in a terminal), adds the firmware with
  `--firmware` (fwupd on Linux; macOS and Windows carry firmware in their system updates), lists instead of upgrading
  with `--check`, and says whether the OS asks for a reboot (`/var/run/reboot-required`, `needs-restarting -r`,
  `zypper needs-rebooting`, the Windows Update registry key); `--reboot` then reboots, `--dry_run` prints the plan.
  Nothing is cached: every run is a real run. Tests: `tests/cmeta_aops_basic_tests/test_upgrade_os.py`.

## 0.43.3
- **An edited program is rebuilt, not run as it was.** The build stamp (`.cmeta-build-stamp.json`) now records the
  SHA-256 of the program's sources - the declared source files and the code and build files under its `src/`
  folder (headers, CMake lists, Cargo/Go manifests; data and binaries left out) - and `compile-and-run-program`
  recompiles when one differs, with `INFO: the program's sources changed since this build (<files>)`. Before, a
  reused build was checked for its targets, host, compiler, compile parameters and Android device, but not for
  its sources: an edited program silently ran the old binary until `--recompile` (seen 2026-10-07 with a benchmark
  whose binary was four days older than its source). A stamp written before this version has no digests and
  compares nothing until the next compile.
- **`tool/conda` installs Miniforge when no conda is found.** The pinned Miniforge release for this OS and CPU
  (Linux x86_64/aarch64, macOS x86_64/arm64, Windows x86_64) is downloaded, its SHA-256 checked against the
  per-asset file upstream publishes, and its installer run silently into the cache entry: user-level, no
  administrator rights, nothing registered, nothing on the PATH. The version is conda's own (`--version=26.7.2`
  = Miniforge 26.7.2-0); `--versions` lists the releases. The usual folders of Miniforge, Miniconda and Anaconda
  are searched first. On Windows the installer refuses a destination holding `!`, `%`, `^`, `&`, `;`, `=` or `,`
  (a cMeta home such as `D:\!My_Repos`): the installation then goes to `%LOCALAPPDATA%\cmeta\tools\conda`.
- **A conda environment as the Python of a request: `--use.python.with.conda`.** The `venv` task has `--conda`: a
  conda environment in `.conda-env` of the python entry (or of the request's venv path) instead of a uv venv, made
  by the conda cMeta set up (`tool/conda`) with `conda create -y -p ... python[=<version>] pip`
  (`with.conda_packages` and `with.channel` go into the command); the environment carries `.cmeta-conda-env.json`
  (who made it). Such an entry is private to conda requests, never shared with a venv request, and a conda request
  takes no detected python; a named interpreter at the same time is refused (the conda is chosen with
  `--use.conda.tool_path`). The new `tool/conda-package` is the conda analogue of `tool/pip`: `cx tool setup
  conda-package --with.package=numpy` installs into that environment with `conda install -p`, cached per python
  entry. `detect-python-env` now classifies with the record's rule (venv, conda base, conda environment, system -
  a conda environment is virtual, with its folders and `CONDA_PREFIX` as its environment instead of an activation
  script; an environment made with `conda create -p` anywhere is an environment, not a base). The provenance record
  says `the conda environment .conda-env made by conda 26.7.2`, lists what conda installed under
  `runtime.python.conda_packages`, and the `python` check passes only when a conda request ran in a conda
  environment. Checked with Miniconda on Windows and Miniforge on Ubuntu.
- **OpenClaw is driven through its tool.** cMeta installs OpenClaw when it is missing, so the docs, hints and
  README now say `cx tool run openclaw -- models status` / `-- models set claude-cli/<model>` instead of a bare
  `openclaw`, which may be another copy or none.
- **A requested conda base gets its venv on every OS, and a program's venv path keeps a requested interpreter.**
  Three corner cases of `--use.python.tool_path=<a conda or system python>`, found while assessing conda
  environments: (1) on Linux and macOS a conda base counts as "virtual" (its root has `condabin/`), so the
  requested base was accepted as the venv itself and no venv was made - pip would have installed into the
  user's conda base - while Windows made the venv; now the interpreter a venv is to be made on is never taken
  as the venv, and a venv's python (a symlink to its base on Linux and macOS) is never mistaken for the base.
  (2) `detect-python-env` looked one folder too high for a conda base on Windows, where `python.exe` sits at
  the root: it is virtual there too now (an activated conda base is extended like an activated venv, as before
  on Linux). (3) A request with a venv path of its own (a program's venv in its build folder) dropped the
  interpreter and made the venv on a uv-managed python; now `python_base` is kept, the venv at that path is
  made on the interpreter, and a venv found there that was made on another python (the `home` of its
  `pyvenv.cfg`) is left aside and remade. Checked with Miniconda on Windows and Miniforge on Ubuntu.
- **Provenance: a wheel's libraries belong to the pip tool that installed them.** A Python program's venv lives in
  the program's build folder, so the libraries a wheel brings along (ONNX Runtime's CUDA provider, the `nvidia-*`
  runtime wheels, numpy's OpenBLAS) were listed in `provenance.json` as unattributed (`tool: null`). The record now
  reads the venv's own metadata - every distribution's `RECORD` for its files, its `METADATA` for the distributions
  it requires - and attributes such a library to the `pip-<package>` tool of the run whose package is that
  distribution or requires it, directly or through other distributions (`nvidia-cudnn-cu13` <- `onnxruntime-gpu[cuda]`
  -> `pip-onnxruntime`). The nearest tool wins, a tool claims only files of the venv it installed into, and a file of
  a distribution that no tool of the run pulled stays unattributed. The library's distribution is recorded as `dist`
  and shown in `cx program provenance` when it is not the tool's own package. Seen with `--provenance=loaded` on
  Linux and macOS, where the loader log lists what a Python process really loaded. The NVIDIA driver's own libraries
  (`libcuda`, `libnvidia-*`, `nvcuda.dll`) are attributed to the `cuda` entry of the run (the driver and GPU the
  target recorded), marked `(driver)`.
- **Provenance: the frameworks of a Python run, and a requested CUDA version that a wheel ignores.** The record's
  `runtime.frameworks` lists the distributions behind the loaded wheel libraries and the package of every pip tool
  of the run, with their versions (`nvidia-cuda-runtime 13.4.92` is the CUDA runtime a wheel brought, a torch version
  ending in `+cu130` says which CUDA it was built for), read from the venv's metadata, no extra process. A
  `--use.nvcc.version` (or `cuda`, `lib-cudnn`) on a run whose `libcudart` (`libcudnn`) came with a wheel is now an
  error-level `wheel` check naming the wheel and the tool: the request cannot apply to a prebuilt binary, the package
  must be pinned instead.
- **Provenance: the toolchain a Go or Rust binary says it was built with.** `build.toolchain` reads the binary itself
  (a Go binary's buildinfo; a Rust binary's `rustc version` string, or the toolchain commit in its `/rustc/<commit>/`
  source paths, compared with the resolved `rustc -vV`) and the `toolchain` check compares it with the compiler cMeta
  resolved: a Go that `GOTOOLCHAIN` fetched or a rustup default toolchain other than the one set up is a warning, an
  error when that compiler's version was requested with `--use`.
- **Provenance: which Python ran, and whether a requested interpreter was used.** `runtime.python.environment` says
  what kind of Python a run took - a venv (and what made it, uv or not, and the base it was made on), a conda base
  or a conda environment (by name), a uv-managed interpreter, or the system's - read from `pyvenv.cfg` and
  `conda-meta/`; the checks carry it in one line. A `--use.python.tool_path=<interpreter>` request is now checked
  (`python`): the run used that interpreter, or a venv made on it, else an error names what ran instead (found on
  2026-10-06: a plain program run with a Miniconda interpreter requested got a uv venv on a uv-managed Python).
- **A reused build completes its tools' features from the current cache entries.** A reused build replays its
  compile-time context, with every tool's features of that day; a tool entry re-detected since
  (`cx tool setup <tool> --update`) may carry keys the snapshot lacks. `compile-and-run-program` now completes
  them from the entry's current cached result (`build_identity.complete_restored_tools`): keys the snapshot has
  keep their values, the record of what the build used (found with the quantized model added to
  `lib-litert-android` after an Android build).
- **`tool/lib-litert-android`: the quantized MobileNet v2 as a second model.** Next to the release's float32 test
  model (`features.model`), the setup fetches TensorFlow's hosted quantized MobileNet v2 (uint8 in and out) and keeps
  its `.tflite` as `features.model_int8` for the integer paths of NPUs; both digests are recorded. An entry made
  before gets it with `cx tool setup lib-litert-android --update`.
- **A requested interpreter that is no venv gets its venv made on it.** `--use.python.tool_path=<a conda env's
  python, a system python>` (or `--here`) while a venv is wanted used to be dropped by the venv rule, and the venv was
  then made on a uv-managed Python: the interpreter the user named never ran. `tool/python` now turns such a request
  into `python_base`, the `venv` task makes the venv on it (`uv venv --python <interpreter>`, its new `--python`
  parameter), the entry is matched on `python_base` on the next request and is never handed to a plain request, and a
  version given at the same time is refused (the interpreter decides the version). `--use.python.with.venv-` runs the
  interpreter itself, as before. Checked with Miniconda on Windows: the record says `venv made by uv on a conda base`
  and the `python` check passes.
- **`run-openclaw`: the sub-agents OpenClaw calls come from cMeta's tools.** OpenClaw may run claude, codex, opencode,
  gemini or agy; they are now set up as cMeta tools before openclaw starts (detected only, never installed from here)
  and their folders go first on the PATH of the openclaw process, with openclaw's own, so a sub-agent is the pinned,
  recorded copy and not whatever the shell's PATH holds. `--agents=claude,codex` narrows the list, `--agents=` leaves
  the PATH alone; agents not on the machine are reported and skipped; `--dry_run` prints what was found. Checked
  live on 2026-10-07: a headless turn through OpenClaw's `claude-cli` backend (the Claude Code login) saw cMeta's
  copy of `claude` first on its PATH, from a shell whose own PATH had none; `claude-cli/claude-opus-5-5` answers
  although OpenClaw 2026.6.10's catalog stops at Opus 4.8 (`tool/openclaw/_desc_models.yaml`).
- **New tools `hyperfine` and `sccache`, from their pinned releases.** hyperfine 1.21.0 (the command-line benchmark:
  warmup, outliers, JSON/CSV/Markdown exports; upstream publishes no checksums, HTTPS only) and sccache 0.18.0
  (Mozilla's shared compilation cache for gcc/clang/MSVC, Rust and nvcc; SHA-256 checked against the per-asset
  file) through `common_release`, x86_64 and aarch64 on Windows, Linux and macOS; an installation on the PATH or in
  cargo's bin is detected first. Checked on Windows x86_64, Ubuntu x86_64 and macOS arm64.

## 0.43.2
- **Long prompts for every agent task: a file instead of a command line argument.** An interactive session
  preloads its first prompt as a command line argument, and `opencode run` / `openclaw agent` have no stdin mode at
  all - but Windows caps a whole command line at 32767 characters (`[WinError 206] The filename or extension is too
  long`: `cxt run-ai --harness=codex`, whose context alone is ~57K characters, could not start an interactive codex).
  `run-claude`, `run-codex`, `run-opencode`, `run-openclaw`, `run-agy` and `run-gemini` now write a prompt longer
  than 30000 characters to a file and pass a one-line request to read it first (the shared `prompt_via_file()` of
  the task category API, which also replaces run-gemini's own launcher-script fallback); the agent reads it, follows
  it and stays interactive. The file is `--long_prompt_file=<file>` - run-ai names `!AI/log/<stamp>.<harness>.prompt.md`
  and keeps it as the record of the run - else `<prompt_file>-prompt.md`, else a temporary file removed after the
  run. Headless runs of claude, codex, gemini and agy still send the prompt on stdin.

## 0.43.1
- **`run-ai --write=ask|project|all|none`, `-w`: what a run may write, in one switch.** It sets the harness's own
  approvals and the guard of the used artifacts together: `ask` (the default) as before; `project` lifts the
  harness's questions (what `--yes` does); `all` (`-w`) also lets a session change the memory and skills of the used
  artifacts directly - the changes are listed, recorded in the artifact and the versions before the run saved in
  the project's `!AI/log/<stamp>.before/` (the guard's new mode `keep`); `none` runs the harness in its plan or
  read-only mode (Claude Code, Codex, OpenCode, Antigravity, Gemini CLI). The key `write` of the config
  `task-run-ai` is the default of a machine; a flag wins over it.
- **`run-ai`, `import-ai`: long project paths.** Claude Code cuts a project slug longer than 200 characters and
  appends a hash of the path; the conversations, the transcript export, the seed and `import-ai --claude_folder`
  now find such a folder (by its prefix, checked against the working directory its sessions recorded) instead of
  reporting nothing exported.
- **`run-ai`: runs started within the same second.** A run that writes records reserves its stamp with an
  exclusive `!AI/log/<stamp>.lock` (released once the run record holds it), so two terminals or a script starting
  runs of one project at once never share a conversation or records.
- **`run-ai` with OpenClaw, checked live** (OpenClaw 2026.6.10, `claude-cli` models: new sessions, resume,
  transcript, hand-overs both ways). OpenClaw works in its own workspace whatever the current directory is, so the
  orientation now names the project folder. Its terminal UI gets `--session agent:main:explicit:<id>` instead of
  the flags of `openclaw agent` it refuses (`--session-id`, `--model`: run-ai says to pick the model with `/model`),
  and the id the UI gives a new session is read back from OpenClaw's index. Session files are found under any agent
  and `OPENCLAW_STATE_DIR`; tool calls are kept in the transcript as one line.
- **`run-openclaw`: the reply and the token counts.** The reply is the result's `payloads` (it was the whole JSON);
  the usage is the turn's (`meta.agentMeta.usage`), counted like run-claude (sent = new + cache write + cache read);
  for the `claude-cli` provider, whose usage OpenClaw reports for the last model call only, the counts come from
  Claude Code's own session of the turn. A provider without a key fails with a hint to `openclaw models list` and
  `--model=claude-cli/<model>`.
- **`import-ai` / `run-ai`: skill copies that went apart from their source.** `import-ai` records where each skill
  came from and a hash of what it copied (`!AI/skills/.sources.json`); every run compares the copies with their
  sources on this machine and says which side changed - a warning with the `import-ai ... --overwrite` command when
  the source is newer, a note when the copy was changed in the project.
- **`run-ai --summarize`.** One prompt to the harness (claude: its `haiku` unless `--model` says otherwise) writes a
  summary of a conversation's transcript to `!AI/log/<id>.summary.md`; a later hand-over points to it first, then to
  the transcript, and `--conversations` marks it. The conversation is not continued by it.
- **`run-ai --trim_context`: a token budget.** Over the limit of the context estimate, the context sources are left
  out from the last (this machine's mapping, the repository default, the deeper levels) until the estimate fits,
  instead of stopping; `trim_context: true` in the config `task-run-ai` makes it the default of a machine.
- **`run-ai --apply_pending`: one question per change.** Besides "yes" (all of an artifact's changes) and "no",
  "e" asks for each change; what is not applied stays staged.
- **`run-ai`: the transcript keeps the request.** For the harnesses that get the hand-over, the orientation and the
  context in the prompt, a mark line ends them; the transcript shows what follows it, with a note. Gemini and
  OpenClaw times are shown in local time like the others.

## 0.43.0
- **`run-ai`: a coding agent on a cMeta artifact, with its memory in the artifact** (`task/run-ai`). One front
  door to the agent tasks - `--harness=claude|codex|opencode|openclaw|antigravity|gemini`, or any `<x>` with a
  task `run-<x>` - that keeps what the agent learns and produces inside the artifact it works on, in a folder
  named `!AI`: `memory/` (Claude Code reads and writes it through its `autoMemoryDirectory` setting; the other
  agents are given the index), `skills/` (loaded as a Claude plugin, listed for the others), `log/` (the run
  record, the output and the token counts of every run) and the conversations. A run continues the
  conversation with the latest activity through the agent's own session; `--new` starts another,
  `--conversation=<id>` picks one, `--conversations` lists them; when the agent changes, the new one is handed
  the transcript `!AI/log/<id>.transcript.md`, rewritten after every run from the agents' own session stores.
  The project is `--project=<cref>`, else the artifact the current directory is in, else the directory itself.
  `--model=<model>,<effort>` and `--effort` are given in the agent's own names and turned into its flags from
  `tool/<agent>/_desc_models.yaml`; `--list_models` prints the lists. `--dry_run` shows what the agent would
  be given and runs nothing. The first run of a project copies the memory Claude Code keeps for that folder
  into an empty `!AI/memory` (`--no_seed`: not). Reference: `task/run-ai/README.md`; overview in
  `docs/cmeta-aops/agent-tasks.md`.
- **`ai_uses`: whose memory the AI sessions of an artifact read** (`task/run-ai`). A list of cRefs in the
  artifact's `_desc.yaml` - or in its repository's `_cmr.yaml`, as the default of all its artifacts - names the
  artifacts whose `!AI/memory` and `!AI/skills` a session is given as read-only context; `--context=<cref>;<cref>`
  adds some for one run, `--context_depth` follows the lists further, `--skip_ai_uses` reads none. A mapping in
  the config artifact `task-run-ai` of the local repository (`local_ai_uses`, by repository or by artifact) lets
  the sessions of a shared repository read a private artifact on one machine without the repository naming it.
  The context is estimated in tokens before the run and compared with `--max_context_tokens` (or
  `max_context_tokens` of that config). The used artifacts stay read-only for a run, for every agent and
  permission mode alike: a session stages a change under the project's `!AI/pending/<alias>--<UID>/`,
  `--pending` lists the proposals with their differences, `--apply_pending` applies them on the user's word,
  and after every run `--context_guard` (`ask`, `restore`, `report`, `off`) deals with what was changed there
  directly.
- **`import-ai`** (`task/import-ai`) copies memories (Claude Code memory files or folders of them;
  `--claude_folder=<folder>` for the memory Claude Code keeps for a folder) and skills (a repository's
  `.claude/skills`) into the `!AI` folder of an artifact: identical files are skipped, the newer one wins,
  `--overwrite` forces; `MEMORY.md` keeps its lines, their order and its headings and gains an entry per new
  memory, and an import of skills only leaves it alone; the plugin manifest and a record of what came from
  where are written.
- **Antigravity CLI and Gemini CLI as tools and tasks** (`tool/agy` + `task/run-agy`, `tool/gemini` +
  `task/run-gemini`): Google's two terminal agents with the flags of `run-claude`, `run-codex` and
  `run-opencode`. `agy` - for personal Google accounts - is installed as the release binary from GitHub;
  `gemini` - for Gemini Code Assist Standard/Enterprise licences, API keys and Vertex AI, since it refuses
  personal accounts - as the release bundle over the `node-js` tool, with npm as the fallback. Both carry a
  `_desc_models.yaml`. `run-gemini` never opens a browser in a headless run and tells a failed run which case
  it is: nothing configured, a personal account that is refused, or a key the API does not accept.
  Tests of the four items above: `tests/cmeta_aops_basic_tests/test_run_ai_pending.py`,
  `test_run_ai_context.py`, `test_run_ai_conversations.py`, `test_run_ai_engine.py` (the task through the
  engine with a stand-in harness that calls no model), `test_run_agy_gemini.py`, `test_import_ai.py`.
- **`--use.init.default_cache_repo=<repo>` takes effect** (`task/init`): the run-wide cache repo given on the
  command line was stored under a key named after the repo, so the task engine never saw it and every entry
  still went to `local`. It is now stored as `default_cache_repo`, the key the engine reads and `config::task`
  may set: every task of such a run, dependencies included, finds and creates its cache entries in that repo,
  an unknown repo is an error, and a repo whose name equals a key of `config::task` (or `return`) no longer
  replaces that key. Described in `docs/cmeta-aops/task-engine.md`; tests in
  `tests/cmeta_aops_basic_tests/test_init_default_cache_repo.py`.
- **A program's builds live in one cache entry per request** (`category/task/api/build_identity.py`,
  `task/compile-and-run-program`): the entry is found by its params like every other task entry - the program,
  the explicit choices of the request (the `--use` tree with tool names, versions and variants, `--compile.*`,
  `--with.*`) and the compute targets the run resolved - so `--use.nvcc.version=12.9` and `--use.nvcc.version=13.3`
  build side by side and compare, and the same request comes back to its own entry, whose build-folder
  stamp guards against a changed resolution. The plain request (no explicit choice, cpu) keeps the entry
  name `task--program--<program>` every program had before and adopts such an entry when it exists without
  params, so the builds made before stay where they are; the others are `task--program--<program>--<uid>`.
  The entry's params hold the request, its digest (the key the lookup matches) and, after a run, the
  resolved toolchain (name, version and path of every tool). `cx program provenance --all` groups the
  records by entry and names each entry's request, `--entry=<alias|uid|digest>` picks one,
  `--diff=<entry>:<folder>` compares across entries, and the default is the newest record;
  `cx program clean` works over every entry (`--entry` for one).
- **Every program run leaves its provenance record** (`task/compile-and-run-program`,
  `category/task/api/provenance.py`): `provenance.json` in the build folder, next to the build stamp - what the
  request made explicit (`--use.<tool>.*`, `--compile.static`, `--compute`, `--with.*`, the program parameters,
  taken before the program's defaults join), every tool the run resolved (name, version, path, cache entry,
  library names), the binary's dependencies as the loader would resolve them under the run's environment
  (the pure-Python inspector), the driver and GPU, Python, and the checks: a static build loads no shared
  library beyond the documented set for its targets (CPU: fully static, or the OS runtime and the OpenMP DLL
  on Windows; CUDA: also the C++ runtime, the driver and NVIDIA's shared libraries - `libcudart`, `libgomp`,
  `libcrypto` present are violations), a library of a resolved tool comes from that tool's folders, every
  `--use.<tool>.version` matches the resolved version, an accelerator the program required was available. A
  failed check is an error when its configuration was requested explicitly and a warning when it came from a
  default; failed checks are printed as `PROVENANCE: ...`. The record is passive: it changes no command and no
  environment, and a problem writing it is a warning. `--provenance=off` writes nothing; `--provenance=loaded`
  also records what the processes really loaded (Linux: the dynamic loader's log into a file per process,
  macOS: dyld's log; elsewhere the resolution stands in); `--provenance=strict` fails the run (99) on a failed
  error-level check, after writing the record.
- **`cx program provenance <program>`** shows the provenance record of a run (`provenance.json` in the
  program's build folder): the header, one row per tool with what was requested, what was resolved and where,
  and the libraries the process loaded from that tool's entry, the checks and the libraries loaded from
  outside any tool; `--target_tmp=<name>` picks a build folder, `--all` lists every folder with a record,
  `--diff=<other folder | record file>` prints the differences between two records (request, resolved
  versions and paths, libraries added and removed, checks that changed), `--as_flags` prints the options
  that reproduce the resolved configuration, `--as_json` the record. The program category declares the
  `cache` category it reads the build folders from. Documented in `docs/cmeta-aops/provenance.md`.
- **A compiler's runtime library is attributed to the compiler of the run** in the provenance record: GCC's
  `libgomp`, `libstdc++` and `libgcc_s`, LLVM's `libomp` and `libc++`, Intel's `libiomp5`, MSVC's `vcomp140`
  live in the shared system folders, where no tool names them. The record asks the compiler itself
  (`-print-file-name`) and attributes the library when the compiler links against the same file; MSVC's DLLs
  are known by name and must lie in the Visual Studio installation or in `System32`; a compiler installed in
  a folder of its own (LLVM on Windows, MinGW, a Homebrew GCC, an Android NDK) owns the runtime-named
  libraries under it. The library then shows under the compiler's row with `(runtime)` and carries
  `role: runtime`; a `libgomp` loaded from elsewhere stays unattributed.
- **`CMETA_PROVENANCE`** sets the provenance mode of every `cx program run` that names none: a test session
  or a CI job exports `CMETA_PROVENANCE=strict`, an interactive shell keeps the passive default
  (`--provenance=<mode>` always wins).
- **The test session of a shell:** `cx task run test-session --start` prints the line that makes the new
  session the shell's current one (`export CMETA_TEST_SESSION=<id>`; `set` on cmd, `$env:` on PowerShell;
  `--shell=`, `--print=export`). With the variable set, every `cx program run` attaches its provenance
  record to the session (`attachments/provenance--<program>--<build folder>--<HHMMSS>.json`, with a note)
  and runs with `--provenance=strict` unless the run names a mode or `CMETA_PROVENANCE` is set.
  `--attach_as=<name>` stores a single attached file under another name.
- **The library folders of the tools from cMeta's cache come before the shared system folders on the link
  line** (`task/setup-compile`), and in the run's library path. With OpenSSL's `/usr/lib/x86_64-linux-gnu`
  first, a clang build of an OpenMP program linked the distribution's `libomp` instead of the one
  `lib-openmp` had resolved in the LLVM entry, and loaded it at run time; the provenance record's origin
  check found it.
- **`cx program clean <program>`** removes the build folders of the program's cache entry
  (`task--program--<program>`), where `cx program run` builds and runs since 2026-06 (`--target_tmp=<name>`
  for one folder, `--all` for every program); before, it deleted `tmp*` folders inside the program artifacts,
  where nothing is built any more. Folders left inside artifacts are listed, not removed. The docs now
  describe the build folder, `--target_path`, `--work_path`, `--here` and `{pwd}`, the cleanup commands and
  the Python venv policy of programs (`docs/cmeta-aops/program-and-compute.md`).
- **`_desc_models.yaml` in `tool/claude`, `tool/codex`, `tool/opencode`, `tool/openclaw`:** the models and
  efforts of each coding-agent harness as data next to the tool - the flags that select them (`flags.model`,
  `flags.effort`, with `{{model}}` / `{{effort}}`), the effort vocabulary with a line of advice each, and one
  entry per model (description, context window, default effort, API price, plans, aliases, the efforts it takes).
  Retired models stay with `disabled: true` so that an old `generator.model` can still be read; `legacy`, `until`
  and `unverified` mark the rest; `updated`, `checked_with` and `sources` say when and against what the list was
  checked. `run-ai` reads it for `--model=<model>,<effort>` and prints it with `--list_models`;
  `docs/cmeta-aops/agent-tasks.md` points at the files.
- **`run-codex --resume=<session id>`** continues a recorded Codex session instead of starting one:
  `codex exec resume <id> -` with the prompt on stdin, `codex resume <id> [prompt]` for an interactive session
  (the picker is never shown); the model and effort flags apply as to a new session.
- **A test session names the model of a Claude Code session started with its default model**
  (`task/test-session`): `CMETA_GENERATOR` then carries no model, so `--finish` takes it from the session's
  transcript - the model that wrote the most output (subagents may run a smaller one) - and records
  `agent.model` with `model_from: transcript`. A model given by `CMETA_GENERATOR` or `--model` is kept.
- **`.gitignore` ignores `!AI/`**: the folder in which AI sessions run through cMeta keep their memory, skills,
  conversations and logs inside the artifact they work on (written `\!AI/`, since a leading `!` negates).

## 0.42.0
- **A reused tool entry is completed from its tool's current `_desc.yaml`** (`task/setup`): a cached entry
  carries the features of the time it was detected, so a key the meta gained afterwards (a compiler flag
  such as `openmp_static_archive`, nvcc's `linker_option_prefix`) was missing on every reuse until `--update`.
  Now `finish_dynamic_result` lays the meta's declarative `features` block (the `all` / host-OS / `linux`
  block the detection starts from) under the cached features on every use: the keys the entry lacks come
  from the meta, what was detected keeps its value, lists are not appended, and the entry's files are not
  rewritten (they stay the record of what was detected; `--update` re-detects). `-v` names the keys added.
  `task/setup-compile` no longer reads the archive flag from the tool's meta itself.
- **One Visual Studio, no question** (`tool/microsoft.visual-studio`): a request that names no exact
  version - clang's dependency `msvc` asks for none, nvcc asks for a range - takes the newest installation
  among the cached ones that match, with an INFO line that names the others and
  `--use.microsoft-visual-studio.version=<version>`. Before, two installations meant "More than 1 cache
  entry found" in every such run, and `-q` took the first - the newest, now the answer without the
  question. An exact version matches or fails as before; the entries of one version (one per Windows SDK)
  stay for the engine's own choice.
- **`task/host` no longer waits for a hostname nobody resolves:** `get_hostname_info()` resolved the
  hostname with `getaddrinfo()` to add its addresses; on a machine whose name no resolver knows (a CI
  runner, a host without a DNS entry) that waited for the resolver's timeouts - half a minute on some
  macOS machines - on every task run, since the host task is not cached on disk. The lookup now runs in
  a daemon thread, is given one second and is asked once per process; afterwards the task goes on with
  the addresses it found without DNS (the outbound ones).
- **A static build links GCC's OpenMP runtime statically too** (`task/setup-compile`, `tool/gcc`, `tool/gcc-cpp`,
  `tool/nvcc`): with `with.static` and OpenMP, the static runtime of the compiler that provides it - `libgomp.a`,
  which the compiler reports with `-print-file-name` (`openmp_static_archive` in the compiler's meta; the host
  compiler's when nvcc runs the link) - goes to the linker by its path, with `-lpthread -ldl` and `--as-needed`
  after it, so that the `-lgomp` gcc appends for `-fopenmp` adds no shared library: a static CUDA binary no
  longer loads `libgomp.so`. A compiler without the archive stops the static build with what provides it (the
  archive comes with gcc itself on Debian, Ubuntu, Fedora, RHEL-likes, openSUSE and Alpine; Arch Linux ships
  none), as the static OpenSSL rule does. clang keeps `lib-openmp`'s `libomp.a`; Windows keeps its DLL note.
- **The compiler of every build is chosen without a prompt** (`task/compiler`): when several compilers
  suit a request that names none - several compiler tools on the machine, or several cached compilers of
  a CPU build - the preferred compiler of the OS is taken (`preferred_compilers` in
  `task/compiler/_desc.yaml`: MSVC on Windows, GCC on Linux, clang on macOS), then the tool the
  repository ranks first, then the newest version; of several cached versions of one compiler, the
  newest. An INFO line names the others and the option that picks one of them
  (`--use.compiler-<lang>.name=<tool>`, `--use.compiler-<lang>.version=<version>`). Before, such a build
  asked "Select tool" or "More than 1 cache entry", and `-q` took the newest version - clang over MSVC or
  GCC on a machine with both; the rule the CUDA host compiler got below now holds for every compiler
  choice (the CUDA polybench's CPU part was the last to ask). Android targets are unaffected: only the
  NDK's clang builds them.
- **The compilers of a CUDA run are chosen without a prompt** (`task/compiler`, `tool/nvcc`): among
  the cached C++ compilers that match a CUDA run, those the toolkit rejects (the limits of its
  `host_config.h`, which `tool/nvcc` sets as version limits of the compiler tools) or that lack the
  request's `extra_tags` / `extra_match` are no longer offered; of the rest, the compiler the
  repository ranks first (MSVC, GCC, clang: the compiler of the OS) is taken, then the newest version -
  the order of a machine without cached compilers - said in an INFO line. Cache entries of one
  compiler and version made for different compute lists (`cuda`, then `cuda,vulkan`) count as one
  compiler, for every language; and the entry of nvcc itself follows the toolkit set up for the `cuda`
  target in the run. Before, a CUDA run on a machine with such entries asked "More than 1 cache entry"
  up to three times, and `-q` took the newest version: a clang the toolkit rejects on some machines,
  after which the setup tried to install an older one. `--use.compiler-cpp.name=<tool>` still picks
  another compiler; a `--use.compiler-cpp.version` the toolkit rejects now stops the run with the
  toolkit's message (before, the version was quietly replaced by one within the limits). Once a
  compiler is decided, the version range set for its tool narrows to that version, and `tool/msvc`
  passes the version asked of it on to the Visual Studio installation it sets up, as `gcc-cpp` and
  `clang-cpp` do with theirs: a machine with two Visual Studios is not asked which one once the MSVC
  version is known. Choices between different compilers for other targets are asked as before.
- **`tool/mpi`: Intel MPI on Linux hosts.** `--with.mpi=intel` on Linux puts the environment's `lib`
  folder on `LD_LIBRARY_PATH` as well (the impi-rt wheel's `mpiexec`, Hydra proxies and `IMB-MPI1`
  carry no RPATH, so `cx tool run mpi -- -n 2 IMB-MPI1 PingPong` failed to load `libmpi.so.12`);
  `features.lib` names it. An Intel MPI job spans Linux hosts or Windows hosts, not both: the
  Windows launchers are PowerShell and the Hydra service, the Linux bootstrap servers ssh and the
  schedulers, and no `-hostos` exists in the 2021 references. Verified across two Linux hosts over ssh.
- **Tests:** the hermetic suite passes on Linux as on Windows (the Windows-path cases of
  `test_tool_upgrade` run on Windows only; the Intel NPU install tests pin the glibc version they
  assume). `task/compiler` accepts `version` (its `run()` read it, `init()` rejected it: a static C++
  build that had to build a static dependency failed with `unknown input parameter "version"`).
- **The tool search never recurses from a filesystem root** (`category/tool/api/v1.py`): a search
  pattern with `**` whose fixed part is `/`, a drive root or a pseudo file system (`/proc`, `/sys`,
  `/dev`, `/run`) is skipped (said in verbose mode). On Debian, `/usr/bin/clang` is a link into
  `/usr/lib/llvm-<N>`; `tool/llvm` gave it the home `/` and `tool/lib-openmp`'s `<home>/**` walked
  `/proc` for ever. `tool/llvm` now takes the folders of the real binary behind a link, and
  `tool/lib-openmp` searches the LLVM's `lib` folders and the usual places, not a whole home.
- **`tool/llvm`, `tool/clang`, `tool/clang-cpp`: a Swift toolchain's clang ranks last.** The clang of
  swiftly or of a Swift toolchain (its `--version` names swiftlang) is often first on `PATH` but has no
  OpenMP headers or runtime; detection now places every other clang before it, whatever the version,
  and warns when it is the only one (`cx tool setup llvm` installs LLVM). Before, an OpenMP program
  built with it failed on `omp.h`. Debian's and Ubuntu's `/usr/lib/llvm-<N>/bin` are searched too.
- **`tool/lib-cudnn` installs cuDNN** from NVIDIA's public redistributable site when no cuDNN matching
  the CUDA toolkit is installed: the archive for the OS, CPU (Linux x86_64/arm64, Windows x64/arm64)
  and CUDA major version (12, 13), cuDNN 9.27.0.42 pinned with NVIDIA's SHA-256 digests, unpacked
  into the cache; `--version=9.x.y` takes another release from NVIDIA's index. It refuses a cuDNN too
  new for the machine's GPU (cuDNN 9.11 and later need compute capability 7.5; the earlier releases
  run on Maxwell) with the releases that still run there; `--with.any_gpu` overrides. README,
  `_desc_sizes.yaml`.
- **A build folder is used only for what it was built for** (`task/compile-and-run-program`,
  `task/setup-compile`, `category/task/api/build_stamp.py`): after a compile the build folder gets
  `.cmeta-build-stamp.json` (targets, host, compiler, the compile parameters that change the output,
  the Android device). A run that asks for other targets, another compiler (`--use.compiler-<lang>.name`),
  a static instead of a dynamic build, or another device in that folder is refused with "was built
  for …; use --target_tmp=<name>, --recompile or --clean"; before, the folder was silently reused (on
  macOS a host build of llama.cpp was pushed to an Android device, CMake having kept its cache).
  Optimization, debug and profiling flags are recorded, not refused for. `--recompile` and `--clean`
  go on; a folder made before the stamps is used as before and gets one.
- **Disk space of program builds:** `program/<name>/_desc_sizes.yaml` (the rules of tools) is checked
  against the free space of the build folder's volume before the compile phase (`min_free_gb`,
  `--skip_size_check` as for tools); the size of the build folder is recorded after a successful
  compile (`_impact.disk_gb`). Rules for `build-pytorch`, `build-vllm`, `build-llama-cpp`,
  `build-executorch-android`, `build-torch-cpp`, `build-pytorchvision`.
- **A static build links OpenSSL's static archives, or stops** (`tool/lib-openssl`, `task/setup-compile`):
  on Linux and macOS `libssl.a` and `libcrypto.a` go to the linker by their paths - named, a link
  without `-static` (nvcc's host link of a CUDA program) took `libcrypto.so` of the same folder, so a
  "static" CUDA binary loaded the shared OpenSSL; the libraries they need come by the paths of their
  archives too (the system's, or the one `lib-zlib`, `lib-zstd` or `lib-jitterentropy` builds). Without
  the archives (Fedora's `openssl-devel`, Arch Linux, macOS without Homebrew's OpenSSL) a request with
  `with.static` fails at the setup, and any static build stops in `setup-compile`
  (`features.static_unavailable`), with what gives them on this system (`libssl-dev` on Debian and
  Ubuntu, `openssl-libs-static` on Alpine, Homebrew's `openssl@3`, the OpenSSL developer package on
  Windows; Fedora, RHEL-likes, Arch Linux and openSUSE package none: how to build and register one):
  a static build never falls back to a shared library. `setup-compile` passes a library given
  as the path of a file to the linker as it is, so any lib tool can hand archives that way (the `lib-*`
  tools of `common_static_lib.py` do). On macOS "static" means static third-party libraries with the
  dynamic system library, `libSystem` (README); the copies of Homebrew's archives in a `static` folder
  of the cache entry are no longer made. `test-nmm-c-cpu`, `test-nmm-cpp-cpu` and `test-nmm-nvcc-cuda`
  pass `with.static` to `lib-openssl` on macOS as on Linux.
- **OpenMP runtime for clang on every OS** (`tool/lib-openmp`): on Windows the folder of clang's
  `libomp.dll` goes on the program's run-time path (before, a clang build with OpenMP started only when
  Visual Studio's own LLVM folder happened to be on the path); a distribution's `libomp-dev`
  (`/usr/lib/llvm-<N>/lib`) is detected. The matmul and polybench programs ask for it on every OS when
  clang is the compiler. README.
- **No static OpenMP runtime exists on Windows** (LLVM's build refuses one, MSVC's vcomp is a DLL):
  `setup-compile` says so for a static build with OpenMP, which keeps the runtime as a DLL next to its
  static C run time and libraries.
- **`polybench-cpu-gemm`, `polybench-gemm-cpu-cuda`:** pass `compile.static` to `lib-polybench` and
  `lib-xopenme`, so a static build uses the static entries, as the matmul programs do.
- **Disk space of tools** (`task/setup`, `category/tool/api/common_sizes.py`, new; `_desc_sizes.yaml`
  of 16 tools, new):
  - **`tool/<name>/_desc_sizes.yaml`** declares what a setup needs: a list of rules (first match
    wins) with `peak` and `kept` GB, matched by `version` (fuzzy), `os`, `arch`, `method`
    (`install`, `build`), `compute` and `with.*`. `_desc.yaml` is not involved.
  - **The check:** before an install or a build, `task/setup` compares the free space of the
    folder that receives the data (the cache entry or `--path`) with the rule's `peak` and with
    the configured minimum (`cx config set task --meta.min_free_gb=<GB>`, off by default). A
    quiet run stops before downloading anything, with the sizes and the ways out (free space,
    `--path`, `--skip_size_check`); an interactive run warns and asks. Tools without a size file
    behave as before.
  - **Learning:** every install or build records its size (`_impact.disk_gb`, with method, OS and
    CPU; `peak_gb` when the tool's `install()` reports it). `cx tool setup <tool> --sizes` lists
    the records and suggests the rules to paste.
  - Rules for llvm, nvcc, vulkan-sdk, ollama, google.android-ndk, rustup, go, openjdk and the
    `jdk-*` tools, pytorch, mpi and executorch-android. Documentation: `docs/cmeta-aops/tool-sizes.md`.
  - **Real peaks:** `task/download-file` measures every download it unpacks — the archive, the
    files the unpacking added and their sum, taken before the archive is removed — returns them as
    `download_sizes` and records them in `.cmeta-download-sizes.json` of the folder it fills. In a
    tool's cache entry `task/setup` takes the largest of that peak, what `install()` reports and
    the entry's size as `_impact.peak_gb` (and the archives' total as `download_gb`), so the rules
    `--sizes` suggests carry the peak of every tool that downloads a release, not only what it keeps.
- **Static and dynamic library variants keep their own cache entries** (`tool/lib-xopenme`,
  `lib-polybench`, `lib-milepost`): a request's `with.static` and `with.debug_info` always carry a
  value, so a dynamic build no longer matches the static entry as well (a program's
  `'{{params.compile.static|$None}}'` left the key out of the query, and quiet mode could reuse the
  static entry). Existing entries keep matching.
- **Static builds with clang get a static OpenMP runtime** (`tool/lib-openmp`): `libomp.a` in the
  library's cache entry, the archive shipped with Homebrew's libomp on macOS, else built from the
  pinned OpenMP 21.1.8 source release (SHA-256 checked) with cMeta's cmake and ninja on Linux; before,
  `-static -fopenmp` failed on `-lomp`. `test-nmm-c-cpu`, `test-nmm-cpp-cpu`, `polybench-cpu-gemm`
  and `polybench-gemm-cpu-cuda` pass `compile.static` to it.
- **`test-nmm-nvcc-cuda`:** a static build uses the static xopenme and, on Linux, lib-openssl's
  static libraries, like the C programs (static for CUDA is `-cudart=static` with static third-party
  libraries: a fully static host binary cannot load the CUDA driver).
- **`test-nmm-c-cpu`:** links the math library on Linux; before, the dynamic build linked only with
  `--compile.fastest`.
- **`--compile_timeout` is a deadline for the whole compile phase** (`task/compile-and-run-program`,
  `task/cmd`, `category/task/api/deadlines.py`): every command that runs before it ends gets at most
  the time left, the builds that tools run inside the phase included (a LibTorch or llama.cpp built
  from source by a dependency); a command stopped by it fails with "stopped after N s: the compile
  deadline of M s (--compile_timeout) passed", one that would start after it is not started. Before,
  only the program's own compile command was limited. The deadline ends with the compile phase, so
  `--timeout` alone governs the run phase; without the option nothing is limited.
- **LibTorch source build:** `cmake --install` installs into `<entry>/build/install`, apart from the
  build tree (`program/build-torch-cpp`); before, the prefix was the build tree itself and CMake
  deleted `protoc` while installing it onto itself (its RPATH check), so the install never finished
  on Linux. `tool/torch-cpp` hands the installed library to the detection. The test programs of
  `build-torch-cpp` and `test-nmm-torch-cpp` take the C++ standard LibTorch's CMake config asks for
  (17 up to 2.8, 20 from 2.9, whose headers use `requires`); `--cxx_standard` overrides it.
  - **Two defaults, one per way:** a source build checks out `default_checkout` of `tool/torch-cpp`
    (`v2.14.1`, the tag built and tested) when no `--version` is given; before, the clone step took
    whatever PyTorch clone the machine had, or PyTorch's default branch. The prebuilt archives keep
    `default_version` (2.7.1). README of `tool/torch-cpp`.
- **A program's Python venv stays its own** (`category/task/api/v2.py`, `task/setup`, `tool/python`):
  - **A request without a venv of its own** (no `with.venv_path`, `with.venv_here`, `tool_path`,
    `with.here` or `--path`) no longer reuses the venv that a program or a tool made inside its own
    cache entry (`venv_path` under `task--program--<name>/`). Before, such a venv matched too, and in
    quiet mode its higher version often won, so it received the packages of unrelated tasks. The
    rest is as before: detected Pythons (the venv cMeta runs from, an activated venv), venvs made in
    their own cache entry (plain requests, `--version`) and venvs at places the user chose (`--path`,
    `--use.venv.path`, `venv_here`) are shared by version. README with the rules.
  - **A request with its own venv path** looks for a python only in that venv: an existing venv
    there is reused, else it is made. Before, a venv found on `PATH` (an activated one, or the one
    cMeta runs from) could be recorded as that request's venv, and in quiet mode an existing venv
    at that path without a cache entry was wiped and made again.
  - **Task engine:** a task can drop cache entries that match the cache query but are not meant
    for the request (`filter_cache_artifacts`); `task/setup` passes it on to the tool
    (`filter_tool_cache_artifacts`). Tasks and tools without it behave as before.
  - **`task/venv`:** an error message used an undefined name; `qpath_to_python` held the activate
    script.
- **Static Linux links of OpenSSL** (`tool/lib-zlib`, `tool/lib-zstd`, `tool/lib-jitterentropy`,
  new; `category/tool/api/common_static_lib.py`; `tool/lib-openssl`):
  - **New tools:** zlib, Zstandard and the Jitter RNG as static libraries built from their pinned
    source releases (SHA-256 checked) with the C compiler of cMeta, into the cache: no root, no
    system package. Linux and macOS.
  - **`tool/lib-openssl`:** a static link on Linux links only the libraries that the
    distribution's `libssl.a`/`libcrypto.a` need (`nm -u`), each from the system's static archive,
    else from its tool; `--with.static_deps=cmeta` always uses the tools. Before, `-lz -lzstd` were
    always added and the link failed where those archives were missing. Dynamic links and
    macOS/Windows are unchanged.
  - **`test-nmm-c-cpu`, `test-nmm-cpp-cpu`:** pass `with.static` to `lib-openssl` for static builds
    on Linux.
- **Go and Rust programs on Android** (`tool/go-android`, `tool/rustc-android`, new):
  - **`cx program run test-nmm-go-cpu android-cpu`** builds with the host's Go for the device's ABI
    (`GOOS=android`, `GOARCH`, `CGO_ENABLED=0`, `-buildmode=pie`; no NDK needed) and runs it over adb.
  - **`cx program run test-nmm-rust-cpu android-cpu`** builds with the host's rustc for the device's
    Rust target, whose standard library rustup adds the first time, linked by the Android NDK's clang
    for the device's API level.
  - Host builds keep `tool/go` and `tool/rustc`: the new tools support only `android-cpu`.
  - **`task/setup-compile`:** the compile command also gets the compiler tool's `features.env` (the
    program's own env wins); no other tool sets one.
- **`test-nmm-rust-cpu`:** writes `tmp-cmeta-program-stats.json` like the C and Go versions; before,
  the file its description declares was missing.
- **`test-nmm-swift-cpu`:** no longer declares `android-cpu`, which no Swift compiler tool supports,
  so a run for it stops at once.
- **`tool/openjdk`:** on musl Linux (Alpine) the default JDK is Temurin's `alpine-linux` build;
  before, the glibc build was downloaded and did not run there.
- **LibTorch for C++ programs** (`tool/torch-cpp`, `program/build-torch-cpp`, `program/test-nmm-torch-cpp`;
  `tool/torch-cpp-prebuilt`, new; `category/tool/api/common_libtorch.py`, new):
  - **Prebuilt LibTorch:** `--with.build=prebuilt` (`--setup_torch_cpp.build=prebuilt` for
    `test-nmm-torch-cpp`) uses PyTorch's official archive instead of a source build: 2.7.1 for Linux
    x86_64 and Windows x64 (cpu, cu118, cu126, cu128), Windows ARM64 (cpu) and macOS arm64 (cpu, with
    MPS), SHA-256 pinned. For CUDA the newest build with code for every GPU that the driver supports is
    chosen; `--with.variant` picks one. `tool/torch-cpp-prebuilt` caches the archive; the setup of
    `tool/torch-cpp` with it is not cached, so its source-build entries keep their cache identity.
  - **Source builds enable only the target's backends by default:** CUDA, cuDNN, ROCm, MPS and XPU are
    off unless the target asks for them; before, PyTorch's CMake enabled what it found (a CPU build on
    a machine with CUDA tried to build CUDA). `--with.strict_compute=False` restores that. Existing
    cache entries keep matching. On Linux, programs linked with LibTorch find LLVM's libomp.
  - **`tool/torch-cpp`:** detects the LibTorch a build installed (its library, its version from the
    headers).
  - **`test-nmm-torch-cpp`:** compiles (`customize_compile` failed) and runs its program (the run step
    had no command); the compile and run steps get the same `--setup_torch_cpp.*` options; `Torch_DIR`
    is set; CUDA builds of LibTorch get `nvcc` and `USE_SYSTEM_NVTX`; on Windows the MSVC-built archive
    is compiled with `clang-cl` when cMeta chose `clang++`. README with the options.
- **An OpenSSH server run as the user** (`tool/openssh-server`, `task/run-openssh`, new):
  - **`cx task run run-openssh --keys=<public key file>`** starts sshd on a port of its own (2222)
    with key-only logins, as the user: no service, no administrator. `status` shows it, and `stop`
    ends it together with its logins.
  - **Address:** the machine's Tailscale address (`tailscale ip -4`) by default, else 127.0.0.1;
    `--listen` picks another.
  - **Keys:** `--keys` takes public key files, `authorized_keys` files or keys; without it, the
    user's `~/.ssh/authorized_keys`.
  - **The server:** Windows gets the portable Win32-OpenSSH release (x64, ARM64, SHA-256 pinned) in
    the cache, and logins get cmd.exe; Linux and macOS use the system sshd. Its host key,
    configuration and log stay in a cache entry, one per `--name` and port.
- **JDKs of five vendors** (`tool/jdk-temurin`, `jdk-microsoft`, `jdk-corretto`, `jdk-zulu`,
  `jdk-oracle`, new; `category/tool/api/common_jdk.py`):
  - **Install:** the latest release of `--with.feature` (the major version, default 25) for this OS
    and CPU (x64, aarch64), from the vendor's API or download site, checked against the vendor's
    SHA-256. Temurin also has a musl (Alpine) build. `--version` pins a release (Temurin, Microsoft,
    Zulu). Oracle's license applies to the Oracle JDK.
  - **Separate tools, so nothing changes for `tool/openjdk`:** its detection of an installed JDK,
    its Temurin download and its cache entries stay as they were. The vendor tools store their
    result as `openjdk` too.
  - **`tool/javac`, `tool/java`:** `--with.vendor=<vendor>` (and `--with.feature`) uses that vendor's
    JDK; without it, `tool/openjdk` as before.
  - **`test-nmm-java-cpu --jdk=<vendor>`** (and `--jdk_feature`) compiles and runs with it.
  - **`task/compiler`:** `tool_with` passes `with` to the setup of the compiler tool (the javac of a
    vendor); without it nothing changes.
- **`tool/java`:** the version is read from `openjdk version "…"` and `java version "…"` (Oracle
  JDK); before, the word "version" was taken as the version, and Oracle's output was not read.
- **`task/setup-compile`:** the program's target name is also used with an explicit target extension
  (Java's `Program.class`); before, `program.class` was expected, which only file systems that ignore
  case found.
- **`tool/rustup`:** runs `rustup-init` by its full path; it failed where cmd.exe does not search the
  current directory (`NoDefaultCurrentDirectoryInExePath`).
- **`polybench-gemm-cpu-cuda`:** sets up `lib-cuda` for CUDA targets, so a CUDA runtime from the
  cMeta cache (CUDA 12 for an older GPU) is on the run-time library path.
- **`tool/mpi`:** `--with.build=source|pip`. The source build compiles Open MPI from its release
  tarball (SHA-256 pinned) into the tool's environment, with mpi4py built against it, so that macOS
  and Linux nodes can run one job; it is the default on macOS (it needs the Xcode Command Line
  Tools). The build is part of the cache identity, so the first setup after this change installs the
  wheel again into a new entry.
- **Timeouts for program runs:** `cx program run <program> --timeout=<seconds>` limits each run
  command, `--compile_timeout=<seconds>` each compile command (the template passes them to its
  `cmd` steps). The default stays without a limit.
- **`task/cmd`:**
  - **Timeouts:** a command that runs past `--timeout` is stopped with all its subprocesses (a
    process group on Linux and macOS, a Job Object on Windows), and the task fails with "timed
    out". Before, the stopped command's return code (-1) counted as a success. With
    `fail_if_nonzero_return_code=False` the result has `timed_out: True`.
  - **Any return code but 0 fails:** a negative code (a command ended by a signal on Linux and
    macOS) passed as a success before.
  - The working directory is restored when the command fails, too.
- **LiteRT for Android from its official releases** (`tool/lib-litert-android`, new):
  - **Contents:** the AAR from Google Maven (`libLiteRt.so` with its C API and the GPU
    accelerator, per ABI; Maven's SHA-256), the C/C++ SDK headers (with the `build_config.h` that
    CMake would generate), the NPU dispatch libraries (Google Tensor; Qualcomm HTP v69-v81) and
    the release's MobileNet v2 test model. GitHub's SHA-256 digests come from the release API,
    pinned for the default release (2.2.0).
  - **As a `lib-*` tool:** an NDK build links `-lLiteRt` with its headers, and setup-run pushes
    the arm64-v8a runtime, GPU accelerator and Google Tensor NPU libraries to the device.
- **ExecuTorch for Android from source** (`program/build-executorch-android`, new): builds
  `executor_runner` with the XNNPACK (CPU) and Vulkan (GPU) backends, which the prebuilt runtime
  lacks. It cross-compiles with the NDK and uses the LunarG `glslc` for the shaders (NDK r29's
  lacks `GL_KHR_cooperative_matrix`). A CPU torch, in a venv next to the build folder, does the
  code generation.
  - **Options:** `--checkout=<tag|branch|commit>` (default v1.5.1, cloned with its submodules),
    `--vulkan=OFF`, `--android_abi`, `--android_api` and `--cmake_flags`.
  - **The binary** is stripped (15 MB).
  - **Build environment:** ninja goes on PATH, because XNNPACK's nested CMake builds look for it
    there.
- **`tool/pip-mlx`:** refuses CUDA for GPUs older than Volta (7.0) before the install, because
  MLX's CUDA kernels need `__grid_constant__`.
- **Apple MLX for every target** (`tool/pip-mlx`, new): `cx tool setup pip mlx` picks the
  backend from the targets.
  - **Backends:** Metal on Apple silicon, `mlx[cuda13]` or `mlx[cuda12]` on Linux with NVIDIA
    GPUs (from the driver and the oldest GPU), and `mlx[cpu]` on Linux and Windows.
  - **Windows:** MLX 0.32 declares its `cpu` extra for Linux only, although `mlx-cpu` has Windows
    wheels. The setup names `mlx-cpu` there; before, `import mlx.core` failed with "DLL load
    failed".
- **The Android NDK without Java** (`tool/google.android-ndk`):
  - **Install:** the setup downloads the NDK zip for this host OS from Google's repository, checks
    it against the SHA-1 of Google's repository index, and unpacks it with its file modes and
    symlinks. It needs no Java, no sdkmanager and no administrator rights. Before, it always went
    through the SDK command-line tools, so a machine without Java (a container, a fresh Linux)
    could not get an NDK.
  - **Fallback:** sdkmanager is still used on Linux ARM, for which Google publishes no zip.
  - **Detection:** it now also looks in Android Studio's SDK folders, and detecting an installed
    NDK no longer sets up the command-line tools first.
- **Tools for distributed runs:**
  - **`tool/ray`:** Ray `ray[default]` 2.59.0 in its own Python environment. Every node of a Ray
    cluster needs the same Python down to the patch release (3.12.3 and 3.12.14 refuse each
    other), so the tool pins Python 3.12.14 and uv installs that same build everywhere.
  - **`tool/mpi`:** `mpiexec` and the MPI library. The setup uses a system MPI when it has one
    (Open MPI, MPICH, Intel MPI, MS-MPI). Otherwise it installs one from PyPI, without root,
    with mpi4py in the same environment: Open MPI 5.0.11 (Linux, macOS), MPICH 5.0.2 (Linux,
    macOS) or the Intel MPI runtime 2021.18.1 (Linux, Windows; the default on Windows).
    `--with.mpi=openmpi|mpich|intel` picks one, and the choice is part of the cache identity.
    The launcher's folder goes on PATH (`mpicc` is next to it), and `features.python` is the
    environment's Python.
  - **`common_pyvenv`:** the spec key `bin` names the folder that holds the command, for packages
    whose programs are data files rather than console scripts (`impi-rt` on Windows:
    `Library/bin`).
- **ExecuTorch on Android, with no app and no source build** (`tool/executorch-android` and
  `tool/android-d8`, new):
  - **`executorch-android`:** the official runtime, PyTorch's AAR on Maven Central. The tool
    reads the dependencies from the POMs (fbjni, nativeloader, kotlin-stdlib), checks every file
    against Maven Central's SHA-256 (SHA-1 for old artifacts) and unpacks the native libraries per
    ABI and the Java classes.
    - Its library registers XNNPACK (CPU) only and exports only JNI. Programs use its Java API,
      from the adb shell through `app_process`.
  - **`android-d8`:** Android's dexer. It uses the `d8.jar` of an installed SDK, else downloads
    the pinned r8 jar from Google's Maven and checks its SHA-256.
  - **`setup-run`:** `run_on_host: True` runs a program with an Android target on the host, so it
    can drive the device itself: export models with the host's Python, then push and run them
    with adb.
- **Fixes:**
  - `clone-git-to-cache` now passes `branch`, `new_branch` and `update_submodules` to `clone-git`.
    They were part of its cache identity but never reached git.
  - `tool/pytorch` names `build-pytorch` by its current UID. Its build path had failed since that
    UID changed.
- **flatc, the FlatBuffers compiler** (`tool/flatc`, new). The setup uses an installed flatc when
  it finds one. Otherwise it downloads the pinned GitHub release for Windows, macOS (arm64 and
  x86_64) or Linux x86_64, whose static binary runs on every distribution, Alpine included. It
  checks the download against the SHA-256 that GitHub lists for it. Linux on other CPUs gets the
  distribution's package. ExecuTorch's exporter needs flatc on Windows: point `FLATC_EXECUTABLE`
  at it.
  - `common_release` specs can pin digests per version and asset (`checksum: {'sha256': ...}`),
    for releases that publish no checksum file.
- **setup:** the "this installation requires SUDO" warning now appears only when the sudo command
  runs. Before, it also appeared before a release download that needs no root (rclone, zstd,
  flatc).
- **JAX for every target** (`tool/pip-jax`, new; see its [README.tech.md](tool/pip-jax/README.tech.md)):
  `cx tool setup pip jax` picks JAX's plugin from the targets.
  - **Plugins:** `jax[cuda13]` or `jax[cuda12]` (from the driver and the oldest GPU),
    `jax[rocm7-local]`, `jax[oneapi]` for Intel GPUs, and `jax-metal` with JAX 0.5.0 (the newest
    JAX that Apple's last plugin runs).
  - **Refused before any download:** platforms without a plugin (Windows: CUDA runs in WSL2) and
    the integrated Intel GPUs that the oneAPI plugin cannot compute on (`--with.any_intel_gpu`
    tries anyway).
- **The Intel NPU user-space driver for Linux, without root** (`tool/intel-npu-runtime`, new; see its
  [README.tech.md](tool/intel-npu-runtime/README.tech.md)):
  - **The driver:** the kernel's `intel_vpu` driver does not bring the NPU's Level Zero driver or
    the compiler in driver that OpenVINO's NPU plugin needs.
  - **Detection:** the setup uses the system's driver (`intel-level-zero-npu`) when it has one.
  - **Install:** otherwise it unpacks Intel's release packages for the Ubuntu release (24.04 or
    26.04) into the cache, with the Level Zero loader and, when missing, oneTBB. Every archive is
    checked against its sha256.
  - **What it refuses or skips:** a glibc older than 2.38 fails before any download. The
    firmware package, which needs root, is left out.
  - **The npu-intel target:** on Linux x86_64 it sets the driver up once it finds the NPU
    (`--use.target--npu-intel.skip_runtime` skips it). When the NPU is on the PCI bus but has no
    accel device, the error says the kernel lacks its `intel_vpu` driver or its firmware.
  - **Shared helpers:** the `.deb` helpers of `tool/intel-gpu-runtime` moved to
    `category/tool/api/common_deb.py`, which both tools use.
- **The opencl, android-gpu and android-npu targets** (see [tool/opencl/README.tech.md](tool/opencl/README.tech.md)
  and [task/target/README.tech.md](task/target/README.tech.md)):
  - **opencl** (`tool/opencl`, new):
    - The OpenCL platforms and devices come from the ICD loader itself (ctypes, no SDK, no
      clinfo), on Windows, Linux and macOS.
    - On Linux, the ICD loader is installed (with sudo) only when a GPU can use it, and an Intel
      GPU gets `tool/intel-gpu-runtime` first.
    - CPU-only OpenCL fails unless `--use.target--opencl.allow_cpu`.
    - gcc, g++, clang, clang++ and MSVC now declare `supports_compute: opencl`.
  - **android-gpu** and **android-npu** cover the Android device that android-cpu selects:
    - android-gpu records the GPU: its Vulkan devices, GLES driver and OpenCL library;
    - android-npu records the NPU: the NNAPI accelerators and the vendor stack (Samsung ENN,
      MediaTek APU, Google TPU, Qualcomm);
    - programs built for them with the NDK are pushed and run over adb, like Android CPU
      programs: `setup-run` and `compile-and-run-program` treat every Android target alike, and
      the NDK clang tools declare both targets.
- **Vulkan needs a GPU** (`target--vulkan`, `tool/vulkan`, see its
  [README.tech.md](tool/vulkan/README.tech.md)):
  - **Target:** a vulkan run on a machine where Vulkan sees only CPU devices (Mesa's llvmpipe) now
    fails, instead of warning and computing on the CPU. `--use.target--vulkan.allow_cpu` accepts
    them. A cached target is checked again.
  - **Tool:** `tool/vulkan` no longer installs Mesa (with sudo) on a Linux machine with no device
    node to reach a GPU: no DRM render node, no WSL2 `/dev/dxg`, no NVIDIA or AMD node. PCI
    display devices without a node are named in the message. `--with.allow_cpu` installs it anyway.
- **CUDA toolkits of any version, without root, with the host compiler they support** (`tool/nvcc`,
  see its [README.tech.md](tool/nvcc/README.tech.md)). nvcc skips the toolkits whose programs could
  not run here: those whose oldest architecture is newer than the GPU (CUDA 13 dropped Maxwell to
  Volta), and those for a newer major CUDA version than the driver's. When none suits, or
  `--version` asks for another, it installs one from NVIDIA's redistributable archives: the newest
  release that suits the GPU and the driver, with each archive checked against NVIDIA's sha256 and
  unpacked into the cMeta cache. `--version` is nvcc's (`12.9`, `12.9.86`, a range); a CUDA release
  label gets a hint.
  - **Libraries on demand:** `--with.cuda_libs` and `lib-cuda`'s `lib_names` add cuBLAS, cuFFT and
    the others to a toolkit made from the archives, once. Without `-q`, it asks first.
  - **The host compiler** is set up once the toolkit is known: the newest GCC, clang or MSVC that
    the toolkit's `host_config.h` accepts (Visual Studio 2022 for CUDA 12.x, when Visual Studio
    2026 is also installed). It is passed to nvcc as `-ccbin`, through the new `host_compiler` flag
    of `setup-compile`.
    - `--use.<tool>.version` still decides.
    - An unsupported compiler set up earlier in the run stops the run, with the option to use.
    - `--with.any_host_compiler` adds `-allow-unsupported-compiler`.
  - **`--with.arch_flags`:** a GPU newer than the toolkit gets PTX, which the driver compiles (it
    got machine code the GPU could not run). A GPU older than the toolkit gets an error, instead of
    code for another GPU.
  - One nvcc cache entry per GPU architecture.
  - **`microsoft.visual-studio`:** a version (cl.exe's, such as `<19.50`) picks the Build Tools
    release to install. A version that no release has installs nothing; before, it installed the
    newest.
- **Agent tasks renamed: `run-claude2` -> `run-claude`, `run-codex2` -> `run-codex`,
  `run-opencode2` -> `run-opencode`**, and the first `run-claude` prototype is removed. The
  tasks keep their UIDs, so references by `alias,UID` (`run-claude2,38be73ffceaa4f67`) keep
  working; commands that name `run-claude2` alone need the new name. Also renamed:
  - the default output files (`run-claude-output.txt`, `run-codex-output.txt`,
    `run-opencode-output.txt`);
  - the `task` field of their statistics;
  - their key in a pipeline's context: a task that reads `local['run-claude2']` reads
    `local['run-claude']` now.

  After pulling, run `cx --reindex`, because task folders moved.
- **xpu on Linux sets up the Intel GPU compute runtime, without root** (`tool/intel-gpu-runtime`, see its
  [README.tech.md](tool/intel-gpu-runtime/README.tech.md)). An Intel GPU computes through a user-space
  runtime the kernel driver does not bring: the OpenCL ICD, the Level Zero driver, the graphics compiler,
  gmmlib and the Level Zero loader. The tool uses the system's when it has one; otherwise it downloads
  Intel's release packages, checks their sha256 and unpacks them into the cMeta cache. The release line
  follows the GPU's PCI id: 26.35 for Gen12 and later (also WSL2), legacy1 24.35 for Gen8-Gen11. The
  result exports `LD_LIBRARY_PATH` and `OCL_ICD_FILENAMES`, so the system's ICD loader adds the Intel GPU
  next to the others. It warns when the user cannot open `/dev/dri/renderD*` (the render group).
  - `target --compute=xpu` sets it up on Linux x86_64 once the Intel GPU is found, so every program run
    on xpu gets the runtime. In WSL2, where lspci sees a virtual adapter, the target asks Windows for
    its GPUs.
  - `test-onnxruntime` lists OpenVINO's devices in a separate process: on Linux the `openvino` package
    and `onnxruntime-openvino` each bring a `libopenvino.so.2541`, and loading both in one process broke
    the OpenVINO EP.
  - Tested on Ubuntu with a Gen12 Iris Xe (the 26.35 line) and a Gen9 HD Graphics 630 (legacy1):
    `test-openvino` and `test-onnxruntime` run on xpu.
- **LLM stacks on CPU, CUDA, Vulkan and Metal: the newest llama.cpp, vLLM 0.30.0, Ollama 0.35.0 and
  PyTorch 2.14.1**, installed or built from source with the same commands on Windows, Linux/WSL2 and
  macOS. The guide is the new [`docs/cmeta-aops/llm-stacks.md`](docs/cmeta-aops/llm-stacks.md).
  - **llama.cpp** (`tool/llama-cpp`, default build 11324): the asset comes from the release's own list
    (`releases/expanded_assets/b<N>`; the builds are prereleases and `/releases/latest` has no
    binaries), for the OS, the CPU and the backend (cpu, cuda, vulkan, rocm, sycl for xpu, openvino,
    metal). CUDA builds are matched to the driver (minor-version compatibility), the `cudart` bundle
    is installed next to them, and the Linux CUDA builds explain that they need glibc 2.38+. The
    version is read from both the new (`version: 0.5.0-dev (build N, ...)`) and the old output.
  - **llama.cpp programs**: `llama-completion` runs the generation (`llama-cli` is now the chat UI).
    The timings in `llama.log` become `perf.json` (result `perf`): prompt and generation tokens per
    second, load and total time, the device used and the layers offloaded to it (the runs pass `-v`,
    as newer builds log them only then), the build and commit, and the CUDA architectures.
    `--compute=cpu` keeps the model on the CPU (`-ngl 0 --device none`).
  - **build-llama-cpp**: Vulkan builds (`GGML_VULKAN`, the loader library from `tool/vulkan-sdk`);
    OpenSSL is optional (the system library, else `LLAMA_OPENSSL=OFF`, or `--compile.boringssl`);
    Ninja, CMake and the compilers reach nested CMake projects (`vulkan-shaders-gen`). The default
    checkout is `b11324`, the build the release tool installs (it was master as of the first clone);
    `--model` and `--prompt` work as in `program/llama-cpp`; on macOS, builds without `metal` leave
    Metal out, so a CPU build opens no GPU.
  - **Vulkan**: `tool/vulkan` lists the devices through the loader itself (ctypes, no SDK and no
    `vulkaninfo`; MoltenVK through portability enumeration). `tool/vulkan-sdk` detects an SDK in
    `$VULKAN_SDK`, the LunarG folders, the distribution or Homebrew. Otherwise it installs the pinned
    LunarG SDK 1.4.363.0 without administrator rights (Linux x86_64: the tarball; Windows: the
    installer in copy-only mode), or uses Homebrew or the distribution packages. `target--vulkan`
    is new, and gcc, g++, clang, clang++ and MSVC now declare `supports_compute: vulkan`.
  - **vLLM**: `tool/pip-vllm` picks the wheel index for the target and driver: PyPI's CUDA 13.0 build
    for driver R580+, the cu129 build for older drivers, and the CPU, ROCm and XPU indexes. It checks
    for Python 3.10–3.14 (3.12 on macOS), and on native Windows it tells you to use WSL2.
    `program/test-vllm` is rewritten (stats JSON, the venv's bin on PATH for FlashInfer's JIT,
    `libnuma` for the CPU through the new `tool/lib-numa`). The new `program/build-vllm` builds from
    source with `VLLM_TARGET_DEVICE`, `CUDA_HOME`, `TORCH_CUDA_ARCH_LIST` from the detected GPU and
    `MAX_JOBS` sized to the RAM.
  - **PyTorch** (`build-pytorch`, default `v2.14.1`): the scikit-build-core build
    (`pip install --no-build-isolation -v .` after `requirements-build.txt`), `TORCH_CUDA_ARCH_LIST`
    from the detected GPUs (without one, CUDA 13 rejects PyTorch's default list), `BUILD_TEST=0`,
    `PYTORCH_BUILD_VERSION` from the tag, `DISTUTILS_USE_SDK=1` on Windows, and
    `CMAKE_POLICY_VERSION_MINIMUM=3.5` (CMake 4 refuses the helper projects NNPACK downloads).
  - **Ollama**: `tool/ollama` installs the pinned portable release into the cMeta cache, with no
    installer, no service and no administrator rights. The Linux `.tar.zst` is unpacked by a Python
    3.14 (uv downloads one) before any `sudo` package is tried. `tool/zstd` is new, and
    `program/test-ollama` runs a private server on its own port and records Ollama's timings and VRAM
    use, and stops the model runners with it (on Windows they outlived the server, holding RAM and VRAM).
  - **Source builds size `MAX_JOBS` to the RAM** (`category/program/api/common_build.py`: 4 GiB per
    CUDA job, 2 GiB per C++ job), because PyTorch's and vLLM's builds start one job per CPU.
- **Targets: selecting, combining and comparing them on one machine**
  ([`task/target/README.tech.md`](task/target/README.tech.md)):
  - `--target` is `--compute` by another name; before, it was ignored and the program ran on the CPU.
    `cx program targets` lists the targets.
  - **Fix: a change of targets in the same build folder builds again.** The targets were read before
    the target task resolved them, so a `--compute=metal` run after a `--compute=cpu` build reused the
    CPU build and its run flags, and ran on the CPU. `cpu,cuda` -> `cuda` now counts as a change too.
  - `--target_tmp=auto`, or `cx config set task --meta.compile_and_run_program.target_tmp=auto`, gives
    every set of targets its own build folder (`tmp-cuda`, `tmp-cpu-cuda`); builds for different
    targets stay side by side.
  - `test-vllm`, `build-vllm` and `build-pytorch` set up Python in a venv of their own, one per set of
    targets (`venv-<targets>`), so the CPU and the CUDA builds of torch never replace each other.
  - Splitting a model across devices:
    - llama.cpp: `--ngl`, `--devices`, `--split_mode`, `--tensor_split`, `--main_gpu` and
      `--threads`. They are set at run time (a reused build brought back the flags of the run that
      compiled it), and `perf.json` records them with the targets.
    - Ollama: `--ngl` (its `num_gpu`).
    - vLLM: `--cpu_offload_gb`, `--tp`, `--dtype`, and `--enforce_eager=0` for CUDA graphs.
  - A llama.cpp release build refuses two GPU targets, since it has one backend. `nvcc` declares
    `supports_compute: vulkan`, so `build-llama-cpp --compute=cuda,vulkan` builds both backends.
  - `README.tech.md` files with every cMeta option: targets (`task/target`), llama.cpp
    (`tool/llama-cpp`), vLLM (`tool/pip-vllm`), Ollama (`tool/ollama`), PyTorch
    (`program/build-pytorch`) and Vulkan (`tool/vulkan`). The programs point to them.
- **The Intel NPU and OpenVINO as targets** (`task/target--npu-intel`, `task/target--openvino`,
  `program/test-openvino`; every option in
  [`program/test-openvino/README.tech.md`](program/test-openvino/README.tech.md)):
  - `npu-intel` finds the NPU without any SDK, by its PCI ID: the PnP `ComputeAccelerator` devices on
    Windows (with the driver version), the `intel_vpu` accel devices on Linux. It records the platform
    (Meteor Lake to Nova Lake) and the NPU generation. `openvino` is the stack target.
  - `test-openvino` runs a matmul and a ReLU on each device the targets name (`npu-intel` -> NPU,
    `xpu` -> GPU, `cpu` -> CPU; `openvino` alone: every device OpenVINO finds). Each device is named
    in `compile_model`, never AUTO, and checked against `EXECUTION_DEVICES`, so a failing device
    cannot pass on the CPU. It records the device's properties, the compile time, the latency and
    the error against NumPy; `--size` and `--batch` choose a bandwidth- or a compute-bound matmul.
  - `program/llama-cpp` accepts `xpu` (the SYCL release), `npu-intel` and `openvino` (the OpenVINO
    release; `npu-intel` sets `GGML_OPENVINO_DEVICE=NPU`). A release has one accelerator backend, now
    counted by backend, so `npu-intel,openvino` is one. Device names with parentheses
    (`Intel(R) Graphics`) are recorded whole.
  - Tested on a Panther Lake laptop: `test-openvino` on the NPU, the Intel iGPU, the NVIDIA GPU
    (OpenVINO's `GPU.1`) and the CPU; llama.cpp on the iGPU with the SYCL release and with the
    Vulkan release (`--devices=Vulkan0`). llama.cpp on the NPU is not tested yet.
- **ONNX Runtime per target** (`tool/pip-onnxruntime`, `program/test-onnxruntime`; see
  [`program/test-onnxruntime/README.tech.md`](program/test-onnxruntime/README.tech.md)):
  - `setup pip onnxruntime` installs the build that fits the targets: `onnxruntime-gpu[cuda,cudnn]`
    for CUDA (CUDA and cuDNN from pip), `onnxruntime-openvino` for the Intel NPU and GPU (with the
    `openvino` release it was built against), `onnxruntime-migraphx` for AMD, else `onnxruntime`.
  - `test-onnxruntime` runs a small ONNX model on each target's execution provider alone, with
    the CPU fallback disabled, and records the provider, latency and error against NumPy
    (`--size`, `--batch`, `--seconds`).
  - `image-classification-onnx` uses one venv per set of targets and the OpenVINO device of the
    target (`npu-intel` -> NPU, `xpu` -> GPU), and warns when its provider is not the active one.
  - `xpu` runs on the Intel GPU only: OpenVINO's GPU plugin also drives NVIDIA GPUs through
    OpenCL, so `test-openvino` and `test-onnxruntime` pick the GPU whose name says Intel, and fail
    when there is none.
  - `install-sys-tool --check_binary=<binary>` skips the install when the binary is on the PATH:
    `target--xpu` no longer runs `sudo apt-get install pciutils` when `lspci` is there.
  - Tested on Windows (the CPU, CUDA, the Intel NPU and GPU) and Ubuntu (the CPU, CUDA; the NPU
    target reports no NPU on machines without one).
- **llama.cpp on Android devices** (`--compute=android-cpu`, over adb; see
  [`tool/llama-cpp/README.tech.md`](tool/llama-cpp/README.tech.md)):
  - `program/llama-cpp` runs llama.cpp's own Android release (`android-arm64`, every CPU variant,
    the best one picked on the device). It is downloaded here and never run here; its build is
    recorded next to it for the version check.
  - `build-llama-cpp` builds with the NDK's CMake toolchain file and the release's settings
    (arm64-v8a, android-28, shared libraries with all CPU variants, no OpenMP, no OpenSSL).
    `--max_jobs=N` limits the parallel compile jobs on any target.
  - `task/setup-run` keeps folders and large files on the device between runs: the binary with
    its libraries in `/data/local/tmp/cmeta-llama-cpp/<variant>/` and the model in
    `/data/local/tmp/cmeta-models/`. They are pushed once, and again only when they change.
  - **Fix:** a program without a binary of its own made `task/setup-run` run
    `rm -rf /data/local/tmp/` on the device, emptying its work folder. That command now runs only
    for a program's own binary.
  - Tested on a Pixel 10 Pro (Android 17): the release and the NDK r29 source build, with several
    thread counts.
- **The Android NDK lists its versions:** `cx tool setup google.android-ndk --status` shows what
  the SDK offers (`sdkmanager --list`), and `--upgrade` installs the newest one side by side. More
  generally, `--upgrade` now installs the newest version of every tool whose install command
  takes a version and whose versions are known, instead of running the pinned install again.
- **Test sessions: a sandbox and a kept log for every test** (`task/test-session`, see its
  [README](task/test-session/README.md)). `cx task run test-session --start --type=<type>` gives a
  sandbox to work in and a record that stays when the sandbox goes, as the folder
  `<YYYYMMDD>/<HHMM>.<type>/` (the session id) of two artifacts of the local repository:
  `tmp::cmeta-aops-test-sessions` (the new `category/tmp`, for disposable folders; `cx tmp prune`)
  and `log::cmeta-aops-test-sessions` (`session.md`, `session.json`, attachments). `--list` filters by
  date, type, status and host; `--migrate` moves the folders of the first version
  (`<CMETA_HOME>/tmp|log/cmeta-tests-*`) there. The
  log records the host, cMeta, the repositories' branch, commit and changed files, and the agent
  (`CMETA_GENERATOR`, the Claude Code session). Notes, results and attached files are added during the
  test. The costs are the wall time, the sandbox size, and the tokens the Claude Code session used
  meanwhile, read from its transcripts (with configured prices, the cost in USD too). Finishing
  removes a sandbox above 1 GiB; `--list` and `--prune` keep the overview. `AGENTS.md` §7.1 makes
  test sessions the rule for every real test.
- **`cx tool setup <tool> --status` and `--upgrade`** - for every tool, with no change to its `_desc.yaml`
  (`task/setup/upgrade.py`). The tool's install **channel** on this OS is derived from its install command
  or hook - winget, Homebrew, the distro package manager (`install_cmd_sudo`), an upstream install script,
  npm, pip, or a release download - and decides which version counts as "latest" and what the upgrade runs:
  - `--status` lists every copy found (the cMeta cache entries `setup` replays first, then the PATH), the
    newest version the channel offers (`winget show --versions`, `brew info`, `apt-cache policy` /
    `dnf info` / `apk policy` / `pacman -Si` / `zypper info`), the newest upstream version (the release
    GitHub marks as latest, read from the `/releases/latest` redirect - not the newest tag, which can be a
    pre-release), the command `--upgrade` would run, and a verdict. It installs nothing and writes nothing;
    Python callers get `result['status']`.
  - `--upgrade` upgrades a detected tool through its channel (`winget upgrade`, `brew upgrade`,
    `apt-get install --only-upgrade`, the install script again, `npm install X@latest`, pip's own update,
    the release download of the newest version into the same cache entry), detects it again and reports
    `before -> after`; a tool that is not installed gets the newest version. Several copies found: the
    usual selection prompt, `-q` takes the newest. The cache entry records the new version and a
    `last_upgrade` entry. `--update` is unchanged (it rebuilds the entry from what is installed).
  - Two optional `_desc.yaml` keys override the derivation: `upgrade_cmd` (per OS) and
    `cmd_get_latest_version` (+ `_regex`, `_uses`). `task/host` gained `upgrade_cmd(_sudo)` and
    `candidate_version_cmd/_regex` per package manager.
  - Also: a `check_params` stop (`--versions`, `--status`) now returns its data to the caller;
    `common_release` names checksum files per version (an in-place upgrade reused the old release's
    checksums) and drops a download whose SHA-256 did not match; `detect` returns every matching copy
    in `detected`.
  - apt refreshes its package lists when an install cannot find the package (a fresh container has
    none), and before an upgrade, since stale lists hold no newer version.
  - Tested: Windows (winget: uv 0.11.1 -> 0.12.21, opencode and git; release: jq 1.7.1 -> 1.8.2 in place),
    Debian and Ubuntu containers as root (apt: git, curl; release: jq), Ubuntu as a user (install script:
    claude; apt status without sudo), macOS arm64 (Homebrew: gh; install script: claude; release: helm).
    Offline unit tests in `tests/cmeta_aops_basic_tests/test_tool_upgrade.py`.
- **Visual Studio: every installation, Build Tools included.** `tool/microsoft.visual-studio` lists
  installations with `vswhere`; before, it searched only `C:` and `D:\Program Files`, and Build Tools
  live under `Program Files (x86)`. `--version` picks one by its `cl.exe` version. `--install` sets up
  the newest Build Tools with the C++ workload through winget (`--with.year=2022` for an older line).
- **Fix: a cached compute target described the machine that created it.** In a `CMETA_HOME` copied or
  shared between machines, WSL with an RTX PRO 1000 (sm_120) got the RTX A500 (sm_86) of another laptop,
  and the vLLM build compiled for 8.6. Now `target--cuda`, `target--rocm` and `target--vulkan` take the
  features of the tool set up in the same call. `target--metal` and `target--xpu` parse the probe that
  runs in each call, and `target--cpu` probes again when its host fingerprint changes. `target--xpu`
  also uses PowerShell CIM instead of `wmic`, which current Windows 11 builds no longer have.
- **Fix: source builds and `test-vllm` use their own Python venv.** On a Linux laptop, `build-pytorch` reused
  the venv `build-vllm` had filled and replaced vLLM's torch 2.13.0 with the 2.14.1 it had built. The
  new torch then failed to import ("undefined symbol: cublasLtGroupedMatrixLayoutCreate"): it was built
  with the CUDA 13.3 toolkit (cuBLAS 13.6), but loaded the pip cuBLAS 13.1 of vLLM's torch. A build
  made before keeps its venv until `--recompile`. The venv of several targets is named with dashes
  (`venv-cpu-cuda`, from the new `{{global.target.cmeta_targets_tag}}`): on Windows, a comma in the
  path split the venv's activation command. Paths with spaces work too now (a Windows user name with a
  space puts one in the default `CMETA_HOME`): `tool/python` quotes the venv's activation script and
  its pip check, and `tool/python-pip` checks Python's plain path rather than the quoted one.
- **Fix: program parameters reach the run-time environment.** `task/setup-run` expands
  `local_vars.run_time_env` with its own parameters, so `{{params.X|default}}` there always gave the
  default: `--model`, `--n`, `--max_len` and `--cpu_kv_cache_gib` of `test-vllm` and `build-vllm`, the
  options of `test-ollama`, and `--repeat` of the milepost codelet. They now read `{{local.params.X}}`,
  where `compile-and-run-program` keeps the program's parameters, and a test checks every program for it.
- **Quiet installs never wait at a sudo password prompt.** With `-q` and a `sudo` that needs a password,
  every `sudo` in an install command runs as `sudo -n`. It fails at once, where an unattended run used
  to hang (15 minutes in one case), and cMeta prints the command to run by hand.
- **Engine fixes:** a failed optional sub-task no longer clobbers the caller's context. `detect()` hooks
  receive `tool_path`/`paths`, and a forced path is checked even when a tool has `find_paths()`.
  CUDA is detected with NVIDIA drivers 610+ (`nvidia-smi` prints `CUDA UMD version`).
- **Fix: `tool/ccache` downloads the right release asset.** The macOS branch left `uarch2` unassigned
  (an `UnboundLocalError` on every Mac) and asked for `ccache-<v>-macos.tar.gz`, which upstream never
  published - the asset is `ccache-<v>-darwin.tar.gz`, one universal binary. Linux asked for `.tar.gz`,
  while upstream publishes `.tar.xz`, since 4.13 as `ccache-<v>-linux-<arch>-{glibc,musl-static}.tar.xz`
  (musl on Alpine); Windows arm64 is `windows-aarch64.zip`. Verified: 4.13.6 installs from its release
  on Windows x86_64, macOS arm64 and Linux x86_64 (Debian container).
- **Fix: `cx tool setup <tool> --versions` lists releases only** for the tools whose regex also accepted
  pre-release or unrelated tags: `kubectl`, `pytorch` and `torch-cpp` (`\b` let `v1.38.0-alpha.0` yield an
  unreleased `1.38.0`), `go` (`rcN`), `codex` (`-alpha`), `openclaw` (`-beta`), `uv` (every tag), `openjdk`
  (`jdk-(.+)` matched the nightly `jdk25u-...-beta` tags), `python` (`3.14.0rc3`, `+freethreaded`),
  `obsidian`, `llvm`/`clang`/`clang-cpp` (`-rc1`, `-init`), and the generic regex of `ccache`, `cmake`,
  `node-js`, `rclone`, `rustc` and `lib-openssl-android`. `--version=<pre-release>` still installs one.
- **Fix: versioned installs that could never work are gone**: `tool/gh` asked Homebrew for `gh@2` /
  `gh2` and `tool/kubectl` for `kubectl@1.37.1` and a snap channel `1.37.1/stable` - no such formulae or
  channel exist. Without the entries task/setup reuses `install_cmd` (current), as `az` already does.

- **Docs: `--use.<storage key>.<param>=<value>`**, which changes any sub-task of a run from the command line,
  however deep it sits: a dependency's version, or a control switch such as `update` of one step.
  - a new section in `docs/cmeta-aops/task-engine.md`, "Changing a dependency anywhere in a pipeline": how it
    works, the storage keys of `setup`, `clone-git-to-cache`, `runner`, compilers and other tasks, and the control
    switches that travel with it;
  - a line in the README;
  - notes in the `add-task` and `add-tool` skills.
- **Tested on 2026-10-01 and 2026-10-02:** llama.cpp (release and source builds), vLLM, Ollama and
  PyTorch on Windows 11, WSL2, Ubuntu and macOS, on the CPU, CUDA, Vulkan and Metal targets each
  machine has, including several targets at once (`--compute=cpu,cuda --ngl=N`, and a
  `cuda,vulkan` build run with `--devices`).

## 0.40.1
- **`task/rclone-to-ssh`: a plain `bisync` now adds `--resilient --recover`** (turn off with `--no-recover`).
  Without these flags, an interrupted run (a dropped link, a killed shell) leaves its listings as `*.lst-err` or
  `*.lst-new`, and every later run aborts with "cannot find prior Path1 or Path2 listings ... Must run --resync
  to recover". One pair stayed broken this way for three days, and the batch never ran the pairs after it. With
  the flags, the next run resumes from the backup listings. The task notes also say how to recover by hand:
  remove a leftover `*.partial` file first, because a resync would copy it across, then run
  `resync ... -- --resync-mode newer`.
- **Fix: `tool/brew` finds Homebrew on macOS when it is not on PATH.** It now searches Homebrew's default
  prefixes (`/opt/homebrew/bin` on Apple silicon, `/usr/local/bin` on Intel). Before, a shell that had not
  run `brew shellenv` (an ssh command, cron, CI) did not see an installed Homebrew, so setting up any tool
  tried to install Homebrew again.
- **Tested 0.40.0 on macOS 27 (arm64):**
  - all 13 release tools install from their pinned release with SHA-256 verified (kwok publishes none), and
    the same functional checks pass as on Windows and Linux;
  - ansible (ping), ansible-lint, yamllint and aiperf work in their uv environments;
  - `scan-git-secrets` passes its history, files-only and baseline scans;
  - `slurm` and `aks-flex-node` explain that they need Linux, WSL or a login node.

## 0.40.0
- **Thirteen new tools installed from their pinned upstream release** (install ladder tier 1), on
  Windows, Linux and macOS, amd64 and arm64 wherever upstream publishes an asset:
  - Kubernetes: `tool/helm` (4.3.0), `tool/kind` (0.33.0), `tool/k3d` (5.9.0), `tool/kwokctl` (0.8.0,
    with the `kwok` binary next to it), `tool/kustomize` (5.8.1), `tool/flux` (2.9.5), and for AKS
    `tool/kubelogin` (0.2.20);
  - infrastructure as code: `tool/terraform` (1.16.4, BUSL-1.1) and `tool/opentofu` (1.12.6, MPL-2.0,
    the `tofu` binary);
  - repository hygiene and scripting: `tool/gitleaks` (8.30.1), `tool/jq` (1.8.2), `tool/yq` (4.53.6),
    `tool/golangci-lint` (2.14.0).

  They share a new helper, `category/tool/api/common_release.py`. Each tool's `api_v1.py` declares only
  where its assets live. The helper then:
  - picks the asset for the OS and CPU;
  - downloads it through `download-file`;
  - verifies its SHA-256 against the checksums upstream publishes (all but kwok, which publishes
    none), in any of three formats: a list, a per-asset file, or yq's multi-hash table;
  - unpacks the binary with Python's zipfile/tarfile, so no tar or unzip binary is needed.

  Pairs with no upstream asset (e.g. kind, k3d and OpenTofu on Windows arm64) print the install help
  instead. Every tool also lists its released versions (`cx tool setup <tool> --versions`). An
  installation already on the PATH is detected and used first.

  **Tests:** each tool installs from its release, checks the SHA-256 and reports the pinned version, on
  Windows and in a `python:3.12` Linux container. Offline checks also pass:
  - `helm create` + `helm template` renders 4 objects;
  - `kustomize build` produces a ConfigMap;
  - `terraform apply` and `tofu apply` output `hello = "world"` with no cloud account;
  - `jq` and `yq` extract values;
  - `gitleaks` finds a fake token and reports it as `REDACTED`.
- **Four new Python tools, each in its own environment:** `tool/ansible` (ansible-core 2.21.4),
  `tool/ansible-lint` (26.9.0), `tool/yamllint` (1.38.0) and `tool/aiperf` (0.13.0, the load
  generator for OpenAI-compatible LLM servers). A new helper, `category/tool/api/common_pyvenv.py`,
  sets up `tool/uv`, creates a virtual environment with a pinned Python (3.12; uv downloads it if
  missing) inside the tool's cache entry, and installs the pinned package. So the system Python and
  other tools' packages are never touched, and aiperf (Python 3.11-3.13) works on a machine whose
  Python is 3.14. Ansible and ansible-lint do not run on Windows (POSIX-only modules), so there they
  stop with a pointer to WSL or a Linux container; yamllint and aiperf work on Windows too.
- **New `tool/slurm` (detect-only):** the Slurm client commands (`sinfo`, `srun`, `sbatch`, `squeue`,
  `scontrol`) of a login node, or of the `slurm-client` package. Every Slurm command reads the cluster
  configuration first, even `sinfo --version`, so the version comes from the cluster when it is
  configured and otherwise from the package that installed the binary (dpkg or rpm). The result
  records `configured: false/true`. Tested in a Linux container with Debian's slurm-client and no
  cluster (version 24.11.5 from dpkg).
- **`tool/kubectl`:** the default version moves from 1.31.0 to **1.37.1**, the latest stable; kubectl
  supports one minor version of skew, so `--version=1.<minor>.<patch>` matches an older cluster.
- **New `task/run-openclaw`:** the OpenClaw sibling of `run-claude2`, `run-codex2` and `run-opencode2`,
  with the same flags (`--prompt`, `--prompt_file`, `--output_file`, `--stats`, `--interactive`/`--i`,
  everything after `--` for openclaw) plus `--agent`, `--session`, `--gateway` and `--dry_run`.
  - **Headless:** one agent turn with `openclaw agent --local --agent main --message <prompt>`. With no
    prompt, or with `--interactive`, it opens `openclaw tui --local` with the prompt as the first message.
  - **Windows:** the npm `.cmd` shim is bypassed and node runs `openclaw.mjs` directly, so cmd.exe never
    parses a prompt (no `&`, `|`, `%` injection).
  - **Provenance:** `CMETA_GENERATOR` records `OpenClaw <version>` with the model and thinking level.
  - **Tested on Windows:** dry runs of the three examples, and a real turn that reaches the model call
    and stops at the missing provider key.
- **New `task/scan-git-secrets`:** gitleaks over a repository's whole history (or, with `--files`, only
  its current files, or a plain folder).
  - **Output:** file, line, rule and commit, never the values (`--redact`, and the secret, match and
    e-mail fields are dropped), plus a value-free `--report`.
  - **Baseline:** `--baseline` accepts earlier findings by fingerprint, from this task's report or a
    native gitleaks one.
  - **Exit code:** 1 when something is found (`--no_fail` to always return 0).
  - **Tested:** on Windows and in a bare `python:3.12-slim` Linux container, on a scratch repository
    whose history holds a removed fake token: the history scan finds it, the files-only scan and a
    scan with the report as baseline are clean.
- **New `tool/aks-flex-node`** (the AKS Flex Node agent, https://github.com/Azure/AKSFlexNode,
  MIT, public preview). On Linux amd64/arm64 it downloads the pinned release archive (default
  `0.2.0`, any release with `--version=`) and verifies its SHA-256 against the release's
  `checksums.txt`. `--build --skip_install` builds it from git in the cMeta cache instead - at
  `v<version>`, or at any tag, branch or commit with `--with.checkout=<ref>` - with `tool/go`,
  stamping version, commit and build time the way upstream's Makefile does (a build of `main`
  reports e.g. `v0.2.1-alpha.1-7-g7f814fb`). The agent and its dependencies are Linux-only, so on
  Windows and macOS the tool says so and points to WSL or a Linux container, where the same `cx`
  commands work. Tested on Windows (the clear refusal) and in a `python:3.12` Linux container
  (release install, build at a tag, build of `main`).
- **`clone-git` gains `filter`, and `clone-git-to-cache` forwards `depth`, `filter` and `fetch`.** `filter`
  is git's partial-clone filter: with `--filter=blob:none` the full history is fetched but file
  contents only for the commits checked out, so a pinned checkout does not download blobs that exist
  only in old history (large files, or anything that should not have been committed) - as long as
  nothing reads them: `git show <old commit>`, `git log -p`, `git blame` and `git cat-file` fetch a
  missing blob on demand (`GIT_NO_LAZY_FETCH=1` refuses). `depth` (shallow clones) was supported by
  `clone-git` but not passed on by the cache wrapper, and neither was `fetch`; together,
  `--depth=1 --fetch="--depth 1 origin <full commit sha>" --checkout=<full commit sha>` gives a pinned
  checkout with no history at all, which still works after the branch moves on.
- **Removed the `test-core-via-ctuning` workflow** (outdated; `test-core` stays)
  and its README badge.
- **Fix: `tool/curl` no longer recurses when curl is missing.** curl is the common install dependency
  of `task/setup` on Linux and macOS, so installing curl itself (on a bare container, for example) set up
  curl again, over and over. `tool/curl` now sets `skip_common_install_uses: True`, as `tool/brew` does.
  In a non-interactive shell, `--install --quiet` installs a tool and such dependencies without asking.

## 0.32.2
- **README: how to update.** The engine and this repository are updated separately - `cx --version`
  (cMeta 0.32.2+) prints the command for the engine's install route (`uv tool upgrade cmeta`,
  `pip install -U cmeta`, ...), and `cx repo pull ctuninglabs@cmeta-aops` updates this repository
  (git pull + reindex); the engine's `docs/installation.md` "Updating cMeta" covers every route.
- **The agent launchers record how the artifacts of a session were made.** `task/run-claude`,
  `task/run-claude2`, `task/run-codex2` and `task/run-opencode2` set `CMETA_GENERATOR` for the agent
  process - `{"method": "agent", "agent": "<agent> <version>", "model": ..., "effort": ...}`, with
  the model and effort as passed after `--` (claude `--model` / `--effort`, else the thinking budget of
  `MAX_THINKING_TOKENS`; codex `-m` / `-c model_reasoning_effort=...`; opencode `--model` /
  `--variant`) - unless a task that runs the agent set it already, so an import task keeps its own
  record. `run-claude`, a pure pipeline so far, gains an `api_v1.py` whose `set_generator` step puts
  the record into the aggregated env, since its `cmd` step builds claude's environment from the host
  snapshot taken at bootstrap. With the engine's `artifact_defaults` / `CMETA_GENERATOR` support,
  every artifact the agent creates through `cx` carries it as `generator`, and every one it updates
  as `last_generator`. Documented in `docs/cmeta-aops/agent-tasks.md`.
- **Fix: `task/enable-long-paths-win` never enabled anything on a stock Windows.** Its
  `enable-long-paths-win.bat` began with a UTF-8 BOM, which `cmd.exe` reads as part of the first command
  under every code page except 65001 (UTF-8) - so on an ordinary English or French install the elevated
  window failed on `'<BOM>reg' is not recognized`, closed at once, and the registry value was never
  written. Every run then asked for administrator rights again and still reported long paths as off; it
  only ever worked on machines with the system-wide UTF-8 code page. The task now starts `reg.exe`
  elevated itself (no batch file, no user path to quote - an unquoted path with a space in the user name
  broke it too), waits for it, and checks the registry rather than `RtlAreLongPathsEnabled`, which
  Windows freezes when a process starts and so could never turn true within the same run. When the
  value is already set in the registry it no longer prompts at all. The warning says up front that an
  administrator prompt is coming and what to do if it does not work (Settings > System > Advanced >
  "Enable long paths" on Windows 11, or the `reg add` command), and the error repeats it with the reason
  (prompt declined, timed out, command failed). The `.bat` is kept, BOM-free, for running by hand.
- **Batch files no longer start with a UTF-8 BOM.** 336 `.bat` test scripts and helpers under `program/`,
  `task/` and `tool/` began with one, which `cmd.exe` reads as part of the first command under every code
  page except 65001 - on an ordinary English or French Windows their first line failed with
  `'<BOM>...' is not recognized`. Nothing else in them was non-ASCII, so they are plain ASCII now and run
  the same under any code page.
- **Tool detection lists each file once on merged-/usr Linux.** On Ubuntu, Debian, Fedora, Arch and
  others `/bin` and `/sbin` (and on some `/usr/sbin`) are symlinks into `/usr`, and all of them are on
  `PATH`, so every candidate was offered two to four times: a fresh Ubuntu listed `/bin/gcc`, `/bin/gcc-13`,
  `/usr/bin/gcc`, `/usr/bin/gcc-13`, ... and the first `cx tool setup git` asked to choose between `/bin/git`
  and `/usr/bin/git`, the same file. `find_path` now skips those three system aliases when the directory
  they point to is searched anyway. Nothing else is resolved: paths that may lead to different versions
  after an update - `/usr/local/cuda` and `/usr/local/cuda-13.0`, `gcc` and `gcc-13` - are still offered
  side by side, and `-q` still takes the default where there is no terminal to ask.
- **winget installs name `--source winget`.** Without it winget also queries the Microsoft Store source,
  and where that fails - `0x8a15005e: The server certificate did not match any of the expected values`,
  typically certificate pinning broken by an HTTPS-inspecting antivirus or proxy - it refuses to install
  a package it has already found in the winget source and asks for `--source`. Every `tool/*` winget
  command and the Windows `install_cmd*` of `task/host` (used by `install-sys-tool`) now pass it, as
  `tool/swiftlang` already did. Two lines that could never have worked are fixed on the way: the
  versioned `tool/tailscale` command said `--Tailscale.Tailscale` instead of `--id=Tailscale.Tailscale`,
  and `tool/microsoft.windows.adk` used `-id`, which winget rejects.
- **The ssh client is now a declared dependency, not a word on the caller's PATH.** `task/rclone-to-ssh`
  built its sftp command as a bare `ssh`, so which binary ran depended on the shell. A Windows host can
  carry several OpenSSH clients - the system one in `System32\OpenSSH`, the MSYS build inside Git, and
  copies bundled with other products - and they disagree on one thing that matters: the Windows build
  refuses a private key whose permissions let other users read it (`UNPROTECTED PRIVATE KEY FILE`, after
  which the key is ignored and authentication fails), while the MSYS build uses it anyway. The result was
  a sync that worked in one shell and failed in another with nothing but rclone's
  `couldn't initialise SFTP: ... unexpected EOF` to go on, which reads like a network or server fault.
  The task now resolves `tool/open-ssh` through `setup`, uses the absolute path, and prints it with its
  version, so the binary in use is visible in the trace instead of being a property of the environment.
  A resolved path containing a space keeps the bare name, because rclone parses `--sftp-ssh` as a
  space-separated list and the value is already quoted; the path is still reported.
- **`tool/open-ssh` detects properly and can install itself.** It gained `extra_paths` (the Windows
  system directory, winget packages, Homebrew), a second version regex, a per-distribution package name
  (`openssh-client` on Debian and Alpine, `openssh-clients` on Fedora, RHEL and SUSE, `openssh` on Arch),
  install commands for the three platforms and help text naming the Windows optional feature. Detection
  is what runs in practice, since the client ships with Windows 10 1809 and later, macOS and nearly
  every Linux.
- **MLPerf Inference v6.1 results and the MLPerf Inference Endpoints benchmark.** `task/get-mlperf-inference-results`
  defaults to the v6.1 round (published 2026-09-15; `--version=6.0` etc. still work) with a test script, plus the
  `clone-git` example scripts for inference v6.1 and training v6.0. Two new tasks read the Endpoints benchmark:
  `task/get-mlperf-endpoints-src` (mlcommons/endpoints, optional tag or branch) and `task/get-mlperf-endpoints-results`
  (`endpoints_results_v<round>`, default 0.7), both thin wrappers over `clone-git-to-cache` like their inference siblings.
- **README rewritten for first-time readers.** A plain opening (what the repository is, the one command,
  where to start: the course, the installer, the catalogues), a "Try it" block that pulls the repository
  from GitHub and runs the first tool, task and program, and one sentence on the Collective Knowledge
  lineage with a link to the framework's history page instead of the lineage paragraph. The status
  warnings, goals and core concepts are unchanged.
- **Fix: `tool/llvm` with a partial version (`--use.llvm.version=22`, `--version=22.1`).** The
  install hook pasted the partial version into the release URL (`llvmorg-22/LLVM-22-Linux-X64.tar.xz`,
  HTTP 404), which failed the *clang++ 22* workflow on every OS. It now resolves a partial version to
  the newest published release that starts with it (from the upstream tags, like `cmd_get_versions`),
  skipping release candidates and a release whose prebuilt asset is not there yet.

## 0.32.1
- **Six generic artifacts moved in from a downstream repository** (same UIDs, so any
  existing `alias,UID` reference keeps resolving): `tool/az` + `task/run-az` (Azure CLI:
  the official prebuilt download on Windows and macOS, the package manager on Linux,
  `az login` with the terminal attached), `tool/opencode` (OpenCode.AI, the third sibling
  of `claude` and `codex`) and the prompt runners `task/run-claude2`, `task/run-codex2`,
  `task/run-opencode2` (headless or interactive; transcript and token statistics recorded
  next to the prompt file). `run-claude2` adds cMeta repositories to the agent's context
  as `--add-dir`: by default its own repository plus the aliases in the new
  `agent_add_repos` key of the local cMeta config
  (`cx config set default --meta.agent_add_repos=alias,alias`, once per machine);
  `--add_repos=<alias,alias>` adds more, `none` adds nothing. These six carry no per-file
  copyright line - the repository licence (Apache-2.0) applies. New guide:
  [`docs/cmeta-aops/agent-tasks.md`](docs/cmeta-aops/agent-tasks.md) (usage, the flags
  the three runners share, which model and reasoning effort to pass to each agent).
- **`tool/obsidian` is a real recipe.** The previous file was a copy of `tool/openclaw`
  with the name changed; Obsidian is now detected on Windows, macOS and Linux with its
  version read from the installed files, and installed with `winget`, `brew --cask` or
  the pinned AppImage (tier 1 of the install ladder on Linux).
- **Every tool, task and program carries a one-line `desc` in its `_cmeta.*`**, shown by
  the cTuning.ai catalogues (tools, tasks, programs) and available to `cx <category> list`
  without scraping `_desc.*` keys.
- **Repository version 0.32.1** (`_cmr.yaml`), released together with cMeta 0.32.1, the
  engine release it was tested with.
- **Fix: `cx tool run <tool> --versions` no longer crashes.** `setup` may stop early
  without producing a command (it only prints the available versions); `tool run` now
  returns that result instead of reading a missing `cmd`.
- **Fix: `download-file` with several URLs (mirrors).** Filenames and MD5 sums are
  matched to URLs by position; with fewer names than URLs every later mirror derives
  its own filename and skips the checksum instead of failing on an out-of-range index.
- **`tool/rclone`: default version pinned in `_desc.yaml`** (`default_version`, bump it
  there), **two download mirrors** (downloads.rclone.org and GitHub releases, walked in
  order by `download-file`), and **package-manager fallbacks** (`apt`/`dnf`/... via
  `install_cmd_sudo`, `winget` on Windows) when the binary download fails.
- **New task `rclone-to-ssh`**: sync / copy / bisync / resync a local directory to a
  plain SSH host with rclone's connection-string remote - no `rclone.conf` entry, no
  stored credentials.
- **`tool/claude`: the Windows installer is run as `.\install.cmd`**, so the command
  works when the current directory is not on PATH.
- **`add-tool` skill rewritten around the install ladder** (prebuilt binary via
  `download-file` -> non-sudo package manager -> sudo package manager), with the
  mirror pattern and `download-file`'s two positional behaviours documented;
  `AGENTS.md` and `CLAUDE.md` carry the same rule plus the git workflow (sign-off,
  dated branches and PR titles).
- **Housekeeping:** `.gitignore` now covers AI-session provenance files
  (`claude-resume-*`, `claude-summary-*`, `codex-*`), the runtime state of a
  `CMETA_HOME` created inside the repo (`index/`, `repos/`, `repos.json`), partial
  downloads (`*.partial`) and the bytecode caches under `task/target` and `task/venv`;
  the docs no longer carry a machine-local path or a LAN address.
- **Documentation: the abstraction the content rests on is now named.** Goals
  gained "Abstractions you can operate" — every tool, library, program, model,
  dataset and workflow here is one artifact that is simple, reusable, live and
  interconnected by `alias,UID`, inspectable down to its inputs and provenance,
  so results can be taken back to first principles and the content is
  [FAIR](https://www.go-fair.org/fair-principles/) by construction rather than by
  extra effort. `llms.txt` carries the same line.
- **Documentation: the purpose is stated consistently with the cMeta framework.**
  The Goals section now names all six aims — the previously missing *scalable* and
  *sustainable* were added — and the agent goal makes the point explicitly: an
  agent is only as useful as the context it can assemble, and here that context is
  already recorded and machine-readable.

## 0.32.0

**First public release, under the Apache License 2.0.**

- **Relicensed the repository from proprietary ("All rights reserved") to
  Apache-2.0**, matching the [cMeta framework](https://github.com/cTuningLabs/cmeta):
  - New `LICENSE` (Apache-2.0) and rewritten `COPYRIGHT`.
  - Copyright headers updated across the artifact collection — `_cmeta.*` metadata
    fields, Python/C/C++/Objective-C++ source headers, workflow and script comments.
    Original copyright years and holders were preserved.
- **New `THIRD-PARTY.md`** — the authoritative record of vendored third-party
  components, replacing the previous three-line `LICENSES` file. It lists each
  component's path, copyright holder and licence, and flags those whose terms are
  **more restrictive than Apache-2.0**:
  - `program/cbench-automotive-susan/` — SUSAN, Crown Copyright (UK DERA):
    research use only, must not be sold; UK Patent 2272285.
  - `program/milepost-codelet-…-susan-codelet-10-1/` — SUSAN-derived MILEPOST codelet.
  - `program/lib-milepost/` — GPL (EU FP6 MILEPOST, released by CAPS Entreprise).
  - `program/lib-polybench/` — Ohio State University Software Distribution License.
  - `program/lib-xopenme/` — BSD and LGPL.
  - `task/test-mojo-life/` — Modular Inc., Apache-2.0 with LLVM Exceptions
    (compatible; listed for attribution).
- **Removed the vendored NVIDIA cuDNN RNN sample**, whose licence prohibits
  redistribution. The affected artifacts (`program/test-rnn-cudnn-blas-nvcc-cuda`,
  `task/test-nvcc-cudnn-rnn`) were moved to a separate private repository.
- **Added community health files** for the public release: `CONTRIBUTING.md` (with
  guidance on vendoring third-party code), the verbatim `DCO` (Developer
  Certificate of Origin 1.1), `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1),
  `MAINTAINERS.md`, `CITATION.cff`, and a self-contained
  `.github/workflows/dco.yml` that checks every pull-request commit is signed off.
- **Hardened `.gitignore`** against cMeta run artifacts (`tmp*/`, `tmp-cmeta-*`,
  `cmeta-task-saved-*`, `_repro_ctx_*`) and author scratch/backup siblings. These
  capture the full environment of the machine that produced them and must not be
  published; a few that had been committed were removed from tracking.
- Moved the `skill` category into this repository from the cMeta engine.
- Documentation and authoring skills (`AGENTS.md`, `CLAUDE.md`,
  `docs/cmeta-aops/`, `.claude/skills/`) updated for the Apache-2.0 licence, the
  third-party carve-outs, and the narrow-reindex guidance.

## Earlier

Development prior to 0.32.0 was not public and is not itemised here. It covered
the `task` workflow engine (API v2), the `tool` and `program` delegators, the
category cache, the compute abstraction (CPU / CUDA / Android / Metal / …), and
the growth of the artifact collection to roughly 115 tasks, 100 tools and 30
programs, plus models and datasets.
