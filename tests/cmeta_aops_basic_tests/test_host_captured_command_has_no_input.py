"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A command that the host category runs with captured output gets no input. Left to inherit this process's input,
Windows' ssh.exe reads the console of a server or of a terminal, and two of them at once on one console do not end
when their remote commands have ended: each runs to its limit. A page that asks several hosts at once (a lid, what
starts after a restart, a server's stop) makes exactly that of its server's console.

Here this process's input is a pipe that stays open and says nothing - as a console that nobody types into - and a
command that reads its input to the end stands in for ssh: it ends at once only when it was given no input.
"""

import importlib.util
import os
import pathlib
import sys
import time
from types import SimpleNamespace

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

READS_ITS_INPUT = f'"{sys.executable}" -c "import sys; print(len(sys.stdin.read()))"'
WAITS = f'"{sys.executable}" -c "import time; time.sleep(60)"'


@pytest.fixture
def host():
    import cmeta.utils.sys as engine_sys

    spec = importlib.util.spec_from_file_location('host_captured_under_test', REPO_ROOT / 'category/host/api/v1.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    c = module.Category.__new__(module.Category)
    c.calls = []

    def engine_run(cmd, **kw):
        c.calls.append(kw)
        return engine_sys.run(cmd, **kw)

    c.cm = SimpleNamespace(utils=SimpleNamespace(sys=SimpleNamespace(run=engine_run, decode_output=engine_sys.decode_output,
                                                                     no_window_flags=engine_sys.no_window_flags)))
    c.logger = None
    return c


@pytest.fixture
def silent_input():
    """This process's own input for the length of a test: a pipe that stays open and says nothing."""
    r, w = os.pipe()
    try:
        saved = os.dup(0)
    except OSError:
        saved = None                    # this process was started without an input of its own
    os.dup2(r, 0)
    try:
        yield
    finally:
        if saved is None:
            null = os.open(os.devnull, os.O_RDONLY)
            os.dup2(null, 0)
            os.close(null)
        else:
            os.dup2(saved, 0)
            os.close(saved)
        os.close(r)
        os.close(w)


def test_a_captured_command_does_not_wait_for_this_process_input(host, silent_input):
    started = time.monotonic()
    rr = host._run_local(READS_ITS_INPUT, capture=True, timeout=20, con=False)

    assert rr['returncode'] == 0, rr
    assert rr['stdout'].strip() == '0'              # its input was there and empty: the null device
    assert rr['timed_out'] is False
    assert time.monotonic() - started < 15
    assert host.calls == []                         # not through the helper that hands this process's input on


def test_a_command_that_names_its_input_keeps_it(host, silent_input, tmp_path):
    script = tmp_path / 'for-the-host.sh'
    script.write_bytes(b'12345')

    rr = host._run_local(f'{READS_ITS_INPUT} < "{script}"', capture=True, timeout=20, con=False)

    assert rr['returncode'] == 0, rr
    assert rr['stdout'].strip() == '5'              # a script for the host's shell, an archive: still its input


def test_a_captured_command_is_stopped_at_its_limit_and_says_so(host):
    started = time.monotonic()
    rr = host._run_local(WAITS, capture=True, timeout=2, con=False)

    assert rr['timed_out'] is True
    assert rr['returncode'] == -1                   # as the engine's helper says it: callers read both
    assert time.monotonic() - started < 20


def test_a_captured_command_without_a_limit_says_nothing_of_one(host):
    rr = host._run_local(f'"{sys.executable}" -c "print(7)"', capture=True, con=False)

    assert rr['returncode'] == 0 and rr['stdout'].strip() == '7'
    assert 'timed_out' not in rr


def test_a_command_at_the_terminal_keeps_this_process_input(host):
    # not captured: a person may be at the terminal (cx host run <host> "<command>"), so nothing changes there
    rr = host._run_local(f'"{sys.executable}" -c "pass"', capture=False, timeout=20, con=False)

    assert rr['returncode'] == 0
    assert len(host.calls) == 1 and host.calls[0]['capture_output'] is False
