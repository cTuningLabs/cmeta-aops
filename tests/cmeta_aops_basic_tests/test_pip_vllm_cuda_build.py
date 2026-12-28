"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/pip-vllm on CUDA: the CUDA builds of a release are read from vLLM's own listing and the newest one the driver
supports is taken. PyPI's build moves with the releases (CUDA 13.0 to 0.34, 13.2 from 0.35): the rule of before
("CUDA 13+ -> PyPI") gave a CUDA 13.0 driver vLLM 0.36, whose CUDA 13.2 PTX it cannot load ("the provided PTX was
compiled with an unsupported toolchain", 2026-12-28), and sent CUDA 12 drivers to a cu129 folder 0.34 no longer has.
Offline: the tool's helpers on listings copied from https://wheels.vllm.ai.
"""

import os

from test_pip_vllm_rocm_build import helpers

LISTING_0320 = '<a href="cpu/">cpu/</a><a href="cu129/">cu129/</a><a href="cu130/">cu130/</a><a href="vllm/">vllm/</a><a href="xpu/">xpu/</a>'
LISTING_0340 = '<a href="cpu/">cpu/</a><a href="cu130/">cu130/</a><a href="vllm/">vllm/</a><a href="xpu/">xpu/</a>'
LISTING_0360 = '<a href="cpu/">cpu/</a><a href="cu132/">cu132/</a><a href="vllm/">vllm/</a><a href="xpu/">xpu/</a>'

WHEELS_0320_CU129 = ('<a href="../../../abc/vllm-0.32.0%2Bcu129-cp38-abi3-manylinux_2_28_aarch64.whl">'
                     'vllm-0.32.0+cu129-cp38-abi3-manylinux_2_28_aarch64.whl</a>')
WHEELS_0340_CU130 = ('<a href="../../../abc/vllm-0.34.0-cp38-abi3-manylinux_2_28_aarch64.whl">'
                     'vllm-0.34.0-cp38-abi3-manylinux_2_28_aarch64.whl</a>')


def test_the_cuda_builds_of_a_release_listing():
    h = helpers()
    assert h['cuda_builds_in'](LISTING_0320) == ['cu129', 'cu130']
    assert h['cuda_builds_in'](LISTING_0340) == ['cu130']
    assert h['cuda_builds_in'](LISTING_0360) == ['cu132']
    assert h['cuda_builds_in'](None) == [] and h['cuda_builds_in']('<a href="cpu/">cpu/</a>') == []

    assert h['cuda_of_build']('cu129') == (12, 9) and h['cuda_of_build']('cu130') == (13, 0)
    assert h['cuda_of_build']('cu132') == (13, 2)
    assert h['cuda_of_driver']('13.0') == (13, 0) and h['cuda_of_driver']('12.8') == (12, 8)
    assert h['cuda_of_driver']('13') == (13, 0) and h['cuda_of_driver'](None) is None


def test_the_newest_build_the_driver_supports():
    pick = helpers()['cuda_build_for']
    assert pick(['cu132'], '13.0') is None                  # 0.36 on a CUDA 13.0 driver: refused
    assert pick(['cu132'], '13.2') == 'cu132' and pick(['cu132'], '13.4') == 'cu132'
    assert pick(['cu130'], '13.0') == 'cu130'
    assert pick(['cu130'], '12.8') is None                  # 0.34 has no cu129
    assert pick(['cu129', 'cu130'], '12.9') == 'cu129'
    assert pick(['cu129', 'cu130'], '13.4') == 'cu130'
    assert pick(['cu129', 'cu130'], None) == 'cu130'        # a driver not read: the newest, as before


def test_pypi_s_build_is_the_one_without_a_local_version():
    local = helpers()['cuda_build_has_local_version']
    assert local(WHEELS_0320_CU129, '0.32.0', 'cu129') is True
    assert local(WHEELS_0340_CU130, '0.34.0', 'cu130') is False
    assert local(None, '0.34.0', 'cu130') is False


def test_the_indexes_of_a_chosen_cuda_build():
    vllm_indexes = helpers()['vllm_indexes']

    indexes, note = vllm_indexes('0.34.0', ['cuda'], 'linux', '13.0', None, {'build': 'cu130', 'pypi': True})
    assert indexes == [] and 'PyPI' in note and '13.0' in note

    indexes, note = vllm_indexes('0.32.0', ['cuda'], 'linux', '12.9', None, {'build': 'cu129', 'pypi': False})
    assert indexes == ['https://wheels.vllm.ai/0.32.0/cu129', 'https://download.pytorch.org/whl/cu129']
    assert 'cu129' in note

    # without a chosen build: the rule of before
    assert vllm_indexes('0.30.0', ['cuda'], 'linux', '12.4')[0][0] == 'https://wheels.vllm.ai/0.30.0/cu129'
    assert vllm_indexes('0.30.0', ['cuda'], 'linux', '13.0')[0] == []
