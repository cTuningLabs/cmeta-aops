"""
The pi tool (tool/pi of this repository) without npm and without Pi: the rules of its installation that need neither -
which npm package publishes a version, which Node.js a package asks for, which script its command is, where the Git
Bash of a Git for Windows is, and the launchers it writes (run here with a stand-in for Node.js).

    python -m pytest task/run-pi/tests -q -p no:cacheprovider --basetemp=<a scratch folder>

The installation itself is tried for real by "cx tool setup pi" in a throwaway home on each system.
"""

import importlib.util
import os
import subprocess
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
TOOL = os.path.join(REPO, 'tool', 'pi')

# the table "packages" of the tool's _desc.yaml, as it is there (the test below reads the file where PyYAML is found)
PACKAGES = [{'name': '@earendil-works/pi-coding-agent', 'from': '0.74.0'},
            {'name': '@mariozechner/pi-coding-agent', 'until': '0.73.1'}]


@pytest.fixture(scope = 'session')
def tool():
    """api_v1.py of the tool, loaded with a stand-in for the tool category of cMeta."""
    base = types.ModuleType('tool_c393ba5c6fa14f66.api.ctool')

    class InitCTool:
        def __init__(self, *args, **kwargs):
            pass

    base.InitCTool = InitCTool
    for name in ('tool_c393ba5c6fa14f66', 'tool_c393ba5c6fa14f66.api'):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules['tool_c393ba5c6fa14f66.api.ctool'] = base
    sys.modules['tool_c393ba5c6fa14f66.api'].ctool = base
    spec = importlib.util.spec_from_file_location('pi_tool_under_test', os.path.join(TOOL, 'api_v1.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_package_that_publishes_a_version(tool):
    assert tool.package_of('1.6.0', PACKAGES) == '@earendil-works/pi-coding-agent'
    assert tool.package_of('0.74.0', PACKAGES) == '@earendil-works/pi-coding-agent'
    assert tool.package_of('0.73.1', PACKAGES) == '@mariozechner/pi-coding-agent'       # the project's earlier scope
    assert tool.package_of('0.50.12', PACKAGES) == '@mariozechner/pi-coding-agent'
    with pytest.raises(ValueError, match = 'no version of the form'):
        tool.package_of('latest', PACKAGES)
    with pytest.raises(ValueError, match = 'no npm package is declared'):
        tool.package_of('1.6.0', [{'name': 'old', 'until': '0.9.9'}])                     # said, never the nearest one


def test_the_table_of_the_tool_is_the_one_tested_here():
    yaml = pytest.importorskip('yaml')
    with open(os.path.join(TOOL, '_desc.yaml'), encoding = 'utf-8') as f:
        desc = yaml.safe_load(f)
    assert desc['packages'] == PACKAGES and desc['names'] == ['pi', 'pi.cmd'] and desc['login'] == []
    assert desc['install_uses']['windows'][0]['name'] == 'git,959d8c0fbc004bd0'           # Git for Windows: a dependency, on Windows
    assert set(desc['install_uses']) == {'windows'}
    with open(os.path.join(TOOL, '_desc_models.yaml'), encoding = 'utf-8') as f:
        models = yaml.safe_load(f)
    assert models['flags'] == {'model': ['--model', '{{model}}'], 'effort': ['--thinking', '{{effort}}']}


def test_the_node_a_package_asks_for(tool):
    assert tool.node_needed({'node': '>=22.19.0'}) == (22, 19, 0)
    assert tool.node_needed({'node': '>= v20'}) == (20, 0, 0) and tool.node_needed({'node': '>=20.6'}) == (20, 6, 0)
    assert tool.node_needed({}) is None and tool.node_needed(None) is None and tool.node_needed({'npm': '>=10'}) is None
    for spec in ('^22.19.0', '>=22 <25', '22.x'):                                        # a form it does not read: said
        with pytest.raises(ValueError, match = 'a form this tool does not read'):
            tool.node_needed({'node': spec})
    assert tool.version_tuple('v24.21.0\n') == (24, 21, 0) and tool.version_tuple('') is None


def test_the_command_of_a_package(tool):
    assert tool.package_command({'bin': {'pi': 'dist/bundle/cli.js'}}) == 'dist/bundle/cli.js'
    assert tool.package_command({'bin': 'dist/cli.js'}) == 'dist/cli.js'
    for package_json in ({}, {'bin': {'other': 'x.js'}}, {'bin': {}}, None):
        with pytest.raises(ValueError, match = 'names no command "pi"'):
            tool.package_command(package_json)


def test_git_bash_is_asked_of_git_itself(tool, tmp_path):
    root = tmp_path / 'Git'
    (root / 'bin').mkdir(parents = True)
    (root / 'bin' / 'bash.exe').write_text('')
    answer = lambda text: (lambda *a, **k: types.SimpleNamespace(stdout = text.encode()))
    for flavour in ('mingw64', 'clangarm64'):
        exec_path = str(root / flavour / 'libexec' / 'git-core').replace('\\', '/')
        assert tool.git_bash_dir('git', run = answer(exec_path + '\n')) == str(root / 'bin')
    (root / 'bin' / 'bash.exe').unlink()
    assert tool.git_bash_dir('git', run = answer(exec_path + '\n')) == ''                 # a git without a bash of its own
    assert tool.git_bash_dir('git', run = answer('')) == ''


def test_the_launcher_and_the_task_agree(tool):
    """What the tool leaves for the task run-pi: the record's name, the variables the launcher sets."""
    with open(os.path.join(os.path.dirname(HERE), 'api_v1.py'), encoding = 'utf-8') as f:
        task = f.read()
    assert "LAUNCH_RECORD = '%s'" % tool.LAUNCH_RECORD in task
    assert tool.ENV_DEFAULTS == {'PI_SKIP_VERSION_CHECK': '1', 'PI_TELEMETRY': '0'}


@pytest.mark.skipif(os.name == 'nt', reason = 'the launcher of Linux and macOS')
def test_the_posix_launcher_runs_its_node_with_the_words_as_they_are(tool, tmp_path):
    folder = tmp_path / "a folder with a space and a ' quote"
    folder.mkdir()
    node = folder / 'node'
    node.write_text('#!/bin/sh\nprintf "%s|%s|%s\\n" "$PI_TELEMETRY" "$PI_SKIP_VERSION_CHECK" "$PATH"\nfor a in "$@"; do printf "[%s]\\n" "$a"; done\n')
    node.chmod(0o755)
    launcher = tmp_path / 'pi'
    launcher.write_text(tool.launcher_posix(str(node), str(folder / 'cli.js'), tool.ENV_DEFAULTS))
    launcher.chmod(0o755)

    env = {k: v for k, v in os.environ.items() if not k.startswith('PI_')}
    out = subprocess.run([str(launcher), 'two words', '--flag', '$HOME "x"'], env = env, stdout = subprocess.PIPE).stdout.decode().splitlines()
    first = out[0].split('|')
    assert first[:2] == ['0', '1'] and first[2].split(':')[0] == str(folder)              # the defaults, its Node first on the PATH
    assert out[1:] == ['[%s]' % (folder / 'cli.js'), '[two words]', '[--flag]', '[$HOME "x"]']

    # a variable the caller set stays
    out = subprocess.run([str(launcher)], env = dict(env, PI_TELEMETRY = '1'), stdout = subprocess.PIPE).stdout.decode().splitlines()
    assert out[0].split('|')[:2] == ['1', '1']


@pytest.mark.skipif(os.name != 'nt', reason = 'the launcher of Windows')
def test_the_windows_launcher_runs_its_node_and_keeps_the_callers_path(tool, tmp_path):
    folder = tmp_path / 'a folder with a space'
    folder.mkdir()
    node = folder / 'node.cmd'
    node.write_text('@echo off\r\necho %PI_TELEMETRY%^|%PI_SKIP_VERSION_CHECK%\r\necho %*\r\n')
    launcher = tmp_path / 'pi.cmd'
    launcher.write_text(tool.launcher_cmd(str(node), str(folder / 'cli.js'), tool.ENV_DEFAULTS, ['C:\\Git for test\\bin', str(folder)]))
    text = launcher.read_text()
    assert 'setlocal' in text and 'set "PATH=C:\\Git for test\\bin;%s;%%PATH%%"' % folder in text  # Git Bash first, then its Node

    env = {k: v for k, v in os.environ.items() if not k.startswith('PI_')}
    out = subprocess.run(['cmd', '/c', str(launcher), '--version', 'two'], env = env, stdin = subprocess.DEVNULL, stdout = subprocess.PIPE).stdout.decode().splitlines()
    assert out[0].strip() == '0|1' and out[1].strip() == '"%s" --version two' % (folder / 'cli.js')
    out = subprocess.run(['cmd', '/c', str(launcher)], env = dict(env, PI_TELEMETRY = '1'), stdin = subprocess.DEVNULL, stdout = subprocess.PIPE).stdout.decode().splitlines()
    assert out[0].strip() == '1|1'
