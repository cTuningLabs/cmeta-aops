"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of the CUDA part of program/build-torch-cpp (LibTorch from PyTorch's source):

- it asks lib-cuda for the CUDA libraries PyTorch links, as program/build-pytorch does. A toolkit that cMeta installed
  from NVIDIA's archives holds only the compiler until then. Before 2026-12-25 it asked for cuBLAS and cuDNN alone,
  and the configure stopped at Kineto (the profiler): "KINETO_BACKEND=cuda but CUPTI was not found";
- it names that nvcc's toolkit to CMake (CUDAToolkit_ROOT, CUDA_TOOLKIT_ROOT_DIR), so no other toolkit of the system
  (/usr/local/cuda) is taken by a part that looks for one.
"""

import os
import pathlib

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def lib_names(program):
    """The lib_names a program's _desc.yaml asks lib-cuda for (its CUDA libraries)."""
    desc = yaml.safe_load((REPO_ROOT / 'program' / program / '_desc.yaml').read_text(encoding = 'utf-8'))
    found = []

    def walk(x):
        if isinstance(x, dict):
            if str(x.get('name', '')).startswith('lib-cuda,'):
                found.extend((x.get('with') or {}).get('lib_names') or [])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(desc)
    return found


def test_the_cuda_libraries_of_pytorch_are_asked_for():
    torch_cpp, pytorch = lib_names('build-torch-cpp'), lib_names('build-pytorch')
    assert '$cupti' in torch_cpp and '$cudnn' in torch_cpp
    assert pytorch and set(pytorch) <= set(torch_cpp), set(pytorch) - set(torch_cpp)


@pytest.fixture(scope = 'module')
def api():
    path = REPO_ROOT / 'program' / 'build-torch-cpp' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8').replace('from program_22788f3c30d04e6d.api.cprogram import InitCProgram',
                                                     'class InitCProgram: pass')
    space = {'__name__': 'program_build_torch_cpp', '__file__': str(path)}
    exec(compile(src, str(path), 'exec'), space)
    return space


class FakeCM:
    def q(self, text):
        text = str(text)
        return text if text.startswith('"') else '"' + text + '"'


def d_vars(api, tmp_path, home, d = None):
    """The CMake -D variables customize_pytorch gives a CUDA build with an nvcc whose toolkit is at home."""
    program = api['CProgram'].__new__(api['CProgram'])
    program.cm = FakeCM()
    tool = lambda path: {'qpath': '"' + path + '"', 'path': path}
    nvcc = tool(os.path.join(str(home), 'bin', 'nvcc'))
    nvcc['features'] = {'paths': {'home': str(home)}} if home else {}
    ctx = {'tasks': {'local': {'target_path': str(tmp_path / 'build')}, 'run_control': {},
                     'global': {'target': {'compute': ['cuda']}, 'host': {'os': {'uname': 'linux'}},
                                'ninja': tool('/x/ninja'), 'compiler-c': tool('/x/gcc'), 'compiler-cpp': tool('/x/g++'),
                                'python': tool(str(tmp_path / 'venv' / 'bin' / 'python')), 'nvcc': nvcc}}}
    r = program.customize_pytorch(ctx, params = {'compile': {'d': dict(d or {})}})
    assert r['return'] == 0, r
    return ctx['tasks']['local']['cmake_d_vars']


def test_the_toolkit_of_nvcc_is_named_to_cmake(api, tmp_path):
    home = tmp_path / 'cuda-12.9'
    home.mkdir()
    out = d_vars(api, tmp_path, home)
    assert f'-DCUDAToolkit_ROOT="{home}"' in out and f'-DCUDA_TOOLKIT_ROOT_DIR="{home}"' in out
    assert '-DCMAKE_CUDA_COMPILER=' in out and '-DUSE_CUDA="ON"' in out

    # a value of the request is kept; an nvcc whose toolkit is unknown or gone names none
    out = d_vars(api, tmp_path, home, {'CUDAToolkit_ROOT': '/opt/my-cuda'})
    assert '-DCUDAToolkit_ROOT="/opt/my-cuda"' in out
    for missing in (None, tmp_path / 'gone'):
        out = d_vars(api, tmp_path, missing)
        assert 'CUDAToolkit_ROOT' not in out and 'CUDA_TOOLKIT_ROOT_DIR' not in out
