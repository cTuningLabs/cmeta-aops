"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

posix-base: the base programs of a POSIX system a cMeta script relies on (see _desc.yaml). Each is looked up as the
system finds it - its PATH, with the folders of the bash found and the ones the tool declares first - and reported in
features.paths; features.missing lists the required ones that are not there.
"""

import os
import shutil

from tool_c393ba5c6fa14f66.api.ctool import InitCTool


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def check_features(self,
                       ctx: dict,
                       paths: list,
                       params: dict,
    ):
        """features.paths.<program> of every program present, features.missing of the required ones absent."""
        uname = ctx['tasks']['global']['host']['os']['uname']
        declared = [str(x) for x in ((self.cdesc.get('extra_paths') or {}).get(uname) or [])]
        required = [str(x) for x in self.cdesc.get('programs_required') or []]
        optional = [str(x) for x in self.cdesc.get('programs_optional') or []]
        for p in paths:
            features = p.setdefault('features', {})
            found = features.setdefault('paths', {})
            search = os.pathsep.join(f for f in [os.path.dirname(p['path'])] + declared +
                                     os.environ.get('PATH', '').split(os.pathsep) if f)
            for name in required + optional:
                path = shutil.which(name, path = search)
                if path:
                    found[name] = path
            features['missing'] = [n for n in required if n not in found]
        return {'return': 0, 'paths': paths}
