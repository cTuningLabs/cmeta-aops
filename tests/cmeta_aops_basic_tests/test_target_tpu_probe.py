"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of the probe of task/target--tpu: the TPU chips of a PCI devices folder counted as JAX counts them - only
the functions ending in ".0", only Google's vendor id with a TPU device id (gVNIC and NVMe disks of the same vendor are
not TPUs), each generation by its device id; a machine without TPUs (this one) has none.
"""

import importlib.util
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
TARGET = REPO_ROOT / 'task' / 'target--tpu'


@pytest.fixture(scope = 'module')
def probe():
    spec = importlib.util.spec_from_file_location('target_tpu_probe', str(TARGET / 'probe.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def device(root, address, vendor, dev):
    folder = root / address
    folder.mkdir(parents = True)
    (folder / 'vendor').write_text(vendor + '\n')
    (folder / 'device').write_text(dev + '\n')


def test_counts_like_jax(probe, tmp_path):
    device(tmp_path, '0000_00_04.0', '0x1ae0', '0x0042')       # gVNIC
    device(tmp_path, '0000_00_03.0', '0x1ae0', '0x001f')       # an NVMe disk of Google
    for i in range(4):
        device(tmp_path, f'0000_00_{5 + i:02x}.0', '0x1ae0', '0x006f')    # TPU v6e chips
    device(tmp_path, '0000_00_05.1', '0x1ae0', '0x006f')       # another function of a chip: not a chip
    device(tmp_path, '0000_00_10.0', '0x10de', '0x2330')       # an NVIDIA GPU
    assert probe.count_chips(str(tmp_path)) == {'v6e': 4}


def test_generations_from_the_table(probe, tmp_path):
    device(tmp_path, '0000_00_05.0', '0x1ae0', '0x0076')
    device(tmp_path, '0000_00_06.0', '0x1ae0', '0x0062')
    assert probe.count_chips(str(tmp_path)) == {'tpu7x': 1, 'v5p': 1}
    # the table is the target's data: another table, another answer
    assert probe.count_chips(str(tmp_path), {'vendor': '0x1ae0', 'devices': {'0x0076': 'x'}}) == {'x': 1}


def test_no_tpu_here(probe):
    found = probe.probe({'machine': 'amd64'})
    assert found['present'] in (False, True) and isinstance(found['devices'], list)
    if not pathlib.Path('/sys/bus/pci/devices').is_dir():
        assert found == {'present': False, 'devices': [], 'versions': {}}


def test_the_probe_is_declared(probe):
    import yaml
    desc = yaml.safe_load((TARGET / '_desc.yaml').read_text(encoding = 'utf-8'))
    assert desc['probe']['linux']['any'] == [{'script': 'probe.py'}]
    assert desc['support']['status'] != 'placeholder' and desc['support']['host_os'] == ['linux']
    assert desc['tpu_pci']['vendor'] == '0x1ae0' and desc['tpu_pci']['devices']['0x006f'] == 'v6e'
