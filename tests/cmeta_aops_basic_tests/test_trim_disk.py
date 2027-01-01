"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

task/trim-disk: what lsblk, fstrim and PowerShell print, read into facts; the actions against stand-in programs (no
disk is trimmed here).
"""

import ctypes
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

LSBLK = {'blockdevices': [
    {'name': 'loop0', 'fstype': 'squashfs', 'mountpoint': '/snap/core', 'disc-max': 4294966784, 'ro': True},
    {'name': 'sr0', 'fstype': None, 'mountpoint': None, 'disc-max': 0, 'ro': False},
    {'name': 'sda', 'fstype': None, 'mountpoint': None, 'disc-max': '0', 'ro': '0', 'children': [
        {'name': 'sda1', 'fstype': 'ext4', 'mountpoint': '/data', 'disc-max': '0', 'ro': '0'}]},
    {'name': 'nvme0n1', 'fstype': None, 'mountpoint': None, 'disc-max': 2199023255040, 'ro': False, 'children': [
        {'name': 'nvme0n1p1', 'fstype': 'ext4', 'mountpoint': '/', 'disc-max': 2199023255040, 'ro': False},
        {'name': 'nvme0n1p2', 'fstype': 'swap', 'mountpoint': '[SWAP]', 'disc-max': 2199023255040, 'ro': False},
        {'name': 'nvme0n1p15', 'fstype': 'vfat', 'mountpoint': '/boot/efi', 'disc-max': '2199023255040', 'ro': '0'}]}]}


@pytest.fixture(scope = 'module')
def task():
    # the task category's modules (task_c36be4b9314a45e0.*) are put on the path by the engine
    sys.path.insert(0, str(ROOT / 'category' / 'task'))
    spec = importlib.util.spec_from_file_location('trim_disk_api', ROOT / 'task' / 'trim-disk' / 'api_v1.py')
    module = importlib.util.module_from_spec(spec)
    import types
    stand_in = types.ModuleType('task_c36be4b9314a45e0.api.ctask')

    class InitCTask:
        def __init__(self, *args, **kwargs):
            pass

    stand_in.InitCTask = InitCTask
    kept = {k: sys.modules.get(k) for k in ('task_c36be4b9314a45e0', 'task_c36be4b9314a45e0.api', 'task_c36be4b9314a45e0.api.ctask')}
    sys.modules.update({'task_c36be4b9314a45e0': types.ModuleType('a'), 'task_c36be4b9314a45e0.api': types.ModuleType('b'),
                        'task_c36be4b9314a45e0.api.ctask': stand_in})
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
        for k, v in kept.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return module


def test_lsblk_says_what_takes_a_trim(task):
    found = task.read_lsblk(json.dumps(LSBLK))
    assert [(v['volume'], v['trim']) for v in found] == [('/', True), ('/boot/efi', True), ('/data', False), ('/snap/core', False)]
    assert task.read_lsblk('lsblk: unknown column') is None
    assert task.read_lsblk('{"blockdevices": []}') == []


def test_the_bytes_of_fstrim(task):
    assert task.read_fstrim('/: 241.9 GiB (259721052160 bytes) trimmed\n') == 259721052160
    assert task.read_fstrim('/boot: 0 B (0 bytes) trimmed on /dev/nvme0n1p13') == 0
    assert task.read_fstrim('fstrim: /: the discard operation is not supported') is None
    assert (task.size(259721052160), task.size(1500000), task.size(12)) == ('259.7 GB', '1.5 MB', '12 bytes')


def test_the_volumes_of_windows(task):
    text = 'a line before\n' + json.dumps({'volumes': [{'volume': 'X:', 'fstype': 'NTFS', 'media': 'HDD'}, {'volume': 'C:', 'fstype': 'NTFS', 'media': 'SSD'},
                                                     {'volume': 'D:', 'fstype': 'ReFS', 'media': ''}], 'schedule': 'Ready', 'off': '0'})
    volumes, automatic = task.read_windows(text)
    assert [(v['volume'], v['trim']) for v in volumes] == [('C:', True), ('D:', True), ('X:', False)]
    assert automatic['on'] and not automatic['trim_switched_off']

    one = task.read_windows(json.dumps({'volumes': {'volume': 'C:', 'fstype': 'NTFS'}, 'schedule': 'Disabled', 'off': '1'}))
    assert len(one[0]) == 1 and not one[1]['on'] and one[1]['trim_switched_off']
    assert task.read_windows('Get-Volume : Access denied') is None


def test_one_volume_has_several_spellings(task):
    assert task.same_volume('d', 'D:', True) and task.same_volume('D:\\', 'D:', True) and not task.same_volume('C:', 'D:', True)
    assert task.same_volume('/home/', '/home', False) and task.same_volume('/', '/', False) and not task.same_volume('/Home', '/home', False)


class Programs:
    """A stand-in for _run: the answers by the first words, and what was asked."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, words, timeout = None, ask = False):
        self.asked.append(list(words))
        line = ' '.join(words)
        for start, answer in self.answers:
            if start in line:
                return answer
        return 127, 'no such program: ' + line


def linux_task(task, monkeypatch, answers):
    class Cm:
        def error(self, text):
            return {'return': 1, 'error': text}

    t = task.CTask()
    t.cm, t._run = Cm(), Programs(answers)
    monkeypatch.setattr(task.os, 'name', 'posix')
    monkeypatch.setattr(task.sys, 'platform', 'linux')
    monkeypatch.setattr(task.os, 'geteuid', lambda: 1000, raising = False)
    ctx = {'control': {'con': False, 'quiet': True}, 'tasks': {'global': {'fstrim': {'path': '/usr/sbin/fstrim'}}}}
    return t, ctx


LOOK = [('lsblk', (0, json.dumps(LSBLK))), ('is-active', (0, 'active')), ('show fstrim.timer', (0, 'Mon 2026-12-28 01:26:03 UTC\n'))]


def test_status_changes_nothing(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, LOOK)
    r = t.run(ctx)
    assert r['return'] == 0 and r['trimmed'] == [] and r['automatic'] == {'by': 'systemd, fstrim.timer', 'on': True, 'last': 'Mon 2026-12-28 01:26:03 UTC'}
    assert not [w for w in t._run.asked if 'fstrim' in w[0] or 'sudo' in w[0]]


def test_run_trims_what_takes_it_without_a_question(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, LOOK + [('fstrim -v', (0, '/: 1 MiB (1048576 bytes) trimmed'))])
    r = t.run(ctx, action = 'run')
    assert [v['volume'] for v in r['trimmed']] == ['/', '/boot/efi'] and r['trimmed'][0]['bytes'] == 1048576
    assert [w for w in t._run.asked if 'sudo' in w[0]] == [['sudo', '-n', '/usr/sbin/fstrim', '-v', '/'], ['sudo', '-n', '/usr/sbin/fstrim', '-v', '/boot/efi']]


def test_a_named_volume_is_trimmed_or_the_call_fails(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, LOOK + [('fstrim -v', (0, '/boot/efi: 0 B (0 bytes) trimmed'))])
    assert [v['volume'] for v in t.run(ctx, action = 'run', volume = '/boot/efi/')['trimmed']] == ['/boot/efi']
    assert 'takes no trim' in t.run(ctx, action = 'run', volume = '/data')['error']
    assert 'no file system "/nowhere"' in t.run(ctx, action = 'run', volume = '/nowhere')['error']
    assert 'unknown action' in t.run(ctx, action = 'now')['error']


def test_a_refused_trim_says_the_command(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, LOOK + [('fstrim -v', (1, 'sudo: a password is required'))])
    r = t.run(ctx, action = 'run')
    assert r['return'] == 1 and 'a password is required' in r['error'] and 'fstrim -v /' in r['error']


def test_a_machine_without_such_a_disk_is_no_failure(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, [('lsblk', (0, '{"blockdevices": []}'))])
    r = t.run(ctx, action = 'run')
    assert r['return'] == 0 and r['trimmed'] == [] and not r['automatic']['on']


def test_windows_in_a_quiet_run_asks_nobody(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, [('powershell.exe', (0, json.dumps({'volumes': [{'volume': 'C:', 'fstype': 'NTFS', 'media': 'SSD'}], 'schedule': 'Ready', 'off': '0'})))])
    monkeypatch.setattr(task.os, 'name', 'nt')

    class Dll:
        class shell32:
            IsUserAnAdmin = staticmethod(lambda: 0)

    monkeypatch.setattr(ctypes, 'windll', Dll, raising = False)
    r = t.run(ctx, action = 'run')
    assert r['return'] == 1 and 'defrag.exe C: /L' in r['error'] and len(t._run.asked) == 1


def test_macos_says_that_it_does_it_by_itself(task, monkeypatch):
    t, ctx = linux_task(task, monkeypatch, [('diskutil', (0, '   File System Personality:   APFS\n   Solid State:               Yes\n'))])
    monkeypatch.setattr(task.sys, 'platform', 'darwin')
    r = t.run(ctx, action = 'run')
    assert r['return'] == 0 and r['trimmed'] == [] and r['volumes'] == [{'volume': '/', 'fstype': 'APFS', 'trim': True}] and r['automatic']['on']


def test_the_version_of_fstrim():
    import yaml
    desc = yaml.safe_load((ROOT / 'tool' / 'fstrim' / '_desc.yaml').read_text(encoding = 'utf-8'))
    assert re.search(desc['match_version'][0]['regex'], 'fstrim from util-linux 2.41.3').group(1) == '2.41.3'
    assert re.search(desc['match_version'][0]['regex'], 'fstrim from util-linux 2.37').group(1) == '2.37'
