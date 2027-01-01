"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

cx host archive (2026-11-11): a whole host as one dated tar.zst on this machine's backup drives. Offline: the stream
comes from a fake host process (a login banner, the start marker, a real zstd-compressed tar, tar's checkpoints and
exit codes on stderr), never from ssh.
- the block: its defaults, a bare ~ of YAML (null) read as the home, the command line's words over it;
- the bash that turns the paths into arrays relative to / (~ is $HOME);
- the stream: the banner before the marker dropped, the bytes written and hashed, tar's exit 1 accepted (files
  changed while read), 2 refused; the archive read back to its end (entries counted), a truncated one refused;
- the copy read back by its sha256; the prune keeps the newest archives of that host only;
- sizes, durations and the "every" words for a person;
- (2026-11-12) GNU tar and zstd set up by cMeta on the host (cx task run setup gnu-tar / zstd there), their
  paths in the script; a host whose cMeta lacks a tool: its PATH with a warning; neither: refused;
- (2026-11-12) the Python archiver of a Windows machine: a full archive, an increment of what changed with
  what was deleted listed first, and the chain restored in order gives the tree back;
- (2026-11-12) cx host restore --archive: the parts of a chain (the newest, one named, --until), in place only
  with --yes, the script sent to the host (tools of cMeta, --listed-incremental for a chain, the folder, the
  names asked for); the untar task's chains (their parts in order, who made them, the Python archiver's
  deletions applied).
- (2026-12-15) a path exists when tar, which reads through sudo, will find it: one inside another account's home of
  mode 700 is archived (real bash, a folder the user cannot enter and a stand-in sudo, on Linux and macOS).
Nothing of the user's cMeta is touched: the engine runs on a home under tmp_path.
"""
import datetime
import hashlib
import json
import importlib.util
import io
import logging
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tarfile
import threading

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
HAS_ZSTD = sys.version_info >= (3, 14)


@pytest.fixture()
def host(tmp_path, monkeypatch):
    from cmeta import CMeta
    for var in ('CMETA_HOME', 'CMETA_HOME2', 'VIRTUAL_ENV', 'CONDA_PREFIX'):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv('CMETA_HOME', str(tmp_path / 'home'))
    c = CMeta(home=str(tmp_path / 'home'))
    spec = importlib.util.spec_from_file_location('category_host_archive_under_test', str(REPO_ROOT / 'category' / 'host' / 'api' / 'v1.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    h = module.Category.__new__(module.Category)
    h.cm = c
    h.cmeta = yaml.safe_load((REPO_ROOT / 'category' / 'host' / '_cmeta.yaml').read_text(encoding='utf-8-sig'))
    h.logger = logging.getLogger('host-archive-under-test')
    h._key_cache, h._host_cache, h._adb_batch, h._adb_locks = {}, {}, None, {}
    h._adb_lock = threading.Lock()
    h.module = module
    return h


HOST = {'alias': 'vm-a', 'uid': 'a8b2c3d4e5f60718', 'type': 'ssh', 'desc': {}, 'state': {}}
TOOLS = {'TAR': '/opt/cmeta/gtar', 'ZSTD': '/opt/cmeta/zstd'}     # where cMeta set the tools up on the host


def test_words_for_a_person(host):
    m = host.module
    # 1000-based (2026-11-12, the user: "GB with 1000-based numbers everywhere"); rclone's binary figures converted
    assert m._size_text(812) == '812 B' and m._size_text(3 * 1024 ** 3) == '3.2 GB' and m._size_text(4e12) == '4.0 TB'
    assert m._si('Transferred: 1.0 MiB / 8.5 MiB, 12%, 1.0 MiB/s') == 'Transferred: 1.0 MB / 8.9 MB, 12%, 1.0 MB/s'
    assert m._dur_text(52) == '52s' and m._dur_text(190) == '3m10s' and m._dur_text(3900) == '1h05m00s'
    # the user's form (2026-11-12): hours, minutes and seconds; one decimal under 10 s
    assert m._dur_text(632.3) == '10m32s' and m._dur_text(9260) == '2h34m20s' and m._dur_text(7.44) == '7.4s'
    assert m._every_seconds('7d') == 7 * 86400 and m._every_seconds('12h') == 12 * 3600 and m._every_seconds('?') == 7 * 86400


def test_the_block_its_defaults_and_the_command_line(host):
    b = host._archive_block({'desc': {}})
    assert b['paths'] == ['~', '/etc', '/var/www', '/root', '/var/spool/cron'] and b['exclude'] == ['~/.cache']
    assert b['to'] == [] and b['keep'] == 1 and b['incremental'] is False and b['every'] == '7d'
    # "paths: [~, /etc]" in YAML gives None for the ~: read as the home it was meant to be
    desc = yaml.safe_load('archive:\n  paths: [~, /etc]\n  to: [BACKUP1, BACKUP2]\n  keep: 2\n')
    b = host._archive_block({'desc': desc})
    assert b['paths'] == ['~', '/etc'] and b['to'] == ['BACKUP1', 'BACKUP2'] and b['keep'] == 2
    b = host._archive_block({'desc': desc}, to='BACKUP3', paths='/srv/data,/etc', exclude='', keep='0')
    assert b['to'] == ['BACKUP3'] and b['paths'] == ['/srv/data', '/etc'] and b['exclude'] == ['~/.cache'] and b['keep'] == 1


def test_the_paths_become_arrays_relative_to_the_root(host):
    s = host._archive_paths_script({'paths': ['~', '/etc', '/var/www', "/srv/it's here"], 'exclude': ['~/.cache']})
    assert 'P=("${HOME#/}" etc var/www ' in s and "srv/it" in s
    assert 'X=("${HOME#/}"/.cache)' in s
    assert 'MISSING+=("/$p")' in s


def test_a_path_exists_as_tar_reads_it_through_sudo(host, tmp_path):
    # tar reads through sudo: a path inside another account's home of mode 700 is not seen by the login user, yet it
    # is there for tar. EXISTS asks the user first, then sudo; no sudo there or a password asked: the user's test alone
    s = host._archive_paths_script({'paths': ['~', '/home/other/site'], 'exclude': ['/home/other/site/cache']})
    assert 'EXISTS() { [ -e "$1" ] || sudo -n test -e "$1" 2>/dev/null; }\n' in s
    assert 'if EXISTS "/$p"; then E+=("$p"); else MISSING+=("/$p"); fi' in s and '[ -e "/$p" ]' not in s
    seen = []

    def popen(h, script):
        seen.append(script)
        return {'return': 0, 'process': FakeProcess(b'SIZE 4096 /home/other/site\n', b'')}
    host._ssh_popen = popen
    block = {'paths': ['/home/other/site'], 'exclude': ['/home/other/site/cache'], 'level': 3}
    assert host._archive_estimate(HOST, block)['bytes'] == 4096
    host._archive_stream(HOST, block, str(tmp_path / 'z.part'), 1000, False, TOOLS)
    estimate, stream = seen
    # the estimate takes off an excluded path inside an archived one when tar would find it
    assert '[[ "$p" == "$e"/* ]] && EXISTS "/$p"; then' in estimate and '[ -e "/$p" ]' not in estimate
    for script in (estimate, stream):
        assert script.index('EXISTS() {') < script.index('if EXISTS "/$p"')
    assert stream.index('if EXISTS "/$p"') < stream.index('sudo -n "$TAR" --create')


@pytest.mark.skipif(os.name == 'nt' or not shutil.which('bash') or (hasattr(os, 'geteuid') and os.geteuid() == 0),
                    reason='the script runs in bash on Linux and macOS hosts; root enters every folder')
def test_a_folder_of_mode_700_is_found_through_sudo(host, tmp_path):
    """A part inside another account's home of mode 700 (2026-12-15): the login user cannot enter it, tar reads it
    through sudo. Real bash, a folder this user cannot enter, and a stand-in sudo that reads as root does (it opens
    the folder for its command and closes it again)."""
    other = tmp_path / 'other'                  # another account's home
    site = other / 'site'
    (site / 'cache').mkdir(parents=True)
    (site / 'page.txt').write_bytes(b's' * 100000)
    (site / 'cache' / 'tmp.bin').write_bytes(b'c' * 50000)
    mine = tmp_path / 'mine'
    mine.mkdir()
    (mine / 'notes.txt').write_bytes(b'n' * 10)
    nowhere = tmp_path / 'nowhere'
    block = {'paths': [str(mine), str(site), str(nowhere)], 'exclude': [str(site / 'cache')], 'level': 3}
    locked = shlex.quote(str(other))
    root_reads = f'sudo() {{ [ "$1" = -n ] && shift; chmod 700 {locked}; "$@"; local rc=$?; chmod 000 {locked}; return $rc; }}\n'
    asks_a_password = 'sudo() { echo "sudo: a password is required" >&2; return 1; }\n'
    no_sudo = 'unset -f sudo; PATH=/nowhere-at-all\n'
    show = ('cd / || exit 9\n' + host._archive_paths_script(block)
            + 'for p in "${E[@]}"; do printf "E /%s\\n" "$p"; done; for p in "${MISSING[@]}"; do printf "M %s\\n" "$p"; done\n')

    def bash(prefix, script):
        return subprocess.run(['bash', '-s'], input=(prefix + script).encode('utf-8'), capture_output=True,
                              timeout=120).stdout.decode('utf-8', 'replace').splitlines()

    def popen(h, script):
        p = subprocess.Popen(['bash', '-s'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdin.write((root_reads + script).encode('utf-8'))
        p.stdin.close()
        return {'return': 0, 'process': p}
    os.chmod(other, 0)
    try:
        if os.path.exists(site):
            pytest.skip('this user enters a folder of mode 000 (a capability): nothing is hidden from it')
        out = bash(root_reads, show)
        assert sorted(out) == sorted([f'E {mine}', f'E {site}', f'M {nowhere}']), out
        # sudo that asks a password, or no sudo at all: what the user sees, as before
        for prefix in (asks_a_password, no_sudo):
            out = bash(prefix, show)
            assert sorted(out) == sorted([f'E {mine}', f'M {site}', f'M {nowhere}']), (prefix, out)

        # the estimate measures the folder through sudo and takes off its excluded cache
        host._ssh_popen = popen
        est = host._archive_estimate(HOST, block)
        assert est['return'] == 0 and est['missing'] == [str(nowhere)], est
        assert 100000 <= est['bytes'] < 150000, est

        # the archive holds it (where GNU tar and zstd are on this machine)
        tar = next((t for t in (shutil.which('gtar'), shutil.which('tar')) if t and
                    b'GNU tar' in subprocess.run([t, '--version'], capture_output=True).stdout), None)
        zstd = shutil.which('zstd')
        if tar and zstd:
            part = tmp_path / 'drive' / 'vm-a-20261215-1200.tar.zst.part'
            part.parent.mkdir()
            r = host._archive_stream(HOST, block, str(part), est['bytes'], False, {'TAR': tar, 'ZSTD': zstd})
            assert r['return'] == 0 and r['tar_exit'] == 0, r
            names = subprocess.run(f'{shlex.quote(zstd)} -dc {shlex.quote(str(part))} | {shlex.quote(tar)} -tf -', shell=True,
                                   capture_output=True, timeout=120).stdout.decode('utf-8', 'replace').splitlines()
            assert str(site / 'page.txt').lstrip('/') in names and str(mine / 'notes.txt').lstrip('/') in names, names
            assert not [n for n in names if 'tmp.bin' in n], names
    finally:
        os.chmod(other, 0o700)


class FakeProcess:
    """What ssh gives: stdout (a banner, the marker, the archive), stderr (tar's checkpoints and the exit codes)."""

    def __init__(self, stdout, stderr, rc=0):
        self.stdout = io.BufferedReader(io.BytesIO(stdout))
        self.stderr = io.BufferedReader(io.BytesIO(stderr))
        self.returncode = rc

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        pass


def tar_zst(tmp_path, files):
    """A real tar.zst of a few files -> its bytes."""
    src = tmp_path / 'src'
    src.mkdir(exist_ok=True)
    for name, text in files.items():
        (src / name).write_bytes(text.encode('utf-8'))          # bytes: write_text would turn \n into \r\n on Windows
    out = tmp_path / 'made.tar.zst'
    with tarfile.open(out, 'w:zst') as tf:
        for name in files:
            tf.add(src / name, arcname='home/user/' + name)
    return out.read_bytes()


@pytest.mark.skipif(not HAS_ZSTD, reason='tarfile reads zstd from Python 3.14')
def test_the_stream_drops_a_banner_and_writes_the_archive(host, tmp_path):
    data = tar_zst(tmp_path, {'a.txt': 'alpha\n' * 1000, 'b.txt': 'beta\n'})
    out = b'Welcome to the host! (a login script)\n' + host.module.ARCHIVE_MARK + data
    err = b'tar: CMETA-CHECKPOINT 1000\ntar: home/user/x: file changed as we read it\nCMETA-TAR-EXIT 1 0\n'
    host._ssh_popen = lambda h, script: {'return': 0, 'process': FakeProcess(out, err)}
    part = tmp_path / 'vm-a-20261111-1939.tar.zst.part'
    r = host._archive_stream(HOST, host._archive_block({'desc': {}}), str(part), 10 << 20, False, TOOLS)
    assert r['return'] == 0, r
    assert part.read_bytes() == data and r['written'] == len(data) and r['sha256'] == hashlib.sha256(data).hexdigest()
    assert r['read'] == 1000 * host.module.ARCHIVE_RECORD and r['tar_exit'] == 1 and r['warnings'] == 1
    c = host._archive_check(str(part), False, 'vm-a')
    assert c['ok'] and c['entries'] == 2 and c['bytes'] == len('alpha\n' * 1000) + len('beta\n') and c['checked']

    # a truncated archive does not read back
    (tmp_path / 'cut.tar.zst').write_bytes(data[:len(data) // 2])
    assert not host._archive_check(str(tmp_path / 'cut.tar.zst'), False, 'vm-a')['ok']


def test_a_fatal_tar_or_no_archive_is_refused(host, tmp_path):
    data = b'\x28\xb5\x2f\xfd' + b'x' * 100
    for err in (b'tar: Cowardly refusing to create an empty archive\nCMETA-TAR-EXIT 2 0\n', b'CMETA-TAR-EXIT 0 1\n'):
        host._ssh_popen = lambda h, script, err=err: {'return': 0, 'process': FakeProcess(host.module.ARCHIVE_MARK + data, err)}
        r = host._archive_stream(HOST, host._archive_block({'desc': {}}), str(tmp_path / 'x.part'), 1000, False, TOOLS)
        assert r['return'] > 0 and 'tar ended with' in r['error'], r
    host._ssh_popen = lambda h, script: {'return': 0, 'process': FakeProcess(b'Permission denied (publickey).\n', b'', rc=255)}
    r = host._archive_stream(HOST, host._archive_block({'desc': {}}), str(tmp_path / 'y.part'), 1000, False, TOOLS)
    assert r['return'] > 0 and 'no archive came' in r['error'], r


def test_the_copy_reads_back_by_its_sha256(host, tmp_path):
    src = tmp_path / 'one' / 'vm-a-20261111-1939.tar.zst'
    src.parent.mkdir()
    src.write_bytes(b'archive bytes' * 1000)
    (tmp_path / 'one' / (src.name + '.json')).write_text('{"sha256": "x"}', encoding='utf-8')
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    r = host._archive_copy(str(src), str(tmp_path / 'two'), sha, False)
    assert r['return'] == 0 and pathlib.Path(r['path']).read_bytes() == src.read_bytes()
    assert (tmp_path / 'two' / (src.name + '.json')).is_file() and not (tmp_path / 'two' / (src.name + '.part')).exists()
    r = host._archive_copy(str(src), str(tmp_path / 'three'), 'not-the-hash', False)
    assert r['return'] == 1 and not (tmp_path / 'three' / src.name).exists()


def test_the_prune_keeps_the_newest_of_that_host_only(host, tmp_path):
    names = ['vm-a-20261101-0100.tar.zst', 'vm-a-20261108-0100.tar.zst', 'vm-a-20261111-1939.tar.zst',
             'vm-ab-20261101-0100.tar.zst', 'vm-a-notes.tar.zst']
    for n in names:
        (tmp_path / n).write_bytes(b'x')
        (tmp_path / (n + '.json')).write_text('{}', encoding='utf-8')
    gone = host._archive_prune(str(tmp_path), 'vm-a', 1, keep_name='vm-a-20261111-1939.tar.zst')
    assert sorted(os.path.basename(p) for p in gone) == ['vm-a-20261101-0100.tar.zst', 'vm-a-20261108-0100.tar.zst']
    left = sorted(p.name for p in tmp_path.iterdir())
    assert 'vm-a-20261111-1939.tar.zst' in left and 'vm-ab-20261101-0100.tar.zst' in left and 'vm-a-notes.tar.zst' in left
    assert 'vm-a-20261101-0100.tar.zst.json' not in left
    assert host._archive_prune(str(tmp_path), 'vm-a', 2) == []          # keep 2: nothing more to remove


# ---- incremental archives (2026-11-11): chains of a full archive, its increments and tar's snapshot file

def touch(folder, *names):
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_bytes(b'x')
        if not n.endswith('.snar'):
            (folder / (n + '.json')).write_text('{"sha256": ""}', encoding='utf-8')


def test_the_chains_by_their_names(host, tmp_path):
    m = host.module
    assert m._archive_name_parts('vm-a', 'vm-a-20261111-2200.tar.zst') == ('full', '20261111-2200', '20261111-2200')
    assert m._archive_name_parts('vm-a', 'vm-a-20261111-2200+20261112-0300.tar.zst') == ('increment', '20261111-2200', '20261112-0300')
    assert m._archive_name_parts('vm-a', 'vm-a-20261111-2200.snar') == ('snar', '20261111-2200', '20261111-2200')
    for other in ('vm-ab-20261111-2200.tar.zst', 'vm-a-notes.tar.zst', 'vm-a-20261111-2200.tar.zst.json',
                  'vm-a-20261111-2200.tar.zst.part', 'vm-a-20261111-2200+20261112-0300.snar'):
        assert m._archive_name_parts('vm-a', other) is None, other
    touch(tmp_path, 'vm-a-20261101-0100.tar.zst', 'vm-a-20261111-2200.tar.zst', 'vm-a-20261111-2200+20261113-0300.tar.zst',
          'vm-a-20261111-2200+20261112-0300.tar.zst', 'vm-a-20261111-2200.snar', 'vm-ab-20261111-2200.tar.zst')
    chains = m._archive_chains(str(tmp_path), 'vm-a')
    assert [c['chain'] for c in chains] == ['20261101-0100', '20261111-2200']
    assert chains[1] == {'chain': '20261111-2200', 'full': 'vm-a-20261111-2200.tar.zst', 'snar': 'vm-a-20261111-2200.snar',
                         'increments': ['vm-a-20261111-2200+20261112-0300.tar.zst', 'vm-a-20261111-2200+20261113-0300.tar.zst']}
    assert chains[0]['increments'] == [] and chains[0]['snar'] == ''


def test_the_prune_removes_old_chains_whole(host, tmp_path):
    drive = tmp_path / 'drive'
    touch(drive, 'vm-a-20261101-0100.tar.zst', 'vm-a-20261101-0100+20261102-0100.tar.zst', 'vm-a-20261101-0100.snar',
          'vm-a-20261111-2200.tar.zst', 'vm-a-20261111-2200+20261112-0300.tar.zst', 'vm-a-20261111-2200.snar')
    gone = host._archive_prune(str(drive), 'vm-a', 1, keep_name='vm-a-20261111-2200+20261112-0300.tar.zst')
    assert sorted(os.path.basename(p) for p in gone) == ['vm-a-20261101-0100+20261102-0100.tar.zst', 'vm-a-20261101-0100.tar.zst']
    assert sorted(p.name for p in drive.iterdir()) == [
        'vm-a-20261111-2200+20261112-0300.tar.zst', 'vm-a-20261111-2200+20261112-0300.tar.zst.json', 'vm-a-20261111-2200.snar',
        'vm-a-20261111-2200.tar.zst', 'vm-a-20261111-2200.tar.zst.json']


def test_what_a_run_makes_full_or_increment(host, tmp_path):
    block = host._archive_block({'desc': {'archive': {'incremental': True, 'full_every': '30d'}}})
    assert block['incremental'] is True and block['full_every'] == '30d'
    assert host._archive_block({'desc': {}}, incremental='yes')['incremental'] is True
    assert host._archive_block({'desc': {'archive': {'incremental': True}}}, incremental='no')['incremental'] is False
    plan = lambda **kw: host._archive_chain_plan(str(tmp_path), 'vm-a', dict(block, **kw.get('b', {})), kw.get('full', False))
    assert plan()['level'] == 0 and 'first of a new chain' in plan()['reason']                        # nothing yet
    now = datetime.datetime.now().strftime('%Y%m%d-%H%M')
    touch(tmp_path, f'vm-a-{now}.tar.zst')
    assert plan()['level'] == 0 and 'without incremental' in plan()['reason']                          # a full of before
    touch(tmp_path, f'vm-a-{now}.snar', f'vm-a-{now}+{now}.tar.zst')
    p = plan()
    assert p['level'] == 2 and p['chain'] == now and p['snar'].endswith(f'vm-a-{now}.snar')         # the next increment
    assert plan(full=True)['level'] == 0 and plan(b={'incremental': False})['level'] == 0
    old = (datetime.datetime.now() - datetime.timedelta(days=40)).strftime('%Y%m%d-%H%M')
    touch(tmp_path, f'vm-a-{old}.tar.zst', f'vm-a-{old}.snar')                                         # an older chain does not count
    assert plan()['level'] == 2
    for n in os.listdir(tmp_path):
        if now in n:
            os.remove(tmp_path / n)
    assert plan()['level'] == 0 and 'older than full_every' in plan()['reason']


def test_a_drive_that_was_away_gets_the_whole_chain(host, tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    names = ['vm-a-20261111-2200.tar.zst', 'vm-a-20261111-2200+20261112-0300.tar.zst', 'vm-a-20261111-2200+20261113-0300.tar.zst']
    a.mkdir()
    for n in names:
        (a / n).write_bytes(n.encode())
        (a / (n + '.json')).write_text(json.dumps({'sha256': hashlib.sha256(n.encode()).hexdigest()}), encoding='utf-8')
    (a / 'vm-a-20261111-2200.snar').write_bytes(b'state after 0300')
    touch(b, names[0])
    (b / names[0]).write_bytes(names[0].encode())
    r = host._archive_chains_sync('vm-a', ['B', 'A'], {'A': str(a), 'B': str(b)}, False)
    assert r['return'] == 0 and r['chain'] == '20261111-2200' and r['newest'] == names[2] and r['copied'] == ['B'], r
    assert all((b / n).read_bytes() == n.encode() for n in names) and (b / 'vm-a-20261111-2200.snar').read_bytes() == b'state after 0300'
    # once complete, nothing more to copy
    assert host._archive_chains_sync('vm-a', ['A', 'B'], {'A': str(a), 'B': str(b)}, False)['copied'] == []


def test_what_to_expect_from_an_estimate(host, tmp_path, monkeypatch):
    """The archive's size and time from what is read (2026-11-11): the host's own last run, else half and the last
    speed of another host as a rough guide, else half and no time."""
    runs = []
    monkeypatch.setattr(host, '_archive_runs', lambda: runs)
    gib = 1024 ** 3
    e = host._archive_expect('vm-a', 10 * gib)
    assert e['archive'] == 5 * gib and 'seconds' not in e
    runs.append({'host': 'vm-b', 'ok': True, 'read': 20 * gib, 'size': 8 * gib, 'seconds': 400})
    e = host._archive_expect('vm-a', 10 * gib)
    assert e['archive'] == 5 * gib and e['seconds'] == 200 and 'rough guide' in e['seconds_how'] and 'vm-b' in e['seconds_how']
    runs.append({'host': 'vm-a', 'ok': True, 'read': 4 * gib, 'size': 1 * gib, 'seconds': 100})
    runs.append({'host': 'vm-a', 'ok': False, 'error': 'down'})
    e = host._archive_expect('vm-a', 10 * gib)
    assert e['archive'] == int(2.5 * gib) and e['seconds'] == 250 and '25 %' in e['archive_how']


def test_the_estimate_is_kept_for_the_page(host, tmp_path, monkeypatch):
    monkeypatch.setattr(host, '_archive_state_folder', lambda: str(tmp_path))
    block = host._archive_block({'desc': {}})
    host._archive_record_estimate('vm-a', {'bytes': 123, 'missing': ['/var/www']}, block, {'archive': 61})
    host._archive_record_estimate('vm-b', {'bytes': 456, 'missing': []}, block, {'archive': 228})
    e = host._archive_estimates()
    assert e['vm-a']['bytes'] == 123 and e['vm-a']['missing'] == ['/var/www'] and e['vm-b']['expect'] == {'archive': 228}
    assert e['vm-a']['at'] and not (tmp_path / 'estimates.json.part').exists()


def test_the_copy_says_it_reads_the_copy_back(host, tmp_path, capsys):
    src = tmp_path / 'one' / 'vm-a-20261111-2200.tar.zst'
    src.parent.mkdir()
    src.write_bytes(b'x' * 5000)
    r = host._archive_copy(str(src), str(tmp_path / 'two'), hashlib.sha256(src.read_bytes()).hexdigest(), True, label='copy to B2')
    out = capsys.readouterr().out
    assert r['return'] == 0 and 'copy to B2: copied, reading it back to check it' in out and 'read back: the same' in out


def test_an_increment_says_nothing_of_a_full_archive(host, monkeypatch):
    gib = 1024 ** 3
    runs = [{'host': 'vm-a', 'ok': True, 'read': 12 * gib, 'size': 5 * gib, 'seconds': 400, 'level': 0},
            {'host': 'vm-a', 'ok': True, 'read': 70 * 1024 ** 2, 'size': 3 * 1024 ** 2, 'seconds': 15, 'level': 1}]
    monkeypatch.setattr(host, '_archive_runs', lambda: runs)
    e = host._archive_expect('vm-a', 12 * gib)
    assert e['archive'] == 5 * gib and e['seconds'] == 400, e


def test_the_script_takes_the_tools_cmeta_set_up(host, tmp_path):
    seen = {}

    def popen(h, script):
        seen['script'] = script
        return {'return': 0, 'process': FakeProcess(b'', b'', rc=255)}
    host._ssh_popen = popen
    host._archive_stream(HOST, host._archive_block({'desc': {}}), str(tmp_path / 'z.part'), 1000, False, TOOLS)
    assert "TAR=/opt/cmeta/gtar; ZSTD=/opt/cmeta/zstd\n" in seen['script']
    assert 'sudo -n "$TAR" --create' in seen['script'] and '| "$ZSTD" -T0' in seen['script']
    assert 'command -v' not in seen['script']


def answer(path, version):
    return '... the setup prints what it does ...\n' + json.dumps({'return': 0, 'path': path, 'version': version}, indent=2) + '\n'


def test_the_tools_come_from_cmeta_on_the_host(host, monkeypatch):
    calls = []

    def run_(ctx, arg1=None, arg2=None, capture=False, timeout=None, **kw):
        calls.append(arg2)
        out = answer('/usr/bin/tar', '1.35') + 'CMETA-TOOL-END\n' + answer('/usr/bin/zstd', '1.5.5')
        return {'return': 0, 'outputs': {arg1: {'returncode': 0, 'stdout': out, 'stderr': ''}}}
    monkeypatch.setattr(host, '_here', lambda h: False)
    monkeypatch.setattr(host, 'run_', run_)
    r = host._archive_tools(HOST)
    assert r['return'] == 0 and r['TAR'] == '/usr/bin/tar' and r['ZSTD'] == '/usr/bin/zstd' and not r['warning'], r
    assert 'GNU tar 1.35 (/usr/bin/tar)' in r['text'] and 'zstd 1.5.5 (/usr/bin/zstd)' in r['text']
    assert calls and 'cx task run setup gnu-tar,93bb237a0ee04cd6 -q -j' in calls[0] and 'setup zstd,e70d016f472d462e -q -j' in calls[0]


def test_a_host_whose_cmeta_lacks_the_tool_takes_its_path(host, monkeypatch):
    def run_(ctx, arg1=None, arg2=None, capture=False, timeout=None, **kw):
        out = (json.dumps({'return': 16, 'error': 'artifact "gnu-tar,93bb237a0ee04cd6" not found'}) + '\nCMETA-TOOL-END\n'
               + answer('/usr/bin/zstd', '1.5.5'))
        return {'return': 0, 'outputs': {arg1: {'returncode': 0, 'stdout': out, 'stderr': ''}}}
    monkeypatch.setattr(host, '_here', lambda h: False)
    monkeypatch.setattr(host, 'run_', run_)
    monkeypatch.setattr(host, '_ssh_io', lambda h, command, data=None, timeout=900: (0, b'TAR /bin/tar\n', ''))
    r = host._archive_tools(HOST)
    assert r['return'] == 0 and r['TAR'] == '/bin/tar' and r['ZSTD'] == '/usr/bin/zstd', r
    assert 'GNU tar from the PATH' in r['warning'] and 'not found' in r['warning']

    # nothing on the PATH either: refused, saying how to get it
    monkeypatch.setattr(host, '_ssh_io', lambda h, command, data=None, timeout=900: (0, b'', ''))
    r = host._archive_tools(HOST)
    assert r['return'] > 0 and 'cx tool install gnu-tar' in r['error'], r

    # no cMeta there at all (cx not found): both from the PATH
    def run_none(ctx, arg1=None, arg2=None, capture=False, timeout=None, **kw):
        return {'return': 1, 'error': 'command failed', 'outputs': {arg1: {'returncode': 127, 'stdout': '', 'stderr': 'bash: cx: command not found'}}}
    monkeypatch.setattr(host, 'run_', run_none)
    monkeypatch.setattr(host, '_ssh_io', lambda h, command, data=None, timeout=900: (0, b'TAR /usr/bin/tar\nZSTD /usr/bin/zstd\n', ''))
    r = host._archive_tools(HOST)
    assert r['return'] == 0 and r['TAR'] == '/usr/bin/tar' and 'cx: command not found' in r['warning'], r


def test_deleted_names_leave_out_what_is_inside_a_gone_folder(host):
    old = {'C/a': 'd', 'C/a/b': 'd', 'C/a/b/c.txt': [1, 2], 'C/a-x.txt': [1, 2], 'C/keep.txt': [1, 2]}
    assert host.module._archive_deleted(old, {'C/keep.txt'}) == ['C/a', 'C/a-x.txt']
    assert host.module._archive_deleted(old, set(old)) == []


def tree(root):
    """A folder as {relative path: bytes or None (a folder)}."""
    out = {}
    for d, dirs, files in os.walk(root):
        for x in dirs:
            out[os.path.relpath(os.path.join(d, x), root).replace(os.sep, '/')] = None
        for x in files:
            with open(os.path.join(d, x), 'rb') as f:
                out[os.path.relpath(os.path.join(d, x), root).replace(os.sep, '/')] = f.read()
    return out


def restore_chain(module, parts, into):
    """What a restore of a Python archiver's chain does: each part in order, what it deleted removed first."""
    import shutil as _sh
    for part in parts:
        with tarfile.open(part, mode='r|zst') as tf:
            for m in tf:
                if m.name == module.ARCHIVE_META_DIR + '/deleted.txt':
                    for n in tf.extractfile(m).read().decode('utf-8').splitlines():
                        p = os.path.join(into, *n.split('/'))
                        if os.path.isdir(p):
                            _sh.rmtree(p)
                        elif os.path.exists(p):
                            os.remove(p)
                    continue
                tf.extract(m, into, filter='fully_trusted')


@pytest.mark.skipif(not HAS_ZSTD, reason='the test reads zstd through Python 3.14')
def test_the_python_archiver_full_increment_and_restore(host, tmp_path):
    module = host.module
    root = tmp_path / 'data'
    (root / 'sub').mkdir(parents=True)
    (root / 'skip').mkdir()
    (root / 'a.txt').write_bytes(b'alpha\n' * 100)
    (root / 'sub' / 'b.txt').write_bytes(b'beta\n')
    (root / 'skip' / 'c.txt').write_bytes(b'not archived\n')
    (root / 'gone.txt').write_bytes(b'deleted later\n')
    (root / 'old-dir').mkdir()
    (root / 'old-dir' / 'd.txt').write_bytes(b'in a folder deleted later\n')
    block = host._archive_block({'desc': {}}, paths=str(root), exclude=str(root / 'skip'), incremental='yes')

    # the full archive: every file but the excluded one; its snapshot says what is in the chain
    walk = host._archive_walk_py(block, False)
    assert walk['files'] == 4 and walk['bytes'] == len(b'alpha\n' * 100) + 5 + 14 + 26 and not walk['missing']
    full = tmp_path / 'vm-a-20261112-0800.tar.zst'
    r = host._archive_stream_py(walk, str(full) + '.part', walk['bytes'], False, 'vm-a', 0, {}, [], 3)
    assert r['return'] == 0 and r['read'] == walk['bytes'] and r['warnings'] == 0, r
    os.replace(str(full) + '.part', full)
    assert r['sha256'] == hashlib.sha256(full.read_bytes()).hexdigest() and r['written'] == full.stat().st_size
    c = host._archive_check(str(full), False, 'vm-a')
    assert c['ok'] and c['bytes'] == walk['bytes']
    snap = tmp_path / 'vm-a-20261112-0800.snar'
    module._snapshot_write(str(snap), r['snapshot'])
    old = module._snapshot_read(str(snap))
    assert old == json.loads(json.dumps(r['snapshot'])) and module._snapshot_read(str(tmp_path / 'none.snar')) is None

    # what changed: a.txt rewritten, gone.txt and old-dir removed, new/n.txt added; sub/b.txt the same
    (root / 'a.txt').write_bytes(b'alpha changed\n')
    os.remove(root / 'gone.txt')
    import shutil as _sh
    _sh.rmtree(root / 'old-dir')
    (root / 'new').mkdir()
    (root / 'new' / 'n.txt').write_bytes(b'new\n')
    walk2 = host._archive_walk_py(block, False)
    deleted = module._archive_deleted(old, {e[0] for e in walk2['entries']})
    base = module._win_tar_name(str(root))
    assert deleted == [base + '/gone.txt', base + '/old-dir'], deleted
    inc = tmp_path / 'vm-a-20261112-0800+20261112-0900.tar.zst'
    r2 = host._archive_stream_py(walk2, str(inc), 0, False, 'vm-a', 1, old, deleted, 3)
    assert r2['return'] == 0, r2
    with tarfile.open(inc, mode='r|zst') as tf:
        names = [m.name for m in tf]
    assert names[0] == module.ARCHIVE_META_DIR + '/deleted.txt'
    assert sorted(names[1:]) == sorted([base + '/a.txt', base + '/new', base + '/new/n.txt']), names

    # the chain restored in order is the tree as it is now (the excluded folder aside)
    into = tmp_path / 'restored'
    restore_chain(module, [full, inc], str(into))
    expected = {k: v for k, v in tree(root).items() if not k.startswith('skip')}
    assert tree(into / base) == expected


def chain_on_a_drive(tmp_path, alias, names, fmt='gnu-tar'):
    """A drive X1 with the archives of alias in its cmeta_backup folder (each with its .json)."""
    folder = tmp_path / 'X1' / 'cmeta_backup' / alias
    folder.mkdir(parents=True)
    for n in names:
        (folder / n).write_bytes(b'z' * 100)
        if n.endswith('.tar.zst'):
            (folder / (n + '.json')).write_text(json.dumps({'format': fmt, 'incremental': '+' in n or n.endswith('.snar'),
                                                            'finished': '2026-11-12T08:00:00+01:00'}), encoding='utf-8')
    return folder


def test_the_folder_of_a_drive_new_before_or_both(host, tmp_path, monkeypatch):
    """cmeta-backup on a new drive; a drive with only cmeta_backup (before 2026-12-11) keeps it - listed and written
    there; a drive with both: a run and a restore refused, the listing reads both."""
    module = host.module
    x1 = tmp_path / 'X1'
    x1.mkdir()
    assert module._archive_dir(str(x1)) == (str(x1 / 'cmeta-backup'), '')

    # the folder of before alone: kept
    names = ['vm-a-20261101-1000.tar.zst']
    chain_on_a_drive(tmp_path, 'vm-a', names)
    assert module._archive_dir(str(x1)) == (str(x1 / 'cmeta_backup'), '')

    # both: an error that names them, never a guess
    (x1 / 'cmeta-backup').mkdir()
    top, err = module._archive_dir(str(x1))
    assert top == '' and 'cmeta-backup' in err and 'cmeta_backup' in err

    # the restore says it; the listing reads both folders
    monkeypatch.setattr(host, '_drive_roots', lambda: {'X1': {'root': str(x1), 'size': 1, 'free': 1}})
    monkeypatch.setattr(host, '_archive_state_folder', lambda: str(tmp_path / 'state'))
    newer = tmp_path / 'X1' / 'cmeta-backup' / 'vm-a'
    newer.mkdir()
    (newer / 'vm-a-20261211-1000.tar.zst').write_bytes(b'z' * 100)
    h = dict(HOST, desc={'archive': {'to': ['X1']}})
    monkeypatch.setattr(host, '_select', lambda *a, **k: {'return': 0, 'hosts': [h]})
    r = host.archives_({'control': {'con': False}})
    assert r['return'] == 0, r
    listed = [x['name'] for x in r['hosts'][0]['archives']['X1']]
    assert listed == ['vm-a-20261211-1000.tar.zst', 'vm-a-20261101-1000.tar.zst'], listed


def test_restore_takes_the_parts_of_a_chain(host, tmp_path, monkeypatch):
    names = ['vm-a-20261101-0800.tar.zst', 'vm-a-20261110-0800.tar.zst', 'vm-a-20261110-0800+20261111-0800.tar.zst',
             'vm-a-20261110-0800+20261112-0800.tar.zst', 'vm-a-20261110-0800.snar']
    chain_on_a_drive(tmp_path, 'vm-a', names)
    monkeypatch.setattr(host, '_drive_roots', lambda: {'X1': {'root': str(tmp_path / 'X1'), 'size': 1, 'free': 1}})
    monkeypatch.setattr(host, '_here', lambda h: False)
    h = dict(HOST, desc={'archive': {'to': ['X1']}})
    ctx = {'control': {'con': False}}
    r = host._restore_archive(ctx, h, True, None, '', None, None, True, False)
    assert r['parts'] == names[1:4], r
    r = host._restore_archive(ctx, h, True, '2026-11-11 12:00', '', None, None, True, False)
    assert r['parts'] == names[1:3], r
    r = host._restore_archive(ctx, h, True, '20261105', '', None, None, True, False)
    assert r['parts'] == names[:1], r
    r = host._restore_archive(ctx, h, names[2], None, '', None, None, True, False)
    assert r['parts'] == names[1:3], r
    r = host._restore_archive(ctx, h, True, '20261030', '', None, None, True, False)
    assert r['return'] > 0 and 'no archive' in r['error'], r
    # in place only with --yes
    r = host._restore_archive(ctx, h, True, None, '', None, None, False, False)
    assert r['return'] > 0 and '--yes' in r['error'] and 'deletes' in r['error'], r


def test_restore_sends_each_part_into_the_hosts_tar(host, tmp_path, monkeypatch):
    names = ['vm-a-20261110-0800.tar.zst', 'vm-a-20261110-0800+20261111-0800.tar.zst']
    folder = chain_on_a_drive(tmp_path, 'vm-a', names)
    monkeypatch.setattr(host, '_drive_roots', lambda: {'X1': {'root': str(tmp_path / 'X1'), 'size': 1, 'free': 1}})
    monkeypatch.setattr(host, '_here', lambda h: False)
    monkeypatch.setattr(host, '_archive_tools', lambda h: {'return': 0, 'TAR': '/opt/cmeta/gtar', 'ZSTD': '/opt/cmeta/zstd',
                                                          'text': 'GNU tar, zstd', 'warning': ''})
    sent = []
    monkeypatch.setattr(host, '_restore_feed', lambda h, script, path, label, con: sent.append((script, path)) or {'return': 0, 'warnings': 0})
    h = dict(HOST, desc={'archive': {'to': ['X1']}})
    r = host._restore_archive({'control': {'con': False}}, h, True, None, 'cmeta-tests/look', '~/work,/etc/nginx', None, False, False)
    assert r['return'] == 0 and [os.path.basename(x[1]) for x in sent] == names, r
    script = sent[1][0]
    assert "TAR=/opt/cmeta/gtar; ZSTD=/opt/cmeta/zstd" in script and 'T="$HOME"/cmeta-tests/look' in script
    assert 'M=("${HOME#/}"/work etc/nginx)' in script
    # into a folder: tar as the host's user (the folder stays the user's to remove), the chain's deletions applied
    assert '| "$TAR" -xpf - --listed-incremental=/dev/null -C "$T" -- "${M[@]}"' in script and 'sudo' not in script
    # in place (--yes): through sudo, the owners as they were; --into=~/x is under the home
    sent.clear()
    host._restore_archive({'control': {'con': False}}, h, True, None, '', None, None, False, True)
    assert 'T=/\n' in sent[0][0] and 'sudo -n "$TAR" -xpf - --numeric-owner --listed-incremental=/dev/null' in sent[0][0]
    sent.clear()
    host._restore_archive({'control': {'con': False}}, h, True, None, '~/r', None, None, False, False)
    assert 'T="$HOME"/r\n' in sent[0][0]
    # a part of the Python archiver is restored on its own (Windows) machine
    (folder / (names[0] + '.json')).write_text(json.dumps({'format': 'python-tar'}), encoding='utf-8')
    r = host._restore_archive({'control': {'con': False}}, h, True, None, 'x', None, None, False, False)
    assert r['return'] > 0 and 'Python archiver' in r['error'], r


def load_untar():
    """The untar task's module with a stand-in for the task base class cMeta gives it - the stand-in only while the
    module loads: what sys.modules held is put back at once, so that the tests after this one load the real tasks
    (left in place, it broke every later task test of the same process on CI)."""
    import types
    keys = ('task_c36be4b9314a45e0', 'task_c36be4b9314a45e0.api', 'task_c36be4b9314a45e0.api.ctask')
    saved = {k: sys.modules.get(k) for k in keys}
    base = types.ModuleType(keys[2])

    class InitCTask:
        def __init__(self, *a, **k):
            pass
    base.InitCTask = InitCTask
    try:
        for name in keys[:2]:
            sys.modules.setdefault(name, types.ModuleType(name))
        sys.modules[keys[2]] = base
        spec = importlib.util.spec_from_file_location('task_untar_under_test', str(REPO_ROOT / 'task' / 'untar' / 'api_v1.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return module


def test_untar_finds_the_parts_of_a_chain_and_who_made_them(tmp_path):
    untar = load_untar()
    names = ['vm-a-20261110-0800.tar.zst', 'vm-a-20261110-0800+20261111-0800.tar.zst',
             'vm-a-20261110-0800+20261112-0800.tar.zst', 'vm-b-20261110-0800.tar.zst']
    folder = chain_on_a_drive(tmp_path, 'vm-a', names, fmt='python-tar')
    r = untar.chain_parts(str(folder / names[2]))
    assert [os.path.basename(x) for x in r['parts']] == names[:3]
    r = untar.chain_parts(str(folder / names[2]), until='2026-11-11 23:59')
    assert [os.path.basename(x) for x in r['parts']] == names[:2]
    r = untar.chain_parts(str(folder / names[1]))
    assert [os.path.basename(x) for x in r['parts']] == names[:2]
    assert untar.chain_parts(str(folder / 'other.tar.zst'))['return'] > 0
    os.remove(folder / names[0])
    assert 'full archive' in untar.chain_parts(str(folder / names[2]))['error']
    assert untar.part_format(str(folder / names[1])) == 'python-tar' and untar.part_format(str(tmp_path / 'none')) == 'gnu-tar'
    assert untar._stamp('2026-11-12 08:30') == '20261112-0830' and untar._stamp('20261112') == '20261112'


@pytest.mark.skipif(not HAS_ZSTD, reason='the test reads zstd through Python 3.14')
def test_untar_restores_a_chain_of_the_python_archiver(host, tmp_path):
    module, untar = host.module, load_untar()
    root = tmp_path / 'data'
    (root / 'sub').mkdir(parents=True)
    (root / 'a.txt').write_bytes(b'one\n')
    (root / 'sub' / 'b.txt').write_bytes(b'two\n')
    (root / 'gone.txt').write_bytes(b'three\n')
    block = host._archive_block({'desc': {}}, paths=str(root), exclude='', incremental='yes')
    folder = tmp_path / 'drive'
    folder.mkdir()
    walk = host._archive_walk_py(block, False)
    full = folder / 'vm-a-20261112-0800.tar.zst'
    r = host._archive_stream_py(walk, str(full), walk['bytes'], False, 'vm-a', 0, {}, [], 3)
    old = json.loads(json.dumps(r['snapshot']))
    (root / 'a.txt').write_bytes(b'one, changed\n')
    os.remove(root / 'gone.txt')
    walk2 = host._archive_walk_py(block, False)
    deleted = module._archive_deleted(old, {e[0] for e in walk2['entries']})
    inc = folder / 'vm-a-20261112-0800+20261112-0900.tar.zst'
    host._archive_stream_py(walk2, str(inc), 0, False, 'vm-a', 1, old, deleted, 3)
    for part in (full, inc):
        (folder / (part.name + '.json')).write_text(json.dumps({'format': 'python-tar'}), encoding='utf-8')

    t = untar.CTask.__new__(untar.CTask)
    t.cm = host.cm
    into = tmp_path / 'restored'
    into.mkdir()
    (into / 'stale.txt').write_bytes(b'not touched\n')
    parts = untar.chain_parts(str(inc))['parts']
    total = 0
    for i, part in enumerate(parts):
        x = t._extract_py(part, str(into), False, [], f'part {i + 1}', False, True)
        assert x['return'] == 0, x
        total += x['deleted']
    base = module._win_tar_name(str(root))
    assert total == 1 and tree(into / base) == tree(root) and (into / 'stale.txt').exists()
    # only the names asked for
    only = tmp_path / 'only'
    for part in parts:
        t._extract_py(part, str(only), False, [base + '/sub'], 'p', False, True)
    assert tree(only / base) == {'sub': None, 'sub/b.txt': b'two\n'}


# ---------------------------------------------------------------------------------------------------------------------
# protect: <key> (2026-12-03) - archives locked for the holders of a key as they arrive

def load_lock():
    """The module of the task lock-file, as the host category loads it."""
    spec = importlib.util.spec_from_file_location('cmeta_lock_file_for_archives', str(REPO_ROOT / 'task' / 'lock-file' / 'src' / 'cmeta_lock_file.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def keys(host, tmp_path):
    """Two persons' keys with passphrases and a team's key in the home of the test - made-up names, throwaway keys
    -> (the lock library, {person key: its passphrase file})."""
    L = load_lock()
    try:
        L.Engine(host.cm).sealing()
    except L.Failed as e:
        pytest.skip(f'no cMeta 0.46 with libsodium here: {e}')
    phrases = {}
    for who in ('ana-key', 'ben-key', 'cora-key'):
        p = tmp_path / (who + '.phrase')
        p.write_bytes(('a made-up phrase of ' + who + '\n').encode())
        phrases[who] = str(p)
        r = host.cm.access({'category': L.KEYS, 'command': 'person', 'arg1': who, 'who': who + ' (made up)', 'passphrase_file': str(p),
                            'default': who == 'ana-key', 'con': False})
        assert r['return'] == 0, r
    r = host.cm.access({'category': L.KEYS, 'command': 'team', 'arg1': 'admins-team-key', 'holders': ['ana-key', 'ben-key'],
                        'team': 'The administrators (made up)', 'out': str(tmp_path / 'team.vault'), 'con': False})
    assert r['return'] == 0, r
    host._lock_library = lambda: (L, None)
    return L, phrases


def archive_bytes(tmp_path, files):
    """What a host sends: a real tar.zst where Python writes one (3.14), else bytes that only look like one - the
    lock does not care, and without zstd the check reads the lock itself to its end."""
    if HAS_ZSTD:
        return tar_zst(tmp_path, files)
    return b'\x28\xb5\x2f\xfd' + hashlib.sha256(repr(sorted(files.items())).encode()).digest() * 2000


def test_the_block_names_the_key_and_a_run_may_say_otherwise(host):
    assert host._archive_block({'desc': {}})['protect'] == ''
    desc = {'archive': {'to': ['X1'], 'protect': 'admins-team-key'}}
    assert host._archive_block({'desc': desc})['protect'] == 'admins-team-key'
    assert host._archive_block({'desc': desc}, protect='ana-key')['protect'] == 'ana-key'
    for word in ('no', 'No', 'false', 'off', '0', 'none'):
        assert host._archive_block({'desc': desc}, protect=word)['protect'] == '', word
    assert host._archive_block({'desc': {'archive': {'protect': False}}})['protect'] == ''


def test_locked_archives_are_parts_of_a_chain(host, tmp_path):
    m = host.module
    assert m._archive_name_parts('vm-a', 'vm-a-20261203-1500.tar.zst.locked') == ('full', '20261203-1500', '20261203-1500')
    assert m._archive_name_parts('vm-a', 'vm-a-20261203-1500+20261204-0300.tar.zst.locked') == ('increment', '20261203-1500', '20261204-0300')
    assert m._archive_is_locked('vm-a-20261203-1500.tar.zst.locked') and not m._archive_is_locked('vm-a-20261203-1500.tar.zst')
    for other in ('vm-a-20261203-1500.tar.zst.locked.part', 'vm-a-20261203-1500.tar.zst.locked.json', 'vm-a-20261203-1500.locked',
                  'vm-a-20261203-1500.snar.locked'):
        assert m._archive_name_parts('vm-a', other) is None, other

    touch(tmp_path, 'vm-a-20261203-1500.tar.zst.locked', 'vm-a-20261203-1500+20261204-0300.tar.zst.locked',
          'vm-a-20261203-1500+20261205-0300.tar.zst.locked')
    chains = m._archive_chains(str(tmp_path), 'vm-a')
    assert chains == [{'chain': '20261203-1500', 'full': 'vm-a-20261203-1500.tar.zst.locked', 'snar': '',
                       'increments': ['vm-a-20261203-1500+20261204-0300.tar.zst.locked', 'vm-a-20261203-1500+20261205-0300.tar.zst.locked']}]

    # a part that is there twice, plain and locked: the locked one is the part, whichever the folder lists first
    touch(tmp_path, 'vm-a-20261203-1500.tar.zst', 'vm-a-20261203-1500+20261204-0300.tar.zst')
    assert m._archive_chains(str(tmp_path), 'vm-a') == chains

    # the prune removes a locked chain whole, and its .json files
    touch(tmp_path / 'p', 'vm-a-20261101-0100.tar.zst.locked', 'vm-a-20261101-0100+20261102-0100.tar.zst.locked', 'vm-a-20261203-1500.tar.zst.locked')
    gone = host._archive_prune(str(tmp_path / 'p'), 'vm-a', 1, keep_name='vm-a-20261203-1500.tar.zst.locked')
    assert sorted(os.path.basename(p) for p in gone) == ['vm-a-20261101-0100+20261102-0100.tar.zst.locked', 'vm-a-20261101-0100.tar.zst.locked']
    assert sorted(p.name for p in (tmp_path / 'p').iterdir()) == ['vm-a-20261203-1500.tar.zst.locked', 'vm-a-20261203-1500.tar.zst.locked.json']


def test_a_protected_stream_is_sealed_as_it_arrives_and_checked_through_its_lock(host, tmp_path, keys, monkeypatch):
    L, phrases = keys
    if not HAS_ZSTD:
        monkeypatch.setattr(host, '_local_tool', lambda key: {'return': 1, 'error': 'no tool in this test'})
    data = archive_bytes(tmp_path, {'a.txt': 'alpha\n' * 1000, 'b.txt': 'beta\n'})
    out = b'Welcome to the host! (a login script)\n' + host.module.ARCHIVE_MARK + data
    err = b'tar: CMETA-CHECKPOINT 1000\nCMETA-TAR-EXIT 0 0\n'
    host._ssh_popen = lambda h, script: {'return': 0, 'process': FakeProcess(out, err)}

    lock = L.Locked(host.cm, 'admins-team-key')
    lock.begin({'name': 'vm-a-20261203-1500.tar.zst', 'kind': 'file'})
    part = tmp_path / 'vm-a-20261203-1500.tar.zst.locked.part'
    r = host._archive_stream(HOST, host._archive_block({'desc': {}}), str(part), 10 << 20, False, TOOLS, lock=lock)
    assert r['return'] == 0, r
    raw = part.read_bytes()
    assert raw.startswith(b'CMLOCK1\n') and data[:64] not in raw and data[-64:] not in raw, 'nothing plain is in the file'
    assert r['written'] == len(raw) and r['sha256'] == hashlib.sha256(raw).hexdigest(), 'what is counted and hashed is the locked file'

    c = host._archive_check(str(part), False, 'vm-a', lock=lock)
    assert c['ok'], c
    if HAS_ZSTD:
        assert c['entries'] == 2 and c['bytes'] == len('alpha\n' * 1000) + len('beta\n') and c['checked']

    # a locked archive that was cut, or changed in one byte, does not read back
    (tmp_path / 'cut.locked').write_bytes(raw[:-20])
    assert not host._archive_check(str(tmp_path / 'cut.locked'), False, 'vm-a', lock=lock)['ok']
    spot = len(raw) - 30                     # in the sealed content, not in what the file says of itself
    (tmp_path / 'changed.locked').write_bytes(raw[:spot] + bytes([raw[spot] ^ 1]) + raw[spot + 1:])
    assert not host._archive_check(str(tmp_path / 'changed.locked'), False, 'vm-a', lock=lock)['ok']

    # once the key of this one archive is forgotten, only a holder opens it - each of them, and nobody else
    lock.forget()
    assert not host._archive_check(str(part), False, 'vm-a', lock=lock)['ok']
    locked = tmp_path / 'vm-a-20261203-1500.tar.zst.locked'
    os.replace(part, locked)
    for who in ('ana-key', 'ben-key'):
        made = tmp_path / ('opened-by-' + who)
        L.unlock(host.cm, str(locked), identity=who, to=str(made), passphrase_file=phrases[who])
        assert made.read_bytes() == data
    with pytest.raises(L.Failed):
        L.unlock(host.cm, str(locked), identity='cora-key', to=str(tmp_path / 'never'), passphrase_file=phrases['cora-key'])

    # a stream that fails (tar's fatal exit) is an error with a lock as without
    again = L.Locked(host.cm, 'admins-team-key')
    again.begin({'name': 'x.tar.zst', 'kind': 'file'})
    host._ssh_popen = lambda h, script: {'return': 0, 'process': FakeProcess(host.module.ARCHIVE_MARK + data, b'CMETA-TAR-EXIT 2 0\n')}
    r = host._archive_stream(HOST, host._archive_block({'desc': {}}), str(tmp_path / 'x.part'), 1000, False, TOOLS, lock=again)
    assert r['return'] > 0 and 'tar ended with' in r['error'], r
    host._ssh_popen = lambda h, script: {'return': 0, 'process': FakeProcess(b'Permission denied (publickey).\n', b'', rc=255)}
    r = host._archive_stream(HOST, host._archive_block({'desc': {}}), str(tmp_path / 'y.part'), 1000, False, TOOLS, lock=again)
    assert r['return'] > 0 and 'no archive came' in r['error'], r


def test_a_chain_is_of_one_kind_and_a_locked_chains_snapshot_stays_on_this_machine(host, tmp_path, monkeypatch):
    drive = tmp_path / 'drive'
    # a machine without a state keeps no snapshot: a locked chain then gets no increment (a full archive each time)
    assert host._archive_snapshot_path('vm-a', '20261203-1500') == ''
    monkeypatch.setattr(host, '_archive_state_folder', lambda: str(tmp_path / 'state'))
    now = datetime.datetime.now().strftime('%Y%m%d-%H%M')
    plain = host._archive_block({'desc': {'archive': {'incremental': True}}})
    locked = host._archive_block({'desc': {'archive': {'incremental': True, 'protect': 'admins-team-key'}}})
    plan = lambda block: host._archive_chain_plan(str(drive), 'vm-a', block)

    # a plain chain on the drive: a locked run starts a chain of its own
    touch(drive, f'vm-a-{now}.tar.zst', f'vm-a-{now}.snar')
    assert plan(plain)['level'] == 1
    p = plan(locked)
    assert p['level'] == 0 and 'is not locked and this run is' in p['reason']

    # a locked chain: its snapshot is looked for on this machine, never on the drive
    for n in os.listdir(drive):
        os.remove(drive / n)
    touch(drive, f'vm-a-{now}.tar.zst.locked')
    p = plan(locked)
    assert p['level'] == 0 and 'is not on this machine' in p['reason'] and 'never on a drive' in p['reason']
    (drive / f'vm-a-{now}.snar').write_bytes(b'a snapshot that someone left on the drive')
    assert plan(locked)['level'] == 0, 'a snapshot on the drive is not the one of a locked chain'
    kept = host._archive_snapshot_path('vm-a', now)
    assert kept and 'snapshots' in kept and str(drive) not in kept
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    with open(kept, 'wb') as f:
        f.write(b'the snapshot of the locked chain')
    p = plan(locked)
    assert p['level'] == 1 and p['snar'] == kept and p['chain'] == now

    # ... and a plain run does not add to it
    p = plan(plain)
    assert p['level'] == 0 and 'is locked and this run is not' in p['reason']

    # the state keeps the snapshot of the newest locked chain of a host only
    older = host._archive_snapshot_path('vm-a', '20261101-0100')
    other = host._archive_snapshot_path('vm-b', '20261101-0100')
    for x in (older, other):
        with open(x, 'wb') as f:
            f.write(b'x')
    host._archive_snapshots_keep('vm-a', now)
    assert os.path.isfile(kept) and not os.path.exists(older) and os.path.isfile(other), 'another host\'s is not touched'


class FakeFeed:
    """What ssh gives a restore: what is written to its stdin is kept; tar's exit codes come on stderr."""

    class In:
        def __init__(self):
            self.parts, self.closed = [], False

        def write(self, b):
            self.parts.append(bytes(b))

        def close(self):
            self.closed = True

    def __init__(self):
        self.stdin = FakeFeed.In()
        self.stdout = io.BufferedReader(io.BytesIO(b''))
        self.stderr = io.BufferedReader(io.BytesIO(b'CMETA-RESTORE-EXIT 0 0\n'))
        self.returncode = 0

    def wait(self, timeout=None):
        return 0


def test_a_protected_archive_from_the_stream_to_the_restore(host, tmp_path, keys, monkeypatch):
    """The whole command, offline: a full archive and an increment of a host, locked for a team; what is on the
    drives, what is in this machine's state, what the page is told - and the chain restored by a holder, the plain
    bytes going to the host and to no file here."""
    L, phrases = keys
    module = host.module
    if not HAS_ZSTD:
        monkeypatch.setattr(host, '_local_tool', lambda key: {'return': 1, 'error': 'no tool in this test'})
    drives = {d: {'root': str(tmp_path / d), 'size': 10 ** 12, 'free': 10 ** 11} for d in ('X1', 'X2')}
    h = dict(HOST, desc={'machine': 'a-machine', 'archive': {'to': ['X1', 'X2'], 'paths': ['~'], 'incremental': True, 'keep': 2,
                                                             'protect': 'admins-team-key'}})
    sent = {'data': [archive_bytes(tmp_path, {'a.txt': 'alpha\n' * 500, 'secret-name.txt': 'beta\n'}),
                     archive_bytes(tmp_path, {'a.txt': 'alpha changed\n'})],
            'snapshots': [b'TAR-SNAPSHOT-1 home/user/secret-name.txt', b'TAR-SNAPSHOT-2 home/user/secret-name.txt'],
            'to_host': [], 'run': 0}

    def popen(hh, script):
        data = sent['data'][sent['run']]
        return {'return': 0, 'process': FakeProcess(b'a banner\n' + module.ARCHIVE_MARK + data,
                                                     b'tar: home/user/secret-name.txt: file changed as we read it\nCMETA-TAR-EXIT 1 0\n')}

    def ssh_io(hh, command, data=None, timeout=900):
        if 'cat > ' in command:                     # the chain's snapshot sent to the host for an increment
            sent['to_host'].append(data)
            return 0, b'', ''
        if 'sudo -n cat ' in command:               # ... and brought back after the archive
            return 0, sent['snapshots'][sent['run']], ''
        return 0, b'', ''

    monkeypatch.setattr(host, '_get_host', lambda ctx, name, project=None: {'return': 0, 'host': h})
    monkeypatch.setattr(host, '_select', lambda ctx, *a: {'return': 0, 'hosts': [h]})
    monkeypatch.setattr(host, '_here', lambda hh: False)
    monkeypatch.setattr(host, '_drive_roots', lambda: drives)
    monkeypatch.setattr(host, '_address_text', lambda hh: 'vm-a.example.test')
    monkeypatch.setattr(host, '_archive_tools', lambda hh: {'return': 0, 'TAR': '/opt/cmeta/gtar', 'ZSTD': '/opt/cmeta/zstd',
                                                           'text': 'GNU tar, zstd', 'warning': ''})
    monkeypatch.setattr(host, '_archive_estimate', lambda hh, block, con: {'return': 0, 'bytes': 100000, 'missing': []})
    monkeypatch.setattr(host, '_ssh_popen', popen)
    monkeypatch.setattr(host, '_ssh_io', ssh_io)
    monkeypatch.setattr(host, '_archive_state_folder', lambda: str(tmp_path / 'state'))
    os.makedirs(tmp_path / 'state')
    ctx = {'control': {'con': False}}
    folder = {d: tmp_path / d / 'cmeta-backup' / 'vm-a' for d in drives}

    # ---- a dry run names the key, asks nothing and sends nothing; a key nobody here could open is refused at once
    r = host.archive_(ctx, arg1='vm-a', dry_run=True)
    assert r['return'] == 0 and r['protect'] == 'admins-team-key' and not folder['X1'].exists(), r
    r = host.archive_(ctx, arg1='vm-a', protect='no-such-key')
    assert r['return'] > 0 and 'protect' in r['error'] and 'no key "no-such-key"' in r['error'] and not folder['X1'].exists(), r

    # ---- the full archive
    r = host.archive_(ctx, arg1='vm-a')
    assert r['return'] == 0, r
    full = r['archive']
    chain = full[len('vm-a-'):len('vm-a-') + 13]
    assert full == f'vm-a-{chain}.tar.zst.locked' and sorted(r['drives']) == ['X1', 'X2']
    for d in drives:
        assert sorted(os.listdir(folder[d])) == [full, full + '.json'], f'{d}: no snapshot on a drive, nothing half written'
    raw = (folder['X1'] / full).read_bytes()
    assert raw.startswith(b'CMLOCK1\n') and sent['data'][0][:64] not in raw and (folder['X2'] / full).read_bytes() == raw
    info = json.loads((folder['X1'] / (full + '.json')).read_text(encoding='utf-8'))
    assert info['sha256'] == hashlib.sha256(raw).hexdigest() and info['size'] == len(raw)
    assert info['locked']['for']['key'].startswith('admins-team-key,') and info['locked']['for']['kind'] == 'team'
    # each holder, and the team itself when the engine knows a team's public half (cMeta 0.48: K1)
    holders = sorted(x['key'].split(',')[0] for x in info['locked']['holders'])
    assert holders in (['ana-key', 'ben-key'], ['admins-team-key', 'ana-key', 'ben-key']) and info['locked']['not_sealed_for'] == [], holders
    assert info['warnings'] == 1 and info['warning_lines'] == [], 'the lines of tar name files of the host: not beside a locked archive'
    assert info['snar'] == '' and 'cx host restore' in info['restore'] and 'locked' in info['restore']
    every_file = b''.join((folder[d] / n).read_bytes() for d in drives for n in os.listdir(folder[d]))
    assert b'secret-name' not in every_file and b'TAR-SNAPSHOT' not in every_file, 'no name of the host is on a drive'
    kept = host._archive_snapshot_path('vm-a', chain)
    assert open(kept, 'rb').read() == sent['snapshots'][0], 'the snapshot of the chain is in the state of this machine'
    run = host._archive_runs()[-1]
    assert run['ok'] and run['locked'] is True and run['archive'] == full and run['level'] == 0

    # ---- the increment: nothing is asked; the snapshot goes to the host from this machine's state
    sent['run'] = 1
    r = host.archive_(ctx, arg1='vm-a')
    assert r['return'] == 0, r
    inc = r['archive']
    assert inc.startswith(f'vm-a-{chain}+') and inc.endswith('.tar.zst.locked')
    assert sent['to_host'] == [sent['snapshots'][0]] and open(kept, 'rb').read() == sent['snapshots'][1]
    for d in drives:
        assert sorted(os.listdir(folder[d])) == sorted([full, full + '.json', inc, inc + '.json'])
    assert json.loads((folder['X1'] / (inc + '.json')).read_text(encoding='utf-8'))['kind'] == 'increment'
    assert host._archive_runs()[-1]['level'] == 1

    # ---- what is where, for the command and the page
    r = host.archives_(ctx)
    mine = r['hosts'][0]
    assert mine['protect'] == 'admins-team-key'
    assert [(x['name'], x['locked'], x['locked_for'].split(',')[0]) for x in mine['archives']['X1']] == [
        (inc, True, 'admins-team-key'), (full, True, 'admins-team-key')]

    # ---- restore: a holder's own key, one passphrase for the chain; the plain bytes go to the host, to no file here
    fed = []

    def feed(hh, script):
        fed.append(FakeFeed())
        return {'return': 0, 'process': fed[-1]}
    monkeypatch.setattr(host, '_ssh_feed', feed)

    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, True, False)
    assert r['return'] == 0 and r['parts'] == [full, inc] and r['locked'] is True and r['opens_with'].startswith('ana-key,'), r
    assert fed == [], 'a dry run asks and sends nothing'

    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, identity='ben-key',
                              passphrase_file=phrases['ben-key'])
    assert r['return'] == 0 and r['parts'] == [full, inc], r
    assert [b''.join(p.stdin.parts) for p in fed] == sent['data'] and all(p.stdin.closed for p in fed)
    left = set(os.listdir(tmp_path / 'X1' / 'cmeta-backup' / 'vm-a')) | set(os.listdir(os.path.dirname(kept)))
    assert left == {full, full + '.json', inc, inc + '.json', os.path.basename(kept)}, 'nothing plain was written here'

    # who I am on this machine opens it without being named (ana)
    fed.clear()
    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, passphrase_file=phrases['ana-key'])
    assert r['return'] == 0 and [b''.join(p.stdin.parts) for p in fed] == sent['data']

    # a person the chain is not locked for is told before anything is asked or sent; a wrong passphrase sends nothing
    fed.clear()
    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, identity='cora-key',
                              passphrase_file=phrases['cora-key'])
    assert r['return'] > 0 and 'not locked for cora-key' in r['error'] and fed == [], r
    wrong = tmp_path / 'wrong.phrase'
    wrong.write_bytes(b'not the phrase of ben\n')
    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, identity='ben-key', passphrase_file=str(wrong))
    assert r['return'] > 0 and fed == [], r

    # this machine's own record of each run says which key each archive was sealed with (not on a drive)
    prints = {x['archive']: x['key_fingerprint'] for x in host._archive_runs() if x.get('key_fingerprint')}
    assert sorted(prints) == sorted([full, inc]) and prints[full] == info['locked']['key_fingerprint'] and prints[full] != prints[inc]

    # an archive put in the place of the one this machine made - locked for the same team, as anybody who knows the
    # holders' public halves can do - is not restored: the key of the file is another one
    fed.clear()
    forged = L.Locked(host.cm, 'admins-team-key')
    forged.begin({'name': full[:-len('.locked')], 'kind': 'file'})
    with open(folder['X1'] / full, 'wb') as f:
        forged.seal(io.BytesIO(b'not what the host sent').read, f.write)
    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, identity='ben-key',
                              passphrase_file=phrases['ben-key'])
    assert r['return'] > 0 and 'is not the archive this machine made' in r['error'] and fed == [], r

    # a machine that has no record of the run (another machine, a state that was lost) restores what a holder opens
    (folder['X1'] / full).write_bytes(raw)
    runs = tmp_path / 'state' / 'runs.json'
    kept_runs = runs.read_bytes()
    runs.unlink()
    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, identity='ben-key',
                              passphrase_file=phrases['ben-key'])
    assert r['return'] == 0 and [b''.join(p.stdin.parts) for p in fed] == sent['data'], r
    runs.write_bytes(kept_runs)

    # a part whose sealed content was changed on the drive: the restore stops there and says so
    fed.clear()
    spot = len(raw) - 30
    (folder['X1'] / full).write_bytes(raw[:spot] + bytes([raw[spot] ^ 1]) + raw[spot + 1:])
    r = host._restore_archive(ctx, h, True, None, 'cmeta-tests/look', None, None, False, False, identity='ben-key',
                              passphrase_file=phrases['ben-key'])
    assert r['return'] > 0 and 'does not open' in r['error'] and len(fed) == 1, r
    assert sent['data'][0].startswith(b''.join(fed[0].stdin.parts)), 'what was sent before the fault is a true start of the archive'


def test_untar_finds_the_locked_parts_of_a_chain(tmp_path):
    untar = load_untar()
    names = ['vm-a-20261110-0800.tar.zst.locked', 'vm-a-20261110-0800+20261111-0800.tar.zst.locked',
             'vm-a-20261110-0800+20261112-0800.tar.zst.locked']
    folder = tmp_path / 'drive'
    folder.mkdir()
    for n in names:
        (folder / n).write_bytes(b'x')
    r = untar.chain_parts(str(folder / names[2]))
    assert [os.path.basename(x) for x in r['parts']] == names
    assert [os.path.basename(x) for x in untar.chain_parts(str(folder / names[1]))['parts']] == names[:2]
    # a part that is there twice, plain and locked: the locked one is the part
    for n in ('vm-a-20261110-0800.tar.zst', 'vm-a-20261110-0800+20261111-0800.tar.zst'):
        (folder / n).write_bytes(b'x')
    assert [os.path.basename(x) for x in untar.chain_parts(str(folder / names[2]))['parts']] == names


@pytest.mark.skipif(not HAS_ZSTD, reason='the test reads zstd through Python 3.14')
def test_the_python_archiver_writes_a_locked_chain_and_untar_restores_it(host, tmp_path, keys):
    L, phrases = keys
    module, untar = host.module, load_untar()
    root = tmp_path / 'data'
    (root / 'sub').mkdir(parents=True)
    (root / 'a.txt').write_bytes(b'one\n' * 5000)
    (root / 'sub' / 'b.txt').write_bytes(b'two\n')
    (root / 'gone.txt').write_bytes(b'three\n')
    block = host._archive_block({'desc': {}}, paths=str(root), exclude='', incremental='yes', protect='admins-team-key')
    folder = tmp_path / 'drive'
    folder.mkdir()

    walk = host._archive_walk_py(block, False)
    full = folder / 'vm-a-20261112-0800.tar.zst.locked'
    lock = L.Locked(host.cm, block['protect'])
    lock.begin({'name': full.name[:-len('.locked')], 'kind': 'file'})
    r = host._archive_stream_py(walk, str(full), walk['bytes'], False, 'vm-a', 0, {}, [], 3, lock=lock)
    assert r['return'] == 0 and r['written'] == full.stat().st_size and r['sha256'] == hashlib.sha256(full.read_bytes()).hexdigest(), r
    raw = full.read_bytes()
    assert raw.startswith(b'CMLOCK1\n') and b'one\none\n' not in raw and b'a.txt' not in raw
    c = host._archive_check(str(full), False, 'vm-a', lock=lock)
    assert c['ok'] and c['bytes'] == walk['bytes'], c
    lock.forget()
    old = json.loads(json.dumps(r['snapshot']))

    (root / 'a.txt').write_bytes(b'one, changed\n')
    os.remove(root / 'gone.txt')
    walk2 = host._archive_walk_py(block, False)
    deleted = module._archive_deleted(old, {e[0] for e in walk2['entries']})
    inc = folder / 'vm-a-20261112-0800+20261112-0900.tar.zst.locked'
    lock2 = L.Locked(host.cm, block['protect'])
    lock2.begin({'name': inc.name[:-len('.locked')], 'kind': 'file'})
    assert host._archive_stream_py(walk2, str(inc), 0, False, 'vm-a', 1, old, deleted, 3, lock=lock2)['return'] == 0
    lock2.forget()
    for part in (full, inc):
        (folder / (part.name + '.json')).write_text(json.dumps({'format': 'python-tar'}), encoding='utf-8')

    # the untar task: the chain in order, opened with a holder's own key - one passphrase
    t = untar.CTask.__new__(untar.CTask)
    t.cm = host.cm
    t._lock_library = lambda: (L, None)
    into = tmp_path / 'restored'
    r = t._untar_zst({'control': {}}, str(inc), str(into), True, None, False, False, None, None, False, False, True, False,
                     identity='ben-key', passphrase_file=phrases['ben-key'])
    assert r['return'] == 0 and r['deleted'] == 1, r          # gone.txt: put back by the full archive, removed by the increment
    base = module._win_tar_name(str(root))
    assert tree(into / base) == tree(root)
    assert sorted(os.listdir(folder)) == sorted([full.name, full.name + '.json', inc.name, inc.name + '.json']), 'nothing plain beside the parts'

    # not for a person it is not locked for; and a part changed on the drive does not open
    r = t._untar_zst({'control': {}}, str(inc), str(tmp_path / 'never'), True, None, False, False, None, None, False, False, True, False,
                     identity='cora-key', passphrase_file=phrases['cora-key'])
    assert r['return'] > 0 and 'not locked for cora-key' in r['error'], r
    spot = len(raw) - 30                     # in the sealed content, not in what the file says of itself
    full.write_bytes(raw[:spot] + bytes([raw[spot] ^ 1]) + raw[spot + 1:])
    r = t._untar_zst({'control': {}}, str(inc), str(tmp_path / 'broken'), True, None, False, False, None, None, False, False, True, False,
                     identity='ben-key', passphrase_file=phrases['ben-key'])
    assert r['return'] > 0 and 'does not open' in r['error'], r


def test_the_parts_of_a_hosts_archive(host, tmp_path, monkeypatch):
    """(2026-12-12) "archive: parts:" - a part is an archive of its own, <host>-<part>: its block is the part's over the
    host's for what it does not say (to, protect, keep, every, level, on_host; never the paths), its connection the
    host's; a part without paths is none; it is found by its exact name and listed after its host, in a folder of
    its own."""
    desc = yaml.safe_load('''
archive:
  paths: [~, /etc]
  to: [X1, X2]
  keep: 1
  every: 7d
  protect: ana-key
  parts:
    site-state:
      paths: [~/site/state]
      every: 1d
      keep: 7
    no-paths: {every: 1d}
''')
    h = dict(HOST, desc=dict(desc, access={'address': '192.0.2.10'}))
    parts = host._archive_parts(h)
    assert [p['alias'] for p in parts] == ['vm-a-site-state'], 'a part without paths is no part'
    p = parts[0]
    assert p['archive_of'] == 'vm-a' and p['archive_part'] == 'site-state' and p['desc']['access'] == {'address': '192.0.2.10'}
    b = host._archive_block(p)
    assert b['paths'] == ['~/site/state'] and b['exclude'] == [] and b['to'] == ['X1', 'X2']
    assert b['keep'] == 7 and b['every'] == '1d' and b['protect'] == 'ana-key'
    assert host._archive_parts(p) == [], 'a part has no parts of its own'

    # found by its exact name; a host's own name is the host; anything else is not found
    def select(ctx, arg1=None, *a, **k):
        return {'return': 0, 'hosts': [h] if arg1 in ('*', 'vm-a') else []}
    monkeypatch.setattr(host, '_select', select)
    assert host._archive_host({'control': {}}, 'vm-a')['host']['alias'] == 'vm-a'
    assert host._archive_host({'control': {}}, 'vm-a-site-state')['host']['alias'] == 'vm-a-site-state'
    assert host._archive_host({'control': {}}, 'vm-a-site')['return'] > 0
    assert host._archive_host({'control': {}}, 'vm-a-*')['return'] > 0

    # listed after its host, each with its own folder on the drive
    x1 = tmp_path / 'X1'
    (x1 / 'cmeta-backup' / 'vm-a').mkdir(parents=True)
    (x1 / 'cmeta-backup' / 'vm-a' / 'vm-a-20261211-1852.tar.zst.locked').write_bytes(b'z' * 100)
    (x1 / 'cmeta-backup' / 'vm-a-site-state').mkdir(parents=True)
    (x1 / 'cmeta-backup' / 'vm-a-site-state' / 'vm-a-site-state-20261212-0030.tar.zst.locked').write_bytes(b'z' * 10)
    monkeypatch.setattr(host, '_drive_roots', lambda: {'X1': {'root': str(x1), 'size': 1, 'free': 1}})
    monkeypatch.setattr(host, '_archive_state_folder', lambda: str(tmp_path / 'state'))
    r = host.archives_({'control': {'con': False}})
    assert r['return'] == 0, r
    rows = {x['host']: [a['name'] for a in x['archives'].get('X1', [])] for x in r['hosts']}
    assert list(rows) == ['vm-a', 'vm-a-site-state'], rows
    assert rows == {'vm-a': ['vm-a-20261211-1852.tar.zst.locked'], 'vm-a-site-state': ['vm-a-site-state-20261212-0030.tar.zst.locked']}
    # what a page keeps of a row instead of its name (2026-12-14): the host's UID, and for a part its host and its name
    ids = {x['host']: (x['uid'], x['of'], x['part']) for x in r['hosts']}
    assert ids == {'vm-a': (HOST['uid'], '', ''), 'vm-a-site-state': (HOST['uid'], 'vm-a', 'site-state')}, ids
    one = host.archives_({'control': {'con': False}}, arg1='vm-a-site-state')
    assert [x['host'] for x in one['hosts']] == ['vm-a-site-state'] and one['hosts'][0]['every'] == '1d'


# ---------------------------------------------------------------------------------------------------------------------
# (2026-12-14) the steps of a run and the check's share done: a run names each step when it starts ("step 2 of 4:
# ..."), the check says what share of the archive it has read back with the speed and the time left (the /backups page
# starts its bar again at each step); --check=no leaves the check out, records the archive as not checked and keeps
# the older archives beside it

import re as _re
import types as _types
import time as _time

# the line the /backups page reads (files/js/backups.js of cserver.backups): the same expression
CHECK_LINE = _re.compile(r'check \S+ \S+: ([\d,]+) entries, ([\d.]+ \S+) read back; ([\d.]+ \S+) of ([\d.]+ \S+) of the '
                         r'archive \((\d+)%\), ([\d.]+ \S+/s), ETA (\S+)')


def slow_reads(module, monkeypatch, pause=0.01):
    """Each read of the checked file waits a little, and a line comes every 0.02 s: a small archive is read long
    enough for several lines."""
    plain_read = module._CountingReader.read

    def read(self, n=-1):
        _time.sleep(pause)
        return plain_read(self, n)
    monkeypatch.setattr(module._CountingReader, 'read', read)
    monkeypatch.setattr(module, 'ARCHIVE_PROGRESS_EVERY', 0.02)


def random_tar_zst(tmp_path, size):
    """A real tar.zst of one file of random bytes (zstd keeps it as large) -> its path."""
    src = tmp_path / 'random.bin'
    src.write_bytes(os.urandom(size))
    out = tmp_path / 'random.tar.zst'
    with tarfile.open(out, 'w:zst') as tf:
        tf.add(src, arcname='home/user/random.bin')
    return out


@pytest.mark.skipif(not HAS_ZSTD, reason='tarfile writes and reads zstd from Python 3.14')
def test_the_check_says_its_share_of_the_archive_and_the_time_left(host, tmp_path, monkeypatch, capsys):
    path = random_tar_zst(tmp_path, 700 * 1000)
    slow_reads(host.module, monkeypatch)
    c = host._archive_check(str(path), True, 'vm-a')
    out = capsys.readouterr().out
    assert c['ok'] and c['entries'] == 1 and c['bytes'] == 700 * 1000 and c['checked'], c
    found = [m for m in (CHECK_LINE.search(x) for x in out.splitlines()) if m]
    assert len(found) >= 3, out
    shares = [int(m.group(5)) for m in found]
    assert shares == sorted(shares) and 0 <= shares[0] and shares[-1] <= 100, shares
    assert all(m.group(4) == host.module._size_text(os.path.getsize(path)) for m in found), 'of the size of the archive'
    assert all(x.startswith('    check vm-a ') for x in out.splitlines() if CHECK_LINE.search(x))
    assert out.splitlines()[-1].startswith('    checked: 1 entries'), 'the last line is the verdict; no line after it'

    # quiet: no line at all, and no thread left behind
    before = threading.active_count()
    c = host._archive_check(str(path), False, 'vm-a')
    assert c['ok'] and capsys.readouterr().out == '' and threading.active_count() == before


def test_the_check_of_a_locked_archive_says_its_share_of_the_locked_file(host, tmp_path, keys, monkeypatch, capsys):
    L, phrases = keys
    if not HAS_ZSTD:
        monkeypatch.setattr(host, '_local_tool', lambda key: {'return': 1, 'error': 'no tool in this test'})
    data = random_tar_zst(tmp_path, 3 * 1000 * 1000).read_bytes() if HAS_ZSTD else archive_bytes(tmp_path, {'a.txt': 'alpha\n'})
    host._ssh_popen = lambda h, script: {'return': 0, 'process': FakeProcess(host.module.ARCHIVE_MARK + data,
                                                                            b'CMETA-TAR-EXIT 0 0\n')}
    lock = L.Locked(host.cm, 'admins-team-key')
    lock.begin({'name': 'vm-a-20261214-2100.tar.zst', 'kind': 'file'})
    part = tmp_path / 'vm-a-20261214-2100.tar.zst.locked.part'
    assert host._archive_stream(HOST, host._archive_block({'desc': {}}), str(part), 10 << 20, False, TOOLS, lock=lock)['return'] == 0
    slow_reads(host.module, monkeypatch)
    c = host._archive_check(str(part), True, 'vm-a', lock=lock)
    out = capsys.readouterr().out
    assert c['ok'], c
    if HAS_ZSTD:
        found = [m for m in (CHECK_LINE.search(x) for x in out.splitlines()) if m]
        assert found and all(m.group(4) == host.module._size_text(part.stat().st_size) for m in found), out

    # a cut locked archive still does not read back, with the lines on
    (tmp_path / 'cut.locked').write_bytes(part.read_bytes()[:-20])
    assert not host._archive_check(str(tmp_path / 'cut.locked'), True, 'vm-a', lock=lock)['ok']


class Clock(datetime.datetime):
    """The time of a test: each reading 61 s later than the one before - each run of a test has its own minute."""
    at = [datetime.datetime(2026, 12, 14, 21, 0)]

    @classmethod
    def now(cls, tz=None):
        cls.at[0] += datetime.timedelta(seconds=61)
        v = cls.at[0]
        r = cls(v.year, v.month, v.day, v.hour, v.minute, v.second)
        return r.replace(tzinfo=tz) if tz else r


def two_drives(host, tmp_path, monkeypatch, files):
    """A host archived onto two drives (keep 1, not incremental, not locked), its stream a real tar.zst where Python
    writes one -> (the drives' folders, ctx with lines, ctx without)."""
    module = host.module
    if not HAS_ZSTD:
        monkeypatch.setattr(host, '_local_tool', lambda key: {'return': 1, 'error': 'no tool in this test'})
    drives = {d: {'root': str(tmp_path / d), 'size': 10 ** 12, 'free': 10 ** 11} for d in ('X1', 'X2')}
    h = dict(HOST, desc={'machine': 'a-machine', 'archive': {'to': ['X1', 'X2'], 'paths': ['~'], 'keep': 1}})
    data = archive_bytes(tmp_path, files)
    monkeypatch.setattr(module, 'datetime', _types.SimpleNamespace(datetime=Clock, timezone=datetime.timezone,
                                                                   timedelta=datetime.timedelta))
    monkeypatch.setattr(host, '_get_host', lambda ctx, name, project=None: {'return': 0, 'host': h})
    monkeypatch.setattr(host, '_select', lambda ctx, *a: {'return': 0, 'hosts': [h]})
    monkeypatch.setattr(host, '_here', lambda hh: False)
    monkeypatch.setattr(host, '_drive_roots', lambda: drives)
    monkeypatch.setattr(host, '_address_text', lambda hh: 'vm-a.example.test')
    monkeypatch.setattr(host, '_archive_tools', lambda hh: {'return': 0, 'TAR': '/opt/cmeta/gtar', 'ZSTD': '/opt/cmeta/zstd',
                                                           'text': 'GNU tar, zstd', 'warning': ''})
    monkeypatch.setattr(host, '_archive_estimate', lambda hh, block, con: {'return': 0, 'bytes': 100000, 'missing': []})
    monkeypatch.setattr(host, '_ssh_popen', lambda hh, script: {'return': 0, 'process': FakeProcess(
        module.ARCHIVE_MARK + data, b'CMETA-TAR-EXIT 0 0\n')})
    monkeypatch.setattr(host, '_ssh_io', lambda hh, command, data=None, timeout=900: (0, b'', ''))
    monkeypatch.setattr(host, '_archive_state_folder', lambda: str(tmp_path / 'state'))
    os.makedirs(tmp_path / 'state')
    folder = {d: tmp_path / d / 'cmeta-backup' / 'vm-a' for d in drives}
    return folder, {'control': {'con': True}}, {'control': {'con': False}}


def archives_on(folder):
    return sorted(n for n in os.listdir(folder) if n.endswith('.tar.zst'))


def test_check_no_keeps_the_older_archives_and_each_step_says_its_number(host, tmp_path, monkeypatch, capsys):
    folder, loud, quiet = two_drives(host, tmp_path, monkeypatch, {'a.txt': 'alpha\n' * 300, 'b.txt': 'beta\n'})

    # a word that is neither yes nor no is refused before anything is read
    r = host.archive_(quiet, arg1='vm-a', check='maybe')
    assert r['return'] > 0 and '--check (--verify) is yes or no' in r['error'] and not folder['X1'].exists(), r

    # ---- a run as before: checked, copied, the older archives (none yet) pruned
    r = host.archive_(quiet, arg1='vm-a')
    assert r['return'] == 0, r
    first = r['archive']
    assert host._archive_runs()[-1]['checked'] is HAS_ZSTD
    capsys.readouterr()

    # ---- --check=no: not read back, recorded so, and the older archive stays on BOTH drives (keep 1)
    r = host.archive_(loud, arg1='vm-a', check='no')
    out = capsys.readouterr().out
    assert r['return'] == 0, r
    second = r['archive']
    for d in folder:
        assert archives_on(folder[d]) == sorted([first, second]), d
    info = json.loads((folder['X1'] / (second + '.json')).read_text(encoding='utf-8'))
    assert info['checked'] is False and info['entries'] is None and 'check=no' in info['not_checked']
    run = host._archive_runs()[-1]
    assert run['ok'] and run['checked'] is False and run['not_checked'] == '--check=no' and run['removed'] == []
    assert 'step 1 of 3: reading on the host' in out and 'not checked (--check=no)' in out
    assert 'step 2 of 3: copy to X2' in out and 'step 3 of 3: copy to X2 read back to its end' in out
    assert 'checking' not in out and 'NOT checked (--check=no)' in out, out      # (the banner wraps its long line)

    # the command line's typed "no" (False) is the same word
    r = host.archive_(quiet, arg1='vm-a', check=False)
    assert r['return'] == 0 and host._archive_runs()[-1]['checked'] is False
    third = r['archive']
    assert archives_on(folder['X2']) == sorted([first, second, third])

    # ---- the next checked run replaces them all (keep 1), and says its four steps
    r = host.archive_(loud, arg1='vm-a', check='yes')
    out = capsys.readouterr().out
    assert r['return'] == 0, r
    for d in folder:
        assert archives_on(folder[d]) == [r['archive']], d
    assert 'step 1 of 4: reading on the host' in out and 'step 2 of 4: checking ' + r['archive'] in out
    assert 'step 3 of 4: copy to X2' in out and 'step 4 of 4: copy to X2 read back' in out
    assert host._archive_runs()[-1]['checked'] is HAS_ZSTD and 'not_checked' not in host._archive_runs()[-1]


def test_a_machine_that_archives_itself_is_given_check_no(host, monkeypatch):
    h = dict(HOST, desc={'archive': {'to': ['X1'], 'paths': ['~'], 'on_host': True}})
    monkeypatch.setattr(host, '_get_host', lambda ctx, name, project=None: {'return': 0, 'host': h})
    monkeypatch.setattr(host, '_here', lambda hh: False)
    seen = {}

    def run_(ctx, arg1=None, arg2=None, timeout=None):
        seen['words'] = arg2
        return {'return': 0}
    monkeypatch.setattr(host, 'run_', run_)
    assert host.archive_({'control': {'con': False}}, arg1='vm-a', check='no')['return'] == 0
    assert seen['words'].startswith('cx host archive vm-a ') and ' --check=no' in seen['words'], seen
    host.archive_({'control': {'con': False}}, arg1='vm-a')
    assert '--check' not in seen['words'], 'no word given, none passed: an older cMeta AOps there is asked as before'

    # --verify is the same word (what the /backups page calls it); both said and different: refused
    assert host.archive_({'control': {'con': False}}, arg1='vm-a', verify='no')['return'] == 0 and ' --check=no' in seen['words']
    assert host.archive_({'control': {'con': False}}, arg1='vm-a', verify=False, check=False)['return'] == 0
    r = host.archive_({'control': {'con': False}}, arg1='vm-a', verify='no', check='yes')
    assert r['return'] > 0 and 'same word' in r['error'], r
    # two spellings of the same answer are one answer
    assert host.archive_({'control': {'con': False}}, arg1='vm-a', verify='false', check='no')['return'] == 0
    r = host.archive_({'control': {'con': False}}, arg1='vm-a', verify='maybe')
    assert r['return'] > 0 and '--check (--verify) is yes or no' in r['error'], r


def test_a_machine_that_archives_itself_is_given_lists_word_by_word(host, monkeypatch):
    # 2026-12-31: --exclude+=/proc --exclude+=/sys went as "--exclude=['/proc', '/sys']" and broke the command there
    h = dict(HOST, desc={'archive': {'to': ['X1'], 'paths': ['~'], 'on_host': True}})
    monkeypatch.setattr(host, '_get_host', lambda ctx, name, project=None: {'return': 0, 'host': h})
    monkeypatch.setattr(host, '_here', lambda hh: False)
    seen = {}

    def run_(ctx, arg1=None, arg2=None, timeout=None):
        seen['words'] = arg2
        return {'return': 0}
    monkeypatch.setattr(host, 'run_', run_)
    assert host.archive_({'control': {'con': False}}, arg1='vm-a', paths='/', exclude=['/proc', '/home/me/my files'],
                         keep=2, dry_run=True)['return'] == 0
    w = seen['words']
    assert "--exclude+=/proc '--exclude+=/home/me/my files'" in w and '--paths=/' in w and '--keep=2' in w, w
    assert '[' not in w and w.endswith('--dry_run -q'), w
    host.archive_({'control': {'con': False}}, arg1='vm-a', exclude='/proc,/sys')
    assert '--exclude=/proc,/sys' in seen['words'], 'a text stays one word, as before'


def test_the_root_is_its_top_folders_without_the_excluded_and_virtual_ones(host, capsys):
    # 2026-12-31: "--paths=/" became an empty name - tar was given "" and du measured /proc (an estimate of 141.6 TB)
    s = host._archive_paths_script({'paths': ['/'], 'exclude': ['/home/u/.cache', '/snap']})
    assert "P=('')" in s and 'for d in /* /.[!.]* /..?*' in s and 'proc|sysfs|tmpfs|devtmpfs' in s
    assert s.index('P=("${P2[@]}")') < s.index('if EXISTS "/$p"')

    def popen(h, script):
        return {'return': 0, 'process': FakeProcess(b'SIZE 4096 /etc\nSIZE 8192 /home\nEXCL 1024 /home/u/.cache\n',
                                                     b'ROOT-LEFT-OUT /proc virtual\nROOT-LEFT-OUT /snap excluded\n')}
    host._ssh_popen = popen
    r = host._archive_estimate(HOST, {'paths': ['/'], 'exclude': ['/home/u/.cache', '/snap'], 'level': 3}, con=True)
    assert r['bytes'] == 4096 + 8192 - 1024 and r['root_left_out'] == ['/proc virtual', '/snap excluded']
    assert '"/" is its top folders, without: /proc virtual, /snap excluded' in capsys.readouterr().out


@pytest.mark.skipif(os.name == 'nt' or not shutil.which('bash') or not os.path.isdir('/proc/self'),
                    reason='the script runs in bash on a Linux host (it reads / and stat -f there, nothing else)')
def test_the_root_expands_on_a_real_linux(host):
    show = ('cd / || exit 9\n' + host._archive_paths_script({'paths': ['/'], 'exclude': ['/usr']})
            + 'for p in "${E[@]}"; do printf "E %s\\n" "$p"; done\n')
    r = subprocess.run(['bash', '-s'], input=show.encode('utf-8'), capture_output=True, timeout=120)
    got = r.stdout.decode('utf-8', 'replace').split()
    left = r.stderr.decode('utf-8', 'replace')
    assert 'etc' in got and 'usr' not in got and 'proc' not in got and '' not in got
    assert 'ROOT-LEFT-OUT /proc virtual' in left and 'ROOT-LEFT-OUT /usr excluded' in left
