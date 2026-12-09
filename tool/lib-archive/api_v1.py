"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/lib-archive - libarchive.so.13 found in the system's library folders (installed from the distribution's package
otherwise: _desc.yaml), as tool/lib-numa of cmeta-aops finds libnuma.
"""

import glob
import os
import re

from tool_c393ba5c6fa14f66.api.ctool import InitCTool

LIB_DIRS = ['/usr/lib/*-linux-gnu', '/usr/lib64', '/usr/lib', '/lib/*-linux-gnu', '/lib64', '/lib',
            '/usr/local/lib']

SONAME = 'libarchive.so.13'


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def detect(self,
               ctx: dict,
               params: dict = {},
    ):
        """
        libarchive.so.13 in the library folders (or --tool_path); the version is the one of the file it resolves to
        (libarchive.so.13.8.5 -> 13.8.5).
        """

        uname = ctx['tasks']['global']['host']['os']['uname']
        if uname != 'linux':
            return {'return': 0, 'parsed_paths_with_versions': []}

        candidates = [params['tool_path']] if params.get('tool_path') else []
        for d in LIB_DIRS:
            candidates += glob.glob(os.path.join(d, SONAME))

        parsed = []
        seen = set()
        for p in candidates:
            if not os.path.isfile(p):
                continue
            real = os.path.realpath(p)
            if real in seen:
                continue
            seen.add(real)
            m = re.search(r'libarchive\.so\.(\d+(?:\.\d+)*)$', os.path.basename(real))
            parsed.append({'path': p,
                           'detected_version': m.group(1) if m else '13',
                           'features': {'paths': {'lib': p, 'lib_dir': os.path.dirname(p), 'real': real}}})

        return {'return': 0, 'parsed_paths_with_versions': parsed}
