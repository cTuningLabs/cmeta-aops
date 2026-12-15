"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The clean-up of the files made before the task engine kept less of an environment ("cx task clean-env"; the helpers of
category/task/api/ctask.py), offline (no engine): a text is cleaned once and the rest of it stays byte for byte, in
the style the file was written in (indent, order of keys, line endings, a mark at its start); a text that is no such
file is left alone; a file is written beside itself and replaced only when asked; a reproduction folder (the
request, the words of the command line in run.json and in the README).

The rule itself: test_task_env_kept.py. End to end, through the command: test_task_env_kept_runs.py.
"""

import difflib
import importlib.util
import json
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

VALUE = 'zq-canary-value-1234'      # a made-up secret: never a real one


@pytest.fixture(scope = 'module')
def rule():
    spec = importlib.util.spec_from_file_location('ctask_clean_env_under_test', str(REPO_ROOT / 'category' / 'task' / 'api' / 'ctask.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OLD_CTX = {'category': {'artifact_alias': 'task'}, 'last_self_time': 0.30000000000000004, 'nested_call': 0,
           'origin': {'cli': {'caller': 'cx', 'cmd': ['tool', 'setup', 'x', '--env.ZQ_WORD_TOKEN=' + VALUE]}, 'pwd': 'zq-pwd'},
           'tasks': {'global': {'host': {'os': {'uname': 'zq'}, 'os_env': {'PATH': 'zq-path', 'ZQ_CANARY_TOKEN': VALUE, 'ZQ_UNI': 'zq-\u00e9'}}},
                     'local': {'cmd': {'cur_env': {'PATH': 'zq-path', 'ZQ_CANARY_TOKEN': VALUE}, 'env': {}, 'returncode': 0}}}}


def text_of(data, **style):
    return json.dumps(data, **dict({'indent': 2, 'sort_keys': True}, **style)) + '\n'


def test_a_text_made_before_the_rule_is_cleaned_once_and_the_rest_stays_byte_for_byte(rule):
    old = text_of(OLD_CTX)

    r = rule.clean_kept_text(old, 'cmeta-task-cached-ctx.json', {})

    new = r['text']
    assert r['as_written'] and VALUE not in new and new.endswith('}\n') and '\r' not in new
    assert r['left_out'] == {'tasks/global/host/os_env': {'PATH': 7, 'ZQ_CANARY_TOKEN': 20, 'ZQ_UNI': 4},
                             'tasks/local/cmd/cur_env': {'PATH': 7, 'ZQ_CANARY_TOKEN': 20}, 'origin/cli/cmd': {'ZQ_WORD_TOKEN': 20}}
    assert r['why'] == {'PATH': 'whole', 'ZQ_CANARY_TOKEN': 'name', 'ZQ_UNI': 'whole', 'ZQ_WORD_TOKEN': 'word'}

    # byte for byte: the lines that went are the variables of the two emptied blocks (with the braces around them) and
    # the word that lost its value; the lines that came are the emptied blocks, the word and the record; every other
    # line of the old text is in the new one as it was, in the same order
    data = json.loads(new)
    assert data['_env_left_out'] == r['left_out']
    old_lines, new_lines = old.splitlines(), new.splitlines()
    went, came, same = [], [], 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk = False).get_opcodes():
        if tag == 'equal':
            same += i2 - i1
        else:
            went += [x.strip().rstrip(',') for x in old_lines[i1:i2]]         # (a comma at the end depends on the place of a line)
            came += [x.strip().rstrip(',') for x in new_lines[j1:j2]]
    assert same == len(old_lines) - len(went)
    assert sorted(went) == sorted(['"os_env": {', '"PATH": "zq-path"', '"ZQ_CANARY_TOKEN": "%s"' % VALUE, '"ZQ_UNI": "zq-\\u00e9"', '}',
                                   '"cur_env": {', '"PATH": "zq-path"', '"ZQ_CANARY_TOKEN": "%s"' % VALUE, '}',
                                   '"--env.ZQ_WORD_TOKEN=%s"' % VALUE]), went
    record = [x.strip().rstrip(',') for x in text_of({'_env_left_out': r['left_out']}).splitlines()[1:-1]]
    assert sorted(came) == sorted(['"os_env": {}', '"cur_env": {}', '"--env.ZQ_WORD_TOKEN=<left out: 20 characters>"'] + record), came
    assert '"last_self_time": 0.30000000000000004,' in new

    # once: the cleaned text holds nothing more to leave out
    assert rule.clean_kept_text(new, 'cmeta-task-cached-ctx.json', {})['text'] is None

    # a file that is used again keeps the os_env values that carry no secret
    r = rule.clean_kept_text(old, 'cmeta-task-cached-result.json', {})
    assert json.loads(r['text'])['tasks']['global']['host']['os_env'] == {'PATH': 'zq-path', 'ZQ_UNI': 'zq-\u00e9'}

    # a request is cleaned without a record
    r = rule.clean_kept_text(text_of({'arg1': 'x', 'env': {'ZQ_CANARY_TOKEN': VALUE}}), 'cmeta-repro-input.json', {})
    assert json.loads(r['text']) == {'arg1': 'x', 'env': {}}


@pytest.mark.parametrize('style', [{'indent': 2, 'sort_keys': False}, {'indent': 1, 'sort_keys': True}, {'indent': None, 'sort_keys': True},
                                   {'indent': 2, 'sort_keys': True, 'ensure_ascii': False}, {'indent': 4, 'sort_keys': False}])
def test_a_text_keeps_the_style_it_was_written_in(rule, style):
    # (keys in the order of the file, not of the alphabet, for the texts that are not sorted)
    ctx = OLD_CTX if style['sort_keys'] else {k: OLD_CTX[k] for k in ('tasks', 'origin', 'category', 'nested_call', 'last_self_time')}
    old = text_of(ctx, **style)
    assert rule.json_style(old, json.loads(old)) == (style['indent'], style['sort_keys'], style.get('ensure_ascii', True), '\n')

    r = rule.clean_kept_text(old, 'cmeta-task-cached-ctx.json', {})

    expected, _ = rule.for_file(ctx, {})
    assert r['as_written'] and r['text'] == text_of(expected, **style) and VALUE not in r['text']


def test_line_endings_a_mark_at_the_start_and_texts_that_are_no_such_file(rule):
    old = text_of(OLD_CTX)

    # Windows line endings (a file that went through a checkout) and a byte order mark are kept
    r = rule.clean_kept_text('\ufeff' + old.replace('\n', '\r\n'), 'cmeta-task-cached-ctx.json', {})
    assert r['as_written'] and r['text'].startswith('\ufeff{\r\n') and '\n' not in r['text'].replace('\r\n', '') and VALUE not in r['text']

    # a text no writer of cMeta made (a hand-made layout): cleaned all the same, written again the task engine's way
    odd = old.replace('{\n', '{ \n', 1)
    r = rule.clean_kept_text(odd, 'cmeta-task-cached-ctx.json', {})
    assert not r['as_written'] and r['text'] == text_of(rule.for_file(OLD_CTX, {})[0])

    # not JSON: an error, no text; JSON that is no dict, or holds no variable: nothing to do
    assert 'not JSON' in rule.clean_kept_text('{not json', 'cmeta-task-cached-ctx.json', {})['error']
    assert rule.clean_kept_text('[1, 2]\n', 'cmeta-task-cached-ctx.json', {})['text'] is None
    assert rule.clean_kept_text(text_of({'return': 0, 'path': 'zq'}), 'cmeta-task-cached-result.json', {})['text'] is None


def test_a_file_is_cleaned_beside_itself_and_only_when_asked(rule, tmp_path):
    file = tmp_path / 'cmeta-task-cached-ctx.json'
    old = text_of(OLD_CTX).encode('utf-8')
    file.write_bytes(old)

    r = rule.clean_kept_file(str(file), {}, apply = False)
    assert not r['changed'] and len(r['left_out']) == 3 and 'text' not in r and file.read_bytes() == old, 'a plan changes nothing'

    r = rule.clean_kept_file(str(file), {}, apply = True)
    assert r['changed'] and VALUE.encode() not in file.read_bytes() and b'\r' not in file.read_bytes()
    assert [p.name for p in tmp_path.iterdir()] == ['cmeta-task-cached-ctx.json'], 'nothing is left beside it'

    r = rule.clean_kept_file(str(file), {}, apply = True)
    assert not r['changed'] and r['left_out'] == {}, 'once'

    assert 'cannot be read' in rule.clean_kept_file(str(tmp_path / 'none.json'), {}, apply = True)['error']


def test_a_reproduction_folder(rule, tmp_path):
    folder = tmp_path / 'repro' / '20261215-200000'
    folder.mkdir(parents = True)
    words = ['task', 'run', 'x', '--env.ZQ_WORD_TOKEN=' + VALUE, '-q']
    (folder / 'repro.json').write_text(json.dumps({'arg1': 'x', 'env': {'ZQ_WORD_TOKEN': VALUE}}, indent = 2) + '\n', encoding = 'utf-8')
    (folder / 'run.json').write_text(json.dumps({'stamp': 'zq', 'command_line': words, 'return': 0}, indent = 2) + '\n', encoding = 'utf-8')
    (folder / 'tools.json').write_text('{}\n', encoding = 'utf-8')
    (folder / 'README.md').write_text('# Reproduce this run\n\n    ' + ' '.join(words) + '\n\nRerun it.\n', encoding = 'utf-8')

    assert rule.is_repro_folder(str(folder)) and not rule.is_repro_folder(str(tmp_path)) and not rule.is_repro_folder(str(folder.parent))

    r = rule.clean_kept_file(str(folder / 'repro.json'), {}, apply = True, repro = True)
    assert r['changed'] and json.loads((folder / 'repro.json').read_text(encoding = 'utf-8')) == {'arg1': 'x', 'env': {}}

    r = rule.clean_kept_file(str(folder / 'run.json'), {}, apply = True, repro = True)
    run = json.loads((folder / 'run.json').read_text(encoding = 'utf-8'))
    kept = ['task', 'run', 'x', '--env.ZQ_WORD_TOKEN=<left out: 20 characters>', '-q']
    assert r['changed'] and run == {'stamp': 'zq', 'command_line': kept, 'return': 0, 'env_left_out': {'command_line': {'ZQ_WORD_TOKEN': 20}}}

    assert rule.clean_repro_readme(str(folder / 'README.md'), r['words'][0], r['words'][1], apply = True)
    assert (folder / 'README.md').read_text(encoding = 'utf-8') == '# Reproduce this run\n\n    ' + ' '.join(kept) + '\n\nRerun it.\n'
    assert not any(VALUE in p.read_text(encoding = 'utf-8') for p in folder.iterdir())

    # once
    assert not rule.clean_kept_file(str(folder / 'run.json'), {}, apply = True, repro = True)['changed']
