"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import copy
import os

from task_c36be4b9314a45e0.api.ctask import InitCTask, intel_gpu_on_pci

INTEL_GPU_RUNTIME = 'intel-gpu-runtime,1fce5a1fbba34a81'
ROCM = 'rocm,b2584c1c8e984202'

# AMD's OpenCL runtime registered with the system (AMD's packages, a distribution's rocm-opencl-icd)
AMD_SYSTEM_ICDS = '/etc/OpenCL/vendors/amdocl*.icd'

# Mesa's rusticl registered with the system (a distribution's mesa-opencl-icd)
RUSTICL_SYSTEM_ICDS = '/etc/OpenCL/vendors/rusticl*.icd'


def render_drivers(drm = '/sys/class/drm'):
    """{render node: its kernel driver} of this machine."""
    import glob
    found = {}
    for node in sorted(glob.glob(os.path.join(drm, 'renderD*'))):
        driver = os.path.join(node, 'device', 'driver')
        if os.path.exists(driver):
            found['/dev/dri/' + os.path.basename(node)] = os.path.basename(os.path.realpath(driver))
    return found


def amd_gpu_on_drm(drm = '/sys/class/drm'):
    """Whether an AMD GPU driven by amdgpu is a DRM card (vendor 0x1002), as detect-targets' probes read it."""
    import glob
    for card in glob.glob(os.path.join(drm, 'card[0-9]*')):
        dev = os.path.join(card, 'device')
        try:
            with open(os.path.join(dev, 'vendor')) as f:
                vendor = f.read().strip().lower()
        except OSError:
            continue
        driver = os.path.basename(os.path.realpath(os.path.join(dev, 'driver'))) if os.path.exists(os.path.join(dev, 'driver')) else ''
        if vendor == '0x1002' and driver == 'amdgpu':
            return True
    return False


class CTask(InitCTask):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def intel_gpu_runtime(self, ctx, desc = None, params = {}, extra_desc_params = None):
        """
        On Linux x86_64 with an Intel GPU, set up Intel's GPU compute runtime (detected, else
        installed without root): it exports its ICD (OCL_ICD_FILENAMES), so OpenCL lists the
        Intel GPU next to the others. --use.target--opencl.skip_intel_runtime skips it.
        """

        host = ctx['tasks']['global']['host']['os']
        if host['uname'] != 'linux' or host.get('uarch') != 'amd64' or params.get('skip_intel_runtime'):
            return {'return': 0}
        if not intel_gpu_on_pci():
            return {'return': 0}

        c = ctx['control']
        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'ctx': ctx,
                            'arg1': 'setup,a2f9b61079ce4333', 'name': INTEL_GPU_RUNTIME,
                            'con': c.get('con', False), 'quiet': c.get('quiet', False), 'verbose': c.get('verbose', False)})
        if self.cm.catch_error(r): return r

        return {'return': 0}

    ############################################################
    def amd_gpu_runtime(self, ctx, desc = None, params = {}, extra_desc_params = None):
        """
        On Linux x86_64 with an AMD GPU (amdgpu) that no OpenCL runtime of the system serves (no
        /etc/OpenCL/vendors/amdocl*.icd: a distribution's partial ROCm brings none), AMD's OpenCL runtime of AMD's
        Python distribution of ROCm (tool/rocm, 10 or newer: detected, else installed without root): tool/rocm exports
        a folder of ICD files with it (OCL_ICD_VENDORS), so OpenCL lists the AMD GPU next to the others (2026-11-29, a Radeon 860M on Ubuntu
        26.04: "AMD Accelerated Parallel Processing", OpenCL 2.1). --use.target--opencl.skip_amd_runtime skips it.
        """

        import glob

        host = ctx['tasks']['global']['host']['os']
        if host['uname'] != 'linux' or host.get('uarch') != 'amd64' or params.get('skip_amd_runtime'):
            return {'return': 0}
        if not amd_gpu_on_drm() or glob.glob(AMD_SYSTEM_ICDS):
            return {'return': 0}

        c = ctx['control']
        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'ctx': ctx,
                            'arg1': 'setup,a2f9b61079ce4333', 'name': ROCM, 'version': '>=10.0', 'with': {'opencl': True},
                            'con': c.get('con', False), 'quiet': c.get('quiet', False), 'verbose': c.get('verbose', False)})
        if self.cm.catch_error(r): return r

        return {'return': 0}

    ############################################################
    def mesa_rusticl(self, ctx, desc = None, params = {}, extra_desc_params = None):
        """
        On Linux with Mesa's rusticl registered (/etc/OpenCL/vendors/rusticl*.icd) and a GPU whose kernel driver is in
        rusticl_drivers (_desc.yaml) - a GPU no vendor runtime serves - export RUSTICL_ENABLE with their rusticl drivers
        for the steps that follow (tool/opencl's probe, the program's run): rusticl lists no device without it. A
        RUSTICL_ENABLE set already (the environment, a step before such as ext2's opencl-mesa) is kept as it is.
        --use.target--opencl.skip_rusticl skips it.
        """

        import glob

        host = ctx['tasks']['global']['host']['os']
        if host['uname'] != 'linux' or params.get('skip_rusticl'):
            return {'return': 0}
        env = ctx['tasks'].setdefault('aggregated', {}).setdefault('env', {})
        if os.environ.get('RUSTICL_ENABLE') or env.get('RUSTICL_ENABLE') or not glob.glob(RUSTICL_SYSTEM_ICDS):
            return {'return': 0}

        table = (desc or {}).get('rusticl_drivers') or {}
        devices = render_drivers()
        enable = []
        for driver in devices.values():
            name = table.get(driver)
            if name and name not in enable:
                enable.append(name)
        if not enable:
            return {'return': 0}
        env['RUSTICL_ENABLE'] = ','.join(enable)

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)
        if con and verbose:
            print(f'INFO: target--opencl: RUSTICL_ENABLE={env["RUSTICL_ENABLE"]} (Mesa\'s rusticl for '
                  f'{", ".join(n for n, d in devices.items() if d in table)})')
        denied = [n for n, d in devices.items() if d in table and not os.access(n, os.R_OK | os.W_OK)]
        if con and denied:
            print(f'cMeta warning: target--opencl: this user cannot open {", ".join(denied)}: OpenCL will list no device '
                  f'there - the render group (a new login takes it)')

        return {'return': 0}

    ############################################################
    def run(self,
            ctx: dict,        # cMeta context
            **kwargs
    ):
        """
        The OpenCL platforms and devices of this machine as the target's features (from
        tool/opencl). Fails without any device, and when only CPU devices (Intel's CPU runtime,
        PoCL) exist: an opencl run there would compute on the CPU. --use.target--opencl.allow_cpu
        accepts them.

        Returns:
            dict: A cMeta dictionary with the following keys:
                - **return** (int): 0 if success, >0 if error.
                - **error** (str): Error message if `return > 0`.
                - **features** (dict): platforms, devices, gpus, vendors, version, paths.library.
        """

        features = ctx['tasks']['global']['opencl']['features']

        r = self._check(ctx, features, kwargs)
        if self.cm.catch_error(r): return r

        return {'return': 0, 'features': features}

    ############################################################
    def _check(self, ctx, features, params):
        """A GPU among the OpenCL devices, or CPU devices with allow_cpu."""

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)
        space = '  ' * ctx['tasks']['nested_call'] if verbose else ''

        devices = features.get('devices', [])
        if not devices:
            x = features.get('error') or 'the OpenCL library lists no device'
            return self.cm.error(f'no OpenCL device found ({x}): install or update the GPU driver '
                                 f'(on Linux also the ICD loader: "cx tool setup opencl --install")')

        if not features.get('gpus'):
            names = ', '.join(f'{d["name"]} ({d["platform"]})' for d in devices)
            if not params.get('allow_cpu'):
                return self.cm.error(f'OpenCL sees no GPU, only {names}: an opencl run would compute on the CPU. '
                                     f'Install the GPU\'s driver, or accept them with --use.target--opencl.allow_cpu')
            if con:
                print ('')
                print (f'{space}WARNING: OpenCL sees no GPU, only {names}: allowed (allow_cpu)')

        return {'return': 0}

    ############################################################
    def finish_dynamic_result(self,
                              ctx: dict,
                              result: dict = {},
                              params: dict = {},
    ):
        """
        A cached target keeps the devices of the run that created the entry; tool/opencl was set
        up again in this call ('uses'), so its features describe this machine now, and are checked
        again.
        """

        features = ctx['tasks']['global'].get('opencl', {}).get('features')
        if features:
            result['features'] = copy.deepcopy(features)

            r = self._check(ctx, features, params)
            if self.cm.catch_error(r): return r

        return {'return': 0, 'result': result}
