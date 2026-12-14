"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/swaks: the pinned swaks release (a Perl script) unpacked into the cache entry as swaks.pl, with a launcher
(swaks.bat / swaks) that runs it with tool/perl - when that perl has the TLS modules. Otherwise the system's package
(install_cmd). See _desc.yaml.
"""

import os
import stat
import subprocess
import tarfile

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import fetch_pinned


# What the script loads at its start (a perl without them does not run it: Git for Windows' perl has no Pod::Usage) and
# what STARTTLS needs; MIME::Base64, Term::ReadKey and Win32::Console are optional to swaks (it has its own ways)
CORE_MODULES = ['Pod::Usage', 'File::Spec::Functions', 'Getopt::Long']
TLS_MODULES = ['Net::SSLeay']     # swaks' STARTTLS is Net::SSLeay alone (no IO::Socket::SSL)

# Given by the launcher before the user's options: swaks prints an AUTH LOGIN / PLAIN password in its transcript
# (base64, readable) and echoes a prompted one unless told not to. The user's options come after,
# so --no-auth-hide-password / --no-protect-prompt still undo them.
SAFE_OPTIONS = '--protect-prompt --auth-hide-password'


def perl_dirs(perl):
    """The folders a perl needs on PATH: its own; for Strawberry Perl also perl\\site\\bin and c\\bin (the DLLs of its
    modules, OpenSSL's among them)."""
    folder = os.path.dirname(perl)
    dirs = [folder]
    if os.name == 'nt' and os.path.basename(os.path.dirname(folder)).lower() == 'perl':
        root = os.path.dirname(os.path.dirname(folder))
        for extra in (os.path.join(root, 'perl', 'site', 'bin'), os.path.join(root, 'c', 'bin')):
            if os.path.isdir(extra):
                dirs.append(extra)
    return dirs


def missing_modules(perl, modules):
    """The modules of the list this perl cannot load (one perl per module: the answer names each)."""
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join(perl_dirs(perl) + [env.get('PATH', '')])
    missing = []
    for m in modules:
        try:
            p = subprocess.run([perl, '-M' + m, '-e', '1'], stdin = subprocess.DEVNULL, capture_output = True,
                               env = env, timeout = 60)
            if p.returncode != 0:
                missing.append(m)
        except (OSError, subprocess.TimeoutExpired):
            missing.append(m)
    return missing


def ca_file(perl):
    """The CA bundle of the perl's Mozilla::CA ('' without it). Windows has no file of trusted roots for OpenSSL: without
    it swaks says "failed CA verification" and --tls-verify fails."""
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join(perl_dirs(perl) + [env.get('PATH', '')])
    try:
        p = subprocess.run([perl, '-MMozilla::CA', '-e', 'print Mozilla::CA::SSL_ca_file()'], stdin = subprocess.DEVNULL,
                           capture_output = True, env = env, timeout = 60)
        path = p.stdout.decode('utf-8', 'replace').strip() if p.returncode == 0 else ''
        return path if path and os.path.isfile(path) else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    def install(self, ctx, params, cmd = None, *misc):
        _global = ctx['tasks']['global']
        uname = _global['host']['os']['uname']
        con = params.get('control', {}).get('con', False)

        perl = str((_global.get('perl') or {}).get('path') or '')
        if not perl or not os.path.isfile(perl):
            if uname != 'windows':
                return {'return': 16, 'install_cmd': cmd}
            return self.cm.error('swaks needs perl and none was set up: cx tool setup perl --install')

        missing = missing_modules(perl, CORE_MODULES + TLS_MODULES)
        if missing:
            if uname != 'windows':
                if con:
                    print(f'INFO: {perl} has no {", ".join(missing)}: the system\'s package of swaks brings them')
                return {'return': 16, 'install_cmd': cmd}
            return self.cm.error(f'{perl} has no {", ".join(missing)}: use Strawberry Perl - '
                                 'cx tool setup perl --version=5.42.3 --install - then cx tool setup swaks --new')

        release = self.cdesc['release']
        version = params.get('version_simple') or (None if params.get('version') else str(self.cdesc['default_version']))
        if not version:
            return self.cm.error(f'the swaks release needs an exact version (got "{params.get("version")}")')

        r = fetch_pinned(self, ctx, params, release, 'script', version)
        if r['return'] > 0:
            return r

        content = os.path.join(os.getcwd(), 'content')
        os.makedirs(content, exist_ok = True)
        script = os.path.join(content, 'swaks.pl')
        member = f'swaks-{version}/swaks'
        try:
            with tarfile.open(r['path'], 'r:gz') as t:
                data = t.extractfile(member).read()
        except (KeyError, AttributeError, OSError, tarfile.TarError) as e:
            return self.cm.error(f'{member} was not found in {r["path"]}: {e}')
        with open(script + '.part', 'wb') as f:
            f.write(data)
        os.replace(script + '.part', script)

        if uname == 'windows':
            launcher = os.path.join(content, 'swaks.bat')
            ca = ca_file(perl)
            text = ('@echo off\r\n'
                    'setlocal\r\n'
                    f'set "PATH={";".join(perl_dirs(perl))};%PATH%"\r\n'
                    + (f'if not defined SSL_CERT_FILE set "SSL_CERT_FILE={ca}"\r\n' if ca else '') +
                    f'"{perl}" "%~dp0swaks.pl" {SAFE_OPTIONS} %*\r\n'
                    'exit /b %ERRORLEVEL%\r\n')
        else:
            launcher = os.path.join(content, 'swaks')
            q = perl.replace("'", "'\\''")
            text = ('#!/bin/sh\n'
                    f"exec '{q}' \"$(dirname \"$0\")/swaks.pl\" {SAFE_OPTIONS} \"$@\"\n")
        with open(launcher + '.part', 'w', encoding = 'utf-8', newline = '') as f:
            f.write(text)
        os.replace(launcher + '.part', launcher)
        os.chmod(launcher, os.stat(launcher).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.remove(r['path'])

        if con:
            print(f'INFO: swaks {version} runs with {perl}')
        return {'return': 0, 'install_cmd': None, 'found_path': launcher}
