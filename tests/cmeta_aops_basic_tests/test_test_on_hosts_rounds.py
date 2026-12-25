"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of test-on-hosts as a matrix: at a launch a ref of an instance that cannot be made (an image that does
not build - Debian 11 after its end of life) is said and left out while the other refs run; outside a launch the
first failure stops; peek / collect / remove without --hosts take the hosts the launch recorded in round.json, so a
ref is neither made again nor retried.
"""

import json
import os
import pathlib
import types

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


class FakeFiles:
    def safe_read_yaml_or_json(self, path):
        return {'return': 0, 'data': {'mounts': [{'repo': 'ctuninglabs@cmeta-aops', 'path': '/tree',
                                                   'inside': '/home/cmeta/repos/ctuninglabs@cmeta-aops'}]}}


class FakeCM:
    def __init__(self):
        self.calls = []
        self.utils = type('U', (), {'files': FakeFiles()})()

    def access(self, p):
        self.calls.append(p)
        if p.get('command') == 'run' and p.get('category') == 'task':
            version = (p.get('template') or {}).get('os_version', '')
            if version == '11':
                return {'return': 1, 'error': 'docker build failed for cmeta/debian:11-cmeta-latest'}
            return {'return': 0, 'host': f'here-docker-{p["name"]}-{version}'}
        if p.get('command') == 'find' and p.get('category') == 'host':
            return {'return': 0, 'artifacts': [{'path': '/x'}]}
        if p.get('command') == 'run' and p.get('category') == 'host':
            return {'return': 0, 'outputs': {p['arg1']: {'stdout': 'done 2026-10-16T23:59:00Z\n1: exit 0 in 1 s: task run test-python -q\n'}}}
        return {'return': 0}

    def error(self, text):
        return {'return': 1, 'error': text}


@pytest.fixture(scope='module')
def module(ctask_helpers):
    path = REPO_ROOT / 'task' / 'test-on-hosts' / 'api_v1.py'
    line = 'from task_c36be4b9314a45e0.api.ctask import InitCTask, recorded_process_alive'
    src = path.read_text(encoding='utf-8')
    assert line in src
    src = src.replace(line, 'class InitCTask:\n    pass')
    ns = types.ModuleType('test_on_hosts_under_test')
    ns.__file__ = str(path)
    ns.__dict__.update(ctask_helpers('recorded_process_alive'))      # the real check of a recorded process
    exec(compile(src, str(path), 'exec'), ns.__dict__)
    return ns


def task(module):
    t = module.CTask.__new__(module.CTask)
    t.cm = FakeCM()
    t.instances = {}
    t.failed_refs = {}
    return t


REFS = ['docker:debian --on_template.os_version=11', 'docker:debian --on_template.os_version=12', 'lab-linux-host']


def test_a_launch_leaves_out_a_ref_that_cannot_be_made(module):
    t = task(module)
    r = t.resolve_refs(False, REFS, tolerant=True)
    assert r['return'] == 0
    assert r['hosts'] == ['here-docker-debian-12', 'lab-linux-host']
    assert list(r['failed']) == [REFS[0]] and 'debian:11' in r['failed'][REFS[0]]
    assert r['instances']['here-docker-debian-12']['tree_inside'] == '/home/cmeta/repos/ctuninglabs@cmeta-aops'


def test_otherwise_the_first_failure_stops(module):
    r = task(module).resolve_refs(False, REFS, tolerant=False)
    assert r['return'] == 1 and 'debian:11' in r['error']


def test_peek_without_hosts_takes_the_hosts_of_the_launch(module, tmp_path):
    t = task(module)
    t.local_folder = lambda rid: str(tmp_path / f'test-on-hosts-{rid}')
    (tmp_path / 'test-on-hosts-m1').mkdir()
    (tmp_path / 'test-on-hosts-m1' / module.ROUND_FILE).write_text(json.dumps(
        {'hosts': ['here-docker-debian-12'], 'instances': {'here-docker-debian-12': {'engine': 'docker'}},
         'failed_refs': {REFS[0]: 'docker build failed'}}))

    r = t.run({'control': {'con': False}}, action='peek', id='m1')
    assert r['return'] == 0 and r['done'] and list(r['hosts']) == ['here-docker-debian-12']
    # no instance was made or looked for again: only the peek script ran on the recorded host
    assert not [c for c in t.cm.calls if c.get('category') == 'task']


def test_a_peek_or_collect_from_another_directory_says_so_and_leaves_nothing(module, tmp_path, monkeypatch):
    """Without the round's test session in the shell, the round's folder is looked for in the current directory: a peek
    made a test-on-hosts-<id> folder there for its helper script (also inside a repository) and reported this machine's
    part as running, a collect copied nothing without a word (2026-10-17). Now nothing is made and both say where they
    looked."""
    t = task(module)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    t.local_folder = lambda rid: str(elsewhere / f'test-on-hosts-{rid}')

    r = t.peek(False, 'm2', str(elsewhere / 'test-on-hosts-m2'), 'cmeta-tests/test-on-hosts-m2', ['here', 'lab-linux-host'])
    assert r['return'] == 0 and not r['done']
    assert r['hosts']['here']['lines'][0].startswith('unknown: ')
    assert r['hosts']['lab-linux-host']['done']                      # the remote host answered through its script
    assert list(elsewhere.iterdir()) == []                              # no folder made for the helper script

    c = t.collect(False, 'm2', str(elsewhere / 'test-on-hosts-m2'), 'cmeta-tests/test-on-hosts-m2', ['here'], '*.jsonl',
                  str(tmp_path / 'collected'))
    assert c['hosts']['here'].startswith('not found: ')


def test_the_remove_of_this_machines_part_takes_the_read_only_files_of_a_clone(module, tmp_path):
    """A round's cache holds git clones, whose object files are read-only on Windows: shutil.rmtree left them, and the
    round stayed on disk (2026-10-17). The engine's delete (utils.files.safe_delete_directory) removes them."""
    import os
    import stat
    from cmeta import utils

    t = task(module)
    t.cm.utils = type('U', (), {'files': utils.files})()
    local = tmp_path / 'test-on-hosts-m3'
    objects = local / 'here' / 'home' / 'repos' / 'local' / 'cache' / 'clone' / '.git' / 'objects' / 'ab'
    objects.mkdir(parents=True)
    obj = objects / 'cdef'
    obj.write_bytes(b'x')
    os.chmod(obj, stat.S_IREAD)

    r = t.remove(False, 'm3', str(local), 'cmeta-tests/test-on-hosts-m3', ['here'])
    assert r['return'] == 0
    assert not (local / 'here').exists()


def test_the_tarball_leaves_out_links_that_lead_out_of_the_tree(module, tmp_path):
    """A developer's link to another clone (__symlinks/cmeta -> an absolute path) went into the tarball, and the
    tarfile of Python 3.14 refused to unpack it: the round failed on the host (2026-10-29). A link inside the tree
    stays."""
    import tarfile

    tree = tmp_path / 'tree'
    (tree / 'task').mkdir(parents=True)
    (tree / 'task' / 'a.txt').write_text('a')
    (tree / '__symlinks').mkdir()
    try:
        os.symlink(str(tmp_path), tree / '__symlinks' / 'absolute', target_is_directory=True)
        os.symlink('../task', tree / '__symlinks' / 'inside', target_is_directory=True)
        os.symlink('../../elsewhere', tree / '__symlinks' / 'outside', target_is_directory=True)
    except (OSError, NotImplementedError) as e:
        pytest.skip(f'no symbolic links here: {e}')

    out = tmp_path / 'tree.tar.gz'
    module.tar_tree(str(tree), str(out))
    with tarfile.open(out) as tar:
        names = tar.getnames()
        assert 'tree/task/a.txt' in names and 'tree/__symlinks/inside' in names
        assert 'tree/__symlinks/absolute' not in names and 'tree/__symlinks/outside' not in names
        # what the runner does, with the filter Python 3.14 applies by default where there is one
        if hasattr(tarfile, 'data_filter'):
            tar.extractall(tmp_path / 'unpacked', filter='data')


DESCS = {'win-host': {'type': 'ssh', 'os': 'windows', 'access': {'shell': 'powershell'}},
         'lab-linux-host': {'type': 'ssh', 'os': 'linux', 'access': {'shell': 'bash -l'}}}


class FleetCM(FakeCM):
    """A Windows host (ssh, PowerShell) next to a Linux one: the descs by host, the scripts each host ran (read when
    they run - the task deletes its helper scripts) and the files pushed to each."""

    def __init__(self):
        super().__init__()
        read = lambda _, path: {'return': 0, 'data': DESCS.get(os.path.basename(os.path.dirname(path)), {})}
        self.utils = type('U', (), {'files': type('F', (), {'safe_read_yaml_or_json': read})()})()
        self.ran = {}
        self.pushed = {}

    def access(self, p):
        if p.get('category') == 'host' and p.get('command') == 'find':
            return {'return': 0, 'artifacts': [{'path': f'/hosts/{p["arg1"]}'}]}
        if p.get('category') == 'host' and p.get('command') == 'run':
            self.ran.setdefault(p['arg1'], []).append(pathlib.Path(p['script']).read_text() if p.get('script') else p.get('arg2'))
        if p.get('category') == 'host' and p.get('command') == 'push':
            self.pushed.setdefault(p['arg1'], []).append(p['to'])
        return super().access(p)


def test_a_windows_host_gets_powershell_scripts_and_its_commands_in_a_file(module, tmp_path):
    """The launcher, the peek and the removal were bash scripts for every remote host: a Windows host (its shell
    PowerShell) failed to start a round (2026-10-29). It gets PowerShell scripts, and its commands in commands.json
    next to the runner, so that no quoting of cmd.exe touches them."""
    t = task(module)
    t.cm = FleetCM()
    tree = tmp_path / 'tree'
    tree.mkdir()
    (tree / '_cmr.yaml').write_text('alias: x\n')
    local = tmp_path / 'test-on-hosts-w1'
    remote = 'cmeta-tests/test-on-hosts-w1'
    hosts = ['win-host', 'lab-linux-host']

    r = t.launch(False, 'w1', str(local), remote, hosts, 'task run upgrade-os --check -q; !echo "a b"', str(tree))
    assert r['return'] == 0
    assert json.loads((local / 'commands.json').read_text()) == ['task run upgrade-os --check -q', '!echo "a b"']
    assert f'{remote}/commands.json' in t.cm.pushed['win-host']
    assert not [to for to in t.cm.pushed['lab-linux-host'] if to.endswith('commands.json')]
    win, linux = t.cm.ran['win-host'][0], t.cm.ran['lab-linux-host'][0]
    assert "Join-Path $HOME 'cmeta-tests\\test-on-hosts-w1'" in win and 'Win32_Process' in win and '@commands.json' in win
    assert linux.startswith('#!/bin/bash') and 'nohup' in linux and '@commands.json' not in linux

    p = t.peek(False, 'w1', str(local), remote, hosts)
    assert p['return'] == 0 and p['done']
    assert 'Test-Path "$ROOT\\DONE"' in t.cm.ran['win-host'][1] and t.cm.ran['lab-linux-host'][1].startswith('#!/bin/bash')

    d = t.remove(False, 'w1', str(local), remote, hosts)
    assert d['removed'] == {'win-host': True, 'lab-linux-host': True}
    assert 'Remove-Item -LiteralPath $ROOT -Recurse -Force' in t.cm.ran['win-host'][2]
    # (a tree made read-only - a build system's outputs - is given back to its owner when "rm -rf" leaves something)
    assert t.cm.ran['lab-linux-host'][2] == f'rm -rf ~/{remote} 2>/dev/null || {{ chmod -R u+rwX ~/{remote}; rm -rf ~/{remote}; }}'

    # an instance (a container or a WSL distribution of a Windows machine) is no Windows host
    t.instances = {'win-host': {'engine': 'docker'}}
    assert not t.is_windows('win-host')


def test_the_posix_launcher_takes_the_python_of_cx_without_a_system_python3(module, tmp_path):
    """A bare container has no system Python (cx runs on uv's): "nohup python3 runner.py" started nothing there
    (2026-10-30). The launcher takes python3, else the Python cx --version names, and says so when there is none."""
    t = task(module)
    t.cm = FleetCM()
    tree = tmp_path / 'tree'
    tree.mkdir()
    (tree / '_cmr.yaml').write_text('alias: x\n')
    r = t.launch(False, 'py1', str(tmp_path / 'test-on-hosts-py1'), 'cmeta-tests/test-on-hosts-py1', ['lab-linux-host'],
                 'task run test-python -q', str(tree))
    assert r['return'] == 0
    linux = t.cm.ran['lab-linux-host'][0]
    assert 'PY=$(command -v python3)' in linux and 'python path:' in linux and 'start failed: no python3' in linux
    # cx's own Python first (the round's venv is made from it), the system python3 only when cx names none
    assert linux.index('python path:') < linux.index('PY=$(command -v python3)')
    assert '"$PY" "$ROOT/runner.py"' in linux and 'nohup python3' not in linux


class PeekCM(FleetCM):
    """Each host answers the peek script with its own state."""

    def __init__(self, answers):
        super().__init__()
        self.answers = answers

    def access(self, p):
        if p.get('category') == 'host' and p.get('command') == 'run':
            self.ran.setdefault(p['arg1'], []).append(pathlib.Path(p['script']).read_text() if p.get('script') else p.get('arg2'))
            return {'return': 0, 'outputs': {p['arg1']: {'stdout': self.answers[p['arg1']]}}}
        return super().access(p)


def test_peek_says_a_runner_that_never_started_or_died_and_the_round_finishes(module, tmp_path):
    """A round without DONE was "running" for ever, also where its runner had never started (a container without
    python3, its files elsewhere) - a wait for the round never ended (2026-10-30). The peek script looks for the runner's
    process; the launch's own failure is said; a round where nothing runs any more is finished."""
    answers = {'bare': 'not started\nrun.out: nohup: failed to run command python3\n',
               'dead': 'stopped: the runner ended before its last command\n1: exit 0 in 1 s: task run test-python -q\n',
               'lab-linux-host': 'done 2026-10-30T11:00:00Z\n1: exit 0 in 1 s: task run test-python -q\n'}
    t = task(module)
    t.cm = PeekCM(answers)
    t.launch_started = {'bare': 'start failed: command failed on bare (exit code 1)', 'dead': 'started on x: pid 5',
                        'lab-linux-host': 'started on t: pid 7'}
    local, remote = str(tmp_path / 'test-on-hosts-p1'), 'cmeta-tests/test-on-hosts-p1'
    hosts = ['bare', 'dead', 'lab-linux-host']

    r = t.peek(False, 'p1', local, remote, hosts)
    assert r['return'] == 0 and not r['done'] and r['finished']
    assert r['hosts']['bare']['state'] == 'not started'
    assert r['hosts']['bare']['lines'][0] == 'not started: start failed: command failed on bare (exit code 1)'
    assert r['hosts']['dead']['state'] == 'stopped' and r['hosts']['lab-linux-host']['done']
    script = t.cm.ran['bare'][0]
    assert 'pgrep -f -- "$ROOT/runner.py"' in script and '/proc/[0-9]*/cmdline' in script

    # a runner still at work keeps the round open
    answers['dead'] = 'running\n'
    assert not t.peek(False, 'p1', local, remote, hosts)['finished']

    # collect copies nothing from a host where the round never started, and says so
    c = t.collect(False, 'p1', local, remote, ['bare'], '', str(tmp_path / 'collected'))
    assert c['hosts']['bare'].startswith('nothing to collect: the round did not start there')
    assert not [p for p in t.cm.calls if p.get('command') == 'pull']


def test_this_machines_runner_that_died_is_not_running(module, tmp_path):
    """Here the runner is found by the pid the launch recorded; a round launched before that record keeps "running"."""
    part = tmp_path / 'here-root'
    (part / 'work').mkdir(parents=True)
    t = task(module)
    t.here_root = str(part)
    t.launch_started = {'here': 'started here: pid 999999'}               # no such process
    assert t.peek(False, 'h1', str(tmp_path / 'l'), 'cmeta-tests/test-on-hosts-h1', ['here'])['hosts']['here']['state'] == 'not started'
    (part / 'work' / 'steps.txt').write_text('plug: exit 0 in 1 s: repo plug\n')
    assert t.peek(False, 'h1', str(tmp_path / 'l'), 'cmeta-tests/test-on-hosts-h1', ['here'])['hosts']['here']['state'] == 'stopped'
    t.launch_started = {}
    assert t.peek(False, 'h1', str(tmp_path / 'l'), 'cmeta-tests/test-on-hosts-h1', ['here'])['hosts']['here']['state'] == 'running'


def test_this_machines_part_lives_in_here_dir_and_round_json_names_it(module, tmp_path):
    """This machine's part of a round runs in <here_dir>/test-on-hosts-<id> (the key here_dir of task-test-on-hosts, else
    ~/cmeta-tests, like a remote host): inside a test session's sandbox it was too deep for MSVC (2026-10-17). The
    launch records it in round.json, so peek, collect and remove find it from any directory."""
    import os

    class ConfigCM(FakeCM):
        def __init__(self, here):
            super().__init__()
            self.here = here

        def access(self, p):
            if p.get('category') == module.CONFIG_CATEGORY:
                return {'return': 0, 'config_cmeta': {'here_dir': self.here} if self.here else {}}
            return super().access(p)

    assert module.here_dir(ConfigCM(str(tmp_path / 'short'))) == str(tmp_path / 'short')
    assert module.here_dir(ConfigCM(None)) == os.path.join(os.path.expanduser('~'), 'cmeta-tests')

    # a round whose part here is elsewhere: peek reads it where round.json says
    part = tmp_path / 'short' / 'test-on-hosts-m4'
    (part / 'work').mkdir(parents=True)
    (part / 'DONE').write_text('done 2026-10-17T15:00:00Z\n')
    (part / 'work' / 'steps.txt').write_text('1: exit 0 in 1 s: task run test-python -q\n')
    local = tmp_path / 'sandbox' / 'test-on-hosts-m4'
    local.mkdir(parents=True)
    (local / module.ROUND_FILE).write_text(json.dumps({'hosts': ['here'], 'here_root': str(part)}))

    t = task(module)
    t.local_folder = lambda rid: str(local)
    r = t.run({'control': {'con': False}}, action='peek', id='m4')
    assert r['return'] == 0 and r['done'] and r['hosts']['here']['lines'][1].startswith('1: exit 0')


def test_without_a_test_session_the_round_folder_is_a_tmp_artifact_never_the_current_directory(module, tmp_path, monkeypatch):
    """Rounds launched from a drive's root without a test session left round.json, the launchers and a 40 MB tarball
    there (D:\\test-on-hosts-*, 2026-10-30): the user's rule is files only in tmp:: or log:: artifacts. Now the folder
    is in tmp::task-test-on-hosts of the local repository, made on first use; a round launched before keeps its
    folder in the current directory."""
    cwd = tmp_path / 'drive-root'
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.delenv(module.SESSION_ENV, raising=False)
    made = tmp_path / 'local' / 'tmp' / module.TMP_ARTIFACT

    class TmpCM(FakeCM):
        def access(self, p):
            self.calls.append(p)
            if p.get('category') == module.TMP_CATEGORY and p.get('command') == 'find':
                return {'return': 0, 'artifacts': [{'path': str(made)}] if made.is_dir() else []}
            if p.get('category') == module.TMP_CATEGORY and p.get('command') == 'create':
                made.mkdir(parents=True)
                return {'return': 0, 'path': str(made)}
            return {'return': 1, 'error': 'unexpected'}

    t = task(module)
    t.cm = TmpCM()
    assert t.local_folder('r1') == os.path.join(str(made), 'test-on-hosts-r1')
    assert [c['command'] for c in t.cm.calls] == ['find', 'create'] and t.cm.calls[1]['arg1'] == 'local:' + module.TMP_ARTIFACT
    assert t.local_folder('r2') == os.path.join(str(made), 'test-on-hosts-r2') and t.cm.calls[-1]['command'] == 'find'
    assert list(cwd.iterdir()) == []

    # a round launched here before keeps its folder
    (cwd / 'test-on-hosts-old').mkdir()
    (cwd / 'test-on-hosts-old' / module.ROUND_FILE).write_text('{}')
    assert t.local_folder('old') == os.path.join(str(cwd), 'test-on-hosts-old')

    # no tmp artifact: no folder, and the run says why
    t.cm = FakeCM()
    t.cm.access = lambda p: {'return': 1, 'error': 'no local repository'}
    assert t.local_folder('r3') is None
    r = t.run({'control': {'con': False}}, action='peek', id='r3')
    assert r['return'] == 1 and 'tmp::task-test-on-hosts' in r['error']


def test_a_round_is_an_entry_of_the_test_place_with_its_record(module, tmp_path, monkeypatch):
    """A round lives where every test of a machine lives (2026-12-12, the test place of the task test-session):
    <place>/<YYYYMMDD>/<HHMM>.test-on-hosts-<id>/ with its record cmeta-test.json - pushed to each host, written here -
    and round.json says the remote entry, so peek, collect and remove find it; a round of before keeps its folder."""
    import datetime
    assert module.round_entry('r1', datetime.datetime(2026, 12, 12, 16, 5)) == '20261212/1605.test-on-hosts-r1'

    class PlaceCM(FakeCM):
        def access(self, p):
            if p.get('category') == module.CONFIG_CATEGORY:
                if p.get('arg1') == 'task':
                    return {'return': 0, 'config_cmeta': {'test_session': {'place': str(tmp_path / 'place')}}}
                return {'return': 0, 'config_cmeta': {}}
            return super().access(p)
    assert module.here_dir(PlaceCM()) == str(tmp_path / 'place'), 'the test place when here_dir is not said'

    monkeypatch.setenv('CMETA_AI_RUN', 'project=work%3A%3Ax%2C0123456789abcdef;conversation=c1;run=r1')
    t = task(module)
    t.cm = FleetCM()
    t.entry = '20261212/1605.test-on-hosts-e1'
    tree = tmp_path / 'tree'
    tree.mkdir()
    (tree / '_cmr.yaml').write_text('alias: x\n')
    local = tmp_path / 'test-on-hosts-e1'
    remote = 'cmeta-tests/' + t.entry
    r = t.launch(False, 'e1', str(local), remote, ['lab-linux-host'], 'task run test-python -q', str(tree))
    assert r['return'] == 0
    assert f'{remote}/cmeta-test.json' in t.cm.pushed['lab-linux-host']
    rec = json.loads((local / 'cmeta-test.json').read_text(encoding='utf-8'))
    assert rec['format'] == 'cmeta-test/1' and rec['id'] == t.entry and rec['type'] == 'test-on-hosts'
    assert rec['status'] == 'running' and rec['round']['commands'] == ['task run test-python -q']
    assert rec['round']['venv'] is True          # each host's steps in a venv of the round (--venv=no: false)
    assert rec['for']['ai_run'] == {'project': 'work::x,0123456789abcdef', 'conversation': 'c1', 'run': 'r1'}
    assert json.loads((local / module.ROUND_FILE).read_text())['remote'] == remote
    assert f'ROOT="$HOME/{remote}"' in t.cm.ran['lab-linux-host'][0]

    # peek of this round and of a round of before (no "remote" in its round.json): each where its launch put it
    t2 = task(module)
    t2.local_folder = lambda rid: str(local)
    t2.cm = FleetCM()
    t2.run({'control': {'con': False}}, action='peek', id='e1')
    assert any(f'ROOT="$HOME/{remote}"' in x for x in t2.cm.ran['lab-linux-host'])
    old = tmp_path / 'test-on-hosts-o1'
    old.mkdir()
    (old / module.ROUND_FILE).write_text(json.dumps({'hosts': ['lab-linux-host']}))
    t3 = task(module)
    t3.local_folder = lambda rid: str(old)
    t3.cm = FleetCM()
    t3.run({'control': {'con': False}}, action='peek', id='o1')
    assert any('ROOT="$HOME/cmeta-tests/test-on-hosts-o1"' in x for x in t3.cm.ran['lab-linux-host'])
