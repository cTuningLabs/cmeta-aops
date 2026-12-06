"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import re
from pathlib import Path

from tool_c393ba5c6fa14f66.api.ctool import InitCTool

class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)


    ############################################################
    def detect_versions(self,
                        ctx: dict,
                        paths: dict,
                        params: dict = {},
    ):
        """
        """

        con = params.get('control', {}).get('con', False)
        quiet = params.get('control', {}).get('quiet', False)
        verbose = params.get('control', {}).get('verbose', False)

        found_paths_with_versions =  {}

        uname = ctx['tasks']['global']['host']['os']['uname']

        found_paths_with_version = {}

        for path in paths:
             path_lib = os.path.dirname(path)

             if uname == 'windows':
                 # Searching dynamic path
                 arch = os.path.basename(path_lib)
                 path_home = os.path.dirname(os.path.dirname(path_lib))
                 path_bin = os.path.join(path_home, 'bin', arch)
                 if not os.path.isdir(path_bin):
                     path_bin = os.path.join(path_home, 'bin')
             else:
                 path_home = os.path.dirname(path_lib)
                 path_bin = os.path.join(path_home, 'bin')

             # Check versions
             version = None

             file_versions = os.path.join(path_home, 'version.json')
             if os.path.isfile(file_versions):
                 # FGG: it may happen in Docker containers with CUDA - they don't ship version.json ...

                 r = self.cm.utils.files.read_file(file_versions)
                 if self.cm.catch_error(r): return r

                 d = r['data']

                 version = d.get('cuda',{}).get('version')

             if not version:
                 version = 'default'

             paths = {}

             if uname == 'windows':
                 paths['dynamic_lib'] = path_bin
                 paths['qdynamic_lib'] = self.cm.q(path_bin)
                 paths['dynamic_libs'] = [path_bin]
             else:
                 paths['dynamic_lib'] = path_lib
                 paths['qdynamic_lib'] = self.cm.q(path_lib)
                 paths['dynamic_libs'] = [path_lib]

             paths['lib'] = path_lib
             paths['qlib'] = self.cm.q(path_lib)
             paths['libs'] = [path_lib]

             paths['home'] = path_home
             paths['qhome'] = self.cm.q(path_home)

             path_include = os.path.join(path_home, 'include')

             if os.path.isdir(path_include):
                 paths['include'] = path_include
                 paths['qinclude'] = self.cm.q(path_include)

                 paths['includes'] = [path_include]

             features = {
               'paths': paths,
             }

             found_paths_with_versions[path] = {'output':version, 'features':features}

        return {'return':0, 'found_paths_with_versions':found_paths_with_versions}

    ############################################################
    def _redist_components(self, home):
        """The components of a toolkit tool/nvcc made from NVIDIA's archives (its cmeta-cuda-redist.json), else []."""
        r = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(home, 'cmeta-cuda-redist'))
        return list(((r.get('data') or {}).get('components') or {}).keys()) if r.get('return', 1) == 0 else []

    ############################################################
    def finish_dynamic_result(self,
                              ctx: dict,
                              result: dict = {},
                              params: dict = {},
    ):
        """
        """

        if result['return'] == 0 and not params.get('version_check', False):
            _with = params.get('with', {})

#            if not _with.get('static', False):
# FGG: we need it both for static and dynamic libs

            features = result['features']

            path_dyn_lib = features['paths']['dynamic_lib']

            if os.path.isdir(path_dyn_lib):
                features['paths']['found_dynamic_lib_paths'] = [path_dyn_lib]

            # A Jetson's toolkit with NVIDIA's CUDA upgrade package (tool/nvcc installed cuda_compat, its record says
            # so): the newer driver library of compat/ first, for what is built and run with it
            home = features['paths'].get('home') or ''
            compat = os.path.join(home, 'compat')
            if home and os.path.isdir(compat) and 'cuda_compat' in self._redist_components(home):
                features['paths']['compat'] = compat
                features['paths']['found_dynamic_lib_paths'] = [compat] + features['paths'].get('found_dynamic_lib_paths', [])

            lib_names = _with.get('lib_names')

            if lib_names:
                 features['lib_names'] = lib_names

        return {'return':0}

