"""
The gate of a jump host ("access: gate:" in its record): cMeta's own pacing of the new ssh connections through it,
shared by every cx process of this machine. ssh runs it as the ProxyCommand of a host reached through that jump host:

    <python> gate.py <state folder> <jump alias> <gap> <per_minute> <max_wait> -- <the jump host's ssh> -W %h:%p <user@jump>

It waits until a new connection keeps the gate's pace - at least <gap> seconds after the last one started from this
machine, at most <per_minute> started in any 60 seconds - then runs the jump host's ssh with its own input and output:
the connection's bytes never pass through Python. It writes on stderr only, as its stdout is the connection.

Why (2026-12-06): a dozen logins at once through a testbed's access machine, and another dozen soon after, were closed
by it before any login ("Connection closed by <its address> port 22"); a status of the hosts behind it then said
"down" for every one.
"""

import json
import os
import subprocess
import sys
import time

WINDOW = 60.0        # seconds of the per_minute count
STALE_LOCK = 30.0    # seconds after which a lock left by a process that died is taken over


def wait_for(starts, now, gap, per_minute):
    """
    Seconds to wait before a new connection may start (0: now), from the starts of the last minute. The starts are on
    the wall clock (time.time()): they are shared between processes, which have no common monotonic clock; a start in
    the future (the clock was set back) is forgotten, as is one older than a minute.
    """
    recent = sorted(t for t in starts if now - WINDOW < t <= now + 1)
    wait = 0.0
    if recent and gap > 0:
        wait = max(wait, recent[-1] + gap - now)
    if per_minute > 0 and len(recent) >= per_minute:
        wait = max(wait, recent[-per_minute] + WINDOW - now)
    return max(0.0, wait)


def take(folder, name, gap, per_minute, max_wait, say = None):
    """
    A start for a new connection through the gate <name>: waits for its turn (a lock folder - mkdir is atomic on every
    system - around the list of starts in <folder>/<name>.json), records it. -> seconds waited; raises TimeoutError
    after max_wait seconds (the monotonic clock).
    """
    lock = os.path.join(folder, name + '.lock')
    path = os.path.join(folder, name + '.json')
    t0 = time.monotonic()
    said = False
    while True:
        try:
            os.mkdir(lock)
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > STALE_LOCK:
                    os.rmdir(lock)
            except OSError:
                pass
            if time.monotonic() - t0 > max_wait:
                raise TimeoutError(f'the gate {name} stayed locked for {int(max_wait)} s ({lock})')
            time.sleep(0.05)
            continue
        try:
            try:
                with open(path, encoding = 'utf-8') as f:
                    starts = [float(t) for t in json.load(f).get('starts') or []]
            except (OSError, ValueError, TypeError, AttributeError):
                starts = []
            now = time.time()
            wait = wait_for(starts, now, gap, per_minute)
            if wait <= 0:
                keep = [t for t in starts if now - WINDOW < t <= now + 1] + [now]
                tmp = path + '.%d.tmp' % os.getpid()
                with open(tmp, 'w', encoding = 'utf-8') as f:
                    json.dump({'gate': name, 'starts': keep}, f)
                os.replace(tmp, path)
                return time.monotonic() - t0
        finally:
            try:
                os.rmdir(lock)
            except OSError:
                pass
        if time.monotonic() - t0 + wait > max_wait:
            raise TimeoutError(f'the gate {name} would let this connection in after {int(time.monotonic() - t0 + wait)} s, '
                               f'more than its max_wait of {int(max_wait)} s')
        if say and not said and wait > 2:
            say(f'cMeta info: waiting {wait:.0f} s for the gate of {name} (its pace: {gap:g} s apart, '
                f'{per_minute} a minute)')
            said = True
        time.sleep(min(wait, 1.0))


def main(argv):
    if '--' not in argv or argv.index('--') != 6 or len(argv) < 8:
        print('cMeta notice: gate.py <state folder> <jump alias> <gap> <per_minute> <max_wait> -- <ssh command>!',
              file = sys.stderr)
        return 255
    folder, name = argv[1], argv[2]
    try:
        gap, per_minute, max_wait = float(argv[3]), int(argv[4]), float(argv[5])
    except ValueError:
        print(f'cMeta notice: the gate of {name}: gap, per_minute and max_wait are numbers, not {argv[3:6]}!',
              file = sys.stderr)
        return 255
    try:
        os.makedirs(folder, exist_ok = True)
        take(folder, name, gap, per_minute, max_wait, say = lambda text: print(text, file = sys.stderr, flush = True))
    except (OSError, TimeoutError) as e:
        print(f'cMeta notice: {e}!', file = sys.stderr)
        return 255
    # the jump host's ssh with this process's own input and output (handles passed on, nothing read here)
    return subprocess.call(argv[7:], stdin = sys.stdin, stdout = sys.stdout, stderr = sys.stderr)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
