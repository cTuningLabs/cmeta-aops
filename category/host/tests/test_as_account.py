"""cx host ssh / run --as=<account>: the shell, a command or a script of ANOTHER account of a host - one that nobody
signs in to from outside. An ssh host: the login user becomes it with sudo; a WSL distro and a container take the
account themselves. Without the flag every command line stays as it was."""
import importlib.util
import os
from pathlib import Path
import shlex
import types
import unittest

spec = importlib.util.spec_from_file_location('host_as_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

AS = {'as': 'site-runner'}


def host(alias, access, type='ssh'):
    return {'alias': alias, 'uid': '0' * 16, 'type': type, 'path': '/hosts/' + alias, 'desc': {'access': access}}


class AsAccount(unittest.TestCase):
    def setUp(self):
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat._key_cache = {}
        self.cat.cmeta = {'artifact': 'e4e49c251c814f6d'}
        self.hosts = {
            'site': host('site', {'address': 'site.example.org', 'user': 'admin', 'key': '/keys/site'}),
            'win': host('win', {'address': 'win.example.org', 'user': 'me', 'key': '/keys/win', 'shell': 'powershell'}),
            'distro': host('distro', {'distro': 'Ubuntu', 'user': 'me'}, type='wsl'),
            'box': host('box', {'container': 'box1'}, type='docker'),
            'phone': host('phone', {'serial': 'ABC', 'shell': 'none'}, type='adb'),
        }
        files = types.SimpleNamespace(quote_path=lambda s: f'"{s}"' if ' ' in str(s) else str(s))
        self.cat.cm = types.SimpleNamespace(error=lambda error: {'return': 1, 'error': error},
                                            catch_error=lambda r: r['return'] > 0,
                                            utils=types.SimpleNamespace(files=files))
        self.cat._key_path = lambda key: {'return': 0, 'path': key}
        self.cat._ssh_exe = lambda: 'ssh'
        self.cat._here = lambda h: False
        self.cat._get_host = lambda ctx, alias, project=None: {'return': 0, 'host': self.hosts[alias]}
        self.cat._select = lambda ctx, alias, *a, **k: {'return': 0, 'hosts': [self.hosts[alias]]}
        self.cat._engine_word = lambda ctx, h: 'docker'
        self.cat._address_text = lambda h: h['alias']
        self.ran = []
        self.cat._run_local = lambda cmd, **k: (self.ran.append(cmd), {'returncode': 0, 'stdout': '', 'stderr': ''})[1]
        self.ctx = {'control': {'con': False}}

    # ---- the name

    def test_a_name_is_what_a_system_takes_for_a_user_and_nothing_a_shell_reads(self):
        for good in ('site-runner', 'www_data', '_apt', 'Site.Runner2'):
            self.assertEqual(module.account_name(good), good)
        self.assertEqual(module.account_name(None), '')
        for bad in (True, '', 'a b', 'root;id', '-x', '$(id)', "it's", 'a"b', 'a/b', 'a|b', 'x' * 65, '9lives'):
            with self.assertRaises(ValueError, msg=repr(bad)):
                module.account_name(bad)

    # ---- an ssh host

    def test_a_shell_of_the_account_is_what_an_administrator_types(self):
        r = self.cat._as_account(self.hosts['site'], 'site-runner', None, interactive=True)
        self.assertEqual((r['return'], r['cmd'], r['sudo_to']), (0, 'sudo -iu site-runner', 'site-runner'))
        r = self.cat.ssh_(self.ctx, 'site', dry_run=True, **AS)
        self.assertEqual(r['return'], 0, r)
        self.assertTrue(r['cmd'].endswith(''' admin@site.example.org "bash -l -c 'sudo -iu site-runner'"'''), r['cmd'])
        self.assertIn(' -t ', r['cmd'])                              # a terminal: sudo may ask, the shell is a person's
        self.assertNotIn('BatchMode', r['cmd'])

    def test_a_command_runs_in_the_hosts_shell_as_the_account_from_its_home(self):
        r = self.cat._as_account(self.hosts['site'], 'site-runner', 'id -un')
        self.assertEqual(r['cmd'], "sudo -n -H -u site-runner bash -l -c 'cd 2>/dev/null || cd /; id -un'")
        # a terminal: sudo may ask for a password there
        r = self.cat._as_account(self.hosts['site'], 'site-runner', 'id -un', interactive=True)
        self.assertEqual(r['cmd'], "sudo -H -u site-runner bash -l -c 'cd 2>/dev/null || cd /; id -un'")
        # whatever the command holds, the account's shell gets it as ONE argument, unchanged
        for cmd in ("echo 'a b'", 'for x in 1 2; do echo $x; done', 'ls | wc -l > /tmp/n', 'echo "$HOME" && id'):
            words = shlex.split(self.cat._as_account(self.hosts['site'], 'site-runner', cmd)['cmd'])
            self.assertEqual(words[:8], ['sudo', '-n', '-H', '-u', 'site-runner', 'bash', '-l', '-c'])
            self.assertEqual(words[8:], ['cd 2>/dev/null || cd /; ' + cmd])

    def test_run_hands_the_login_users_shell_one_sudo_line(self):
        r = self.cat.run_(self.ctx, 'site', 'id -un', **AS)
        self.assertEqual(r['return'], 0, r)
        line = self.ran[-1]
        self.assertIn(' admin@site.example.org "bash -l -c ', line)
        self.assertIn('BatchMode=yes', line)
        # what the login user's shell runs, read back as a shell reads it
        remote = shlex.split(line.split(' admin@site.example.org ', 1)[1])[0]
        self.assertEqual(shlex.split(remote)[:3], ['bash', '-l', '-c'])
        self.assertEqual(shlex.split(remote)[3], "sudo -n -H -u site-runner bash -l -c 'cd 2>/dev/null || cd /; id -un'")

    def test_a_script_is_read_by_the_accounts_shell(self):
        script = Path(__file__)                                      # (any file that is there: nothing runs it)
        r = self.cat.run_(self.ctx, 'site', script=str(script), **AS)
        self.assertEqual(r['return'], 0, r)
        line = self.ran[-1]
        self.assertIn(''' "sudo -n -H -u site-runner sh -c 'cd 2>/dev/null || cd /; exec bash -l -s'" < ''', line)
        # without the flag: the login user's own shell, as before
        self.cat.run_(self.ctx, 'site', script=str(script))
        self.assertIn(' "bash -l -s" < ', self.ran[-1])
        self.assertNotIn('sudo', self.ran[-1])

    # ---- a WSL distro and a container take the account themselves

    def test_a_distro_and_a_container_take_the_account_themselves_in_a_copy_of_the_record(self):
        r = self.cat._as_account(self.hosts['distro'], 'site-runner', 'id -un')
        self.assertEqual((r['cmd'], r['sudo_to']), ('id -un', None))
        self.assertEqual(r['host']['desc']['access']['user'], 'site-runner')
        self.assertEqual(self.hosts['distro']['desc']['access']['user'], 'me')      # the kept record is as it was
        self.assertIn(' --user site-runner ', self.cat._cmd_run(self.ctx, r['host'], 'id -un')['cmd'] + ' ')
        r = self.cat._as_account(self.hosts['box'], 'site-runner', None)
        self.assertIsNone(r['cmd'])
        self.assertNotIn('user', self.hosts['box']['desc']['access'])
        self.assertIn(' -u site-runner ', self.cat._cmd_run(self.ctx, r['host'], None)['cmd'])
        r = self.cat.ssh_(self.ctx, 'box', dry_run=True, **AS)
        self.assertIn('exec -it -u site-runner box1', r['cmd'])
        self.assertNotIn('sudo', r['cmd'])

    # ---- what is refused, in words

    def test_what_cannot_take_an_account_is_refused(self):
        for alias in ('win', 'phone'):
            r = self.cat._as_account(self.hosts[alias], 'site-runner', 'id')
            self.assertEqual(r['return'], 1, alias)
            self.assertIn('--as needs a POSIX host', r['error'])
        r = self.cat.ssh_(self.ctx, 'win', dry_run=True, **AS)
        self.assertEqual(r['return'], 1)
        if os.name == 'nt':
            self.cat._here = lambda h: True
            r = self.cat._as_account(self.hosts['site'], 'site-runner', 'id')
            self.assertIn('this Windows machine', r['error'])
        self.cat._here = lambda h: True
        r = self.cat._as_account(dict(self.hosts['site']), 'site-runner', None, script=True)
        self.assertEqual(r['return'], 1)

    def test_a_wrong_name_and_what_does_not_go_together_are_refused_before_anything_runs(self):
        for bad in ('a b', 'x;id', True):
            self.assertEqual(self.cat.ssh_(self.ctx, 'site', dry_run=True, **{'as': bad})['return'], 1)
            self.assertEqual(self.cat.run_(self.ctx, 'site', 'id', **{'as': bad})['return'], 1)
        self.assertIn('--screen', self.cat.ssh_(self.ctx, 'site', dry_run=True, screen='work', **AS)['error'])
        for more in ({'project': 'p'}, {'raw': True}, {'screen': 'work'}):
            r = self.cat.run_(self.ctx, 'site', 'id', **dict(AS, **more))
            self.assertEqual(r['return'], 1, more)
            self.assertIn('--as is not taken together', r['error'])
        self.assertIn('after "--"', self.cat.ssh_(self.ctx, 'site', dry_run=True, unparsed=['ls'])['error'])
        self.assertEqual(self.ran, [])

    # ---- the accounts a record declares

    def test_the_accounts_a_record_declares_are_listed_by_name(self):
        h = host('site', {'address': 'site.example.org'})
        self.assertEqual(self.cat._accounts(h), [])
        h['desc']['users'] = {'site-runner': {'comment': 'runs the site'}, 'backup': None, 'not a name': {}, 'x;id': {}}
        self.assertEqual(self.cat._accounts(h), ['backup', 'site-runner'])
        h['desc']['users'] = ['site-runner']                          # not a mapping: nothing is guessed
        self.assertEqual(self.cat._accounts(h), [])

    # ---- without the flag

    def test_without_the_flag_nothing_changes(self):
        r = self.cat.ssh_(self.ctx, 'site', dry_run=True)
        self.assertEqual(r['return'], 0, r)
        self.assertTrue(r['cmd'].endswith(' admin@site.example.org'), r['cmd'])
        self.assertNotIn('sudo', r['cmd'])
        r = self.cat.ssh_(self.ctx, 'site', dry_run=True, some_other_flag='x')       # a word it does not know: as before
        self.assertEqual(r['return'], 0, r)
        self.cat.run_(self.ctx, 'site', 'id -un')
        self.assertTrue(self.ran[-1].endswith(''' admin@site.example.org "bash -l -c 'id -un'"'''), self.ran[-1])
        self.cat.run_(self.ctx, 'site', 'id -un', some_other_flag='x')
        self.assertTrue(self.ran[-1].endswith(''' admin@site.example.org "bash -l -c 'id -un'"'''), self.ran[-1])


if __name__ == '__main__':
    unittest.main()
