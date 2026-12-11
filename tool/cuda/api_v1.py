"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import json
import os
import re
import subprocess
import sys

from tool_c393ba5c6fa14f66.api.ctool import InitCTool


def header_versions(output):
    """
    The versions in the header of nvidia-smi's plain output, on one line of every driver's table:
    "NVIDIA-SMI 535.183.01   Driver Version: 535.183.01   CUDA Version: 12.2". An older driver's nvidia-smi has no
    --version (535: "Option --version is not recognized"), so this is how its versions are read. Only what the header
    says is returned: {'nvidia-smi version', 'driver version', 'cuda version'}.
    """

    versions = {}
    for key, pattern in [('nvidia-smi version', r'NVIDIA-SMI\s+([0-9][0-9.]*)'),
                         ('driver version', r'Driver Version:\s*([0-9][0-9.]*)'),
                         ('cuda version', r'CUDA Version:\s*([0-9][0-9.]*)')]:
        m = re.search(pattern, output or '')
        if m:
            versions[key] = m.group(1)
    return versions

# Run as python -I -c <this> <libcuda>: what the CUDA driver says through its library, as one JSON line
DRIVER_PROBE = r"""
import ctypes, json, sys
out = {}
try:
    lib = ctypes.CDLL(sys.argv[1])
except OSError as e:
    print(json.dumps({'error': 'cannot load %s: %s' % (sys.argv[1], e)}))
    sys.exit(0)
v = ctypes.c_int(0)
out['driver_version'] = v.value if lib.cuDriverGetVersion(ctypes.byref(v)) == 0 else None
out['init'] = int(lib.cuInit(0))
devices = []
if out['init'] == 0:
    n = ctypes.c_int(0)
    lib.cuDeviceGetCount(ctypes.byref(n))
    total = getattr(lib, 'cuDeviceTotalMem_v2', None) or lib.cuDeviceTotalMem
    for i in range(n.value):
        d = ctypes.c_int(0)
        lib.cuDeviceGet(ctypes.byref(d), i)
        name = ctypes.create_string_buffer(256)
        lib.cuDeviceGetName(name, 256, d)
        major, minor, integrated = ctypes.c_int(0), ctypes.c_int(0), ctypes.c_int(0)
        lib.cuDeviceGetAttribute(ctypes.byref(major), 75, d)        # CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR
        lib.cuDeviceGetAttribute(ctypes.byref(minor), 76, d)        # ..._MINOR
        lib.cuDeviceGetAttribute(ctypes.byref(integrated), 18, d)   # CU_DEVICE_ATTRIBUTE_INTEGRATED
        mem = ctypes.c_size_t(0)
        total(ctypes.byref(mem), d)
        devices.append({'index': i, 'name': name.value.decode('utf-8', 'replace'), 'compute_cap': '%d.%d' % (major.value, minor.value),
                        'memory.total': mem.value, 'integrated': bool(integrated.value)})
out['devices'] = devices
print(json.dumps(out))
"""


def is_libcuda(path):
    """A driver's CUDA library (libcuda.so.1) rather than nvidia-smi."""
    return os.path.basename(str(path or '').lstrip('!')).startswith('libcuda')


def tegra_release(path = '/etc/nv_tegra_release', compatible = '/proc/device-tree/compatible'):
    """
    Jetson Linux (L4T) of a Jetson, or None: {'release': '35.4.1', 'major': 35, 'board': 't186ref', 'soc': 'tegra194'}
    from its first line ("# R35 (release), REVISION: 4.1, GCID: ..., BOARD: t186ref, ...") and the device tree.
    """
    try:
        with open(path, encoding = 'utf-8', errors = 'replace') as f:
            line = f.readline()
    except OSError:
        return None
    m = re.search(r'R(\d+)\s*\(release\),\s*REVISION:\s*([0-9.]+)', line)
    if not m:
        return None
    out = {'release': f'{m.group(1)}.{m.group(2)}', 'major': int(m.group(1))}
    b = re.search(r'BOARD:\s*([^,\s]+)', line)
    if b:
        out['board'] = b.group(1)
    try:
        with open(compatible, 'rb') as f:
            names = f.read().decode('utf-8', 'replace').split('\0')
        soc = [n.split(',', 1)[1] for n in names if n.startswith('nvidia,tegra')]
        if soc:
            out['soc'] = soc[0]
    except OSError:
        pass
    return out


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)
        self._drivers = {}

    ############################################################
    def update_paths(self, ctx, paths, params = None):
        """nvidia-smi where there is one; the driver's CUDA library (libcuda.so.1) only where there is none."""
        smi = [p for p in paths if not is_libcuda(p)]
        return {'return': 0, 'paths': smi or paths}

    ############################################################
    def detect_versions(self, ctx, paths, params = None):
        """The CUDA version of a driver without nvidia-smi: cuDriverGetVersion of its library (DRIVER_PROBE)."""
        if not paths or not all(is_libcuda(p) for p in paths):
            return {'return': 0}
        found = {}
        for candidate in paths:
            info = self._driver(candidate.lstrip('!'))
            if info.get('cuda_version'):
                found[candidate] = {'output': f'CUDA Version : {info["cuda_version"]}'}
        return {'return': 0, 'found_paths_with_versions': found}

    def _driver(self, path):
        """What the driver's library at path says (DRIVER_PROBE in a process of its own: cuInit stays out of this one)."""
        if path not in self._drivers:
            try:
                r = subprocess.run([sys.executable, '-I', '-c', DRIVER_PROBE, path], capture_output = True, text = True,
                                   timeout = 120, stdin = subprocess.DEVNULL)
                lines = [x for x in r.stdout.splitlines() if x.startswith('{')]
                info = json.loads(lines[-1]) if lines else {'error': (r.stderr or r.stdout or '').strip()[-300:] or 'no answer'}
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                info = {'error': str(e)}
            v = info.get('driver_version')
            if v:
                info['cuda_version'] = f'{v // 1000}.{(v % 1000) // 10}'
            self._drivers[path] = info
        return self._drivers[path]

    def _access_note(self, ctx):
        """Why the GPU's device files refuse this user (detect-targets: the cuda target's devices: and their group)."""
        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'detect-targets,652bc8a3853d4077',
                            'only': 'cuda', 'con': False, 'quiet': True})
        if r.get('return', 1) > 0:
            return ''
        return (((r.get('probes') or {}).get('cuda') or {}).get('access') or {}).get('note') or ''

    def _driver_features(self, ctx, p):
        """The features of a driver without nvidia-smi, as nvidia-smi's give them: versions, devices, compute caps."""
        info = self._driver(p['path'].lstrip('!'))
        if info.get('error') or not info.get('cuda_version'):
            return self.cm.error(f'the CUDA driver library {p["path"]}: {info.get("error") or "no CUDA version"}')
        features = p.setdefault('features', {})
        versions = features.setdefault('versions', {})
        versions['cuda version'] = info['cuda_version']
        versions['cuda_version_int'] = int(info['cuda_version'].replace('.', ''))
        features['driver_library'] = p['path'].lstrip('!')
        tegra = tegra_release()
        if tegra:
            features['tegra'] = tegra
            versions['jetson linux'] = tegra['release']
        if info.get('init') != 0:
            note = self._access_note(ctx)
            return self.cm.error(f'the CUDA driver (CUDA {info["cuda_version"]}, {p["path"]}) has no GPU this user can use: '
                                 f'cuInit answered {info.get("init")}' + (f' - {note}' if note else ''))
        devices = info.get('devices') or []
        caps = []
        for d in devices:
            d['compute_cap_int'] = int(d['compute_cap'].replace('.', ''))
            caps.append(d['compute_cap_int'])
        features['devices'] = devices
        features['compute_cap_int_min'] = min(caps) if caps else None
        features['compute_cap_int_max'] = max(caps) if caps else None
        return {'return': 0}


    ############################################################
    def check_features(self,
                       ctx: dict,
                       paths: list,
                       params: dict,
    ):
        """
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TOOL cuda api_v1 check_features")

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        _with = params.get('with', {})
        env = _with.get('env', {})
        timeout = _with.get('timeout')

        for p in paths:
            # A driver without nvidia-smi (Jetson Linux): what its CUDA library says
            if is_libcuda(p['path']):
                r = self._driver_features(ctx, p)
                if self.cm.catch_error(r): return r
                continue

            # Parsing standard output
            output = p['output'].split('\n')

            versions = {}

            features = p.setdefault('features', {})

            for o in output:
                oo = o.split(':')

                if len(oo) == 2:
                    versions[oo[0].strip().lower()] = oo[1].strip().lower()

            # An older driver's nvidia-smi has no --version (535): the versions are in the header of its plain output
            if not versions.get('cuda version', '')[:1].isdigit() and not versions.get('cuda umd version'):
                versions.update(header_versions(p['output']))

            # Drivers 610+ deprecate "DRIVER version" and "CUDA version" (their value is
            # 'Deprecated, see "KMD version" instead') in favour of "KMD version" and
            # "CUDA UMD version": keep the old keys meaningful for the tools that read them
            for old_key, new_key in [('cuda version', 'cuda umd version'), ('driver version', 'kmd version')]:
                value = versions.get(old_key, '')
                if versions.get(new_key) and not value[:1].isdigit():
                    versions[old_key] = versions[new_key]

            if versions:
                features_versions = features.setdefault('versions', {})
                features_versions.update(versions)

            # Checking devices
            nvidia_smi_path = self.cm.q(p['path']) # path to nvidia-smi

            nvidia_smi_cmd = nvidia_smi_path + ' --query-gpu=index,name,uuid,pci.bus_id,driver_version,memory.total,compute_cap --format=csv'

            ii = {'category': 'task,c36be4b9314a45e0',
                  'command': 'run',
                  'ctx': ctx,
                  'arg1': 'cmd,c9ba0a88df394d7f',
                  'cmd': nvidia_smi_cmd,
                  'env': env,
                  'timeout': timeout,
                  'con': con, 
                  'quiet': quiet,
                  'verbose': verbose, 
                  'text_cmd': 'RUN:', 
                  'capture_output': True,

                  # Important to be able to continue processing detect/install/build
                  'fail_if_nonzero_return_code': False, 
            }

            rx = self.cm.access(ii)
            if self.cm.catch_error(rx): return rx

            returncode = rx['returncode']                                            

            if returncode != 0:
                # its device files may refuse this user (their group): say which and how to join it
                note = self._access_note(ctx)
                return self.cm.error(f'failed to detect CUDA capabilties using CMD "{nvidia_smi_cmd}" in "{__file__}"'
                                     + (f' - {note}' if note else ''))

            if returncode == 0:
                import csv
                from io import StringIO

                reader = csv.DictReader(StringIO(rx['stdout']))

                devices = list(reader)

                updated_devices = clean_devices(devices)

                # Check capacity
                compute_cap_int_min = None
                compute_cap_int_max = None
                for device in updated_devices:
                    compute_cap = device.get('compute_cap')
                    compute_cap_int = int(compute_cap.replace('.',''))
                    device['compute_cap_int'] = compute_cap_int

                    if not compute_cap_int_min or compute_cap_int_min > compute_cap_int:
                        compute_cap_int_min = compute_cap_int
                    if not compute_cap_int_max or compute_cap_int_max < compute_cap_int:
                        compute_cap_int_max = compute_cap_int

                features['compute_cap_int_min'] = compute_cap_int_min
                features['compute_cap_int_max'] = compute_cap_int_max

                features['devices'] = updated_devices

                # process versions to simplify further analysis
                cuda_version = features.get('versions',{}).get('cuda version')
                if cuda_version and cuda_version.replace('.', '').isdigit():
                    features['versions']['cuda_version_int'] = int(cuda_version.replace('.',''))

        return {'return':0, 'paths':paths}

def clean_devices(devices):
    import re

    cleaned_devices = []

    for device in devices:
        cleaned = {}

        for raw_key, raw_value in device.items():
            key = raw_key.strip()
            value = raw_value.strip()

            # Keep cleaned original key/value
            if key == 'index':
                value = int(value)

            cleaned[key] = value

            # Detect keys with [MiB]
            match = re.search(r"\[MiB\]", key)
            if match:
                # Remove [MiB] from key and normalize spacing
                new_key = re.sub(r"\s*\[MiB\]", "", key).strip()

                # Parse leading numeric part from value like "4096 MiB"
                num_match = re.match(r"^\s*(\d+)", value)
                if num_match:
                    mib_value = int(num_match.group(1))
                    cleaned[new_key] = mib_value * 1024 * 1024

        cleaned_devices.append(cleaned)

    return cleaned_devices

