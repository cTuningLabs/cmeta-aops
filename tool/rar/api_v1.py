"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import install_rarlab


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
        """
        RARLAB's package of this system (pinned by SHA-256 in _desc.yaml) -> rar in the tool's cache entry. Only when
        no rar was found: an installed WinRAR is found first (extra_paths) and never written to.
        """

        version = params.get('version_simple') or str(self.cdesc.get('default_version') or '')
        if not version:
            return self.cm.error('rar needs a version (--version=7.23): _desc.yaml pins the default one')

        return install_rarlab(self, ctx, params, 'rar', self.cdesc.get('release') or {}, version)
