"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

task/library-caches: the cache folders of the GPU libraries of a run (flashinfer, Triton, TorchInductor, vLLM, CUDA)
in a cMeta cache entry or the temporary folder instead of the home. Offline: made-up mount tables, made-up folders,
the temporary folder of the run moved into pytest's own; the engine runs in a throwaway cMeta home.
"""

import getpass
import io
import os
import pathlib
import sys
import tempfile
import uuid

import pytest

MOUNTS = (
    'sysfs /sys sysfs rw,nosuid 0 0\n'
    '/dev/nvme0n1p2 / ext4 rw,relatime 0 0\n'
    '/dev/nvme0n1p5 /tmp ext4 rw,relatime 0 0\n'
    'nfs.example:/export/home /home nfs4 rw,vers=4.2 0 0\n'
    '/dev/sdb1 /mnt/my\\040disk xfs rw 0 0\n'
)

DARWIN = (
    '/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\n'
    'server.example:/Users on /Volumes/shared (nfs, nodev, nosuid)\n'
    '/dev/disk5s1 on /Volumes/My Disk (exfat, local, nodev)\n'
)

VARIABLES = {'FLASHINFER_WORKSPACE_BASE', 'FLASHINFER_CACHE_DIR', 'TRITON_CACHE_DIR', 'TORCHINDUCTOR_CACHE_DIR',
             'VLLM_CACHE_ROOT', 'CUDA_CACHE_PATH'}


@pytest.fixture(scope='module')
def ns(task_namespace):
    return task_namespace('library-caches')


def test_the_mount_of_a_folder_is_the_longest_mount_point_that_holds_it(ns):
    entries = ns['linux_mounts'](MOUNTS)
    assert ns['mount_of']('/home/someone/.cache', entries) == ('/home', 'nfs4')
    assert ns['mount_of']('/tmp/x', entries) == ('/tmp', 'ext4')
    assert ns['mount_of']('/homework', entries) == ('/', 'ext4')            # a prefix of the name is not a mount
    assert ns['mount_of']('/mnt/my disk/a', entries) == ('/mnt/my disk', 'xfs')    # \040 is a space
    entries = ns['darwin_mounts'](DARWIN)
    assert ns['mount_of']('/Volumes/shared/me', entries) == ('/Volumes/shared', 'nfs')
    assert ns['mount_of']('/Volumes/My Disk/x', entries) == ('/Volumes/My Disk', 'exfat')
    assert ns['mount_of']('/Users/me', entries) == ('/', 'apfs')


def test_the_file_system_and_whether_it_is_a_network_one(ns):
    nets = ['nfs', 'nfs4', 'cifs', 'lustre']
    fs = ns['file_system']
    t, how = fs('/home/me/CMETA', 'linux', {'mounts': MOUNTS}.get)
    assert (t, how) == ('nfs4', '/proc/mounts') and ns['is_network'](t, nets) is True
    t, _ = fs('/tmp/cmeta', 'linux', {'mounts': MOUNTS}.get)
    assert t == 'ext4' and ns['is_network'](t, nets) is False
    t, _ = fs('/Volumes/shared/x', 'darwin', {'mount': DARWIN}.get)
    assert t == 'nfs' and ns['is_network'](t, nets) is True
    assert fs('\\\\server\\share\\cmeta', 'windows', {}.get)[0] == 'unc'
    assert ns['is_network'](fs('D:\\CMETA', 'windows', {'drive_type': 'remote'}.get)[0], nets) is True
    assert ns['is_network'](fs('D:\\CMETA', 'windows', {'drive_type': 'local'}.get)[0], nets) is False
    # a system it cannot read: not known, never taken for local or network
    t, how = fs('/x', 'sunos', {}.get)
    assert t is None and 'not known' in how and ns['is_network'](t, nets) is None


def test_clean_never_leaves_its_root(ns, tmp_path):
    root = tmp_path / 'root'
    (root / 'triton' / 'k').mkdir(parents = True)
    (root / 'triton' / 'k' / 'a.bin').write_text('x')
    (root / 'triton' / 'b.bin').write_text('x')
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'keep.txt').write_text('x')
    assert ns['empty_folder'](str(root / 'triton'), str(root)) == (2, [])
    assert (root / 'triton').is_dir() and not list((root / 'triton').iterdir())
    removed, errors = ns['empty_folder'](str(outside), str(root))
    assert removed == 0 and errors and (outside / 'keep.txt').exists()
    removed, errors = ns['empty_folder'](str(root), str(root))            # the root itself is never emptied
    assert removed == 0 and errors


############################################################
# Through the engine, in the throwaway cMeta home

def run(cm, **params):
    p = {'category': 'task', 'command': 'run', 'arg1': 'library-caches', 'con': False, 'quiet': True}
    p.update(params)
    return cm.access(p)


@pytest.fixture
def tmp_moved(monkeypatch, tmp_path):
    """The machine's temporary folder of this run moved into pytest's own folder."""
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    return tmp_path / ('cmeta-library-caches-' + getpass.getuser())


def test_set_in_tmp_gives_every_variable_a_folder_of_its_own(cm, tmp_moved):
    r = run(cm, place = 'tmp')
    assert r['return'] == 0, r.get('error')
    env = r['_aggregate']['env']
    assert set(env) == VARIABLES and r['place'] == 'tmp' and r['root'] == str(tmp_moved)
    assert len(set(env.values())) == len(env)
    for folder in env.values():
        assert pathlib.Path(folder).is_dir() and str(tmp_moved) in folder


def test_show_and_clean(cm, tmp_moved):
    r = run(cm, place = 'tmp')
    assert r['return'] == 0, r.get('error')
    triton = pathlib.Path(r['env']['TRITON_CACHE_DIR'])
    (triton / 'kernel.cubin').write_bytes(b'0' * 1000)
    beside = tmp_moved.parent / 'not-ours.txt'
    beside.write_text('x')

    r = run(cm, action = 'show', place = 'tmp')
    assert r['return'] == 0, r.get('error')
    rows = {row['variable']: row for row in r['rows']}
    assert set(rows) == VARIABLES
    assert rows['TRITON_CACHE_DIR']['bytes'] == 1000 and rows['TRITON_CACHE_DIR']['files'] == 1

    # -q (quiet) is the answer: no question
    r = run(cm, action = 'clean', place = 'tmp')
    assert r['return'] == 0, r.get('error')
    assert r['removed'] == 1 and not r['errors']
    assert triton.is_dir() and not list(triton.iterdir()) and beside.exists()


def test_clean_without_yes_and_without_a_person_asks_nobody(cm, tmp_moved, monkeypatch):
    monkeypatch.setattr(sys, 'stdin', io.StringIO(''))
    r = run(cm, action = 'clean', place = 'tmp', quiet = False)
    assert r['return'] > 0 and '--yes' in r['error']


def test_home_sets_nothing(cm):
    r = run(cm, place = 'home')
    assert r['return'] == 0 and r['place'] == 'home' and r['root'] is None
    assert '_aggregate' not in r
    assert set(v for lib in r['caches'].values() for v in lib) == VARIABLES


def test_cmeta_is_a_cache_entry_of_the_task(cm):
    r = run(cm, action = 'show', place = 'cmeta')
    if r['root'] is None:                                  # show never makes the entry
        found = cm.access({'category': 'cache', 'command': 'find', 'arg1': 'task--library-caches'})
        assert found['return'] == 16
    r = run(cm, place = 'cmeta')
    assert r['return'] == 0, r.get('error')
    found = cm.access({'category': 'cache', 'command': 'find', 'arg1': 'task--library-caches'})
    assert found['return'] == 0 and found['artifacts'][0]['path'] == r['root']
    assert all(v.startswith(r['root']) for v in r['env'].values())


def test_auto_says_why(cm):
    r = run(cm, action = 'show')
    assert r['return'] == 0, r.get('error')
    assert r['place'] in ('cmeta', 'tmp') and r['why']


def test_unknown_words_are_refused(cm):
    assert run(cm, place = 'nfs')['return'] > 0
    assert run(cm, action = 'wipe')['return'] > 0


def test_the_variables_reach_a_later_step_of_a_pipeline(cm, tmp_moved, tmp_path):
    # a task made for the test: library-caches, then a command that writes what it sees of two variables
    seen = tmp_path / 'seen.txt'
    alias = 'test-library-caches-pipeline-' + uuid.uuid4().hex[:6]
    r = cm.access({'category': 'task', 'command': 'add', 'arg1': 'local:' + alias, 'con': False, 'quiet': True, 'yaml': True})
    assert r['return'] == 0, r.get('error')
    script = tmp_path / 'show_env.py'
    script.write_text("import os, sys\nopen(sys.argv[1], 'w').write(os.environ.get('TRITON_CACHE_DIR', '-') + '|' + "
                      "os.environ.get('VLLM_CACHE_ROOT', '-'))\n")
    desc = ('cache: False\nuses:\n'
            '  - task: library-caches,49deaf0918e1483a\n    place: tmp\n'
            '  - task: cmd,c9ba0a88df394d7f\n'
            f'    cmd: \'"{sys.executable}" "{script}" "{seen}"\'\n')
    with io.open(os.path.join(r['path'], '_desc.yaml'), 'w', encoding = 'utf-8', newline = '\n') as f:
        f.write(desc)
    r = cm.access({'category': 'task', 'command': 'run', 'arg1': alias, 'con': False, 'quiet': True})
    assert r['return'] == 0, r.get('error')
    triton, vllm = seen.read_text().split('|')
    assert triton == str(tmp_moved / 'triton') and vllm == str(tmp_moved / 'vllm')
