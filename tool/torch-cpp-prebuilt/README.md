# torch-cpp-prebuilt — PyTorch's prebuilt LibTorch

`cx tool setup torch-cpp-prebuilt` gives LibTorch, the PyTorch C++ distribution, from PyTorch's
prebuilt archives at <https://download.pytorch.org/libtorch/> instead of a local build: the archive
of a release for this system, CPU and build is downloaded into the cMeta cache, checked against the
SHA-256 pinned in `api_v1.py` and unpacked. [`tool/torch-cpp`](../torch-cpp/) uses it with
`--with.build=prebuilt`, and so do programs such as
[`test-nmm-torch-cpp`](../../program/test-nmm-torch-cpp/README.md)
(`--setup_torch_cpp.build=prebuilt`).

```bash
cx tool setup torch-cpp-prebuilt                         # the CPU build (macOS: CPU and MPS)
cx tool setup torch-cpp-prebuilt --with.compute=cuda     # the CUDA build for this machine's GPUs
cx tool setup torch-cpp-prebuilt --with.variant=cu126    # a given build
cx tool setup torch-cpp-prebuilt --version=2.7.1         # an older release with pinned archives

cx tool setup torch-cpp --with.build=prebuilt            # the same through tool/torch-cpp
```

## Builds

| System | Builds of 2.16.0 (the default) | Builds of 2.15.0 | Builds of 2.14.1 | Builds of 2.7.1 |
|---|---|---|---|---|
| Linux x86_64 | `cpu`, `cu132`, `cu134`, `cu135`, `rocm10.1`, `rocm10.2` | `cpu`, `cu132`, `cu134`, `rocm7.14`, `rocm10.0` | `cpu`, `cu126`, `cu130`, `cu132`, `rocm7.2` | `cpu`, `cu118`, `cu126`, `cu128`, `rocm6.3` |
| Windows x64 | `cpu`, `cu132`, `cu134`, `cu135` | `cpu`, `cu132`, `cu134` | `cpu`, `cu126`, `cu130`, `cu132` | `cpu`, `cu118`, `cu126`, `cu128` |
| Windows ARM64 | `cpu` | `cpu` | `cpu` | `cpu` |
| macOS arm64 | `cpu` (with MPS, for Apple GPUs) | `cpu` (with MPS) | `cpu` (with MPS) | `cpu` (with MPS) |

Other systems (Linux on ARM), versions and backends (XPU) have no pinned archive: the setup says so,
and `tool/torch-cpp` builds LibTorch from source for them. Since 2.8 the Linux archives have the C++11
ABI only, and their names no longer say `cxx11-abi`.

**The CUDA build** for `--with.compute=cuda` is the newest one that has code for every GPU of the
machine (their compute capability, from `tool/cuda`) and whose CUDA version the NVIDIA driver
supports; with an older driver of the same CUDA major version, a build is still chosen (CUDA's minor
version compatibility). The architectures each build has code for are listed in `api_v1.py`
(`CUDA_BUILDS`), read with `cuobjdump --list-elf` from its CUDA library; code for compute capability
X.y also runs on X.z for z >= y. For example, the CUDA 13 builds of 2.14.1 have no code for Maxwell,
Pascal and Volta GPUs (compute capability 5.x to 7.0), so those take cu126 - and 2.15.0 and 2.16.0 have no
build for them at all (`--version=2.14.1`) -, and cu128 is the only 2.7.1
build with code for Blackwell GPUs (compute capability 10.0 and 12.0). The archives bring the CUDA
run-time libraries they need; only the driver must be installed - except the Windows archives from 2.16 on.

**The Windows CUDA archives from 2.16 on** hold LibTorch's own DLLs only (2.16.0+cu134: 1.09 GB, where
2.15.0+cu134 was 4.27 GB with cuBLAS, cuFFT, cuSOLVER, cuSPARSE, nvrtc, CUPTI and cuDNN). The DLL names carry the
CUDA minor version (CUPTI's `cupti64_2026.3.1.dll` is CUDA 13.4's alone), so the setup takes the CUDA toolkit of
the build's own version (`cu134`: 13.4) through `tool/nvcc` with those libraries - from NVIDIA's archives into
the cMeta cache when the machine has no such toolkit - and cuDNN through `tool/lib-cudnn`, each in a run of its
own; it checks that every CUDA DLL LibTorch imports is there (read from the DLLs' import tables) and adds their
folders to the run time library paths. `cuda_libs_apart` in `_desc.yaml` names the first release per system.

Each build has a cache entry of its own (`with.variant` is part of its cache identity).

## Through tool/torch-cpp

With `--with.build=prebuilt`, `tool/torch-cpp` sets up this tool and points to its library. That
setup of `tool/torch-cpp` is not cached: its cache entries are those of source builds, and an entry
marked "prebuilt" would also match the requests without `--with.build` (a cMeta cache entry matches
every request whose parameters it contains). The archive itself is cached here.

## Adding a release

1. Find the archives of the release at <https://download.pytorch.org/libtorch/cpu/> (and `cu126/`,
   `cu130/`, `rocm7.2/`, ...).
2. Add their file names and SHA-256 digests to `ARCHIVES` in `api_v1.py`: PyTorch publishes no
   checksums, so take them from the downloaded archives.
3. Add the CUDA builds to `CUDA_BUILDS` with their architectures (`cuobjdump --list-elf` of
   `lib/libtorch_cuda.so` and `lib/torch_cuda.dll`; the `a` variants, such as `sm_90a`, run only on
   their own architecture and are left out).
4. Read the zip directory of each Windows CUDA archive: when it no longer carries the CUDA libraries, see
   `cuda_libs_apart` in `_desc.yaml` (2.16 was the first such release).
5. Optionally make it the `default_version` in `_desc.yaml`.
