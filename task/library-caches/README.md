# library-caches

The GPU libraries a run uses keep compiled kernels in cache folders of the home by default: flashinfer, Triton,
PyTorch's compiler (TorchInductor), vLLM and CUDA's JIT. On a machine whose home is a shared network file system - an
HPC cluster or a testbed with a shared home - those files of one node fill a shared disk, and two nodes write the same
files at once. This task points each library's variable at a folder of a cMeta cache entry, or of the temporary
folder, for the steps after it.

```bash
cx task run library-caches                     # set the variables for the steps after it (in a pipeline: "uses:")
cx task run library-caches --place=tmp         # in a folder of this user in the machine's temporary folder
cx task run library-caches show                # each library, its variable, its folder and its size
cx task run library-caches clean               # empty the folders this task set (asks; --yes or -q: no question)
```

## Where the caches go: `--place`

| Place | The folders |
|---|---|
| `auto` (the default) | the cache entry of this task, or the temporary folder when cMeta's home is on a network file system |
| `cmeta` | the cache entry `task--library-caches` of this task: listed and removed with `cx cache` |
| `tmp` | `<the temporary folder>/cmeta-library-caches-<user>` |
| `home` | nothing set: each library keeps its own default |

`auto` reads the file system of cMeta's home: from `/proc/mounts` on Linux, from `mount` on macOS, from the drive
type on Windows (a UNC path or a network drive). The network file systems are listed in `_desc.yaml`
(`network_file_systems`). When the file system cannot be read, `auto` takes the cache entry and says so. The answer
of every run has `place`, `root` and `why`.

## The libraries and their variables

They are data in `_desc.yaml` (`libraries`): a library more is an entry more there.

| Library | Variables | Folder under the place |
|---|---|---|
| flashinfer | `FLASHINFER_WORKSPACE_BASE`, `FLASHINFER_CACHE_DIR` | `flashinfer`, `flashinfer/cache` |
| Triton | `TRITON_CACHE_DIR` | `triton` |
| TorchInductor | `TORCHINDUCTOR_CACHE_DIR` | `torchinductor` |
| vLLM | `VLLM_CACHE_ROOT` | `vllm` |
| CUDA | `CUDA_CACHE_PATH` | `cuda` |

A variable that is already set in the environment of the run is replaced for the steps after this task. With
`--place=home` nothing is replaced.

## In a pipeline

The variables reach the steps after it through the run's environment (the engine's aggregated env):

```yaml
uses:
  - task: library-caches,49deaf0918e1483a
    place: '{{params.library_caches|auto}}'
```

## Clean

`clean` empties the folders this task names under the place's root, and keeps the folders themselves. It never
removes anything outside that root, and never the root itself. It asks first. With `--yes` or `-q` it does not ask;
without a person at the console it refuses and says to add `--yes`.

## Not done yet

- A host or testbed artifact cannot name its place yet: `--place` is given by the caller.
- `show` with `--place=home` does not list the libraries' own default folders: they differ by version and system, and
  are not guessed.
