"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The Temporal CLI (https://github.com/temporalio/cli, MIT): installed from its pinned release (install ladder tier 1)
by the shared helper category/tool/api/common_release.py - the archive for this OS and CPU, its SHA-256 checked
against the release's checksums.txt, the binary unpacked and named "temporal".
"""

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import install_release

GH = 'https://github.com/temporalio/cli/releases/download/v{version}'

SPEC = {'name': 'temporal',
        'url': GH + '/temporal_cli_{version}_{os}_{arch}.{ext}',
        'ext': {'windows': 'zip', '*': 'tar.gz'},
        'checksum': {'list': GH + '/checksums.txt'}}


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def install(self,
                ctx: dict,
                params: dict,
                cmd: str = None,
                *misc: dict,
    ):
        """Download, verify and unpack the pinned Temporal CLI for this OS and CPU."""
        return install_release(self, ctx, params, cmd, SPEC)
