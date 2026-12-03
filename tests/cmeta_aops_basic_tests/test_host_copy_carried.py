"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

cx host push / pull for a container that ANOTHER machine carries. It was refused ("push to that machine, then copy
there"), so a test-on-hosts round could not use such a container. Now the copy is one stream through that machine: the
engine's own "cp -" there reads a tar archive from its input (a push) or writes one to its output (a pull). Nothing is
written on the machine in between, and what lands - the paths, the folder and the file forms, --files, the owner - is
what a container of this machine gets.

The machine in between is played here: its command line is recognised, and the container's files are a folder.
"""

import importlib.util
import os
import pathlib
import re
import shlex
import tarfile
import tempfile
from types import SimpleNamespace

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

CTX = {'control': {}}

CARRIER = {'alias': 'carrier', 'type': 'ssh', 'desc': {'access': {'address': 'carrier', 'user': 'u'}}}
INST = {'alias': 'inst', 'type': 'docker', 'via': 'carrier', 'desc': {'access': {'user': 'u', 'container': 'inst'}}}
BARE = {'alias': 'bare', 'type': 'docker', 'via': 'carrier', 'desc': {'access': {'container': 'cmeta-bare'}}}


LOADED = []


def host_module():
    if not LOADED:
        path = REPO_ROOT / "category" / "host" / "api" / "v1.py"
        spec = importlib.util.spec_from_file_location("category_host_carried_under_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        LOADED.append(module)
    return LOADED[0]


def host_category(run, here=False, carrier=CARRIER):
    """The category with the ways to another machine replaced: a command for the carrier is 'ssh <carrier> [<command>]'."""
    module = host_module()
    category = module.Category.__new__(module.Category)
    category.cm = SimpleNamespace(error=lambda message: {'return': 1, 'error': message},
                                  utils=SimpleNamespace(files=SimpleNamespace(quote_path=lambda p: '<' + p + '>')))
    category._engine_word = lambda ctx, h: 'docker'
    category._get_host = lambda ctx, alias, project=None: {'return': 0, 'host': carrier}
    category._here = lambda h: here
    category._cmd_run = lambda ctx, h, cmd, stdin=False, **kw: {'return': 0, 'cmd': f'ssh {h["alias"]} [{cmd}]'}
    category._run_local = run
    return category


def fake_carrier(root, chatter=b'', links=0):
    """
    The machine that carries the container, whose files are those under root. It takes 'ssh carrier [<command>]', with
    the archive as the command's input (' < <file>') or output (' > <file>'), and does what the engine would:
    mkdir, "cp -" into a folder, "cp ... -" out of a file or folder (a folder under its own name; `links` links added
    to it), chown, printenv HOME. chatter: what a login shell there says before the command's own output.
    """
    calls, modes = [], {}

    def at(path):
        return root.joinpath(*[p for p in path.split('/') if p])

    def run(line, **kwargs):
        m = re.match(r'^ssh carrier \[(.*)\](?: ([<>]) <(.*)>)?$', line, re.S)
        assert m, line
        cmd, way, archive = m.groups()
        calls.append(cmd)
        words = shlex.split(cmd)

        if words[:2] == ['docker', 'exec'] and words[-2:] == ['printenv', 'HOME']:
            return {'returncode': 0, 'stdout': 'a line the profile says\n/root\n'}

        if words[:2] == ['docker', 'exec'] and 'mkdir' in words:
            at(words[-1]).mkdir(parents=True, exist_ok=True)
            return {'returncode': 0}

        if words[:2] == ['docker', 'exec'] and 'chown' in words:
            return {'returncode': 0}

        if words[:3] == ['docker', 'cp', '-']:
            assert way == '<', line
            folder = at(words[3].split(':', 1)[1])
            if not folder.is_dir():
                return {'returncode': 1, 'stderr': 'Error response from daemon: no such directory'}
            with tarfile.open(archive) as tar:
                for member in tar:
                    modes[member.name] = member.mode
                    target = folder.joinpath(*member.name.split('/'))
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif member.isfile():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(tar.extractfile(member).read())
            return {'returncode': 0}

        if words[0] == 'echo' and words[2:5] == ['&&', 'docker', 'cp'] and words[-1] == '-':
            assert way == '>', line
            source = at(words[5].split(':', 1)[1])
            with open(archive, 'wb') as f:
                f.write(chatter + words[1].encode('ascii') + b'\n')
                if not source.exists():
                    return {'returncode': 1, 'stderr': 'Error response from daemon: Could not find the file'}
                with tarfile.open(fileobj=f, mode='w') as tar:
                    tar.add(source, arcname=source.name)
                    for i in range(links):
                        link = tarfile.TarInfo(f'{source.name}/link-{i}')
                        link.type, link.linkname = tarfile.SYMTYPE, 'steps.txt'
                        tar.addfile(link)
            return {'returncode': 0}

        raise AssertionError('a command the carrier was not expected to get: ' + line)

    return run, calls, modes


def scratch(tmp_path, monkeypatch):
    """The temporary folder of the copy is one of the test's own: what is left in it can be seen."""
    temp = tmp_path / 'temp'
    temp.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(temp))
    return temp


def make(base, *names):
    for name in names:
        p = base.joinpath(*name.split('/'))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name, encoding='utf-8')


def files_under(base):
    return sorted(str(p.relative_to(base)).replace(os.sep, '/') for p in base.rglob('*') if p.is_file())


def test_a_folder_is_pushed_as_one_stream_and_given_to_the_user(tmp_path, monkeypatch):
    temp = scratch(tmp_path, monkeypatch)
    container = tmp_path / 'container'
    (container / 'home' / 'u').mkdir(parents=True)
    local = tmp_path / 'tree'
    make(local, 'run.sh', 'data/a.txt', 'data/deep/b.bin')
    if os.name != 'nt':
        os.chmod(local / 'run.sh', 0o750)

    run, calls, modes = fake_carrier(container)
    r = host_category(run)._copy_instance(CTX, INST, str(local), 'cmeta-tests/r1', into=True)
    assert r['return'] == 0, r
    assert r['remote'] == '/home/u/cmeta-tests/r1' and r['via'] == 'carrier' and r['local'] == str(local)

    # the folder's contents are in the folder named, and the three commands went to the carrier
    assert files_under(container / 'home' / 'u' / 'cmeta-tests' / 'r1') == ['data/a.txt', 'data/deep/b.bin', 'run.sh']
    assert calls == ['docker exec inst mkdir -p /home/u/cmeta-tests/r1',
                     'docker cp - inst:/home/u/cmeta-tests/r1',
                     'docker exec -u root inst chown -R u:u /home/u/cmeta-tests/r1']

    # a file's mode is kept; from Windows, where a file has none, every entry may be run (the engine's own rule there)
    assert modes['run.sh'] == (0o755 if os.name == 'nt' else 0o750)
    assert modes['data'] == 0o755 or os.name != 'nt'

    assert os.listdir(temp) == []                                           # the archive is gone


def test_a_file_lands_at_the_path_named(tmp_path, monkeypatch):
    scratch(tmp_path, monkeypatch)
    container = tmp_path / 'container'
    (container / 'home' / 'u').mkdir(parents=True)
    make(tmp_path, 'runner.py')

    run, calls, _ = fake_carrier(container)
    r = host_category(run)._copy_instance(CTX, INST, str(tmp_path / 'runner.py'), 'cmeta-tests/r1/run-it.py', into=True)
    assert r['return'] == 0, r
    assert files_under(container / 'home' / 'u') == ['cmeta-tests/r1/run-it.py']
    assert (container / 'home' / 'u' / 'cmeta-tests' / 'r1' / 'run-it.py').read_text(encoding='utf-8') == 'runner.py'
    assert calls == ['docker exec inst mkdir -p /home/u/cmeta-tests/r1',
                     'docker cp - inst:/home/u/cmeta-tests/r1',
                     'docker exec -u root inst chown -R u:u /home/u/cmeta-tests/r1/run-it.py']


def test_a_folder_is_pulled_with_its_sub_folders_and_the_local_files_stay(tmp_path, monkeypatch):
    temp = scratch(tmp_path, monkeypatch)
    container = tmp_path / 'container'
    make(container, 'home/u/work/steps.txt', 'home/u/work/sub/step-2.log', 'home/u/work/big/data.bin')
    (container / 'home' / 'u' / 'work' / 'empty').mkdir()
    local = tmp_path / 'local'
    make(local, 'keep.me')

    # a login shell there that says something first, and two links in the folder
    run, calls, _ = fake_carrier(container, chatter=b'Welcome to the carrier\n', links=2)
    r = host_category(run)._copy_instance(CTX, INST, 'work', str(local), into=False, files=[])
    assert r['return'] == 0, r
    assert files_under(local) == ['big/data.bin', 'keep.me', 'steps.txt', 'sub/step-2.log']
    assert (local / 'empty').is_dir()
    assert (local / 'sub' / 'step-2.log').read_text(encoding='utf-8') == 'home/u/work/sub/step-2.log'
    assert r['files'] == 3 and r['left_out'] == 2 and r['remote'] == '/home/u/work'

    assert len(calls) == 1 and re.match(r'^echo cmeta-carry-[0-9a-f]{32} && docker cp inst:/home/u/work -$', calls[0])
    assert os.listdir(temp) == []


def test_with_files_only_the_matching_ones_come(tmp_path, monkeypatch):
    scratch(tmp_path, monkeypatch)
    container = tmp_path / 'container'
    make(container, 'home/u/work/steps.txt', 'home/u/work/step-1.log', 'home/u/work/sub/step-2.log',
         'home/u/work/big/data.bin', 'home/u/work/Notes.TXT', 'home/u/work/result.json')
    local = tmp_path / 'local'
    make(local, 'keep.me', 'old/keep.txt', 'old/other.log')

    run, _, _ = fake_carrier(container)
    r = host_category(run)._copy_instance(CTX, INST, 'work', str(local), into=False, files=['step-*.log', 'steps.txt'])
    assert r['return'] == 0, r
    assert files_under(local) == ['keep.me', 'old/keep.txt', 'old/other.log', 'step-1.log', 'steps.txt', 'sub/step-2.log']
    assert not (local / 'big').exists()                                     # no folder for what did not come

    # a file named by itself comes whatever its name
    alone = tmp_path / 'alone'
    alone.mkdir()
    r = host_category(run)._copy_instance(CTX, INST, 'work/result.json', str(alone), into=False, files=['*.log'])
    assert r['return'] == 0, r
    assert files_under(alone) == ['result.json']


def test_a_copy_that_fails_there_says_where_and_leaves_things_as_they_were(tmp_path, monkeypatch):
    temp = scratch(tmp_path, monkeypatch)
    container = tmp_path / 'container'
    (container / 'home' / 'u').mkdir(parents=True)
    local = tmp_path / 'local'
    make(local, 'keep.me')

    run, _, _ = fake_carrier(container)
    r = host_category(run)._copy_instance(CTX, INST, 'no-such-folder', str(local), into=False, files=['*.log'])
    assert r['return'] == 1 and 'failed on carrier' in r['error'] and 'Could not find the file' in r['error']
    assert files_under(local) == ['keep.me'] and os.listdir(local) == ['keep.me']
    assert os.listdir(temp) == []

    # a push: the first command that fails there stops it
    down = host_category(lambda line, **kw: {'returncode': 1, 'stderr': 'Error: No such container: inst'})
    r = down._copy_instance(CTX, INST, str(local), 'cmeta-tests/r1', into=True)
    assert r['return'] == 1 and 'failed on carrier' in r['error'] and 'No such container' in r['error']
    assert os.listdir(temp) == []


def test_what_came_without_an_archive_is_said(tmp_path, monkeypatch):
    temp = scratch(tmp_path, monkeypatch)

    def run(line, **kwargs):
        with open(line.rsplit(' > <', 1)[1].rstrip('>'), 'wb') as f:
            f.write(b'engine: command not found\n')
        return {'returncode': 0}

    r = host_category(run)._copy_instance(CTX, INST, 'work', str(tmp_path), into=False, files=[])
    assert r['return'] == 1 and 'could not be unpacked' in r['error'] and 'engine: command not found' in r['error']
    assert os.listdir(temp) == []


def test_a_dry_run_names_the_commands_and_the_machine_and_copies_nothing(tmp_path, monkeypatch, capsys):
    temp = scratch(tmp_path, monkeypatch)
    container = tmp_path / 'container'
    local = tmp_path / 'tree'
    make(local, 'run.sh')

    run, calls, _ = fake_carrier(container)
    r = host_category(run)._copy_instance(CTX, INST, str(local), 'cmeta-tests/r1', into=True, dry_run=True, con=True)
    assert r['return'] == 0 and r['dry_run'] and r['via'] == 'carrier'
    assert r['cmds'] == ['docker exec inst mkdir -p /home/u/cmeta-tests/r1',
                         'docker cp - inst:/home/u/cmeta-tests/r1',
                         'docker exec -u root inst chown -R u:u /home/u/cmeta-tests/r1']
    assert 'DRY RUN (on carrier): docker cp - inst:/home/u/cmeta-tests/r1' in capsys.readouterr().out
    assert calls == [] and not container.exists() and os.listdir(temp) == []

    r = host_category(run)._copy_instance(CTX, INST, 'work', str(local), into=False, files=['*.log'], dry_run=True)
    assert r['dry_run'] and len(r['cmds']) == 1 and r['cmds'][0].endswith('docker cp inst:/home/u/work -')
    assert calls == [] and files_under(local) == ['run.sh']


def test_without_a_declared_user_the_home_is_asked_through_the_carrier(tmp_path, monkeypatch):
    scratch(tmp_path, monkeypatch)
    make(tmp_path, 'runner.py')

    run, calls, _ = fake_carrier(tmp_path / 'container')
    r = host_category(run)._copy_instance(CTX, BARE, str(tmp_path / 'runner.py'), 'cmeta-tests/r1/runner.py', into=True, dry_run=True)
    assert calls == ['docker exec cmeta-bare printenv HOME']                # asked there; the last line is the answer
    assert r['remote'] == '/root/cmeta-tests/r1/runner.py'
    assert r['cmds'] == ['docker exec cmeta-bare mkdir -p /root/cmeta-tests/r1',
                         'docker cp - cmeta-bare:/root/cmeta-tests/r1']     # nobody declared: nothing is given to anybody


def test_what_cannot_go_this_way_is_refused_in_plain_words(tmp_path, monkeypatch):
    scratch(tmp_path, monkeypatch)
    make(tmp_path, 'runner.py')
    run, calls, _ = fake_carrier(tmp_path / 'container')
    src = str(tmp_path / 'runner.py')

    # a WSL instance of another machine
    wsl = {'alias': 'inst-wsl', 'type': 'wsl', 'via': 'carrier', 'desc': {'access': {'user': 'u', 'distro': 'inst-wsl'}}}
    r = host_category(run)._copy_instance(CTX, wsl, src, 'x/runner.py', into=True)
    assert r['return'] == 1 and 'wsl instance that carrier carries' in r['error'] and 'push to carrier' in r['error']

    # a carrier whose login shell is not a POSIX one
    windows = {'alias': 'carrier', 'type': 'ssh', 'desc': {'access': {'address': 'carrier', 'shell': 'powershell'}}}
    r = host_category(run, carrier=windows)._copy_instance(CTX, INST, src, 'x/runner.py', into=True)
    assert r['return'] == 1 and 'login shell is powershell' in r['error']

    # a path one of the two shells on the way would read
    for name in ("it's.py", 'a$b.py', 'a%b.py', 'a"b.py', 'a`b.py', 'a^b.py'):
        r = host_category(run)._copy_instance(CTX, INST, src, 'x/' + name, into=True)
        assert r['return'] == 1 and 'holds' in r['error'] and '/home/u/x/' + name in r['error'], name
    assert calls == []

    # a space is no such character: the path is quoted for the shell there
    r = host_category(run)._copy_instance(CTX, INST, src, 'my work/runner.py', into=True, dry_run=True)
    assert r['cmds'][:2] == ["docker exec inst mkdir -p '/home/u/my work'", "docker cp - inst:'/home/u/my work'"]


def test_a_container_of_this_machine_goes_as_before(tmp_path, monkeypatch):
    scratch(tmp_path, monkeypatch)
    make(tmp_path, 'runner.py')
    src = str(tmp_path / 'runner.py')

    # the carrier is this machine: the engine's own cp of a local path, no stream
    r = host_category(lambda line, **kw: {'returncode': 0}, here=True)._copy_instance(
        CTX, INST, src, 'x/runner.py', into=True, dry_run=True)
    assert r['return'] == 0 and 'via' not in r
    assert r['cmds'][1] == f'docker cp <{src}> inst:/home/u/x/runner.py'


def test_a_name_that_would_leave_the_folder_stops_the_unpacking(tmp_path):
    unpack = host_module().Category._carry_unpack

    def archive_of(*names):
        path = tmp_path / ('a-%d.tar' % len(list(tmp_path.glob('a-*.tar'))))
        with tarfile.open(path, 'w') as tar:
            folder = tarfile.TarInfo('work')
            folder.type = tarfile.DIRTYPE
            tar.addfile(folder)
            for name in names:
                tar.addfile(tarfile.TarInfo(name))
        return str(path)

    local = tmp_path / 'local'
    local.mkdir()

    try:
        unpack(archive_of('work/ok.txt', 'work/../../evil.txt'), str(local))
        raise AssertionError('a name with .. was taken')
    except ValueError as e:
        assert 'evil.txt' in str(e)
    assert files_under(tmp_path) == ['a-0.tar', 'local/ok.txt']             # what came before it stays; nothing outside

    if os.name == 'nt':
        # NTFS would write "b" as a hidden stream of the file "a"
        try:
            unpack(archive_of('work/a:b'), str(local))
            raise AssertionError('a name with a colon was taken on Windows')
        except ValueError as e:
            assert 'a:b' in str(e)

    # an empty archive, and one with the folder alone: nothing to write
    assert unpack(archive_of(), str(local)) == (0, 0)
