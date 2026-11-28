# tools `unrar` and `rar`

RARLAB's command-line UnRAR and RAR for cMeta: an installed copy is found first (PATH, and on Windows the folders
of WinRAR), else RARLAB's package of this system goes into the tool's own cache entry - nothing goes into the
system and no package manager is asked.

```
cx tool setup unrar                  # found (PATH, WinRAR's folder), else RARLAB's package into the cache
cx tool setup rar                    # the same for rar
cx tool run unrar -q --con- -- l archive.rar
cx tool setup unrar --install        # cMeta's own copy even when one is installed (into the cache only)
```

- **UnRAR is freeware**: listing, testing and extracting RAR archives - what most front ends need (Midnight
  Commander's `urar` takes `unrar` first, else `rar`).
- **RAR is shareware** (a trial; a licence key of RARLAB unlocks it). cMeta downloads it from RARLAB as RARLAB
  publishes it; its licence is RARLAB's (`license.txt` / `License.txt` beside the binary in the cache entry).
- **An installed WinRAR is used as it is**: `rar`, `unrar` and `winrar` find `Rar.exe`, `UnRAR.exe` and `WinRAR.exe`
  on PATH or in `C:\Program Files\WinRAR` (and `(x86)`). Its folder, its licence key and its settings are never
  written to; a setup that finds it records the path only.

## What is installed where

| System | RARLAB's file | Into `<cache entry>/content` |
|---|---|---|
| Linux x64 | `rarlinux-x64-<version>.tar.gz` | `rar/` with `rar`, `unrar`, the licence and the docs |
| macOS arm64 / x64 | `rarmacos-arm-<version>.tar.gz` / `rarmacos-x64-<version>.tar.gz` | the same |
| Windows x64 | `winrar-x64-<version>.exe` (the WinRAR package; never run) | `UnRAR.exe`, `Rar.exe`, `License.txt`, taken out by 7-Zip (tool `7z`) |
| Linux arm64 and others | none from RARLAB | `unrar`: the distribution's package (`install_cmd`, sudo); `rar`: none |

RARLAB publishes no checksums. The SHA-256 of each file of a version was recorded when the version was pinned and
is checked at every install (block `release:` of tool/rar's `_desc.yaml` - tool/unrar takes the package, the
version and the pins from there: one place for both). A new version: `default_version` and its four pins in that
block; `cx tool check-updates rar` reads the newest version from RARLAB's download page. Another version once:
`cx tool setup rar --version=X.Y --with.sha256=<SHA-256 of the file of this system>`.

The unversioned `unrarw64.exe` of RARLAB's extras page is not used: it follows the newest beta, so it cannot be
pinned.
