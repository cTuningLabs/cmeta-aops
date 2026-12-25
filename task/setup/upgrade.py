"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

"cx tool setup <tool> --status" and "cx tool setup <tool> --upgrade"
(docs/cmeta-aops/tool-abstraction.md, "Checking for and installing upgrades").

A tool reaches a machine through one *channel*: the mechanism its _desc.yaml
install_cmd (or its api_v1.py install() hook) uses on this OS - winget, brew,
the distro package manager behind {{global.host.os_extra.install_cmd_sudo}},
an upstream install script, npm, pip, or a release binary the hook downloads.
The channel decides what "latest" means for --status (the newest version that
channel can install) and what --upgrade runs (winget upgrade, brew upgrade,
apt-get install --only-upgrade, the script again, the newest release ...).

Everything is derived from keys the tools already carry, so no _desc.yaml has to
change. Two optional keys override the derivation when it is wrong for a tool:

  upgrade_cmd:                  # per OS like install_cmd - what --upgrade runs instead
    linux: 'rustup update'
  cmd_get_latest_version: 'npm view openclaw version'   # prints the newest version
  cmd_get_latest_version_regex: '(\\d+\\.\\d+\\.\\d+)'    # default: first version-like token
  cmd_get_latest_version_uses: [...]                   # set up first, as for cmd_get_versions

The helpers above the "task-bound functions" marker use only the standard library
(plus "packaging", a dependency of the engine), so
tests/cmeta_aops_basic_tests/test_tool_upgrade.py checks them offline.
"""

import os
import re
import copy
import json
import datetime

CHANNEL_WINGET  = 'winget'   # winget install --id=X ...
CHANNEL_BREW    = 'brew'     # brew install X
CHANNEL_SUDO    = 'sudo'     # {{global.host.os_extra.install_cmd_sudo}} - apt, dnf, apk, ... from task/host
CHANNEL_PIP     = 'pip'      # pip install X (the pip tool and its sub-tools)
CHANNEL_NPM     = 'npm'      # npm install -g X
CHANNEL_SCRIPT  = 'script'   # an upstream installer: curl ... | bash, irm ... | iex, install.cmd ...
CHANNEL_RELEASE = 'release'  # api_v1.py install() downloads a release binary (pinned by default)
CHANNEL_RERUN   = 'rerun'    # any other install command: run it again and let detection judge
CHANNEL_NONE    = 'none'     # detect-only tool

CHANNEL_TEXT = {
    CHANNEL_WINGET:  'winget',
    CHANNEL_BREW:    'Homebrew',
    CHANNEL_SUDO:    'the system package manager',
    CHANNEL_PIP:     'pip',
    CHANNEL_NPM:     'npm',
    CHANNEL_SCRIPT:  'the upstream install script',
    CHANNEL_RELEASE: 'the upstream release download',
    CHANNEL_RERUN:   'the install command',
    CHANNEL_NONE:    'no install procedure',
}

# Channels whose package manager can be asked for the newest version it offers
CHANNELS_WITH_OWN_LATEST = (CHANNEL_WINGET, CHANNEL_BREW, CHANNEL_SUDO)

# Install verbs with an upgrade counterpart, for commands that are run again by --upgrade
VERB_SWAPS = [
    (r'\bsnap\s+install\b', 'snap refresh'),
    (r'\brustup\s+toolchain\s+install\b', 'rustup update'),
]

SETUP_TASK = 'setup,a2f9b61079ce4333'
CMD_TASK = 'cmd,c9ba0a88df394d7f'
CACHE_CATEGORY = 'cache,1ebdcc1cc30c4022'
WINGET_TOOL = 'winget,4a6b40ba0d4d49fb'
BREW_TOOL = 'brew,27859c999bdd4085'

# winget exit codes that mean "nothing to do", not "failed": UPDATE_NOT_APPLICABLE ("No available
# upgrade found") and PACKAGE_ALREADY_INSTALLED - as the unsigned HRESULT and as Python may report it
WINGET_NOTHING_TO_DO = {0x8A15002B, 0x8A150011, 0x8A15002B - 2**32, 0x8A150011 - 2**32}

VERSION_LIKE = r'(\d+(?:\.\d+)+[\w.\-+]*)'

# Where an upstream version came from when it is not the release GitHub marks as latest
TAGS_SOURCE = 'the newest release among the upstream tags (cmd_get_versions)'


###################################################################################################
# Pure helpers (no cMeta, no network) - unit-tested offline

def select_for_os(value, uname):
    """
    Pick the entry of a per-OS dict (install_cmd, upgrade_cmd, ...) the way
    task/setup/install.py does: "all" wins, then the OS key, and a non-Windows OS
    without its own key falls back to "linux".
    """
    if not value:
        return None
    if isinstance(value, str):
        return value
    if 'all' in value:
        return value['all']
    os_key = uname if (uname == 'windows' or uname in value) else 'linux'
    return value.get(os_key)


def versioned_install_cmd(desc, uname, channels):
    """
    The install command that takes a version (install_cmd_version) of a tool installed through
    its install command whose versions are known (cmd_get_versions): --upgrade installs the
    newest version with it, rather than running the pinned install command again. None otherwise.
    """
    if channels.get('primary') != CHANNEL_RERUN or not desc.get('cmd_get_versions'):
        return None
    return select_for_os(desc.get('install_cmd_version'), uname)


def expand_version(cmd, version):
    """The {{version}} and {{simple_version}} of an install command template."""
    return cmd.replace('{{simple_version}}', version).replace('{{version}}', version)


def split_version(version):
    """The version_pip / version_simple / version_major trio that setup hands to install() and detect()."""
    if not version:
        return {}

    version_pip = '==' + version if version[0].isdigit() else version
    version_simple = version
    version_major = None

    for k in ['>', '<', '*', '?']:
        if k in version:
            version_simple = None
            break

    if version_simple:
        if version_simple.startswith('=='):
            version_simple = version_simple[2:]
        version_major = version_simple
        j = version_major.find('.')
        if j > 0:
            version_major = version_major[:j]

    return {'version_pip': version_pip, 'version_simple': version_simple, 'version_major': version_major}


def winget_package_id(cmd):
    """'SST.opencode' from 'winget install --id=SST.opencode -e ...' or 'winget install 7zip.7zip -e ...'."""
    m = re.search(r'--id[=\s]+"?([^\s"]+)', cmd)
    if m:
        return m.group(1)
    m = re.search(r'\b(?:install|upgrade)\s+(.*)$', cmd)
    if m:
        for token in m.group(1).split():
            if not token.startswith('-'):
                return token.strip('"\'')
    return None


def brew_formula(cmd):
    """
    ('gh', False) from 'brew install gh'; ('obsidian', True) from 'brew install --cask obsidian'.
    The last "install" counts, so 'brew update && brew install X' gives X.
    """
    head, sep, tail = cmd.rpartition('install')
    if not sep:
        return None, False
    cask = '--cask' in tail
    for token in tail.split():
        if not token.startswith('-'):
            return token.strip('"\''), cask
    return None, cask


def npm_package(cmd):
    """'openclaw' from 'npm install -g openclaw'; a scoped '@org/pkg' keeps its scope."""
    m = re.search(r'\bnpm\s+(?:install|i|add)\s+(.*)$', cmd)
    if not m:
        return None
    for token in m.group(1).split():
        if token.startswith('-'):
            continue
        token = token.strip('"\'')
        if token.startswith('@'):
            return '@' + token[1:].split('@')[0]
        return token.split('@')[0]
    return None


def derive_channel(install_cmd):
    """
    (channel, package) of one install command template. The package is the winget
    id, the brew formula, "{{name}}" for the system package manager (resolved by the
    caller the way install.py does), the npm package, or None.
    """
    cmd = (install_cmd or '').strip()
    if not cmd:
        return CHANNEL_NONE, None

    low = cmd.lower()

    if 'global.winget.qpath' in low or re.search(r'(^|[\s"&;(])winget(\.exe)?\s', low):
        return CHANNEL_WINGET, winget_package_id(cmd)

    if 'global.brew.qpath' in low or re.search(r'\bbrew\s+install\b', low):
        return CHANNEL_BREW, brew_formula(cmd)[0]

    if 'install_cmd_sudo' in low:
        return CHANNEL_SUDO, '{{name}}'

    if 'global.pip.cmd' in low or re.search(r'\bpip3?(?:\.exe)?\s+install\b', low) or re.search(r'-m\s+pip\s+install\b', low):
        return CHANNEL_PIP, None

    if re.search(r'\bnpm\s+(?:install|i|add)\b', low):
        return CHANNEL_NPM, npm_package(cmd)

    if re.search(r'\|\s*(?:ba|z)?sh\b|\|\s*iex\b|\binstall\.(?:sh|cmd|ps1|bat)\b', low):
        return CHANNEL_SCRIPT, None

    return CHANNEL_RERUN, None


def derive_upgrade_cmd(channel, install_cmd, versioned = False):
    """
    The command --upgrade runs for a declarative channel, from the (possibly already
    versioned) install command. When a specific version was asked for, the versioned
    install command is kept - package managers change versions through "install" -
    except that winget's --no-upgrade must go in any case.
    """
    cmd = install_cmd

    if channel == CHANNEL_WINGET:
        cmd = re.sub(r'\s--no-upgrade\b', '', cmd)
        if not versioned:
            cmd = re.sub(r'\binstall\b', 'upgrade', cmd, count = 1)
        return cmd

    if channel == CHANNEL_BREW and not versioned:
        head, sep, tail = cmd.rpartition('install')
        return head + 'upgrade' + tail if sep else cmd

    if channel == CHANNEL_SUDO and not versioned:
        return cmd.replace('install_cmd_sudo', 'upgrade_cmd_sudo')

    if channel == CHANNEL_NPM and not versioned:
        package = npm_package(cmd)
        if package and '@' not in package.lstrip('@'):
            cmd = re.sub(r'(\s["\']?)' + re.escape(package) + r'(["\']?)(\s|$)',
                         r'\g<1>' + package + r'@latest\g<2>\g<3>', cmd, count = 1)
        return cmd

    for pattern, replacement in VERB_SWAPS:
        if re.search(pattern, cmd, re.IGNORECASE):
            return re.sub(pattern, replacement, cmd, count = 1, flags = re.IGNORECASE)

    return cmd


def normalize_pkg_version(version):
    """
    Strip what distro package managers add around the upstream version:
    '1:2.53.0-1ubuntu1' -> '2.53.0', '2.45.2-r0' -> '2.45.2', '2.47.0-1' -> '2.47.0',
    '2.1.5+ds-0ubuntu0.2' -> '2.1.5'. Pre-releases such as '2.0.0-rc1' and local
    parts such as '25.0.2+10' are kept.
    """
    v = (version or '').strip()
    v = re.sub(r'^\d+:', '', v)
    v = re.sub(r'\+(?:deb|dfsg|ds|ubuntu|really)\S*$', '', v)
    m = re.match(r'^(\d+(?:\.\d+)*)-r?\d\S*$', v)
    if m:
        v = m.group(1)
    return v


def parse_version(version):
    """A comparable packaging Version, or None. Suffixes such as '2.49.0.windows.1' become local parts."""
    v = normalize_pkg_version(version)
    if not v:
        return None

    try:
        from packaging.version import Version
    except ImportError:  # pragma: no cover
        return None

    candidates = [v, re.sub(r'\.(windows|linux|darwin|macos|win|mac|unix)(\.|$)', r'+\1\2', v, flags = re.IGNORECASE)]
    m = re.match(r'(\d+(?:\.\d+)*)', v)
    if m:
        candidates.append(m.group(1))

    for candidate in candidates:
        try:
            return Version(candidate)
        except Exception:
            pass

    return None


def is_prerelease(version):
    """True for rc, alpha, beta, dev, nightly ... versions."""
    v = parse_version(version)
    if v is not None:
        return v.is_prerelease or v.is_devrelease
    return bool(re.search(r'(alpha|beta|rc|dev|nightly|canary|preview|snapshot)', version or '', re.IGNORECASE))


def pick_latest(versions):
    """
    The newest release in a list (in any order): pre-releases are skipped, and
    unparseable versions are considered only when nothing parses.
    """
    best, best_v, fallback = None, None, None
    for s in versions or []:
        if not s:
            continue
        v = parse_version(s)
        if v is None:
            if fallback is None:
                fallback = s
            continue
        if v.is_prerelease or v.is_devrelease:
            continue
        if best_v is None or v > best_v:
            best, best_v = s, v
    return best if best is not None else fallback


def release_has_files(page, tag):
    """The expanded-assets page of a GitHub release names a file to download of this tag (a release whose files are
    still being uploaded, or a tag without a release, names none: only its source archives)."""
    return ('/releases/download/%s/' % tag) in (page or '')


def github_release_has_files(owner_repo, tag, timeout = 20):
    """Has the GitHub release of a tag its files already? From its expanded-assets page - no API call, no rate limit
    (2026-11-21: llama.cpp's newest tag b12591 was taken while its binaries were not published yet). True, False, or
    None when the page cannot be read."""
    import urllib.request
    import urllib.parse

    url = 'https://github.com/%s/releases/expanded_assets/%s' % (owner_repo, urllib.parse.quote(tag, safe = ''))
    try:
        request = urllib.request.Request(url, headers = {'User-Agent': 'cmeta-aops'})
        with urllib.request.urlopen(request, timeout = timeout) as response:
            page = response.read().decode('utf-8', 'replace')
    except Exception:
        return None
    return release_has_files(page, tag)


def version_verdict(installed, latest):
    """
    'not-installed', 'unknown', 'outdated', 'up-to-date' or 'newer' (installed is ahead
    of the channel, e.g. a script install next to an older winget manifest). Local parts
    are ignored, so git's '2.49.0.windows.1' is up to date against winget's '2.49.0'.
    """
    if not installed:
        return 'not-installed'
    if not latest:
        return 'unknown'

    a, b = parse_version(installed), parse_version(latest)
    if a is None or b is None:
        return 'up-to-date' if normalize_pkg_version(installed) == normalize_pkg_version(latest) else 'unknown'

    from packaging.version import Version
    a, b = Version(a.public), Version(b.public)

    if a < b:
        return 'outdated'
    if a > b:
        return 'newer'
    return 'up-to-date'


def github_repo_from_cmd(cmd):
    """'anomalyco/opencode' from 'git ls-remote --tags https://github.com/anomalyco/opencode'."""
    m = re.search(r'github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?(?=[\s/"\'`]|$)', cmd or '')
    return f'{m.group(1)}/{m.group(2)}' if m else None


def version_from_tag(tag, regex = None, group = 1):
    """
    Apply a tool's cmd_get_versions_regex (written for "git ls-remote --tags" lines) to
    one tag. With a regex, a tag it does not match is not one of the tool's versions
    (llama.cpp numbers its builds b11322 while GitHub marks a "v0.5.0" release as latest)
    and None is returned; without one, the first version-like token of the tag.
    """
    line = f'refs/tags/{tag}'
    if regex:
        m = re.search(regex, line)
        if not m:
            return None
        try:
            v = m.group(group or 1)
        except IndexError:
            return None
        return v or None
    m = re.search(VERSION_LIKE, tag)
    return m.group(1) if m else None


def github_latest_release_tag(owner_repo, timeout = 15):
    """
    The tag of the newest release GitHub marks as latest (pre-releases excluded), from
    the redirect of /releases/latest - no API call, no rate limit. None when the repo
    has no such release or is unreachable.
    """
    import urllib.request
    import urllib.parse

    url = f'https://github.com/{owner_repo}/releases/latest'
    try:
        request = urllib.request.Request(url, method = 'HEAD', headers = {'User-Agent': 'cmeta-aops'})
        with urllib.request.urlopen(request, timeout = timeout) as response:
            final = response.geturl()
    except Exception:
        return None

    m = re.search(r'/releases/tag/([^/?#]+)', final)
    return urllib.parse.unquote(m.group(1)) if m else None


def parse_winget_versions(output):
    """The newest version in "winget show --versions" output: the first line after the dashes."""
    lines = [l.strip() for l in (output or '').splitlines()]
    after_rule = False
    for l in lines:
        if re.match(r'^-{3,}$', l):
            after_rule = True
            continue
        if after_rule and l:
            return l.split()[0]
    for l in lines:
        if re.match(r'^\d[\w.\-+]*$', l):
            return l
    return None


def parse_candidate_versions(output, regex):
    """
    All versions a package-manager query printed (group 1 of the regex), so the caller
    can take the newest: "dnf info" prints the installed and the available package.
    """
    found = []
    for m in re.finditer(regex, output or '', re.MULTILINE):
        v = m.group(1).strip().rstrip(':')
        if v and v.lower() not in ('(none)', 'none') and v not in found:
            found.append(v)
    return found


def guess_channel_from_path(path, uname = None):
    """
    Where an installed copy most likely came from, judged by its (resolved) path -
    so --status compares a brew-installed gh with brew even if the tool's install
    command on this OS is something else. None when the path says nothing.
    """
    if not path:
        return None

    candidates = [path]
    try:
        real = os.path.realpath(path)
        if real and real != path:
            candidates.append(real)
    except Exception:
        pass

    for p in candidates:
        p = p.replace('\\', '/').lower()
        if '/cache/task--setup--' in p:
            return CHANNEL_RELEASE
        if '/microsoft/winget/' in p:
            return CHANNEL_WINGET
        if '/cellar/' in p or '/caskroom/' in p or '/opt/homebrew/' in p or '/.linuxbrew/' in p:
            return CHANNEL_BREW
        if '/node_modules/' in p or '/appdata/roaming/npm/' in p:
            return CHANNEL_NPM
        if '/site-packages/' in p or re.search(r'/(venv|\.venv|virtualenvs)/', p):
            return CHANNEL_PIP
        if re.search(r'/\.(local|opencode|claude|codex|cargo|rustup|swiftly)/', p):
            return CHANNEL_SCRIPT
        if re.match(r'^/(usr/)?s?bin/', p) or re.match(r'^/usr/(lib|libexec|share)/', p) or p.startswith('/snap/'):
            return CHANNEL_SUDO

    return None


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec = 'seconds')


def cached_tool_path(cache_dir):
    """
    The tool a cache entry of setup points to (its _cmeta.json params.tool_path), when
    the entry and the file exist - what "cx tool setup <tool>" replays before it looks
    at the PATH, so what --upgrade must upgrade.
    """
    meta_file = os.path.join(cache_dir or '', '_cmeta.json')
    if not os.path.isfile(meta_file):
        return None
    try:
        with open(meta_file, 'r', encoding = 'utf-8') as f:
            meta = json.load(f)
    except Exception:
        return None
    tool_path = (meta.get('params') or {}).get('tool_path')
    if tool_path and os.path.isfile(tool_path) and 'tmp' not in (meta.get('tags') or []):
        return tool_path
    return None


###################################################################################################
# Task-bound functions (self is the setup CTask; attached in api_v1.py)

def _run_capture(self, ctx, cmd, env = None, timeout = 120):
    """Run a command through task/cmd with its output captured; a non-zero exit is reported, not raised."""
    ii = {'category': self.category_alias + ',' + self.category_uid,
          'command': 'run',
          'ctx': ctx,
          'arg1': CMD_TASK,
          'cmd': cmd,
          'env': env or {},
          'timeout': timeout,
          'con': False,
          'verbose': False,
          'text_cmd': 'RUN:',
          'fail_if_nonzero_return_code': False,
          'capture_output': True,
    }

    r = self.cm.access(ii)
    if r['return'] > 0:
        return r

    output = (r.get('stdout') or '') + '\n' + (r.get('stderr') or '')

    return {'return': 0, 'returncode': r.get('returncode', 1), 'output': output.replace('\r', '\n')}


def _use(self, ctx, uses, never_install = False, con = False):
    """
    Set up the tools a query needs (git for ls-remote, winget, brew ...). With
    never_install, only what is already on the machine is used: --status must not
    install anything, so a missing tool makes the answer "unknown" instead.
    """
    if not uses:
        return {'return': 0}

    desc = copy.deepcopy(uses)
    if never_install:
        for u in desc:
            u.setdefault('skip_install', True)
            u.setdefault('skip_build', True)

    control = ctx['control']

    ii = {'category': self.category_alias + ',' + self.category_uid,
          'command': 'use',
          'con': con,
          'quiet': True if not con else control.get('quiet', False),
          'verbose': control.get('verbose', False) if con else False,
          'ctx': ctx,
          'desc': desc,
          'local': {},
          'task_artifact_alias': self.artifact_alias,
          'task_artifact_uid': self.artifact_uid,
          'task_artifact_path': self.artifact_path,
    }

    return self.cm.access(ii)


def _quiet_control(ctx):
    """Silence the engine for a sub-step and return what to restore with _restore_control."""
    saved = dict(ctx['control'])
    ctx['control']['con'] = False
    ctx['control']['quiet'] = True
    ctx['control']['verbose'] = False
    return saved


def _restore_control(ctx, saved):
    ctx['control'].clear()
    ctx['control'].update(saved)


def cached_tools(self, ctx, alias):
    """
    The cache entries setup has for this tool, newest version first - "cx tool setup
    <tool>" replays the newest of them before it looks at the PATH, so --status lists
    them first. Entries whose tool is gone are left out (the engine drops them too).
    """
    ii = {'category': CACHE_CATEGORY,
          'command': 'find',
          'tags': ['task', self.category_uid, self.artifact_alias, self.artifact_uid],
          'match': {'params': {'name': alias}},
          'match_empty_version': True,
    }

    r = self.cm.access(ii)
    if r['return'] > 0:
        return []

    found = []
    for artifact in r.get('artifacts', []):
        cmeta = artifact.get('cmeta', {})
        if 'tmp' in cmeta.get('tags', []):
            continue
        params = cmeta.get('params', {})
        tool_path = params.get('tool_path')
        if not tool_path or not os.path.isfile(tool_path):
            continue
        found.append({'path': os.path.normpath(tool_path),
                      'version': params.get('version'),
                      'cache_path': artifact.get('path'),
                      'cache': True})

    found.sort(key = lambda x: self.cm.utils.common.build_sort_key(x, ['@version-']))

    return found


def cached_installation(self, ctx, kwargs, version):
    """
    The program of a cache entry of this tool that holds exactly this version (its params.version), else None - for
    a version a run falls back to, which an earlier run may have installed already. The entries are found under
    the name the run asks for and under the tool's own alias or UID (a program names a tool "flm,<UID>",
    "cx tool setup" "flm").
    """
    tool_read = kwargs.get('tool_read') or {}
    names = []
    for n in (kwargs.get('name'), tool_read.get('artifact_au')):
        if n and n not in names:
            names.append(n)
    for n in names:
        for found in self.cached_tools(ctx, n):
            if str(found.get('version') or '') == str(version):
                return found['path']
    return None


def _install_uses(self, ctx, desc):
    """The tools an install (and so an upgrade) needs on this OS: setup's common ones plus the tool's own."""
    uname = ctx['tasks']['global']['host']['os']['uname']

    uses = []
    if not desc.get('skip_common_install_uses', False):
        uses += select_for_os(self.cdesc.get('install_uses'), uname) or []
    uses += select_for_os(desc.get('install_uses'), uname) or []

    return uses


def package_name_for(desc, host, default):
    """
    The package a tool's install commands name on this machine: package_name_os_id of the distribution's ID, else of
    a distribution it is like (ID_LIKE: Rocky Linux is "rhel centos fedora", Amazon Linux "fedora") - Linux only, the
    macOS facts carry a compatibility ID_LIKE - else package_name, else the default (the tool's alias).
    """
    names = desc.get('package_name_os_id') or {}
    extra = host.get('os_extra', {}) or {}
    keys = [extra.get('id')]
    if (host.get('os', {}) or {}).get('uname') == 'linux':
        keys += str(extra.get('id_like') or '').split()
    for key in keys:
        if key and key in names:
            return names[key]
    return desc.get('package_name', default)


def resolve_package_name(self, ctx, desc, tool_read, params, call_hook = False):
    """The package {{name}} stands for in install commands - the choice task/setup/install.py makes."""
    host = ctx['tasks']['global']['host']

    name = package_name_for(desc, host, tool_read['artifact_au'])

    if call_hook:
        # 7z and xz pick the distro package in this hook
        code = tool_read['tool_api_code']
        if hasattr(code, 'customize_install_cmd') and callable(getattr(code, 'customize_install_cmd')):
            try:
                r = code.customize_install_cmd(ctx, '', copy.deepcopy(params), {}, None, None)
                if r.get('return', 0) == 0 and r.get('package_name'):
                    name = r['package_name']
            except Exception:
                pass

    return name


def describe_channels(self, ctx, desc, tool_read, params):
    """
    How this tool is installed on this OS: the primary channel (the install() hook
    when there is one), the declared install_cmd channel (the fallback of a hook, or
    the primary itself), its package, and the brew cask flag.
    """
    uname = ctx['tasks']['global']['host']['os']['uname']
    code = tool_read['tool_api_code']

    has_custom_install = hasattr(code, 'install') and callable(getattr(code, 'install'))

    install_cmd = select_for_os(desc.get('install_cmd'), uname)
    declared, package = derive_channel(install_cmd)
    cask = brew_formula(install_cmd)[1] if declared == CHANNEL_BREW else False

    if package == '{{name}}' or (declared == CHANNEL_SUDO and not package):
        package = self.resolve_package_name(ctx, desc, tool_read, params, call_hook = (declared == CHANNEL_SUDO))

    primary = CHANNEL_RELEASE if has_custom_install else declared

    return {'primary': primary,
            'declared': declared,
            'package': package,
            'cask': cask,
            'install_cmd': install_cmd,
            'has_custom_install': has_custom_install,
            'upgrade_cmd': select_for_os(desc.get('upgrade_cmd'), uname)}


def list_versions(self, ctx, desc, params, never_install = False):
    """
    The versions a tool publishes, newest first - the "cx tool setup <tool> --versions"
    machinery: cmd_get_versions after its cmd_get_versions_uses, parsed with the
    "Available versions:" convention of pip, cmd_get_versions_regex, or one per line.
    """
    ctx_tasks = ctx['tasks']

    cmd_versions = desc.get('cmd_get_versions')
    if not cmd_versions:
        return {'return': 16, 'error': 'no cmd_get_versions in the tool description'}

    r = self._use(ctx, desc.get('cmd_get_versions_uses'), never_install = never_install)
    if r['return'] > 0:
        return r

    r = self.cm.utils.common.expand_string(cmd_versions, ctx_tasks)
    if self.cm.catch_error(r): return r
    cmd_versions = r['string']

    rx = self._run_capture(ctx, cmd_versions, params.get('env'), params.get('timeout') or 120)
    if rx['return'] > 0:
        return rx

    if self.cm.debug:
        print ('=' * 60)
        print ('Output of versions detection:')
        print ('')
        print (rx['output'])
        print ('=' * 60)

    if rx['returncode'] > 0:
        return self.cm.error(f'failed to get versions ({cmd_versions}):\n{rx["output"].strip()}')

    output = rx['output']
    versions = []
    tags = {}                       # version -> the tag it was read from (git ls-remote lines with cmd_get_versions_regex)

    j = output.find('Available versions:')
    if j >= 0:
        # pip
        sversions = output[j + 19:].strip()
        j = sversions.find('\n')
        if j > 0:
            sversions = sversions[:j].strip()
        versions = self.cm.utils.common.split_clean(sversions, ',')
    elif desc.get('cmd_get_versions_regex'):
        regex = desc['cmd_get_versions_regex']
        group = desc.get('cmd_get_versions_regex_group') or 1
        for s in output.splitlines():
            match = re.search(regex, s)
            if match:
                v = match.group(group)
                if v not in versions:
                    versions.append(v)
                    t = re.search(r'refs/tags/([^\s^]+)', s)
                    if t:
                        tags[v] = t.group(1)
    else:
        versions = [s for s in output.splitlines() if s.strip()]

    if versions:
        dversions = sorted([{'version': x} for x in versions],
                           key = lambda v: self.cm.utils.common.build_sort_key(v, ['@version-']))
        versions = [dv['version'] for dv in dversions]

    out = {'return': 0, 'versions': versions}
    if tags:
        out['tags'] = tags
    return out


def find_latest(self, ctx, desc, tool_read, params, channels, query_channel = None, never_install = True):
    """
    The newest version this tool can get: through its channel (winget's source, the
    brew formula, the distro candidate) and upstream (the release GitHub marks as
    latest, else the newest non-pre-release tag or index entry of cmd_get_versions).

    Returns channel_version/channel_source, upstream_version/upstream_source (None
    when unknown) and notes explaining the gaps. Nothing here installs anything when
    never_install is set, and nothing fails: an unreachable source is a note.
    """
    ctx_tasks = ctx['tasks']
    host = ctx_tasks['global']['host']
    uname = host['os']['uname']

    result = {'return': 0,
              'channel_version': None, 'channel_source': None,
              'upstream_version': None, 'upstream_source': None,
              'notes': []}
    notes = result['notes']

    timeout = params.get('timeout') or 120
    env = params.get('env')

    package = channels.get('package')
    if query_channel is None:
        query_channel = channels['declared']

    # 1. The tool's own answer: its API's latest_version() when the newest version depends on this machine (the
    #    driver of its GPU), else cmd_get_latest_version
    code = (tool_read or {}).get('tool_api_code')
    if code is not None and callable(getattr(code, 'latest_version', None)):
        try:
            r = code.latest_version(ctx, params)
        except Exception as e:
            r = {'return': 1, 'error': f'{type(e).__name__}: {e}'}
        if r.get('return', 0) == 0 and r.get('version'):
            result['upstream_version'] = r['version']
            result['upstream_source'] = r.get('source') or 'the tool'
            # what the tool found about installing it here (the driver: compiler, headers, Secure Boot ...)
            notes.extend(str(n) for n in (r.get('notes') or []))
        else:
            notes.append(f'the tool could not tell its newest version ({r.get("error", "no answer")})')

    cmd_latest = desc.get('cmd_get_latest_version')
    if cmd_latest and result['upstream_version'] is None:
        r = self._use(ctx, desc.get('cmd_get_latest_version_uses'), never_install = never_install)
        if r['return'] > 0:
            notes.append(f'cmd_get_latest_version needs a tool that is not available ({r.get("error")})')
        else:
            r = self.cm.utils.common.expand_string(cmd_latest, ctx_tasks)
            if self.cm.catch_error(r): return r
            rx = self._run_capture(ctx, r['string'], env, timeout)
            if rx['return'] > 0: return rx
            regex = desc.get('cmd_get_latest_version_regex') or VERSION_LIKE
            group = desc.get('cmd_get_latest_version_regex_group') or 1
            m = re.search(regex, rx['output'], re.MULTILINE) if rx['returncode'] == 0 else None
            if m:
                result['upstream_version'] = m.group(group)
                result['upstream_source'] = 'cmd_get_latest_version'
            else:
                notes.append(f'cmd_get_latest_version gave no version (return code {rx["returncode"]})')

    # 2. The channel's own view
    if query_channel == CHANNEL_WINGET and package:
        if uname != 'windows':
            notes.append('winget is only available on Windows')
        else:
            r = self._use(ctx, [{'task': SETUP_TASK, 'name': WINGET_TOOL}], never_install = True)
            if r['return'] > 0:
                notes.append('winget is not available')
            else:
                winget = ctx_tasks['global'].get('winget', {}).get('qpath') or 'winget'
                cmd = f'{winget} show --id={package} -e --source winget --versions --accept-source-agreements --disable-interactivity'
                rx = self._run_capture(ctx, cmd, env, timeout)
                if rx['return'] > 0: return rx
                v = parse_winget_versions(rx['output']) if rx['returncode'] == 0 else None
                if v:
                    result['channel_version'] = v
                    result['channel_source'] = f'winget ({package})'
                else:
                    notes.append(f'winget has no package {package} in the winget source (return code {rx["returncode"]})')

    elif query_channel == CHANNEL_BREW and package:
        r = self._use(ctx, [{'task': SETUP_TASK, 'name': BREW_TOOL}], never_install = True)
        if r['return'] > 0:
            notes.append('Homebrew is not available')
        else:
            brew = ctx_tasks['global'].get('brew', {}).get('qpath') or 'brew'
            kind = '--cask' if channels.get('cask') else '--formula'
            rx = self._run_capture(ctx, f'{brew} info --json=v2 {kind} {package}', env, timeout)
            if rx['return'] > 0: return rx
            v = None
            if rx['returncode'] == 0:
                try:
                    data = json.loads(rx['output'][rx['output'].find('{'):rx['output'].rfind('}') + 1])
                    if channels.get('cask'):
                        v = (data.get('casks') or [{}])[0].get('version')
                    else:
                        v = ((data.get('formulae') or [{}])[0].get('versions') or {}).get('stable')
                except Exception:
                    v = None
            if v:
                result['channel_version'] = v
                result['channel_source'] = f'Homebrew ({package})'
            else:
                notes.append(f'Homebrew has no {kind[2:]} {package} (return code {rx["returncode"]})')

    elif query_channel == CHANNEL_SUDO and package:
        os_extra = host.get('os_extra', {})
        pm = os_extra.get('package_manager')
        cmd = os_extra.get('candidate_version_cmd')
        regex = os_extra.get('candidate_version_regex')
        if not cmd or not regex:
            notes.append(f'no query for the newest package version with {pm or "this package manager"}')
        else:
            rx = self._run_capture(ctx, cmd.replace('{{name}}', package), env, timeout)
            if rx['return'] > 0: return rx
            v = pick_latest(parse_candidate_versions(rx['output'], regex)) if rx['returncode'] == 0 else None
            if v:
                result['channel_version'] = v
                result['channel_source'] = f'{pm} ({package})'
            else:
                notes.append(f'{pm} knows no package {package} (return code {rx["returncode"]}); the package index may need a refresh')

    # 3. Upstream
    if result['upstream_version'] is None:
        cmd_versions = desc.get('cmd_get_versions')
        repo = github_repo_from_cmd(cmd_versions) if cmd_versions else None

        if repo:
            tag = github_latest_release_tag(repo)
            if tag:
                v = version_from_tag(tag, desc.get('cmd_get_versions_regex'), desc.get('cmd_get_versions_regex_group') or 1)
                if v:
                    result['upstream_version'] = v
                    result['upstream_source'] = f'https://github.com/{repo}/releases/latest'
                else:
                    notes.append(f'the GitHub release marked latest ("{tag}") is not one of this tool\'s versions; using tags')
            else:
                notes.append(f'github.com/{repo} has no release marked latest (or is unreachable); using tags')

        if result['upstream_version'] is None and cmd_versions:
            r = self.list_versions(ctx, desc, params, never_install = never_install)
            if r['return'] > 0:
                notes.append(f'cmd_get_versions failed ({r.get("error", "").strip().splitlines()[0] if r.get("error") else r["return"]})')
            elif r.get('versions'):
                v = pick_latest(r['versions'])
                if v and repo and desc.get('latest_needs_assets') and r.get('tags'):
                    # a tool installed from the files of its GitHub releases (latest_needs_assets: true): the newest tag
                    # whose release has them - a tag comes before its release's files (2026-11-21); up to 5 tags looked at
                    left = list(r['versions'])
                    for _ in range(5):
                        has = github_release_has_files(repo, r['tags'].get(v, v))
                        if has is None:
                            notes.append('the release of %s could not be read: taken as the newest' % r['tags'].get(v, v))
                            break
                        if has:
                            break
                        notes.append('%s has no files released yet - skipped' % r['tags'].get(v, v))
                        left.remove(v)
                        v = pick_latest(left)
                        if not v:
                            break
                if v:
                    result['upstream_version'] = v
                    result['upstream_source'] = TAGS_SOURCE
            else:
                notes.append('cmd_get_versions listed no versions')

        if result['upstream_version'] is None and not cmd_versions and not cmd_latest:
            notes.append('the tool has no cmd_get_versions or cmd_get_latest_version, so upstream versions are unknown')

    return result


###################################################################################################
# Versions by name: "known" (the version the tool's _desc.yaml pins, default_version) and "latest" (the
# newest one its channel or upstream offers), and the policy that says what a request without a version
# means. The pure helpers first (offline tests), then the task-bound functions.

VERSION_WORDS = ('known', 'latest')
VERSION_POLICIES = ('known', 'latest', 'ask')
VERSIONS_TTL_HOURS = 24                        # how long a cached lookup of the newest version is trusted
VERSIONS_ARTIFACT = 'tool-versions'            # tmp::tool-versions of the local repository: one <tool>.json per tool
TMP_CATEGORY = 'tmp,a2551f6124a34cf3'
KNOWN_SOURCE = "default_version of the tool's _desc.yaml"


def version_word(value):
    """'known' or 'latest' when the version asked for is one of the two words, else None."""
    v = str(value).strip().lower() if isinstance(value, str) else ''
    return v if v in VERSION_WORDS else None


def policy_of(value):
    """A policy word (known, latest, ask), lower case, or None for anything else."""
    v = str(value).strip().lower() if isinstance(value, str) else ''
    return v if v in VERSION_POLICIES else None


def known_version(desc):
    """The version a tool installs when none is asked for: default_version of its _desc.yaml, or None."""
    v = (desc or {}).get('default_version')
    return str(v).strip() if v not in (None, '') else None


def unpinned_reason(desc):
    """
    Why a tool has no pin on purpose: unpinned of its _desc.yaml ("unpinned: 'the system's package manager installs
    its own version everywhere'"), or None. None too for a tool with a default_version: a pin and a reason for having
    none contradict each other, and the pin is what is installed.
    """
    if known_version(desc):
        return None
    v = (desc or {}).get('unpinned')
    return str(v).strip() if isinstance(v, str) and v.strip() else None


def ttl_hours(value, default = VERSIONS_TTL_HOURS):
    """A time to live in hours from a config value, an env value or a parameter; the default when it is not a number."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def lookup_age_hours(record, now = None):
    """How old a cached lookup is, in hours, from its asked_at (ISO 8601, UTC); None without a usable time."""
    try:
        asked = datetime.datetime.fromisoformat(str((record or {}).get('asked_at')).replace('Z', '+00:00'))
    except (TypeError, ValueError, AttributeError):
        return None
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo = datetime.timezone.utc)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return (now - asked).total_seconds() / 3600


def pick_version(rl, channels):
    """
    The version "latest" means for a tool, from a find_latest result: the channel's newest when the tool is
    installed through a channel that knows its versions (winget, Homebrew, the system package manager), else
    upstream's newest - the rule of --status. Returns (version, source).
    """
    if channels.get('primary') in CHANNELS_WITH_OWN_LATEST and rl.get('channel_version'):
        return rl['channel_version'], rl.get('channel_source')
    if rl.get('upstream_version'):
        return rl['upstream_version'], rl.get('upstream_source')
    if rl.get('channel_version'):
        return rl['channel_version'], rl.get('channel_source')
    return None, None


def update_status(known, latest):
    """
    How the version cMeta installs by default (known) stands against the newest one (latest), for the report of
    "cx tool check-updates": (status, step) - status 'behind', 'current', 'ahead' (the pin is newer than the
    channel's newest), 'no pin' (no default_version) or 'unknown' (no newest version, or versions that do not
    compare); step 'major', 'minor' or 'patch' for a pin that is behind, else None.
    """
    if not known:
        return 'no pin', None

    verdict = version_verdict(known, latest)
    if verdict == 'outdated':
        a, b = parse_version(known), parse_version(latest)
        for i, step in enumerate(('major', 'minor', 'patch')):
            if (a.release + (0, 0, 0))[i] != (b.release + (0, 0, 0))[i]:
                return 'behind', step
        return 'behind', 'patch'
    if verdict == 'newer':
        return 'ahead', None
    if verdict == 'up-to-date':
        return 'current', None
    return 'unknown', None


def latest_limits(desc, ctx = None):
    """
    The limits of "latest" a tool's _desc.yaml declares (latest_limits): the versions "latest" must not take,
    each with why and since when - a range known to break, or the versions after a maximum until a dependency
    catches up:

        latest_limits:
          - exclude: '>=3.15'           # the versions excluded (a PEP 440 specifier)
            reason: 'PyYAML 6.0.3 has no cp315 wheels for Windows'
            since: '2026-10-12'         # when it was set: the report says how old a limit is

    A limit may be for some systems only - a release without a download for one of them:

          - exclude: '==23.1.6'
            os: [darwin]                # and / or arch: [arm64] - the host's names (uname, uarch)
            reason: 'the release has no macOS download'

    Returns the list (a single dict is a list of one; an entry without exclude is ignored). With the context of a
    run, the limits of other systems than its host are left out; without it (a report that is not about one machine)
    every limit is returned.
    """
    limits = (desc or {}).get('latest_limits') or []
    if isinstance(limits, dict):
        limits = [limits]
    limits = [limit for limit in limits if isinstance(limit, dict) and limit.get('exclude')]

    host = ((((ctx or {}).get('tasks') or {}).get('global') or {}).get('host') or {}).get('os') if isinstance(ctx, dict) else None
    if host:
        limits = [limit for limit in limits if limit_applies(limit, host.get('uname'), host.get('uarch'))]
    return limits


def limit_applies(limit, uname, uarch):
    """True when a limit of "latest" is for this system: it names no system, or this one (os: / arch:, a name or a
    list of the host's names - linux, darwin, windows; amd64, arm64)."""
    for key, value in (('os', uname), ('arch', uarch)):
        only = (limit or {}).get(key)
        if only:
            only = [only] if isinstance(only, str) else list(only)
            if str(value or '').strip().lower() not in [str(x).strip().lower() for x in only]:
                return False
    return True


def excluded_by(version, limits):
    """The first limit whose exclude covers the version (pre-releases included), or None - also for a version or
    a specifier that does not parse."""
    v = parse_version(version)
    if v is None:
        return None

    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    public = Version(v.public)
    for limit in limits or []:
        try:
            if SpecifierSet(str(limit['exclude'])).contains(public, prereleases = True):
                return limit
        except Exception:
            continue
    return None


def allowed_latest(latest, versions, limits):
    """
    The newest version "latest" may take: the newest one itself when no limit excludes it, else the newest of
    the listed versions that no limit excludes (pre-releases skipped; None without a list). Returns (version,
    the limit that excluded the newest one or None).
    """
    hit = excluded_by(latest, limits) if latest else None
    if not hit:
        return latest, None
    return pick_latest([v for v in versions or [] if not excluded_by(v, limits)]), hit


def limit_text(limit):
    """A limit in one line: 'excluded >=3.15: <reason> (since <date>)'."""
    if not limit:
        return ''
    where = []
    for key in ('os', 'arch'):
        only = limit.get(key)
        if only:
            where.append('/'.join([only] if isinstance(only, str) else [str(x) for x in only]))
    return (f'excluded {limit.get("exclude")}' + (f' on {" ".join(where)}' if where else '') +
            (f': {limit["reason"]}' if limit.get('reason') else '') +
            (f' (since {limit["since"]})' if limit.get('since') else ''))


def follow_used_fallback(ctx, desc, version, word):
    """
    A tool whose version was chosen by a word ("latest", "known") and handed to a tool it is set up through - a
    "uses" entry of its _desc.yaml that takes {{params.version}}: clang and clang-cpp through llvm. When that tool
    could not obtain the version and fell back (the version_fallback of its result), this tool's version is the one
    obtained: the two are one release. A version the request named is never changed.

    -> (the version to go on with, {'from', 'to', 'through', 'why'} or None)
    """
    if not word or not version:
        return version, None
    results = ((ctx or {}).get('tasks') or {}).get('global') or {}
    for entry in (desc or {}).get('uses') or []:
        if not isinstance(entry, dict) or 'params.version' not in str(entry.get('version') or ''):
            continue
        alias = str(entry.get('name') or '').split(',')[0].strip()
        used = results.get(alias) if alias else None
        fallback = used.get('version_fallback') if isinstance(used, dict) else None
        if isinstance(fallback, dict) and fallback.get('to') and str(fallback.get('from')) == str(version):
            return str(fallback['to']), {'from': str(version), 'to': str(fallback['to']), 'through': alias,
                                         'why': str(fallback.get('why') or '').strip().splitlines()[0] if fallback.get('why') else ''}
    return version, None


def version_policy(self, ctx, desc, params):
    """
    The policy for a request without a version, from the narrowest source that names one:
      1. the request's own version_policy (--use.<tool>.version_policy=latest for one tool);
      2. the run's: init.version_policy in the global context, which task/init takes from
         --use.init.version_policy, else CMETA_VERSION_POLICY, else the key version_policy of config::task;
      3. the tool's _desc.yaml (version_policy: latest for a tool whose newest is always right);
      4. known: whatever is found first, else the pin - the behaviour before the policy existed.
    Returns (policy, where it comes from).
    """
    own = policy_of(params.get('version_policy'))
    if own:
        return own, 'the request'

    run = policy_of(ctx['tasks'].get('global', {}).get('init', {}).get('version_policy'))
    if run:
        return run, 'the run (init.version_policy)'

    tool = policy_of(desc.get('version_policy'))
    if tool:
        return tool, "the tool's _desc.yaml"

    return 'known', 'the default'


def versions_folder(self, ctx):
    """
    The folder that keeps the cached lookups: the artifact tmp::tool-versions of the local repository, made on
    first use; None when it cannot be made - a lookup then goes to the network every time.
    """
    _global = ctx['tasks'].setdefault('global', {})
    folder = _global.get('_versions_folder')
    if folder is not None:
        return folder or None

    ref = 'local:' + VERSIONS_ARTIFACT
    folder = None
    r = self.cm.access({'category': TMP_CATEGORY, 'command': 'find', 'arg1': ref, 'con': False})
    if r['return'] == 0 and r.get('artifacts'):
        folder = r['artifacts'][0]['path']
    elif r['return'] in (0, 16):
        r = self.cm.access({'category': TMP_CATEGORY, 'command': 'create', 'arg1': ref, 'yaml': True, 'con': False,
                            'tags': ['tool', 'versions', 'lookup', 'cmeta-aops'],
                            'meta': {'desc': 'The cached lookups of the newest version of each tool ("cx tool setup '
                                             '<tool> --versions", "--version=latest"): one <tool>.json per tool, '
                                             'asked again after versions_ttl_hours (24) or with --refresh_versions.'}})
        if r['return'] == 0:
            folder = r.get('path')

    _global['_versions_folder'] = folder or ''
    return folder


def versions_key(desc, tool_read, params):
    """
    The name of a tool's version lookup - its memo in the run and its file in tmp::tool-versions: the tool, and the
    values of params.with that its version commands name (cmd_get_versions, cmd_get_latest_version). The versions of
    a tool such as pip are those of the package it is asked for: one lookup per package, never the list of another
    (seen 2026-12-25: pillow "<12" took 2.0.2 - the newest numpy for Python 3.9 - from the lookup numpy had cached
    under the name of the tool). A tool whose commands name no such value keeps the name of before.
    """
    alias = tool_read['artifact_au']
    named = re.findall(r'params\.with\.([A-Za-z0-9_]+)',
                       str(desc.get('cmd_get_versions') or '') + ' ' + str(desc.get('cmd_get_latest_version') or ''))
    _with = (params or {}).get('with') or {}
    parts = []
    for word in dict.fromkeys(named):
        value = _with.get(word)
        if value not in (None, ''):
            parts.append(re.sub(r'[^A-Za-z0-9_.+-]', '_', str(value)))
    return alias + ''.join('--' + p for p in parts)


def lookup_versions(self, ctx, desc, tool_read, params, refresh = False, list_all = False):
    """
    The newest version of a tool and, when asked, every version it publishes: from the cached answer in
    tmp::tool-versions/<tool>[--<package>].json (versions_key) when it is younger than the time to live
    (versions_ttl_hours of the run: --use.init.versions_ttl_hours, CMETA_VERSIONS_TTL_HOURS or config::task;
    24 hours), else asked
    (find_latest: the channel and upstream; list_versions for the list) and cached; once per run (a memo in
    the global context). Never fails: an unreachable source is a note and "latest" is None.
    Returns the record: tool, known, latest, source, channel, channel_version, channel_source,
    upstream_version, upstream_source, versions (None unless listed), notes, asked_at, from_cache.
    """
    _global = ctx['tasks'].setdefault('global', {})
    alias = tool_read['artifact_au']
    key = versions_key(desc, tool_read, params)
    memo = _global.setdefault('_tool_versions', {})

    def complete(record):
        return not list_all or record.get('versions') is not None

    record = memo.get(key)
    if record and not refresh and complete(record):
        return dict(record, known = known_version(desc), from_cache = True)

    folder = self.versions_folder(ctx)
    path = os.path.join(folder, key + '.json') if folder else None
    ttl = ttl_hours(_global.get('init', {}).get('versions_ttl_hours'))

    if path and not refresh and os.path.isfile(path):
        try:
            with open(path, encoding = 'utf-8') as f:
                record = json.load(f)
        except (OSError, ValueError):
            record = None
        age = lookup_age_hours(record) if isinstance(record, dict) else None
        if age is not None and 0 <= age < ttl and complete(record):
            memo[key] = record
            return dict(record, known = known_version(desc), from_cache = True)

    # Asked: the channel and upstream, and the list when wanted; the sub-setups they need stay quiet. A version
    # check (--check_update) installs no helper: what is not on the machine makes the answer unknown
    no_install = bool(params.get('check_update'))
    channels = self.describe_channels(ctx, desc, tool_read, params)
    versions, note = None, None
    saved = _quiet_control(ctx)
    try:
        rl = self.find_latest(ctx, desc, tool_read, params, channels, query_channel = None,
                              never_install = no_install or not list_all)
        if rl['return'] > 0:
            rl = {'channel_version': None, 'channel_source': None, 'upstream_version': None, 'upstream_source': None,
                  'notes': [str(rl.get('error') or 'the lookup failed')]}
        if list_all and desc.get('cmd_get_versions'):
            rv = self.list_versions(ctx, desc, params, never_install = no_install)
            if rv['return'] == 0:
                versions = rv.get('versions') or []
            else:
                note = f'cmd_get_versions failed ({str(rv.get("error") or rv["return"]).strip().splitlines()[0]})'
        elif list_all:
            versions = []       # nothing to list: the tool has no cmd_get_versions (its newest version may still be known)
    finally:
        _restore_control(ctx, saved)

    latest, source = pick_version(rl, channels)
    record = {'tool': alias, 'known': known_version(desc), 'latest': latest, 'source': source,
              'channel': channels.get('primary'),
              'channel_version': rl.get('channel_version'), 'channel_source': rl.get('channel_source'),
              'upstream_version': rl.get('upstream_version'), 'upstream_source': rl.get('upstream_source'),
              'versions': versions, 'notes': list(rl.get('notes') or []) + ([note] if note else []),
              'asked_at': now_iso()}
    memo[key] = record

    if path:
        try:
            with open(path + '.tmp', 'w', encoding = 'utf-8') as f:
                json.dump(record, f, indent = 2)
            os.replace(path + '.tmp', path)
        except OSError:
            pass

    return dict(record, from_cache = False)


def newest_allowed(self, ctx, desc, tool_read, params, record):
    """
    The newest version "latest" may take for a tool, from its lookup record and the limits of its _desc.yaml
    (latest_limits): the newest one when no limit excludes it, else the newest listed version that none
    excludes - the list is looked up (and cached) only then. Returns (version or None, the limit that excluded
    the newest one or None).
    """
    limits = latest_limits(desc, ctx)
    latest = record.get('latest')
    if not limits or not excluded_by(latest, limits):
        return latest, None

    versions = record.get('versions')
    if versions is None:
        versions = self.lookup_versions(ctx, desc, tool_read, params, list_all = True).get('versions')
    return allowed_latest(latest, versions, limits)


def resolve_version(self, ctx, params, tool_read):
    """
    "known" and "latest" as the version asked for (--version=latest, --use.<tool>.version=known), or no version
    under a policy (version_policy): a concrete version in params before the cache lookup, so that the cache
    entry's key and the provenance hold a real version. "known" is default_version of the tool's _desc.yaml;
    "latest" the newest version its channel or upstream offers (lookup_versions, cached). When the one chosen
    cannot be determined, the other is taken with one warning line; "ask" asks which one when they differ
    (without a terminal, or with -q: the known one). A request without a version under the policy "known" is
    left as it is: whatever is found first, else the pin - the behaviour before these words existed; so is a
    version the request names. Returns {'return': 0}, with 'resolved' when a version was resolved.
    """
    con = ctx['control'].get('con', False)
    quiet = ctx['control'].get('quiet', False)
    desc = tool_read['desc']
    name = tool_read['artifact_print_name']
    space = tool_read['space']

    word = version_word(params.get('version'))
    if not word:
        if params.get('version'):
            # A version the request names is taken as asked, also when a limit of "latest" excludes it
            limit = excluded_by(params['version'], latest_limits(desc, ctx))
            if limit and con:
                print ('')
                print (f'{space}cMeta warning: version {params["version"]} of "{name}" is {limit_text(limit)} - taken as asked')
            return {'return': 0}
        policy, _ = self.version_policy(ctx, desc, params)
        if policy == 'known':
            return {'return': 0}
        word = policy

    known = known_version(desc)
    chosen, source, warning = None, None, None

    if word in ('latest', 'ask'):
        record = self.lookup_versions(ctx, desc, tool_read, params, refresh = bool(params.get('refresh_versions')))
        latest, limit = self.newest_allowed(ctx, desc, tool_read, params, record)
        where = (record.get('source') or 'unknown source') + (', cached' if record.get('from_cache') else '')
        if limit:
            where += f'; the newest one, {record.get("latest")}, is {limit_text(limit)}'

        if word == 'ask' and latest and known and latest != known and con and not quiet:
            from task_c36be4b9314a45e0.api.ctask import ask

            print ('')
            r = ask(f'{space}INFO: the newest version of "{name}" is {latest} ({where}), the one known to cMeta is '
                    f'{known}: install the newest one? (y/N) ',
                    how = '--version=latest or --version=known, or -q for the known one')
            if r['return'] > 0:
                return r
            if r['answer'].strip().lower() in ('y', 'yes'):
                chosen, source = latest, where
            else:
                chosen, source = known, KNOWN_SOURCE
        elif word == 'ask':
            chosen, source = (known, KNOWN_SOURCE) if known else (latest, where)
        elif latest:
            chosen, source = latest, where
        elif known and limit:
            chosen, source = known, KNOWN_SOURCE
            warning = (f'the newest version of "{name}", {record.get("latest")}, is {limit_text(limit)}, and no other '
                       f'version is listed - taking the known version {known}')
        elif known:
            chosen, source = known, KNOWN_SOURCE
            warning = (f'the newest version of "{name}" could not be determined '
                       f'({"; ".join(record.get("notes") or []) or "no source"}) - taking the known version {known}')
        else:
            warning = f'the newest version of "{name}" could not be determined and its _desc.yaml pins none - the version stays open'
    elif known:
        chosen, source = known, KNOWN_SOURCE
    elif con and ctx['control'].get('verbose', False):
        # A tool without a pin (a channel tool): "known" is whatever the channel gives, as before
        print (f'{space}INFO: "{name}" pins no default_version - the version stays open')

    if warning and con:
        print ('')
        print (f'{space}cMeta warning: {warning}')

    if not chosen:
        params.pop('version', None)
        return {'return': 0}

    params['version'] = chosen
    params['version_word'] = word

    if con:
        print (f'{space}INFO: version "{word}" of "{name}" = {chosen} ({source})')

    return {'return': 0, 'resolved': {'word': word, 'version': chosen, 'source': source, 'known': known}}


def use_version_in_words(ctx, asked, chosen):
    """The version an install takes, in place of the one the request asked (a range, a word), in the request's own
    words (ctx['tasks']['params']) - what a tool's install_uses read as {{params.version}}. Only when the words still
    say what was asked: a version set otherwise stays. Returns True when they were changed."""
    words = (ctx.get('tasks') or {}).get('params')
    if isinstance(words, dict) and chosen and asked and str(words.get('version')) == str(asked):
        words['version'] = chosen
        return True
    return False


def is_version_range(version):
    """True for a request that names no single version: a range (">=3.27", ">=12.4,<13") or a pattern ("3.2*")."""
    return bool(version) and any(k in str(version) for k in ('>', '<', '*', '?'))      # as split_version


def version_in_range(self, ctx, tool_read, params, spec):
    """
    One version to install for a range or a pattern (">=3.27"): what a request may ask and an install cannot take -
    most installs download one release. The version cMeta knows (default_version) when it is in the range, else the
    newest one the tool's versions list has in it that no limit of "latest" excludes (pre-releases skipped); found
    by cMeta's own matching. Returns (version or None, where it comes from).

    Seen 2026-12-06: build-pytorch asks cmake ">=3.27" (PyTorch's CMakeLists.txt) on a Debian 11 with 3.18, and the
    install of cmake took only an exact version.
    """
    desc = tool_read['desc']

    def matches(version):
        return bool(version) and self.cm.packages.match_version(str(spec), str(version)).get('matched', False)

    known = known_version(desc)
    if matches(known):
        return known, KNOWN_SOURCE

    record = self.lookup_versions(ctx, desc, tool_read, params, list_all = True)
    limits = latest_limits(desc, ctx)
    inside = [v for v in (record.get('versions') or []) if matches(v) and not excluded_by(v, limits)]
    chosen = pick_latest(inside)
    where = (record.get('source') or 'the versions of its channel') + (', cached' if record.get('from_cache') else '')
    return chosen, (f'the newest in {spec} of {where}' if chosen else where)


def fallback_version(self, ctx, kwargs, error):
    """
    After the install of a version chosen by a word failed: the other word's version (the known one after
    "latest", the newest one after "known"), announced with one warning line. A version the request named is
    never replaced: it fails as asked. Returns the version to try, or None.
    """
    word = kwargs.get('version_word')
    if not word:
        return None

    con = ctx['control'].get('con', False)
    tool_read = kwargs['tool_read']
    desc = tool_read['desc']
    name = tool_read['artifact_print_name']
    space = tool_read['space']
    current = kwargs.get('version')
    known = known_version(desc)

    if current != known:
        other, source = known, KNOWN_SOURCE
    else:
        record = self.lookup_versions(ctx, desc, tool_read, kwargs)
        other, source = record.get('latest'), record.get('source')

    if not other or other == current:
        return None

    if con:
        print ('')
        print (f'{space}cMeta warning: version {current} of "{name}" ("{word}") could not be installed '
               f'({str(error).strip().splitlines()[0] if error else "the install failed"}) - trying {other} ({source})')

    return other


def _detect_kwargs(self, params, tool_read):
    """The keyword arguments detect_existing_tool() expects, from the user params of a setup run."""
    skip = ('status', 'upgrade', 'detect', 'install', 'build', 'versions', 'version_check',
            'skip_detect', 'skip_install', 'skip_build', 'skip_install_uses', 'skip_build_uses',
            'custom_install', 'custom_build', 'ignore_install_errors', 'ignore_build_errors',
            'here')

    kwargs = {k: v for k, v in params.items() if k not in skip}
    kwargs['tool_read'] = tool_read
    kwargs['task_desc'] = self.cdesc
    kwargs['task_extra_control'] = {'clean': False, 'update': False, 'new': False}
    kwargs.update(split_version(params.get('version')))
    kwargs.setdefault('env', {})
    if not kwargs.get('timeout'):
        kwargs['timeout'] = 60

    return kwargs


def status_tool(self, ctx, params, tool_read):
    """
    "cx tool setup <tool> --status": what is installed (every copy found, the one
    setup would select first), through which channel, what the newest version is
    there and upstream, and the verdict. Prints a short report and returns it as
    result['status']. Installs nothing, writes nothing.
    """
    con = ctx['control'].get('con', False)

    desc = tool_read['desc']
    name = tool_read['artifact_print_name']
    alias = tool_read['artifact_au']
    space = tool_read['space']

    host = ctx['tasks']['global']['host']
    uname = host['os']['uname']

    channels = self.describe_channels(ctx, desc, tool_read, params)

    # What is installed: the cache entries setup replays first, then every copy on the
    # PATH - found without the selection prompt and without noise
    cached = self.cached_tools(ctx, alias) if not params.get('tool_path') else []

    kwargs = self._detect_kwargs(params, tool_read)
    saved = _quiet_control(ctx)
    try:
        r = self.detect_existing_tool(ctx, **kwargs)
    finally:
        _restore_control(ctx, saved)

    if r['return'] > 0 and r['return'] not in (1, 16):
        return r

    detected = list(cached)
    if r['return'] == 0:
        for d in r.get('detected') or [{'path': r.get('path'), 'version': r.get('version')}]:
            same = [c for c in detected if os.path.normcase(os.path.normpath(c['path'])) == os.path.normcase(os.path.normpath(d['path']))]
            if same:
                same[0]['on_path'] = True
                # The program may have moved on since setup cached it - the system's package manager upgraded it
                # (2026-11-22: nvidia-ctk 1.20.2 under a cache entry of 1.20.1): what it prints now is what is installed
                if d.get('version') and str(d['version']) != str(same[0].get('version')):
                    same[0]['cached_version'] = same[0].get('version')
                    same[0]['version'] = d['version']
            else:
                detected.append({'path': d['path'], 'version': d['version'], 'on_path': True})

    installed = len(detected) > 0
    path = detected[0]['path'] if installed else None
    version = detected[0]['version'] if installed else None

    # A tool whose own install writes into the system (a GPU driver) is where the OS keeps it: no other channel to guess
    installed_channel = guess_channel_from_path(path, uname) if installed and not desc.get('installs_into_system') else None

    # Which channel's "latest" the verdict uses: the one the installed copy came from
    # when the tool is installed that way too (we know the package then), else the
    # declared one, else upstream for release downloads and scripts
    verdict_channel = channels['primary']
    if installed_channel in CHANNELS_WITH_OWN_LATEST and installed_channel == channels['declared']:
        verdict_channel = installed_channel
    elif installed_channel and installed_channel != channels['primary'] and installed_channel != channels['declared']:
        verdict_channel = CHANNEL_RELEASE if installed_channel == CHANNEL_RELEASE else installed_channel

    query_channel = channels['declared'] if channels['declared'] in CHANNELS_WITH_OWN_LATEST else None

    saved = _quiet_control(ctx)
    try:
        rl = self.find_latest(ctx, desc, tool_read, params, channels, query_channel = query_channel, never_install = True)
    finally:
        _restore_control(ctx, saved)
    if self.cm.catch_error(rl): return rl

    notes = rl['notes']

    if verdict_channel in CHANNELS_WITH_OWN_LATEST and rl['channel_version']:
        latest, latest_source = rl['channel_version'], rl['channel_source']
    elif rl['upstream_version'] and verdict_channel not in CHANNELS_WITH_OWN_LATEST:
        latest, latest_source = rl['upstream_version'], rl['upstream_source']
    elif rl['channel_version']:
        latest, latest_source = rl['channel_version'], rl['channel_source']
    else:
        latest, latest_source = rl['upstream_version'], rl['upstream_source']

    if installed and installed_channel and installed_channel != channels['primary'] and installed_channel != channels['declared'] \
            and channels['primary'] not in (CHANNEL_RERUN, CHANNEL_NONE) and installed_channel != alias:
        notes.append(f'the copy that is used seems to come from {CHANNEL_TEXT.get(installed_channel, installed_channel)}, '
                     f'while this tool is installed here through {CHANNEL_TEXT[channels["primary"]]}')

    verdict = version_verdict(version, latest) if installed else 'not-installed'

    # A tool this system does not need (not_needed_on of its description: the NVIDIA container toolkit on Windows, where
    # Docker Desktop passes the GPU through WSL2 by itself): said instead of an install it would refuse
    not_needed = (desc.get('not_needed_on') or {}).get(uname) if not installed else None
    if not_needed:
        verdict = 'not-needed'

    # What --upgrade would run
    upgrade_cmd = None
    versioned_install = versioned_install_cmd(desc, uname, channels)
    if channels['upgrade_cmd']:
        upgrade_cmd = channels['upgrade_cmd']
    elif versioned_install and rl['upstream_version']:
        # An install command that takes the version (the Android NDK through sdkmanager)
        upgrade_cmd = expand_version(versioned_install, rl['upstream_version'])
    elif channels['primary'] == CHANNEL_RELEASE:
        upgrade_cmd = f'download of the newest release ({rl["upstream_version"] or "unknown"})'
        if channels['declared'] not in (CHANNEL_NONE, CHANNEL_RERUN) and channels['install_cmd']:
            upgrade_cmd += ', else ' + derive_upgrade_cmd(channels['declared'], channels['install_cmd'])
    elif channels['declared'] != CHANNEL_NONE and channels['install_cmd']:
        upgrade_cmd = derive_upgrade_cmd(channels['declared'], channels['install_cmd'])
    if upgrade_cmd and '{{' in upgrade_cmd:
        # The command refers to the tools the install needs (curl, winget, brew ...): set
        # up the ones already on the machine so the command can be shown expanded
        saved = _quiet_control(ctx)
        try:
            self._use(ctx, self._install_uses(ctx, desc), never_install = True)
        finally:
            _restore_control(ctx, saved)
        r = self.cm.utils.common.expand_string(upgrade_cmd, ctx['tasks'])
        if r['return'] == 0:
            upgrade_cmd = r['string'].replace('{{name}}', channels['package'] or alias)

    status = {'name': alias,
              'os': uname,
              'installed': installed,
              'not_needed': not_needed,
              'path': path,
              'version': version,
              'detected': detected,
              'channel': channels['primary'],
              'declared_channel': channels['declared'],
              'installed_channel': installed_channel,
              'package': channels['package'],
              'latest_version': latest,
              'latest_source': latest_source,
              'channel_version': rl['channel_version'],
              'channel_source': rl['channel_source'],
              'upstream_version': rl['upstream_version'],
              'upstream_source': rl['upstream_source'],
              'verdict': verdict,
              'upgrade_cmd': upgrade_cmd,
              'notes': notes}

    if con:
        channel_text = CHANNEL_TEXT[channels['primary']]
        if channels['package'] and channels['primary'] in CHANNELS_WITH_OWN_LATEST:
            channel_text += f' ({channels["package"]})'
        elif channels['primary'] == CHANNEL_RELEASE and channels['declared'] not in (CHANNEL_NONE, CHANNEL_RERUN):
            channel_text += f', else {CHANNEL_TEXT[channels["declared"]]}'

        print ('')
        print (f'{space}Tool "{name}" on {uname}:')
        print ('')
        if installed:
            label = 'installed:'
            for d in detected:
                mark = ''
                if d.get('cache'):
                    mark += '   (cached by setup' + (f' as {d["cached_version"]}' if d.get('cached_version') else '') + ')'
                if len(detected) > 1 and d['path'] == path:
                    mark += '   <- used by setup'
                print (f'{space}  {label} {str(d["version"]):<14} {d["path"]}{mark}')
                label = ' ' * 10
        else:
            print (f'{space}  installed: -')
        print (f'{space}  channel:   {channel_text}')
        if rl['channel_version']:
            print (f'{space}  latest:    {rl["channel_version"]:<14} via {rl["channel_source"]}')
        if rl['upstream_version']:
            print (f'{space}  upstream:  {rl["upstream_version"]:<14} {rl["upstream_source"]}')
        if upgrade_cmd:
            print (f'{space}  upgrade:   {upgrade_cmd}')
        for n in notes:
            print (f'{space}  note:      {n}')
        print ('')

        upstream_sources = latest_source and (str(latest_source).startswith('http') or latest_source == TAGS_SOURCE)
        via = ' upstream' if upstream_sources else (f' via {latest_source}' if latest_source else '')
        upstream_ahead = (rl['upstream_version'] and latest and rl['upstream_version'] != latest and
                          version_verdict(latest, rl['upstream_version']) == 'outdated')

        if verdict == 'not-needed':
            text = f'not needed on {uname} - {not_needed}'
        elif verdict == 'not-installed':
            text = 'not installed'
            if latest:
                text += f' - the newest version available{via} is {latest}; "cx tool setup {alias} --upgrade" installs it'
        elif verdict == 'up-to-date':
            text = f'up to date - {version} is the newest version available{via}'
            if upstream_ahead:
                text += f' (upstream has {rl["upstream_version"]}, not yet in {CHANNEL_TEXT.get(verdict_channel, verdict_channel)})'
        elif verdict == 'outdated':
            text = f'outdated - {latest} is available{via} (installed: {version}); run "cx tool setup {alias} --upgrade"'
        elif verdict == 'newer':
            text = f'{version} is newer than the {latest} available{via}'
        else:
            text = f'{version} is installed; the newest available version could not be determined'

        print (f'{space}STATUS: {text}')

    return {'return': 0, 'status': status}


def prepare_upgrade_version(self, ctx, kwargs):
    """
    Before --upgrade installs a tool that was not found: release-download tools get
    the newest release instead of their pinned default (when it can be determined;
    otherwise the pinned default is installed and a note is printed).
    """
    con = ctx['control'].get('con', False)

    tool_read = kwargs['tool_read']
    desc = tool_read['desc']
    space = tool_read['space']
    name = tool_read['artifact_print_name']

    channels = self.describe_channels(ctx, desc, tool_read, kwargs)
    kwargs['_upgrade_channels'] = channels

    if channels['primary'] != CHANNEL_RELEASE or kwargs.get('version'):
        return {'return': 0}

    rl = self.find_latest(ctx, desc, tool_read, kwargs, channels, query_channel = None, never_install = False)
    if self.cm.catch_error(rl): return rl

    latest = rl['upstream_version']
    if not latest:
        if con:
            print ('')
            print (f'{space}WARNING: the newest release of "{name}" could not be determined ({"; ".join(rl["notes"])}) - installing the pinned default')
        return {'return': 0}

    if con:
        print ('')
        print (f'{space}INFO: the newest release of "{name}" is {latest} ({rl["upstream_source"]})')

    kwargs['version'] = latest
    kwargs.update(split_version(latest))

    return {'return': 0, 'version': latest}


def upgrade_tool(self, ctx, old, **kwargs):
    """
    "cx tool setup <tool> --upgrade" for a tool that detection found: upgrade it
    through its channel (task/setup/install.py in upgrade mode), detect it again and
    report before -> after. The result is the new detection, plus "last_upgrade".
    """
    con = ctx['control'].get('con', False)

    tool_read = kwargs['tool_read']
    desc = tool_read['desc']
    name = tool_read['artifact_print_name']
    space = tool_read['space']

    channels = kwargs.pop('_upgrade_channels', None) or self.describe_channels(ctx, desc, tool_read, kwargs)
    channel = channels['primary']
    version = kwargs.get('version')
    ignore_install_errors = kwargs.get('ignore_install_errors', False)

    old_path = old.get('path')
    old_version = old.get('version')

    record = {'from': old_version, 'to': old_version, 'path': old_path, 'channel': channel,
              'changed': False, 'timestamp': now_iso()}

    if channel == CHANNEL_NONE and not channels['upgrade_cmd']:
        from cmeta.utils.names import parse_cmeta_name

        hint = ''
        # the tools it is set up through, by their aliases (an alias may hold commas: only a UID after the last one is cut)
        names = [parse_cmeta_name(str(u.get('name', ''))).get('name') or {}
                 for u in desc.get('uses', []) if 'setup' in str(u.get('task', ''))]
        parents = [n.get('alias') or n.get('uid') or '' for n in names]
        if parents:
            hint = f' - it is set up through {", ".join(p for p in parents if p)}: upgrade that tool instead'
        if con:
            print ('')
            print (f'{space}WARNING: no upgrade procedure for "{name}" (it is detected only){hint}; keeping {old_version} at {old_path}')
        record['skipped'] = 'no upgrade procedure'
        old['last_upgrade'] = record
        return old

    # Release downloads, and install commands that take the version (install_cmd_version with
    # cmd_get_versions: the Android NDK through sdkmanager): pick the version to install - the
    # newest unless one was asked for
    uname = ctx['tasks']['global']['host']['os']['uname']
    if (channel == CHANNEL_RELEASE or versioned_install_cmd(desc, uname, channels)) and not version:
        rl = self.find_latest(ctx, desc, tool_read, kwargs, channels, query_channel = None, never_install = False)
        if self.cm.catch_error(rl): return rl
        latest = rl['upstream_version']
        if not latest:
            why = '; '.join(rl['notes']) or 'the tool has no cmd_get_versions or cmd_get_latest_version'
            return self.cm.error(f'cannot determine the newest release of "{name}" ({why}) - pass --version=<x.y.z> to upgrade to a known release')
        record['latest'] = latest
        if version_verdict(old_version, latest) in ('up-to-date', 'newer'):
            if con:
                print ('')
                print (f'{space}UPGRADE: "{name}" {old_version} is already the newest release ({latest}) - nothing to do')
            old['last_upgrade'] = record
            return old
        version = latest
        kwargs['version'] = version
        kwargs.update(split_version(version))

    # Upgrade through the install machinery in upgrade mode (install.py swaps the
    # verb, drops winget's --no-upgrade, uses upgrade_cmd when the tool has one)
    kwargs['task_extra_control'] = dict(kwargs.get('task_extra_control', {}), upgrade = True)
    kwargs['install'] = True

    r = self.install_tool(ctx, {'return': 0}, **kwargs)
    if not ignore_install_errors and self.cm.catch_error(r): return r

    failed = r.get('failed', False) or r['return'] > 0
    record['cmd'] = r.get('install_cmd')

    # winget reports "No available upgrade found" through a failure code
    nothing_to_do = (channels['declared'] == CHANNEL_WINGET and r.get('returncode') in WINGET_NOTHING_TO_DO)
    if nothing_to_do:
        failed = False

    if failed:
        record['failed'] = True
        if r.get('error'):
            record['error'] = r['error']

    # Detect again: where the install put it, else where the old copy was, else anywhere
    kwargs['task_extra_control'] = dict(kwargs['task_extra_control'], upgrade = False)
    attempts = []
    if r.get('found_path'):
        attempts.append({'tool_path': r['found_path']})
    if old_path:
        attempts.append({'tool_path': old_path})
    attempts.append({'tool_path': None, 'paths': r.get('found_paths') or kwargs.get('paths')})

    rd = None
    for attempt in attempts:
        kw = dict(kwargs)
        kw.update(attempt)
        rd = self.detect_existing_tool(ctx, **kw)
        if rd['return'] == 0:
            break
        if rd['return'] not in (1, 16):
            return rd

    if rd is None or rd['return'] > 0:
        return self.cm.error(f'"{name}" was not found after the upgrade (it was {old_version} at {old_path}): {rd.get("error") if rd else ""}')

    new_version = rd['version']
    new_path = rd['path']
    changed = (new_version != old_version) or (os.path.normcase(os.path.normpath(new_path)) != os.path.normcase(os.path.normpath(old_path or '')))

    record.update({'to': new_version, 'path': new_path, 'changed': changed})
    rd['last_upgrade'] = record

    if con:
        print ('')
        if changed and not failed:
            print (f'{space}UPGRADE: "{name}" {old_version} -> {new_version} ({new_path})')
        elif changed:
            print (f'{space}UPGRADE: "{name}" {old_version} -> {new_version} ({new_path}), although the upgrade command returned an error')
        elif failed:
            print (f'{space}WARNING: the upgrade command failed and "{name}" is still {old_version} at {old_path}')
            installed_channel = None if desc.get('installs_into_system') else guess_channel_from_path(old_path)
            if installed_channel and installed_channel != channels['declared'] and channel not in (CHANNEL_RELEASE, CHANNEL_RERUN, CHANNEL_NONE):
                print (f'{space}         this copy seems to come from {CHANNEL_TEXT.get(installed_channel, installed_channel)}, '
                       f'not from {CHANNEL_TEXT[channels["declared"]]} - upgrade it the way it was installed, or pass --version=<x.y.z>')
        else:
            via = CHANNEL_TEXT[channel]
            if channels['package'] and channel in CHANNELS_WITH_OWN_LATEST:
                via += f' ({channels["package"]})'
            print (f'{space}UPGRADE: "{name}" is already the newest version available via {via} ({old_version})')

    return rd
