"""
The runner of test-on-hosts on one host (the standard library only, Python 3.6+): a throwaway cMeta home in
<root>/home with a repository's tree plugged in - unpacked from a tarball, or a folder used as it is - then each
command in <root>/work, one after the other, then <root>/DONE.

    python3 runner.py <root> <tree.tar.gz | tree folder> "<command>" ["<command>" ...]
    python3 runner.py <root> <tree.tar.gz | tree folder> @commands.json     # the commands as a JSON list in <root>

A command is the words after "cx" ("task run explore-tool-versions yq"); one that starts with "!" is a shell
command of the host (bash or cmd), with TREE, WORK and CMETA_HOME set. Each one writes <root>/work/step-<n>.log
and a line of <root>/work/steps.txt ("<n>: exit <code> in <s> s: <command>").

While a step runs, <root>/work/current.json says which one (step, pid, command, started). A file <root>/stop-step
made meanwhile (test-on-hosts --action=stop-step) ends that step - its whole process tree: each step is a process
group of its own - and the round goes on with the next command ("<n>: stopped in <s> s (asked): <command>").

On Windows the throwaway home keeps its file cache in <root>/fc (clones and large downloads of the tasks that use the
file cache): the cache entries of a home are deep, and Git for Windows refuses a submodule's git folder beyond 220
characters.

Every step runs with a venv of the round activated (<root>/venv: VIRTUAL_ENV, its bin folder first on PATH): a program
that installs Python packages without a venv of its own installs them there, never into the Python the host's cx runs
on (2026-12-24: torch and 25 other packages went into a uv tool's cMeta). Made with this Python's venv module, else
uv; said in steps.txt ("venv: ..."). The round's record (cmeta-test.json, round.venv false: test-on-hosts --venv=no)
leaves it out.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import time


def end_tree(p):
    """End a step and everything it started: its process group (POSIX: TERM, then KILL after 10 s), its process
    tree (Windows: taskkill /T /F)."""
    if os.name == 'nt':
        subprocess.call(['taskkill', '/T', '/F', '/PID', str(p.pid)], stdout = subprocess.DEVNULL, stderr = subprocess.DEVNULL,
                        stdin = subprocess.DEVNULL)
        return
    for sig, seconds in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            return
        try:
            p.wait(seconds)
            return
        except subprocess.TimeoutExpired:
            pass


def round_wants_venv(root):
    """Whether the round asks for its venv: round.venv of its record (cmeta-test.json), true when it says nothing."""
    try:
        with open(os.path.join(root, 'cmeta-test.json'), encoding = 'utf-8') as f:
            return (json.load(f).get('round') or {}).get('venv', True) is not False
    except (OSError, ValueError):
        return True


def make_venv(root, env, work):
    """
    The round's venv (<root>/venv), activated in env for every step: (folder, how) or (None, why not). This Python's
    venv module first, else uv (venv --seed on this Python: a Debian without python3-venv). Kept only when cx still
    answers with it active - a cx started through "env python3" would run on the venv's Python, which has no cMeta.
    """
    venv = os.path.join(root, 'venv')
    bindir = os.path.join(venv, 'Scripts' if os.name == 'nt' else 'bin')
    python = os.path.join(bindir, 'python.exe' if os.name == 'nt' else 'python')
    tries = [[sys.executable, '-m', 'venv', venv]]
    uv = shutil.which('uv')
    if uv:
        tries.append([uv, 'venv', '--seed', '-q', '--python', sys.executable, venv])
    whys = []
    for command in tries:
        how = ' '.join(['python' if command[0] == sys.executable else 'uv'] + command[1:3])
        r = subprocess.run(command, stdout = subprocess.PIPE, stderr = subprocess.STDOUT, stdin = subprocess.DEVNULL,
                           universal_newlines = True)
        if r.returncode == 0 and os.path.isfile(python):
            active = dict(env, VIRTUAL_ENV = venv, PATH = bindir + os.pathsep + env.get('PATH', ''))
            active.pop('PYTHONHOME', None)
            check = subprocess.run('cx --version', shell = True, cwd = work, env = active, stdout = subprocess.DEVNULL,
                                   stderr = subprocess.DEVNULL, stdin = subprocess.DEVNULL)
            if check.returncode == 0:
                env.clear()
                env.update(active)
                return venv, how
            whys.append('%s: cx --version fails with it active' % how)
        else:
            lines = (r.stdout or '').strip().splitlines()
            whys.append('%s: exit %d%s' % (how, r.returncode, (' - ' + lines[-1]) if lines else ''))
        shutil.rmtree(venv, ignore_errors = True)
    return None, '; '.join(whys) or 'no way to make one'


def main():
    root = os.path.abspath(sys.argv[1])
    tree = sys.argv[2]
    commands = sys.argv[3:]

    # A Windows host gets the commands in a file next to the runner: no quoting of cmd.exe or of the Python command
    # line touches them
    if len(commands) == 1 and commands[0].startswith('@'):
        with open(os.path.join(root, commands[0][1:]), encoding = 'utf-8') as f:
            commands = json.load(f)

    home = os.path.join(root, 'home')
    work = os.path.join(root, 'work')

    for path in (home, work, os.path.join(root, 'DONE')):
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
    os.makedirs(home)
    os.makedirs(work)

    # The tree: a tarball made by the task (unpacked here, its one top folder), or a folder of this machine
    if tree.endswith('.tar.gz'):
        with tarfile.open(os.path.join(root, tree)) as tar:
            top = tar.getnames()[0].split('/')[0]
            shutil.rmtree(os.path.join(root, top), ignore_errors = True)
            tar.extractall(root)
        tree = os.path.join(root, top)

    env = dict(os.environ, CMETA_HOME = home, TREE = tree, WORK = work)
    env.pop('CMETA_TEST_SESSION', None)

    steps = os.path.join(work, 'steps.txt')

    # The round's own venv, active in every step (round.venv false of its record: none)
    if round_wants_venv(root):
        venv, how = make_venv(root, env, work)
        with open(steps, 'a') as f:
            f.write(('venv: %s (%s), active in every step\n' % (venv, how)) if venv else
                    ('venv: NONE - %s; a program that installs packages without a venv of its own installs them into '
                     'the Python of cx\n' % how))
    else:
        with open(steps, 'a') as f:
            f.write('venv: none (the round asked for none: --venv=no)\n')
    current = os.path.join(work, 'current.json')
    stop = os.path.join(root, 'stop-step')

    def step(n, command, line):
        # One command: its output in step-<n>.log, its exit code and seconds in steps.txt. A process group of its own,
        # so that a stop asked for it (the file stop-step) ends everything it started and nothing else
        t0 = time.monotonic()
        if os.path.exists(stop):
            os.remove(stop)                     # asked before this step started: not for it
        group = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}
        stopped = False
        with open(os.path.join(work, 'step-%s.log' % n), 'w') as log:
            p = subprocess.Popen(line, shell = True, cwd = work, env = env, stdout = log, stderr = subprocess.STDOUT,
                                 stdin = subprocess.DEVNULL, **group)
            with open(current, 'w') as f:
                json.dump({'step': str(n), 'pid': p.pid, 'command': command,
                           'started': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}, f)
            while True:
                try:
                    code = p.wait(1)
                    break
                except subprocess.TimeoutExpired:
                    if os.path.exists(stop):
                        stopped = True
                        end_tree(p)
                        code = p.wait()
                        break
        for path in (current, stop):
            if os.path.exists(path):
                os.remove(path)
        with open(steps, 'a') as f:
            if stopped:
                f.write('%s: stopped in %d s (asked): %s\n' % (n, round(time.monotonic() - t0), command))
            else:
                f.write('%s: exit %d in %d s: %s\n' % (n, code, round(time.monotonic() - t0), command))

    # A host whose cx sets a home of its own (a wrapper script exporting CMETA_HOME) runs the commands in that home,
    # with what is plugged there: said in steps.txt, and the tree is not plugged into the user's home. An engine
    # older than 0.35.2 has no --print-home and its answer is no folder: the tree is plugged as before
    r = subprocess.run('cx --print-home', shell = True, cwd = work, env = env, stdout = subprocess.PIPE,
                       stderr = subprocess.DEVNULL, stdin = subprocess.DEVNULL, universal_newlines = True)
    lines = r.stdout.strip().splitlines() if r.returncode == 0 else []
    used = lines[-1].strip() if lines else ''
    real = lambda p: os.path.normcase(os.path.realpath(p))

    if used and os.path.isabs(used) and os.path.isdir(used) and real(used) != real(home):
        with open(steps, 'a') as f:
            f.write('home: the host\'s cx keeps its own home %s - the commands run there, with the repositories '
                    'plugged there; the tree is not plugged\n' % used)
    else:
        step('plug', 'repo plug', 'cx repo plug "%s" -q' % tree)

        # Windows: the file cache of this home in the round's own folder - what a task clones or downloads into the
        # file cache (clone-git-to-cache, the Hugging Face tasks) stays out of the home's cache entries, whose paths
        # are deep: Git for Windows refuses a submodule's git folder beyond 220 characters, whatever Windows allows.
        # Removed with the round.
        if os.name == 'nt':
            file_cache = os.path.join(root, 'fc')
            step('file-cache', 'config set task --meta.file_cache=%s' % file_cache,
                 'cx config set task "--meta.file_cache=%s" -q' % file_cache)

    for n, command in enumerate(commands, 1):
        line = command[1:] if command.startswith('!') else 'cx ' + command
        step(n, command, line)

    with open(os.path.join(root, 'DONE'), 'w') as f:
        f.write('done %s\n' % time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))


if __name__ == '__main__':
    main()
