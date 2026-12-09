"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

sushy-tools, OpenStack's Redfish emulators (Apache-2.0): installed as the pinned PyPI package "sushy-tools" in its own
Python environment by the shared helper category/tool/api/common_pyvenv.py of cmeta-aops; its command sushy-emulator
is the tool. The version is read from the package's metadata beside the command (the emulator has no --version).
"""

import glob
import os
import re

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_pyvenv import install_pyvenv

SPEC = {'name': 'sushy-emulator', 'package': 'sushy-tools', 'python': '3.12'}


def installed_version(command):
    """The version of sushy-tools in the environment of this command (sushy_tools-<version>.dist-info), or ''."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(command)))
    found = glob.glob(os.path.join(root, 'Lib', 'site-packages', 'sushy_tools-*.dist-info'))
    found += glob.glob(os.path.join(root, 'lib', 'python*', 'site-packages', 'sushy_tools-*.dist-info'))
    versions = sorted({m.group(1) for m in (re.fullmatch(r'sushy_tools-(\d+(?:\.\d+)+)\.dist-info', os.path.basename(f))
                                             for f in found) if m})
    return versions[0] if len(versions) == 1 else ''


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def detect_versions(self,
                        ctx: dict,
                        paths: list,
                        params: dict = None,
    ):
        """The version of each emulator found, from its package's metadata - nothing is started."""
        found = {}
        for candidate in paths:
            path = candidate[1:] if candidate.startswith('!') else candidate
            version = installed_version(path)
            if version:
                found[candidate] = {'output': 'sushy-tools ' + version}
        return {'return': 0, 'found_paths_with_versions': found}

    ############################################################
    def install(self,
                ctx: dict,
                params: dict,
                cmd: str = None,
                *misc: dict,
    ):
        """Create the tool's environment and install the pinned package."""
        return install_pyvenv(self, ctx, params, cmd, SPEC)
