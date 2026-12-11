"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/pip-vllm shows the ROCm runtime another GPU family where vLLM's ROCm wheels carry no code for the GPU's own
(rocm_runs_as: of its _desc.yaml; 2026-11-29, a Radeon 860M: gfx1152 failed with "device kernel image is invalid", as
gfx1151 it generated), through the env its finish_dynamic_result exports - and task/setup now calls that hook of a
package's own tool. Offline: the tool's module with stand-ins for the engine.
"""

import os
from types import SimpleNamespace

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(ROOT, 'tool', 'pip-vllm')


def tool():
    path = os.path.join(TOOL, 'api_v1.py')
    with open(path, encoding = 'utf-8') as f:
        src = f.read().replace('from tool_c393ba5c6fa14f66.api.ctool import InitCTool', 'class InitCTool:\n    def __init__(self, *a, **k):\n        pass')
    ns = {'__name__': 'pip_vllm_under_test', '__file__': path}
    exec(compile(src, path, 'exec'), ns)
    t = ns['CTool']()
    t.module_path = TOOL

    def read(p):
        with open(p + '.yaml', encoding = 'utf-8') as f:
            return {'return': 0, 'data': yaml.safe_load(f)}
    t.cm = SimpleNamespace(utils = SimpleNamespace(files = SimpleNamespace(safe_read_yaml_or_json = read)))
    return t


def ctx(compute, rocm):
    return {'tasks': {'global': {'target': {'compute': compute, 'features': {'rocm': rocm}}}}, 'control': {'con': False}}


def test_a_family_the_wheels_lack_runs_as_the_one_of_the_data(monkeypatch):
    monkeypatch.delenv('HSA_OVERRIDE_GFX_VERSION', raising = False)
    t = tool()
    r = t.finish_dynamic_result(ctx(['rocm'], {'gfx': ['gfx1152'], 'gfx_first': 'gfx1152'}), {}, {})
    assert r['result']['_aggregate']['env'] == {'HSA_OVERRIDE_GFX_VERSION': '11.5.1'}


def test_nothing_where_nothing_is_needed_or_someone_chose(monkeypatch):
    monkeypatch.delenv('HSA_OVERRIDE_GFX_VERSION', raising = False)
    t = tool()
    # a family the wheels carry, another target, no gfx known
    for c in (ctx(['rocm'], {'gfx': ['gfx942']}), ctx(['cuda'], {'gfx': ['gfx1152']}), ctx(['rocm'], {})):
        assert '_aggregate' not in t.finish_dynamic_result(c, {}, {})['result']
    # the user's override of the target, the step's "no", the user's own environment
    assert '_aggregate' not in t.finish_dynamic_result(ctx(['rocm'], {'gfx': ['gfx1152'], 'gfx_override': '11.0.0'}), {}, {})['result']
    assert '_aggregate' not in t.finish_dynamic_result(ctx(['rocm'], {'gfx': ['gfx1152']}), {}, {'with': {'gfx_override': 'no'}})['result']
    monkeypatch.setenv('HSA_OVERRIDE_GFX_VERSION', '11.5.0')
    assert '_aggregate' not in t.finish_dynamic_result(ctx(['rocm'], {'gfx': ['gfx1152']}), {}, {})['result']


def test_setup_calls_the_hook_of_a_package_tool():
    with open(os.path.join(ROOT, 'task', 'setup', 'api_v1.py'), encoding = 'utf-8') as f:
        src = f.read()
    hook = src[src.index('    def finish_dynamic_result('):]
    assert "tool_api_code2 = r.get('tool_api_code2')" in hook
    assert 'tool_api_code2.finish_dynamic_result(ctx, result, params)' in hook
