"""cx host screens on a host without cMeta (a testbed's frontend, where the AI sessions page starts a session with the
system's Screen): the listing comes from that Screen; a host with neither says so instead of "no screens" (2026-12-06:
"cx: command not found" was read as an empty listing). On Linux / macOS the script runs in sh with a stand-in Screen."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('host_screens_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ScreensWithoutCx(unittest.TestCase):
    def test_the_script_takes_cx_then_the_systems_screen(self):
        s = module.SCREENS_SCRIPT
        self.assertLess(s.index('command -v cx'), s.index('command -v screen'))
        self.assertIn('timeout 10 screen "$@"', s)
        self.assertIn('neither cMeta nor GNU Screen', s)

    @unittest.skipIf(os.name == 'nt' or not shutil.which('sh'), 'the script runs in a POSIX sh')
    def test_a_host_with_its_own_screen_only(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / 'screen'
            fake.write_text('#!/bin/sh\n[ "$1" = -ls ] && printf "There is a screen on:\\n\\t3316643.shell\\t'
                            '(12/06/2026 07:47:42 PM)\\t(Detached)\\n1 Socket in /run/screen/S-me.\\n" && exit 1\n'
                            'echo "0 shell"\n')
            fake.chmod(0o755)
            env = {'PATH': f'{d}:/usr/bin:/bin', 'HOME': d}
            p = subprocess.run(['sh', '-c', module.SCREENS_SCRIPT], capture_output=True, text=True, env=env, timeout=30)
            got = module.parse_screens(p.stdout)
            self.assertEqual([(x['name'], x['state']) for x in got], [('shell', 'detached')])
            fake.unlink()

            # a host with neither: the PATH holds the empty folder alone - /usr/bin may have a Screen of the system
            # (macOS has 4.00.03 there), and that branch needs only the shell's own commands
            p = subprocess.run([shutil.which('sh'), '-c', module.SCREENS_SCRIPT], capture_output=True, text=True,
                               env={'PATH': d, 'HOME': d}, timeout=30)
            self.assertEqual(p.returncode, 2)
            self.assertIn('neither cMeta nor GNU Screen', p.stderr)
            self.assertNotIn('@@ls', p.stdout)


if __name__ == '__main__':
    unittest.main()
