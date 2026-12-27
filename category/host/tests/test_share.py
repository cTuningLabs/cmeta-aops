"""A host whose connection is shared ("access: share": a gateway that asks for an approval at every login): every ssh of
cMeta goes through the one connection the person opened with "cx host connect", never logs in by itself, and stops at
once with what to do while that connection is not open."""
import importlib.util
from pathlib import Path
import types
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('host_share_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def host(alias, access, type='ssh', uid='0123456789abcdef'):
    return {'alias': alias, 'uid': uid, 'type': type, 'path': '/hosts/' + alias, 'desc': {'access': access}}


GATE = {'address': 'access.example.org', 'user': 'me@example.org:node-1', 'share': 'auto'}


class Share(unittest.TestCase):
    def setUp(self):
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat._key_cache = {}
        self.cat.cmeta = {'artifact': 'e4e49c251c814f6d'}
        files = types.SimpleNamespace(quote_path=lambda s: f'"{s}"' if ' ' in str(s) else str(s))
        self.cat.cm = types.SimpleNamespace(error=lambda error: {'return': 1, 'error': error},
                                            utils=types.SimpleNamespace(files=files))
        self.cat._key_path = lambda key: {'return': 0, 'path': key}
        self.cat._ssh_exe = lambda: 'ssh'
        self.open = True
        self.checked = []

        def share_open(h, w):
            self.checked.append(w['way'])
            return self.open
        self.cat._share_open = share_open

    def parts(self, access, **kw):
        return self.cat._ssh_parts(host('node', dict(access)), **kw)

    def test_not_shared_is_unchanged(self):
        for share in (None, False, 'no'):
            access = {'address': 'a', 'user': 'u'}
            if share is not None:
                access['share'] = share
            r = self.parts(access)
            self.assertEqual(r['return'], 0, r)
            self.assertNotIn('share', r)
            self.assertIn('BatchMode=yes', r['options'])
            self.assertEqual(self.checked, [])

    def test_linux_and_macos_use_their_own_ssh(self):
        with mock.patch.object(module.os, 'name', 'posix'):
            r = self.parts(GATE)
        self.assertEqual(r['return'], 0, r)
        self.assertEqual(r['share'], 'ssh')
        self.assertTrue(r['cmd'].startswith('ssh -S '), r['cmd'])
        # through the master only: never a master itself, never a login of its own, no key
        for word in ('ControlMaster=no', 'ProxyCommand=false', 'BatchMode=yes'):
            self.assertIn(word, r['options'])
        self.assertNotIn('-i ', r['options'])
        self.assertIn('cmeta-share-0123456789abcdef', r['options'])
        self.assertEqual(r['target'], 'me@example.org:node-1@access.example.org')

    def test_windows_with_wsl_uses_the_distros_ssh(self):
        self.cat._wsl_distros_memo = ['ubuntu-a', 'ubuntu-b']
        with mock.patch.object(module.os, 'name', 'nt'):
            r = self.parts(GATE)
            self.assertEqual(r['share'], 'wsl')
            self.assertTrue(r['cmd'].startswith('wsl.exe --exec ssh -S /tmp/cmeta-share-'), r['cmd'])
            r = self.parts(dict(GATE, share='wsl:ubuntu-b'))
            self.assertTrue(r['cmd'].startswith('wsl.exe -d ubuntu-b --exec ssh '), r['cmd'])
            r = self.parts(dict(GATE, share='wsl:nowhere'))
            self.assertEqual(r['return'], 1)
            self.assertIn('no such WSL distro', r['error'])

    def test_windows_without_wsl_uses_plink(self):
        self.cat._wsl_distros_memo = []
        plink = r'C:\Program Files\PuTTY\plink.exe'
        with mock.patch.object(module.os, 'name', 'nt'), mock.patch.object(self.cat, '_plink_exe', lambda: plink):
            r = self.parts(dict(GATE, port=2222))
        self.assertEqual(r['return'], 0, r)
        self.assertEqual(r['share'], 'plink')
        self.assertTrue(r['cmd'].startswith(f'"{plink}" -share -ssh -batch'), r['cmd'])
        self.assertIn('-P 2222 -l me@example.org:node-1', r['options'])
        self.assertTrue(r['cmd'].endswith(' access.example.org'), r['cmd'])

    def test_windows_without_any_way_says_what_to_install(self):
        self.cat._wsl_distros_memo = []
        with mock.patch.object(module.os, 'name', 'nt'), mock.patch.object(self.cat, '_plink_exe', lambda: None):
            r = self.parts(GATE)
        self.assertEqual(r['return'], 1)
        self.assertIn('neither a WSL distro nor', r['error'])
        with mock.patch.object(module.os, 'name', 'nt'):
            r = self.parts(dict(GATE, share='ssh'))
        self.assertEqual(r['return'], 1)
        self.assertIn('cannot share a connection', r['error'])

    def test_a_closed_connection_stops_at_once_with_what_to_do(self):
        self.open = False
        with mock.patch.object(module.os, 'name', 'posix'):
            r = self.parts(GATE)
        self.assertEqual(r['return'], 1)
        self.assertIn('cx host connect node', r['error'])
        # an open one is checked once a process
        self.open = True
        with mock.patch.object(module.os, 'name', 'posix'):
            self.parts(GATE)
            self.parts(GATE, batch=False, tty=True)
        self.assertEqual(self.checked, ['ssh', 'ssh'])

    def test_terminal_and_forwards_go_through_it_too(self):
        with mock.patch.object(module.os, 'name', 'posix'):
            r = self.parts(GATE, batch=False, tty=True, forwards=['8080:80'])
        self.assertNotIn('BatchMode', r['options'])
        self.assertIn('-t -o LogLevel=ERROR', r['options'])
        self.assertIn('-L 8080:localhost:80', r['options'])

    def test_what_is_not_supported_is_said(self):
        with mock.patch.object(module.os, 'name', 'posix'):
            r = self.parts(dict(GATE, jump='bastion'))
            self.assertEqual(r['return'], 1)
            self.assertIn('jump together', r['error'])
            r = self.parts(dict(GATE, share='carrier-pigeon'))
            self.assertEqual(r['return'], 1)
            self.assertIn('one of auto', r['error'])

    def test_push_pull_and_sync_take_the_ssh_of_the_shared_connection(self):
        """rclone's sftp (task rclone-to-ssh) runs the ssh of the shared connection; the login goes by -o User=: a
        gateway's login names its target after a colon, which sftp and rclone's remote would take for a path."""
        with mock.patch.object(module.os, 'name', 'posix'):
            r = self.cat._rclone_ssh(host('node', dict(GATE)))
        self.assertEqual(r['return'], 0, r)
        self.assertEqual((r['target'], r['ssh_command']), ('access.example.org', 'ssh'))
        self.assertIn('-S ', r['options'])
        self.assertTrue(r['options'].endswith('-o User=me@example.org:node-1'), r['options'])
        self.cat._wsl_distros_memo = ['ubuntu-a']
        with mock.patch.object(module.os, 'name', 'nt'):
            r = self.cat._rclone_ssh(host('node', dict(GATE)))
        self.assertEqual(r['ssh_command'], 'wsl.exe --exec ssh')
        # plink carries commands, not an sftp subsystem after the target
        self.cat._wsl_distros_memo = []
        with mock.patch.object(module.os, 'name', 'nt'), mock.patch.object(self.cat, '_plink_exe', lambda: 'plink'):
            r = self.cat._rclone_ssh(host('node', dict(GATE)))
        self.assertEqual(r['return'], 1)
        self.assertIn('share: wsl', r['error'])
        # a host that is not shared: its own ssh, as before
        with mock.patch.object(module.os, 'name', 'posix'):
            r = self.cat._rclone_ssh(host('plain', {'address': 'a', 'user': 'u'}))
        self.assertEqual(r['return'], 0, r)
        self.assertNotIn('ssh_command', r)

    def test_a_windows_path_for_a_host_that_is_not_windows_is_refused(self):
        """Git Bash turns /home/u/x into C:/Program Files/Git/home/u/x: pushed as it is, it made that folder in the
        login's home of a shared node (2026-12-26)."""
        linux = dict(host('node', dict(GATE)), desc={'os': 'ubuntu'})
        r = self.cat._posix_path_check(linux, 'C:/Program Files/Git/home/u/x', '--to')
        self.assertEqual(r['return'], 1)
        self.assertIn('MSYS_NO_PATHCONV=1', r['error'])
        r = self.cat._posix_path_check(linux, 'D:\\data\\x', '--to')
        self.assertEqual(r['return'], 1)
        self.assertNotIn('MSYS', r['error'])
        for path in ('/home/u/x', 'cmeta-tests/x', '~/x', ''):
            self.assertEqual(self.cat._posix_path_check(linux, path, '--to')['return'], 0, path)
        for desc in ({'os': 'windows'}, {}):
            self.assertEqual(self.cat._posix_path_check(dict(linux, desc=desc), 'C:/Users/u/x', '--to')['return'], 0, desc)


if __name__ == '__main__':
    unittest.main()
