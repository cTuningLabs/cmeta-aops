"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The decoupled run of the task cmd (--cmd_prepare / --cmd_resume / --cmd_shell, the task category's "THE DECOUPLED
RUN"): --cmd_prepare writes _run_before / _run_after / _run_state.json at the step and runs nothing; _run_before runs
the step without cMeta and leaves its return code in _run_rc.txt; --cmd_resume takes it and the call goes on; what
does not fit is refused with the reason. Offline: the commands are small Python scripts.
"""

import json
import os
import subprocess
import sys

import pytest

WINDOWS = os.name == 'nt'
PY = f'"{sys.executable}"'


def writer(marker, code = 0):
    """A command that writes the value of CM_DECOUPLED into marker and ends with code (RC_WANTED overrides it)."""
    return (f'{PY} -c "import os,sys; open(r\'{marker}\',\'w\').write(os.environ.get(\'CM_DECOUPLED\',\'\')); '
            f'sys.exit(int(os.environ.get(\'RC_WANTED\',\'{code}\')))"')


def run_cmd(cm, cmd, folder, **extra):
    p = {'category': 'task', 'command': 'run', 'arg1': 'cmd', 'cmd': cmd, 'chdir': str(folder),
         'env': {'CM_DECOUPLED': 'a b&c|d%e'}, 'con': False, 'quiet': True}
    p.update(extra)
    return cm.access(p)


def by_hand(folder, **env):
    """_run_before as a person runs it: its exit code."""
    path = os.path.join(str(folder), '_run_before' + ('.bat' if WINDOWS else '.sh'))
    e = dict(os.environ, **env)
    p = subprocess.run(['cmd.exe', '/c', path] if WINDOWS else ['bash', path], env = e, stdin = subprocess.DEVNULL,
                       capture_output = True, text = True)
    return p.returncode


# ----------------------------------------------------------------------------------------------------------------
# The helpers, offline

def test_words_of_a_bat_line(task_namespace):
    CTask = task_namespace('cmd')['CTask']
    assert CTask.bat_arg('plain') == 'plain'
    assert CTask.bat_arg('a b') == '"a b"'
    assert CTask.bat_arg('x&y') == '"x&y"'
    assert CTask.bat_arg('50%') == '"50%%"'
    assert CTask.bat_arg('say "hi"') == '"say \\"hi\\""'
    assert CTask.bat_arg('C:\\a b\\') == '"C:\\a b\\\\"'
    assert CTask.command_line_text(['cx', 'a b', "it's"], windows = False) == "cx 'a b' 'it'\"'\"'s'"


def test_script_lines_stop_at_the_first_failure(task_namespace):
    CTask = task_namespace('cmd')['CTask']
    lines = CTask.script_lines(['one', 'two 50%'], 'R', windows = True)
    assert lines[0] == 'if exist "R" del "R"'
    assert lines[1] == 'call one' and 'call two 50%%' in lines
    assert sum(1 for x in lines if x.startswith('if not "%CMETA_RC%"=="0"')) == 2
    assert lines[-1] == '>"R" echo 0'

    lines = CTask.script_lines(['one', 'two'], '/r', '/o', '/e', windows = False)
    assert lines[0] == 'rm -f /r /o /e'
    assert lines[1] == 'one > >(tee -a /o) 2> >(tee -a /e >&2)'
    assert sum(1 for x in lines if x.startswith('rc=$?')) == 2
    assert lines[-1] == 'echo 0 > /r'


def test_the_step_of_the_call(task_namespace):
    CTask = task_namespace('cmd')['CTask']

    def ctx(step, key, stopped = False):
        d = {'mode': 'prepare', 'step': step}
        if stopped:
            d['stopped'] = {'step': step}
        return {'tasks': {'decoupled': d, 'run_control': {'storage_key': key}}}

    assert CTask.decoupled_mode({'tasks': {}}) is None
    assert CTask.decoupled_mode(ctx('run-program', 'run-program')) == 'prepare'
    assert CTask.decoupled_mode(ctx('run-program', 'compile-program')) is None
    assert CTask.decoupled_mode(ctx('all', 'compile-program')) == 'prepare'
    assert CTask.decoupled_mode(ctx('run-program', 'whatever', stopped = True)) == 'stopped'


def test_secrets_are_masked_as_the_engine_masks_them(task_namespace):
    CTask = task_namespace('cmd')['CTask']
    assert CTask.masked(['tool --token=abc --x'], ['--token=']) == ['tool --token=*** --x']


# ----------------------------------------------------------------------------------------------------------------
# Through the engine

def test_prepare_by_hand_resume(cm, tmp_path):
    marker = tmp_path / 'out.txt'
    cmd = writer(marker)

    r = run_cmd(cm, cmd, tmp_path, cmd_prepare = True)
    assert r['return'] == 0, r.get('error')
    assert r['decoupled']['step'] == 'cmd'
    assert not marker.exists(), 'the step ran'

    ext = '.bat' if WINDOWS else '.sh'
    for name in ('_run_before' + ext, '_run_after' + ext, '_run_state.json'):
        assert (tmp_path / name).is_file(), name
    state = json.loads((tmp_path / '_run_state.json').read_text(encoding = 'utf-8'))
    assert state['commands'] == [cmd] and state['step'] == 'cmd'
    # a call from Python has no command line to repeat: _run_after says so and fails
    assert 'from Python' in (tmp_path / ('_run_after' + ext)).read_text(encoding = 'utf-8')

    assert by_hand(tmp_path) == 0
    assert marker.read_text() == 'a b&c|d%e'
    assert (tmp_path / '_run_rc.txt').read_text().strip() == '0'

    r = run_cmd(cm, cmd, tmp_path, cmd_resume = True)
    assert r['return'] == 0, r.get('error')
    assert r['returncode'] == 0


def test_a_failed_run_by_hand_fails_the_resume(cm, tmp_path):
    marker = tmp_path / 'out.txt'
    cmd = writer(marker)
    assert run_cmd(cm, cmd, tmp_path, cmd_prepare = True)['return'] == 0
    assert by_hand(tmp_path, RC_WANTED = '3') == 3
    assert (tmp_path / '_run_rc.txt').read_text().strip() == '3'
    r = run_cmd(cm, cmd, tmp_path, cmd_resume = True)
    assert r['return'] > 0 and 'return code 3' in r['error'], r


def test_refusals(cm, tmp_path):
    cmd = writer(tmp_path / 'out.txt')

    r = run_cmd(cm, cmd, tmp_path, cmd_resume = True)
    assert r['return'] > 0 and 'was not prepared' in r['error'], r

    assert run_cmd(cm, cmd, tmp_path, cmd_prepare = True)['return'] == 0
    r = run_cmd(cm, cmd, tmp_path, cmd_resume = True)
    assert r['return'] > 0 and 'not run to its end' in r['error'], r

    r = run_cmd(cm, writer(tmp_path / 'other.txt'), tmp_path, cmd_resume = True)
    assert r['return'] > 0 and 'the request changed' in r['error'], r

    r = run_cmd(cm, cmd, tmp_path, cmd_prepare = True, cmd_resume = True)
    assert r['return'] > 0 and 'one of them at a time' in r['error'], r

    r = run_cmd(cm, cmd, tmp_path, cmd_shell = True)
    assert r['return'] > 0 and 'does not go with -q' in r['error'], r

    r = run_cmd(cm, cmd, tmp_path, cmd_prepare = 'no-such-step')
    assert r['return'] > 0 and 'nothing was prepared' in r['error'], r

    r = run_cmd(cm, cmd, tmp_path, cmd_prepare = 'all')
    assert r['return'] > 0 and 'only --cmd_shell takes "all"' in r['error'], r


def test_a_new_prepare_forgets_the_run_before(cm, tmp_path):
    cmd = writer(tmp_path / 'out.txt')
    assert run_cmd(cm, cmd, tmp_path, cmd_prepare = True)['return'] == 0
    assert by_hand(tmp_path) == 0
    assert (tmp_path / '_run_rc.txt').is_file()
    # prepared again: the return code of the run before is not this run's
    assert run_cmd(cm, cmd, tmp_path, cmd_prepare = True)['return'] == 0
    assert not (tmp_path / '_run_rc.txt').exists()


def test_without_the_words_nothing_changes(cm, tmp_path):
    marker = tmp_path / 'out.txt'
    r = run_cmd(cm, writer(marker), tmp_path)
    assert r['return'] == 0 and marker.read_text() == 'a b&c|d%e'
    assert not (tmp_path / '_run_state.json').exists()
