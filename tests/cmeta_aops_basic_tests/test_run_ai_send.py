"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

run-ai --send (2026-12-21): a message typed into the console of the live run of another project. The project is named
by its UID or a cRef (--to, as the engine's utils find_by_cid resolves it), its run found by run-ai's own marker of
this machine whose process is the one that wrote it; --conversation chooses between two live runs, a run started with
a prompt is refused, who sends it goes in front of the text (CMETA_AI_RUN), --as_typed sends the text alone. The keys
as a console takes them (key_events) on any system; on Windows a throwaway console (minimized, titled) is typed into
for real. The suite's throwaway CMETA_HOME; the markers' processes are this test's own.
"""

import datetime
import importlib.util
import json
import os
import pathlib
import socket
import subprocess
import sys
import textwrap
import time
import uuid

import pytest

RUN_AI = pathlib.Path(__file__).resolve().parents[2] / 'task' / 'run-ai'


@pytest.fixture(scope='module')
def keys():
    spec = importlib.util.spec_from_file_location('run_ai_console_input_under_test', str(RUN_AI / 'console_input.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def plain(monkeypatch):
    """No run of run-ai around this test (the suite may itself run inside one)."""
    for name in ('CMETA_AI_RUN', 'CMETA_RUN_AI_MARKER'):
        monkeypatch.delenv(name, raising=False)


def test_keys_as_a_keyboard_gives_them(keys):
    def vk_of(ch):
        return (ord(ch.upper()), keys.SHIFT if ch.isupper() else 0) if ch.isalpha() else (0, 0)

    assert keys.key_events('aB\r', vt=True, vk_of=vk_of) == [
        (True, 0x41, 'a', 0), (False, 0x41, 'a', 0), (True, 0x42, 'B', keys.SHIFT), (False, 0x42, 'B', keys.SHIFT),
        (True, 0x0D, '\r', 0), (False, 0x0D, '\r', 0)]

    # a newline: as it is for a program that asked for VT input (Claude Code adds a line), else Ctrl-J
    assert keys.key_events('\n', vt=True)[0] == (True, 0, '\n', 0)
    assert keys.key_events('\n', vt=False)[0] == (True, 0x4A, '\n', keys.LCTRL)

    # beyond the first plane: its two UTF-16 units
    assert [e[2] for e in keys.key_events('\U0001F600', vt=True) if e[0]] == ['\ud83d', '\ude00']


class Project:
    """A project of the suite's home and runs of run-ai in it: processes of this test that wait, each marked as run-ai
    marks a run (<project>/!AI/log/<stamp>.running, written after the process started)."""

    def __init__(self, cm):
        self.alias = 'run-ai-send-' + uuid.uuid4().hex[:6]
        r = cm.access({'category': 'tmp', 'command': 'add', 'arg1': 'local:' + self.alias, 'con': False, 'quiet': True, 'yaml': True})
        assert r['return'] == 0, r.get('error')
        self.path = pathlib.Path(r['path'])
        r = cm.access({'category': 'tmp', 'command': 'find', 'arg1': self.alias, 'con': False})
        p = r['artifacts'][0]['cmeta_ref_parts']
        self.uid = p['artifact_uid']
        self.cref = '%s,%s::%s,%s' % (p['category_alias'], p['category_uid'], p['artifact_alias'], p['artifact_uid'])
        self.log = self.path / '!AI' / 'log'
        self.log.mkdir(parents=True)
        self.procs = []

    def start(self, stamp, mode='interactive'):
        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL)
        self.procs.append(p)
        self.mark(stamp, p.pid, mode)
        return p

    def mark(self, stamp, pid, mode='interactive'):
        (self.log / (stamp + '.conversation.json')).write_text(json.dumps(
            {'id': stamp, 'runs': [{'stamp': stamp, 'harness': 'test', 'mode': mode}]}), encoding='utf-8')
        (self.log / (stamp + '.running')).write_text(json.dumps(
            {'stamp': stamp, 'conversation': stamp, 'harness': 'test', 'host': socket.gethostname().split('.')[0].lower(),
             'pid': pid, 'started': datetime.datetime.now().isoformat(timespec='seconds')}), encoding='utf-8')

    def stop(self):
        for p in self.procs:
            p.kill()
            p.wait()


def test_a_message_goes_as_a_paste_where_the_harness_declares_it(keys, monkeypatch):
    # 2027-01-02: typed key by key, a "!" switched OpenCode's prompt to its shell; a harness whose task declares
    # console_message: paste gets the text as a bracketed paste (when its console takes VT input), the Enter alone
    calls = []
    monkeypatch.setattr(keys, '_type', lambda pid, text, paste=False: calls.append((text, paste)) or len(text))
    monkeypatch.setattr(keys.time, 'sleep', lambda s: None)
    if os.name == 'nt':
        keys.type_into(1, 'a ! b', enter=True, paste=True)
        keys.type_into(1, 'a ! b', enter=True)
        assert calls == [('a ! b', True), ('\r', False), ('a ! b', False), ('\r', False)]
    assert keys.PASTE_START == '\x1b[200~' and keys.PASTE_END == '\x1b[201~'


def send(cm, **params):
    request = {'category': 'task', 'command': 'run', 'arg1': 'run-ai', 'con': False}
    request.update(params)
    return cm.access(request)


def test_the_run_is_found_by_uid_or_cref_and_never_guessed(cm, plain):
    project = Project(cm)
    try:
        r = send(cm, send='x', to=project.uid)
        assert r['return'] > 0 and 'no live run' in r['error']

        # two live runs: refused, both named; --conversation chooses (a run started with a prompt reads no input:
        # refused too - which shows the one chosen, before anything is typed)
        project.start('20261221-100000', mode='prompt')
        project.start('20261221-110000', mode='prompt')
        r = send(cm, send='x', to=project.uid)
        assert r['return'] > 0 and 'choose one with --conversation' in r['error']
        assert '20261221-100000' in r['error'] and '20261221-110000' in r['error']
        for to in (project.uid, 'tmp::' + project.alias, '{{{tmp::%s,%s}}}' % (project.alias, project.uid), project.cref):
            r = send(cm, send='x', to=to, conversation='20261221-11')
            assert r['return'] > 0 and 'started with a prompt' in r['error'] and '20261221-110000' in r['error'], (to, r)

        # a marker whose process ended is no run
        project.procs[1].kill()
        project.procs[1].wait()
        r = send(cm, send='x', to=project.uid, conversation='20261221-11')
        assert r['return'] > 0 and 'no live run' in r['error']

        # no such project, no text, no --to
        assert 'not found' in send(cm, send='x', to='tmp::no-such-' + project.alias)['error']
        assert 'no artifact of this machine has this UID' in send(cm, send='x', to='f' * 16)['error']
        assert 'no text' in send(cm, send=True, to=project.uid)['error']
        assert '--to' in send(cm, send='x')['error']
    finally:
        project.stop()


READER = r'''
import ctypes, datetime, json, os, socket, sys, time
k32 = ctypes.WinDLL('kernel32')
title = 'cMeta TEST of cmeta-aops: run-ai --send types into this throwaway console - ends by itself in a minute, may be closed'
k32.SetConsoleTitleW(title)
print(title)
log, got = sys.argv[1], sys.argv[2]
hin = k32.GetStdHandle(-10)
k32.SetConsoleMode(hin, 0x0200)                       # VT input, as Claude Code asks
stamp = '20261221-120000'
with open(os.path.join(log, stamp + '.conversation.json'), 'w', encoding='utf-8') as f:
    json.dump({'id': stamp, 'runs': [{'stamp': stamp, 'harness': 'test', 'mode': 'interactive'}]}, f)
marker = os.path.join(log, stamp + '.running')
with open(marker, 'w', encoding='utf-8') as f:
    json.dump({'stamp': stamp, 'conversation': stamp, 'harness': 'test', 'host': socket.gethostname().split('.')[0].lower(),
               'pid': os.getpid(), 'started': datetime.datetime.now().isoformat(timespec='seconds')}, f)
text, end = '', time.monotonic() + 60
try:
    while time.monotonic() < end and '\r' not in text:
        if k32.WaitForSingleObject(hin, 200) != 0:
            continue
        buf = ctypes.create_unicode_buffer(4096)
        n = ctypes.c_ulong()
        k32.ReadConsoleW(hin, buf, 4095, ctypes.byref(n), None)
        text += buf.value[:n.value]
finally:
    os.remove(marker)
    with open(got, 'w', encoding='utf-8') as f:
        f.write(json.dumps(text))
'''


@pytest.mark.skipif(os.name != 'nt', reason='a console of another process is typed into on Windows only')
def test_a_message_reaches_the_console_of_the_run(cm, plain, tmp_path, monkeypatch):
    project = Project(cm)
    reader = tmp_path / 'reader.py'
    reader.write_text(READER, encoding='utf-8')
    got = tmp_path / 'got.json'
    si = subprocess.STARTUPINFO()
    si.dwFlags, si.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 7          # SW_SHOWMINNOACTIVE
    p = subprocess.Popen([sys.executable, str(reader), str(project.log), str(got)], startupinfo=si,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    try:
        # the process that the run's marker names: the reader itself. In a virtual environment on Windows the
        # python that Popen starts is a launcher and the reader is its child, so p.pid is not the reader's
        marker, marked = project.log / '20261221-120000.running', None
        end = time.monotonic() + 20
        while time.monotonic() < end and marked is None:
            try:
                marked = json.loads(marker.read_text(encoding='utf-8'))['pid']
            except (OSError, ValueError, KeyError):
                time.sleep(0.1)
        monkeypatch.setenv('CMETA_AI_RUN', 'project=tmp::sender;conversation=c1;run=c1;harness=claude;host=here')
        r = send(cm, send='hello \u00e4 \u276f', to=project.uid)
        assert r['return'] == 0, r.get('error')
        assert r['conversation'] == '20261221-120000' and r['pid'] == marked
        p.wait(timeout=30)
        text = json.loads(got.read_text(encoding='utf-8'))
        assert '[a message from the AI session of tmp::sender (conversation c1, claude, on here), sent with cxt run-ai --send] hello \u00e4 \u276f' in text
        assert text.endswith('\r')
    finally:
        if p.poll() is None:
            p.kill()
