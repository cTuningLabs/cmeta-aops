"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The clean-up of the files made before the task engine kept less of an environment ("cx task clean-env"; the helpers of
category/task/api/ctask.py), offline (no engine): a text is cleaned once and the rest of it stays byte for byte, in
the style the file was written in (indent, order of keys, line endings, a mark at its start); a text that is no such
file is left alone; a file is written beside itself and replaced only when asked - never through a link, a
read-only file too; a reproduction folder (the request, the words of the command line in run.json and in the README).

The rule itself: test_task_env_kept.py. End to end, through the command: test_task_env_kept_runs.py.
"""

import difflib
import importlib.util
import json
import os
import pathlib
import stat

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

    # both ways of ending a line in one file: cleaned, written again with one of them - and said
    r = rule.clean_kept_text(old.replace('\n', '\r\n', 3), 'cmeta-task-cached-ctx.json', {})
    assert not r['as_written'] and VALUE not in r['text'] and '\n' not in r['text'].replace('\r\n', '')

    # not JSON (a text nested deeper than can be read too): an error, no text; JSON that holds no variable: nothing to do
    assert 'not JSON' in rule.clean_kept_text('{not json', 'cmeta-task-cached-ctx.json', {})['error']
    assert 'not JSON' in rule.clean_kept_text('[' * 200000 + ']' * 200000, 'cmeta-task-cached-ctx.json', {})['error']
    assert rule.clean_kept_text('[1, 2]\n', 'cmeta-task-cached-ctx.json', {})['text'] is None
    assert rule.clean_kept_text('7\n', 'cmeta-task-cached-ctx.json', {})['text'] is None
    assert rule.clean_kept_text(text_of({'return': 0, 'path': 'zq'}), 'cmeta-task-cached-result.json', {})['text'] is None

    # a file that is a list is cleaned as well (without a record: a list takes none)
    r = rule.clean_kept_text(text_of([{'env': {'HF_TOKEN': VALUE, 'ZQ_PLAIN': '1'}}]), 'cmeta-ctx.json', {})
    assert r['as_written'] and json.loads(r['text']) == [{'env': {'ZQ_PLAIN': '1'}}] and r['left_out'] == {'0/env': {'HF_TOKEN': 20}}

    # what the helper gives back never holds a value: names and lengths (the text aside, which is the file's)
    r = rule.clean_kept_text(old, 'cmeta-task-cached-ctx.json', {})
    assert VALUE not in repr({k: v for k, v in r.items() if k != 'text'}) and 'words' not in r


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


def test_a_file_left_beside_by_a_stopped_run_and_a_read_only_file(rule, tmp_path):
    file = tmp_path / 'cmeta-task-cached-ctx.json'
    old = text_of(OLD_CTX).encode('utf-8')

    # <file>.new left by a clean-up that was stopped: made new, not written into
    file.write_bytes(old)
    (tmp_path / (file.name + '.new')).write_bytes(b'zq-left-over')
    r = rule.clean_kept_file(str(file), {}, apply = True)
    assert r['changed'] and [p.name for p in tmp_path.iterdir()] == [file.name] and VALUE.encode() not in file.read_bytes()

    # a folder where <file>.new would be: refused, the file stays as it was
    file.write_bytes(old)
    (tmp_path / (file.name + '.new')).mkdir()
    r = rule.clean_kept_file(str(file), {}, apply = True)
    assert not r['changed'] and 'no plain file' in r['error'] and file.read_bytes() == old
    (tmp_path / (file.name + '.new')).rmdir()

    # a read-only file is cleaned and stays read-only; nothing is left beside it
    os.chmod(str(file), stat.S_IREAD)
    try:
        r = rule.clean_kept_file(str(file), {}, apply = True)
        assert r['changed'] and VALUE.encode() not in file.read_bytes(), r.get('error')
        assert not stat.S_IMODE(os.stat(str(file)).st_mode) & stat.S_IWRITE, 'still read-only'
        assert [p.name for p in tmp_path.iterdir()] == [file.name]
    finally:
        os.chmod(str(file), stat.S_IREAD | stat.S_IWRITE)


def test_a_link_is_never_followed_or_written_through(rule, tmp_path):
    real = tmp_path / 'real' / 'cmeta-task-cached-ctx.json'
    real.parent.mkdir()
    old = text_of(OLD_CTX).encode('utf-8')
    real.write_bytes(old)
    (tmp_path / 'linked').mkdir()
    link = tmp_path / 'linked' / 'cmeta-task-cached-ctx.json'
    try:
        os.symlink(str(real), str(link))
    except (OSError, NotImplementedError):
        pytest.skip('this system lets this user make no links')

    # a file that is a link: said, not replaced by a plain file (the file it names is cleaned where it lies)
    r = rule.clean_kept_file(str(link), {}, apply = True)
    assert not r['changed'] and 'a link' in r['error'] and link.is_symlink() and real.read_bytes() == old
    r = rule.clean_repro_readme(str(link), {}, apply = True)
    assert not r['changed'] and 'a link' in r['error']

    # a link planted where <file>.new would be: what it names is never written
    target = tmp_path / 'target.txt'
    target.write_bytes(b'zq-not-to-be-touched')
    os.symlink(str(target), str(real) + '.new')
    r = rule.clean_kept_file(str(real), {}, apply = True)
    assert not r['changed'] and 'no plain file' in r['error']
    assert target.read_bytes() == b'zq-not-to-be-touched' and real.read_bytes() == old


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
    assert 'words' not in r and VALUE not in repr(r)

    # the README is a file of its own: cleaned whatever run.json says by now (a clean-up stopped between the two
    # files is finished by the next one), a plan first
    readme = folder / 'README.md'
    r = rule.clean_repro_readme(str(readme), {}, apply = False)
    assert not r['changed'] and r['left_out'] == {'README.md': {'ZQ_WORD_TOKEN': 20}} and VALUE in readme.read_text(encoding = 'utf-8')
    r = rule.clean_repro_readme(str(readme), {}, apply = True)
    assert r['changed'] and r['why'] == {'ZQ_WORD_TOKEN': 'word'}
    assert readme.read_text(encoding = 'utf-8') == '# Reproduce this run\n\n    ' + ' '.join(kept) + '\n\nRerun it.\n'
    assert not any(VALUE in p.read_text(encoding = 'utf-8') for p in folder.iterdir())

    # once
    assert not rule.clean_kept_file(str(folder / 'run.json'), {}, apply = True, repro = True)['changed']
    r = rule.clean_repro_readme(str(readme), {}, apply = True)
    assert not r['changed'] and r['left_out'] == {}
    assert 'cannot be read' in rule.clean_repro_readme(str(folder / 'none.md'), {}, apply = True)['error']

    # a value with a space in it is one word in run.json and many in the README: it goes whole, by the words of
    # run.json, while that file still has them
    words = ['task', 'run', 'x', '--env.DB_PASS=zq a b ' + VALUE, '-q']
    (folder / 'run.json').write_text(json.dumps({'command_line': words, 'env_left_out': 'zq-no-dict'}, indent = 2) + '\n', encoding = 'utf-8')
    readme.write_text('    ' + ' '.join(words) + '\n', encoding = 'utf-8')
    r = rule.clean_repro_readme(str(readme), {}, apply = True)
    assert r['changed'] and readme.read_text(encoding = 'utf-8') == '    task run x --env.DB_PASS=<left out: 27 characters> -q\n'

    # ... and a record in run.json that is no dict is replaced by one
    r = rule.clean_kept_file(str(folder / 'run.json'), {}, apply = True, repro = True)
    assert r['changed'] and json.loads((folder / 'run.json').read_text(encoding = 'utf-8'))['env_left_out'] == {'command_line': {'DB_PASS': 27}}

    # a command line kept as one text
    (folder / 'run.json').write_text(json.dumps({'command_line': 'task run x --env.HF_TOKEN=' + VALUE}) + '\n', encoding = 'utf-8')
    r = rule.clean_kept_file(str(folder / 'run.json'), {}, apply = True, repro = True)
    assert r['changed'] and json.loads((folder / 'run.json').read_text(encoding = 'utf-8'))['command_line'] == \
        'task run x --env.HF_TOKEN=<left out: 20 characters>'
