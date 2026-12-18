"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

"cx host status" checks a project's public URLs from this machine (projects: <name>: server: public), beside the
server check that runs on the host: works (HTTP 2xx or 3xx, a redirect not followed), http <code>, timeout,
unreachable; a server.url that is not a local address counts as public. Local HTTP servers stand in for the sites.
Since 2026-12-18 each result keeps the seconds it took: slow beside works, the limit beside timeout.
"""

import http.server
import importlib.util
import pathlib
import socket
import threading
import time
from types import SimpleNamespace

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def module():
    spec = importlib.util.spec_from_file_location('host_public_under_test', REPO_ROOT / 'category/host/api/v1.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def host(module):
    c = module.Category.__new__(module.Category)
    c.cm = SimpleNamespace(error=lambda s: {'return': 1, 'error': s}, catch_error=lambda r: r['return'] > 0)
    return c


def serve(code, location=None, delay=0):
    """A local HTTP server answering `code` to every request, `delay` seconds late; returns (url, shutdown)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(delay)
            self.send_response(code)
            if location:
                self.send_header('Location', location)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'ok')

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)   # a late answer never holds the shutdown
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{srv.server_port}/healthz', srv.shutdown


def test_which_urls_are_public(module):
    public = module.Category._public_urls
    assert public({'url': 'http://127.0.0.1:8338/healthz'}) == []
    assert public({'url': 'http://localhost:8004/'}) == []
    assert public({'url': 'http://100.79.25.50:8338/'}) == []                       # Tailscale: private
    assert public({'url': 'http://vm.internal:8338/'}) == []
    assert public({'url': 'https://adapt-workshop.org/'}) == ['https://adapt-workshop.org/']
    assert public({'url': 'http://127.0.0.1:8338/healthz', 'public': 'https://a.example/healthz'}) == ['https://a.example/healthz']
    assert public({'url': 'http://127.0.0.1:1/', 'public': ['https://a.example/', 'https://b.example/']}) == ['https://a.example/', 'https://b.example/']
    assert public({}) == []


def test_public_status_of_every_kind(host):
    ok, stop_ok = serve(200)
    moved, stop_moved = serve(303, 'http://127.0.0.1:1/login')
    bad, stop_bad = serve(503)
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    dead = f'http://127.0.0.1:{s.getsockname()[1]}/'
    s.close()
    h = {'alias': 'vm', 'type': 'ssh', 'desc': {'projects': {'site': {'server': {'url': 'http://127.0.0.1:8338/healthz',
                                                                                  'public': [ok, moved, bad, dead]}},
                                                             'bare': {}}}, 'state': {}}
    try:
        host._public_status_all([h], timeout=2)
    finally:
        stop_ok(); stop_moved(); stop_bad()
    results = {r['url']: r for r in h['public_status']['site']}
    assert results[ok]['status'] == 'works' and results[ok]['http_status'] == 200
    assert results[moved]['status'] == 'works' and results[moved]['http_status'] == 303      # the sign-in redirect, not followed
    assert results[bad]['status'] == 'http 503'
    assert results[dead]['status'] in ('unreachable', 'timeout')
    assert 'bare' not in h['public_status']
    rows = host._project_rows(h)
    assert [r['alias'] for r in rows] == ['site', 'bare'] and len(rows[0]['public']) == 4 and rows[1]['public'] == []
    details = host._project_details([h], ['HOST', 'TYPE', 'OS', 'STATUS', 'ADDRESS'])['vm']
    lines = [r for r in details if r.get('type') == 'web']
    assert len(lines) == 4 and lines[0]['alias'].startswith('      127.0.0.1:') and lines[0]['status'] == 'works'
    assert lines[2]['status'] == 'http 503' and lines[2]['extra'] == '(HTTP 503)'


def test_a_late_answer_works_and_says_it_is_slow(host):
    """A site that answers, but late (a busy server, a front server waiting for a stuck backend), still works - and
    says how late: the page shows it yellow, not red, and the table says the seconds."""
    fast, stop_fast = serve(200)
    late, stop_late = serve(200, delay=1.0)
    h = {'alias': 'vm', 'type': 'ssh', 'desc': {'projects': {'site': {'server': {'public': [fast, late]}}}}, 'state': {}}
    try:
        host._public_status_all([h], timeout=5, slow=0.5)
    finally:
        stop_fast(); stop_late()
    results = {r['url']: r for r in h['public_status']['site']}
    assert results[fast]['status'] == 'works' and 'slow' not in results[fast] and results[fast]['seconds'] < 0.5
    assert results[late]['status'] == 'works' and results[late]['slow'] is True and results[late]['seconds'] >= 1.0
    assert 'limit' not in results[late]
    lines = [r for r in host._project_details([h], ['HOST', 'TYPE', 'OS', 'STATUS', 'ADDRESS'])['vm'] if r.get('type') == 'web']
    assert lines[0]['extra'] == '(HTTP 200)'
    assert lines[1]['status'] == 'works' and lines[1]['extra'] == '(HTTP 200, slow: %s s)' % results[late]['seconds']


def test_no_answer_within_the_limit_says_the_limit(host):
    """A timeout says how long it waited, so a red line on the page reads "no answer within 1 s", not a bare word."""
    silent, stop_silent = serve(200, delay=3)
    h = {'alias': 'vm', 'type': 'ssh', 'desc': {'projects': {'site': {'server': {'public': [silent]}}}}, 'state': {}}
    try:
        host._public_status_all([h], timeout=1)
    finally:
        stop_silent()
    result = h['public_status']['site'][0]
    assert result['status'] == 'timeout' and result['limit'] == 1 and 'slow' not in result
    assert 1.0 <= result['seconds'] < 3
    lines = [r for r in host._project_details([h], ['HOST', 'TYPE', 'OS', 'STATUS', 'ADDRESS'])['vm'] if r.get('type') == 'web']
    assert (lines[0]['status'], lines[0]['extra']) == ('timeout', '(no answer within 1 s)')


def test_status_checks_the_public_urls_beside_the_hosts_with_their_own_limit(module, host):
    """cx host status: the public URLs are checked while the hosts are, with --public_timeout (10 s unless said);
    their longer limit adds no time to the whole check."""
    h = {'alias': 'vm', 'type': 'ssh', 'desc': {'projects': {}}, 'state': {}}
    seen = {}

    def hosts_checked(ctx, hosts, **kwargs):
        time.sleep(0.8)
        hosts[0]['status'] = 'up'

    def public_checked(hosts, timeout=None):
        seen['timeout'] = timeout
        time.sleep(0.8)
        hosts[0]['public_status'] = {'site': [{'url': 'https://example.org/', 'status': 'works'}]}

    host._select = lambda ctx, *args, **kwargs: {'return': 0, 'hosts': [h]}
    host._status_all = hosts_checked
    host._project_status_all = lambda ctx, hosts, **kwargs: time.sleep(0.8)
    host._public_status_all = public_checked
    host._row = lambda h, status: {'public': h.get('public_status')}
    ctx = {'control': {'con': False}}

    started = time.monotonic()
    r = host.status_(ctx)
    took = time.monotonic() - started
    assert r['return'] == 0 and r['hosts'] == [{'public': {'site': [{'url': 'https://example.org/', 'status': 'works'}]}}]
    assert seen['timeout'] == module.DEFAULT_PUBLIC_TIMEOUT == 10
    assert took < 2.2                     # 0.8 + 0.8 with the public check beside them; one after the other: 2.4

    host.status_(ctx, public_timeout=30)
    assert seen['timeout'] == 30


def test_a_site_behind_a_sign_in_says_which_answer_is_right(host):
    """A sign-in proxy answers 401 to a request without a sign-in: declared, that answer is the site at work."""
    guarded, stop_guarded = serve(401)
    opened, stop_opened = serve(200)

    def status_of(server):
        h = {'alias': 'vm', 'type': 'ssh', 'desc': {'projects': {'site': {'server': server}}}, 'state': {}}
        host._public_status_all([h], timeout=2)
        return h, [(r['status'], r.get('http_status')) for r in h['public_status']['site']]

    try:
        # not declared: as before, only 2xx and 3xx work
        assert status_of({'public': [guarded, opened]})[1] == [('http 401', 401), ('works', 200)]

        # declared, as a list or as one status: that answer works, and its status stays in the row
        h, both = status_of({'public': [guarded, opened], 'public_expected_status': [401]})
        assert both == [('works', 401), ('http 200', 200)]         # ... and only that one: the guard gone is said
        assert status_of({'public': [guarded], 'public_expected_status': 401})[1] == [('works', 401)]
        assert status_of({'public': [guarded, opened], 'public_expected_status': [200, 401]})[1] == [('works', 401), ('works', 200)]

        # the status of the check on the host is another key: it says nothing about the public address
        assert status_of({'public': [guarded], 'expected_status': [401]})[1] == [('http 401', 401)]

        # the table of "cx host status": works, with the answer beside it
        lines = [r for r in host._project_details([h], ['HOST', 'TYPE', 'OS', 'STATUS', 'ADDRESS'])['vm'] if r.get('type') == 'web']
        assert (lines[0]['status'], lines[0]['extra']) == ('works', '(HTTP 401)')
    finally:
        stop_guarded(); stop_opened()


def test_a_public_url_is_named_by_its_host_and_the_folders_before_its_file(module):
    """Three URLs of one site are three names in the table, not three times the host."""
    names = {'https://example.org/': 'example.org',
             'https://example.org/wiki/index.php/Main_Page': 'example.org/wiki',
             'https://example.org/cm/wiki/index.php?title=Main_Page': 'example.org/cm/wiki',
             'https://example.org/repo/': 'example.org/repo',
             'https://example.org/cm/repo/': 'example.org/cm/repo',
             'https://example.org/healthz': 'example.org',
             'http://127.0.0.1:8338/play/': '127.0.0.1:8338/play',
             'not a url': 'not a url'}
    assert {url: module.site_label(url) for url in names} == names


def test_a_retired_host_is_not_checked(host):
    h = {'alias': 'old', 'type': 'ssh', 'desc': {'retired': True, 'projects': {'site': {'server': {'public': ['http://127.0.0.1:1/']}}}}, 'state': {}}
    host._public_status_all([h], timeout=1)
    assert h['public_status'] == {}
