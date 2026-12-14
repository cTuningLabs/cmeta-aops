"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/perl: a Perl interpreter. Windows: Strawberry Perl's portable edition, pinned by SHA-256 (release: of
_desc.yaml), unpacked into the cache entry; Linux and macOS: the system's package manager (install_cmd).
"""

import os
import zipfile

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import fetch_pinned


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    def install(self, ctx, params, cmd = None, *misc):
        uname = ctx['tasks']['global']['host']['os']['uname']
        if uname != 'windows':
            return {'return': 16, 'install_cmd': cmd}

        uarch = ctx['tasks']['global']['host']['os']['uarch']
        if uarch != 'amd64':
            return self.cm.error(f'Strawberry Perl publishes no portable edition for windows/{uarch}: '
                                 'install Git for Windows (its perl is found) or a perl of your choice')

        release = self.cdesc['release']
        version = params.get('version_simple') or (None if params.get('version') else str(self.cdesc['default_version']))
        if not version:
            return self.cm.error(f'Strawberry Perl needs an exact version (got "{params.get("version")}")')
        build = (release.get('builds') or {}).get(version) or version     # perl 5.42.3 -> Strawberry's 5.42.3.1
        tag = (release.get('tags') or {}).get(build)
        if not tag:
            return self.cm.error(f'no release tag is known for Strawberry Perl {build}: add it to "release: builds:" and '
                                 f'"release: tags:" of the tool\'s _desc.yaml (known: {", ".join(sorted(release.get("builds") or {}))})')
        release = dict(release, urls = [u.replace('{tag}', tag) for u in release['urls']])

        r = fetch_pinned(self, ctx, params, release, 'portable', build)
        if r['return'] > 0:
            return r

        content = os.path.join(os.getcwd(), 'content')
        perl = os.path.join(content, 'perl', 'bin', 'perl.exe')
        if not os.path.isfile(perl):
            if params.get('control', {}).get('con', False):
                print(f'INFO: unpacking {os.path.basename(r["path"])} ...')
            with zipfile.ZipFile(r['path']) as z:
                z.extractall(content)
        if not os.path.isfile(perl):
            return self.cm.error(f'perl.exe was not found in {r["path"]} (expected perl\\bin\\perl.exe)')
        os.remove(r['path'])

        return {'return': 0, 'install_cmd': None, 'found_path': perl}

    def finish_dynamic_result(self, ctx, result = {}, params = {}):
        """perl's folder on PATH; for Strawberry Perl also its site\\bin and c\\bin (the DLLs of its modules, OpenSSL's
        among them) - what its portableshell.bat sets."""
        path = result.get('path')
        if path:
            env = result.setdefault('_aggregate', {}).setdefault('env', {})
            folder = os.path.dirname(path)
            dirs = [folder]
            root = os.path.dirname(os.path.dirname(folder))
            for extra in (os.path.join(root, 'perl', 'site', 'bin'), os.path.join(root, 'c', 'bin')):
                if os.name == 'nt' and os.path.isdir(extra) and os.path.basename(os.path.dirname(folder)) == 'perl':
                    dirs.append(extra)
            features = result.setdefault('features', {})
            features['path_dirs'] = dirs
            for d in dirs:
                env.setdefault('+PATH', []).append(d)
        return {'return': 0, 'result': result}
