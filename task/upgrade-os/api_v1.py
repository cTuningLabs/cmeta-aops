"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

upgrade-os: bring the operating system's packages (and, when asked, its firmware) up to date with the
commands the OS itself uses, chosen from what the host task detected - the package manager of a Linux
distribution (apt-get, dnf, yum, zypper, pacman, apk, ...), softwareupdate and Homebrew on macOS, winget
(and Windows Update when asked) on Windows - and say whether the OS wants a reboot. plan() is pure and
decides the commands; run() executes them.
"""

import os
import re
import shlex
import sys

from task_c36be4b9314a45e0.api.ctask import InitCTask

# The system package managers: how to refresh the index, upgrade everything, drop what nothing needs any
# more, list what would be upgraded (--check), and how the OS says a reboot is due. Missing keys = no
# such step. {kind} of apt is "upgrade" or "dist-upgrade" (--full); the Dpkg options keep a changed
# configuration file instead of asking about it.
APT = {'update': '{pm} update',
       # a run cut short before (a failed unpack) left packages unconfigured, and apt refuses to go on until dpkg
       # finished them: done first, a no-op otherwise
       'configure': 'env DEBIAN_FRONTEND=noninteractive dpkg --configure -a --force-confdef --force-confold',
       'upgrade': 'env DEBIAN_FRONTEND=noninteractive {pm} -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold {kind}',
       'full': 'dist-upgrade', 'normal': 'upgrade',
       'autoremove': 'env DEBIAN_FRONTEND=noninteractive {pm} -y autoremove',
       'check': 'apt list --upgradable',
       # after a plain upgrade: what apt still lists was kept back - an upgrade that needs a new package (a new kernel)
       # is left to dist-upgrade (--full)
       'kept': 'apt list --upgradable',
       'reboot_file': '/var/run/reboot-required'}
SYSTEM = {
    'apt-get': APT,
    'apt': APT,
    'dnf': {'upgrade': 'dnf -y upgrade --refresh', 'autoremove': 'dnf -y autoremove', 'check': 'dnf check-update',
            'reboot_cmd': 'needs-restarting -r', 'reboot_codes': (1,)},
    'microdnf': {'upgrade': 'microdnf -y upgrade'},
    'tdnf': {'upgrade': 'tdnf -y upgrade', 'check': 'tdnf check-update'},
    'yum': {'upgrade': 'yum -y update', 'autoremove': 'yum -y autoremove', 'check': 'yum check-update',
            'reboot_cmd': 'needs-restarting -r', 'reboot_codes': (1,)},
    'zypper': {'update': 'zypper --non-interactive refresh', 'upgrade': 'zypper --non-interactive update',
               'check': 'zypper list-updates', 'reboot_cmd': 'zypper needs-rebooting', 'reboot_codes': (102,)},
    'pacman': {'upgrade': 'pacman -Syu --noconfirm', 'check': 'pacman -Qu'},
    'apk': {'update': 'apk update', 'upgrade': 'apk upgrade', 'check': 'apk list --upgradable'},
    'xbps-install': {'upgrade': 'xbps-install -Syu -y', 'check': 'xbps-install -Sun'},
}

# The files of packages that something else mounts over (the perf of the WSL kernel over /usr/bin/perf), which no
# package manager can replace: moved aside before the upgrade and back after it, also after a failed one - see
# file-mounts.sh next to this file
FILE_MOUNTS = 'sh ' + shlex.quote(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'file-mounts.sh'))

# macOS: the system (softwareupdate, root) and the user's Homebrew; Windows: the user's apps (winget) and,
# only when asked, Windows Update through the PSWindowsUpdate module (an elevated PowerShell)
MACOS_SYSTEM = {'upgrade': 'softwareupdate -ia', 'check': 'softwareupdate -l', 'sudo': True, 'reboot_text': 'Action: restart'}
BREW = {'update': 'brew update', 'upgrade': 'brew upgrade', 'check': 'brew outdated', 'sudo': False}
WINGET = {'upgrade': 'winget upgrade --all --source winget --accept-source-agreements --accept-package-agreements --disable-interactivity',
          'check': 'winget upgrade --source winget --accept-source-agreements', 'sudo': False}

# Windows Update through PSWindowsUpdate, by windows-update.ps1 next to this file: software updates only, never a
# question nobody can answer (-NonInteractive; TLS 1.2 and the NuGet provider before Install-Module - the stock
# PowerShellGet 1.0.0.1 asked about NuGet and a run waited for good), and the install as SYSTEM in a scheduled task
# of its own - Windows Update installs nothing for a remote session such as ssh (both seen 2026-10-29)
WINDOWS_UPDATE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'windows-update.ps1')
PS_WINDOWS_UPDATE = f'powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{WINDOWS_UPDATE_SCRIPT}"'
WINDOWS_UPDATE = {'upgrade': PS_WINDOWS_UPDATE, 'check': PS_WINDOWS_UPDATE + ' -Check',
                  'sudo': False, 'reboot_cmd': 'powershell -NoProfile -Command "if (Test-Path \'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired\') { exit 1 } else { exit 0 }"', 'reboot_codes': (1,)}

# Firmware: fwupd on Linux (the LVFS: laptops, docks, NVMe, ...); macOS firmware comes with softwareupdate;
# Windows firmware comes through Windows Update (the OEM's channel)
FWUPD = {'update': 'fwupdmgr refresh --force', 'check': 'fwupdmgr get-updates', 'upgrade': 'fwupdmgr update -y', 'sudo': True}

REBOOT = {'linux': 'shutdown -r now', 'darwin': 'shutdown -r now', 'windows': 'shutdown /r /t 5'}

# --release: the next release of the OS, the way the OS does it (2026-12-06: Ubuntu 24.04 -> 26.04 on a testbed's
# node). Ubuntu: everything of this release first (do-release-upgrade refuses otherwise), a reboot first when one
# is due (it refuses that too: "You have not rebooted after updating a package which requires a reboot"), then
# do-release-upgrade without questions. It runs detached in a session of its own (setsid + nohup, its log in
# RELEASE_LOG, its pid and exit code in /run) so that a dropped ssh does not stop it half way; this task waits for it
# on the host - no login per look - and says how it goes; run again while it runs, it follows that run instead of
# starting another one. No reboot by itself: its non-interactive view leaves that to --reboot.
RELEASE_LOG = '/var/log/cmeta-upgrade-os-release.log'
RELEASE_STATE = '/run/cmeta-upgrade-os-release'
RELEASE_UPGRADES = '/etc/update-manager/release-upgrades'
RELEASE_RUN = '''L={log}; S={state}
if [ -f $S.pid ] && kill -0 "$(cat $S.pid)" 2> /dev/null; then
    echo "upgrade-os: a release upgrade runs already (pid $(cat $S.pid), its log: $L) - following it"
else
    rm -f $S.pid $S.rc
    setsid nohup sh -c 'echo $$ > '$S'.pid; do-release-upgrade -f DistUpgradeViewNonInteractive; echo $? > '$S'.rc' > $L 2>&1 < /dev/null &
    n=0; while [ ! -s $S.pid ] && [ $n -lt 30 ]; do sleep 1; n=$((n+1)); done
    echo "upgrade-os: do-release-upgrade runs (pid $(cat $S.pid 2> /dev/null), its log: $L)"
fi
P=$(cat $S.pid 2> /dev/null)
while [ -n "$P" ] && kill -0 "$P" 2> /dev/null; do
    sleep 30; echo "upgrade-os: still upgrading: $(tail -n 1 $L 2> /dev/null | tr -d '\\r' | cut -c1-110)"
done
tail -n 15 $L
R=$(cat $S.rc 2> /dev/null || echo 1); rm -f $S.pid; exit $R'''
RELEASE_NOW = '. /etc/os-release && echo "$PRETTY_NAME"'
RELEASE_MODES = ('lts', 'normal')

# --old_kernels (apt; asked for, never by default): the kernel packages apt can no longer download from any source it
# has - after a release upgrade, those of the previous release - purged, never one of the running kernel (2026-12-10:
# after 24.04 -> 26.04 the old kernel and its headers stayed, its compiler gcc-13 went with the upgrade, and DKMS
# failed on it while it built a driver's module for every kernel with headers, so the driver's package failed). What
# is old is read, not guessed: a versioned linux-* package that apt-cache policy finds only in dpkg's own status.
# Nothing is removed when the running kernel is no package of this system (a kernel from elsewhere boots it: the
# packaged ones may be its way back). It runs before "configure", so that a driver's package left half configured
# by such a failure is configured again without that kernel.
OLD_KERNELS = r'''K=$(uname -r); B=${K%-*}
if ! dpkg-query -W -f='${db:Status-Abbrev}\n' "linux-image-$K" "linux-image-unsigned-$K" 2> /dev/null | grep -q '^ii'; then
    echo "upgrade-os: no kernel removed - the running kernel ($K) is no package of this system, so a packaged one may be the way back"
    exit 0
fi
OLD=""
for p in $(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'linux-*' 2> /dev/null | awk '$1 == "ii" {print $2}' | grep -E '^linux-(image|image-unsigned|headers|modules|modules-extra|main-modules-[a-z0-9]+|tools|cloud-tools)-[0-9]' | grep -v -F -- "-$B"); do
    apt-cache policy "$p" 2> /dev/null | grep -v /var/lib/dpkg/status | grep -qE '^ +[0-9]+ [a-z+]+:' || OLD="$OLD $p"
done
if [ -z "$OLD" ]; then
    echo "upgrade-os: no kernel to remove - every installed kernel package can still be downloaded (the running one: $K)"
    exit 0
fi
echo "upgrade-os: the kernel packages apt can no longer download (a previous release's), never the running kernel's ($K):$OLD"
DEBIAN_FRONTEND=noninteractive apt-get purge -y $OLD'''


def truthy(value):
    return value is True or str(value).strip().lower() in ('true', 'yes', '1', 'on')


def plan(uname, os_extra, system = True, apps = True, firmware = False, windows_update = False, check = False,
         full = False, autoremove = False, root = False, interactive = False, old_kernels = False):
    """
    The steps for this OS, in order: (name, command, needs_sudo, kind) - kind is "system", "apps",
    "firmware", "restore" (runs also after a failed step: the file mounts put back) or "reboot?" (a probe
    whose exit code says a reboot is due; its reboot_codes come along as the fifth element). Nothing runs
    here. --check lists what would be upgraded instead of upgrading. old_kernels (apt): the step "old kernels"
    (OLD_KERNELS) before "configure".
    """
    steps = []
    extra = os_extra or {}

    def add(name, cmd, sudo, kind, codes = None):
        if cmd:
            steps.append((name, cmd, bool(sudo) and not root, kind, codes))

    if uname == 'linux':
        pm = extra.get('package_manager') or ''
        table = SYSTEM.get(pm)
        if system and table:
            kind_word = table.get('full') if full else table.get('normal')
            fmt = lambda c: c.format(pm = pm, kind = kind_word or '')
            if check:
                if table.get('update') and pm in ('apt-get', 'apt'):
                    add('update', fmt(table['update']), True, 'system')      # apt lists only what its index knows
                add('check', fmt(table['check']) if table.get('check') else None, False, 'system')
            else:
                add('update', fmt(table['update']) if table.get('update') else None, True, 'system')
                add('mounts aside', FILE_MOUNTS + ' aside', True, 'system')
                if old_kernels and pm in ('apt-get', 'apt'):
                    add('old kernels', 'sh -c ' + shlex.quote(OLD_KERNELS), True, 'system')
                add('configure', table.get('configure'), True, 'system')
                add('upgrade', fmt(table['upgrade']), True, 'system')
                if not full and table.get('kept'):
                    add('kept back?', fmt(table['kept']), False, 'kept?')
                if autoremove:
                    add('autoremove', fmt(table['autoremove']) if table.get('autoremove') else None, True, 'system')
                add('mounts back', FILE_MOUNTS + ' back', True, 'restore')       # also after a failed upgrade
                if table.get('reboot_file'):
                    add('reboot?', f'test -f {table["reboot_file"]}', False, 'reboot?', (0,))
                elif table.get('reboot_cmd'):
                    add('reboot?', table['reboot_cmd'], False, 'reboot?', table.get('reboot_codes', (1,)))
        elif system and not table:
            add('system', None, False, 'system')
        if apps and extra.get('brew_present'):
            add('brew check' if check else 'brew upgrade', BREW['check'] if check else BREW['update'] + ' && ' + BREW['upgrade'], False, 'apps')
        if firmware:
            add('firmware refresh', FWUPD['update'], True, 'firmware')
            add('firmware check' if check else 'firmware update', FWUPD['check'] if check else FWUPD['upgrade'], True, 'firmware')
    elif uname == 'darwin':
        if system:
            add('system check' if check else 'system upgrade', MACOS_SYSTEM['check'] if check else MACOS_SYSTEM['upgrade'],
                not check, 'system')
            if not check:
                # a macOS update that softwareupdate -ia only prepared is still listed, with "Action: restart" (asked
                # before brew: a failed brew upgrade stops the run)
                add('reboot?', MACOS_SYSTEM['check'], False, 'reboot?', MACOS_SYSTEM['reboot_text'])
        if apps:
            add('brew check' if check else 'brew upgrade', BREW['check'] if check else BREW['update'] + ' && ' + BREW['upgrade'], False, 'apps')
        # firmware: part of softwareupdate on a Mac
    elif uname == 'windows':
        if apps:
            add('apps check' if check else 'apps upgrade', WINGET['check'] if check else WINGET['upgrade'], False, 'apps')
        if system and windows_update:
            add('windows update check' if check else 'windows update', WINDOWS_UPDATE['check'] if check else WINDOWS_UPDATE['upgrade'],
                False, 'system')
            if not check:
                add('reboot?', WINDOWS_UPDATE['reboot_cmd'], False, 'reboot?', WINDOWS_UPDATE['reboot_codes'])
        # firmware: through Windows Update, the OEM's channel
    return steps


def plan_release(os_extra, mode = 'lts', root = False, old_kernels = False):
    """
    The steps of --release (the next release of the OS), in the format of plan(): (name, command, needs_sudo, kind,
    codes). mode: "lts" (from an LTS, the next LTS - the default of an LTS) or "normal" (the next release, whatever it
    is). -> (steps, None) or ([], why not). Ubuntu only for now: its own do-release-upgrade. old_kernels: the step
    "old kernels" before "configure" - ahead of "release?", so that the run after the reboot into the new release
    (which is offered nothing more) still removes the previous release's kernels.
    """
    extra = os_extra or {}
    os_id = str(extra.get('id') or '').lower()
    pm = extra.get('package_manager') or ''
    if mode not in RELEASE_MODES:
        return [], f'--release={mode}: lts (the next LTS, the default) or normal (the next release)'
    if os_id != 'ubuntu' or pm not in ('apt-get', 'apt'):
        return [], (f'--release: Ubuntu only for now (do-release-upgrade); this is {os_id or "an OS"} '
                    f'({pm or "no package manager known"}) - not built')
    steps = []

    def add(name, cmd, sudo, kind, codes = None):
        steps.append((name, cmd, bool(sudo) and not root, kind, codes))

    add('release before', RELEASE_NOW, False, 'release-now')
    add('update', APT['update'].format(pm = pm), True, 'system')
    add('mounts aside', FILE_MOUNTS + ' aside', True, 'system')
    if old_kernels:
        add('old kernels', 'sh -c ' + shlex.quote(OLD_KERNELS), True, 'system')
    add('configure', APT['configure'], True, 'system')
    add('upgrade', APT['upgrade'].format(pm = pm, kind = APT['full']), True, 'system')
    add('reboot first?', f'test -f {APT["reboot_file"]}', False, 'reboot-first?', (0,))
    add('upgrader', f'env DEBIAN_FRONTEND=noninteractive {pm} install -y -q ubuntu-release-upgrader-core', True, 'system')
    add('prompt', f"sed -i 's/^Prompt=.*/Prompt={mode}/' {RELEASE_UPGRADES}", True, 'system')
    add('release?', 'do-release-upgrade -c', False, 'release?')
    add('release upgrade', 'sh -c ' + shlex.quote(RELEASE_RUN.format(log = RELEASE_LOG, state = RELEASE_STATE)), True, 'release')
    add('mounts back', FILE_MOUNTS + ' back', True, 'restore')       # also after a stop or a failed step
    add('release after', RELEASE_NOW, False, 'release-now')
    add('reboot?', f'test -f {APT["reboot_file"]}', False, 'reboot?', (0,))
    return steps, None


def with_sudo(cmd, needs_sudo, interactive):
    """sudo in front of a system command: "-n" (never a hidden prompt) unless the run is interactive."""
    if not needs_sudo:
        return cmd
    return ('sudo ' if interactive else 'sudo -n ') + cmd


def pending(name, stdout, package_manager = None):
    """
    What a check step found, from its standard output: (count, items, what) - items are named only where they are
    few and telling (the macOS updates); None for a check this task does not read. The final line of the run carries
    it, so that "cx host upgrade --check" says how much is pending (it shows only the last lines of the output).
    """
    import re
    lines = [x.strip() for x in (stdout or '').splitlines() if x.strip()]
    if name == 'check' and package_manager in ('apt-get', 'apt'):
        return len([x for x in lines if 'upgradable from' in x]), [], 'packages'
    if name == 'system check':
        labels = [x.split('Label:', 1)[1].strip() for x in lines if x.startswith('* Label:')]
        return len(labels), labels, 'macOS updates'
    if name == 'brew check':
        return len([x for x in lines if not x.startswith(('==>', 'Warning', 'Error'))]), [], 'brew packages'
    if name == 'apps check':
        m = re.search(r'(\d+) upgrades? available', stdout or '')
        return (int(m.group(1)) if m else 0), [], 'winget apps'
    if name == 'windows update check':
        return len([x for x in lines if re.search(r'\bKB\d{6,8}\b', x)]), [], 'Windows updates'
    return None


def kept_back(stdout):
    """The packages apt still lists as upgradable after its upgrade (apt list --upgradable): those it kept back."""
    return [x.strip().split('/', 1)[0] for x in (stdout or '').splitlines() if 'upgradable from' in x]


class CTask(InitCTask):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def run(self,
            ctx: dict,
            system: bool = True,            # the OS packages (apt, dnf, ..., softwareupdate; Windows Update only with --windows_update)
            apps: bool = True,              # the user's package manager: Homebrew, winget
            firmware: bool = False,         # the firmware too (fwupd on Linux; macOS and Windows have it in their system updates)
            windows_update: bool = False,   # Windows: also Windows Update (needs an elevated shell and the PSWindowsUpdate module)
            check: bool = False,            # only list what would be upgraded, upgrade nothing
            full: bool = False,             # apt: dist-upgrade instead of upgrade (new dependencies, kernel packages)
            autoremove: bool = False,       # drop the packages nothing needs any more (apt, dnf, yum)
            reboot: bool = False,           # reboot at the end when the OS says it is due (shutdown -r now)
            release: str = None,            # the next release of the OS instead (Ubuntu: do-release-upgrade): --release = the next LTS, --release=normal the next one
            old_kernels: bool = False,      # apt: first purge the kernel packages apt can no longer download (a previous release's), never the running kernel's
            dry_run: bool = False,          # print the commands, run nothing
            ignore_errors: bool = False,    # go on after a failed step (the result still says which failed)
            timeout: int = None,            # seconds per command
            env: dict = None,
            **misc,
    ):
        """
        Upgrade the OS (and its firmware when asked) with its own commands, from what the host task
        detected; the OS packages need root: sudo without a prompt (sudo -n) unless the run is
        interactive (a terminal, not -q), where sudo may ask once.

            cx task run upgrade-os                         # the OS packages, and brew / winget apps
            cx task run upgrade-os --check                 # what would be upgraded (no root needed where the OS allows)
            cx task run upgrade-os --firmware --autoremove --reboot
            cx task run upgrade-os --dry_run
            cx task run upgrade-os --release --reboot      # Ubuntu: the next LTS (24.04 -> 26.04), then a reboot
            cx task run upgrade-os --release --old_kernels # ... run again after that reboot: the previous release's
                                                           # kernels go, before a driver's module is built (DKMS)

        Returns: os, package_manager, steps [{name, cmd, returncode}], reboot_required, and return 1
        when a step failed (unless --ignore_errors); --release also release_before / release_after, and
        reboot_first when a reboot was due before the release could be upgraded.
        """
        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        host = ctx['tasks']['global']['host']
        uname = host['os']['uname']
        extra = dict(host.get('os_extra') or {})
        if uname != 'windows':
            import shutil
            extra['brew_present'] = shutil.which('brew') is not None
        root = uname != 'windows' and hasattr(os, 'geteuid') and os.geteuid() == 0
        interactive = (not quiet) and sys.stdin.isatty()

        # the engine hands CLI booleans over as strings
        system, apps, firmware = truthy(system), truthy(apps), truthy(firmware)
        windows_update, check, full = truthy(windows_update), truthy(check), truthy(full)
        autoremove, reboot, dry_run, ignore_errors = truthy(autoremove), truthy(reboot), truthy(dry_run), truthy(ignore_errors)
        old_kernels = truthy(old_kernels)

        # --old_kernels is asked for: where it cannot be done the run says so instead of upgrading without it
        if old_kernels:
            pm = extra.get('package_manager') or ''
            if uname != 'linux' or pm not in ('apt-get', 'apt'):
                return {'return': 1, 'error': f'upgrade-os --old_kernels: apt only for now (Debian, Ubuntu), not '
                                              f'{extra.get("id") or uname}' + (f' ({pm})' if pm else '')}
            if check:
                return {'return': 1, 'error': 'upgrade-os --old_kernels: not with --check (it removes packages)'}
            if not system:
                return {'return': 1, 'error': 'upgrade-os --old_kernels: not with --system=no (it is a step of the system packages)'}

        if release not in (None, '', False) and str(release).strip().lower() not in ('false', 'no', 'off', '0'):
            mode = 'lts' if release is True or str(release).strip().lower() in ('true', 'yes', 'on', '1', 'lts') \
                else str(release).strip().lower()
            if uname != 'linux':
                return {'return': 1, 'error': f'upgrade-os --release: Ubuntu only for now (do-release-upgrade), not {uname}'}
            if check:
                return {'return': 1, 'error': 'upgrade-os --release: not with --check (do-release-upgrade -c is its own check)'}
            steps, why = plan_release(extra, mode, root = root, old_kernels = old_kernels)
            if why:
                return {'return': 1, 'error': 'upgrade-os ' + why}
        else:
            release = None
            steps = plan(uname, extra, system = system, apps = apps, firmware = firmware, windows_update = windows_update,
                         check = check, full = full, autoremove = autoremove, root = root, interactive = interactive,
                         old_kernels = old_kernels)
        label = f"{extra.get('id') or uname}" + (f" ({extra.get('package_manager')})" if extra.get('package_manager') else '')
        result = {'return': 0, 'os': extra.get('id') or uname, 'uname': uname, 'package_manager': extra.get('package_manager'),
                  'steps': [], 'reboot_required': None, 'check': check, 'dry_run': dry_run}

        if not steps:
            if con:
                print(f'upgrade-os: nothing to do on {label} - no package manager this task knows' +
                      (' (Windows Update: --windows_update)' if uname == 'windows' and system else ''))
            return result

        if con and (dry_run or verbose):
            print(f'upgrade-os on {label}:')
            for name, cmd, needs_sudo, kind, codes in steps:
                print(f'  {name:18} {with_sudo(cmd, needs_sudo, interactive)}')
            if dry_run:
                result['steps'] = [{'name': n, 'cmd': with_sudo(c, s, interactive), 'returncode': None} for n, c, s, k, codes in steps]
                return result

        failed = []
        stopped = False
        for name, cmd, needs_sudo, kind, codes in steps:
            # after a failed step only what puts things back runs (and after "no new release is offered" nothing)
            if stopped and kind != 'restore':
                continue
            line = with_sudo(cmd, needs_sudo, interactive)
            if con:
                print('')
                print(f'=== upgrade-os: {name}: {line}')
                sys.stdout.flush()              # keep the header ahead of the command's own output in a pipe
            # a check is captured, then printed, so that what it found can be counted
            counted = check and kind != 'reboot?'
            probe = kind in ('reboot?', 'kept?', 'reboot-first?', 'release?', 'release-now')
            rr = self.cm.utils.sys.run(line, capture_output = probe or counted or not con,
                                       con = con and not probe and not counted,
                                       verbose = verbose, print_cmd = False, fail_on_error = False, timeout = timeout,
                                       env = env, logger = self.logger)
            rc = rr.get('returncode', 0)
            result['steps'].append({'name': name, 'cmd': line, 'returncode': rc})
            if counted:
                if con:
                    for text in (rr.get('stdout'), rr.get('stderr')):
                        if (text or '').strip():
                            print(text.rstrip())
                found = pending(name, rr.get('stdout'), extra.get('package_manager'))
                if found is not None:
                    result.setdefault('pending', {})[name] = {'count': found[0], 'items': found[1], 'what': found[2]}
            if kind == 'kept?':
                # what the upgrade left: a probe, never a failure of the run
                names = kept_back(rr.get('stdout')) if rc == 0 else []
                if names:
                    result['kept_back'] = names
                    if con:
                        print(f'upgrade-os: {len(names)} package(s) kept back - they need a new package (a new kernel, say), '
                              f'which only --full (apt dist-upgrade) installs: ' + ', '.join(names[:12]) +
                              (' ...' if len(names) > 12 else ''))
                continue
            if kind == 'release-now':
                result['release_before' if 'release_before' not in result else 'release_after'] = (rr.get('stdout') or '').strip()
                if con:
                    print(f"upgrade-os: {(rr.get('stdout') or '').strip()}")
                continue
            if kind == 'reboot-first?':
                if rc == 0:
                    # do-release-upgrade refuses before this reboot: the steps stop here (the file mounts go back), the
                    # reboot follows with --reboot, then the same command again
                    result['reboot_first'] = True
                    stopped = True
                continue
            if kind == 'release?':
                said = ((rr.get('stdout') or '') + (rr.get('stderr') or '')).strip()
                m = re.search(r"New release '([^']+)' available", said)
                if not m:
                    result['release_offered'] = None
                    if con:
                        print(f'upgrade-os --release: no new release is offered ({said.splitlines()[-1] if said else "nothing said"})')
                    stopped = True
                    continue
                result['release_offered'] = m.group(1)
                if con:
                    print(f'upgrade-os --release: {m.group(1)} is offered - upgrading (about 10-20 minutes)')
                continue
            if kind == 'reboot?':
                # an exit code that says so, or a text in the output (macOS: an update still waiting for its restart)
                if isinstance(codes, str):
                    result['reboot_required'] = codes in (rr.get('stdout') or '') + (rr.get('stderr') or '')
                else:
                    result['reboot_required'] = rc in (codes or (1,))
                continue
            if rc != 0:
                if name == 'check' and extra.get('package_manager') in ('dnf', 'yum', 'tdnf') and rc == 100:
                    result['steps'][-1]['note'] = 'updates available'      # dnf/yum check-update: 100 = updates are available
                    continue
                if kind == 'firmware' and rc == 2:
                    result['steps'][-1]['note'] = 'nothing to do'          # fwupdmgr: 2 = no updates available
                    continue
                if check and name == 'update':
                    if con:                     # --check without root: list from the index as it is
                        print(f'upgrade-os: the index refresh failed (exit code {rc}: no passwordless sudo?) - listing from the current index')
                    continue
                failed.append(name)
                if con:
                    err = (rr.get('stderr') or '').strip().splitlines()
                    print(f'upgrade-os: {name} failed (exit code {rc})' + (f': {err[-1]}' if err else '') +
                          (' - sudo needs a password here: run it in a terminal, or add a NOPASSWD rule' if needs_sudo and rc == 1 and not interactive else ''))
                if not ignore_errors:
                    stopped = True

        if con:
            done = [s['name'] for s in result['steps'] if s['name'] not in ('reboot?', 'kept back?', 'mounts aside', 'mounts back',
                                                                            'release before', 'release after', 'reboot first?', 'release?')
                    and (s['returncode'] == 0 or s.get('note'))]
            text = f'upgrade-os: {label}: ' + (', '.join(done) + ' ok' if done else 'nothing ran')
            if failed:
                text += f'; FAILED: {", ".join(failed)}'
            found = [', '.join(p['items']) if p['items'] else f"{p['count']} {p['what'][:-1] if p['count'] == 1 else p['what']}"
                     for p in (result.get('pending') or {}).values()]
            if found:
                text += '; pending: ' + ', '.join(found)
            if result.get('kept_back'):
                text += f"; kept back: {len(result['kept_back'])} (--full installs them)"
            if release and result.get('release_after'):
                text += f"; now {result['release_after']} (was {result.get('release_before') or '?'})"
            if result['reboot_required'] is True:
                text += '; a reboot is required'
            elif result['reboot_required'] is False:
                text += '; no reboot required'
            if uname == 'darwin' and result['reboot_required'] and not check:
                # a plain reboot can leave a prepared macOS update pending; softwareupdate installs it at a restart
                # it starts itself, and on Apple silicon only with the volume owner's password
                print('')
                print('upgrade-os: a macOS update waits for its restart - run in a terminal on the Mac: '
                      'sudo softwareupdate -i -a -R --user <owner> (Apple silicon asks the owner\'s password)')
            print('')
            print(text)

        if failed and not ignore_errors:
            result['return'] = 1
            result['error'] = f'upgrade-os: {", ".join(failed)} failed on {label}'
            return result

        if result.get('reboot_first'):
            text = ('upgrade-os --release: a reboot is due first (a package of this release, a new kernel, asks for it) - '
                    'do-release-upgrade refuses before it; ' +
                    ('rebooting now: run the same command again when the host is back' if reboot else
                     'reboot (cx host restart <host>, or --reboot), then run the same command again'))
            result['next'] = text
            if con:
                print(text)
            if reboot:
                self.cm.utils.sys.run(with_sudo(REBOOT[uname], True, interactive), capture_output = True, con = False,
                                      fail_on_error = False, logger = self.logger)
                result['rebooting'] = True
            return result

        if reboot and result['reboot_required'] and not check:
            line = with_sudo(REBOOT[uname], uname != 'windows', interactive)
            if con:
                print(f'upgrade-os: rebooting ({line})')
            self.cm.utils.sys.run(line, capture_output = True, con = False, fail_on_error = False, logger = self.logger)
            result['rebooting'] = True
        return result
