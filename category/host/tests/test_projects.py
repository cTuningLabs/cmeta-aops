"""Project isolation, readiness checks, and preservation of global probe observations."""
import contextlib
import copy
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

import yaml

spec = importlib.util.spec_from_file_location('host_projects_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Projects(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat.path = str(Path(__file__).parents[1])
        self.cat.logger = None
        self.cat.cm = types.SimpleNamespace(error=lambda error: {'return': 1, 'error': error})
        self.cat.cm.utils = types.SimpleNamespace(files=types.SimpleNamespace(safe_write_file=self.write))
        self.cat._read_yaml = lambda path: yaml.safe_load(Path(path).read_text()) if Path(path).exists() else {}
        self.host = {'alias': 'vm', 'path': str(self.path), 'type': 'ssh', 'status': 'up',
                     'machine': 'machine', 'state': {'cmeta_version': 'global', 'projects': {'other': {'repos': {'keep': {}}}}},
                     'desc': {'access': {'shell': 'bash -l'}, 'cmeta': {'home': '/global', 'install': 'uv-tool'},
                              'sync': {'repos_path': '/global/repos', 'repos': ['global-only']},
                              'projects': {'web': {'path': '/apps/web', 'venv': '/apps/web/.venv',
                                                   'cmeta': {'home': '/apps/web/CMR', 'install': 'pip'},
                                                   'server': {'url': 'http://127.0.0.1:1/'}}}}}

    def write(self, path, value, **kwargs):
        Path(path).write_text(yaml.safe_dump(value))
        return {'return': 0}

    def test_selection_isolates_global_configuration_and_cache(self):
        before = copy.deepcopy(self.host)
        selected = self.cat._project_host(self.host, 'web')['host']
        self.assertEqual(selected['desc']['cmeta']['home'], '/apps/web/CMR')
        self.assertNotIn('upgrade', selected['desc']['cmeta'])
        self.assertEqual(selected['desc']['sync'], {})
        selected['desc']['access']['user'] = 'changed'
        self.assertEqual(self.host, before)
        self.assertGreater(self.cat._project_host(self.host, 'missing')['return'], 0)

    def test_project_upgrade_rejects_host_wide_actions_before_selection(self):
        for option in ('restart', 'system', 'firmware'):
            result = self.cat.upgrade_({}, project='web', **{option: True})
            self.assertGreater(result['return'], 0)
            self.assertIn('whole host', result['error'])

    def test_fleet_selection_ignores_migration_stubs(self):
        real = {'cmeta': {}, 'path': '/real'}
        stub = {'cmeta': {'migrated_to': 'vm,1234'}, 'path': '/stub'}
        self.cat._prepare_input_from_ctx = lambda ctx, **kwargs: {}
        self.cat.cm.access = lambda params: {'return': 0, 'artifacts': [stub, real]}
        self.cat._load_host = mock.Mock(return_value=self.host)
        result = self.cat._select({})
        self.assertEqual(result['hosts'], [self.host])
        self.cat._load_host.assert_called_once_with(real)

    @unittest.skipIf(os.name == 'nt', 'POSIX shell integration runs on the Linux host')
    def test_shell_context_handles_spaces_and_never_falls_back_on_setup_failure(self):
        root = self.path / "project's app"
        bindir = root / '.venv/bin'
        bindir.mkdir(parents=True)
        cx = bindir / 'cx'
        cx.write_text('#!/bin/sh\nprintf "project:%s:%s\\n" "$CMETA_HOME" "$PWD"\n')
        cx.chmod(0o700)
        (bindir / 'activate').write_text('export VIRTUAL_ENV=' + module.shlex.quote(str(root / '.venv')) + '\n'
                                        'export PATH=' + module.shlex.quote(str(bindir)) + ':"$PATH"\n')
        project = self.host['desc']['projects']['web']
        project.update(path=str(root), venv=str(root / '.venv'), cmeta={'home': str(root / 'CMR')})
        selected = self.cat._project_host(self.host, 'web')['host']
        command = self.cat._project_command(selected, 'cx; pwd')
        result = subprocess.run(['bash', '-c', command], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertIn(f'project:{root}/CMR:{root}', result.stdout.decode())
        selected['project_desc']['venv'] = str(root / 'missing')
        marker = self.path / 'must-not-exist'
        command = self.cat._project_command(selected, 'true; touch ' + module.shlex.quote(str(marker)))
        result = subprocess.run(['bash', '-c', command], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(marker.exists())

    def test_project_probe_preserves_global_and_other_projects(self):
        self.write(self.path / 'state.yaml', self.host['state'])
        selected = self.cat._project_host(self.host, 'web')['host']
        self.cat._cmd_stdin = lambda *args: {'return': 0, 'cmd': 'probe'}
        self.cat._run_local = lambda *args, **kwargs: {'returncode': 0, 'stdout': 'hostname=vm\ncmeta_version=project\ncmeta_home=/apps/web/CMR\n'}
        self.cat._project_status_all = lambda ctx, hosts: hosts[0].update(project_status={'web': {'status': 'down'}})
        result = self.cat._probe_one({}, selected, 5, False)
        saved = self.cat._read_yaml(self.path / 'state.yaml')
        self.assertEqual(result['return'], 0)
        self.assertEqual(saved['cmeta_version'], 'global')
        self.assertEqual(saved['projects']['other']['repos'], {'keep': {}})
        self.assertEqual(saved['projects']['web']['cmeta_version'], 'project')
        self.assertEqual(saved['projects']['web']['server']['status'], 'down')
        self.cat._probe_one({}, self.host, 5, False)
        saved = self.cat._read_yaml(self.path / 'state.yaml')
        self.assertIn('web', saved['projects'])

        # a project the host no longer declares leaves state.yaml at its next probe (72c644c)
        self.assertNotIn('other', saved['projects'])

    @unittest.skipIf(os.name == 'nt', 'POSIX shell integration runs on the Linux host')
    def test_global_cx_on_the_host_ignores_an_activated_project(self):
        global_bin = self.path / 'global/bin'
        project_bin = self.path / 'project/bin'
        global_bin.mkdir(parents=True)
        project_bin.mkdir(parents=True)
        for directory, label in ((global_bin, 'global'), (project_bin, 'project')):
            cx = directory / 'cx'
            cx.write_text(f'#!/bin/sh\nprintf "{label}:%s\\n" "$CMETA_HOME"\n')
            cx.chmod(0o700)
        self.host['state']['cx'] = str(global_bin / 'cx')
        with mock.patch.dict(os.environ, {'VIRTUAL_ENV': str(project_bin.parent),
                                         'CMETA_HOME': '/project',
                                         'PATH': str(project_bin) + ':' + os.environ['PATH']}):
            command = self.cat._global_command_here(self.host, 'cx')
            result = subprocess.run(['bash', '-c', command], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stdout.decode().strip(), 'global:/global')

    def test_http_readiness_uses_local_responses_without_following_redirects(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(500 if self.path == '/error' else 302)
                self.send_header('Location', 'http://127.0.0.1:1/not-the-project')
                self.end_headers()
            def log_message(self, *args): pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}'
        base = copy.deepcopy(self.host['desc']['projects']['web'])
        self.host['desc']['projects'] = {
            name: dict(base, server={'url': address})
            for name, address in {'redirect': url, 'error': url + '/error', 'refused': 'http://127.0.0.1:1/'}.items()}

        def temp_script(script, suffix='.sh'):
            path = self.path / ('status' + suffix)
            path.write_text(script)
            return {'return': 0, 'path': str(path)}
        self.cat._temp_script = temp_script
        self.cat._cmd_stdin = lambda ctx, host, path: {'return': 0, 'cmd': path}
        def local(path, **kwargs):
            # Run the exact Python payload locally, without requiring bash on Windows.
            code = Path(path).read_text().split('\n', 1)[1].rsplit('CMETA_PROJECT_STATUS', 1)[0]
            result = subprocess.run([sys.executable, '-c', code], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
            return {'returncode': result.returncode, 'stdout': result.stdout.decode(), 'stderr': result.stderr.decode()}
        self.cat._run_local = local
        self.cat._project_status_all({}, [self.host], timeout=1, cmd_timeout=5)
        status = self.host['project_status']
        self.assertEqual(status['redirect']['status'], 'up')
        self.assertEqual(status['redirect']['http_status'], 302)
        self.assertEqual(status['error']['status'], 'unhealthy')
        self.assertIn(status['refused']['status'], ('down', 'timeout'))
        self.host['status'] = 'down'
        self.cat._run_local = lambda *args, **kwargs: self.fail('must not query an unreachable host')
        self.cat._project_status_all({}, [self.host])
        self.assertEqual(self.host['project_status']['redirect']['status'], 'host down')

    def test_child_rows_keep_host_status_and_requested_indentation(self):
        self.host['project_status'] = {'web': {'status': 'down', 'url': 'http://127.0.0.1:1/'}}
        row = self.cat._row(self.host, True)
        self.assertEqual(row['status'], 'up')
        self.assertEqual(row['projects'][0]['status'], 'down')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.cat._print_table(['HOST', 'STATUS'], [row], projects=self.cat._project_details([self.host], ['HOST', 'STATUS']))
        # the project row under its host: indented, with its own status in the STATUS column
        self.assertTrue(any(line.startswith('  * web') and 'down' in line for line in output.getvalue().splitlines()),
                        output.getvalue())

    def test_a_quoted_command_for_a_local_wsl_or_docker_host_travels_as_a_script(self):
        """On Windows a command for wsl.exe / docker exec is one argument that cmd.exe parses: with a double
        quote in it, it goes to the host's shell on stdin instead (the route ssh hosts already take)."""
        scripts = []
        self.cat._temp_script = lambda cmd: (scripts.append(cmd), {'return': 0, 'path': 'script.sh'})[1]
        self.cat._cmd_stdin = lambda ctx, host, path: {'return': 0, 'cmd': 'stdin < ' + path, 'here': False}
        # the engine's program comes from its cMeta tool (test_open_ssh_features_host_rows checks that); here only the route
        self.cat._engine_word = lambda ctx, h: 'docker'
        hosts = {'wsl': {'alias': 'w', 'type': 'wsl', 'status': 'up', 'desc': {'access': {'distro': 'ubuntu', 'shell': 'bash -l'}}},
                 'docker': {'alias': 'd', 'type': 'docker', 'status': 'up', 'desc': {'access': {'container': 'box', 'shell': 'bash -l'}}}}
        quoted = 'E=$(sed -n "s/x/y/p" f | head -1); uv tool install "cmeta${E:+[$E]}"'
        with mock.patch.object(module.os, 'name', 'nt'):
            for kind, host in hosts.items():
                scripts.clear()
                self.assertEqual(self.cat._cmd_run({}, host, quoted)['cmd'], 'stdin < script.sh', kind)
                self.assertEqual(scripts, [quoted], kind)
                # a plain command still rides on the command line; so do an interactive one and a raw one on stdin
                plain = self.cat._cmd_run({}, host, 'uv tool upgrade cmeta')['cmd']
                self.assertTrue(plain.endswith('bash -l -c "uv tool upgrade cmeta"'), plain)
                self.assertNotIn('stdin', self.cat._cmd_run({}, host, 'echo "x"', interactive=True)['cmd'])
                self.assertNotIn('stdin <', self.cat._cmd_run({}, host, 'sh -s "x"', raw=True, stdin=True)['cmd'])
                self.assertEqual(len(scripts), 1, kind)
        # on a POSIX machine the command is one argument of the local process, single-quoted: no script
        with mock.patch.object(module.os, 'name', 'posix'):
            scripts.clear()
            self.assertIn("-c '", self.cat._cmd_run({}, hosts['docker'], quoted)['cmd'])
            self.assertEqual(scripts, [])

    # After a restart: the declared projects are waited for (2026-10-29: a site's backend failed at every start
    # after a reboot while the detached launcher returned 0)

    def stub_checks(self, rounds):
        """Each round of the wait sees the next (server status, public URL status) of rounds; the last one repeats."""
        calls = []
        self.host['desc']['projects']['web']['server']['public'] = ['https://example.org/repo/']
        def now():
            return rounds[min(len(calls), len(rounds)) - 1]
        def project_status(ctx, hosts):
            calls.append(1)
            hosts[0]['project_status'] = {'web': {'status': now()[0], 'url': 'http://127.0.0.1:1/'}}
        def public_status(hosts):
            hosts[0]['public_status'] = {'web': [{'url': 'https://example.org/repo/', 'status': now()[1]}]}
        self.cat._project_status_all = project_status
        self.cat._public_status_all = public_status
        return calls

    def test_wait_projects_waits_until_server_and_public_urls_answer(self):
        calls = self.stub_checks([('down', 'unreachable'), ('up', 'http 502'), ('up', 'works')])
        with mock.patch.object(module.time, 'sleep') as sleep:
            self.assertEqual(self.cat._wait_projects({}, self.host, False, 300), [])
        self.assertEqual((len(calls), sleep.call_count), (3, 2))

    def test_wait_projects_reports_what_still_fails_when_the_time_is_up(self):
        calls = self.stub_checks([('up', 'http 502')])
        clock = iter(range(0, 10000, 100))
        with mock.patch.object(module.time, 'sleep'), mock.patch.object(module.time, 'monotonic', lambda: next(clock)):
            self.assertEqual(self.cat._wait_projects({}, self.host, False, 300), ['web'])
        self.assertEqual(len(calls), 3)
        # a project without a server URL is not a failure; neither is a retired one
        self.stub_checks([('not configured', 'works')])
        self.assertEqual(self.cat._wait_projects({}, self.host, False, 0), [])

    def restart(self, before=('up', 'works'), stub_wait=True, **kwargs):
        """A restart of the host whose project answers `before` (server, public URL) just before it; the wait after
        it is stubbed (it fails 'web') unless stub_wait is False."""
        self.host['desc']['commands'] = {'after_restart': ['sh ~/_start.sh &']}
        self.stub_checks([before])
        stamps = iter(['boot-1', 'boot-2'])
        self.cat.cm.catch_error = lambda r: r.get('return', 0) > 0
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.host}
        self.cat._status = lambda ctx, h, *a, **k: 'up'
        self.cat._shell = lambda h: 'bash -l'
        self.cat._cmd_run = lambda ctx, h, cmd, **k: {'return': 0, 'cmd': 'ssh vm ' + cmd}
        self.cat._run_local = lambda cmd, **k: {'returncode': 255 if 'shutdown' in cmd else 0}
        self.cat._boot_stamp = lambda ctx, h: next(stamps)
        self.cat._refresh_state = lambda ctx, h, con: None
        waited = []
        if stub_wait:
            self.cat._wait_projects = lambda ctx, h, con, timeout, required=None: waited.append((timeout, required)) or ['web']
        with mock.patch.object(module.time, 'sleep'):
            r = self.cat.restart_({'control': {'quiet': True}}, arg1='vm', **kwargs)
        return r, waited

    def test_restart_fails_when_a_project_that_answered_before_does_not(self):
        r, waited = self.restart(check_timeout=120)
        self.assertEqual((r['return'], [w[0] for w in waited]), (1, [120]))
        self.assertEqual(waited[0][1], {('server', 'web'), ('url', 'web', 'https://example.org/repo/')})
        self.assertIn('not every project that answered before the restart answers', r['error'])
        self.assertIn('web', r['error'])
        self.assertEqual(r['after_restart'], [{'cmd': 'sh ~/_start.sh &', 'returncode': 0}])

    def test_restart_without_check_or_without_after_restart_does_not_wait(self):
        for flags in ({'skip_check': True}, {'skip_after': True}):
            r, waited = self.restart(**flags)
            self.assertEqual((r['return'], waited), (0, []), flags)

    def test_a_server_down_before_the_restart_is_reported_not_required(self):
        """A server started on demand only (down before the restart, down after it) does not fail the restart; a
        check that answered before does when it stays down."""
        self.stub_checks([('down', 'unreachable')])
        with mock.patch.object(module.time, 'sleep'):
            self.assertEqual(self.cat._wait_projects({}, self.host, False, 0, required=set()), [])
            self.assertEqual(self.cat._wait_projects({}, self.host, False, 0, required={('server', 'web')}), ['web'])
        r, _ = self.restart(before=('down', 'unreachable'), stub_wait=False, check_timeout=0)
        self.assertEqual(r['return'], 0, r.get('error'))

    # cx host up <host> --project=<name>: the declared "server: start" of one project (2026-10-31: a laptop's cserver
    # stayed down after a reboot, and the host page could only say so)

    def start_server(self, statuses, start='setsid nohup ~/start.sh > ~/start.log 2>&1 < /dev/null &', host_status='up',
                     **kwargs):
        """Run up_ --project=web on the stub host; its server answers the next of statuses at each check."""
        server = self.host['desc']['projects']['web']['server']
        if start:
            server['start'] = start
        checks, ran = [], []
        def project_status(ctx, hosts):
            checks.append(hosts[0].get('project'))
            hosts[0]['project_status'] = {'web': {'status': statuses[min(len(checks), len(statuses)) - 1], 'url': server['url']}}
        self.cat._project_status_all = project_status
        self.cat.cm.catch_error = lambda r: r.get('return', 0) > 0
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.host}
        self.cat._status = lambda ctx, h, *a, **k: host_status
        self.cat._cmd_run = lambda ctx, h, cmd, **k: {'return': 0, 'cmd': 'ssh vm ' + cmd}
        self.cat._run_local = lambda cmd, **k: ran.append(cmd) or {'returncode': 0}
        with mock.patch.object(module.time, 'sleep') as sleep:
            r = self.cat.up_({'control': {}}, arg1='vm', project='web', **kwargs)
        return r, checks, ran, sleep.call_count

    def test_up_project_runs_its_start_command_and_waits_until_the_server_answers(self):
        r, checks, ran, sleeps = self.start_server(['down', 'down', 'up'])
        self.assertEqual((r['return'], r['result']), (0, 'started and up'), r.get('error'))
        self.assertEqual(ran, ['ssh vm setsid nohup ~/start.sh > ~/start.log 2>&1 < /dev/null &'])
        self.assertEqual((checks, sleeps), (['web', 'web', 'web'], 2))
        self.assertNotIn('project', self.host)                     # the host itself stays global

    def test_up_project_starts_nothing_when_the_server_already_answers(self):
        r, checks, ran, _ = self.start_server(['up'])
        self.assertEqual((r['return'], r['result'], ran, len(checks)), (0, 'already up', [], 1))

    def test_up_project_fails_when_the_server_does_not_answer_in_time(self):
        clock = iter(range(0, 10000, 20))
        with mock.patch.object(module.time, 'monotonic', lambda: next(clock)):
            r, _, ran, _ = self.start_server(['down'], check_timeout=60)
        self.assertEqual((r['return'], len(ran)), (1, 1))
        self.assertIn('does not answer', r['error'])
        r, _, ran, sleeps = self.start_server(['down'], check_timeout=0)       # no wait: started is the answer
        self.assertEqual((r['return'], r['result'], sleeps), (0, 'started', 0))

    def test_up_project_says_why_a_start_command_that_did_not_detach_failed(self):
        """2026-10-31: "mkdir x && setsid nohup server &" backgrounds the whole list with ssh's output: ssh waited
        for the server, the run timed out and the answer was a bare "returned -1"."""
        self.start_server(['up'])                                    # the stubs, then a launcher that times out
        self.cat._run_local = lambda cmd, **k: {'returncode': -1, 'timed_out': True}
        self.cat._project_status_all = lambda ctx, hosts: hosts[0].update(project_status={'web': {'status': 'down'}})
        r = self.cat.up_({'control': {}}, arg1='vm', project='web')
        self.assertEqual(r['return'], 1)
        self.assertIn('must detach', r['error'])

    def test_up_project_needs_a_start_command_a_project_and_a_running_host(self):
        r, _, ran, _ = self.start_server(['down'], start=None)
        self.assertIn('declares no "server: start"', r['error'])
        self.assertEqual(ran, [])
        r = self.cat.up_({'control': {}}, arg1='vm', project='nothing')
        self.assertIn('has no project "nothing"', r['error'])
        r, _, ran, _ = self.start_server(['down'], host_status='down')
        self.assertIn('start the host first', r['error'])
        self.assertEqual(ran, [])

    def test_project_rows_carry_the_start_command(self):
        self.assertEqual(self.cat._project_rows(self.host)[0]['start'], '')
        self.host['desc']['projects']['web']['server']['start'] = 'sh ~/start.sh &'
        self.assertEqual(self.cat._project_rows(self.host)[0]['start'], 'sh ~/start.sh &')

    # cx host down <host> --project=<name>: the declared "server: stop" of one project (2026-11-18: every server of a
    # host on the hosts page with Start, Stop and Status); the host itself is not touched

    def stop_server(self, statuses, stop='sh ~/stop.sh', host_status='up', **kwargs):
        """Run down_ --project=web on the stub host; its server answers the next of statuses at each check."""
        server = self.host['desc']['projects']['web']['server']
        if stop:
            server['stop'] = stop
        checks, ran, hosts_stopped = [], [], []
        def project_status(ctx, hosts):
            checks.append(hosts[0].get('project'))
            hosts[0]['project_status'] = {'web': {'status': statuses[min(len(checks), len(statuses)) - 1], 'url': server['url']}}
        self.cat._project_status_all = project_status
        self.cat.cm.catch_error = lambda r: r.get('return', 0) > 0
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.host}
        self.cat._status = lambda ctx, h, *a, **k: host_status
        self.cat._cmd_run = lambda ctx, h, cmd, **k: {'return': 0, 'cmd': 'ssh vm ' + cmd}
        self.cat._run_local = lambda cmd, **k: ran.append(cmd) or {'returncode': 0}
        self.cat._up_down = lambda *a, **k: hosts_stopped.append(a) or {'return': 0}
        with mock.patch.object(module.time, 'sleep') as sleep:
            r = self.cat.down_({'control': {}}, arg1='vm', project='web', **kwargs)
        self.assertEqual(hosts_stopped, [])                          # never the host: only its server
        return r, checks, ran, sleep.call_count

    def test_down_project_runs_its_stop_command_and_waits_until_nothing_answers(self):
        r, checks, ran, sleeps = self.stop_server(['up', 'up', 'down'])
        self.assertEqual((r['return'], r['result']), (0, 'stopped and down'), r.get('error'))
        self.assertEqual(ran, ['ssh vm sh ~/stop.sh'])
        self.assertEqual((checks, sleeps), (['web', 'web', 'web'], 2))
        self.assertNotIn('project', self.host)                     # the host itself stays global
        # a server that answers with an error, or does not answer in time, is running all the same: it is stopped
        for status in ('unhealthy', 'timeout'):
            r, _, ran, _ = self.stop_server([status, 'down'])
            self.assertEqual((r['result'], len(ran)), ('stopped and down', 1), status)

    def test_down_project_stops_nothing_when_nothing_answers(self):
        r, checks, ran, _ = self.stop_server(['down'])
        self.assertEqual((r['return'], r['result'], ran, len(checks)), (0, 'already down', [], 1))

    def test_down_project_fails_when_the_server_still_answers(self):
        clock = iter(range(0, 10000, 20))
        with mock.patch.object(module.time, 'monotonic', lambda: next(clock)):
            r, _, ran, _ = self.stop_server(['up'], check_timeout=30)
        self.assertEqual((r['return'], len(ran)), (1, 1))
        self.assertIn('still answers', r['error'])
        r, _, ran, sleeps = self.stop_server(['up'], check_timeout=0)          # no wait: stopped is the answer
        self.assertEqual((r['return'], r['result'], sleeps), (0, 'stopped', 0))

    def test_down_project_needs_a_stop_command_a_project_and_a_reachable_host(self):
        r, _, ran, _ = self.stop_server(['up'], stop=None)
        self.assertIn('declares no "server: stop"', r['error'])
        self.assertEqual(ran, [])
        r = self.cat.down_({'control': {}}, arg1='vm', project='nothing')
        self.assertIn('has no project "nothing"', r['error'])
        r, _, ran, _ = self.stop_server(['up'], host_status='down')
        self.assertIn('cannot be reached', r['error'])
        self.assertEqual(ran, [])
        # a stop command that fails says so with what it printed
        self.stop_server(['up'])
        self.cat._run_local = lambda cmd, **k: {'returncode': 3, 'stderr': 'no such process'}
        r = self.cat.down_({'control': {}}, arg1='vm', project='web')
        self.assertEqual(r['return'], 1)
        self.assertIn('returned 3: no such process', r['error'])

    def test_project_rows_carry_the_stop_command(self):
        self.assertEqual(self.cat._project_rows(self.host)[0]['stop'], '')
        self.host['desc']['projects']['web']['server']['stop'] = 'sh ~/stop.sh'
        self.assertEqual(self.cat._project_rows(self.host)[0]['stop'], 'sh ~/stop.sh')

    def test_down_without_a_project_stops_the_host_as_before(self):
        called = []
        self.cat._up_down = lambda ctx, what, *a, **k: called.append((what, k)) or {'return': 0}
        self.assertEqual(self.cat.down_({'control': {}}, arg1='vm')['return'], 0)
        self.assertEqual(called, [('down', {'force': False})])

    # "server: run" - the server's command in the foreground - makes it a server the task start-after-restart keeps
    # (2026-11-18): started (without a window, or in one) and stopped by that task under the project's name, and
    # started after every restart when its switch is on (cx host autostart)

    def test_a_server_that_declares_run_is_started_and_stopped_by_the_task_that_keeps_it(self):
        server = self.host['desc']['projects']['web']['server']
        server['run'] = 'cxt run-some-server --port=8401 --foreground'
        r, _, ran, _ = self.start_server(['down', 'up'], start=None)
        self.assertEqual((r['return'], r['result']), (0, 'started and up'), r.get('error'))
        self.assertEqual(ran, ['ssh vm cxt start-after-restart start --what=web'])
        r, _, ran, _ = self.start_server(['down', 'up'], start=None, window=True)
        self.assertEqual(ran, ['ssh vm cxt start-after-restart start --what=web --window'])

        r, _, ran, _ = self.stop_server(['up', 'down'], stop=None)
        self.assertEqual((r['result'], ran), ('stopped and down', ['ssh vm cxt start-after-restart stop --what=web']))

        rows = self.cat._project_rows(self.host)
        self.assertEqual((rows[0]['kept'], rows[0]['run']), (True, 'cxt run-some-server --port=8401 --foreground'))
        self.assertEqual((rows[0]['start'], rows[0]['stop']),
                         ('cxt start-after-restart start --what=web', 'cxt start-after-restart stop --what=web'))

    def test_a_kept_server_started_another_way_is_stopped_by_its_own_stop_too(self):
        server = self.host['desc']['projects']['web']['server']
        server['run'] = 'cxt run-some-server --foreground'
        # the task's stop first; it still answers (someone started it by hand): its declared stop follows
        r, _, ran, _ = self.stop_server(['up', 'up', 'down'], stop='cxt run-some-server --action=stop')
        self.assertEqual(r['result'], 'stopped and down', r.get('error'))
        self.assertEqual(ran, ['ssh vm cxt start-after-restart stop --what=web', 'ssh vm cxt run-some-server --action=stop'])
        # the task's stop was enough: the other one is not run
        r, _, ran, _ = self.stop_server(['up', 'down'], stop='cxt run-some-server --action=stop')
        self.assertEqual(ran, ['ssh vm cxt start-after-restart stop --what=web'])

    def test_a_kept_server_that_is_down_has_its_keeper_stopped_all_the_same(self):
        # a supervisor may be starting a server that ends at once, again and again: down stops it
        self.host['desc']['projects']['web']['server']['run'] = 'cxt run-some-server --foreground'
        r, _, ran, _ = self.stop_server(['down', 'down'], stop='cxt run-some-server --action=stop')
        self.assertEqual(ran, ['ssh vm cxt start-after-restart stop --what=web'])          # the keeper's stop only
        self.assertEqual(r['return'], 0, r.get('error'))

    def test_a_window_is_for_a_kept_server_only(self):
        r, _, ran, _ = self.start_server(['down'], window=True)                 # "server: start", no "run"
        self.assertEqual((r['return'], ran), (1, []))
        self.assertIn('--window is for a server the task start-after-restart keeps', r['error'])
        self.assertEqual(self.cat._project_rows(self.host)[0]['kept'], False)
        self.assertIsNone(module.kept_server('web', {'url': 'http://127.0.0.1:1/', 'start': 'x'}))
        self.assertIsNone(module.kept_server('web', None))

    def autostart(self, answer, access=None, host_status='up', returncode=0, **kwargs):
        """Run autostart_ on the stub host: the task there answers "answer" (the servers of its -j result)."""
        self.host['desc']['projects']['web']['server']['run'] = 'cxt run-some-server --foreground'
        self.host['desc']['projects']['site'] = {'server': {'url': 'http://127.0.0.1:2/', 'start': 'start-site.sh'}}
        if access:
            self.host['desc']['access'].update(access)
        ran = []
        text = 'TASK: start-after-restart\nweb: on\n' + '-' * 60 + '\n' + json.dumps({'return': 0, 'servers': answer}, indent=2)
        self.cat.cm.catch_error = lambda r: r.get('return', 0) > 0
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.host}
        self.cat._status = lambda ctx, h, *a, **k: host_status
        self.cat._cmd_run = lambda ctx, h, cmd, **k: {'return': 0, 'cmd': 'ssh vm ' + cmd}
        self.cat._run_local = lambda cmd, **k: ran.append(cmd) or (
            {'returncode': returncode, 'stdout': text if answer is not None else 'cMeta error: unknown action "on"'})
        return self.cat.autostart_({'control': {}}, arg1='vm', **kwargs), ran

    def test_autostart_says_what_starts_after_a_restart(self):
        r, ran = self.autostart({'web': {'enabled': True, 'on': True, 'running': True, 'window': False, 'session': 0}})
        self.assertEqual(r['return'], 0, r.get('error'))
        self.assertEqual(ran, ['ssh vm cx task run start-after-restart status --what=web --quick -j'])
        self.assertEqual(r['servers'], {'web': {'enabled': True, 'on': True, 'login': False, 'running': True, 'window': False,
                                                'session': 0}})
        self.assertNotIn('site', r['servers'])                         # started another way: not the task's

        # the ssh server of a host whose access says the task keeps it
        r, ran = self.autostart({'web': {}, 'ssh': {'enabled': True, 'on': False}}, access={'server': 'start-after-restart'})
        self.assertEqual(ran, ['ssh vm cx task run start-after-restart status --what=web,ssh --quick -j'])
        self.assertEqual((r['servers']['ssh']['enabled'], r['servers']['ssh']['on'], r['servers']['web']['on']), (True, False, False))

    def test_autostart_switches_one_server_then_says_what_is_on(self):
        r, ran = self.autostart({'web': {'enabled': True, 'on': True}}, arg2='on', project='web')
        self.assertEqual(r['return'], 0, r.get('error'))
        self.assertEqual(ran, ['ssh vm cxt start-after-restart on --what=web',
                               'ssh vm cx task run start-after-restart status --what=web --quick -j'])
        self.assertEqual((r['switched'], r['to'], r['servers']['web']['on']), ('web', 'on', True))
        r, ran = self.autostart({'web': {}, 'ssh': {'enabled': True}}, access={'server': 'start-after-restart'}, arg2='off', ssh=True)
        self.assertEqual(ran[0], 'ssh vm cxt start-after-restart off --what=ssh')

    def test_autostart_at_login_on_a_windows_host(self):
        self.host['desc']['os'] = 'windows'
        r, ran = self.autostart({'web': {'enabled': True, 'on': False, 'login': True}}, arg2='login', project='web')
        self.assertEqual(r['return'], 0, r.get('error'))
        self.assertEqual(ran[0], 'ssh vm cxt start-after-restart on --what=web --at=login')
        self.assertEqual((r['servers']['web']['login'], r['servers']['web']['on'], r['to']), (True, False, 'login'))
        # a host of another system starts its servers after a restart only
        self.host['desc']['os'] = 'ubuntu 24.04'
        r, ran = self.autostart({}, arg2='login', project='web')
        self.assertEqual((r['return'], ran), (1, []))
        self.assertIn('for a Windows host', r['error'])

    def test_autostart_refuses_what_the_task_does_not_keep(self):
        for kwargs, said in (({'arg2': 'on', 'project': 'site'}, 'declares no "server: run"'),
                             ({'arg2': 'on', 'project': 'nothing'}, 'has no project "nothing"'),
                             ({'arg2': 'on', 'ssh': True}, 'is not kept by the task'),
                             ({'arg2': 'on'}, 'which server?'),
                             ({'arg2': 'on', 'project': 'web', 'ssh': True}, 'which server?'),
                             ({'arg2': 'maybe', 'project': 'web'}, 'on|login|off')):
            r, ran = self.autostart({}, **kwargs)
            self.assertEqual((r['return'], ran), (1, []), kwargs)
            self.assertIn(said, r['error'], kwargs)
        r, ran = self.autostart({}, host_status='down')
        self.assertIn('cannot be reached', r['error'])
        self.assertEqual(ran, [])

    def test_autostart_on_a_host_with_an_older_task_says_so(self):
        r, ran = self.autostart(None, returncode=1)                       # asked what is on: no answer, no failure
        self.assertEqual((r['return'], r['servers']), (0, {}))
        self.assertIn('an older cmeta-aops there?', r['unknown'])
        r, ran = self.autostart(None, returncode=1, arg2='on', project='web')
        self.assertEqual(r['return'], 1)
        self.assertIn('returned 1', r['error'])

    def test_a_host_without_kept_servers_has_nothing_to_switch(self):
        self.cat.cm.catch_error = lambda r: r.get('return', 0) > 0
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.host}
        ran = []
        self.cat._run_local = lambda cmd, **k: ran.append(cmd) or {'returncode': 0}
        r = self.cat.autostart_({'control': {}}, arg1='vm')
        self.assertEqual((r['return'], r['servers'], ran), (0, {}, []))

    def test_the_result_after_the_dashes(self):
        text = 'a line\n' + '-' * 60 + '\n{\n  "return": 0,\n  "servers": {"x": {"on": true}}\n}\n'
        self.assertEqual(module.json_after_dashes(text), {'return': 0, 'servers': {'x': {'on': True}}})
        self.assertIsNone(module.json_after_dashes('no dashes here'))
        self.assertIsNone(module.json_after_dashes('-' * 60 + '\nnot json'))
        self.assertIsNone(module.json_after_dashes(None))

    def test_probe_skips_a_server_of_the_global_environment(self):
        """A project with no venv of its own (a cserver of the host's global cMeta) is probed with the host; before,
        the probe stopped on "project ... needs venv"."""
        self.host['desc']['projects']['cserver'] = {'path': '/global', 'cmeta': {'home': '/global'},
                                                    'server': {'url': 'http://127.0.0.1:8228/', 'expected_status': [200, 401]}}
        probed = []
        self.cat._select = lambda ctx, *a, **k: {'return': 0, 'hosts': [self.host]}
        self.cat.cm.catch_error = lambda r: r.get('return', 0) > 0
        self.cat._status_all = lambda ctx, hosts, **k: None
        self.cat._probe_one = lambda ctx, h, timeout, verbose: probed.append(h.get('project')) or {'return': 0, 'state': {}}
        r = self.cat.probe_({'control': {}}, arg1='vm')
        self.assertEqual(r['return'], 0, r.get('error'))
        self.assertEqual(probed, [None, 'web'])


class Push(unittest.TestCase):
    """cx host push of a repository in part (2026-10-31: a repository pushed with --dirs to a Windows host that had no
    copy of it became a repository with a UID of its own there): its _cmr.yaml goes too, never over one the host
    has."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'my-repo'
        (self.repo / 'category' / 'page').mkdir(parents=True)
        (self.repo / '_cmr.yaml').write_text('artifact: my-repo,1111222233334444\n')
        self.calls = []
        host = {'alias': 'win', 'type': 'ssh', 'state': {},
                'desc': {'access': {'shell': 'powershell'}, 'cmeta': {'home': 'D:\\CMETA'}}}
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat.cm = types.SimpleNamespace(error=lambda e: {'return': 1, 'error': e},
                                            catch_error=lambda r: r.get('return', 0) > 0,
                                            access=lambda p: {'return': 0, 'artifacts': [{'path': str(self.repo)}]})
        self.cat._get_host = lambda ctx, alias, project=None: {'return': 0, 'host': host}
        self.cat._here = lambda h: False
        self.cat._sync_entries = lambda h: {}
        self.cat._repo_desc = lambda path: {}
        self.whitelists = []
        self.cat._rclone = lambda ctx, h, command, local, remote, **k: \
            self.calls.append((command, local, remote, k.get('extra'))) or \
            self.whitelists.append(k.get('whitelist')) or {'return': 0}
        self.cat._index_on_host = lambda *a, **k: {'return': 0, 'cmd': 'reindex', 'returncode': 0, 'seconds': 0}

    def push(self, arg2='my-repo', **kwargs):
        r = self.cat.push_({'control': {}}, arg1='win', arg2=arg2, **kwargs)
        self.assertEqual(r['return'], 0, r.get('error'))
        return r

    def test_a_partial_push_carries_the_identity_without_replacing_one_there(self):
        r = self.push(dirs='category/page/')
        self.assertEqual([c[0] for c in self.calls], ['copy', 'copyto'])
        self.assertEqual(self.calls[1][1:], (str(self.repo / '_cmr.yaml'), 'D:/CMETA/repos/my-repo/_cmr.yaml', ['--ignore-existing']))
        self.assertEqual(r['identity'], '_cmr.yaml')

    def test_a_whole_repository_has_its_identity_in_it(self):
        self.push()
        self.assertEqual([c[0] for c in self.calls], ['copy'])

    def test_a_dry_run_copies_no_identity_either(self):
        self.push(dirs='category/page/', dry_run=True)
        self.assertEqual(self.calls[1][3], ['--ignore-existing', '--dry-run'])

    def test_a_folder_named_without_its_slash_goes_whole(self):
        # 2026-12-28: "--dirs=tool/x" matched a file of that name only, and the push copied nothing and said nothing
        (self.repo / 'category' / 'page.txt').write_text('x')
        self.push(dirs='category/page,category/page.txt,category/p*')
        self.assertEqual(self.whitelists[0], ['/category/page/', '/category/page.txt', '/category/p*'])

    def test_a_file_is_no_repository(self):
        self.push(arg2=str(self.repo / 'category' / 'page' / '..' / '..' / '_cmr.yaml'), to='D:/tmp/x.yaml')
        self.assertEqual([c[0] for c in self.calls], ['copyto'])


class PowerShellTransport(unittest.TestCase):
    """A command for a PowerShell host over ssh travels -EncodedCommand: no quote or operator is left for a shell on the
    way (2026-10-31, from this Windows machine: "a | b" ran b in this machine's cmd.exe; 2026-10-24, from a POSIX
    controller: "a; b" ran b on the controller)."""

    def setUp(self):
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat._ssh_parts = lambda h, **k: {'return': 0, 'cmd': 'ssh -p 2222 user@win', 'target': 't', 'options': ''}
        self.cat._here = lambda h: False
        self.host = {'alias': 'win', 'type': 'ssh', 'desc': {'access': {'shell': 'powershell'}}}

    @staticmethod
    def decoded(line):
        import base64
        word = line.split('-EncodedCommand ', 1)[1].split('"', 1)[0]
        return base64.b64decode(word).decode('utf-16-le')

    def test_quotes_and_operators_never_reach_a_shell(self):
        cmd = 'Get-ChildItem "D:\\a b" | ForEach-Object { $_.Name }; echo done & echo %PATH%'
        for os_name in ('nt', 'posix'):
            with mock.patch.object(module.os, 'name', os_name):
                line = self.cat._cmd_run({}, self.host, cmd)['cmd']
            self.assertTrue(line.startswith('ssh -p 2222 user@win "powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand '), line)
            self.assertEqual(line.count('"'), 2, os_name)
            self.assertFalse(any(c in line for c in '|;&%$'), os_name)
            self.assertIn(cmd, self.decoded(line))

    def test_a_failed_command_still_fails(self):
        payload = self.decoded(self.cat._cmd_run({}, self.host, 'Get-Item D:\\nope')['cmd'])
        self.assertTrue(payload.endswith('$cmetaOk = $?\nif ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }\nif (-not $cmetaOk) { exit 1 }'))

    def test_a_command_too_long_to_encode_goes_by_script(self):
        scripts = []
        self.cat._temp_script = lambda text, **k: scripts.append(text) or {'return': 0, 'path': 'script.ps1'}
        self.cat._cmd_stdin = lambda ctx, h, path: {'return': 0, 'cmd': 'stdin < ' + path, 'here': False}
        long_cmd = 'echo ' + 'x' * 5000
        self.assertEqual(self.cat._cmd_run({}, self.host, long_cmd)['cmd'], 'stdin < script.ps1')
        self.assertEqual(scripts, [long_cmd])


class PowerShellOutput(unittest.TestCase):
    def test_clixml_on_stderr_becomes_the_text_of_its_records(self):
        """What a Windows host's PowerShell wrote to stderr over ssh (2026-10-29): two errors and a progress record."""
        stderr = ('#< CLIXML\r\n<Objs Version="1.1.0.1" xmlns="http://schemas.microsoft.com/powershell/2004/04">'
                  '<Obj S="progress" RefId="0"><TN RefId="0"><T>System.Management.Automation.PSCustomObject</T></TN>'
                  '<MS><PR N="Record"><AV>Preparing modules for first use.</AV></PR></MS></Obj>'
                  '<S S="Error">New-Object : Creating an instance of the COM component failed: 80070005 Access is denied._x000D__x000A_</S>'
                  '<S S="Error">At line:6 char:21_x000D__x000A_</S>'
                  '<S S="warning">a &lt;warning&gt; with an _x005F_underscore_x000D__x000A_</S></Objs>\r\n')
        self.assertEqual(module.clixml_text(stderr).splitlines(),
                         ['New-Object : Creating an instance of the COM component failed: 80070005 Access is denied.',
                          'At line:6 char:21', 'WARNING: a <warning> with an _underscore'])

        # progress alone leaves nothing; text that is no CLIXML stays as it is
        self.assertEqual(module.clixml_text('#< CLIXML\n<Objs Version="1.1.0.1"><Obj S="progress" RefId="0"></Obj></Objs>\n'), '')
        self.assertEqual(module.clixml_text('ssh: connect to host x port 22: timed out\n'), 'ssh: connect to host x port 22: timed out\n')


if __name__ == '__main__':
    unittest.main()
