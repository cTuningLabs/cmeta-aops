"""A one-off script of cx host (a long command, a --script) is removed at the process's exit even when another process
still holds it for a moment - on Windows the ssh of a jump host keeps the input of the ssh that started it - and the
older ones that an earlier process could not remove go with it."""
import importlib.util
import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('host_temp_script_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
Category = module.Category


class TempScript(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tmpscript')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def touch(self, name, age=0):
        p = os.path.join(self.dir, name)
        with open(p, 'w') as f:
            f.write('x\n')
        if age:
            t = time.time() - age
            os.utime(p, (t, t))
        return p

    def test_a_script_held_a_moment_is_removed_quietly(self):
        p = self.touch('cmeta-host-abc.sh')
        real, calls = os.remove, []

        def busy_twice(path):
            calls.append(path)
            if len(calls) <= 2:
                raise PermissionError(32, 'being used by another process')
            real(path)

        with mock.patch.object(module.os, 'remove', side_effect=busy_twice):
            Category._remove_temp_script(p, pause=0.01)
        self.assertFalse(os.path.exists(p))
        self.assertEqual(calls[:3], [p, p, p])

    def test_a_script_held_longer_stays_without_an_error(self):
        p = self.touch('cmeta-host-abc.sh')
        with mock.patch.object(module.os, 'remove', side_effect=PermissionError(32, 'busy')):
            Category._remove_temp_script(p, tries=3, pause=0.01)
        self.assertTrue(os.path.exists(p))

    def test_old_leftovers_of_this_kind_go_with_it(self):
        p = self.touch('cmeta-host-new.sh')
        old_sh, old_ps1 = self.touch('cmeta-host-old.sh', 2 * 86400), self.touch('cmeta-host-old.ps1', 2 * 86400)
        young = self.touch('cmeta-host-young.sh', 3600)
        other = self.touch('other-old.sh', 2 * 86400)
        Category._remove_temp_script(p)
        self.assertEqual(sorted(os.listdir(self.dir)), sorted([os.path.basename(young), os.path.basename(other)]))
        self.assertFalse(os.path.exists(old_sh) or os.path.exists(old_ps1))

    def test_the_script_is_registered_for_the_exit(self):
        cat = Category.__new__(Category)
        with mock.patch('atexit.register') as reg, mock.patch.object(tempfile, 'tempdir', self.dir):
            r = cat._temp_script('echo hi\n\n')
        self.assertEqual(os.path.dirname(r['path']), self.dir)
        self.assertTrue(os.path.basename(r['path']).startswith('cmeta-host-'))
        self.assertEqual(reg.call_args.args, (Category._remove_temp_script, r['path']))
        with open(r['path'], 'rb') as f:
            self.assertEqual(f.read(), b'echo hi\n')


if __name__ == '__main__':
    unittest.main()
