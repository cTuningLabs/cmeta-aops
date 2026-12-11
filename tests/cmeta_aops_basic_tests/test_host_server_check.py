"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The check of the servers a host's projects declare (projects: <name>: server: url), as the host runs it: its
ordinary Python reads the code from its input and prints one line of JSON. Local servers stand in for the
projects' servers. A server that answers over https with a certificate of its own names that certificate
(server: ca): the check then trusts that file, and nothing else, for that server.
"""

import http.server
import importlib.util
import json
import os
import pathlib
import shutil
import socket
import ssl
import subprocess
import sys
import threading

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def module():
    spec = importlib.util.spec_from_file_location('host_server_check_under_test', REPO_ROOT / 'category/host/api/v1.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def serve(code, tls=None):
    """A local server answering `code` to every request, over https when `tls` is (certificate file, key file);
    returns (url, shutdown)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(code)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'ok')

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    if tls:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls[0], tls[1])
        srv.socket = context.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return ('https' if tls else 'http') + f'://127.0.0.1:{srv.server_port}/healthz', srv.shutdown


def run_check(module, servers, home=None):
    """The check as a host runs it: the code on the input of a fresh Python, the last line of its output read."""
    env = dict(os.environ)
    if home:
        env.update(HOME=str(home), USERPROFILE=str(home))
    done = subprocess.run([sys.executable, '-'], input=module.project_check_code(servers, 5), capture_output=True,
                          text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def openssl():
    """The openssl program that makes the test's certificates: the one on the PATH, else the one Git for Windows
    carries beside its git."""
    found = shutil.which('openssl')
    git = shutil.which('git')
    if not found and git and os.name == 'nt':
        for root in pathlib.Path(git).resolve().parents[1:3]:
            for rel in ('usr/bin/openssl.exe', 'mingw64/bin/openssl.exe'):
                if not found and (root / rel).is_file():
                    found = str(root / rel)
    return found


def certificate(folder, name):
    """A certificate of its own for 127.0.0.1, with its key, in `folder`: (certificate file, key file)."""
    program = openssl()
    if not program:
        pytest.skip('no openssl program on this machine to make a certificate for the test')
    config = folder / (name + '.cnf')
    config.write_text('[req]\ndistinguished_name = dn\nx509_extensions = v3\nprompt = no\n\n'
                      '[dn]\nCN = ' + name + '\n\n[v3]\nsubjectAltName = IP:127.0.0.1\n', encoding='utf-8')
    cert, key = folder / (name + '.crt'), folder / (name + '.key')
    done = subprocess.run([program, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-config', str(config),
                           '-keyout', str(key), '-out', str(cert)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=120)
    assert done.returncode == 0 and cert.is_file() and key.is_file(), done.stderr
    return str(cert), str(key)


def test_the_check_as_a_host_runs_it(module):
    ok, stop_ok = serve(200)
    gate, stop_gate = serve(401)
    bad, stop_bad = serve(503)
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    dead = f'http://127.0.0.1:{s.getsockname()[1]}/'
    s.close()
    try:
        got = run_check(module, {'site': {'url': ok}, 'gate': {'url': gate, 'expected_status': [200, 401]},
                                 'one-code': {'url': gate, 'expected_status': 401}, 'refused': {'url': gate},
                                 'bad': {'url': bad}, 'dead': {'url': dead}, 'bare': {}})
    finally:
        stop_ok(); stop_gate(); stop_bad()
    assert {name: r['status'] for name, r in got.items()} == {
        'site': 'up', 'gate': 'up', 'one-code': 'up', 'refused': 'unhealthy', 'bad': 'unhealthy', 'dead': 'down',
        'bare': 'not configured'}
    assert got['site']['http_status'] == 200 and got['site']['url'] == ok and got['site']['checked_at']
    assert got['bad']['http_status'] == 503 and 'http_status' not in got['dead']


def test_a_server_with_a_certificate_of_its_own_names_it(module, tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    own = certificate(home, 'site')
    other = certificate(tmp_path, 'another-site')
    (tmp_path / 'not-a-certificate.crt').write_text('this is not a certificate\n', encoding='utf-8')
    url, stop = serve(200, tls=own)
    try:
        got = run_check(module, {
            'named': {'url': url, 'ca': own[0]},
            'under-home': {'url': url, 'ca': '~/site.crt'},
            # as before: a certificate that no authority of the machine signed is not trusted
            'not-named': {'url': url},
            # ... and the named file is all that is trusted: another certificate does not open this server
            'another': {'url': url, 'ca': other[0]},
            'missing': {'url': url, 'ca': str(tmp_path / 'no-such-file.crt')},
            'not-one': {'url': url, 'ca': str(tmp_path / 'not-a-certificate.crt')},
        }, home=home)
    finally:
        stop()
    assert {name: r['status'] for name, r in got.items()} == {
        'named': 'up', 'under-home': 'up', 'not-named': 'down', 'another': 'down', 'missing': 'ca file unreadable',
        'not-one': 'ca file unreadable'}
    assert got['named']['http_status'] == 200 and 'http_status' not in got['missing']


def test_a_plain_server_is_not_changed_by_a_named_certificate(module, tmp_path):
    """`ca` is for https: a server that answers over http is checked as it was, and the file is not read."""
    url, stop = serve(200)
    try:
        got = run_check(module, {'site': {'url': url, 'ca': str(tmp_path / 'no-such-file.crt')}})
    finally:
        stop()
    assert got['site']['status'] == 'up' and got['site']['http_status'] == 200
