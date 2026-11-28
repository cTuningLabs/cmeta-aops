"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os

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
        RARLAB's package of this system -> unrar in the tool's cache entry; the package, its version and its pins are
        those of tool/rar (release_from). Only when no unrar was found: an installed WinRAR is found first.
        """

        ref = self.cdesc.get('release_from') or ''
        r = self.cm.access({'category': 'tool', 'command': 'find', 'arg1': ref, 'con': False})
        artifacts = (r.get('artifacts') or []) if r['return'] == 0 else []
        if len(artifacts) != 1:
            return self.cm.error(f'unrar takes its package from tool {ref}, which was not found')

        rd = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(artifacts[0]['path'], '_desc'))
        desc = (rd.get('data') or {}) if rd['return'] == 0 else {}

        version = params.get('version_simple') or str(desc.get('default_version') or '')
        if not version or not desc.get('release'):
            return self.cm.error(f'tool {ref} names no default_version or release block')

        return install_rarlab(self, ctx, params, 'unrar', desc['release'], version)
