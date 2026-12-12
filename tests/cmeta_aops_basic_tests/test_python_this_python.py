"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
Authors: Grigori Fursin.

The Python cMeta runs on, asked for by its word `{{sys.executable}}` (2026-12-11):

- in a task's `uses` the word passes on to the setup task as it does from the command line; before, the task engine
  expanded it first and stopped: 'Missing key "sys.executable"'. In a `set_env` it is that Python's path;
- the python tool takes that very Python as it is - in a venv or not; a venv is made ON it only when the request asks
  for one (with.venv). Before, the default venv rejected a Python that is no venv and made one on another Python.

The rules of the tool offline; the task engine with a made-up task in a made-up repository plugged into the tests'
throwaway cMeta home (conftest.py). The made-up task asks for no pip: nothing is installed, nothing is downloaded.
"""

import os
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
WORD = '{{sys.executable}}'


@pytest.fixture(scope = 'module')
def py():
    path = REPO_ROOT / 'tool' / 'python' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8').replace('from tool_c393ba5c6fa14f66.api.ctool import InitCTool',
                                                     'class InitCTool: pass')
    ns = {'__name__': 'tool_python', '__file__': str(path)}
    exec(compile(src, str(path), 'exec'), ns)
    return ns


def tool_of(py):
    tool = object.__new__(py['CTool'])
    tool.cm = type('CM', (), {'debug': False, 'error': staticmethod(lambda msg, code = 1: {'return': code, 'error': msg})})()
    return tool


def test_the_word_is_that_very_python_and_a_venv_on_it_only_when_asked(py):
    tool = tool_of(py)

    params = {'tool_path': WORD}
    assert tool.check_params({'tasks': {}}, params)['return'] == 0
    assert params['with'] == {'venv': False, 'pip': True}, 'taken as it is: no venv by default'
    assert params['tool_path'] == WORD and 'python_base' not in params, 'the setup task resolves the word'

    # a venv asked for: made ON the Python cMeta runs on (when it is no venv itself) - never on another one
    params = {'tool_path': WORD, 'with': {'venv': True}}
    assert tool.check_params({'tasks': {}}, params)['return'] == 0
    if py['is_venv_python'](sys.executable):
        assert params['tool_path'] == WORD and 'python_base' not in params
    else:
        assert params['python_base'] == os.path.normpath(os.path.abspath(sys.executable)) and 'tool_path' not in params
        assert params['paths'] == [os.path.dirname(params['python_base'])]

    # ... and a version beside the word is refused as beside any named interpreter that a venv is made on
    if not py['is_venv_python'](sys.executable):
        r = tool.check_params({'tasks': {}}, {'tool_path': WORD, 'with': {'venv': True}, 'version': '3.13'})
        assert r['return'] == 1 and 'cannot both be given' in r['error']

    # what the word does not touch: a request without it keeps the default venv
    params = {}
    assert tool.check_params({'tasks': {}}, params)['return'] == 0 and params['with'] == {'venv': True, 'pip': True}


def made_up_task(cm, tmp_path, uses_python):
    repo = tmp_path / 'made-up-this-python'
    task = repo / 'task' / 'try-this-python'
    task.mkdir(parents = True)
    (repo / '_cmr.yaml').write_text('artifact: made-up-this-python,5d302a0b1c2d3e4f\ncategory: repo,f4f792ab40c7498f\n', encoding = 'utf-8')
    (task / '_cmeta.yaml').write_text('artifact: try-this-python,6e413b1c2d3e4f50\ncategory: task,c36be4b9314a45e0\n', encoding = 'utf-8')
    (task / 'which.py').write_text('import os, sys\n'
                                   'with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "which.txt"), "w", encoding = "utf-8") as f:\n'
                                   '    f.write(sys.executable + "\\n" + os.environ.get("THIS_PYTHON", "") + "\\n")\n', encoding = 'utf-8')
    (task / '_desc.yaml').write_text('uses:\n'
                                     '  - task: runner,1e48cc0c5f6041a5\n'
                                     '\n'
                                     '  - task: setup,a2f9b61079ce4333\n'
                                     '    name: python\n'
                                     + uses_python +
                                     '\n'
                                     '  - task: cmd,c9ba0a88df394d7f\n'
                                     '    set_env:\n'
                                     "      THIS_PYTHON: '{{sys.executable}}'\n"
                                     "    cmd: '{{global.python.qpath}} {{task_artifact_path}}{{os_sep}}which.py'\n", encoding = 'utf-8')
    r = cm.access({'category': 'repo', 'command': 'plug', 'arg1': str(repo), 'con': False})
    assert r['return'] == 0, r.get('error')
    return task


def test_a_task_that_names_the_python_cmeta_runs_on_runs_on_it(cm, tmp_path):
    task = made_up_task(cm, tmp_path, "    tool_path: '{{sys.executable}}'\n"
                                      '    with:\n'
                                      '      pip: no\n')
    r = cm.access({'category': 'task', 'command': 'run', 'arg1': 'try-this-python,6e413b1c2d3e4f50', 'con': False, 'quiet': True})
    assert r['return'] == 0, r.get('error')

    ran_on, said = (task / 'which.txt').read_text(encoding = 'utf-8').splitlines()[:2]
    same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    assert same(ran_on, sys.executable), 'the command ran on the Python cMeta runs on'
    assert same(said, sys.executable), 'set_env gives that Python\'s path'
