"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/cuda reads the driver's versions from nvidia-smi --version, and from the header of nvidia-smi's plain output
when the driver's nvidia-smi has no --version (535: "Option --version is not recognized") - tool/cuda/api_v1.py
header_versions, and the detection's command in tool/cuda/_desc.yaml.
"""

import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
IMPORT = 'from tool_c393ba5c6fa14f66.api.ctool import InitCTool\n'

# The first lines of driver 535's plain output (a rented VM, 2026-12-04)
OLD = """Fri Dec  4 11:12:40 2026
+---------------------------------------------------------------------------------------+
| NVIDIA-SMI 535.183.01             Driver Version: 535.183.01   CUDA Version: 12.2     |
|-----------------------------------------+----------------------+----------------------+
| GPU  Name                 Persistence-M | Bus-Id        Disp.A | Volatile Uncorr. ECC |
"""

# What driver 595's nvidia-smi --version prints
NEW = """NVIDIA-SMI version  : 595.112.07
NVML version        : 595.112
DRIVER version      : 595.112.07
CUDA Version        : 13.2
"""


def module():
    path = ROOT / 'tool' / 'cuda' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8')
    assert IMPORT in src
    ns = {'__name__': 'cuda_test', '__file__': str(path), 'InitCTool': object}
    exec(compile(src.replace(IMPORT, ''), str(path), 'exec'), ns)
    return ns


def test_the_header_of_an_older_driver_gives_its_versions():
    assert module()['header_versions'](OLD) == {'nvidia-smi version': '535.183.01', 'driver version': '535.183.01',
                                                'cuda version': '12.2'}


def test_an_output_without_the_header_gives_nothing():
    header = module()['header_versions']
    assert header(NEW) == {}
    assert header('') == {}
    assert header(None) == {}


def test_the_detection_asks_the_plain_output_when_there_is_no_version_option():
    desc = yaml.safe_load((ROOT / 'tool' / 'cuda' / '_desc.yaml').read_text(encoding = 'utf-8'))
    command = desc['cmd_get_version']
    assert command.startswith('{{tool_path}} --version')
    assert command.endswith('|| {{tool_path}}')
