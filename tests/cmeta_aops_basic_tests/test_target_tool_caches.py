"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

task/target (2026-12-01): the caches the tools of a target keep outside cMeta (tool_caches: in the target's _desc.yaml)
go to a folder of the target's cache entry, a variable the user set wins, and the failures a tool records in its cache
- and would replay at the next run - are put aside. Offline: the helpers on stand-in folders. The rule of the first
user, AWS's Neuron plugin (libneuronxla): a MODULE_ folder with model.log and without model.done is a cached failure.
"""

import os
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TASK = ROOT / 'task' / 'target'

NEURON = [{'env': 'NEURON_COMPILE_CACHE_URL', 'folder': 'neuron-compile-cache',
           'failed': {'file': 'model.log', 'in': '*/MODULE_*', 'unless': 'model.done'}}]


@pytest.fixture(scope = 'module')
def mod():
    src = (TASK / 'api_v1.py').read_text(encoding = 'utf-8')
    line = 'from task_c36be4b9314a45e0.api.ctask import InitCTask'
    assert line in src
    ns = {'__name__': 'target_under_test', '__file__': str(TASK / 'api_v1.py')}
    exec(compile(src.replace(line, 'class InitCTask: pass'), str(TASK / 'api_v1.py'), 'exec'), ns)
    return ns


def neuron_cache(folder):
    """A Neuron compile cache with one compiled graph and one failure."""
    version = folder / 'neuronxcc-2.29.16866.0+afdc7c06'
    failed, done = version / 'MODULE_1+a', version / 'MODULE_2+b'
    for module in (failed, done):
        module.mkdir(parents = True)
        (module / 'model.hlo_module.pb').write_bytes(b'hlo')
        (module / 'model.log').write_text('walrus_driver: libarchive.so.13: cannot open shared object file\n')
    (done / 'model.neff').write_bytes(b'neff')
    (done / 'model.done').write_text('')
    return failed, done


def test_the_cache_goes_to_the_targets_entry(mod, tmp_path):
    entry = tmp_path / 'task--target--neuron--0123'
    env, places, moved = mod['tool_caches'](NEURON, str(entry), environ = {})
    folder = str(entry / 'neuron-compile-cache')
    assert env == {'NEURON_COMPILE_CACHE_URL': folder} and places == env and moved == []
    assert os.path.isdir(folder)


def test_a_failure_is_put_aside_and_a_success_kept(mod, tmp_path):
    entry = tmp_path / 'entry'
    failed, done = neuron_cache(entry / 'neuron-compile-cache')
    env, places, moved = mod['tool_caches'](NEURON, str(entry), environ = {}, stamp = '20261201-121844')
    assert moved == [str(failed / 'model.log')]
    assert not (failed / 'model.log').exists() and (failed / 'model.log.failed-20261201-121844').exists()
    assert (done / 'model.log').exists() and (done / 'model.neff').exists()
    assert mod['tool_caches'](NEURON, str(entry), environ = {})[2] == []          # nothing more to put aside


def test_the_users_place_wins_and_is_not_touched(mod, tmp_path):
    own = tmp_path / 'own'
    failed, _ = neuron_cache(own)
    env, places, moved = mod['tool_caches'](NEURON, str(tmp_path / 'entry'), environ = {'NEURON_COMPILE_CACHE_URL': str(own)})
    assert env == {} and places == {'NEURON_COMPILE_CACHE_URL': str(own)} and moved == []
    assert (failed / 'model.log').exists()                                         # the user's cache is left as it is


def test_without_an_entry_or_a_rule(mod, tmp_path):
    # a target that keeps no cache entry: the tools keep their own places
    assert mod['tool_caches'](NEURON, '', environ = {}) == ({}, {}, [])
    # a cache without a failure rule: moved there, nothing put aside; the folder named after the variable
    env, _, moved = mod['tool_caches']([{'env': 'ACME_CACHE'}], str(tmp_path), environ = {})
    assert env == {'ACME_CACHE': str(tmp_path / 'acme_cache')} and moved == []
    assert mod['put_failures_aside'](str(tmp_path), None) == []
