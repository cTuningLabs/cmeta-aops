"""cx host wait: one login runs a loop on the host that tries the condition every few seconds (not a login from here for
every try); a lost connection is tried again a few times; exit 3 of the loop = the time was over. On Linux / macOS the
loop itself runs in sh here too."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import types
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('host_wait_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class HostWait(unittest.TestCase):
    def setUp(self):
        self.cat = module.Category.__new__(module.Category)
        self.cat._host_cache = {}
        self.cat.cm = types.SimpleNamespace(error=lambda error: {'return': 1, 'error': error},
                                            catch_error=lambda r: r.get('return', 0) > 0)
        self.host = {'alias': 'node', 'type': 'ssh', 'desc': {'access': {'address': 'n', 'shell': 'bash -l'}}}
        self.cat._select = lambda ctx, arg1, *a, **k: {'return': 0, 'hosts': [self.host]}
        self.logins = []
        self.cat._cmd_stdin = lambda ctx, h, path: (self.logins.append(open(path, encoding='utf-8').read())
                                                    or {'return': 0, 'cmd': 'ssh node bash -s < ' + path})
        self.ctx = {'control': {'con': False}}

    def run_with(self, codes, **kwargs):
        answers = iter(codes)
        self.cat._run_local = lambda cmd, **k: next(answers)
        with mock.patch.object(module.time, 'sleep', lambda s: None):
            return self.cat.wait_(self.ctx, 'node', **kwargs)

    def test_one_login_while_the_condition_is_false(self):
        r = self.run_with([{'returncode': 0}], until='! pgrep -f upgrader', every=60, timeout=3600)
        self.assertTrue(r['held'], r)
        self.assertEqual(len(self.logins), 1)
        script = self.logins[0]
        self.assertIn("C='! pgrep -f upgrader'", script)
        self.assertIn('sleep 60', script)
        # the loop's own limit: the time still left of --timeout (a retry gets what is left)
        self.assertRegex(script, r'-ge 3[56]\d\d \]')

    def test_the_time_over_ends_it_and_a_lost_connection_is_tried_again(self):
        r = self.run_with([{'returncode': 3}], until='false', every=5, timeout=60)
        self.assertEqual((r['return'], r['held']), (1, False))
        self.assertIn('did not hold within 60 s', r['error'])
        self.logins.clear()
        r = self.run_with([{'returncode': 255, 'stderr': 'Connection closed by 192.0.2.1 port 22'}, {'returncode': 0}],
                          until='true', every=5, timeout=600)
        self.assertTrue(r['held'])
        self.assertEqual(len(self.logins), 2)
        self.logins.clear()
        r = self.run_with([{'returncode': 255, 'stderr': 'kex_exchange_identification: closed'}] * module.WAIT_RETRIES,
                          until='true', every=5, timeout=600)
        self.assertEqual(r['return'], 1)
        self.assertIn('lost its connection 5 times in a row - kex_exchange_identification: closed', r['error'])

    def test_what_is_refused(self):
        self.assertIn('no condition', self.cat.wait_(self.ctx, 'node')['error'])
        self.assertIn('no host given', self.cat.wait_(self.ctx, None, until='true')['error'])
        self.host['desc']['access']['shell'] = 'powershell'
        self.assertIn('its shell is powershell', self.cat.wait_(self.ctx, 'node', until='true')['error'])
        self.host['type'] = 'adb'
        self.assertIn('type adb', self.cat.wait_(self.ctx, 'node', until='true')['error'])

    @unittest.skipIf(os.name == 'nt' or not shutil.which('sh'), 'the loop runs in a POSIX sh')
    def test_the_loop_itself(self):
        flag = Path(os.environ.get('TMPDIR', '/tmp')) / f'cmeta-wait-test-{os.getpid()}'
        script = module.Category._wait_script(f'test -f {flag}', 1, 30)
        p = subprocess.Popen(['sh', '-c', script], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        subprocess.run(['sh', '-c', f'sleep 2; touch {flag}'])
        try:
            self.assertEqual(p.wait(timeout=20), 0)
        finally:
            flag.unlink()
        p = subprocess.run(['sh', '-c', module.Category._wait_script('false', 1, 2)], capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 3)
        self.assertIn(b'did not hold within 2 s', p.stderr)


if __name__ == '__main__':
    unittest.main()
