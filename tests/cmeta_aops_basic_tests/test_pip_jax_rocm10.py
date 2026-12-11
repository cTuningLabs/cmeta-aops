"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/pip-jax on an AMD GPU: jax[rocm7-local] needs an AMD ROCm 7 in /opt/rocm; elsewhere (AMD's Python distribution of ROCm
10, a distribution's partial ROCm - Ubuntu 26.04's 7.1 packages, where the rocm7-local plugin did not load, 2026-11-29)
JAX's own extra rocm10-device-<gfx> with AMD's index added for the ROCm libraries it pulls. Offline: the module with a
stand-in for its base class.
"""

import pathlib
from types import SimpleNamespace

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture
def jax():
    path = REPO_ROOT / 'tool' / 'pip-jax' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8').replace('from tool_c393ba5c6fa14f66.api.ctool import InitCTool',
                                                     'class InitCTool:\n    def __init__(self, *a, **k):\n        pass')
    ns = {'__name__': 'pip_jax_rocm10', '__file__': str(path)}
    exec(compile(src, str(path), 'exec'), ns)
    return ns


@pytest.mark.parametrize('gfx, opt_major, want', [
    ('gfx1152', None, ['rocm10-device-gfx1152']),   # no /opt/rocm: AMD's distribution or a distribution's ROCm
    ('gfx942', None, ['rocm10-device-gfx942']),     # ROCm 10 in /opt/rocm/core-10.2 leaves no /opt/rocm/.info
    ('gfx942', 7, ['rocm7-local']),                 # an AMD ROCm 7 in /opt/rocm: the plugin built against it
    (None, None, ['rocm7-local']),                  # the family unknown: as before
])
def test_the_rocm_plugin(jax, gfx, opt_major, want):
    assert jax['jax_plugin'](['rocm'], 'linux', 'amd64', rocm_gfx = gfx, rocm_opt_major = opt_major) == (want, [], None)
    # the user's extras stay theirs
    assert jax['jax_plugin'](['rocm'], 'linux', 'amd64', extras = 'rocm7-local', rocm_gfx = gfx)[0] == ['rocm7-local']


def test_the_rocm_release_in_opt_rocm(jax, tmp_path):
    f = tmp_path / 'version'
    f.write_text('7.0.2-56\n')
    assert jax['opt_rocm_major'](str(f)) == 7
    assert jax['opt_rocm_major'](str(tmp_path / 'none')) is None


def test_amds_index_is_added_for_the_rocm10_extra(jax):
    jax['opt_rocm_major'] = lambda path = None: None
    t = jax['CTool']()
    t.cm = SimpleNamespace(error = lambda e: {'return': 1, 'error': e})
    ctx = {'tasks': {'global': {'host': {'os': {'uname': 'linux', 'uarch': 'amd64'}}, 'python': {'version': '3.14.8'},
                                'target': {'compute': ['rocm'], 'features': {'rocm': {'gfx': ['gfx1152'], 'gfx_first': 'gfx1152'}}}}},
           'control': {'con': False}}
    params = {'with': {}}
    assert t.check_params2(ctx, params, {})['return'] == 0
    assert params['with']['extras'] == ['rocm10-device-gfx1152']
    assert params['with']['post_flags'] == '--extra-index-url https://stable.repo.amd.com/rocm/whl-next/'

    # another channel; indexes the user chose stay as they are
    params = {'with': {'rocm_channel': 'nightly'}}
    t.check_params2(ctx, params, {})
    assert params['with']['post_flags'] == '--extra-index-url https://nightly.repo.amd.com/rocm/whl-next/'
    params = {'with': {'post_flags': '--index-url https://example.org/simple'}}
    t.check_params2(ctx, params, {})
    assert params['with']['post_flags'] == '--index-url https://example.org/simple'
