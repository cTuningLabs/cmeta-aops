"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A sync pair labelled with cMeta's sensitivity above general (confidential, highly-confidential, personal) carries what
a site keeps for its people: one way only, never in another pair's also: chain, never into a cMeta repository, said
before every run and asked at the console - a quiet run goes only with --sensitive (2026-12-11).
"""
from pathlib import Path
import builtins
import uuid

import pytest


def definition(cm, tmp_path, **extra):
    name = 'test-sync-sensitive-' + uuid.uuid4().hex[:8]
    r = cm.access({'category': 'sync', 'command': 'get', 'arg1': 'local:' + name})
    assert r['return'] == 0, r
    desc = {'source': {'path': str(tmp_path / 'a')}, 'destination': {'path': str(tmp_path / 'b')}, **extra}
    assert cm.utils.files.safe_write_file(str(Path(r['artifact']['path']) / '_desc.yaml'), desc)['return'] == 0
    return name


def plan(cm, name, **extra):
    return cm.access({'category': 'task', 'command': 'run', 'arg1': 'sync', 'name': name, 'plan': True, 'quiet': True, **extra})


@pytest.mark.parametrize('word', ['secret', 'Personal-data', 3])
def test_a_word_that_is_no_label_is_refused(cm, tmp_path, word):
    r = plan(cm, definition(cm, tmp_path, mode='copy', sensitivity=word))
    assert r['return'] != 0 and 'sensitivity is one of' in r['error']


@pytest.mark.parametrize('word', ['public', 'general', 'General'])
def test_a_label_up_to_general_changes_nothing(cm, tmp_path, word):
    r = plan(cm, definition(cm, tmp_path, sensitivity=word))
    assert r['return'] == 0, r
    p = r['plans'][0]
    assert p['mode'] == 'bisync' and p['sensitivity'] == word.lower() and not p['sensitive']


@pytest.mark.parametrize('word', ['confidential', 'highly-confidential', 'personal'])
def test_a_sensitive_pair_goes_one_way(cm, tmp_path, word):
    r = plan(cm, definition(cm, tmp_path, sensitivity=word))
    assert r['return'] != 0 and 'goes one way' in r['error']
    for mode in ('copy', 'mirror'):
        r = plan(cm, definition(cm, tmp_path, mode=mode, sensitivity=word))
        assert r['return'] == 0, r
        assert r['plans'][0]['sensitive'] and r['plans'][0]['sensitivity'] == word
    assert not (tmp_path / 'b').exists()


def test_a_sensitive_pair_never_goes_into_a_repository(cm, tmp_path):
    r = plan(cm, definition(cm, tmp_path, mode='copy', sensitivity='personal', repos=['local']))
    assert r['return'] != 0 and "never goes into a cMeta home's repositories" in r['error']

    # a repository of this home, and a folder inside one
    local = cm.access({'category': 'repo', 'command': 'find', 'arg1': 'local'})
    assert local['return'] == 0, local
    inside = Path(local['artifacts'][0]['path']) / 'tmp' / ('sensitive-' + uuid.uuid4().hex[:8])
    r = plan(cm, definition(cm, tmp_path, mode='copy', sensitivity='personal', destination={'path': str(inside)}))
    assert r['return'] != 0 and 'never goes into a cMeta repository' in r['error']
    assert not inside.exists()

    # a folder under a repository that this home does not plug (a _cmr.yaml above it)
    (tmp_path / 'other-repo').mkdir()
    (tmp_path / 'other-repo' / '_cmr.yaml').write_text('alias: other\n', encoding='utf-8')
    r = plan(cm, definition(cm, tmp_path, mode='copy', sensitivity='personal',
                            destination={'path': str(tmp_path / 'other-repo' / 'copy')}))
    assert r['return'] != 0 and 'other-repo' in r['error']


def test_a_sensitive_pair_never_runs_in_a_chain(cm, tmp_path):
    child = definition(cm, tmp_path, mode='copy', sensitivity='personal')
    parent = definition(cm, tmp_path / 'p', also=[child])
    r = plan(cm, parent)
    assert r['return'] != 0 and 'never runs in another pair' in r['error']
    r = plan(cm, child)
    assert r['return'] == 0, r


def test_a_quiet_run_needs_the_word_sensitive(cm, tmp_path, capsys):
    name = definition(cm, tmp_path, mode='copy', sensitivity='personal')
    r = cm.access({'category': 'task', 'command': 'run', 'arg1': 'sync', 'name': name, 'quiet': True, 'con': True})
    assert r['return'] != 0 and '--sensitive' in r['error']
    out = capsys.readouterr().out
    assert 'cMeta warning: the sync ' + name + ' carries data labelled "sensitivity: personal"' in out
    assert 'one way, from ' + str(tmp_path / 'a') in out
    assert not (tmp_path / 'b').exists()


@pytest.mark.parametrize('answer,goes', [('', False), ('n', False), ('no', False), ('y', True), ('YES', True)])
def test_a_person_is_asked_no_by_default(cm, tmp_path, task_namespace, monkeypatch, answer, goes):
    name = definition(cm, tmp_path, mode='copy', sensitivity='personal')
    cls = task_namespace('sync')['CTask']
    executed, asked = [], []
    monkeypatch.setattr(cls, 'execute', lambda self, ctx, p, *a, **k: executed.append(p['alias']) or {'status': 'ok'})
    monkeypatch.setattr(cm.utils.sys, 'console_input', lambda: True, raising=False)
    monkeypatch.setattr(builtins, 'input', lambda text='': asked.append(text) or answer)
    task = cls.__new__(cls)
    task.cm = cm
    task.definition = lambda ctx, ref: dict(alias=ref, uid=ref, also=[], mode='copy', sensitivity='personal',
                                            sensitive=True, source={'remote': False, 'path': str(tmp_path / 'a'), 'host': 'local'},
                                            destination={'remote': False, 'path': str(tmp_path / 'b'), 'host': 'local'})
    r = task.run({'control': {}}, name=name)
    assert r['return'] == 0, r
    assert asked and '[y/N]' in asked[0]
    assert executed == ([name] if goes else [])
    assert r.get('cancelled') is (None if goes else True)


def test_nobody_to_ask_or_the_word_sensitive(cm, tmp_path, task_namespace, monkeypatch):
    name = definition(cm, tmp_path, mode='copy', sensitivity='personal')
    cls = task_namespace('sync')['CTask']
    executed, asked = [], []
    monkeypatch.setattr(cls, 'execute', lambda self, ctx, p, *a, **k: executed.append(p['alias']) or {'status': 'ok'})
    monkeypatch.setattr(cm.utils.sys, 'console_input', lambda: False, raising=False)
    monkeypatch.setattr(builtins, 'input', lambda text='': asked.append(text) or 'y')
    task = cls.__new__(cls)
    task.cm = cm
    task.definition = lambda ctx, ref: dict(alias=ref, uid=ref, also=[], mode='copy', sensitivity='personal',
                                            sensitive=True, source={'remote': False, 'path': str(tmp_path / 'a'), 'host': 'local'},
                                            destination={'remote': False, 'path': str(tmp_path / 'b'), 'host': 'local'})
    r = task.run({'control': {}}, name=name)
    assert r['return'] != 0 and '--sensitive' in r['error']
    assert executed == [] and asked == []
    r = task.run({'control': {'quiet': True}}, name=name, sensitive=True)
    assert r['return'] == 0, r
    assert executed == [name] and asked == []
