# llama.cpp in cMeta: release builds, source builds, runs and every option

Three artifacts work together:

| Artifact | Does |
|---|---|
| `tool/llama-cpp` | detects or installs a release build of llama.cpp (the binaries GitHub publishes) |
| `program/llama-cpp` | runs a release build once and records llama.cpp's timings |
| `program/build-llama-cpp` | builds llama.cpp from source for the targets, then runs it the same way |

Targets are chosen with `--compute` (or `--target`); see [task/target/README.tech.md](../../task/target/README.tech.md).

## Release builds: tool/llama-cpp

```bash
cx tool setup llama-cpp                          # the release for the host: cpu (metal on macOS)
cx tool setup llama-cpp --with.compute=cuda      # the CUDA build
cx tool setup llama-cpp --version=11324          # a given build (default: 13368, the stable release 1.2.0)
cx tool setup llama-cpp --version=1.0.0          # a stable release by its name: the build it names (12359)
cx tool setup llama-cpp --versions               # the published builds
cx tool setup llama-cpp --status | --upgrade     # newest build available / install it
```

- A version is a build number, what `llama-cli --version` prints. A stable release (`1.1.0`, `v1.1.0`) is the
  name of a build: llama.cpp publishes it without binaries, with a file `nightly-tag.txt` that names the build
  which has them, at the same commit. The tool lists the stable releases with their builds (`releases` in its
  `_desc.yaml`) and reads that file for one it does not list.
- The asset comes from the release's own list, for the OS, the CPU and the backend.
- The backend follows the targets: `cuda`, `vulkan`, `rocm`, `xpu` (SYCL), `openvino` or
  `metal`; `cpu` otherwise.
- CUDA builds are matched to the driver: the newest CUDA build the driver can run, through
  CUDA's minor-version compatibility. The `cudart` bundle is installed next to the binaries.
- The Linux CUDA builds need glibc 2.38 or newer (Ubuntu 24.04+); older systems get an error
  that says so.
- `--with.ver=12.4` picks another CUDA build than the newest, for example for an old driver.
- `--with.backend=<backend>` forces a backend.
- One release build has one GPU backend. Two GPU targets (`--compute=cuda,vulkan`) are refused:
  build from source with both.
- Each target list is its own cache entry: the CPU, CUDA and Vulkan builds stay installed side
  by side.

## Running a release build: program/llama-cpp

```bash
cx program run llama-cpp --compute=cuda --n=64 --seed=12345
cx program run llama-cpp --compute=cpu,cuda --ngl=12          # 12 layers on the GPU, the rest on the CPU
cx program run llama-cpp --compute=vulkan --model=my.gguf --prompt=prompt.txt
cx program run llama-cpp --compute=cuda --setup_llama_cpp.version=11300 --setup_llama_cpp.with.ver=12.4
```

| Option | Default | llama.cpp flag |
|---|---|---|
| `--n` | 500 | `-n`: tokens to generate |
| `--temp` | 0.7 | `--temp` |
| `--c` | 4096 | `-c`: context size |
| `--seed` | 12345 | `--seed` |
| `--model=<file.gguf>` | model category (tag `gguf`: Qwen2.5-0.5B-Instruct Q4_K_M) | `-m` |
| `--prompt=<file>` | dataset category (tags `prompt,txt,llm`) | `-f` |
| `--ngl=N` | all layers (none with `--compute=cpu`) | `-ngl`: layers offloaded to the GPU |
| `--devices=CUDA0,Vulkan0` | all GPUs (none with `--compute=cpu`) | `--device` |
| `--split_mode=layer\|row\|none` | layer | `-sm` |
| `--tensor_split=3,1` | even | `-ts` |
| `--main_gpu=N` | 0 | `-mg` |
| `--threads=N` | llama.cpp's choice | `-t` |
| `--log_flags=` | `-v` | logging; `-v` is what makes newer builds log the device used |
| `--run_flags="..."` | | any other llama.cpp flags |
| `--setup_llama_cpp.<param>=` | | passes a setup parameter to tool/llama-cpp (`version`, `with.ver`, `with.backend`) |

The run uses `llama-completion` (`llama-cli` became an interactive chat UI) with the model's
chat template and a single turn.

### Results

- `response` is the generated text (`output.txt`).
- `perf` comes from `perf.json`, parsed from `llama.log`:
  - `prompt_tokens_per_second`, `generation_tokens_per_second`, `timings` (load, prompt eval,
    eval, sampling, total);
  - `devices` (what llama.cpp used, e.g. `CUDA0 (NVIDIA RTX A500 Laptop GPU)`) and
    `gpu_layers` (`{"offloaded": 25, "total": 25}`);
  - `targets` and `settings` (the options above);
  - `build` and `commit`, `threads`, `cuda_archs` (the CUDA architectures of the build) and
    `system_info` (the CPU features).

## Building from source: program/build-llama-cpp

```bash
cx program run build-llama-cpp --compute=cuda                     # b13368 (as the release), for the detected GPU
cx program run build-llama-cpp --checkout=v1.0.0                  # a stable release: its git tag
cx program run build-llama-cpp --compute=cuda,vulkan --target_tmp=auto
cx program run build-llama-cpp --compute=cuda,vulkan --target_tmp=auto --devices=Vulkan0
cx program run build-llama-cpp --compute=metal --checkout=b11400 --compile.d.GGML_METAL_EMBED_LIBRARY=OFF
```

- `--checkout=<tag|branch|commit>`: the default is `b11324`, the same build as the release
  tool's, so a release and a source build compare out of the box.
- One `GGML_<BACKEND>=ON` for each target. On macOS Metal is turned off for builds without
  `metal`, so a CPU build opens no GPU.
- CUDA builds compile for the detected GPU.
- Vulkan builds take the headers, `glslc` and the loader library from `tool/vulkan-sdk`.
- CMake and Ninja are cMeta tools, and the compiler is chosen for the targets.
- `--compile.d.<VAR>=<value>` passes a CMake variable (`-D<VAR>=<value>`).
- `--compile.boringssl` builds BoringSSL along, as the releases do. Without it the system
  OpenSSL is used if found, else `LLAMA_OPENSSL=OFF`.
- `--compile.static`, `--compile.debug_info` and `--compile.strict_compute` (turns the backends
  not listed off) are also accepted.
- `--recompile` builds again; `--clean` starts from an empty build folder. A build is also
  redone when the targets change in the same folder. `--target_tmp=auto` keeps one folder per
  set of targets.
- The run takes the same options and gives the same results as `program/llama-cpp`.

## Android devices: --compute=android-cpu

```bash
cx program run llama-cpp --compute=android-cpu --threads=6           # llama.cpp's Android release
cx program run build-llama-cpp --compute=android-cpu --max_jobs=4    # built here with the NDK
cx program run llama-cpp --compute=android-cpu --use.llama-cpp.with.backend=snapdragon   # Qualcomm's build
```

- The device is reached over adb (`task/target--android-cpu`); with several devices connected,
  the target asks which one.
- **Release:** llama.cpp's own Android build (`llama-b11324-bin-android-arm64.tar.gz`), with every
  CPU variant; the best one is picked on the device at run time. It is downloaded here, never
  run here, and its build number is recorded next to it.
- **The Snapdragon release** (`--use.llama-cpp.with.backend=snapdragon`, `llama-b<N>-bin-android-arm64-snapdragon.tar.gz`):
  the CPU, OpenCL for the Adreno GPU and the Hexagon NPU, for Qualcomm devices. Its binaries are in `bin/` and its
  libraries in `lib/`; both go into one folder on the device, and `ADSP_LIBRARY_PATH` names it for the Hexagon
  libraries (`libggml-htp-v73.so` ... `v85`: one per Hexagon version). It needs the device's `libOpenCL.so`: on a
  device without one it does not start ("library libOpenCL.so not found"), so take the CPU release there.
- **Which entry a request takes:** a backend named is part of the cache entry (`with.backend`), so the Snapdragon
  release and the CPU one are two entries; a request that names no backend takes the CPU release (or a source build),
  never the Snapdragon one.
- **Source build:** the NDK's CMake toolchain file (`tool/google.android-ndk`) with the release's
  settings. That means `ANDROID_ABI=arm64-v8a` and `ANDROID_PLATFORM=android-28`
  (`--android_abi`, `--android_api`), shared libraries with `GGML_BACKEND_DL` and
  `GGML_CPU_ALL_VARIANTS`, no OpenMP and no OpenSSL. `--max_jobs=N` limits the parallel
  compile jobs (Ninja starts the CPU count plus 2).
- **On the device:**
  - the run binary and its libraries go to `/data/local/tmp/cmeta-llama-cpp/<variant>/`
    (`release-b11324-cpu`, `release-b11324-snapdragon`, `source-b11324-<build folder>`);
  - the model goes to `/data/local/tmp/cmeta-models/`;
  - both are pushed once, and again only when they change, so a run takes seconds after the
    first one;
  - the prompt, `output.txt` and `llama.log` go to `/data/local/tmp`, as for the other Android
    programs; `llama.log` is pulled back and `perf.json` is made from it here.
- **Threads:** phones mix big and little cores, and the little ones can slow the others down:
  compare `--threads` values below the core count (the big cores alone, for example).

## Recipes

- **Release against source build:** run both, alternating, on an idle machine.
  `cx program run llama-cpp --compute=cuda` and
  `cx program run build-llama-cpp --compute=cuda --target_tmp=tmp-build-cuda`, three rounds
  each.
- **Partial offload:** `--compute=cpu,cuda --ngl=N` for N from 0 to the layer count (25 for
  the 0.5B model). `perf.gpu_layers` confirms the split.
- **Two GPUs, or CUDA against Vulkan on one GPU:** build with `--compute=cuda,vulkan`, then run
  with `--devices=CUDA0`, `--devices=Vulkan0`, or both.
- **First runs:** the first Vulkan run on a machine also compiles the shaders. Discard it or
  repeat it.

Results of the test fleet: [docs/cmeta-aops/llm-stacks.md](../../docs/cmeta-aops/llm-stacks.md).
