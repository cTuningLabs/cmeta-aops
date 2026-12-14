"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A gateway is kept as alias,UID and found again by its UID (2026-12-14): this machine's default in config::default
(run_ai_gateway_name, run_ai_gateway_<harness>) and what a project ran with last (run_ai_config.gateway). A gateway
renamed since stays the default and the project's; a bare alias of before is read as before and written again as
alias,UID when the default is next shown; a gateway that is gone is an error as before - never replaced by another
one that took its alias. Everything in the test home: gateways with a token secret, no network.
"""
import os
import uuid

import pytest

from test_ai_gateway import gateway, ref_of


KEYS = ('run_ai_gateway', 'run_ai_gateway_name', 'run_ai_gateway_claude', 'run_ai_gateway_codex', 'run_ai_gateway_opencode')


@pytest.fixture
def config(cm):
    """The run_ai_gateway keys of the test home's config::default: read, set (a dict), and put back as they were."""
    def read():
        r = cm.access({'category': 'config', 'command': 'read', 'arg1': 'default', 'con': False})
        data = r.get('config_cmeta', {}) if r['return'] == 0 else {}
        return {k: v for k, v in data.items() if k.startswith('run_ai_gateway')}

    def write(values):
        left = read()
        if left:
            cm.access({'category': 'config', 'command': 'unset', 'arg1': 'default', 'meta': {k: '' for k in left}, 'con': False})
        if values:
            cm.access({'category': 'config', 'command': 'set', 'arg1': 'default', 'meta': dict(values), 'con': False})
        return read()

    before = read()
    write({})
    read.set = write
    yield read
    write(before)


def default(cm, **p):
    return cm.access(dict({'category': 'ai.gateway', 'command': 'default', 'con': False}, **p))


def choose(cm, **p):
    return cm.access(dict({'category': 'task', 'command': 'run', 'arg1': 'set-ai-gateway', 'con': False, 'quiet': True}, **p))


def rename(cm, old, new):
    r = cm.access({'category': 'ai.gateway', 'command': 'move', 'arg1': old, 'arg2': new, 'con': False})
    assert r['return'] == 0, r


def test_the_default_follows_a_renamed_gateway(cm, tmp_path, config):
    old = gateway(cm, tmp_path, 'gw-old-' + uuid.uuid4().hex[:6])
    ref = ref_of(cm, old)
    uid = ref.split(',')[-1]
    r = default(cm, arg1=old)
    assert r['return'] == 0 and config() == {'run_ai_gateway': True, 'run_ai_gateway_name': ref}

    new = 'gw-new-' + uuid.uuid4().hex[:6]
    rename(cm, old, new)
    assert cm.access({'category': 'ai.gateway', 'command': 'find', 'arg1': old, 'con': False})['return'] == 16

    # a run finds it by its UID - before anything wrote the config again
    r = choose(cm, harness='claude', connect=False)
    assert r['return'] == 0 and r['gateway'] == new and r['gateway_ref'] == '%s,%s' % (new, uid) and r['how'] == 'config run_ai_gateway', r
    r = choose(cm, harness='codex')
    assert r['return'] == 0 and r['gateway'] == new and r['gateway_ref'] == '%s,%s' % (new, uid), r
    assert 'model_provider="%s"' % new in ' '.join(r['args']) and r['env'] == {'CMETA_AI_GATEWAY_KEY': 'sk-test-' + old}
    # a bare -gw takes the configured one, found the same way
    r = choose(cm, harness='claude', gw=True, connect=False)
    assert r['return'] == 0 and r['gateway'] == new and r['how'] == 'the flag -gw (config run_ai_gateway_name)', r
    assert config()['run_ai_gateway_name'] == ref            # a run writes nothing

    # shown: the name of today, and the config written again with it
    r = default(cm)
    assert r['return'] == 0 and r['default'] == new and r['ref'] == '%s,%s' % (new, uid)
    assert r['converted'] == {'run_ai_gateway_name': '%s,%s' % (new, uid)} and 'gone' not in r
    assert config() == {'run_ai_gateway': True, 'run_ai_gateway_name': '%s,%s' % (new, uid)}
    assert 'converted' not in default(cm)

    # a harness's own key the same way
    config.set({'run_ai_gateway': True, 'run_ai_gateway_name': '%s,%s' % (new, uid), 'run_ai_gateway_codex': '%s,%s' % (new, uid)})
    third = 'gw-third-' + uuid.uuid4().hex[:6]
    rename(cm, new, third)
    r = choose(cm, harness='codex', connect=False)
    assert r['gateway'] == third and r['how'] == 'config run_ai_gateway_codex', r
    r = default(cm)
    assert r['harness'] == {'codex': third} and r['refs'] == {'codex': '%s,%s' % (third, uid)} and r['default'] == third
    assert sorted(r['converted']) == ['run_ai_gateway_codex', 'run_ai_gateway_name']


def test_a_bare_alias_of_before_is_read_and_kept_by_uid_once_shown(cm, tmp_path, config):
    name = gateway(cm, tmp_path, 'gw-bare-' + uuid.uuid4().hex[:6])
    ref = ref_of(cm, name)
    config.set({'run_ai_gateway': True, 'run_ai_gateway_name': name, 'run_ai_gateway_codex': name, 'run_ai_gateway_claude': 'login'})

    assert choose(cm, harness='claude', connect=False)['gateway'] == 'login'
    r = choose(cm, harness='opencode', connect=False)
    assert r['gateway'] == name and r['gateway_ref'] == ref and r['how'] == 'config run_ai_gateway'
    r = choose(cm, harness='codex', connect=False)
    assert r['gateway'] == name and r['how'] == 'config run_ai_gateway_codex'
    assert config()['run_ai_gateway_name'] == name             # read as before, nothing written by a run

    r = default(cm)
    assert r['return'] == 0 and r['default'] == name and r['harness'] == {'codex': name, 'claude': 'login'}
    assert r['converted'] == {'run_ai_gateway_name': ref, 'run_ai_gateway_codex': ref}
    assert config() == {'run_ai_gateway': True, 'run_ai_gateway_name': ref, 'run_ai_gateway_codex': ref, 'run_ai_gateway_claude': 'login'}


def test_a_gone_gateway_is_an_error_and_never_another_with_its_alias(cm, tmp_path, config):
    name = gateway(cm, tmp_path, 'gw-gone-' + uuid.uuid4().hex[:6])
    ref = ref_of(cm, name)
    assert default(cm, arg1=name)['return'] == 0
    r = cm.access({'category': 'ai.gateway', 'command': 'delete', 'arg1': ref, 'force': True, 'con': False})
    assert r['return'] == 0, r

    r = default(cm)
    assert r['return'] == 0 and r['gone'] == ['run_ai_gateway_name'] and r['name'] == ref and 'converted' not in r
    assert config()['run_ai_gateway_name'] == ref              # kept as it is: nothing is guessed
    r = choose(cm, harness='codex')
    assert r['return'] > 0 and 'not found' in r['error'], r
    r = choose(cm, harness='codex', connect=False)
    assert r['return'] == 0 and r['gateway'] == ref and 'gateway_ref' not in r

    # another gateway takes the alias: the default is still the gone one, an error - not the other account
    other = gateway(cm, tmp_path, name)
    assert ref_of(cm, other) != ref
    r = choose(cm, harness='codex')
    assert r['return'] > 0 and 'not found' in r['error'], r
    r = default(cm)
    assert r['gone'] == ['run_ai_gateway_name'] and config()['run_ai_gateway_name'] == ref


def test_the_list_to_choose_from_marks_the_default_by_its_uid(cm, tmp_path, config, monkeypatch, capsys):
    import builtins
    prefix = 'gw-mark-' + uuid.uuid4().hex[:6]
    first = gateway(cm, tmp_path, prefix + '-a')
    gateway(cm, tmp_path, prefix + '-b')
    assert default(cm, arg1=first)['return'] == 0
    renamed = prefix + '-c'
    rename(cm, first, renamed)
    monkeypatch.setattr(builtins, 'input', lambda prompt='': '')
    r = cm.access({'category': 'ai.gateway', 'command': 'pick', 'arg1': prefix + '-*', 'harness': 'claude', 'con': True})
    assert r['return'] == 0 and r['gateway'] == renamed and r['default'] == renamed, r
    shown = [line for line in capsys.readouterr().out.splitlines() if 'the default here' in line]
    assert len(shown) == 1 and renamed in shown[0]


def test_a_project_keeps_its_gateway_by_uid(cm, tmp_path, task_namespace, config):
    """run-ai records the gateway of a run as alias,UID (run_ai_config.gateway); the project's next run finds it by its
    UID after a rename, and a record of before (a bare alias) is read as before."""
    CTask = task_namespace('run-ai')['CTask']
    t = CTask.__new__(CTask)
    t.cm = cm
    name = gateway(cm, tmp_path, 'gw-project-' + uuid.uuid4().hex[:6])
    ref = ref_of(cm, name)
    uid = ref.split(',')[-1]
    assert t._gateway_ref(name) == ref and t._gateway_ref('login') == 'login'
    assert t._gateway_ref('no-such-gateway-' + uuid.uuid4().hex[:6]).startswith('no-such-gateway-')

    project = tmp_path / ('work-' + uuid.uuid4().hex[:6])
    project.mkdir()
    (project / '_desc.yaml').write_text('ai_gateway: login\n', encoding='utf-8')
    note = t._record_run_config(str(project), {'harness': 'claude', 'gateway': t._gateway_ref(name)})
    assert ref in note
    t._resolve_project = lambda project_arg, con, space, ai_dir: (str(project), 'work::w', 'test')
    recorded = t._saved_run_config('', None, None, '', '!AI')['gateway']
    assert recorded == ref

    renamed = 'gw-project-renamed-' + uuid.uuid4().hex[:6]
    rename(cm, name, renamed)
    ctx = {'control': {'con': False}}
    got, how, err, note = t._gateway_choice(ctx, 'claude', '', '', False, str(project), recorded)
    assert err is None and got == renamed and how.startswith("the project's run_ai_config"), (got, how, err)
    assert t._gateway_ref(got) == '%s,%s' % (renamed, uid)

    # a record of before: the bare alias, read as before
    got, how, err, note = t._gateway_choice(ctx, 'claude', '', '', False, str(project), renamed)
    assert err is None and got == renamed

    # a record whose gateway is gone: said, never another account
    cm.access({'category': 'ai.gateway', 'command': 'delete', 'arg1': ref, 'force': True, 'con': False})
    got, how, err, note = t._gateway_choice(ctx, 'claude', '', '', False, str(project), recorded)
    assert got == '' and err['return'] > 0 and 'this project ran with last' in err['error'] and ref in err['error']
