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
   nothing itself).

It takes 15-30 minutes on a server (the upgrade itself 10-20). Never with `--check`; other systems are
refused with what is built. The result adds `release_before`, `release_offered`, `release_after`, and
`reboot_first` when step 2 stopped the run.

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

## Result

`os`, `package_manager`, `steps` (`name`, `cmd`, `returncode`), `reboot_required` (`true`, `false`,
or `null` when the OS does not say), and `return 1` with the names of the failed steps unless
`--ignore_errors`. Nothing is cached: every run is a real run.
