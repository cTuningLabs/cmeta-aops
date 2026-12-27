"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The runner of test-on-hosts runs a round in a throwaway cMeta home (CMETA_HOME). A host whose cx is a wrapper script
exporting a home of its own (the WSL Ubuntu 24.04 host, 2026-10-17) ran the commands in the user's home and its plug
said "already registered": the runner now says so in steps.txt and does not plug the tree into the user's home. An
engine without --print-home (older than 0.35.2) gives no folder, and the tree is plugged as before.

Every round's steps run with a venv of the round activated (2026-12-24), unless its record (cmeta-test.json) says
round.venv false; the tests of the home leave it out, so that they make no venv each.
"""

import json
import os
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / 'task' / 'test-on-hosts' / 'runner.py'


def fake_cx(folder):
    # A cx that answers --print-home with FAKE_HOME and writes its other calls into FAKE_LOG
    folder.mkdir()
    if os.name == 'nt':
        (folder / 'cx.cmd').write_text('@echo off\r\n'
                                       'if "%~1"=="--print-home" (\r\n'
                                       '  echo %FAKE_HOME%\r\n'
                                       '  exit /b 0\r\n'
                                       ')\r\n'
                                       '>>"%FAKE_LOG%" echo %*\r\n'
                                       'exit /b 0\r\n')
    else:
        path = folder / 'cx'
        path.write_text('#!/bin/sh\n'
                        'if [ "$1" = "--print-home" ]; then echo "$FAKE_HOME"; exit 0; fi\n'
                        'echo "$@" >> "$FAKE_LOG"\n')
        path.chmod(0o755)


def run_round(tmp_path, answer, commands = ('task run test-python -q',), venv = False, extra_env = None):
    fake_cx(tmp_path / 'bin')
    tree = tmp_path / 'tree'
    tree.mkdir()
    root = tmp_path / 'round'
    log = tmp_path / 'calls.log'

    # the round's record, as test-on-hosts writes it: round.venv
    root.mkdir(exist_ok = True)
    (root / 'cmeta-test.json').write_text(json.dumps({'round': {'venv': venv}}))

    env = dict(os.environ, PATH = str(tmp_path / 'bin') + os.pathsep + os.environ.get('PATH', ''),
               FAKE_HOME = answer(root), FAKE_LOG = str(log), **(extra_env or {}))
    env.pop('VIRTUAL_ENV', None)
    subprocess.run([sys.executable, str(RUNNER), str(root), str(tree)] + list(commands), env = env,
                   stdin = subprocess.DEVNULL, check = True, timeout = 300)

    steps = (root / 'work' / 'steps.txt').read_text().splitlines()
    if not venv:
        assert steps[0] == 'venv: none (the round asked for none: --venv=no)'
        steps = steps[1:]
    calls = log.read_text().splitlines() if log.exists() else []
    return steps, calls


def test_a_cx_with_a_home_of_its_own_is_said_and_not_plugged_into(tmp_path):
    own = tmp_path / 'user-home'
    own.mkdir()
    steps, calls = run_round(tmp_path, lambda root: str(own))

    assert steps[0].startswith("home: the host's cx keeps its own home " + str(own))
    assert not [c for c in calls if 'repo plug' in c]
    assert [c for c in calls if 'task run test-python -q' in c] and steps[1].startswith('1: exit 0 in ')


def test_a_cx_that_takes_the_round_home_gets_the_tree_plugged(tmp_path):
    steps, calls = run_round(tmp_path, lambda root: str(root / 'home'))

    assert steps[0].startswith('plug: exit 0 in ') and [c for c in calls if 'repo plug' in c]


def test_an_engine_without_print_home_gets_the_tree_plugged_as_before(tmp_path):
    steps, calls = run_round(tmp_path, lambda root: 'cMeta notice: unknown flag --print-home')

    assert steps[0].startswith('plug: exit 0 in ') and [c for c in calls if 'repo plug' in c]


def test_the_commands_can_come_from_a_json_file_in_the_root(tmp_path):
    # A Windows host gets them so (commands.json next to the runner), out of reach of cmd.exe's quoting
    root = tmp_path / 'round'
    root.mkdir()
    (root / 'commands.json').write_text(json.dumps(['task run test-python -q', 'task run test-c -q']))
    steps, calls = run_round(tmp_path, lambda root: str(root / 'home'), commands = ['@commands.json'])

    # (the commands by their numbers: the steps before them - the plug, on Windows the home's file cache - have names)
    assert [s.split(': ', 2)[2] for s in steps if s.split(':')[0].isdigit()] == ['task run test-python -q', 'task run test-c -q']
    assert any('test-python' in c for c in calls) and any('test-c ' in c for c in calls)


def test_a_round_runs_its_steps_in_a_venv_of_its_own(tmp_path):
    """By default a step runs with the round's venv active: a program that installs Python packages without a venv of
    its own installs them there, not into the Python of cx (2026-12-24: torch went into a uv tool's cMeta)."""
    show = '!python -c "import os, sys; print(sys.prefix); print(os.environ.get(\'VIRTUAL_ENV\'))"'
    steps, calls = run_round(tmp_path, lambda root: str(root / 'home'), commands = [show], venv = True)

    venv = tmp_path / 'round' / 'venv'
    assert steps[0].startswith('venv: %s (' % venv) and steps[0].endswith('), active in every step'), steps
    out = (tmp_path / 'round' / 'work' / 'step-1.log').read_text().split()
    assert [os.path.normcase(os.path.realpath(x)) for x in out[-2:]] == [os.path.normcase(os.path.realpath(str(venv)))] * 2


def test_a_venv_with_which_cx_does_not_answer_is_dropped_and_said(tmp_path):
    """A cx that runs through "env python3" would run on the venv's Python, which has no cMeta: the runner keeps the
    venv only when cx --version answers with it active, and says why there is none."""
    if os.name == 'nt':
        fails = '@echo off\r\nif defined VIRTUAL_ENV exit /b 1\r\nif "%~1"=="--print-home" (\r\n  echo %FAKE_HOME%\r\n  exit /b 0\r\n)\r\n>>"%FAKE_LOG%" echo %*\r\nexit /b 0\r\n'
    else:
        fails = '#!/bin/sh\n[ -n "$VIRTUAL_ENV" ] && exit 1\nif [ "$1" = "--print-home" ]; then echo "$FAKE_HOME"; exit 0; fi\necho "$@" >> "$FAKE_LOG"\n'
    original = fake_cx

    def failing_cx(folder):
        original(folder)
        path = folder / ('cx.cmd' if os.name == 'nt' else 'cx')
        path.write_text(fails)
        if os.name != 'nt':
            path.chmod(0o755)

    globals()['fake_cx'] = failing_cx
    try:
        steps, calls = run_round(tmp_path, lambda root: str(root / 'home'), venv = True)
    finally:
        globals()['fake_cx'] = original

    assert steps[0].startswith('venv: NONE - ') and 'cx --version fails with it active' in steps[0], steps
    assert not (tmp_path / 'round' / 'venv').exists()
    assert [c for c in calls if 'task run test-python -q' in c]
