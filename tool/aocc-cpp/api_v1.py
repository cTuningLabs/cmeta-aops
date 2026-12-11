"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os

from tool_c393ba5c6fa14f66.api.ctool import InitCTool


def archiver(path_bin):
    """The archiver of the installation, as tool/clang takes it: llvm-ar beside the compiler (AOCC ships it), else ar
    there; None when there is none (a static library cannot be made then)."""
    for name in ('llvm-ar', 'ar'):
        path = os.path.join(path_bin, name)
        if os.path.isfile(path):
            return path
    return None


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
        """The folders of the installation clang++ belongs to and its archiver (tool_lib), as tool/aocc gives them for
        clang: a C++ program's static library (lib-xopenme) is made with it."""
        for p in paths:
            features = p.setdefault('features', {})
            fpaths = features.setdefault('paths', {})
            path_bin = os.path.dirname(os.path.realpath(p['path']))
            fpaths['bin'] = path_bin
            fpaths['qbin'] = self.cm.q(path_bin)
            fpaths['home'] = os.path.dirname(path_bin)
            fpaths['qhome'] = self.cm.q(fpaths['home'])
            tool_lib = archiver(path_bin)
            if not tool_lib:
                return self.cm.error(f'no archiver (llvm-ar, ar) beside the compiler in "{path_bin}"')
            fpaths['tool_lib'] = tool_lib
            fpaths['qtool_lib'] = self.cm.q(tool_lib)
        return {'return': 0, 'paths': paths}
