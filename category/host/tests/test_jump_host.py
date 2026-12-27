"""A host reached through another one ("access: jump: <host>" - a bastion that lets no shell in): the jump host's own
ssh command, with its own key, becomes the ProxyCommand; its status is the jump's, then a login through it."""
import importlib.util
from pathlib import Path
import time
import types
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('host_jump_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def host(alias, access, type='ssh'):
    return {'alias': alias, 'type': type, 'path': '/hosts/' + alias, 'desc': {'access': access}}


class JumpHost(unittest.TestCase):
    def setUp(self):
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat._key_cache = {}
        self.cat.cmeta = {'artifact': 'e4e49c251c814f6d'}
        self.hosts = {
            'gate': host('gate', {'address': 'access.example.org', 'user': 'me', 'key': '/keys/gate',
                                  'options': '-o StrictHostKeyChecking=accept-new'}),
            'site': host('site', {'address': 'site', 'user': 'me', 'key': '/keys/site', 'jump': 'gate'}),
            'wsl': host('wsl', {'distro': 'Ubuntu'}, type='wsl'),
            'chained': host('chained', {'address': 'deep', 'jump': 'site'}),
        }

        def access(p):
            name = p.get('arg1')
            if p.get('command') == 'find' and name in self.hosts:
                return {'return': 0, 'artifacts': [{'path': '/hosts/' + name}]}
            return {'return': 16, 'error': 'not found'}

        files = types.SimpleNamespace(quote_path=lambda s: f'"{s}"' if ' ' in str(s) else str(s))
        self.cat.cm = types.SimpleNamespace(error=lambda error: {'return': 1, 'error': error}, access=access,
                                            utils=types.SimpleNamespace(files=files))
        self.cat._load_host = lambda a: self.hosts[a['path'].rsplit('/', 1)[-1]]
        self.cat._key_path = lambda key: {'return': 0, 'path': key}
        self.cat._ssh_exe = lambda: 'ssh'

    def test_the_jump_hosts_own_command_is_the_proxy(self):
        r = self.cat._ssh_parts(self.hosts['site'])
        self.assertEqual(r['return'], 0, r)
        self.assertEqual(r['target'], 'me@site')
        proxy = r['options'].split('-o "ProxyCommand=', 1)[1]
        # the jump's own key, options and login; the destination's key stays outside the proxy
        self.assertIn('-i /keys/gate', proxy)
        self.assertIn('StrictHostKeyChecking=accept-new', proxy)
        self.assertTrue(proxy.endswith('-W %h:%p me@access.example.org"'), proxy)
        self.assertNotIn('/keys/site', proxy)
        self.assertIn('-i /keys/site', r['options'].split('ProxyCommand', 1)[0])
        self.assertIn('BatchMode=yes', proxy)
        # an interactive session asks no BatchMode of the jump either
        r = self.cat._ssh_parts(self.hosts['site'], batch=False)
        self.assertNotIn('BatchMode', r['options'])

    def test_a_host_without_jump_is_unchanged(self):
        r = self.cat._ssh_parts(self.hosts['gate'])
        self.assertNotIn('ProxyCommand', r['options'])

    def test_what_cannot_be_a_jump_is_refused(self):
        # a jump host with a jump of its own is a chain (test_jump_chain.py), no longer refused (2026-12-27)
        for jump, words in (('nowhere', 'not found'), ('wsl', 'not ssh')):
            r = self.cat._jump_command(jump, True)
            self.assertEqual(r['return'], 1)
            self.assertIn(words, r['error'])
        self.hosts['gate']['desc']['access']['key'] = '/my keys/gate'
        r = self.cat._jump_command('gate', True)
        self.assertEqual(r['return'], 1)
        self.assertIn('needs quotes', r['error'])

    def test_status_is_the_jumps_then_a_login_through_it(self):
        logins = []
        self.cat._here = lambda h: False
        self.cat._retired = lambda h: False
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.hosts[alias]}
        self.cat._status_through_ssh = lambda ctx, h, t: logins.append(h['alias']) or 'up'
        with mock.patch.object(module, 'ssh_banner_status', return_value='up') as banner:
            self.assertEqual(self.cat._status({}, self.hosts['site'], cmd_timeout=20), 'up')
            # the banner of the jump only: "site" resolves on the jump host, not here
            self.assertEqual([c.args[0] for c in banner.call_args_list], ['access.example.org'])
        self.assertEqual(logins, ['site'])
        with mock.patch.object(module, 'ssh_banner_status', return_value='down'):
            self.assertEqual(self.cat._status({}, self.hosts['site'], cmd_timeout=20), 'jump gate down')
        self.assertEqual(logins, ['site'])


    def test_a_gate_paces_every_connection_through_the_jump_host(self):
        # "access: gate:" of the jump host: files/gate.py of this Python before the jump's ssh, its starts in a state
        # artifact of this machine (asked once)
        self.hosts['gate']['desc']['access']['gate'] = {'gap': 1, 'per_minute': 20}
        asked = []

        def access(p):
            asked.append(p)
            if p.get('command') == 'find' and p.get('arg1') in self.hosts:
                return {'return': 0, 'artifacts': [{'path': '/hosts/' + p['arg1']}]}
            if p.get('category', '').startswith('state') and p.get('command') == 'get':
                return {'return': 0, 'artifact': {'path': '/state/host-gate'}}
            return {'return': 16, 'error': 'not found'}

        self.cat.cm.access = access
        self.cat._gate_dir = None
        with mock.patch.object(module.sys, 'executable', '/py/python'):
            r = self.cat._ssh_parts(self.hosts['site'])
            self.assertEqual(r['return'], 0, r)
            proxy = r['options'].split('-o "ProxyCommand=', 1)[1]
            self.assertTrue(proxy.startswith('/py/python '), proxy)
            words = proxy.split(' -- ', 1)
            self.assertTrue(words[0].endswith('gate.py /state/host-gate gate 1 20 300'), words[0])
            self.assertTrue(words[1].startswith('ssh -i /keys/gate'), words[1])
            self.assertTrue(proxy.endswith('-W %h:%p me@access.example.org"'), proxy)
            # the destination's ssh waits for the gate too (its own timeout + max_wait); the jump's own ssh does not
            outer = r['options'].split('ProxyCommand', 1)[0]
            self.assertIn('ConnectTimeout=315', outer)
            self.assertNotIn('ConnectTimeout=15 ', outer)
            self.assertIn('ConnectTimeout=15 ', words[1])
            self.cat._ssh_parts(self.hosts['site'])
            self.assertEqual(len([p for p in asked if p.get('command') == 'get']), 1)
            # what is refused: no pace at all, words, a path with a space
            for bad, words in (({'gap': 0}, 'needs gap > 0'), ({'gap': 'soon'}, 'are numbers'), ('fast', 'is a block')):
                self.hosts['gate']['desc']['access']['gate'] = bad
                r = self.cat._jump_command('gate', True)
                self.assertEqual(r['return'], 1)
                self.assertIn(words, r['error'])
            self.hosts['gate']['desc']['access']['gate'] = {'per_minute': 10}
            self.cat._gate_dir = '/my state/host-gate'
            self.assertIn('without spaces', self.cat._jump_command('gate', True)['error'])

    def test_a_status_asks_the_jump_host_once_for_all_hosts_behind_it(self):
        # a dozen hosts behind one jump host made a dozen probes of it at once (connections that never log in)
        for n in range(6):
            self.hosts[f's{n}'] = host(f's{n}', {'address': f's{n}', 'user': 'me', 'jump': 'gate'})
        self.cat._here = lambda h: False
        self.cat._retired = lambda h: False
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.hosts[alias]}
        self.cat._status_through_ssh = lambda ctx, h, t: 'up'
        self.cat._ssh_server_status = lambda h, status, timeout=3: status
        self.cat._adb_batch = None

        def slow(*args, **kwargs):
            time.sleep(0.2)
            return 'up'

        with mock.patch.object(module, 'ssh_banner_status', side_effect=slow) as banner:
            hosts = [self.hosts[f's{n}'] for n in range(6)]
            self.cat._status_all({}, hosts)
            self.assertEqual([h['status'] for h in hosts], ['up'] * 6)
            self.assertEqual(banner.call_count, 1)
            # a status of its own each time: the next one asks again
            self.cat._status_all({}, hosts[:2])
            self.assertEqual(banner.call_count, 2)
        self.assertIsNone(self.cat._jump_memo)

    def test_a_failed_login_says_why(self):
        h = self.hosts['site']
        self.cat._cmd_run = lambda ctx, h, cmd, raw=False: {'return': 0, 'cmd': 'ssh site exit'}
        self.cat._run_quick = lambda cmd, timeout: {'returncode': 255, 'timeout': False, 'stderr':
                                                    'Connection closed by 194.0.2.33 port 22\r\nConnection closed by UNKNOWN port 65535\r\n'}
        self.assertEqual(self.cat._status_through_ssh({}, h, 20), 'down (through ssh)')
        self.assertEqual(h['why'], 'Connection closed by UNKNOWN port 65535')
        self.cat._run_quick = lambda cmd, timeout: {'returncode': 0, 'timeout': False, 'stderr': ''}
        g = self.hosts['gate']
        self.assertEqual(self.cat._status_through_ssh({}, g, 20), 'up')
        self.assertNotIn('why', g)


if __name__ == '__main__':
    unittest.main()
