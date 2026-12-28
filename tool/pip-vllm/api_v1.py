"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

"cx tool setup pip vllm": the vLLM wheel for the target compute.

vLLM publishes wheels for Linux (x86_64, aarch64) and macOS (Apple silicon, CPU), none for
Windows (use WSL2 or Docker). PyPI's wheel is the CUDA 13.0 build; the other builds live in
vLLM's per-release indexes https://wheels.vllm.ai/<version>/<variant> and carry a local
version (0.30.0+cu129, 0.30.0+cpu), which pip prefers over PyPI's plain 0.30.0:

  cuda   the release's CUDA builds are read from /<version>/ (cu129 + cu130 to 0.32, cu130 for 0.33-0.34,
         cu132 from 0.35) and the newest one the driver runs is taken: the one whose wheels carry no local version
         is PyPI's (torch from PyPI), another one is /<version>/<build> + torch from download.pytorch.org/whl/<build>
         with the wheel's local version pinned (0.32.0+cu129); a release with no build for the driver is refused
         (--with.cuda_build=<build> forces one)
  cpu    /<version>/cpu (+ torch +cpu from download.pytorch.org/whl/cpu on Linux);
         Linux wheels need glibc 2.39 (0.30.0), the macOS wheel Python 3.12 and macOS 14
  rocm   /rocm/<version>/<build> (Python 3.12): the build folder is read from the release's listing
         (rocm100 for 0.34.0; rocm723 earlier) and the wheel's local version pinned (0.34.0+rocm100)
  xpu    /<version>/xpu + download.pytorch.org/whl/xpu

The per-release index needs the version: without --version the newest vLLM on PyPI is used
(and recorded as the version of this setup).
"""

import json
import os
import platform
import re

from tool_c393ba5c6fa14f66.api.ctool import InitCTool

WHEELS = 'https://wheels.vllm.ai'
TORCH_INDEX = 'https://download.pytorch.org/whl'


def newest_on_pypi(package, timeout = 30):
    import urllib.request
    try:
        with urllib.request.urlopen(f'https://pypi.org/pypi/{package}/json', timeout = timeout) as r:
            return json.loads(r.read().decode('utf-8'))['info']['version']
    except Exception:
        return None


def rocm_builds_in(html):
    """The ROCm builds in the listing of a release's ROCm index (https://wheels.vllm.ai/rocm/<version>/): ['rocm100']."""
    return sorted(set(re.findall(r'href="(rocm\d+)/"', str(html or ''))))


def rocm_builds(version, timeout = 30):
    """
    The ROCm builds vLLM publishes for a release - the folders of https://wheels.vllm.ai/rocm/<version>/ (rocm100 for
    0.34.0; the folder rocm723 the code once assumed is not there: pip then took PyPI's CUDA wheel without a word, and
    vLLM found no platform - "Device string must not be empty", MI300X, 2026-11-26) - or None when it cannot be read.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(f'{WHEELS}/rocm/{version}/', timeout = timeout) as r:
            return rocm_builds_in(r.read().decode('utf-8', 'replace'))
    except Exception:
        return None


def cuda_builds_in(html):
    """The CUDA builds in the listing of a release's index (https://wheels.vllm.ai/<version>/): ['cu129', 'cu130']."""
    return sorted(set(re.findall(r'href="(cu\d{3,})/"', str(html or ''))), key = cuda_of_build)


def cuda_of_build(build):
    """The CUDA version of a build folder as (major, minor): cu129 -> (12, 9), cu130 -> (13, 0), cu132 -> (13, 2)."""
    digits = build[2:]
    return (int(digits[:2]), int(digits[2:] or 0))


def cuda_of_driver(cuda_driver):
    """The CUDA version a driver supports (nvidia-smi's "CUDA Version", 13.0) as (major, minor), or None."""
    m = re.match(r'^\s*(\d+)(?:\.(\d+))?', str(cuda_driver or ''))
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None


def cuda_build_for(builds, cuda_driver):
    """The newest of a release's CUDA builds the driver runs (its CUDA not newer than the driver's), or None."""
    driver = cuda_of_driver(cuda_driver)
    fits = [b for b in builds if driver is None or cuda_of_build(b) <= driver]
    return fits[-1] if fits else None


def cuda_build_has_local_version(html, version, build):
    """True when the build's wheels carry a local version (vllm-0.32.0+cu129-...whl): the release's other builds;
    the build whose wheels have none (vllm-0.34.0-...whl) is the one PyPI has."""
    text = str(html or '').replace('%2B', '+')
    return f'vllm-{version}+{build}-' in text


def read_url(url, timeout = 30):
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout = timeout) as r:
            return r.read().decode('utf-8', 'replace')
    except Exception:
        return None


def vllm_indexes(version, compute, uname, cuda_driver = None, rocm_build = None, cuda_build = None):
    """(extra index URLs, a note) for this vLLM version, compute and OS - or raise ValueError. rocm_build: the ROCm
    build of the release (rocm_builds). cuda_build: the CUDA build of the release chosen for the driver
    ({'build': 'cu130', 'pypi': True when its wheels are PyPI's}); without it the rule of before (CUDA 12 -> cu129,
    else PyPI)."""
    if uname == 'windows':
        raise ValueError('vLLM publishes no Windows wheels and does not support Windows natively: '
                         'run it in WSL2 (the same cMeta commands) or in Docker (vllm/vllm-openai)')

    if 'rocm' in compute:
        if not rocm_build:
            raise ValueError(f'vLLM {version}: no ROCm build named (see https://wheels.vllm.ai/rocm/{version}/)')
        return [f'{WHEELS}/rocm/{version}/{rocm_build}'], f'its ROCm build {rocm_build} (the wheels need Python 3.12)'

    if 'xpu' in compute:
        return [f'{WHEELS}/{version}/xpu', f'{TORCH_INDEX}/xpu'], 'the XPU wheels need Python 3.12'

    if 'cuda' in compute and uname == 'linux' and cuda_build:
        build = cuda_build['build']
        cuda = '.'.join(str(x) for x in cuda_of_build(build))
        if cuda_build.get('pypi'):
            return [], f'its CUDA {cuda} build (PyPI; the driver supports CUDA {cuda_driver or "unknown"})'
        return [f'{WHEELS}/{version}/{build}', f'{TORCH_INDEX}/{build}'], \
               f'its CUDA {cuda} build {build} (the driver supports CUDA {cuda_driver or "unknown"})'

    if 'cuda' in compute and uname == 'linux':
        major = None
        try:
            major = int(str(cuda_driver).split('.')[0]) if cuda_driver else None
        except ValueError:
            major = None
        if major is not None and major < 13:
            return [f'{WHEELS}/{version}/cu129', f'{TORCH_INDEX}/cu129'], \
                   f'the driver supports CUDA {cuda_driver}: the CUDA 12.9 build of vLLM'
        return [], 'the CUDA 13.0 build of vLLM (PyPI; the driver must support CUDA 13)'

    # CPU (Linux, macOS); Metal has no vLLM backend here (vllm-metal is a separate project)
    indexes = [f'{WHEELS}/{version}/cpu']
    if uname == 'linux':
        indexes.append(f'{TORCH_INDEX}/cpu')
    return indexes, 'the CPU build of vLLM'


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
        Add vLLM's wheel index (and torch's) for the target compute to pip's flags.
        """

        _global = ctx['tasks']['global']
        uname = _global['host']['os']['uname']

        target = _global.get('target', {})
        compute = target.get('compute') or ['cpu']

        _with = params.setdefault('with', {})

        post_flags = _with.get('post_flags') or ''
        if '--index-url' in post_flags or '--extra-index-url' in post_flags:
            # The user chose the indexes
            return {'return': 0}

        version = params.get('version')
        if version and version[0].isdigit() and not any(c in version for c in '<>=*!~'):
            simple = version
        elif not version:
            simple = newest_on_pypi('vllm')
            if not simple:
                return self.cm.error('cannot read the newest vLLM version from PyPI: pass --version=<x.y.z>')
            params['version'] = simple
        else:
            return self.cm.error(f'the vLLM wheel indexes need an exact version (got "{version}")')

        cuda_driver = target.get('features', {}).get('cuda', {}).get('versions', {}).get('cuda version')

        # ROCm: the build folder of this release, from its listing (never a name assumed), and the wheel's local
        # version pinned - pip can then take no other vLLM (PyPI's is the CUDA build)
        rocm_build = None
        if 'rocm' in compute and uname != 'windows':
            builds = rocm_builds(simple)
            if builds is None:
                return self.cm.error(f"cannot read vLLM's ROCm index for {simple} ({WHEELS}/rocm/{simple}/): no network?")
            if not builds:
                return self.cm.error(f'vLLM publishes no ROCm wheels for {simple} ({WHEELS}/rocm/{simple}/): ask for a release that has them (--version)')
            asked = str(_with.get('rocm_build') or '').strip()
            if asked and asked not in builds:
                return self.cm.error(f'vLLM {simple} has no ROCm build "{asked}" - it has: {", ".join(builds)}')
            if not asked and len(builds) > 1:
                return self.cm.error(f'vLLM {simple} has several ROCm builds ({", ".join(builds)}): choose one with --with.rocm_build=<build>')
            rocm_build = asked or builds[0]
            params['version'] = f'{simple}+{rocm_build}'

        # CUDA on Linux: the release's CUDA builds from its listing, the newest one the driver runs. PyPI's build moves
        # with the releases (CUDA 13.0 to 0.34, 13.2 from 0.35): a driver of CUDA 13.0 (580, a DGX Spark) refused the
        # PTX of 0.36 ("compiled with an unsupported toolchain", 2026-12-28) - such a release is refused here instead
        cuda_build = None
        if 'cuda' in compute and 'rocm' not in compute and uname == 'linux':
            listing = read_url(f'{WHEELS}/{simple}/')
            if listing is None:
                return self.cm.error(f"cannot read vLLM's index for {simple} ({WHEELS}/{simple}/): no network?")
            builds = cuda_builds_in(listing)
            if not builds:
                return self.cm.error(f'vLLM {simple} lists no CUDA build in {WHEELS}/{simple}/')
            asked = str(_with.get('cuda_build') or '').strip()
            if asked and asked not in builds:
                return self.cm.error(f'vLLM {simple} has no CUDA build "{asked}" - it has: {", ".join(builds)}')
            build = asked or cuda_build_for(builds, cuda_driver)
            if not build:
                cudas = ', '.join(f'{".".join(str(x) for x in cuda_of_build(b))} ({b})' for b in builds)
                return self.cm.error(f'vLLM {simple} is built for CUDA {cudas} only and the driver supports '
                                     f'CUDA {cuda_driver}: its kernels would not load - ask for an older vLLM '
                                     f'(--version), update the driver, or force a build with --with.cuda_build=<build>')
            wheels = read_url(f'{WHEELS}/{simple}/{build}/vllm/')
            if wheels is None:
                return self.cm.error(f"cannot read vLLM's {build} wheels for {simple} ({WHEELS}/{simple}/{build}/vllm/)")
            local = cuda_build_has_local_version(wheels, simple, build)
            cuda_build = {'build': build, 'pypi': not local}
            if local:
                # the wheel's local version pinned: pip can then take no other vLLM (PyPI's is another CUDA build)
                params['version'] = f'{simple}+{build}'

        try:
            indexes, note = vllm_indexes(simple, compute, uname, cuda_driver, rocm_build, cuda_build)
        except ValueError as e:
            return self.cm.error(str(e))

        python_version = _global.get('python', {}).get('version', '')
        try:
            py = tuple(int(x) for x in python_version.split('.')[:2])
        except ValueError:
            py = ()
        if py and not ((3, 10) <= py < (3, 15)):
            return self.cm.error(f'vLLM {simple} supports Python 3.10-3.14 (the selected Python is {python_version}): '
                                 f'add --use.python.version=">=3.10,<3.15" or set up another Python')
        if uname == 'darwin' and not python_version.startswith('3.12'):
            return self.cm.error(f'vLLM publishes its macOS wheel for Python 3.12 only (the selected Python is '
                                 f'{python_version or "unknown"}): add --use.python.version=3.12')
        if python_version == '3.14.1':
            note += '; Python 3.14.1 is excluded by torchvision - use another 3.14.x'

        if ctx['control'].get('con', False):
            print ('')
            print (f'INFO: vLLM {simple}: {note}')

        if indexes:
            flags = ' '.join(f'--extra-index-url {i}' for i in indexes)
            _with['post_flags'] = (post_flags + ' ' + flags).strip()

        variations = _with.setdefault('variations', {})
        variations['compute'] = sorted(set(variations.get('compute', [])) | set(compute))

        return {'return': 0}

    ############################################################
    def finish_dynamic_result(self,
                              ctx: dict,
                              result: dict = {},
                              params: dict = {},
    ):
        """
        On an AMD GPU whose family vLLM's ROCm wheels carry no code for (rocm_runs_as: of _desc.yaml), the ROCm runtime
        of the run that follows is shown the family they run as (HSA_OVERRIDE_GFX_VERSION) - also when this entry is
        reused. An override the user chose (--use.target--rocm.gfx_override) stays; --with.gfx_override=no sets none.
        """

        r = self.rocm_override(ctx, params)
        if r['return'] > 0:
            return r
        override = r.get('override')
        if override:
            result.setdefault('_aggregate', {}).setdefault('env', {})['HSA_OVERRIDE_GFX_VERSION'] = override['version']
            if ctx['control'].get('con', False):
                print ('')
                print (f'INFO: vLLM\'s ROCm wheels carry no code for {override["gfx"]}: the ROCm runtime sees the GPU as '
                       f'gfx version {override["version"]} (HSA_OVERRIDE_GFX_VERSION; --use.pip-vllm.with.gfx_override=no '
                       f'runs it as itself)')

        return {'return': 0, 'result': result}

    ############################################################
    def rocm_override(self, ctx, params):
        """{'override': {'gfx', 'version'}} when the GPU of a rocm target is in rocm_runs_as and nobody chose otherwise."""

        target = ctx['tasks']['global'].get('target', {})
        if 'rocm' not in (target.get('compute') or []):
            return {'return': 0}
        if str((params.get('with') or {}).get('gfx_override', '')).strip().lower() in ('no', 'none', 'false', '0'):
            return {'return': 0}

        rocm = (target.get('features') or {}).get('rocm') or {}
        if rocm.get('gfx_override') or os.environ.get('HSA_OVERRIDE_GFX_VERSION'):
            return {'return': 0}
        gfx = rocm.get('gfx_first') or (rocm.get('gfx') or [None])[0]
        if not gfx:
            return {'return': 0}

        r = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(self.module_path, '_desc'))
        if r['return'] > 0:
            return r
        runs_as = (r['data'].get('rocm_runs_as') or {}).get(gfx)
        if not runs_as or not runs_as.get('version'):
            return {'return': 0}

        return {'return': 0, 'override': {'gfx': gfx, 'version': str(runs_as['version'])}}
