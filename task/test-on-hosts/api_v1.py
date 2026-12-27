"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

test-on-hosts: cx commands run on several hosts at once, each in a throwaway cMeta home with a repository's tree
plugged in (the tree as it is here, released or not), detached from the ssh session; then how they go, their
results collected here, their folders removed. The fleet rounds of the self-tests as one cx task, through cx host
only (push -q, run --script, pull -q) - never hand-written ssh or scp.
"""

import datetime
import fnmatch
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.parse

from task_c36be4b9314a45e0.api.ctask import InitCTask, recorded_process_alive

# The hosts of a round when --hosts is not given: the key "hosts" of the config artifact task-test-on-hosts
# (cx config set task-test-on-hosts --meta.hosts=a,b,c - the test machines of a fleet, never production ones),
# else this machine
CONFIG_CATEGORY = 'config,cc6bfe174be847ed'
CONFIG_ALIAS = 'task-test-on-hosts'
HERE = 'here'
TREE_REPO = 'ctuninglabs@cmeta-aops'
REMOTE_BASE = 'cmeta-tests'          # under the host's login home: every remote test lives there
ROUND_FILE = 'round.json'            # the round as launched (its hosts, instances, refs that failed), in its local folder
SKIP = {'.git', '__pycache__', '.pytest_cache'}
SESSION_ENV = 'CMETA_TEST_SESSION'
TMP_CATEGORY = 'tmp,a2551f6124a34cf3'
TMP_ARTIFACT = 'task-test-on-hosts'  # tmp::task-test-on-hosts of the local repository: the rounds without a test session


# what stop-step says of a host where no step runs (also: a round whose runner is from before 2026-11-24)
NO_STEP = 'no step runs here (or the round was launched before stop-step existed)'


def tar_tree(tree, out):
    """
    The tree as a tarball, without .git, the caches of Python and pytest, and the symbolic links that lead out of the
    tree: a developer's link to another clone (__symlinks/cmeta, git-ignored) means nothing on another machine, and
    the tarfile of Python 3.14 refuses to unpack a link to an absolute path - the round failed on a Windows host
    (2026-10-29).
    """
    import ntpath
    import posixpath

    def keep(info):
        parts = info.name.replace('\\', '/').split('/')
        if set(parts) & SKIP:
            return None
        if info.issym():
            link = info.linkname.replace('\\', '/')
            inside = posixpath.normpath(posixpath.join(posixpath.dirname('/'.join(parts)), link)).split('/')[0] == parts[0]
            if link.startswith('/') or ntpath.splitdrive(link)[0] or not inside:
                return None
        return info

    with tarfile.open(out, 'w:gz') as tar:
        tar.add(tree, arcname = os.path.basename(os.path.normpath(tree)), filter = keep)


def pid_alive(pid):
    """Whether a process of this machine runs (a kernel call on Windows, signal 0 elsewhere)."""
    if pid <= 0:
        return False
    if os.name == 'nt':
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))                  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259    # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie is gone: an ended runner nobody waited for keeps its pid in a container without an init (its state
    # in /proc says Z on Linux) - peek would show it running for ever
    try:
        with open('/proc/%d/stat' % pid, encoding = 'ascii', errors = 'replace') as f:
            state = f.read().rsplit(')', 1)[-1].split()
        if state and state[0] == 'Z':
            return False
    except OSError:
        pass
    return True


def sh_quote(text):
    """A word for bash, in single quotes."""
    return "'" + str(text).replace("'", "'\"'\"'") + "'"


def config_value(cm, key):
    """A key of the config artifact task-test-on-hosts (cx config set task-test-on-hosts --meta.<key>=...), or None."""
    r = cm.access({'category': CONFIG_CATEGORY, 'command': 'read', 'arg1': CONFIG_ALIAS, 'con': False})
    return (r.get('config_cmeta') or {}).get(key) if r.get('return', 1) == 0 else None


def default_hosts(cm):
    """The hosts of a round without --hosts: the key "hosts" of the config artifact task-test-on-hosts (a list stays a
    list: a host's alias may hold commas), else here."""
    hosts = config_value(cm, 'hosts')
    if isinstance(hosts, (list, tuple)):
        return [str(h).strip() for h in hosts if str(h).strip()] or HERE
    return str(hosts).strip() if hosts else HERE


def host_refs(hosts, cm):
    """The hosts of a round: --hosts, else default_hosts - a text split at its commas, a list (YAML, --hosts,=...) as
    it is: a host's alias may hold commas."""
    given = hosts or default_hosts(cm)
    return [str(h).strip() for h in (given if isinstance(given, (list, tuple)) else str(given).split(',')) if str(h).strip()]


def here_dir(cm):
    """
    Where this machine's part of a round runs: <here_dir>/<YYYYMMDD>/<HHMM>.test-on-hosts-<id> (an entry of the test
    place, 2026-12-12), as ~/cmeta-tests/<YYYYMMDD>/<HHMM>.test-on-hosts-<id> on a remote host. The key "here_dir" of
    the config artifact task-test-on-hosts, else this machine's test place (test_session.place of the config "task"),
    else ~/cmeta-tests. A short path on purpose: inside the sandbox of a test session the round's home was too deep for
    MSVC on Windows (object files beyond 260 characters, 2026-10-17) - cx config set task-test-on-hosts
    --meta.here_dir=D:\\cmeta-tests
    """
    folder = config_value(cm, 'here_dir')
    if not folder:
        r = cm.access({'category': CONFIG_CATEGORY, 'command': 'read', 'arg1': 'task', 'con': False})
        place = ((r.get('config_cmeta') or {}).get('test_session') or {}) if r.get('return', 1) == 0 else {}
        folder = place.get('place') if isinstance(place, dict) else None
    return os.path.abspath(os.path.expanduser(str(folder).strip())) if folder else \
        os.path.join(os.path.expanduser('~'), REMOTE_BASE)


def round_entry(rid, when = None):
    """The entry of a round in a test place (the shape of the task test-session, 2026-12-12): <YYYYMMDD>/<HHMM>.test-on-hosts-<id>."""
    when = when or datetime.datetime.now()
    return f'{when:%Y%m%d}/{when:%H%M}.test-on-hosts-{rid}'


def ai_run():
    """The AI run a round is launched in (CMETA_AI_RUN of run-ai: project=<cRef>;conversation=<id>;run=<stamp>), or {}."""
    out = {}
    for part in os.environ.get('CMETA_AI_RUN', '').split(';'):
        key, sep, val = part.partition('=')
        if sep and key.strip():
            out[key.strip()] = urllib.parse.unquote(val)
    return out


def posix_remove(remote):
    """The command that removes a round's folder (below the home) on a Linux or macOS host: "rm -rf", and when that
    leaves something - a tree made read-only, such as a build system's outputs (Bazel's), which "rm -rf" cannot
    empty - once more after its owner is given the rights to its own folders."""
    return f'rm -rf ~/{remote} 2>/dev/null || {{ chmod -R u+rwX ~/{remote}; rm -rf ~/{remote}; }}'


class CTask(InitCTask):
    """
    cx commands on several hosts at once, each in a throwaway cMeta home.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)
        self.instances = {}
        self.failed_refs = {}

    ############################################################
    def run(self,
            ctx: dict,
            action: str = 'launch',       # launch, peek, collect, remove or stop-step (the step that runs now is ended, the round goes on)
            cmds: str = None,             # launch: the commands, separated by ";" - the words after "cx", or "!<shell line>"
            cmds_file: str = None,        # launch: or a file with one command per line (a ";", "&&" or a quote inside a command travels as it is; # lines and empty ones are left out)
            hosts: str = None,            # host aliases separated by "," ("here": this machine; "docker:ubuntu", "podman", "wsl:debian" = an instance of that template here); default: the test hosts
            tree: str = None,             # launch: the repository folder to test (default: the clone of ctuninglabs@cmeta-aops)
            id: str = None,               # the name of the round (default at launch: the time; then required)
            files: str = None,            # collect: only these files of a host's work folder ("*.jsonl,steps.txt" or --files+=)
            to: str = None,               # collect: the folder the results go into (default: <round folder>/collected)
            venv: bool = True,            # launch: each host's steps run in an activated venv of the round (no: in the shell's Python as it is)
    ):
        """
        launch: the tree packed once, pushed with runner.py to ~/cmeta-tests/<id>/ of each host (cx host push -q)
        and started there detached (nohup python3 runner.py, through cx host run --script); "here" runs the same
        runner on this machine, detached, with the tree as it is. peek: each host's state (running or done) and
        its steps. collect: the work folder of each host into <to>/<host> (cx host pull -q). remove: the hosts'
        folders of the round. The round's local folder is in the sandbox of the shell's test session
        (CMETA_TEST_SESSION), else in tmp::task-test-on-hosts of the local repository: test-on-hosts-<id>.
        """

        con = ctx['control'].get('con', False)

        if action not in ('launch', 'peek', 'collect', 'remove', 'stop-step'):
            return self.cm.error(f'test-on-hosts: unknown action "{action}" (launch, peek, collect, remove, stop-step)')
        if action != 'launch' and not id:
            return self.cm.error(f'test-on-hosts --action={action}: name the round (--id=<round>, printed at its launch)')

        rid = id or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        local = self.local_folder(rid)
        if not local:
            return self.cm.error(f'test-on-hosts: no folder for the round here - the artifact tmp::{TMP_ARTIFACT} of the '
                                 f'local repository cannot be made (or start a test session: cx task run test-session --start)')

        # peek, collect and remove without --hosts: the hosts the launch resolved (round.json), so that a ref of an
        # instance is not made again and a ref that failed at the launch is not tried again
        saved = {}
        self.launch_written = 0.0
        if action != 'launch':
            try:
                with open(os.path.join(local, ROUND_FILE), encoding = 'utf-8') as f:
                    saved = json.load(f)
                self.launch_written = os.path.getmtime(os.path.join(local, ROUND_FILE))
            except (OSError, ValueError):
                saved = {}

        # The round's entry on every host (2026-12-12): <place>/<YYYYMMDD>/<HHMM>.test-on-hosts-<id> with its record
        # cmeta-test.json, as every test of the test place (task test-session); round.json says it for peek, collect and
        # remove - a round launched before has ~/cmeta-tests/test-on-hosts-<id>
        self.entry = round_entry(rid) if action == 'launch' else None
        remote = f'{REMOTE_BASE}/{self.entry}' if action == 'launch' else \
            (saved.get('remote') or f'{REMOTE_BASE}/test-on-hosts-{rid}')

        # This machine's part of the round: <here_dir>/<entry> (see here_dir), recorded at the launch; a round launched
        # before 2026-10-17 has it in its local folder
        self.here_root = os.path.join(here_dir(self.cm), *self.entry.split('/')) if action == 'launch' else \
            (saved.get('here_root') or os.path.join(local, HERE))

        # what the launch said per host ("started on ...: pid N", "start failed: ..."): peek and collect read it
        self.launch_started = saved.get('started') or {}

        if saved.get('hosts') and not hosts:
            host_list = list(saved['hosts'])
            self.instances = saved.get('instances') or {}
        else:
            host_list = host_refs(hosts, self.cm)

            # A host ref of the run-on-any-host design (docker[:template], podman[:template], wsl[:template]) is the
            # instance of that template on this machine, made on first use: the round runs inside it, with the tree
            # already mounted there when it is the repository the instance carries. At a launch, a ref that cannot be
            # made (an image that does not build) is said and left out: the rest of a matrix runs
            r = self.resolve_refs(con, host_list, tolerant = action == 'launch')
            if r['return'] > 0: return r
            host_list = r['hosts']
            self.instances = r['instances']
            self.failed_refs = r.get('failed') or {}
            if not host_list:
                return self.cm.error('test-on-hosts: no host to run on' + (f' - every ref failed: {self.failed_refs}' if self.failed_refs else ''))

        if action == 'launch':
            if cmds_file:
                # one command per line: nothing inside a command separates it
                try:
                    with open(os.path.expanduser(str(cmds_file)), encoding = 'utf-8') as f:
                        lines = [l.strip() for l in f.read().splitlines()]
                except OSError as e:
                    return self.cm.error(f'test-on-hosts --cmds_file: {e}')
                cmds = [l for l in lines if l and not l.startswith('#')] + [c.strip() for c in str(cmds or '').split(';') if c.strip()]
            return self.launch(con, rid, local, remote, host_list, cmds, tree, venv = venv)

        if action == 'peek':
            return self.peek(con, rid, local, remote, host_list)

        if action == 'collect':
            return self.collect(con, rid, local, remote, host_list, files, to)

        if action == 'stop-step':
            return self.stop_step(con, rid, local, remote, host_list)

        return self.remove(con, rid, local, remote, host_list)

    ############################################################
    def stop_step(self, con, rid, local, remote, host_list):
        """
        The step that runs now on each host is ended, with everything it started, and the round goes on with its next
        command: the file <root>/stop-step is made where a step runs (work/current.json says which), and the host's
        runner ends that step's process group within a second or two. Nothing is searched by a command line - a
        step's command is also part of the runner's own. A host where no step runs is said and left alone.
        """
        asked = {}
        for h in host_list:
            if h == HERE:
                root = self.here_root_of(local)
                current = os.path.join(root, 'work', 'current.json')
                try:
                    with open(current, encoding = 'utf-8') as f:
                        text = f.read().strip()
                    with open(os.path.join(root, 'stop-step'), 'w') as f:
                        f.write('asked\n')
                except OSError:
                    text = NO_STEP
            elif self.is_windows(h):
                import tempfile
                script_dir = tempfile.mkdtemp(prefix = f'cmeta-stop-{rid}-')
                script = os.path.join(script_dir, 'stop.ps1')
                with open(script, 'w', encoding = 'utf-8', newline = '\n') as f:
                    f.write(f"$ROOT = Join-Path $HOME '{remote.replace('/', chr(92))}'\n"
                            'if (Test-Path -LiteralPath "$ROOT\\work\\current.json") {\n'
                            '    Get-Content -LiteralPath "$ROOT\\work\\current.json"\n'
                            '    Set-Content -LiteralPath "$ROOT\\stop-step" -Value asked\n'
                            f"}} else {{ '{NO_STEP}' }}\n")
                r = self.host('run', arg1 = h, script = script, capture = True)
                shutil.rmtree(script_dir, ignore_errors = True)
                text = (r.get('outputs') or {}).get(h, {}).get('stdout', '').strip() if r['return'] == 0 else f'unreachable: {r.get("error")}'
            else:
                import tempfile
                script_dir = tempfile.mkdtemp(prefix = f'cmeta-stop-{rid}-')
                script = os.path.join(script_dir, 'stop.sh')
                with open(script, 'w', encoding = 'utf-8', newline = '\n') as f:
                    f.write('#!/bin/bash\n'
                            f'ROOT="$HOME/{remote}"\n'
                            'if [ -f "$ROOT/work/current.json" ]; then cat "$ROOT/work/current.json"; echo; : > "$ROOT/stop-step"\n'
                            f'else echo "{NO_STEP}"; fi\n'
                            'true\n')
                r = self.host('run', arg1 = h, script = script, capture = True)
                shutil.rmtree(script_dir, ignore_errors = True)
                text = (r.get('outputs') or {}).get(h, {}).get('stdout', '').strip() if r['return'] == 0 else f'unreachable: {r.get("error")}'

            step = None
            for line in text.splitlines():
                if line.strip().startswith('{'):
                    try:
                        step = json.loads(line.strip())
                    except ValueError:
                        step = None
            asked[h] = {'stopping': bool(step), 'step': step, 'said': '' if step else (text.splitlines() or [NO_STEP])[-1]}
            if con:
                print (f'  {h}: ' + (f'step {step.get("step")} is being stopped ({step.get("command")}); the round goes on with its next command'
                                     if step else asked[h]['said']))

        return {'return': 0, 'id': rid, 'asked': asked}

    ############################################################
    def launch(self, con, rid, local, remote, host_list, cmds, tree, venv = True):
        commands = list(cmds) if isinstance(cmds, list) else [c.strip() for c in str(cmds or '').split(';') if c.strip()]
        if not commands:
            return self.cm.error('test-on-hosts: nothing to run (--cmds="task run explore-tool-versions yq;...", or --cmds_file=<a file, one command per line>)')

        if not tree:
            r = self.cm.access({'category': 'repo', 'command': 'find', 'arg1': TREE_REPO, 'con': False})
            if self.cm.catch_error(r): return r
            tree = r['artifacts'][0]['path']
        tree = os.path.abspath(tree)
        if not os.path.isdir(tree):
            return self.cm.error(f'test-on-hosts: the tree "{tree}" is not a folder')

        os.makedirs(local, exist_ok = True)
        runner = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runner.py')
        remote_hosts = [h for h in host_list if h != HERE]

        # The record of the round's entry on each host (cmeta-test.json of the test place, 2026-12-12): what the round
        # runs, from where, for which AI run; the place's retention keeps it its days
        entry = getattr(self, 'entry', None) or remote.split('/', 1)[-1]
        now = datetime.datetime.now().astimezone()
        test_record = os.path.join(local, 'cmeta-test.json')
        rec = {'format': 'cmeta-test/1', 'id': entry, 'type': 'test-on-hosts', 'title': f'test-on-hosts round {rid}',
               'why': 'the commands of the round: ' + '; '.join(commands)[:400], 'status': 'running',
               'started': now.isoformat(timespec = 'seconds'), 'for': {'ai_run': ai_run()} if ai_run() else {},
               'validated': [], 'went_wrong': [], 'keep': False,
               'round': {'id': rid, 'launched_from': platform.node(), 'commands': commands, 'venv': bool(venv)}}
        with open(test_record, 'w', encoding = 'utf-8', newline = '\n') as f:
            json.dump(rec, f, indent = 2, ensure_ascii = False)

        if con:
            print ('')
            print (f'cMeta info: round {rid}: {len(commands)} command{"s" if len(commands) != 1 else ""} on '
                   f'{", ".join(host_list)}, the tree {tree}')

        started = {}

        def launcher_for(tree_arg, wsl = False):
            """
            launch.sh: the runner started detached, with the tree as a tarball or as a folder inside. Through
            ssh "nohup ... &" survives the session; inside a WSL distribution only a new session does (setsid -f):
            a process in the launching session's group is gone with wsl.exe (seen 2026-10-16).
            """
            path = os.path.join(local, ('launch-wsl.sh' if wsl else 'launch.sh') if tree_arg == 'tree.tar.gz' else
                                ('launch-wsl-mounted.sh' if wsl else 'launch-mounted.sh'))
            words = f'"$PY" "$ROOT/runner.py" "$ROOT" {sh_quote(tree_arg)} ' + ' '.join(sh_quote(c) for c in commands)
            with open(path, 'w', encoding = 'utf-8', newline = '\n') as f:
                f.write('#!/bin/bash\n'
                        f'# test-on-hosts round {rid}: the runner started detached from the launching session\n\n'
                        f'ROOT="$HOME/{remote}"\n'
                        'cd "$ROOT" || { echo "start failed: no $ROOT on this host"; exit 1; }\n\n'
                        '# the Python: the one the host\'s cx runs on - the round\'s venv is made from it, so that what a step\n'
                        '# installs fits the Python of cMeta (2026-12-25: a Jetson Nano\'s system python3 is 3.6; a bare\n'
                        '# container has none, 2026-10-30) - else the system python3 (an older cx names no python path)\n'
                        'PY=$(cx --version 2>/dev/null | sed -n "s/.*python path: *//p" | head -1)\n'
                        '{ [ -n "$PY" ] && [ -x "$PY" ]; } || PY=$(command -v python3)\n'
                        '[ -n "$PY" ] || { echo "start failed: no python3, and cx --version names no python"; exit 1; }\n\n')
                if wsl:
                    f.write(f'setsid -f {words} > "$ROOT/run.out" 2>&1 < /dev/null\n'
                            'echo "started on $(hostname 2>/dev/null || cat /etc/hostname 2>/dev/null) (a new session)"\n')
                else:
                    f.write(f'nohup {words} > "$ROOT/run.out" 2>&1 < /dev/null &\n'
                            'echo "started on $(hostname 2>/dev/null || cat /etc/hostname 2>/dev/null): pid $!"\n')
            return path

        def windows_launcher():
            """
            launch-windows.ps1: the runner started through WMI - a process Win32_Process.Create starts is no part of
            the ssh session, which takes its own children along when it ends. The commands come from commands.json,
            so that no quoting of cmd.exe or of a Python command line touches them; the Python is the one the host's
            cx runs on (cx --version), never a bare "python" (a Store stub on Windows), and cx's folder leads PATH.
            """
            path = os.path.join(local, 'launch-windows.ps1')
            with open(path, 'w', encoding = 'utf-8', newline = '\n') as f:
                f.write(f'# test-on-hosts round {rid}: the runner started detached from the launching session\n\n'
                        f"$ROOT = Join-Path $HOME '{remote.replace('/', chr(92))}'\n"
                        'Set-Location -LiteralPath $ROOT\n\n'
                        "$py = ((cx --version 2>$null | Select-String 'cMeta python path:' | Select-Object -First 1).Line -replace '.*python path:\\s*', '').Trim()\n"
                        "if (-not $py) { 'start failed: cx --version names no python'; exit 1 }\n"
                        '$bin = Split-Path -Parent (Get-Command cx).Source\n\n'
                        """$line = 'cmd.exe /c "set "PATH=' + $bin + ';%PATH%" && "' + $py + '" "' + $ROOT + '\\runner.py" "' + $ROOT + '" tree.tar.gz @commands.json > "' + $ROOT + '\\run.out" 2>&1"'\n"""
                        '$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $line; CurrentDirectory = $ROOT }\n'
                        'if ($r.ReturnValue -ne 0) { "start failed: Win32_Process.Create returned $($r.ReturnValue)"; exit 1 }\n'
                        '"started on $($env:COMPUTERNAME): pid $($r.ProcessId)"\n')
            return path

        # Where an instance mounts the tree already, nothing is pushed but the runner - the paths compared as they
        # really are (the Mac's ~/CMETA is a link onto its external drive, which the instance mounts by its real path)
        real = lambda p: os.path.normcase(os.path.realpath(p)) if p else ''
        inside_of = {h: (self.instances.get(h, {}).get('tree_inside') or '')
                     if real(tree) == real(self.instances.get(h, {}).get('tree_local')) else '' for h in remote_hosts}

        # The tree once, for every remote host that does not carry it already
        tarball = os.path.join(local, 'tree.tar.gz')
        if any(not inside_of[h] for h in remote_hosts):
            tar_tree(tree, tarball)

        # A Windows host reads the commands from a file (see windows_launcher)
        windows = {h: self.is_windows(h) for h in remote_hosts}
        commands_json = os.path.join(local, 'commands.json')
        if any(windows.values()):
            with open(commands_json, 'w', encoding = 'utf-8') as f:
                json.dump(commands, f)

        for h in remote_hosts:
            inside = inside_of[h]
            files = ([runner] if inside else [tarball, runner]) + [test_record]
            if windows[h]:
                files.append(commands_json)
            for path in files:
                r = self.host('push', arg1 = h, arg2 = path, to = f'{remote}/{os.path.basename(path)}')
                if r['return'] > 0:
                    started[h] = f'push failed: {r.get("error")}'
                    break
            else:
                launcher = windows_launcher() if windows[h] else launcher_for(inside or 'tree.tar.gz', wsl = self.is_wsl(h))
                r = self.host('run', arg1 = h, script = launcher, capture = True)
                out = (r.get('outputs') or {}).get(h, {}).get('stdout', '')
                started[h] = out.strip().splitlines()[-1] if r['return'] == 0 and out.strip() else f'start failed: {r.get("error")}'
                if inside:
                    started[h] += f' (the tree mounted at {inside})'

            if con:
                print (f'  {h}: {started[h]}')

        # This machine: the same runner, detached, with the tree as it is, in <here_dir>/test-on-hosts-<id>
        if HERE in host_list:
            root = self.here_root_of(local)
            os.makedirs(root, exist_ok = True)
            shutil.copyfile(test_record, os.path.join(root, 'cmeta-test.json'))
            flags = {'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' \
                    else {'start_new_session': True}
            with open(os.path.join(root, 'run.out'), 'w') as out:
                p = subprocess.Popen([sys.executable, runner, root, tree] + commands, stdout = out, stderr = subprocess.STDOUT,
                                     stdin = subprocess.DEVNULL, cwd = root, **flags)
            started[HERE] = f'started here: pid {p.pid}'
            if con:
                print (f'  {HERE}: {started[HERE]}')

        # The round as launched, for peek / collect / remove without --hosts
        record = {'id': rid, 'hosts': host_list, 'instances': self.instances, 'failed_refs': self.failed_refs,
                  'commands': commands, 'tree': tree, 'started': started,
                  'here_root': self.here_root_of(local) if HERE in host_list else None, 'remote': remote,
                  'launched': datetime.datetime.now().astimezone().isoformat(timespec = 'seconds')}
        with open(os.path.join(local, ROUND_FILE), 'w', encoding = 'utf-8') as f:
            json.dump(record, f, indent = 2)

        if con:
            for ref, why in self.failed_refs.items():
                print (f'  {ref}: NOT made - {why}')
            print ('')
            print (f'cMeta info: then: cx task run test-on-hosts --action=peek --id={rid}')

        return {'return': 0, 'id': rid, 'local': local, 'remote': remote, 'started': started, 'failed_refs': self.failed_refs}

    ############################################################
    def peek(self, con, rid, local, remote, host_list):
        # The helper script in a folder of its own: a peek from another directory than the round's (no test session
        # in the shell) made a test-on-hosts-<id> folder there just for it - also inside a repository (2026-10-17)
        import tempfile
        script_dir = tempfile.mkdtemp(prefix = f'cmeta-peek-{rid}-')
        script = os.path.join(script_dir, 'peek.sh')
        # A round without DONE is running only while its runner is: a runner that never started (no python3 in a
        # bare container, its files elsewhere) was "running" for ever (2026-10-30). The runner is found by its command
        # line, which holds $ROOT/runner.py - pgrep, else /proc (a bare image has no procps)
        with open(script, 'w', encoding = 'utf-8', newline = '\n') as f:
            f.write('#!/bin/bash\n'
                    f'ROOT="$HOME/{remote}"\n'
                    'alive() {\n'
                    '    if command -v pgrep >/dev/null 2>&1; then pgrep -f -- "$ROOT/runner.py" >/dev/null; return; fi\n'
                    '    for p in /proc/[0-9]*/cmdline; do tr "\\000" " " < "$p" 2>/dev/null | grep -qF -- "$ROOT/runner.py" && return 0; done\n'
                    '    return 1\n'
                    '}\n'
                    'if [ -f "$ROOT/DONE" ]; then cat "$ROOT/DONE"\n'
                    'elif alive; then echo running\n'
                    'elif [ -f "$ROOT/work/steps.txt" ]; then echo "stopped: the runner ended before its last command"\n'
                    'else echo "not started"; fi\n'
                    'cat "$ROOT/work/steps.txt" 2>/dev/null\n'
                    '[ -f "$ROOT/DONE" ] || [ ! -s "$ROOT/run.out" ] || tail -n 3 "$ROOT/run.out" | sed "s/^/run.out: /"\n'
                    'true\n')
        # the same for a Windows host, whose shell is PowerShell
        windows_script = os.path.join(script_dir, 'peek.ps1')
        with open(windows_script, 'w', encoding = 'utf-8', newline = '\n') as f:
            f.write(f"$ROOT = Join-Path $HOME '{remote.replace('/', chr(92))}'\n"
                    "$runner = Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains(\"$ROOT\\runner.py\") }\n"
                    "if (Test-Path \"$ROOT\\DONE\") { Get-Content \"$ROOT\\DONE\" }\n"
                    "elseif ($runner) { 'running' }\n"
                    "elseif (Test-Path \"$ROOT\\work\\steps.txt\") { 'stopped: the runner ended before its last command' }\n"
                    "else { 'not started' }\n"
                    "if (Test-Path \"$ROOT\\work\\steps.txt\") { Get-Content \"$ROOT\\work\\steps.txt\" }\n"
                    "if (-not (Test-Path \"$ROOT\\DONE\") -and (Test-Path \"$ROOT\\run.out\")) { Get-Content \"$ROOT\\run.out\" -Tail 3 | ForEach-Object { \"run.out: $_\" } }\n")
        try:
            return self._peek(con, rid, local, remote, host_list, script, windows_script)
        finally:
            import shutil
            shutil.rmtree(script_dir, ignore_errors = True)

    def _peek(self, con, rid, local, remote, host_list, script, windows_script = None):
        states = {}
        started = getattr(self, 'launch_started', None) or {}
        for h in host_list:
            if h == HERE:
                root = self.here_root_of(local)
                text = ''
                if not os.path.isdir(root):
                    # (the round was launched from another directory or test session: its part here is elsewhere)
                    text = f'unknown: this machine\'s part of the round is not in {root} - peek from the shell of the round\'s test session or from the directory it was launched in\n'
                for name in (('DONE', os.path.join('work', 'steps.txt')) if not text else ()):
                    path = os.path.join(root, name)
                    if os.path.isfile(path):
                        with open(path, encoding = 'utf-8', errors = 'replace') as f:
                            text += f.read()
                    elif name == 'DONE':
                        # the runner here, by the pid the launch recorded ("started here: pid N"); a round without one
                        # (launched before 2026-10-30) is running, as it was always said
                        pid = str(started.get(HERE) or '').rpartition('pid ')[2].strip()
                        # the runner the launch recorded - not a process that got its number since (a reboot)
                        written = getattr(self, 'launch_written', 0.0)
                        if not pid.isdigit() or (recorded_process_alive(int(pid), written, pid_alive) if written
                                                 else pid_alive(int(pid))):
                            text += 'running\n'
                        elif os.path.isfile(os.path.join(root, 'work', 'steps.txt')):
                            text += 'stopped: the runner ended before its last command\n'
                        else:
                            text += 'not started\n'
            else:
                use = windows_script if windows_script and self.is_windows(h) else script
                r = self.host('run', arg1 = h, script = use, capture = True)
                text = (r.get('outputs') or {}).get(h, {}).get('stdout', '') if r['return'] == 0 else f'unreachable: {r.get("error")}\n'

            lines = [l for l in text.splitlines() if l.strip()]
            # a host where the launch itself failed says why (the push, the launcher's own words)
            launch = str(started.get(h) or '')
            if lines and lines[0] == 'not started' and launch.startswith(('start failed', 'push failed')):
                lines[0] = f'not started: {launch}'
            state = lines[0].split(':')[0].split()[0] if lines else 'unknown'
            if lines and lines[0].startswith('not started'):
                state = 'not started'
            states[h] = {'done': state == 'done', 'state': state, 'lines': lines}
            if con:
                print ('')
                print (f'=== {h}')
                for line in lines:
                    print (f'  {line}')

        done = all(s['done'] for s in states.values())
        # nothing runs any more: a host that did not start or whose runner died will not finish either
        finished = all(s['state'] in ('done', 'not started', 'stopped') for s in states.values())
        if con:
            print ('')
            if done:
                print (f'cMeta info: round {rid}: done everywhere')
            elif finished:
                left = ', '.join(f'{h} ({s["state"]})' for h, s in states.items() if not s['done'])
                print (f'cMeta info: round {rid}: finished - not done on {left}')
            else:
                print (f'cMeta info: round {rid}: still running somewhere')

        return {'return': 0, 'id': rid, 'done': done, 'finished': finished, 'hosts': states}

    ############################################################
    def collect(self, con, rid, local, remote, host_list, files, to):
        target = os.path.abspath(to or os.path.join(local, 'collected'))
        # "a,b" or a list (--files+=a --files+=b, the way lists are given): a list was read as its own text and
        # matched nothing (2026-12-12)
        items = files if isinstance(files, (list, tuple)) else str(files or '').split(',')
        patterns = [str(p).strip() for p in items if str(p).strip()]
        collected = {}

        for h in host_list:
            dest = os.path.join(target, h)
            if h == HERE:
                work = os.path.join(self.here_root_of(local), 'work')
                if not os.path.isdir(work):
                    # (the round was launched from another directory or test session: nothing to copy from here)
                    collected[h] = f'not found: this machine\'s part of the round is not in {work} - collect from the shell of the round\'s test session or from the directory it was launched in'
                    if con:
                        print (f'  {h}: {collected[h]}')
                    continue
                count = 0
                for folder, _, names in os.walk(work):
                    for name in names:
                        if patterns and not any(fnmatch.fnmatch(name, p) for p in patterns):
                            continue
                        rel = os.path.relpath(os.path.join(folder, name), work)
                        os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok = True)
                        shutil.copy2(os.path.join(folder, name), os.path.join(dest, rel))
                        count += 1
                collected[h] = f'{count} files'
            else:
                launch = str((getattr(self, 'launch_started', None) or {}).get(h) or '')
                if launch.startswith(('start failed', 'push failed')):
                    # the round never ran there: nothing to copy (the pull's own error said less)
                    collected[h] = f'nothing to collect: the round did not start there ({launch})'
                    if con:
                        print (f'  {h}: {collected[h]}')
                    continue
                r = self.host('pull', arg1 = h, arg2 = f'{remote}/work', to = dest, files = ','.join(patterns) or None)
                collected[h] = 'ok' if r['return'] == 0 else f'failed: {r.get("error")}'

            if con:
                print (f'  {h}: {collected[h]} -> {dest}')

        return {'return': 0, 'id': rid, 'to': target, 'hosts': collected}

    ############################################################
    def remove(self, con, rid, local, remote, host_list):
        removed = {}
        for h in host_list:
            if h == HERE:
                root = self.here_root_of(local)
                # The engine's delete: shutil.rmtree cannot remove the read-only files of a git clone on Windows (the
                # objects of a clone in the round's cache), and the round stayed on disk (2026-10-17)
                if os.path.isdir(root):
                    self.cm.utils.files.safe_delete_directory(root)
                removed[h] = not os.path.exists(root)
            elif self.is_windows(h):
                # PowerShell knows no "rm -rf"; the folder is removed as a whole, its read-only files included
                import tempfile
                script_dir = tempfile.mkdtemp(prefix = f'cmeta-remove-{rid}-')
                script = os.path.join(script_dir, 'remove.ps1')
                with open(script, 'w', encoding = 'utf-8', newline = '\n') as f:
                    f.write(f"$ROOT = Join-Path $HOME '{remote.replace('/', chr(92))}'\n"
                            'if (Test-Path -LiteralPath $ROOT) { Remove-Item -LiteralPath $ROOT -Recurse -Force }\n'
                            'if (Test-Path -LiteralPath $ROOT) { exit 1 }\n')
                r = self.host('run', arg1 = h, script = script, capture = True)
                shutil.rmtree(script_dir, ignore_errors = True)
                removed[h] = r['return'] == 0
            else:
                r = self.host('run', arg1 = h, arg2 = posix_remove(remote), capture = True)
                removed[h] = r['return'] == 0

            if con:
                print (f'  {h}: ' + ('removed' if removed[h] else 'NOT removed'))

        return {'return': 0, 'id': rid, 'removed': removed}

    ############################################################
    def resolve_refs(self, con, host_list, tolerant = False):
        """
        The host list with every ref of a template instance (docker[:template], podman[:template], wsl[:template],
        and the --on_* words after it: "docker:debian --on_template.os_version=13") replaced by the instance's
        alias, made or found through get-host--docker / get-host--wsl; for each instance, where the tree repository
        (ctuninglabs@cmeta-aops) is mounted inside, so that a round runs on it without a push. Tolerant (a launch): a
        ref that cannot be made goes into 'failed' with its error, the others go on.
        """
        hosts, instances, failed = [], {}, {}
        for ref in host_list:
            words = ref.split()
            head = words[0]
            engine, _, template = head.partition(':')
            if engine not in ('docker', 'podman', 'wsl'):
                hosts.append(ref)
                continue
            options = {}
            for w in words[1:]:
                if w.startswith('--on_') and '=' in w:
                    k, _, v = w[5:].partition('=')
                    if k.startswith('template.'):
                        options.setdefault('template', {})[k[9:]] = v
                    else:
                        options[k] = v
            task = 'get-host--wsl' if engine == 'wsl' else 'get-host--docker'
            ii = {'category': 'task', 'command': 'run', 'arg1': task, 'name': template or 'ubuntu',
                  'template': options.get('template') or {}, 'instance': options.get('instance', ''),
                  'repos': options.get('repos', ''), 'con': con, 'quiet': True}
            if engine != 'wsl':
                ii['engine'] = engine
                ii['arch'] = options.get('arch', '')
                ii['compute'] = options.get('compute', 'cpu')
            r = self.cm.access(ii)
            if r['return'] > 0:
                if not tolerant:
                    return r
                failed[ref] = str(r.get('error', ''))[-300:]
                if con:
                    print (f'  {ref}: NOT made - {failed[ref]}')
                continue
            alias = r['host']
            hosts.append(alias)
            # the tree repository inside the instance, from its host artifact
            rh = self.cm.access({'category': 'host', 'command': 'find', 'arg1': alias, 'con': False})
            mounts = []
            if rh['return'] == 0 and rh.get('artifacts'):
                rd = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(rh['artifacts'][0]['path'], '_desc'))
                mounts = ((rd.get('data') or {}).get('mounts') or []) if rd['return'] == 0 else []
            inst = {'ref': ref, 'engine': engine}
            for m in mounts:
                if m.get('repo') == TREE_REPO and m.get('kind') != 'data':
                    inst['tree_inside'] = m.get('inside')
                    inst['tree_local'] = m.get('path')
            instances[alias] = inst
            if con:
                print (f'  {ref} -> {alias}' + (f' (the tree mounted at {inst["tree_inside"]})' if inst.get('tree_inside') else ''))
        return {'return': 0, 'hosts': hosts, 'instances': instances, 'failed': failed}

    ############################################################
    def is_wsl(self, h):
        """A WSL distribution - an instance made by get-host--wsl, or a host artifact of type wsl (a distribution of the
        user's): there only a new session (setsid) outlives the wsl.exe session that started the runner."""
        if self.instances.get(h, {}).get('engine') == 'wsl':
            return True
        return str(self.host_desc(h).get('type') or '') == 'wsl'

    def is_windows(self, h):
        """A Windows host reached over ssh (its os, or the PowerShell / cmd shell of its access): its launcher, peek and
        removal are PowerShell, not bash. A WSL distribution or a container of a Windows machine is not one."""
        if h in self.instances:
            return False
        d = self.host_desc(h)
        shell = str((d.get('access') or {}).get('shell') or '').strip().lower()
        return d.get('type') == 'ssh' and (str(d.get('os') or '').lower() == 'windows' or shell in ('powershell', 'pwsh', 'cmd'))

    def host_desc(self, h):
        """The _desc of a host artifact ({} when there is none)."""
        r = self.cm.access({'category': 'host', 'command': 'find', 'arg1': h, 'con': False})
        if r.get('return', 1) > 0 or not r.get('artifacts'):
            return {}
        rd = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(r['artifacts'][0]['path'], '_desc'))
        return (rd.get('data') or {}) if rd.get('return', 1) == 0 else {}

    ############################################################
    def host(self, command, **params):
        """cx host <command> ... -q: no question (rclone is set up again when the cache was cleaned)."""
        p = {'category': 'host', 'command': command, 'con': False, 'quiet': True}
        p.update({k: v for k, v in params.items() if v is not None})
        return self.cm.access(p)

    ############################################################
    def here_root_of(self, local):
        """This machine's part of the round: set by run() (here_dir, or round.json), else in the local folder."""
        return getattr(self, 'here_root', None) or os.path.join(local, HERE)

    ############################################################
    def local_folder(self, rid):
        """
        test-on-hosts-<id> in the sandbox of the shell's test session, else in tmp::task-test-on-hosts of the local
        repository (made on first use) - never in the current directory, where the rounds launched from a drive's root
        left their tarballs (D:\\test-on-hosts-*, 2026-10-30). A round launched there before keeps its folder: one
        with round.json in the current directory is the round's. None when the tmp artifact cannot be made.
        """
        name = f'test-on-hosts-{rid}'
        session = os.environ.get(SESSION_ENV, '').strip()
        if session:
            r = self.cm.access({'category': 'task', 'command': 'run', 'arg1': 'test-session', 'id': session,
                                'print': 'sandbox', 'con': False, 'quiet': True})
            if r['return'] == 0 and r.get('sandbox'):
                return os.path.join(r['sandbox'], name)

        before = os.path.join(os.getcwd(), name)
        if os.path.isfile(os.path.join(before, ROUND_FILE)):
            return before

        ref = 'local:' + TMP_ARTIFACT
        r = self.cm.access({'category': TMP_CATEGORY, 'command': 'find', 'arg1': ref, 'con': False})
        if r['return'] == 0 and r.get('artifacts'):
            return os.path.join(r['artifacts'][0]['path'], name)
        if r['return'] in (0, 16):
            r = self.cm.access({'category': TMP_CATEGORY, 'command': 'create', 'arg1': ref, 'yaml': True, 'con': False,
                                'quiet': True, 'tags': ['test-on-hosts', 'rounds', 'cmeta-aops'],
                                'meta': {'desc': 'The local folders of the test-on-hosts rounds launched without a test '
                                                 'session (CMETA_TEST_SESSION): test-on-hosts-<id>/ with round.json, the '
                                                 'tarball of the tree, the launchers and the collected results.'}})
            if r['return'] == 0 and r.get('path'):
                return os.path.join(r['path'], name)
        return None
