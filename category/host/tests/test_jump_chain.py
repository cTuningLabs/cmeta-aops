"""A chain of jump hosts (2026-12-27): a jump host with a jump of its own - a bastion on the internet, then a machine of
an office network behind it, then the host. The jump hosts go into an ssh config file of this machine, each opening the
one before it from that file; the host's own ssh opens the last one. Nothing is quoted inside quotes (cmd.exe)."""
import importlib.util
import os
from pathlib import Path
import shutil
import tempfile
import types
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('host_jump_chain_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def host(alias, access, type='ssh'):
    return {'alias': alias, 'type': type, 'path': '/hosts/' + alias, 'desc': {'access': access}}


def blocks(text):
    """The blocks of an ssh config: {Host name: [lines]}."""
    out, name = {}, None
    for line in text.splitlines():
        if line.startswith('Host '):
            name = line.split(' ', 1)[1]
            out[name] = []
        elif name and line.strip():
            out[name].append(line.strip())
    return out


class JumpChain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='chain')
        self.state = os.path.join(self.tmp, 'state')
        os.makedirs(self.state)
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat._key_cache = {}
        self.cat.cmeta = {'artifact': 'e4e49c251c814f6d'}
        self.hosts = {
            'bastion': host('bastion', {'address': 'bastion.example.org', 'user': 'jumper', 'key': '/keys/k1',
                                        'options': '-o StrictHostKeyChecking=accept-new'}),
            'relay': host('relay', {'address': '127.0.0.1', 'port': 2222, 'user': 'admin', 'key': '/keys/k1',
                                    'jump': 'bastion',
                                    'options': '-o HostKeyAlias=relay.local -o StrictHostKeyChecking=accept-new'}),
            'box': host('box', {'address': '10.0.0.5', 'user': 'admin', 'key': '/keys/k2', 'jump': 'relay',
                                'options': '-o HostKeyAlias=box'}),
        }
        self.asked = []

        def access(p):
            self.asked.append(p)
            name = p.get('arg1')
            if p.get('command') == 'find' and name in self.hosts:
                return {'return': 0, 'artifacts': [{'path': '/hosts/' + name}]}
            if p.get('category', '').startswith('state') and p.get('command') == 'get':
                return {'return': 0, 'artifact': {'path': self.state}}
            return {'return': 16, 'error': 'not found'}

        files = types.SimpleNamespace(quote_path=lambda s: f'"{s}"' if ' ' in str(s) else str(s))
        self.cat.cm = types.SimpleNamespace(error=lambda error: {'return': 1, 'error': error}, access=access,
                                            utils=types.SimpleNamespace(files=files))
        self.cat._load_host = lambda a: self.hosts[a['path'].rsplit('/', 1)[-1]]
        self.cat._key_path = lambda key: {'return': 0, 'path': key}
        self.cat._ssh_exe = lambda: 'ssh'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def chain_file(self, kind='batch'):
        p = os.path.join(self.state, f'relay.{kind}.ssh_config')
        with open(p, encoding='utf-8') as f:
            return p.replace('\\', '/') if os.name == 'nt' else p, f.read()

    def test_two_jump_hosts_go_into_a_config_file(self):
        r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 0, r)
        self.assertEqual(r['target'], 'admin@10.0.0.5')
        path, text = self.chain_file()
        # the host's own ssh: its own key and options outside, the last jump host opened from the file
        outer, proxy = r['options'].split('-o "ProxyCommand=', 1)
        self.assertIn('-i /keys/k2', outer)
        self.assertIn('HostKeyAlias=box', outer)
        self.assertEqual(proxy, f'ssh -F {path} -W %h:%p cmeta-hop-relay"')
        b = blocks(text)
        self.assertEqual(list(b), ['cmeta-hop-bastion', 'cmeta-hop-relay'])
        self.assertEqual(b['cmeta-hop-bastion'], ['HostName bastion.example.org', 'User jumper', 'IdentityFile /keys/k1',
                                                  'IdentitiesOnly yes', 'BatchMode yes', 'ConnectTimeout 15',
                                                  'StrictHostKeyChecking accept-new'])
        self.assertEqual(b['cmeta-hop-relay'], ['HostName 127.0.0.1', 'User admin', 'Port 2222', 'IdentityFile /keys/k1',
                                                'IdentitiesOnly yes', 'BatchMode yes', 'ConnectTimeout 15',
                                                'HostKeyAlias relay.local', 'StrictHostKeyChecking accept-new',
                                                f'ProxyCommand ssh -F {path} -W %h:%p cmeta-hop-bastion'])
        # nothing quoted inside the ProxyCommand: cmd.exe runs it as it is
        self.assertEqual(proxy.count('"'), 1)

    def test_an_interactive_session_has_a_file_of_its_own_without_batch_mode(self):
        r = self.cat._ssh_parts(self.hosts['box'], batch=False)
        self.assertEqual(r['return'], 0, r)
        path, text = self.chain_file('interactive')
        self.assertIn(f'ssh -F {path} -W', r['options'])
        self.assertNotIn('BatchMode', text)
        self.assertNotIn('BatchMode', r['options'])

    def test_the_one_jump_host_way_is_unchanged(self):
        r = self.cat._ssh_parts(self.hosts['relay'])
        self.assertEqual(r['return'], 0, r)
        self.assertNotIn(' -F ', r['options'])
        self.assertTrue(r['options'].endswith('-W %h:%p jumper@bastion.example.org"'), r['options'])
        self.assertEqual(os.listdir(self.state), [])

    def test_the_file_is_written_again_only_when_a_record_changes(self):
        self.cat._ssh_parts(self.hosts['box'])
        path, text = self.chain_file()
        os.utime(path, (1000000000, 1000000000))
        self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(os.path.getmtime(path), 1000000000)
        self.hosts['bastion']['desc']['access']['user'] = 'other'
        self.cat._ssh_parts(self.hosts['box'])
        self.assertNotEqual(os.path.getmtime(path), 1000000000)
        self.assertIn('User other', self.chain_file()[1])
        self.assertEqual([f for f in os.listdir(self.state) if f.endswith('.new')], [])
        # the state artifact is asked once per process
        self.assertEqual(len([p for p in self.asked if p.get('command') == 'get']), 1)

    def test_gates_run_before_the_ssh_that_opens_their_jump_host_and_timeouts_count_them(self):
        self.hosts['bastion']['desc']['access']['gate'] = {'gap': 1, 'max_wait': 100}
        self.hosts['relay']['desc']['access']['gate'] = {'per_minute': 10, 'max_wait': 50}
        with mock.patch.object(module.sys, 'executable', '/py/python'):
            self.cat._gate_dir = '/state/host-gate'
            r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 0, r)
        path, text = self.chain_file()
        b = blocks(text)
        # the relay is opened through the bastion: the bastion's gate first; its own timeout counts that gate
        self.assertIn('ConnectTimeout 115', b['cmeta-hop-relay'])
        self.assertIn('ConnectTimeout 15', b['cmeta-hop-bastion'])
        proxy = [x for x in b['cmeta-hop-relay'] if x.startswith('ProxyCommand ')][0]
        self.assertTrue(proxy.endswith(f'gate.py /state/host-gate bastion 1 0 100 -- ssh -F {path} -W %h:%p '
                                       f'cmeta-hop-bastion'), proxy)
        # the host's own ssh: the relay's gate before the ssh that opens the relay, and both gates in its timeout
        outer, proxy = r['options'].split('-o "ProxyCommand=', 1)
        self.assertIn('gate.py /state/host-gate relay 0 10 50 -- ssh -F', proxy)
        self.assertIn('ConnectTimeout=165', outer)

    def test_what_a_chain_refuses(self):
        cases = []
        # a loop
        self.hosts['bastion']['desc']['access']['jump'] = 'box'
        cases.append(('a loop of jump hosts', None))
        for words, undo in cases:
            r = self.cat._ssh_parts(self.hosts['box'])
            self.assertEqual(r['return'], 1, r)
            self.assertIn(words, r['error'])
        del self.hosts['bastion']['desc']['access']['jump']
        # an option that is not -o Key=Value, a ProxyJump of its own, a shared connection, too many jump hosts
        for key, value, words in (('options', '-F /x/config', 'cannot be written'),
                                  ('options', '-o ProxyJump=elsewhere', 'the chain writes it'),
                                  ('options', '-o NoValue', 'is not Key=Value'),
                                  ('share', 'auto', 'access: share and access: jump')):
            old = self.hosts['bastion']['desc']['access'].get(key)
            self.hosts['bastion']['desc']['access'][key] = value
            r = self.cat._ssh_parts(self.hosts['box'])
            self.assertEqual(r['return'], 1, (key, value, r))
            self.assertIn(words, r['error'])
            self.hosts['bastion']['desc']['access'][key] = old
        self.assertEqual(self.cat._ssh_parts(self.hosts['box'])['return'], 0)
        for n in range(10):
            self.hosts[f'h{n}'] = host(f'h{n}', {'address': f'h{n}', 'jump': f'h{n - 1}' if n else 'bastion'})
        r = self.cat._ssh_parts(self.hosts['h9'])
        self.assertEqual(r['return'], 1, r)
        self.assertIn('more than 8 jump hosts', r['error'])
        # a path with a space in the file's place: nothing could be quoted inside the ProxyCommand
        self.cat._chain_dir_path = os.path.join(self.tmp, 'my state')
        r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 1, r)
        self.assertIn('without spaces', r['error'])

    def test_quoted_options_and_windows_paths(self):
        self.hosts['relay']['desc']['access']['options'] = '-4 -o "ServerAliveInterval 30" -oUserKnownHostsFile=C:\\k\\hosts'
        self.cat._ssh_parts(self.hosts['box'])
        b = blocks(self.chain_file()[1])['cmeta-hop-relay']
        self.assertIn('AddressFamily inet', b)
        self.assertIn('ServerAliveInterval 30', b)
        # Windows: forward slashes in the file (ssh's config reader may take a backslash as an escape)
        self.assertIn('UserKnownHostsFile C:/k/hosts' if os.name == 'nt' else 'UserKnownHostsFile C:\\k\\hosts', b)

    def test_status_follows_the_chain_and_a_loop_is_an_error(self):
        logins = []
        self.cat._here = lambda h: False
        self.cat._retired = lambda h: False
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.hosts[alias]}
        self.cat._status_through_ssh = lambda ctx, h, t: logins.append(h['alias']) or 'up'
        with mock.patch.object(module, 'ssh_banner_status', return_value='up') as banner:
            self.assertEqual(self.cat._status({}, self.hosts['box'], cmd_timeout=20), 'up')
            # the bastion's banner only; the relay and the host by a login through the jump hosts before them
            self.assertEqual([c.args[0] for c in banner.call_args_list], ['bastion.example.org'])
        self.assertEqual(logins, ['relay', 'box'])
        with mock.patch.object(module, 'ssh_banner_status', return_value='down'):
            self.assertEqual(self.cat._status({}, self.hosts['box'], cmd_timeout=20), 'jump relay jump bastion down')
        self.hosts['bastion']['desc']['access']['jump'] = 'relay'
        s = self.cat._status({}, self.hosts['box'], cmd_timeout=20)
        self.assertTrue(s.startswith('error: ') and 'a loop of jump hosts' in s, s)

    def relay_setup(self, relay):
        """The bastion lets in one public address only; 'home' (a machine with that address) relays to it."""
        self.hosts['home'] = host('home', {'address': 'home.example.org', 'user': 'me', 'key': '/keys/k3'})
        self.hosts['bastion']['desc']['access']['relay'] = relay
        module.Category._public_addresses = {}

    def test_a_relay_is_the_first_hop_away_from_its_addresses_and_absent_at_them(self):
        self.relay_setup({'host': 'home', 'unless_from': ['198.51.100.7']})
        with mock.patch.object(module.Category, '_public_address',
                               lambda self, url: {'return': 0, 'address': '203.0.113.9'}):
            r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 0, r)
        path, text = self.chain_file()
        b = blocks(text)
        self.assertEqual(list(b), ['cmeta-hop-home', 'cmeta-hop-bastion', 'cmeta-hop-relay'])
        self.assertIn('IdentityFile /keys/k3', b['cmeta-hop-home'])
        self.assertIn(f'ProxyCommand ssh -F {path} -W %h:%p cmeta-hop-home', b['cmeta-hop-bastion'])
        # at the allowed address: the chain of before, without the relay
        with mock.patch.object(module.Category, '_public_address',
                               lambda self, url: {'return': 0, 'address': '198.51.100.7'}):
            r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 0, r)
        self.assertEqual(list(blocks(self.chain_file()[1])), ['cmeta-hop-bastion', 'cmeta-hop-relay'])

    def test_a_relay_turns_one_jump_host_into_a_chain_and_a_host_of_its_own_into_a_jump(self):
        self.relay_setup('home')   # a plain host name: always
        r = self.cat._ssh_parts(self.hosts['relay'])
        self.assertEqual(r['return'], 0, r)
        self.assertIn(' -F ', r['options'])
        r = self.cat._ssh_parts(self.hosts['bastion'])
        self.assertEqual(r['return'], 0, r)
        self.assertTrue(r['options'].endswith('-W %h:%p me@home.example.org"'), r['options'])
        self.assertEqual(r['target'], 'jumper@bastion.example.org')

    def test_use_yes_and_no_decide_without_the_address_and_an_unread_address_is_an_error(self):
        never = mock.patch.object(module.Category, '_public_address', side_effect=AssertionError('not asked'))
        for use, hops in (('yes', ['cmeta-hop-home', 'cmeta-hop-bastion', 'cmeta-hop-relay']),
                          ('no', ['cmeta-hop-bastion', 'cmeta-hop-relay'])):
            self.relay_setup({'host': 'home', 'unless_from': '198.51.100.7', 'use': use})
            with never:
                r = self.cat._ssh_parts(self.hosts['box'])
            self.assertEqual(r['return'], 0, r)
            self.assertEqual(list(blocks(self.chain_file()[1])), hops)
        self.relay_setup({'host': 'home', 'unless_from': ['198.51.100.7']})
        with mock.patch.object(module.Category, '_public_address',
                               lambda self, url: {'return': 1, 'error': 'it could not be read'}):
            r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 1, r)
        self.assertIn('use: yes', r['error'])
        self.assertIn('it could not be read', r['error'])

    def test_what_a_relay_refuses(self):
        for relay, words in (({'unless_from': ['198.51.100.7']}, 'access: relay is a host'),
                             ({'host': 'home', 'use': 'maybe', 'unless_from': ['x']}, 'one of auto, yes, no')):
            self.relay_setup(relay)
            r = self.cat._ssh_parts(self.hosts['box'])
            self.assertEqual(r['return'], 1, (relay, r))
            self.assertIn(words, r['error'])
        self.relay_setup('home')
        self.hosts['relay']['desc']['access']['relay'] = 'home'   # beside its own jump
        r = self.cat._ssh_parts(self.hosts['box'])
        self.assertEqual(r['return'], 1, r)
        self.assertIn('access: jump and access: relay together', r['error'])

    def test_status_reads_the_banner_of_a_relayed_host_through_its_relay(self):
        self.relay_setup('home')
        self.cat._here = lambda h: False
        self.cat._retired = lambda h: False
        self.cat._get_host = lambda ctx, alias: {'return': 0, 'host': self.hosts[alias]}
        logins, through = [], []
        self.cat._status_through_ssh = lambda ctx, h, t: logins.append(h['alias']) or 'up'
        self.cat._banner_through = lambda relay, addr, port, t: through.append((relay['alias'], addr, port)) or 'up'
        with mock.patch.object(module, 'ssh_banner_status', return_value='up') as banner:
            self.assertEqual(self.cat._status({}, self.hosts['box'], cmd_timeout=20), 'up')
        # the relay's own banner, the bastion's banner through the relay (no login there), then logins as before
        self.assertEqual([c.args[0] for c in banner.call_args_list], ['home.example.org'])
        self.assertEqual(through, [('home', 'bastion.example.org', 22)])
        self.assertEqual(logins, ['relay', 'box'])
        with mock.patch.object(module, 'ssh_banner_status', return_value='down'):
            self.assertEqual(self.cat._status({}, self.hosts['bastion'], cmd_timeout=20), 'relay home down')

    def test_the_public_address_is_read_once_per_process(self):
        module.Category._public_addresses = {}
        answers = []

        class Answer:
            def __init__(self, text): self.text = text
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n): return self.text

        def urlopen(url, timeout):
            answers.append(url)
            return Answer(b'203.0.113.9\n')

        with mock.patch('urllib.request.urlopen', urlopen):
            for _ in range(3):
                self.assertEqual(self.cat._public_address('https://addr.example')['address'], '203.0.113.9')
        self.assertEqual(answers, ['https://addr.example'])
        with mock.patch('urllib.request.urlopen', lambda url, timeout: Answer(b'<html>')):
            self.assertEqual(self.cat._public_address('https://other.example')['return'], 1)
        module.Category._public_addresses = {}


if __name__ == '__main__':
    unittest.main()
