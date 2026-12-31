"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A reused build and the libraries it was linked with (compile-and-run-program, 2026-12-31): before a build is reused,
the program's setup steps are resolved again; a library that comes from another cache entry now makes the build
stale. Before, the old library stayed linked until --recompile (a plain request kept a build made with a tuned
library). Offline, with made-up entries and a fake cMeta.
"""

import pathlib
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SETUP = 'setup,a2f9b61079ce4333'


def load():
    path = ROOT / 'task' / 'compile-and-run-program' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8')
    stub = SimpleNamespace()
    names = {'InitCTask': object, 'deadlines': stub, 'build_stamp': stub, 'build_identity': stub, 'provenance': stub}
    for line in ['from task_c36be4b9314a45e0.api.ctask import InitCTask\n',
                 'from task_c36be4b9314a45e0.api import deadlines\n',
                 'from task_c36be4b9314a45e0.api import build_stamp\n',
                 'from task_c36be4b9314a45e0.api import build_identity\n',
                 'from task_c36be4b9314a45e0.api import provenance\n']:
        assert line in src, line
        src = src.replace(line, '')
    ns = dict(names, __name__ = 'reused_build_test', __file__ = str(path))
    exec(compile(src, str(path), 'exec'), ns)
    return ns


@pytest.fixture(scope = 'module')
def carp():
    return load()


def entry(name):
    return {'_cmeta_entry_path': '/cache/task--setup--' + name, 'path': '/cache/task--setup--' + name + '/lib.so'}


def test_only_setup_steps_are_resolved(carp):
    uses = [{'task': 'compiler,f3925b201c704bde'}, {'internal_func': 'customize2'},
            {'task': SETUP, 'name': 'lib-blas,1111111111111111'}, {'task': 'cmd,c9ba0a88df394d7f'},
            {'task': 'setup', 'name': 'x'}, 'not a step']
    assert carp['setup_steps'](uses) == [{'task': SETUP, 'name': 'lib-blas,1111111111111111'}]
    assert carp['setup_steps'](None) == []


def test_a_library_from_another_entry_is_a_change(carp):
    built = {'lib-blas': entry('lib-blas--tuned'), 'lib-m': entry('lib-m'), 'python': entry('python')}
    now = {'lib-blas': entry('lib-blas--plain'), 'lib-m': entry('lib-m'), 'other': entry('other')}
    changed = carp['changed_entries'](built, now, {'lib-blas', 'lib-m', 'python', 'other'})
    assert changed == [('lib-blas', '/cache/task--setup--lib-blas--tuned', '/cache/task--setup--lib-blas--plain')]
    # a side without an entry compares nothing
    assert carp['changed_entries']({'lib-blas': {'path': 'x'}}, now, {'lib-blas'}) == []
    assert carp['changed_entries'](built, {}, {'lib-blas'}) == []


class FakeCM:
    """cm.access('use') resolves the setup steps as the cache would now: into ctx['tasks']['global']."""

    def __init__(self, resolves, fails = False):
        self.resolves, self.fails, self.calls = resolves, fails, []

    def access(self, p):
        self.calls.append(p)
        assert p['command'] == 'use' and all(s['task'] == SETUP for s in p['desc'])
        if self.fails:
            return {'return': 1, 'error': 'made-up failure'}
        g = p['ctx']['tasks']['global']
        for s in p['desc']:
            key = s['name'].split(',')[0]
            g[key] = dict(self.resolves[key])
        p['ctx']['tasks']['aggregated'].setdefault('env', {})['LIB_DIR'] = 'changed by the steps'
        return {'return': 0}


def task(carp, cm):
    obj = carp['CTask'].__new__(carp['CTask'])
    obj.cm, obj.category_alias, obj.category_uid = cm, 'task', 'c36be4b9314a45e0'
    obj.artifact_alias, obj.artifact_uid, obj.artifact_path = 'compile-and-run-program', '0', '.'
    return obj


def ctx_now():
    return {'tasks': {'global': {'target': {'compute': ['cpu']}, 'lib-m': entry('lib-m')},
                      'local': {}, 'aggregated': {'env': {'A': '1'}}}}


def test_the_method_finds_a_stale_library_and_leaves_the_context_as_it_was(carp):
    uses = [{'task': 'compiler,f3925b201c704bde'}, {'task': SETUP, 'name': 'lib-blas,1111111111111111'},
            {'task': SETUP, 'name': 'lib-m'}, {'task': 'cmd,c9ba0a88df394d7f'}]
    built = {'lib-blas': entry('lib-blas--tuned'), 'lib-m': entry('lib-m'), 'target': {'compute': ['cpu']}}
    cm = FakeCM({'lib-blas': entry('lib-blas--plain'), 'lib-m': entry('lib-m')})
    ctx = ctx_now()
    before = {'global': dict(ctx['tasks']['global']), 'aggregated': {'env': dict(ctx['tasks']['aggregated']['env'])}}

    r = task(carp, cm).libraries_changed(ctx, uses, built, {}, {})
    assert r['return'] == 0
    assert [k for k, _, _ in r['changed']] == ['lib-blas']
    assert len(cm.calls) == 1 and [s['name'] for s in cm.calls[0]['desc']] == ['lib-blas,1111111111111111', 'lib-m']
    # what the steps put into the context is taken back
    assert ctx['tasks']['global'] == before['global']
    assert ctx['tasks']['aggregated'] == before['aggregated']


def test_the_same_entries_are_no_change(carp):
    uses = [{'task': SETUP, 'name': 'lib-blas'}]
    built = {'lib-blas': entry('lib-blas--plain')}
    r = task(carp, FakeCM({'lib-blas': entry('lib-blas--plain')})).libraries_changed(ctx_now(), uses, built, {}, {})
    assert r == {'return': 0, 'changed': []}


def test_nothing_to_resolve_and_a_step_that_fails_conclude_nothing(carp):
    cm = FakeCM({})
    assert task(carp, cm).libraries_changed(ctx_now(), [{'task': 'cmd,c9ba0a88df394d7f'}], {'x': {}}, {}, {})['changed'] == []
    assert cm.calls == []
    ctx = ctx_now()
    before = dict(ctx['tasks']['global'])
    r = task(carp, FakeCM({}, fails = True)).libraries_changed(ctx, [{'task': SETUP, 'name': 'lib-blas'}],
                                                               {'lib-blas': entry('lib-blas--tuned')}, {}, {})
    assert r['return'] == 0 and r['changed'] == [] and 'made-up failure' in r['error']
    assert ctx['tasks']['global'] == before


def test_the_reuse_decision_asks_before_the_stamp_and_can_be_switched_off():
    src = (ROOT / 'task' / 'compile-and-run-program' / 'api_v1.py').read_text(encoding = 'utf-8')
    call = src.index('r = self.libraries_changed(ctx, compile_desc.get(\'uses\')')
    assert call < src.index('_facts = self.build_facts(ctx, params, selected_compute)')
    assert "params.get('check_libraries', True)" in src
    desc = (ROOT / 'task' / 'compile-and-run-program' / '_desc.yaml').read_text(encoding = 'utf-8')
    assert '  check_libraries: bool\n' in desc
