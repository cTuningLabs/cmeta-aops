"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

with_defaults of a tool (task/setup, 2026-12-31): the cache takes an entry whose --with words include the request's,
so a request that leaves a word out took an entry made with any value of it. For the words a tool declares in
with_defaults, a word left out counts as its default on both sides. Offline, with made-up entries and a stand-in
read_tool.
"""

import pathlib
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load():
    path = ROOT / 'task' / 'setup' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8')
    class Stub:
        """A helper module of task/setup: the class binds its functions by name, none is called here."""
        def __getattr__(self, name):
            return None
    stub = Stub()
    drop = ['from task_c36be4b9314a45e0.api.ctask import InitCTask, ask\n', 'from . import build\n',
            'from . import common\n', 'from . import detect\n', 'from . import install\n', 'from . import upgrade\n']
    for line in drop:
        assert line in src, line
        src = src.replace(line, '')
    ns = {'InitCTask': object, 'ask': None, 'build': stub, 'common': stub, 'detect': stub, 'install': stub,
          'upgrade': stub, '__name__': 'setup_with_defaults_test', '__file__': str(path)}
    exec(compile(src, str(path), 'exec'), ns)
    return ns


@pytest.fixture(scope = 'module')
def setup():
    return load()


def entry(name, _with):
    return {'name': name, 'cmeta': {'params': {'name': 'lib-x', 'with': _with}}}


def test_a_word_left_out_is_its_default(setup):
    same = setup['same_build_words']
    d = {'source': 'flame', 'threads': 'pthreads', 'tuners': False}
    assert same(d, {}, {})
    assert same(d, {}, {'source': 'flame'})
    assert same(d, {'source': 'FLAME'}, {})
    assert not same(d, {}, {'source': 'aocl'})
    assert not same(d, {'source': 'aocl'}, {})
    # booleans: the words of the command line and the values of a description
    assert same(d, {'tuners': 'no'}, {})
    assert same(d, {'tuners': 'yes'}, {'tuners': True})
    assert not same(d, {'tuners': 'yes'}, {})
    # a word the tool does not declare is not compared here (the cache's own match has it)
    assert same(d, {'sha256': 'abc'}, {})
    assert same({}, {'source': 'aocl'}, {})


class Tool:
    def __init__(self, own = None):
        self.own, self.seen = own, None

    def __getattr__(self, name):
        if name == 'filter_tool_cache_artifacts' and self.own:
            def f(ctx, artifacts, tmp_artifacts, params, **extra):
                self.seen = [a['name'] for a in artifacts]
                return {'return': 0, 'artifacts': [a for a in artifacts if self.own(a)], 'tmp_artifacts': tmp_artifacts}
            return f
        raise AttributeError(name)


def task(setup, desc, tool):
    obj = setup['CTask'].__new__(setup['CTask'])
    obj.cm = SimpleNamespace(catch_error = lambda r, fail16 = False: r.get('return', 0) > 0)
    obj.read_tool = lambda **kw: {'return': 0, 'desc': desc, 'tool_api_code': tool}
    return obj


ENTRIES = [entry('flame', {}), entry('aocl', {'source': 'aocl'}), entry('flame-asked', {'source': 'flame'}),
           entry('flame-sha', {'sha256': 'abc'})]


def test_the_filter_keeps_the_entries_of_the_request(setup):
    t = task(setup, {'with_defaults': {'source': 'flame'}}, Tool())
    r = t.filter_cache_artifacts({}, list(ENTRIES), [entry('aocl-unfinished', {'source': 'aocl'})], {'name': 'lib-x'})
    assert [a['name'] for a in r['artifacts']] == ['flame', 'flame-asked', 'flame-sha']
    assert r['tmp_artifacts'] == []
    r = t.filter_cache_artifacts({}, list(ENTRIES), [], {'name': 'lib-x', 'with': {'source': 'aocl'}})
    assert [a['name'] for a in r['artifacts']] == ['aocl']


def test_a_tool_without_with_defaults_keeps_every_entry_as_before(setup):
    r = task(setup, {}, Tool()).filter_cache_artifacts({}, list(ENTRIES), [], {'name': 'lib-x'})
    assert r == {'return': 0}


def test_the_tools_own_filter_comes_after_and_sees_what_is_left(setup):
    tool = Tool(own = lambda a: a['name'] != 'flame-sha')
    r = task(setup, {'with_defaults': {'source': 'flame'}}, tool).filter_cache_artifacts({}, list(ENTRIES), [], {'name': 'lib-x'})
    assert tool.seen == ['flame', 'flame-asked', 'flame-sha']
    assert [a['name'] for a in r['artifacts']] == ['flame', 'flame-asked']


def test_every_declared_with_defaults_is_a_block_of_words():
    import yaml
    seen = 0
    for desc_file in sorted((ROOT / 'tool').glob('*/_desc.yaml')):
        desc = yaml.safe_load(desc_file.read_text(encoding = 'utf-8')) or {}
        if 'with_defaults' in desc:
            seen += 1
            d = desc['with_defaults']
            assert isinstance(d, dict) and d, desc_file
            assert desc.get('cache_params_with'), (desc_file, 'with_defaults needs cache_params_with: the words are in the cache key')
            assert all(isinstance(v, (str, bool, int)) for v in d.values()), desc_file


def test_a_word_asked_with_its_default_is_left_out_of_the_query(setup):
    f = setup['without_defaults']
    d = {'source': 'flame', 'tuners': False}
    assert f(d, {'source': 'flame', 'tuners': 'no', 'sha256': 'abc'}) == {'sha256': 'abc'}
    assert f(d, {'source': 'aocl', 'tuners': 'yes'}) == {'source': 'aocl', 'tuners': 'yes'}
    assert f(d, None) == {}
    assert f({}, {'source': 'flame'}) == {'source': 'flame'}
    src = (ROOT / 'task' / 'setup' / 'api_v1.py').read_text(encoding = 'utf-8')
    assert "kept = without_defaults(defaults, params['with'])" in src
