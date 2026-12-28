"""
authors: Grigori Fursin
Licensed under the Apache License, Version 2.0 (see the LICENSE file in the project root).

kubectl oidc-login, the OpenID Connect credential plugin of kubectl (https://github.com/int128/kubelogin, Apache-2.0):
installed from its pinned upstream release (install ladder tier 1) by the shared helper
category/tool/api/common_release.py - the zip for this OS and CPU, its SHA-256 checked against the release's
per-asset .sha256 file, the archive's binary "kubelogin" saved under the plugin's name "kubectl-oidc_login" (kubectl
finds a plugin by that name; Azure's kubelogin, tool/kubelogin, has the same upstream binary name).
"""

import os
import re
import subprocess

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import default_version, install_release

# Its release binaries print no version: "kubelogin version  (go1.27.2 windows_amd64)" (v1.36.5, checked 2026-12-28).
# An installation of cMeta keeps the version it installed beside the binary (<binary>.version); another one is asked
# ("version"); one that answers no number is not taken (no version is made up).
VERSION_FILE = '.version'
VERSION = re.compile(r'\bv?(\d+\.\d+\.\d+)\b')

SPEC = {'name': 'kubectl-oidc_login',
        'url': 'https://github.com/int128/kubelogin/releases/download/v{version}/kubelogin_{os}_{arch}.zip',
        'ext': {'*': 'zip'},
        'member': 'kubelogin{exe}',
        'checksum': {'file': '{url}.sha256'}}


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    def detect_versions(self, ctx, paths, params = None):
        """The version of each candidate: cMeta's note beside the binary, else what "version" prints."""
        versions = {}
        for candidate in paths:
            path = candidate[1:] if candidate.startswith('!') else candidate
            try:
                with open(path + VERSION_FILE, encoding = 'utf-8') as f:
                    versions[candidate] = {'output': f.read().strip()}
                continue
            except OSError:
                pass
            try:
                out = subprocess.run([path, 'version'], stdin = subprocess.DEVNULL, stdout = subprocess.PIPE,
                                     stderr = subprocess.STDOUT, timeout = 30).stdout.decode('utf-8', 'replace')
            except (OSError, subprocess.TimeoutExpired):
                out = ''
            m = VERSION.search(out)
            if m:
                versions[candidate] = {'output': m.group(1)}
        return {'return': 0, 'found_paths_with_versions': versions}

    ############################################################
    def install(self,
                ctx: dict,
                params: dict,
                cmd: str = None,
                *misc: dict,
    ):
        """
        Download, verify and unpack the pinned kubectl oidc-login release for this OS and CPU.
        """
        r = install_release(self, ctx, params, cmd, SPEC)
        if r.get('return', 1) == 0 and r.get('found_path'):
            version = params.get('version_simple') or params.get('version') or default_version(self, SPEC)
            with open(str(r['found_path']) + VERSION_FILE, 'w', encoding = 'utf-8', newline = '\n') as f:
                f.write(str(version) + '\n')
        return r
