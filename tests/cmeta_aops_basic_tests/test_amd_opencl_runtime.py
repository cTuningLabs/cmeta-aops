"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

OpenCL on an AMD GPU that no OpenCL runtime of the system serves (2026-11-29, a Radeon 860M on Ubuntu 26.04: AMD's OpenCL
runtime of AMD's Python distribution of ROCm 10.2, given to the Khronos loader, listed "AMD Accelerated Parallel
Processing" and computed): tool/rocm finds the runtime of an installation in AMD's layouts and, set up with
--with.opencl, exports it; target--opencl asks for it on such a machine. Offline: stand-in folders and sysfs.
"""

import os
import sys
from types import SimpleNamespace

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def module(rel, replace):
    path = os.path.join(ROOT, *rel.split('/'))
    with open(path, encoding = 'utf-8') as f:
        src = f.read()
    for old, new in replace:
        src = src.replace(old, new)
    ns = {'__name__': 'under_test_' + rel.replace('/', '_').replace('-', '_').replace('.', '_'), '__file__': path}
    exec(compile(src, path, 'exec'), ns)
    return ns


def rocm():
    return module('tool/rocm/api_v1.py', [('from tool_c393ba5c6fa14f66.api.ctool import InitCTool',
                                           'class InitCTool:\n    def __init__(self, *a, **k):\n        pass')])


def touch(path):
    os.makedirs(os.path.dirname(str(path)), exist_ok = True)
    open(str(path), 'w').close()
    return str(path)


def test_the_runtime_of_amds_python_distribution_in_a_venv(tmp_path):
    h = rocm()
    site = tmp_path / 'venv' / 'lib' / 'python3.12' / 'site-packages'
    icd = touch(site / '_rocm_sdk_devel' / 'lib' / 'opencl' / 'libamdocl64.so')
    (site / '_rocm_sdk_core' / 'lib').mkdir(parents = True)
    assert h['opencl_runtime'](str(tmp_path / 'venv')) == (icd, [str(site / '_rocm_sdk_devel' / 'lib'), str(site / '_rocm_sdk_core' / 'lib')])


def test_the_runtime_of_the_sdk_root_and_of_amds_packages(tmp_path):
    h = rocm()
    site = tmp_path / 'site-packages'
    icd = touch(site / '_rocm_sdk_devel' / 'lib' / 'opencl' / 'libamdocl64.so')
    # found from the core's root (rocm-sdk's) and from the devel root alike
    assert h['opencl_runtime'](str(site / '_rocm_sdk_core'))[0] == icd
    assert h['opencl_runtime'](str(site / '_rocm_sdk_devel'))[0] == icd
    # /opt/rocm-7.x/lib/libamdocl64.so
    opt = tmp_path / 'opt' / 'rocm-7.0.2'
    icd = touch(opt / 'lib' / 'libamdocl64.so')
    assert h['opencl_runtime'](str(opt)) == (icd, [str(opt / 'lib')])
    # a distribution's partial ROCm (rocm-smi in /usr only), none
    assert h['opencl_runtime'](str(tmp_path / 'usr')) == (None, [])
    assert h['opencl_runtime'](None) == (None, [])


def test_the_export_with_opencl_only(tmp_path):
    h = rocm()
    t = h['CTool']()
    t.cm = SimpleNamespace(error = lambda e: {'return': 1, 'error': e})
    ctx = {'control': {'con': False}}
    site = tmp_path / 'venv' / 'lib' / 'python3.12' / 'site-packages'
    icd = touch(site / '_rocm_sdk_devel' / 'lib' / 'opencl' / 'libamdocl64.so')

    # an entry from before the feature (no "opencl" in its features): read again from its home
    result = {'version': '10.2.0', 'features': {'paths': {'home': str(tmp_path / 'venv')}}}
    r = t.finish_dynamic_result(ctx, result, {'with': {'opencl': True}})
    env = r['result']['_aggregate']['env']
    vendors = os.path.join(os.path.dirname(icd), 'cmeta-vendors')
    assert env['OCL_ICD_VENDORS'] == vendors and env['+LD_LIBRARY_PATH'] == [str(site / '_rocm_sdk_devel' / 'lib')]
    with open(os.path.join(vendors, 'amdocl64.icd')) as f:
        assert f.read().strip() == icd

    # not asked: nothing exported; asked of a ROCm without the runtime: an error
    result = {'features': {'paths': {'home': str(tmp_path / 'venv')}}}
    assert '_aggregate' not in (t.finish_dynamic_result(ctx, result, {}).get('result') or result)
    r = t.finish_dynamic_result(ctx, {'features': {'paths': {'home': str(tmp_path / 'usr')}}}, {'with': {'opencl': 'yes'}})
    assert r['return'] == 1 and 'no OpenCL runtime' in r['error']


def test_an_amd_gpu_on_drm(tmp_path):
    h = module('task/target--opencl/api_v1.py', [('from task_c36be4b9314a45e0.api.ctask import InitCTask, intel_gpu_on_pci',
                                                  'class InitCTask:\n    pass\nintel_gpu_on_pci = None')])
    drm = tmp_path / 'drm'
    dev = drm / 'card1' / 'device'
    touch(dev / 'vendor')
    (dev / 'vendor').write_text('0x1002\n')
    drivers = tmp_path / 'drivers'
    (drivers / 'amdgpu').mkdir(parents = True)
    if sys.platform == 'win32':
        pytest.skip('the driver is a symbolic link in sysfs')
    os.symlink(str(drivers / 'amdgpu'), str(dev / 'driver'))
    assert h['amd_gpu_on_drm'](str(drm)) is True
    (dev / 'vendor').write_text('0x10de\n')
    assert h['amd_gpu_on_drm'](str(drm)) is False
    assert h['ROCM'] == 'rocm,b2584c1c8e984202'


def test_the_target_asks_for_the_amd_runtime_before_listing():
    with open(os.path.join(ROOT, 'task', 'target--opencl', '_desc.yaml'), encoding = 'utf-8') as f:
        uses = yaml.safe_load(f)['uses']
    funcs = [u.get('internal_func') or u.get('name') for u in uses]
    assert funcs.index('amd_gpu_runtime') < funcs.index('opencl,14ea96800e2841cc')
    with open(os.path.join(ROOT, 'tool', 'rocm', '_cmeta.yaml'), encoding = 'utf-8') as f:
        assert yaml.safe_load(f)['artifact'] == 'b2584c1c8e984202'


def test_the_icd_folder_keeps_the_systems_other_vendors(tmp_path):
    h = rocm()
    icd = touch(tmp_path / 'opencl' / 'libamdocl64.so')
    system = tmp_path / 'etc-vendors'
    system.mkdir()
    (system / 'nvidia.icd').write_text('libnvidia-opencl.so.1\n')
    folder, error = h['opencl_vendors'](icd, str(system))
    assert error is None and sorted(os.listdir(folder)) == ['amdocl64.icd', 'nvidia.icd']
    # a vendor gone from the system goes from the folder at the next use
    os.remove(str(system / 'nvidia.icd'))
    folder, _ = h['opencl_vendors'](icd, str(system))
    assert os.listdir(folder) == ['amdocl64.icd']


def opencl_tool(answer):
    """tool/opencl with a stand-in for the engine: its probe process answers `answer` (the JSON opencl_probe.py prints)."""
    import json
    h = module('tool/opencl/api_v1.py', [('from tool_c393ba5c6fa14f66.api.ctool import InitCTool',
                                          'class InitCTool:\n    def __init__(self, *a, **k):\n        pass')])
    t = h['CTool']()
    asked = []

    def access(i):
        asked.append(i['cmd'])
        return {'return': 0, 'stdout': json.dumps(answer)}
    t.cm = SimpleNamespace(q = lambda p: '"%s"' % p, access = access, catch_error = lambda r: r.get('return', 0) > 0,
                           error = lambda e: {'return': 1, 'error': e})
    return t, asked


AMD = {'library': '/usr/lib/x86_64-linux-gnu/libOpenCL.so.1',
       'platforms': [{'name': 'AMD Accelerated Parallel Processing', 'version': 'OpenCL 2.1 AMD-APP (3686.0)',
                      'devices': [{'name': 'gfx1152', 'type': 'gpu', 'vendor': 'Advanced Micro Devices, Inc.'}]}]}


def test_a_reused_opencl_entry_is_asked_again():
    # an entry made before AMD's runtime was exported: "no platform" - the probe of this run lists the GPU
    t, asked = opencl_tool(AMD)
    result = {'path': '/usr/lib/x86_64-linux-gnu/libOpenCL.so.1',
              'features': {'platforms': [], 'devices': [], 'gpus': [], 'vendors': [], 'version': None,
                           'error': 'the OpenCL library lists no platform (-1001)', 'paths': {'library': 'x'}}}
    r = t.finish_dynamic_result({'control': {}}, result, {})
    f = r['result']['features']
    assert [g['name'] for g in f['gpus']] == ['gfx1152'] and f['version'] == '2.1' and 'error' not in f
    assert f['paths'] == {'library': 'x'} and '--library' in asked[0]


def test_the_entrys_features_stay_when_the_probe_cannot_read_the_library():
    t, _ = opencl_tool({'error': 'cannot load the OpenCL library'})
    result = {'path': '/gone/libOpenCL.so.1', 'features': {'gpus': [{'name': 'old'}]}}
    assert t.finish_dynamic_result({'control': {}}, result, {}) == {'return': 0}
    assert result['features']['gpus'] == [{'name': 'old'}]


def test_the_probe_counts_an_amd_gpu_of_the_rocm_interface():
    with open(os.path.join(ROOT, 'task', 'target--opencl', '_desc.yaml'), encoding = 'utf-8') as f:
        linux = yaml.safe_load(f)['probe']['linux']['any']
    assert {'all': [{'drm_vendor': '0x1002', 'drivers': ['amdgpu']}, {'kfd_gfx': True}, {'machine': ['x86_64', 'amd64']}]} in linux
    # a system's own AMD runtime still counts on its own
    assert {'all': [{'drm_vendor': '0x1002', 'drivers': ['amdgpu']}, {'glob': '/etc/OpenCL/vendors/amdocl*.icd'}]} in linux
