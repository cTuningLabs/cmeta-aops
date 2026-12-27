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


# "nvcc --help" of CUDA 10.2 (Jetson Linux R32, JetPack 4): its --gpu-architecture part; that nvcc has no --list-gpu-arch
NVCC_102_HELP = """--gpu-architecture <arch>                       (-arch)
        Specify the name of the class of NVIDIA 'virtual' GPU architecture for which
        the CUDA input files must be compiled.
        Allowed values for this option:  'compute_30','compute_32','compute_35',
        'compute_37','compute_50','compute_52','compute_53','compute_60','compute_61',
        'compute_62','compute_70','compute_72','compute_75','sm_30','sm_32','sm_35',
        'sm_37','sm_50','sm_52','sm_53','sm_60','sm_61','sm_62','sm_70','sm_72',
        'sm_75'.

--gpu-code <code>,...                           (-code)
        Allowed values for this option:  'compute_30','sm_30','sm_80'.
"""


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


def test_an_nvcc_without_list_gpu_arch_says_its_architectures_in_its_help(redist):
    listed = redist.listed_from_help(NVCC_102_HELP).splitlines()
    assert listed[0] == 'arch=compute_30,code=sm_30' and listed[-1] == 'arch=compute_75,code=sm_75' and len(listed) == 13
    assert 'arch=compute_53,code=sm_53' in listed                     # the Jetson Nano's Maxwell
    assert all('80' not in x for x in listed)                         # the --gpu-code part is not read
    assert redist.listed_from_help('') == '' and redist.listed_from_help('--gpu-architecture <arch>\n  no list\n') == ''


def test_nvcc_10_2_of_a_jetson_nano_is_found(redist, tmp_path):
    """check_features with an nvcc that refuses --list-gpu-arch: it is read from --help and kept (before 2026-12-25 it
    was skipped, and setup went on to install another toolkit - which needed curl, then sudo, on the Jetson Nano)."""
    path = ROOT / 'tool' / 'nvcc' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8')
    for line in ('from tool_c393ba5c6fa14f66.api.ctool import InitCTool\n', 'from . import host\n', 'from . import redist\n'):
        assert line in src
        src = src.replace(line, '')
    ns = {'__name__': 'nvcc_api_under_test', '__file__': str(path), 'InitCTool': object, 'host': None, 'redist': redist}
    exec(compile(src, str(path), 'exec'), ns)

    asked = []

    def access(i):
        asked.append(i['cmd'])
        if i['cmd'].endswith(' --list-gpu-arch --list-gpu-code'):
            return {'return': 0, 'returncode': 1, 'stdout': '', 'stderr': "nvcc fatal   : Unknown option '--list-gpu-arch'"}
        if i['cmd'].endswith(' --help'):
            return {'return': 0, 'returncode': 0, 'stdout': NVCC_102_HELP, 'stderr': ''}
        return {'return': 1, 'error': 'not expected'}

    tool = object.__new__(ns['CTool'])
    tool.cm = type('Cm', (), {'debug': False, 'access': staticmethod(access), 'q': staticmethod(lambda s: s),
                              'catch_error': staticmethod(lambda r: r.get('return', 0) > 0)})()
    tool._gpu = lambda ctx, _with: ('10.2', 53)
    tool._tegra_row = lambda ctx, _with: {'jetpack': '4', 'default': '10.2', 'compat': []}
    tool._glibc = lambda ctx, _with: (2, 27)
    home = tmp_path / 'cuda-10.2'
    (home / 'bin').mkdir(parents = True)
    ctx = {'control': {}, 'tasks': {'global': {'host': {'os': {'uname': 'linux', 'uarch': 'arm64'}}}}}
    r = tool.check_features(ctx, [{'path': str(home / 'bin' / 'nvcc'), 'detected_version': '10.2.89'}], {})
    assert r['return'] == 0 and len(r['paths']) == 1, asked
    features = r['paths'][0]['features']
    assert features['supported_arch_min'] == 30 and features['supported_arch_max'] == 75 and 53 in features['supported_code']
    assert features['version_major'] == 10 and asked[-1].endswith(' --help')


def test_the_archives_of_a_jetson(redist):
    assert redist.platform_of('linux', 'arm64', tegra = True) == 'linux-aarch64'
    assert redist.platform_of('linux', 'arm64') == 'linux-sbsa'                       # a server arm64 machine
    assert redist.platform_of('linux', 'amd64', tegra = True) == 'linux-x86_64'
    assert redist.TARGETS['linux-aarch64'] == 'aarch64-linux'                          # nvcc.profile's folder


def test_the_cuda_versions_a_jetson_linux_runs(redist, tegra_rows):
    r32, r35, r36 = tegra_rows['32'], tegra_rows['35'], tegra_rows['36']
    assert (r32['default'], r35['default'], r36['default']) == ('10.2', '11.4', '12.2')
    # JetPack 4 (R32: the Jetson Nano): CUDA 10.2 of its apt repository, no upgrade package, no archives of NVIDIA's
    assert r32['compat'] == [] and redist.choose(RELEASES, None, None, '10.2', 53, None, (2, 27), compat = r32['compat'])[0] is None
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



def test_the_vulkan_target_finds_a_jetson(targets, tmp_path):
    """A Jetson's GPU is no PCI device: the vulkan target finds Jetson Linux and NVIDIA's Vulkan driver in /etc/vulkan
    (a Jetson Nano with R32.5.1 read "-" before, 2026-12-25)."""
    desc = yaml.safe_load((ROOT / 'task' / 'target--vulkan' / '_desc.yaml').read_text(encoding = 'utf-8'))
    clause = [c for c in desc['probe']['linux']['any'] if any('nv_tegra_release' in x.get('glob', '') for x in c.get('all', []))][0]
    (tmp_path / 'nv_tegra_release').write_text(TEGRA_RELEASE)
    (tmp_path / 'nvidia_icd.json').write_text('{}')
    local = {'all': [{'glob': str(tmp_path / 'nv_tegra_release')}, {'glob': str(tmp_path / 'nvidia_icd*.json')}]}
    assert [x['glob'] for x in clause['all']] == ['/etc/nv_tegra_release', '/etc/vulkan/icd.d/nvidia_icd*.json']
    machine = {'system': 'linux', 'machine': 'aarch64'}
    assert targets['probe']({'any': [local]}, machine, {})['present']
    (tmp_path / 'nvidia_icd.json').unlink()                         # Jetson Linux without its Vulkan driver
    assert not targets['probe']({'any': [local]}, machine, {})['present']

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
    # the Jetson Nano (R32, JetPack 4.6.x): NVIDIA's last wheel, Python 3.6, no torch.distributed
    r = tool.check_params2(ctx('cuda', {'tegra': {'release': '32.5.1', 'major': 32, 'board': 't210ref', 'soc': 'tegra210'}}), {'with': {}}, {})
    assert '/jp/v461/pytorch/' in r['error'] and 'Python 3.6' in r['error'] and 'without torch.distributed' in r['error']
    # ... whose GPU code is not the Nano's (sm_53): said, with the container that carries it
    assert 'not this Jetson\'s sm_53' in r['error'] and 'l4t-pytorch:r32.7.1' in r['error']
    # a Jetson whose GPU the wheel has (a TX2 on R32), or a Tegra the table does not name: nothing more said
    r = tool.check_params2(ctx('cuda', {'tegra': {'release': '32.7.6', 'major': 32, 'board': 't186ref', 'soc': 'tegra186'}}), {'with': {}}, {})
    assert '/jp/v461/pytorch/' in r['error'] and 'GPU code for' not in r['error']
    r = tool.check_params2(ctx('cuda', {'tegra': {'release': '32.7.6', 'major': 32, 'board': 't999ref', 'soc': 'tegra999'}}), {'with': {}}, {})
    assert 'GPU code for' not in r['error']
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
