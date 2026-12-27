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

# --release on Jetson Linux (NVIDIA's L4T on a Jetson: /etc/nv_tegra_release). NVIDIA disables do-release-upgrade there
# ("The do-release-upgrade command is disabled because Jetson Linux does not officially support release 20.04", the
# Jetson Linux Developer Guide R32.7, "Updating a Jetson Device", read 2026-12-25) - its "prompt" step would even turn it
# on again. NVIDIA's way to a newer release of the same major is its apt server: the newest release of this major that
# the server publishes (asked file by file: r32.6, r32.7, ... until one is not there - for R32, r32.7 since 2021),
# written into the apt source, then apt update and dist-upgrade with NVIDIA's configuration files, then a reboot
# (jetson-upgrade.sh, detached and followed like do-release-upgrade). A newer major (R32 -> R35) is a new image written
# to the board, never apt. NVIDIA does not recommend its packages over the air before release 32.3.1.
JETSON_RELEASE_FILE = '/etc/nv_tegra_release'
JETSON_SOURCE = '/etc/apt/sources.list.d/nvidia-l4t-apt-source.list'
JETSON_APT_RELEASE = 'https://repo.download.nvidia.com/jetson/common/dists/{branch}/Release'
JETSON_UPGRADE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'jetson-upgrade.sh')
JETSON_NOW = r"sed -n 's/^# R\([0-9]*\) (release), REVISION: \([0-9.]*\),.*/Jetson Linux R\1.\2/p' " + JETSON_RELEASE_FILE
JETSON_OLDEST = (32, 3, 1)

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

# DKMS (apt): an out-of-tree kernel module (a GPU driver's amdgpu-dkms, nvidia-dkms, ...) is built again by DKMS for
# every new kernel, in that kernel package's own post-installation script, so a module that cannot build for it fails
# the kernel's package and the whole upgrade (2026-12-11: a GPU driver's DKMS package and a newer kernel of the same
# release - "Bad return status for module build", dpkg error 1 - and the release upgrade after it never came).
# The probe says which modules DKMS has, from which package, for which kernels they are installed, which kernels have
# headers (DKMS builds for those), and the newest build log; it is read before the upgrade (said, never a failure) and
# after a failed step (why it failed). A plain sh script: nothing when DKMS is not there.
DKMS_PROBE = r'''command -v dkms > /dev/null 2>&1 || exit 0
dkms status 2> /dev/null | sed 's/^/@@STATUS /'
for d in /usr/src/*/dkms.conf; do
    [ -f "$d" ] || continue; s=${d%/dkms.conf}
    echo "@@SRC ${s#/usr/src/} $(dpkg -S "$s" 2> /dev/null | head -n 1 | cut -d: -f1 | tr ',' ' ')"
done
for b in /lib/modules/*/build; do [ -e "$b" ] && k=${b%/build} && echo "@@HEADERS ${k#/lib/modules/}"; done
echo "@@RUNNING $(uname -r)"
L=$(ls -t /var/lib/dkms/*/*/build/make.log 2> /dev/null | head -n 1)
if [ -n "$L" ]; then echo "@@MAKELOG $L"; grep -E '(error|Error)[: ]' "$L" | tail -n 3 | cut -c1-200 | sed 's/^/@@ERROR /'; fi
exit 0'''

# --remove_dkms (apt; asked for, never by default): the packages that bring DKMS modules removed before the upgrade, so
# that no module build can stop a new kernel's package - what was done by hand before the release upgrades of
# 2026-12-10 and 2026-12-11 (apt-get remove amdgpu-dkms). The driver comes back after the upgrade with its own tool,
# whose version for the new release builds its module for the new kernel. Only packages are removed: a module added to
# DKMS by hand is said and left. What was removed is said (@@REMOVED, read into the result) and kept in REMOVED_DKMS on
# the host, so that it is known after the reboot too. Before "configure": a kernel left half configured by such a build
# is configured again without the module.
REMOVED_DKMS = '/var/lib/cmeta-upgrade-os/dkms-removed'
REMOVE_DKMS = r'''P=""
for d in /usr/src/*/dkms.conf; do
    [ -f "$d" ] || continue; s=${d%/dkms.conf}
    ps=$(dpkg -S "$s" 2> /dev/null | head -n 1 | cut -d: -f1 | tr ',' ' ')
    if [ -z "$ps" ]; then echo "upgrade-os: the DKMS module in $s is no package - left (dkms remove it by hand if it stops the upgrade)"; continue; fi
    for p in $ps; do case " $P " in *" $p "*) ;; *) P="$P $p";; esac; done
done
if [ -z "$P" ]; then echo "upgrade-os: no package of a DKMS module to remove"; exit 0; fi
echo "upgrade-os: the packages of DKMS modules go before the upgrade, so that no module build stops a new kernel (install the driver again after it):$P"
DEBIAN_FRONTEND=noninteractive apt-get remove -y $P || exit $?
mkdir -p ''' + os.path.dirname(REMOVED_DKMS) + ''' && echo "$(date -u +%Y-%m-%dT%H:%M:%SZ)$P" >> ''' + REMOVED_DKMS + '''
echo "@@REMOVED$P"'''


def dkms_modules(stdout):
    """
    What DKMS_PROBE printed -> {'modules': [{module, version, package, installed, built, missing}], 'headers',
    'running', 'make_log', 'errors'}. installed / built: the kernels for which DKMS has the module so; missing: the
    kernels with headers (those DKMS builds for) for which it is not installed - a failed build, or none tried. Both
    forms of "dkms status" are read: "name/version, kernel, arch: state" (DKMS 3) and "name, version, kernel, arch:
    state" (DKMS 2); a module that is only added has no kernel. Nothing is guessed: a folder of /usr/src that DKMS does
    not list is not a module here.
    """
    mods, src, headers, running, make_log, errors = {}, {}, [], '', '', []
    for line in (stdout or '').splitlines():
        tag, _, rest = line.strip().partition(' ')
        rest = rest.strip()
        if tag == '@@STATUS':
            m = re.match(r'^([^,/\s]+)\s*[/,]\s*([^,:]+?)(?:,\s*([^,:]+?))?(?:,\s*([^,:]+?))?:\s*(\S+)', rest)
            if not m:
                continue
            name, version, kernel, arch, state = m.groups()
            mod = mods.setdefault((name, version), {'module': name, 'version': version, 'installed': [], 'built': []})
            if kernel and state.startswith('installed') and kernel not in mod['installed']:
                mod['installed'].append(kernel)
            elif kernel and state.startswith('built') and kernel not in mod['built']:
                mod['built'].append(kernel)
        elif tag == '@@SRC':
            folder, _, packages = rest.partition(' ')
            src[folder] = packages.strip()
        elif tag == '@@HEADERS' and rest and rest not in headers:
            headers.append(rest)
        elif tag == '@@RUNNING':
            running = rest
        elif tag == '@@MAKELOG':
            make_log = rest
        elif tag == '@@ERROR' and rest:
            errors.append(rest)
    modules = []
    for (name, version), mod in mods.items():
        mod['package'] = src.get(f'{name}-{version}', '')
        mod['missing'] = [k for k in headers if k not in mod['installed']]
        modules.append(mod)
    return {'modules': modules, 'headers': headers, 'running': running, 'make_log': make_log, 'errors': errors}


def dkms_said(found, failed = False):
    """
    The lines that say what DKMS_PROBE found: before an upgrade, which modules will be built again for a new kernel
    (and the way round a module that cannot be); after a failed step, the modules not installed for a kernel whose
    headers are there, the last build's log and errors, and what to run next. [] when there is nothing to say.
    """
    modules = (found or {}).get('modules') or []
    if not modules:
        return []
    def label(m):
        return f"{m['module']} {m['version']}" + (f" (package {m['package']})" if m['package'] else ' (no package: added by hand)')
    if not failed:
        return ['upgrade-os: DKMS builds these modules again for every new kernel, and one that cannot be built stops that '
                'kernel\'s package and the upgrade (--remove_dkms takes their packages out first): ' +
                '; '.join(label(m) + (f", installed for {', '.join(m['installed'])}" if m['installed'] else ', installed for no kernel')
                          for m in modules)]
    lines = []
    for m in modules:
        if m['missing']:
            lines.append(f"upgrade-os: the DKMS module {label(m)} is not installed for the kernel(s) {', '.join(m['missing'])}, "
                         f"whose headers are there - DKMS builds it for each, and a build that fails stops the package being "
                         f"configured (a new kernel's, or the module's own)")
    if not lines:
        return []
    if found.get('make_log'):
        lines.append(f"upgrade-os: the last DKMS build log: {found['make_log']}" +
                     (': ' + ' | '.join(found['errors'][-2:]) if found.get('errors') else ''))
    packages = ' '.join(sorted({m['package'] for m in modules if m['missing'] and m['package']}))
    lines.append('upgrade-os: next: run again with --remove_dkms' + (f' ({packages} removed first)' if packages else '') +
                 ', then install the driver again after the upgrade with its own tool; or --old_kernels when the kernel is '
                 'a previous release\'s that apt can no longer download')
    return lines


def truthy(value):
    return value is True or str(value).strip().lower() in ('true', 'yes', '1', 'on')


STATE_PREFIX = 'upgrade-os state: '


def state_line(result, failed):
    """
    One line that says where a run left the host, in JSON after STATE_PREFIX, printed last by a run in a terminal: what
    a caller on another machine reads (cx host upgrade --complete: reboot and run again, or stop) - the result itself
    stays on the host. The kernel the run started on comes along, so that a caller sees whether a reboot changed it.
    """
    import json
    import platform
    keep = ('release_before', 'release_offered', 'release_after', 'release_done', 'reboot_first', 'reboot_required',
            'rebooting', 'dkms_removed')
    state = {'return': 1 if failed else 0, 'failed': list(failed), 'kernel': platform.release()}
    state.update({k: result[k] for k in keep if k in result})
    if result.get('kept_back'):
        state['kept_back'] = len(result['kept_back'])
    if result.get('dkms_missing'):
        state['dkms_missing'] = [m['module'] for m in result['dkms_missing']]
    return STATE_PREFIX + json.dumps(state, sort_keys = True)


def plan(uname, os_extra, system = True, apps = True, firmware = False, windows_update = False, check = False,
         full = False, autoremove = False, root = False, interactive = False, old_kernels = False, remove_dkms = False):
    """
    The steps for this OS, in order: (name, command, needs_sudo, kind) - kind is "system", "apps",
    "firmware", "restore" (runs also after a failed step: the file mounts put back) or "reboot?" (a probe
    whose exit code says a reboot is due; its reboot_codes come along as the fifth element). Nothing runs
    here. --check lists what would be upgraded instead of upgrading. old_kernels (apt): the step "old kernels"
    (OLD_KERNELS) before "configure". apt also reads its DKMS modules before the upgrade ("dkms?", a probe) and, after a
    failed step only, why ("dkms why?", kind "diagnose"); remove_dkms (apt): the step "remove dkms" (REMOVE_DKMS) after
    the probe, before "old kernels".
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
                if pm in ('apt-get', 'apt'):
                    add('dkms?', 'sh -c ' + shlex.quote(DKMS_PROBE), False, 'dkms?')
                    if remove_dkms:
                        add('remove dkms', 'sh -c ' + shlex.quote(REMOVE_DKMS), True, 'dkms-remove')
                if old_kernels and pm in ('apt-get', 'apt'):
                    add('old kernels', 'sh -c ' + shlex.quote(OLD_KERNELS), True, 'system')
                add('configure', table.get('configure'), True, 'system')
                add('upgrade', fmt(table['upgrade']), True, 'system')
                if not full and table.get('kept'):
                    add('kept back?', fmt(table['kept']), False, 'kept?')
                if autoremove:
                    add('autoremove', fmt(table['autoremove']) if table.get('autoremove') else None, True, 'system')
                add('mounts back', FILE_MOUNTS + ' back', True, 'restore')       # also after a failed upgrade
                if pm in ('apt-get', 'apt'):
                    add('dkms why?', 'sh -c ' + shlex.quote(DKMS_PROBE), False, 'diagnose')     # only after a failed step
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


def jetson_linux(path = None, source = None):
    """
    Jetson Linux on this machine, or None: {'release': '32.5.1', 'major': 32, 'minor': 5, 'key': (32, 5, 1),
    'branch': 'r32.5'} - the release from the first line of /etc/nv_tegra_release ("# R32 (release), REVISION: 5.1,
    ..."), the branch from the deb lines of NVIDIA's apt source (what apt follows now), else from the release.
    """
    try:
        with open(path or JETSON_RELEASE_FILE, encoding = 'utf-8', errors = 'replace') as f:
            first = f.readline()
    except OSError:
        return None
    m = re.match(r'#\s*R(\d+)\s*\(release\),\s*REVISION:\s*(\d+)(?:\.(\d+))?', first)
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    branch = None
    try:
        with open(source or JETSON_SOURCE, encoding = 'utf-8', errors = 'replace') as f:
            b = re.search(r'^deb\s+https://repo\.download\.nvidia\.com/jetson/\S+\s+(r\d+\.\d+)\s', f.read(), re.M)
            branch = b.group(1) if b else None
    except OSError:
        pass
    return {'release': '%d.%d.%d' % (major, minor, patch), 'major': major, 'minor': minor, 'key': (major, minor, patch),
            'branch': branch or 'r%d.%d' % (major, minor)}


def nvidia_branch_exists(branch, timeout = 30):
    """Does NVIDIA's apt server publish this release (r32.7)? Its Release file answers; an OSError when the server
    cannot be asked (never read as "no")."""
    import urllib.error
    import urllib.request
    request = urllib.request.Request(JETSON_APT_RELEASE.format(branch = branch), method = 'HEAD')
    try:
        with urllib.request.urlopen(request, timeout = timeout) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise OSError(f'NVIDIA\'s apt server answered {e.code} for {branch}')


def jetson_target(jetson, exists):
    """
    The release of NVIDIA's apt server that --release goes to, or None (none newer): the newest one of this major after
    the branch apt follows - asked one by one from the next on, until one is not there. When the apt source already
    names a newer branch than the release installed (a run cut short), that branch: the upgrade to it is finished.
    """
    major = jetson['major']
    n = int(jetson['branch'].split('.')[1])
    newest = None
    for k in range(n + 1, n + 50):
        branch = 'r%d.%d' % (major, k)
        if not exists(branch):
            break
        newest = branch
    if not newest and jetson['branch'] != 'r%d.%d' % (major, jetson['minor']):
        return jetson['branch']
    return newest


def plan_release_jetson(os_extra, jetson, root = False):
    """The steps of --release on Jetson Linux, in the format of plan(): its release read before and after, dpkg's
    unfinished work, NVIDIA's way to jetson['target'] (jetson-upgrade.sh, detached and followed), the reboot probe."""
    extra = os_extra or {}
    pm = extra.get('package_manager') or ''
    if pm not in ('apt-get', 'apt'):
        return [], f'--release: Jetson Linux upgrades through apt; no apt here ({pm or "no package manager known"})'
    if shlex.quote(JETSON_UPGRADE) != JETSON_UPGRADE:
        return [], f'--release: the folder of this task holds a character the detached run cannot take: {JETSON_UPGRADE}'
    run = RELEASE_RUN.replace('do-release-upgrade -f DistUpgradeViewNonInteractive', 'sh ' + JETSON_UPGRADE + ' ' + jetson['target']) \
        .replace('do-release-upgrade runs', 'jetson-upgrade.sh runs')
    steps = []

    def add(name, cmd, sudo, kind, codes = None):
        steps.append((name, cmd, bool(sudo) and not root, kind, codes))

    add('release before', JETSON_NOW, False, 'release-now')
    add('configure', APT['configure'], True, 'system')
    add('release upgrade', 'sh -c ' + shlex.quote(run.format(log = RELEASE_LOG, state = RELEASE_STATE)), True, 'release')
    add('release after', JETSON_NOW, False, 'release-now')
    add('reboot?', f'test -f {APT["reboot_file"]}', False, 'reboot?', (0,))
    return steps, None


def plan_release(os_extra, mode = 'lts', root = False, old_kernels = False, remove_dkms = False):
    """
    The steps of --release (the next release of the OS), in the format of plan(): (name, command, needs_sudo, kind,
    codes). mode: "lts" (from an LTS, the next LTS - the default of an LTS) or "normal" (the next release, whatever it
    is). -> (steps, None) or ([], why not). Ubuntu only for now: its own do-release-upgrade. old_kernels: the step
    "old kernels" before "configure" - ahead of "release?", so that the run after the reboot into the new release
    (which is offered nothing more) still removes the previous release's kernels. The DKMS probe and, with
    remove_dkms, the step "remove dkms" come before "old kernels"; "dkms why?" after a failed step, as in plan().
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
    add('dkms?', 'sh -c ' + shlex.quote(DKMS_PROBE), False, 'dkms?')
    if remove_dkms:
        add('remove dkms', 'sh -c ' + shlex.quote(REMOVE_DKMS), True, 'dkms-remove')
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
    add('dkms why?', 'sh -c ' + shlex.quote(DKMS_PROBE), False, 'diagnose')     # only after a failed step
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
            remove_dkms: bool = False,      # apt: first remove the packages of DKMS modules (a driver's *-dkms), so that no module build stops a new kernel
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
            cx task run upgrade-os --release --reboot      # Ubuntu: the next LTS (24.04 -> 26.04), then a reboot; on
                                                           # Jetson Linux: NVIDIA's newest release of its major (r32.7)
            cx task run upgrade-os --release --old_kernels # ... run again after that reboot: the previous release's
                                                           # kernels go, before a driver's module is built (DKMS)
            cx task run upgrade-os --release --remove_dkms # a driver's DKMS package goes first (its module may not
                                                           # build for the new kernel); install the driver after it

        Returns: os, package_manager, steps [{name, cmd, returncode}], reboot_required, and return 1
        when a step failed (unless --ignore_errors); --release also release_before / release_after, and
        reboot_first when a reboot was due before the release could be upgraded, release_done (the release
        read after the upgrade differs from the one before; a release upgrade that ends well but leaves the release as
        it was is a failure). apt: dkms (the DKMS modules read before the upgrade), dkms_removed (--remove_dkms), and
        after a failed step dkms_missing (the modules not installed for a kernel whose headers are there) with the
        next step in "next".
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
        old_kernels, remove_dkms = truthy(old_kernels), truthy(remove_dkms)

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

        # --remove_dkms likewise: asked for, done or refused, never left out without a word
        if remove_dkms:
            pm = extra.get('package_manager') or ''
            if uname != 'linux' or pm not in ('apt-get', 'apt'):
                return {'return': 1, 'error': f'upgrade-os --remove_dkms: apt only for now (Debian, Ubuntu), not '
                                              f'{extra.get("id") or uname}' + (f' ({pm})' if pm else '')}
            if check:
                return {'return': 1, 'error': 'upgrade-os --remove_dkms: not with --check (it removes packages)'}
            if not system:
                return {'return': 1, 'error': 'upgrade-os --remove_dkms: not with --system=no (it is a step of the system packages)'}

        if release not in (None, '', False) and str(release).strip().lower() not in ('false', 'no', 'off', '0'):
            mode = 'lts' if release is True or str(release).strip().lower() in ('true', 'yes', 'on', '1', 'lts') \
                else str(release).strip().lower()
            if uname != 'linux':
                return {'return': 1, 'error': f'upgrade-os --release: Ubuntu only for now (do-release-upgrade), not {uname}'}
            if check:
                return {'return': 1, 'error': 'upgrade-os --release: not with --check (do-release-upgrade -c is its own check)'}
            jetson = jetson_linux()
            if jetson:
                # NVIDIA's apt server, never do-release-upgrade (JETSON_RELEASE_FILE above)
                if old_kernels or remove_dkms:
                    return {'return': 1, 'error': 'upgrade-os --release on Jetson Linux: not with --old_kernels or --remove_dkms '
                                                  '(its kernel is NVIDIA\'s package; run them with a plain upgrade)'}
                if mode not in RELEASE_MODES:
                    return {'return': 1, 'error': f'upgrade-os --release={mode}: lts (the next LTS, the default) or normal (the next release)'}
                if jetson['key'] < JETSON_OLDEST:
                    return {'return': 1, 'error': f'upgrade-os --release: Jetson Linux {jetson["release"]} - NVIDIA does not recommend '
                                                  f'its packages over the air before 32.3.1: write a new image'}
                try:
                    jetson['target'] = jetson_target(jetson, nvidia_branch_exists)
                except OSError as e:
                    return {'return': 1, 'error': f'upgrade-os --release: NVIDIA\'s apt server cannot be asked: {e}'}
                if not jetson['target']:
                    if con:
                        print(f'upgrade-os --release: Jetson Linux {jetson["release"]}: NVIDIA\'s apt server publishes no newer release '
                              f'of R{jetson["major"]} than {jetson["branch"]} (a newer major is a new image, never apt)')
                    return {'return': 0, 'os': extra.get('id') or uname, 'uname': uname, 'package_manager': extra.get('package_manager'),
                            'steps': [], 'reboot_required': None, 'check': False, 'dry_run': dry_run, 'release_offered': None,
                            'jetson_linux': jetson}
                if con:
                    print(f'upgrade-os --release: Jetson Linux {jetson["release"]} (apt follows {jetson["branch"]}): NVIDIA\'s apt '
                          f'server publishes {jetson["target"]} - upgrading through it (do-release-upgrade is not used on Jetson Linux)')
                steps, why = plan_release_jetson(extra, jetson, root = root)
            else:
                steps, why = plan_release(extra, mode, root = root, old_kernels = old_kernels, remove_dkms = remove_dkms)
            if why:
                return {'return': 1, 'error': 'upgrade-os ' + why}
        else:
            release = None
            jetson = None
            steps = plan(uname, extra, system = system, apps = apps, firmware = firmware, windows_update = windows_update,
                         check = check, full = full, autoremove = autoremove, root = root, interactive = interactive,
                         old_kernels = old_kernels, remove_dkms = remove_dkms)
        label = f"{extra.get('id') or uname}" + (f" ({extra.get('package_manager')})" if extra.get('package_manager') else '')
        result = {'return': 0, 'os': extra.get('id') or uname, 'uname': uname, 'package_manager': extra.get('package_manager'),
                  'steps': [], 'reboot_required': None, 'check': check, 'dry_run': dry_run}
        if jetson:
            result['jetson_linux'] = jetson
            result['release_offered'] = jetson['target']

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
            # after a failed step only what puts things back runs (and after "no new release is offered" nothing but
            # the reboot probe: that run may have installed a new kernel of this release, and a caller that runs it
            # until no reboot is asked - cx host upgrade --complete - must not read "done" then); the diagnosis runs only
            # after a failed step
            if stopped and kind not in ('restore', 'diagnose') and \
                    not (kind == 'reboot?' and not failed and not result.get('reboot_first')):
                continue
            if kind == 'diagnose' and not failed:
                continue
            line = with_sudo(cmd, needs_sudo, interactive)
            if con:
                print('')
                print(f'=== upgrade-os: {name}: {line}')
                sys.stdout.flush()              # keep the header ahead of the command's own output in a pipe
            # a check is captured, then printed, so that what it found can be counted
            counted = check and kind != 'reboot?'
            probe = kind in ('reboot?', 'kept?', 'reboot-first?', 'release?', 'release-now', 'dkms?', 'dkms-remove', 'diagnose')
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
            if kind in ('dkms?', 'diagnose'):
                # what DKMS has: said before the upgrade, and why after a failed step - a probe, never a failure itself
                found = dkms_modules(rr.get('stdout')) if rc == 0 else {}
                if kind == 'dkms?':
                    if found.get('modules'):
                        result['dkms'] = found['modules']
                else:
                    missing = [m for m in found.get('modules') or [] if m['missing']]
                    if missing:
                        result['dkms_missing'] = missing
                        result['dkms_make_log'] = found.get('make_log') or None
                said = dkms_said(found, failed = kind == 'diagnose')
                if kind == 'diagnose' and said:
                    result['next'] = said[-1].replace('upgrade-os: next: ', '', 1)
                if con:
                    for x in said:
                        print(x)
                continue
            if kind == 'dkms-remove':
                # captured to read what went; printed as it would have been
                if con:
                    for text in (rr.get('stdout'), rr.get('stderr')):
                        lines = [x for x in (text or '').splitlines() if not x.startswith('@@REMOVED')]
                        if any(x.strip() for x in lines):
                            print('\n'.join(lines).rstrip())
                gone = next((x[len('@@REMOVED'):].split() for x in (rr.get('stdout') or '').splitlines() if x.startswith('@@REMOVED')), [])
                if gone:
                    result['dkms_removed'] = gone
                if rc != 0:
                    failed.append(name)
                    if con:
                        print(f'upgrade-os: {name} failed (exit code {rc})')
                    if not ignore_errors:
                        stopped = True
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

        # a release upgrade that ended well must have changed the release: do-release-upgrade can end with 0 and leave
        # it as it was (a question nobody answered, a check it failed) - said as a failure, never as done
        if release:
            before, after = result.get('release_before'), result.get('release_after')
            result['release_done'] = bool(before and after and before != after)
            if jetson and result['release_done']:
                # NVIDIA: "Reboot your Jetson device when the upgrade is finished" - its kernel and boot loader change
                result['reboot_required'] = True
            ran_upgrade = next((s for s in result['steps'] if s['name'] == 'release upgrade'), None)
            if ran_upgrade and ran_upgrade['returncode'] == 0 and after and not result['release_done']:
                failed.append('release upgrade')
                ran_upgrade['note'] = f'ended well, but the release is still {after}'
                result['next'] = f'do-release-upgrade ended well but the release is still {after}: read its log {RELEASE_LOG}'
                if con:
                    print(f'upgrade-os --release: {result["next"]}')

        if con:
            done = [s['name'] for s in result['steps'] if s['name'] not in ('reboot?', 'kept back?', 'mounts aside', 'mounts back',
                                                                            'release before', 'release after', 'reboot first?', 'release?',
                                                                            'dkms?', 'dkms why?')
                    and (s['returncode'] == 0 or s.get('note')) and not (s.get('note') or '').startswith('ended well, but')]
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
            if result.get('dkms_missing'):
                result['error'] += ' - DKMS: ' + '; '.join(f"{m['module']} not installed for {', '.join(m['missing'])}"
                                                          for m in result['dkms_missing']) + ' (--remove_dkms)'
            if con:
                print(state_line(result, failed))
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
            if con:
                print(state_line(result, failed))
            return result

        if reboot and result['reboot_required'] and not check:
            line = with_sudo(REBOOT[uname], uname != 'windows', interactive)
            if con:
                print(f'upgrade-os: rebooting ({line})')
            self.cm.utils.sys.run(line, capture_output = True, con = False, fail_on_error = False, logger = self.logger)
            result['rebooting'] = True
        if con and not check:
            print(state_line(result, failed))
        return result
