"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import platform

from tool_c393ba5c6fa14f66.api.ctool import InitCTool

class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def check_params2(self,
                      ctx: dict,
                      params: dict,
                      cparams: dict,
    ):
        """
        """

        # A wheel source named by the user (--index-url in with.post_flags) is taken as it is, a Jetson too
        own_index = '--index-url' in str((params.get('with') or {}).get('post_flags') or '')

        # Call function in tool::pip / api_v1.py
        r = self.task_setup_tool_code._common_compute_init(
            ctx,
            params,
            skip_extras = True,
            cuda_vers = ['13.4', '13.2', '13.0', '12.9', '12.8', '12.6', '12.4', '12.1', '11.8'],
        )
        if r.get('return', 1) > 0 or own_index:
            return r
        return self._jetson(ctx) or r

    ############################################################
    def _jetson(self, ctx):
        """
        On a Jetson with CUDA (tool/cuda's features.tegra): an error that says why PyTorch's own wheels are not taken
        and what is (this tool's jetson: data for its Jetson Linux); None elsewhere. PyTorch's linux aarch64 wheels are
        built for servers (SBSA): on a Jetson they warn and run on the CPU (Jetson AGX Xavier, 2026-12-06).
        """
        target = ctx['tasks']['global'].get('target') or {}
        if 'cuda' not in str(target.get('compute') or ''):
            return None
        tegra = ((target.get('features') or {}).get('cuda') or {}).get('tegra')
        if not tegra:
            return None
        rd = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(self.module_path, '_desc'))
        data = (rd.get('data') or {}) if rd.get('return', 1) == 0 else {}
        row = (data.get('jetson') or {}).get(str(tegra.get('major')))
        gpu = (data.get('soc_gpu') or {}).get(tegra.get('soc') or '')
        text = (f'torch with CUDA on a Jetson (Jetson Linux {tegra.get("release")}, {tegra.get("soc") or "a Tegra"}): '
                f'PyTorch\'s wheels for Linux aarch64 are built for servers (SBSA) and do not use a Jetson\'s GPU. ')
        if row:
            text += (f'NVIDIA\'s for JetPack {row.get("jetpack")}: torch {row.get("torch")}, Python {row.get("python")}, '
                     f'{row.get("needs")}' + ('' if row.get('distributed') else ', without torch.distributed') +
                     f' - {row.get("wheels")}. ')
            if row.get('archs') and gpu and gpu not in row['archs']:
                text += (f'That wheel has GPU code for {" ".join(row["archs"])} only, not this Jetson\'s {gpu}: '
                         'PyTorch\'s own kernels fail there' +
                         (f'; NVIDIA\'s container {row["container"]} carries it' if row.get('container') else '') + '. ')
        else:
            text += f'This tool\'s jetson: data names no wheels for R{tegra.get("major")} (NVIDIA\'s pages say them). '
        text += ('Other ways: PyTorch built on the Jetson (cx program run build-pytorch), torch for its CPU (--compute=cpu), '
                 'or a wheel index of one\'s own (--with.post_flags="--index-url <index>")')
        return self.cm.error(text)
