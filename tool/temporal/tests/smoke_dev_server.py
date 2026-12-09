"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A smoke test of the Temporal CLI set up by cMeta: a development server of its own on free ports (no UI), a namespace
listed and a workflow list asked of it, then the server stopped. Prints what each step answered.
    python -I smoke_dev_server.py <the temporal binary, or: temporal> <a folder for its database>
"""

import json
import os
import socket
import subprocess
import sys
import time


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def tool_path(name_or_path):
    """A path as it is; else the tool of that name as cMeta sets it up here (cx tool setup <name> -q -j: its path)."""
    if os.path.isfile(name_or_path):
        return name_or_path
    p = subprocess.run(['cx', 'tool', 'setup', name_or_path, '-q', '-j'], capture_output = True, text = True,
                       stdin = subprocess.DEVNULL, shell = os.name == 'nt')
    text = p.stdout
    start = text.rfind('\n{')
    path = json.loads(text[start + 1:] if start >= 0 else text).get('path')
    if not path or not os.path.isfile(path):
        raise SystemExit('cx tool setup %s gave no path (exit %d)' % (name_or_path, p.returncode))
    return path


def main(exe, folder):
    exe = tool_path(exe)
    os.makedirs(folder, exist_ok = True)
    port = free_port()
    db = os.path.join(folder, 'temporal-dev.db')
    server = subprocess.Popen([exe, 'server', 'start-dev', '--headless', '--ip', '127.0.0.1', '--port', str(port),
                               '--db-filename', db, '--log-level', 'error'],
                              stdout = subprocess.PIPE, stderr = subprocess.STDOUT, stdin = subprocess.DEVNULL)
    address = '127.0.0.1:%d' % port
    try:
        t0 = time.monotonic()
        while time.monotonic() - t0 < 60:
            try:
                socket.create_connection(('127.0.0.1', port), timeout = 1).close()
                break
            except OSError:
                time.sleep(0.5)
        print('server on %s after %.1f s' % (address, time.monotonic() - t0))
        for words in (['operator', 'namespace', 'list'], ['workflow', 'list'], ['workflow', 'count']):
            p = subprocess.run([exe] + words + ['--address', address], capture_output = True, text = True, timeout = 60)
            out = (p.stdout + p.stderr).strip().splitlines()
            print('%s -> exit %d; %s' % (' '.join(words), p.returncode, ' | '.join(out[:4]) or '(nothing)'))
            if p.returncode != 0:
                return 1
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout = 20)
        except subprocess.TimeoutExpired:
            server.kill()
        print('server stopped (exit %s); database %s (%d bytes)' % (server.returncode, db,
                                                                     os.path.getsize(db) if os.path.isfile(db) else 0))


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
