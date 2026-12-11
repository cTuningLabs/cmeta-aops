"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Pi (https://pi.dev, https://github.com/earendil-works/pi, MIT): its npm package installed into the cache entry with
cMeta's Node.js (tool/node-js) - not into a global npm prefix:

    npm install --prefix content --no-save --ignore-scripts <package>@<version>

then a launcher content/bin/pi (pi.cmd on Windows) that runs the command the package names in its own package.json
("bin") with that Node, and a record beside it (content/bin/pi-launch.json: the Node, the script, what the launcher
puts first on the PATH and the variables it sets) for a caller that starts Pi without a shell in between (run-pi).

What the installation adapts to, read and never assumed:
- the package that publishes the version (the table "packages" of _desc.yaml: the project changed its npm scope);
- the Node.js the package asks for (engines.node of its package.json): the one cMeta finds, else the node-js tool's
  default when the one found is older;
- on Windows, the Git for Windows that cMeta's git tool found: Pi runs its bash tool through Git Bash, looked for at
  %ProgramFiles%\\Git\\bin\\bash.exe and then on the PATH - the launcher puts the bin folder of that Git first there.
"""

import json
import os
import re
import shutil
import stat
import subprocess

from tool_c393ba5c6fa14f66.api.ctool import InitCTool

NODE_TOOL = 'node-js,238f15e1d6184359'
GIT_TOOL = 'git,959d8c0fbc004bd0'

# Asked for when the Node.js found here is older than the package wants: the node-js tool's default (an LTS of 24.x)
NODE_FALLBACK = '24.21.0'

# What the launcher sets unless the caller did: no check for a newer Pi (cMeta pins the version), no install / update
# telemetry
ENV_DEFAULTS = {'PI_SKIP_VERSION_CHECK': '1', 'PI_TELEMETRY': '0'}

LAUNCH_RECORD = 'pi-launch.json'


def version_tuple(text):
    """"v24.21.0", "1.6.0" -> (24, 21, 0), (1, 6, 0); None without three numbers."""
    m = re.search(r'(\d+)\.(\d+)\.(\d+)', str(text or ''))
    return tuple(int(x) for x in m.groups()) if m else None


def package_of(version, table):
    """The npm package that publishes this version, by the table of _desc.yaml ([{name, from, until}]: the first entry
    whose range holds the version). ValueError when none does, or the version is no x.y.z."""
    v = version_tuple(version)
    if not v:
        raise ValueError(f'"{version}" is no version of the form 1.6.0')
    for entry in table or []:
        low, high = version_tuple(entry.get('from')), version_tuple(entry.get('until'))
        if (low is None or v >= low) and (high is None or v <= high):
            return str(entry['name'])
    raise ValueError(f'no npm package is declared for the version {version} (packages: in the tool\'s _desc.yaml)')


def node_needed(engines):
    """The oldest Node.js a package takes, from the "engines" of its package.json: {"node": ">=22.19.0"} -> (22, 19, 0);
    None when it names none. ValueError for a form that is not ">=x.y.z" (never read as something else)."""
    spec = str((engines or {}).get('node') or '').strip() if isinstance(engines, dict) else ''
    if not spec:
        return None
    m = re.fullmatch(r'>=\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?', spec)
    if not m:
        raise ValueError(f'the package asks for Node.js "{spec}": a form this tool does not read (only >=x.y.z)')
    return tuple(int(x or 0) for x in m.groups())


def package_command(package_json, name = 'pi'):
    """The script of a package's command, from the "bin" of its package.json (a text, or {command: script}): the path
    relative to the package. ValueError when it names no such command."""
    b = (package_json or {}).get('bin')
    script = b if isinstance(b, str) else (b or {}).get(name) if isinstance(b, dict) else None
    if not script:
        raise ValueError(f'the package names no command "{name}" in its package.json (bin)')
    return str(script)


def git_bash_dir(git, run = subprocess.run):
    """The bin folder of the Git for Windows a git.exe belongs to - <root>\\bin, which holds bash.exe - asked of git
    itself ("git --exec-path": <root>/<mingw64 | clangarm64 | mingw32>/libexec/git-core). '' when that git has no
    bash.exe there (another distribution of git)."""
    try:
        p = run([git, '--exec-path'], stdin = subprocess.DEVNULL, stdout = subprocess.PIPE, stderr = subprocess.DEVNULL)
        exec_path = p.stdout.decode('utf-8', 'replace').strip()
    except OSError:
        return ''
    if not exec_path:
        return ''
    root = os.path.normpath(os.path.join(exec_path, '..', '..', '..'))
    bin_dir = os.path.join(root, 'bin')
    return bin_dir if os.path.isfile(os.path.join(bin_dir, 'bash.exe')) else ''


def launcher_posix(node, script, env_defaults):
    """The launcher of Linux and macOS: Pi with the Node.js it was installed with."""
    q = lambda s: "'" + str(s).replace("'", "'\"'\"'") + "'"
    lines = ['#!/bin/sh',
             '# Written by cMeta (tool/pi): Pi with the Node.js it was installed with',
             '']
    for name, value in env_defaults.items():
        lines.append(f': "${{{name}:={value}}}"')
    lines += ['export ' + ' '.join(env_defaults),
              f'PATH={q(os.path.dirname(node))}:"$PATH"; export PATH',
              '',
              f'exec {q(node)} {q(script)} "$@"',
              '']
    return '\n'.join(lines)


def launcher_cmd(node, script, env_defaults, path_first):
    """The launcher of Windows (cmd): the same, with the folders of path_first (Git Bash, the Node) first on the PATH.
    Its variables stay its own (setlocal): a terminal that called it keeps its PATH."""
    lines = ['@echo off',
             'rem Written by cMeta (tool/pi): Pi with the Node.js it was installed with; Git Bash first on the PATH for its bash tool',
             'setlocal',
             '']
    for name, value in env_defaults.items():
        lines.append(f'if not defined {name} set "{name}={value}"')
    lines += ['set "PATH=' + ';'.join(path_first) + ';%PATH%"',
              '',
              f'"{node}" "{script}" %*',
              'exit /b %ERRORLEVEL%',
              '']
    return '\r\n'.join(lines)


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def _setup(self, ctx, params, tool, version = ''):
        """A tool of cMeta set up for this installation (found, else installed) -> its setup result."""
        c = params.get('control', {})
        request = {'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'setup,a2f9b61079ce4333', 'ctx': ctx,
                   'name': tool, 'con': c.get('con', False), 'quiet': c.get('quiet', False), 'verbose': c.get('verbose', False)}
        if version:
            request['version'] = version
        return self.cm.access(request)

    def _node(self, ctx, params, version = ''):
        """cMeta's Node.js (the given version, else whichever the node-js tool finds or installs) -> (path, version tuple)."""
        r = self._setup(ctx, params, NODE_TOOL, version)
        if r['return'] > 0:
            return r
        node = r.get('path') or ''
        p = subprocess.run([node, '--version'], stdin = subprocess.DEVNULL, stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
        return {'return': 0, 'node': node, 'version': version_tuple(p.stdout.decode('utf-8', 'replace'))}

    ############################################################
    def install(self,
                ctx: dict,
                params: dict,
                cmd: str = None,
                *misc: dict,
    ):
        """
        The pinned (or requested) version of the npm package installed into content/ (see the module docstring).
        """
        _global = ctx['tasks']['global']
        uname = _global['host']['os']['uname']
        windows = uname == 'windows'
        c = params.get('control', {})
        con = c.get('con', False)
        space = '  ' * ctx['tasks'].get('nested_call', 0) if c.get('verbose') else ''
        show = lambda v: '.'.join(map(str, v or ())) or 'unknown'

        version = params.get('version_simple') or (None if params.get('version') else self.cdesc.get('default_version'))
        if not version:
            return self.cm.error(f'the Pi installation needs an exact version such as {self.cdesc.get("default_version")}')
        try:
            package = package_of(version, self.cdesc.get('packages'))
        except ValueError as e:
            return self.cm.error(str(e))

        # Node.js: the one cMeta finds (or installs); its npm installs the package
        r = self._node(ctx, params)
        if self.cm.catch_error(r, fail16 = True): return r
        node, node_version = r['node'], r['version']

        entry = os.getcwd()
        content = os.path.join(entry, 'content')
        os.makedirs(content, exist_ok = True)
        npm = os.path.join(os.path.dirname(node), 'npm.cmd' if windows else 'npm')
        if not os.path.isfile(npm):
            return self.cm.error(f'no npm next to {node}')

        # npm's cache inside the entry (removed afterwards), the public registry whatever a ~/.npmrc says, no scripts
        # of any dependency (upstream's own advice: Pi needs none)
        npm_cache = os.path.join(entry, 'npm-cache')
        env = dict(os.environ, PATH = os.path.dirname(node) + os.pathsep + os.environ.get('PATH', ''),
                   npm_config_cache = npm_cache, npm_config_update_notifier = 'false', npm_config_fund = 'false',
                   npm_config_audit = 'false')
        args = [npm, 'install', '--prefix', content, '--no-save', '--ignore-scripts', '--registry', 'https://registry.npmjs.org',
                f'{package}@{version}']
        if con:
            print(f'{space}RUN: {" ".join(args)}')

        # the files not writable by the group, whatever the user's umask (POSIX only - Windows has none)
        extra = {} if windows else {'umask': 0o022}
        p = subprocess.run(args, cwd = entry, env = env, stdin = subprocess.DEVNULL, shell = windows, **extra)
        shutil.rmtree(npm_cache, ignore_errors = True)
        if p.returncode != 0:
            return self.cm.error(f'npm install {package}@{version} failed (return code {p.returncode})')

        # the package's own words: its command, the Node.js it asks for
        package_dir = os.path.join(content, 'node_modules', *package.split('/'))
        try:
            with open(os.path.join(package_dir, 'package.json'), encoding = 'utf-8') as f:
                package_json = json.load(f)
            script = os.path.normpath(os.path.join(package_dir, package_command(package_json)))
            needed = node_needed(package_json.get('engines'))
        except (OSError, ValueError) as e:
            return self.cm.error(f'{package}@{version} was installed in {content}, but its package.json cannot be used: {e}')
        if not os.path.isfile(script):
            return self.cm.error(f'{package}@{version} was installed in {content} but has no {script}')

        if needed and (not node_version or node_version < needed):
            if con:
                print(f'{space}cMeta info: Pi {version} needs Node.js {show(needed)} or newer; {node} is {show(node_version)} - '
                      f'setting up Node.js {NODE_FALLBACK}')
            r = self._node(ctx, params, NODE_FALLBACK)
            if self.cm.catch_error(r, fail16 = True): return r
            if not r['version'] or r['version'] < needed:
                return self.cm.error(f'Pi {version} needs Node.js {show(needed)} or newer, {r["node"]} is {show(r["version"])}: '
                                     f'cx tool setup node-js --version=<a newer one> --new')
            node, node_version = r['node'], r['version']

        # Windows: Git Bash for Pi's bash tool - the Git that cMeta's git tool found (install_uses), asked where its
        # bash is; its bin folder goes first on the launcher's PATH
        path_first = [os.path.dirname(node)]
        bash_dir = ''
        if windows:
            git = (_global.get('git') or {}).get('path', '')
            if not git:
                r = self._setup(ctx, params, GIT_TOOL)
                if self.cm.catch_error(r, fail16 = True): return r
                git = r.get('path') or ''
            bash_dir = git_bash_dir(git) if git else ''
            if bash_dir:
                path_first.insert(0, bash_dir)
            elif con:
                print(f'{space}cMeta warning: the git of this machine ({git or "none"}) has no bash.exe in a bin folder of its own: '
                      f'Pi looks for %ProgramFiles%\\Git\\bin\\bash.exe, then for a bash.exe on the PATH (its setting shellPath '
                      f'names another) - without one its bash tool does not run')

        bin_dir = os.path.join(content, 'bin')
        os.makedirs(bin_dir, exist_ok = True)
        if windows:
            launcher = os.path.join(bin_dir, 'pi.cmd')
            with open(launcher, 'w', encoding = 'utf-8', newline = '') as f:
                f.write(launcher_cmd(node, script, ENV_DEFAULTS, path_first))
        else:
            launcher = os.path.join(bin_dir, 'pi')
            with open(launcher, 'w', encoding = 'utf-8', newline = '\n') as f:
                f.write(launcher_posix(node, script, ENV_DEFAULTS))
            os.chmod(launcher, os.stat(launcher).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        # what the launcher does, for a caller that starts Pi itself (no shell in between: run-pi)
        with open(os.path.join(bin_dir, LAUNCH_RECORD), 'w', encoding = 'utf-8', newline = '\n') as f:
            json.dump({'node': node, 'script': script, 'path_first': path_first, 'env_defaults': ENV_DEFAULTS,
                       'package': package, 'version': version, 'node_version': show(node_version), 'git_bash': bash_dir}, f, indent = 1)

        if con:
            print(f'{space}cMeta info: Pi {version} ({package}) with Node.js {show(node_version)}'
                  + (f', Git Bash in {bash_dir}' if bash_dir else '') + f': {launcher}')
        return {'return': 0, 'install_cmd': None, 'found_path': launcher}
