"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A smoke test of the Redfish emulator of the tool sushy-tools (its fake driver: machines that exist only in its
configuration): the emulator on a free port with its state in a folder given, the systems listed, one powered on
through Redfish's reset action and read back, then the emulator stopped.
    python -I smoke_fake_machines.py <sushy-emulator, or: sushy-tools> <a folder for its configuration and state>

Linux and macOS: sushy-emulator 2.2.0 does not start on Windows (it sets a handler for SIGCHLD, which Windows has not).
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def ask(url, body = None):
    req = urllib.request.Request(url, data = json.dumps(body).encode() if body is not None else None,
                                 headers = {'Content-Type': 'application/json'}, method = 'POST' if body is not None else 'GET')
    with urllib.request.urlopen(req, timeout = 10) as r:
        text = r.read().decode()
        return r.status, (json.loads(text) if text.strip() else {})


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
    os.makedirs(os.path.join(folder, 'state'), exist_ok = True)
    conf = os.path.join(folder, 'emulator.conf')
    with open(conf, 'w', encoding = 'utf-8') as f:
        f.write('SUSHY_EMULATOR_STATE_DIR = %r\n' % os.path.join(folder, 'state'))
        f.write("SUSHY_EMULATOR_FAKE_DRIVER = True\n")
    port = free_port()
    base = 'http://127.0.0.1:%d/redfish/v1' % port
    log = open(os.path.join(folder, 'emulator.log'), 'w', encoding = 'utf-8')
    server = subprocess.Popen([exe, '--config', conf, '--fake', '-i', '127.0.0.1', '-p', str(port)],
                              stdout = log, stderr = subprocess.STDOUT, stdin = subprocess.DEVNULL)
    try:
        t0 = time.monotonic()
        while True:
            try:
                status, root = ask(base)
                break
            except OSError:
                if time.monotonic() - t0 > 60 or server.poll() is not None:
                    print('the emulator did not answer (exit %s); see %s' % (server.poll(), log.name))
                    return 1
                time.sleep(0.5)
        print('Redfish %s answers after %.1f s: RedfishVersion %s' % (base, time.monotonic() - t0, root.get('RedfishVersion')))
        _, systems = ask(base + '/Systems')
        members = [m['@odata.id'] for m in systems.get('Members', [])]
        print('systems: %d - %s' % (len(members), ', '.join(members[:3])))
        one = 'http://127.0.0.1:%d%s' % (port, members[0])
        _, before = ask(one)
        status, _ = ask(one + '/Actions/ComputerSystem.Reset', {'ResetType': 'On'})
        # the fake driver applies a power action 1 to 11 s later, as hardware would ("hardware actions are not immediate")
        t1 = time.monotonic()
        while True:
            _, after = ask(one)
            if after.get('PowerState') == 'On' or time.monotonic() - t1 > 20:
                break
            time.sleep(1)
        print('%s: power %s -> reset On (HTTP %d) -> power %s after %.0f s' % (
            before.get('Name'), before.get('PowerState'), status, after.get('PowerState'), time.monotonic() - t1))
        return 0 if after.get('PowerState') == 'On' else 1
    finally:
        server.terminate()
        try:
            server.wait(timeout = 20)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()
        print('emulator stopped')


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
