"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Grafana Alloy (https://github.com/grafana/alloy, Apache-2.0): installed from its pinned release (install ladder tier
1) by the shared helper category/tool/api/common_release.py - the zip of the binary for this OS and CPU, its SHA-256
checked against the release's SHA256SUMS, the binary (alloy-<os>-<arch>[.exe] in the zip) unpacked and named "alloy".
"""

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import install_release

GH = 'https://github.com/grafana/alloy/releases/download/v{version}'

SPEC = {'name': 'alloy',
        'url': GH + '/alloy-{os}-{arch}{exe}.zip',
        'ext': {'*': 'zip'},
        'member': 'alloy-{os}-{arch}{exe}',
        'checksum': {'list': GH + '/SHA256SUMS'},
        'unsupported': [['windows', 'arm64']]}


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
        """Download, verify and unpack the pinned Grafana Alloy for this OS and CPU."""
        return install_release(self, ctx, params, cmd, SPEC)
