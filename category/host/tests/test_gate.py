"""The gate of a jump host (files/gate.py, "access: gate:" in the jump host's record): the new connections through it
keep a pace shared by every process of this machine - gap seconds apart, at most per_minute in any 60 seconds - and the
jump host's ssh then runs with the gate's own input and output, the bytes never read by Python."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest

GATE = Path(__file__).parents[1] / 'files' / 'gate.py'
spec = importlib.util.spec_from_file_location('host_gate_test', GATE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class Pace(unittest.TestCase):
    def test_a_start_waits_for_the_gap_and_the_minute(self):
        self.assertEqual(gate.wait_for([], 1000.0, 1, 20), 0)
        self.assertAlmostEqual(gate.wait_for([999.6], 1000.0, 1, 20), 0.6)
        self.assertEqual(gate.wait_for([998.0], 1000.0, 1, 20), 0)
        # 3 a minute: the fourth waits until the first of the last three is a minute old
        self.assertAlmostEqual(gate.wait_for([950.0, 970.0, 990.0], 1000.0, 0, 3), 10.0)
        # starts older than a minute, or in the future (the clock was set back), count for nothing
        self.assertEqual(gate.wait_for([900.0, 930.0, 1500.0], 1000.0, 1, 2), 0)
        # no gap and no count: never a wait
        self.assertEqual(gate.wait_for([999.99] * 50, 1000.0, 0, 0), 0)


class Take(unittest.TestCase):
    def test_processes_of_this_machine_share_the_pace(self, ):
        folder = Path(os.environ.get('TEMP', '/tmp')) / f'cmeta-gate-test-{os.getpid()}'
        folder.mkdir(parents = True, exist_ok = True)
        try:
            starts = []
            lock = threading.Lock()

            def one():
                gate.take(str(folder), 'jump', 0.3, 0, 30)
                with lock:
                    starts.append(time.monotonic())

            threads = [threading.Thread(target = one) for _ in range(4)]
            t0 = time.monotonic()
            [t.start() for t in threads]
            [t.join() for t in threads]
            starts.sort()
            gaps = [b - a for a, b in zip(starts, starts[1:])]
            self.assertTrue(all(g > 0.25 for g in gaps), gaps)
            self.assertGreater(starts[-1] - t0, 0.85)
            self.assertFalse((folder / 'jump.lock').exists())
            # a turn later than max_wait is refused at once, not waited for
            with self.assertRaises(TimeoutError):
                gate.take(str(folder), 'jump', 0, 4, 2)
            # a lock left by a process that died is taken over after STALE_LOCK
            os.mkdir(folder / 'other.lock')
            old = time.time() - gate.STALE_LOCK - 5
            os.utime(folder / 'other.lock', (old, old))
            self.assertLess(gate.take(str(folder), 'other', 1, 0, 10), 5)
        finally:
            for f in folder.iterdir():
                f.rmdir() if f.is_dir() else f.unlink()
            folder.rmdir()

    def test_the_connection_passes_through_untouched_and_its_exit_code_back(self):
        folder = Path(os.environ.get('TEMP', '/tmp')) / f'cmeta-gate-test2-{os.getpid()}'
        try:
            # stand-in for "ssh -W": echoes its input, upper case, as bytes; the gate reads none of them
            echo = 'import sys; d = sys.stdin.buffer.read(); sys.stdout.buffer.write(d.upper()); sys.exit(7)'
            p = subprocess.run([sys.executable, str(GATE), str(folder), 'j', '0.1', '0', '30', '--', sys.executable, '-c', echo],
                               input = b'ssh-2.0 \x00\xff bytes\r\n', capture_output = True, timeout = 60)
            self.assertEqual(p.returncode, 7, p.stderr)
            self.assertEqual(p.stdout, b'SSH-2.0 \x00\xff BYTES\r\n')
            self.assertEqual(p.stderr, b'')
            # its words are refused on stderr, with ssh's code for a failed connection
            p = subprocess.run([sys.executable, str(GATE), str(folder), 'j', 'x', '0', '30', '--', 'ssh'],
                               capture_output = True, timeout = 60)
            self.assertEqual(p.returncode, 255)
            self.assertIn(b'cMeta notice:', p.stderr)
            self.assertEqual(p.stdout, b'')
        finally:
            if folder.exists():
                for f in folder.iterdir():
                    f.unlink()
                folder.rmdir()


if __name__ == '__main__':
    unittest.main()
