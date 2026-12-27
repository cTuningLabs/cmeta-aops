"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The POSIX probe of a host (category/host/files/probe.sh): a tool that is not installed is "-", never the shell's
"command not found"; a Docker daemon the login may not use is "(no access)", not "(daemon down)".
"""

import os
import shutil
import subprocess
import sys

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PROBE = os.path.join(REPO, 'category', 'host', 'files', 'probe.sh')


def probe_text():
    with open(PROBE, encoding = 'utf-8') as f:
        return f.read()


def test_the_basic_tools_are_asked_through_one_helper():
    text = probe_text()
    assert 'ver() { if command -v "$1" >/dev/null 2>&1; then "$1" --version 2>&1 | head -1; else echo "-"; fi; }' in text
    for tool in ('python3', 'uv', 'git'):
        assert '$(ver %s)' % tool in text
        assert '$(%s --version 2>&1' % tool not in text


def test_a_docker_socket_the_login_may_not_use_is_said():
    text = probe_text()
    assert '[ -S /var/run/docker.sock ] && [ ! -w /var/run/docker.sock ]; then echo "docker=$DV (no access)"' in text
    assert 'echo "docker=$DV (daemon down)"' in text


@pytest.mark.skipif(os.name != 'posix' or not shutil.which('sh'), reason = 'a POSIX sh')
def test_a_missing_tool_is_a_dash(tmp_path):
    text = probe_text()
    helper = [line for line in text.splitlines() if line.startswith('ver() {')][0]
    fake = tmp_path / 'bin'
    fake.mkdir()
    (fake / 'here-tool').write_text('#!/bin/sh\necho "here-tool 1.2.3"\n')
    os.chmod(fake / 'here-tool', 0o755)
    script = helper + '\necho "a=$(ver here-tool)"\necho "b=$(ver no-such-tool-of-cmeta)"\n'
    out = subprocess.run(['sh', '-c', script], env = dict(os.environ, PATH = str(fake) + os.pathsep + '/usr/bin:/bin'),
                         stdout = subprocess.PIPE, stderr = subprocess.STDOUT, stdin = subprocess.DEVNULL).stdout.decode()
    assert out.splitlines() == ['a=here-tool 1.2.3', 'b=-']
