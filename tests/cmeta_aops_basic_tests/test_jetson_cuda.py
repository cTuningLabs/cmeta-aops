"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A Jetson (Jetson Linux on a Tegra) through cMeta, offline: tool/cuda reads a driver without nvidia-smi from its CUDA
library and says the Jetson Linux release; tool/nvcc takes NVIDIA's linux-aarch64 archives and the CUDA versions each
Jetson Linux runs (its own and through NVIDIA's CUDA upgrade package, cuda_compat) from its tegra: data; detect-targets
finds the Jetson and says when the GPU's device files refuse the user (their group). As seen on Jetson AGX Xavier
(Jetson Linux R35.4.1), 2026-12-06.
"""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The first line of a Jetson AGX Xavier's /etc/nv_tegra_release and its device tree's compatible (NUL-separated)
TEGRA_RELEASE = '# R35 (release), REVISION: 4.1, GCID: 33958178, BOARD: t186ref, EABI: aarch64, DATE: Tue Aug  1 19:49:50 UTC 2023\n'
COMPATIBLE = b'nvidia,galen\x00nvidia,jetson-xavier\x00nvidia,p2822-0000+p2888-0001\x00nvidia,tegra194\x00'

# A part of NVIDIA's index: which releases have Jetson (linux-aarch64) archives is the manifests' business
RELEASES = ['11.4.4', '11.8.0', '12.0.1', '12.1.1', '12.2.2', '12.3.2', '12.4.1', '12.6.3', '12.9.1', '13.0.2']


def exec_without(path, line, stand_in = ''):
    src = path.read_text(encoding = 'utf-8')
    assert line in src
    ns = {'__name__': path.parent.name + '_under_test', '__file__': str(path), 'InitCTool': object}
    exec(compile(src.replace(line, stand_in), str(path), 'exec'), ns)
    return ns


@pytest.fixture(scope = 'module')
def cuda():
    return exec_without(ROOT / 'tool' / 'cuda' / 'api_v1.py', 'from tool_c393ba5c6fa14f66.api.ctool import InitCTool\n')


@pytest.fixture(scope = 'module')
def targets():
    return exec_without(ROOT / 'task' / 'detect-targets' / 'api_v1.py', 'from task_c36be4b9314a45e0.api.ctask import InitCTask',
                        'class InitCTask: pass')


@pytest.fixture(scope = 'module')
def redist():
    spec = importlib.util.spec_from_file_location('nvcc_redist_jetson', ROOT / 'tool' / 'nvcc' / 'redist.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope = 'module')
def tegra_rows():
    return yaml.safe_load((ROOT / 'tool' / 'nvcc' / '_desc.yaml').read_text(encoding = 'utf-8'))['tegra']


def test_the_jetson_linux_release_and_its_soc(cuda, tmp_path):
    release, compatible = tmp_path / 'nv_tegra_release', tmp_path / 'compatible'
    release.write_text(TEGRA_RELEASE)
    compatible.write_bytes(COMPATIBLE)
    assert cuda['tegra_release'](str(release), str(compatible)) == {'release': '35.4.1', 'major': 35, 'board': 't186ref',
                                                                     'soc': 'tegra194'}
    assert cuda['tegra_release'](str(tmp_path / 'none')) is None                   # not a Jetson
    release.write_text('something else\n')
    assert cuda['tegra_release'](str(release), str(compatible)) is None


def test_the_drivers_library_is_taken_only_without_nvidia_smi(cuda):
    tool = cuda['CTool'].__new__(cuda['CTool'])
    smi, lib = '/usr/bin/nvidia-smi', '!/usr/lib/aarch64-linux-gnu/tegra/libcuda.so.1'
    assert cuda['is_libcuda'](lib) and not cuda['is_libcuda'](smi)
    assert tool.update_paths({}, [smi, lib])['paths'] == [smi]
    assert tool.update_paths({}, [lib])['paths'] == [lib]
    # nvidia-smi found: its version as before (--version, its header); the library only on a Jetson
    assert 'found_paths_with_versions' not in tool.detect_versions({}, [smi])
    desc = yaml.safe_load((ROOT / 'tool' / 'cuda' / '_desc.yaml').read_text(encoding = 'utf-8'))
    assert desc['names'][0].startswith('nvidia-smi') and 'libcuda.so.1' in desc['names']
    assert '/usr/lib/aarch64-linux-gnu/tegra' in desc['extra_paths']['linux']


def test_a_library_that_does_not_load_says_so(cuda, tmp_path):
    # the probe runs in a process of its own; a file that is no library is an error, never a version
    tool = cuda['CTool'].__new__(cuda['CTool'])
    tool._drivers = {}
    bad = tmp_path / 'libcuda.so.1'
    bad.write_text('not a library')
    info = tool._driver(str(bad))
    assert 'cannot load' in info.get('error', '') and 'cuda_version' not in info
    out = subprocess.run([sys.executable, '-I', '-c', cuda['DRIVER_PROBE'], str(bad)], capture_output = True, text = True)
    assert json.loads(out.stdout.strip().splitlines()[-1])['error'].startswith('cannot load')


def test_the_archives_of_a_jetson(redist):
    assert redist.platform_of('linux', 'arm64', tegra = True) == 'linux-aarch64'
    assert redist.platform_of('linux', 'arm64') == 'linux-sbsa'                       # a server arm64 machine
    assert redist.platform_of('linux', 'amd64', tegra = True) == 'linux-x86_64'
    assert redist.TARGETS['linux-aarch64'] == 'aarch64-linux'                          # nvcc.profile's folder


def test_the_cuda_versions_a_jetson_linux_runs(redist, tegra_rows):
    r35, r36 = tegra_rows['35'], tegra_rows['36']
    assert (r35['default'], r36['default']) == ('11.4', '12.2')
    # JetPack 5 (Xavier, Orin): its own 11.4 has no archives; its newest is 12.2 through the upgrade package
    assert redist.choose(RELEASES, None, None, '11.4', 72, None, (2, 31), compat = r35['compat']) == ('12.2.2', None)
    assert redist.choose(RELEASES, '12.1', lambda w, v: v.startswith(w), '11.4', 72, None, (2, 31),
                         compat = r35['compat']) == ('12.1.1', None)
    why = redist.choose(RELEASES, '12.4', lambda w, v: v.startswith(w), '11.4', 72, None, (2, 31), compat = r35['compat'])
    assert why[0] is None and 'driver for CUDA 12' in why[1]
    # without the data, as before: no CUDA 12 for a driver of CUDA 11 (11.4 has no archives for a Jetson: the
    # components of the platform say so at the install)
    assert redist.choose(RELEASES, None, None, '11.4', 72, None, (2, 31)) == ('11.4.4', None)
    # JetPack 6 (Orin): 12.9 through the package; never 13 (a Volta is not an Orin: 13 builds from sm_75 anyway)
    assert redist.choose(RELEASES, None, None, '12.2', 87, None, (2, 35), compat = r36['compat']) == ('12.9.1', None)
    assert redist.needs_compat('12.2.2', '11.4', r35['compat']) and not redist.needs_compat('12.2.2', '12.2', r36['compat'])
    assert not redist.needs_compat('12.4.1', '11.4', r35['compat'])


def test_the_cuda_target_finds_a_jetson_and_names_its_devices(targets, tmp_path):
    desc = yaml.safe_load((ROOT / 'task' / 'target--cuda' / '_desc.yaml').read_text(encoding = 'utf-8'))
    check = [c for c in desc['probe']['linux']['any'] if 'nv_tegra_release' in c.get('glob', '')][0]
    release = tmp_path / 'nv_tegra_release'
    release.write_text(TEGRA_RELEASE)
    out = targets['probe']({'any': [dict(check, glob = str(release))]}, {'system': 'linux', 'machine': 'aarch64'}, {})
    assert out['present'] and out['versions'] == {'nv_tegra_release': 'R35 (release), REVISION: 4.1'}
    assert '/dev/nvmap' in desc['devices']['linux'] and '/dev/nvhost-ctrl-gpu' in desc['devices']['linux']
    rocm = yaml.safe_load((ROOT / 'task' / 'target--rocm' / '_desc.yaml').read_text(encoding = 'utf-8'))
    assert rocm['devices']['linux'] == ['/dev/kfd', '/dev/dri/renderD*']


@pytest.mark.skipif(os.name != 'posix', reason = 'device files, groups: POSIX')
def test_device_files_that_refuse_the_user(targets, tmp_path):
    f = tmp_path / 'nvmap'
    f.write_text('')
    os.chmod(f, 0o600)
    assert targets['device_access']([str(tmp_path / 'nvmap')]) == []                 # the owner opens it
    if os.getuid() == 0:
        return                                                                      # root opens everything
    os.chmod(f, 0o000)
    denied = targets['device_access']([str(tmp_path / 'nv*')])
    assert [d['file'] for d in denied] == [str(f)] and denied[0]['member']          # the file's group is the user's own
    os.chmod(f, 0o600)


def test_torch_with_cuda_on_a_jetson_says_where_its_wheels_are(tmp_path):
    ns = exec_without(ROOT / 'tool' / 'pip-torch' / 'api_v1.py', 'from tool_c393ba5c6fa14f66.api.ctool import InitCTool\n')
    tool = ns['CTool'].__new__(ns['CTool'])
    tool.module_path = str(ROOT / 'tool' / 'pip-torch')

    class Files:
        @staticmethod
        def safe_read_yaml_or_json(path):
            return {'return': 0, 'data': yaml.safe_load(pathlib.Path(path + '.yaml').read_text(encoding = 'utf-8'))}

    class Cm:
        utils = type('Utils', (), {'files': Files})

        @staticmethod
        def error(text):
            return {'return': 1, 'error': text}

    class Pip:
        @staticmethod
        def _common_compute_init(ctx, params, **kw):
            return {'return': 0}

    tool.cm, tool.task_setup_tool_code = Cm, Pip
    tegra = {'release': '35.4.1', 'major': 35, 'board': 't186ref', 'soc': 'tegra194'}

    def ctx(compute, features):
        return {'tasks': {'global': {'target': {'compute': compute, 'features': {'cuda': features}}}}}

    r = tool.check_params2(ctx('cuda', {'tegra': tegra}), {'with': {}}, {})
    assert r['return'] == 1 and 'built for servers (SBSA)' in r['error'] and '/jp/v512/pytorch/' in r['error']
    assert 'without torch.distributed' in r['error'] and 'build-pytorch' in r['error']
    # a wheel index of the user's own, the CPU, another machine: as before
    assert tool.check_params2(ctx('cuda', {'tegra': tegra}), {'with': {'post_flags': '--index-url https://x/simple'}}, {}) == {'return': 0}
    assert tool.check_params2(ctx('cpu', {}), {'with': {}}, {}) == {'return': 0}
    assert tool.check_params2(ctx('cuda', {'versions': {'cuda version': '13.2'}}), {'with': {}}, {}) == {'return': 0}
    # a Jetson Linux the data does not name: said, never guessed
    r = tool.check_params2(ctx('cuda', {'tegra': dict(tegra, major = 99, release = '99.1')}), {'with': {}}, {})
    assert 'names no wheels for R99' in r['error']


def test_what_the_user_is_told(targets):
    join = [{'file': '/dev/nvmap', 'group': 'video', 'member': False, 'listed': False},
            {'file': '/dev/nvhost-gpu', 'group': 'video', 'member': False, 'listed': False}]
    note = targets['access_note'](join, 'alice')
    assert note == '/dev/nvmap, /dev/nvhost-gpu: this user is not in the group video - sudo usermod -aG video alice, then a new login'
    joined = [dict(join[0], listed = True)]
    assert 'joined since this login - a new login' in targets['access_note'](joined)
    assert 'their mode' in targets['access_note']([dict(join[0], member = True)])
    assert targets['device_access'](['/no/such/device*']) == []
