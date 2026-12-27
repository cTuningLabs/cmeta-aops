# upgrade-os — the OS packages and firmware, with the OS's own commands

`cx task run upgrade-os` brings the operating system's packages up to date the way the OS does it,
chosen from what cMeta's host task already detected: the package manager of a Linux distribution,
`softwareupdate` and Homebrew on macOS, `winget` on Windows. It then says whether the OS wants a
reboot. Firmware is a switch (`--firmware`: fwupd on Linux; macOS and Windows deliver firmware through
their system updates).

```bash
cx task run upgrade-os                           # the OS packages, then brew / winget apps
cx task run upgrade-os --check                   # only list what would be upgraded
cx task run upgrade-os --firmware                # also the firmware (fwupd on Linux)
cx task run upgrade-os --full --autoremove       # apt: dist-upgrade, then drop what nothing needs
cx task run upgrade-os --reboot                  # reboot at the end when the OS asks for it
cx task run upgrade-os --dry_run                 # print the commands, run nothing
cx task run upgrade-os --release --reboot        # Ubuntu: the next LTS (24.04 -> 26.04), then the reboot it asks for
cx task run upgrade-os --release --old_kernels   # again after that reboot: the previous release's kernels purged
cx task run upgrade-os --release --remove_dkms   # a driver's DKMS package goes first; install the driver after it
```

## What runs where

| OS | system (`--system`, default on) | apps (`--apps`, default on) | `--firmware` | reboot due? |
|---|---|---|---|---|
| Debian, Ubuntu (apt-get / apt) | `update`, `-y upgrade` (`--full`: `dist-upgrade`), `--autoremove` | Homebrew on Linux when present | `fwupdmgr refresh --force`, `fwupdmgr update -y` | `/var/run/reboot-required` |
| Fedora, RHEL (dnf / yum) | `dnf -y upgrade --refresh`, `--autoremove` | the same | the same | `needs-restarting -r` |
| openSUSE (zypper) | `refresh`, `--non-interactive update` | the same | the same | `zypper needs-rebooting` |
| Arch (pacman), Alpine (apk), Void (xbps) | `pacman -Syu --noconfirm`, `apk update` + `apk upgrade`, `xbps-install -Syu -y` | the same | the same | - |
| macOS | `softwareupdate -ia` (root) | `brew update && brew upgrade` | in the system updates | an update still listed by `softwareupdate -l` with `Action: restart` |
| Windows | Windows Update only with `--windows_update`: software updates, no drivers (`windows-update.ps1`, PSWindowsUpdate, elevated) | `winget upgrade --all` | through Windows Update | the `RebootRequired` registry key |

A plain apt `upgrade` installs no new package, so an upgrade that needs one - a new kernel above all - is kept back:
after it the task asks apt what is still upgradable (`apt list --upgradable`, no root), names those packages and puts
them into its last line (`kept back: <n> (--full installs them)`, which `cx host upgrade` shows) and its result
(`kept_back`); `--full` (`dist-upgrade`) installs them.

On Linux the upgrade is wrapped by `file-mounts.sh` (root): a file of a package that something else
mounts over cannot be replaced by any package manager - WSL mounts its kernel's `perf` read-only over
the `/usr/bin/perf` of `linux-tools-common`, and dpkg stopped with "Invalid cross-device link" and
dozens of packages left unconfigured. Such mounts (regular files under `/usr`, `/bin`, `/sbin`, `/lib*`,
`/opt`, owned by a package; never `/etc`) are bound to a place under `/run/cmeta-upgrade-os` and
unmounted before the upgrade, and mounted back after it - also after a failed one. With apt,
`dpkg --configure -a` runs first, so that a run cut short before is finished instead of refused.

`--check` runs the listing of each row instead (`apt list --upgradable`, `dnf check-update`,
`softwareupdate -l`, `brew outdated`, `winget upgrade`, `fwupdmgr get-updates`), which needs no root
except apt's index refresh. The verdict line carries what the listings found (`upgrade-os: ... pending:
12 packages`, or `pending: macOS 27.2-26B123, 3 brew packages` - the macOS updates by name), since
`cx host upgrade --check` shows only the last lines of each host.

## The next release: --release

`--release` (Ubuntu only for now) upgrades to the next release with Ubuntu's own `do-release-upgrade`
instead of upgrading the packages of this one: `--release` (or `--release=lts`) the next LTS, as an LTS
offers it (24.04 -> 26.04 once 26.04.1 is out), `--release=normal` the next release whatever it is. The
steps:

1. the release before (`/etc/os-release`), then this release up to date (`update`, `dpkg --configure -a`,
   `dist-upgrade`) - `do-release-upgrade` refuses otherwise;
2. a reboot due after that (`/var/run/reboot-required`, a new kernel say) stops the run here, since
   `do-release-upgrade` refuses before it too: with `--reboot` the host reboots - then run the same
   command again;
3. `ubuntu-release-upgrader-core` and its `Prompt=` set, then `do-release-upgrade -c`: no new release
   offered = nothing upgraded, said, not a failure;
4. `do-release-upgrade -f DistUpgradeViewNonInteractive` in a session of its own (`setsid nohup`; its log
   in `/var/log/cmeta-upgrade-os-release.log`, its pid and exit code in `/run`), so that a dropped ssh
   does not stop it half way; the task waits for it on the host and prints a line every 30 s - run again
   while it runs, it follows that run instead of starting another one;
5. the release after, and the reboot it asks for with `--reboot` (the non-interactive upgrader reboots
   nothing itself); a release upgrade that ends well but leaves the release as it was is a failure, with
   its log named.

A release usually takes more than one run: when the update of this release installs a new kernel, step 2
stops the first run, and the release itself comes with the run after the reboot. A run says where it is:
`release_done` is true only when the release read after the upgrade differs from the one before, and
`next` says what to do when it is not.

It takes 15-30 minutes on a server (the upgrade itself 10-20). Never with `--check`; other systems are
refused with what is built.

**On Jetson Linux** (NVIDIA's L4T on a Jetson: `/etc/nv_tegra_release`) `--release` never runs
`do-release-upgrade`: NVIDIA disables it there. It follows NVIDIA's own way to a newer release of the same
major (the Jetson Linux Developer Guide, "Updating a Jetson Device"):

1. the release before (`Jetson Linux R32.5.1`, from `/etc/nv_tegra_release`);
2. the newest release of this major that NVIDIA's apt server publishes, asked one by one (r32.6, r32.7, ...
   until one is not there; r32.7 is the last of R32). None newer = nothing upgraded, said, not a failure; the
   server not answering = an error, never "none";
3. `jetson-upgrade.sh <release>`, detached and followed like `do-release-upgrade`: the two deb lines of
   `nvidia-l4t-apt-source.list` changed (the file before kept in `/var/backups`), `apt update`, NVIDIA's
   packages with NVIDIA's configuration files, then `dist-upgrade` keeping this machine's;
4. the release after; a changed release asks for a reboot (`--reboot` does it).

A newer major (R32 to R35 or R36) is a new image written to the board, never apt. NVIDIA does not recommend its
packages over the air before 32.3.1: such a release is refused. The result adds `release_before`, `release_offered`, `release_after`, and
`reboot_first` when step 2 stopped the run, and `release_done`.

## The previous release's kernels: --old_kernels

A release upgrade leaves the previous release's kernel and its headers installed, while the compiler that
built them goes with the upgrade (24.04's gcc-13 after 24.04 -> 26.04). DKMS builds a driver's module for
every kernel whose headers are installed, fails on that one, and the driver's package fails with it.
`--old_kernels` (apt only, asked for, never by default) adds the step `old kernels` before `configure`: the
versioned kernel packages (`linux-image-*`, `-headers-*`, `-modules-*`, `-tools-*`, ...) that apt can no
longer download from any source it has - found only in dpkg's own status by `apt-cache policy`, after the
step `update` - are purged with `apt-get purge -y`, never a package of the running kernel. Nothing is
removed when the running kernel is no package of this system. With `--release`, run the same command again
after the reboot into the new release (the step comes before `release?`, so a run that is offered no
further release still does it), then build the driver. Never with `--check`; other systems are refused.

## Kernel modules built by DKMS: the probe, the diagnosis, --remove_dkms

An out-of-tree kernel module - a GPU driver's `amdgpu-dkms` or `nvidia-dkms`, say - is built again by DKMS
for every new kernel, inside that kernel package's own post-installation script. A module that does not
build for the new kernel fails the kernel's package (`Bad return status for module build`, dpkg error 1),
and with it the whole upgrade - also the update of this release that comes before a release upgrade.

With apt, every upgrade reads what DKMS has before it starts (the step `dkms?`, no root, never a failure):
the modules, their versions, the packages they come from, the kernels they are installed for; the result
has them as `dkms`, and a run in a terminal names them. After a failed step, the step `dkms why?` reads it
again and says which module is not installed for a kernel whose headers are there, the last DKMS build log
(`/var/lib/dkms/<module>/<version>/build/make.log`) with its last errors, and the next step: the result
adds `dkms_missing`, `dkms_make_log` and `next`, and its error ends with the module and the kernel.

`--remove_dkms` (apt only, asked for, never by default) adds the step `remove dkms` before `old kernels`
and `configure`: the packages that own a DKMS module's sources (`/usr/src/<module>-<version>`) are removed
with `apt-get remove -y`, so that no module build can stop a new kernel's package; a kernel left half
configured by such a build is then configured without the module. A module added to DKMS by hand is said
and left. What was removed is in the result (`dkms_removed`) and kept on the host in
`/var/lib/cmeta-upgrade-os/dkms-removed`. Install the driver again after the upgrade, with its own tool:
its version for the new release builds the module for the new kernel. Never with `--check`; other
systems are refused.

## Root and sudo

The system steps run with `sudo -n` (never a hidden prompt) unless the run is interactive (a terminal
and not `-q`), where `sudo` may ask once. Without passwordless sudo a non-interactive run says so and
stops - over ssh, add a `NOPASSWD` rule for the user, or run it in a terminal on the machine. A root
shell needs no sudo. Windows needs an elevated shell only for `--windows_update`.

Windows Update installs nothing for a remote logon, and an ssh session is one ("Access is denied"; the
search works): `windows-update.ps1` installs as SYSTEM in a scheduled task of its own, which it registers,
starts, waits for, prints the log of and removes - the same from a local shell. It installs the
PSWindowsUpdate module (and the NuGet provider) when missing, without a question.

## On a fleet

A fleet command can run this task on each host through its shell (`cx task run upgrade-os -q
[--firmware] [--check]`), read the `upgrade-os:` verdict line and reboot the hosts that ask for it.
A run in a terminal ends with one more line, `upgrade-os state: {...}` (JSON): whether it failed and
which steps, the kernel it ran on, the releases before and after, `release_done`, `reboot_first`,
`reboot_required`, the count of kept-back packages, the DKMS modules missing or removed.

`cx host upgrade <host> --engine- --system [--release] [--old_kernels] [--remove_dkms] --complete --yes`
reads that line: while a run asks for a reboot, the host is rebooted (as `cx host restart`) and the same
command runs again, until a run asks for none. It never loops: a failed run stops it (nothing is tried
again - that run's diagnosis says what to do), a reboot after which the run asks for the same reboot on
the same kernel and release stops it, and `--rounds` (5) bounds the runs. Kept-back packages are said,
never a reason for another run. Never on the machine that runs it, never with `--check`.

```bash
cx host upgrade lab-node --engine- --system --release --remove_dkms --complete --yes   # the next LTS, to the end
cx host upgrade lab-node --engine- --system --full --complete --rounds=2 --yes          # this release and its reboot
```

## Result

`os`, `package_manager`, `steps` (`name`, `cmd`, `returncode`), `reboot_required` (`true`, `false`,
or `null` when the OS does not say), and `return 1` with the names of the failed steps unless
`--ignore_errors`. With apt also `dkms` (before the upgrade), `dkms_removed` (`--remove_dkms`) and, after
a failed step, `dkms_missing`, `dkms_make_log` and `next`. Nothing is cached: every run is a real run.
