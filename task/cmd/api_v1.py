"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import platform
import time

from task_c36be4b9314a45e0.api.ctask import InitCTask
from task_c36be4b9314a45e0.api import deadlines

class CTask(InitCTask):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)


    ############################################################
    def run(self,
            ctx: dict,        # cMeta context
            cmd: str = "",
            cmds: list = None,
            chdir: str = None,
            chdir_and_stay: str = None,
            mkdir: str = None,
            env: dict = {},
            genv: dict = {},
            timeout: int = None,
            capture_output: bool = False,
            capture_env: bool = False,
            fail_if_nonzero_return_code: bool = True,
            text_cmd: str = 'RUN:',
            print_env_keys: list = None,
            print_extra_line: bool = True,
            print_line_in_verbose: bool = False,
            print_cur_dir: bool = False,
            hide_in_cmd: list = None,
            hide_in_env: list = None,
            unparsed: list = [],
            save_script: str = None,
            open_shell: bool = None,
            open_shell_after: bool = None,
            clean_files: list = None,
            skip_print_env: bool = True,
    ):

        """
        Args:
            timeout (int): Seconds after which the command and all its subprocesses are stopped
                (a process group on Linux and macOS, a Job Object on Windows); each command of
                `cmds` gets the full time. None, 0 or "" (the default): no limit.

        Returns:
            dict: A cMeta dictionary with the following keys:
                - **return** (int): 0 if success, >0 if error.
                - **error** (str): Error message if `return > 0`.
                - **timed_out** (bool): True if the timeout stopped the command (with
                  `fail_if_nonzero_return_code=False`; otherwise the task fails).


        """
        self.logger.debug("RUNNING TASK run")

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)

        space = '  ' * (ctx['tasks']['nested_call'] + 1) if verbose else ''

        _global = ctx['tasks']['global']
        _aggregated = ctx['tasks']['aggregated']

        os_env = _global['host']['os_env']
        envs = _aggregated.get('env', {})

        # A result of the host task that came from a file (the task run with a cache) has an os_env without the
        # variables that carry a secret - no file keeps them, and the result names them in its record: the command
        # gets them from this process, where it has them (ctask.py, "What a file keeps of an environment")
        left_out = (_global['host'].get('_env_left_out') or {}).get('os_env') if isinstance(_global['host'].get('_env_left_out'), dict) else None
        if isinstance(left_out, dict) and any(name not in os_env and name in os.environ for name in left_out):
            os_env = dict(os_env, **{name: os.environ[name] for name in left_out if name not in os_env and name in os.environ})

#        print ('===')
#        print ('os_env_PATH=', os_env.get('PATH'))
#        print ('===')
#        print ('os_env_+PATH=', os_env.get('+PATH'))

#        print ('===')
#        print ('envs_PATH=', envs.get('PATH'))
#        print ('===')
#        print ('envs_+PATH=', envs.get('+PATH'))
#
#        print ('===')
#        print ('env_PATH=', env.get('PATH'))
#        print ('===')
#        print ('env_+PATH=', env.get('+PATH'))

        cur_dir = os.getcwd()

        if mkdir:
            if con and verbose:
                print ('')
                print (f'{space}INFO: mkdir -p "{chdir}"')
            os.makedirs(mkdir, exist_ok=True)

        if chdir:
            if con and verbose:
                print ('')
                print (f'{space}INFO: cd "{chdir}"')
            os.chdir(chdir)
        elif chdir_and_stay:
            if con and verbose:
                print ('')
                print (f'{space}INFO: cd "{chdir_and_stay}"')
            os.chdir(chdir_and_stay)

        if unparsed:
            for u in unparsed:
                if cmd != '':
                    cmd += ' '

                cmd += self.cm.utils.files.quote_path(u)

        # THE DECOUPLED RUN (--cmd_prepare / --cmd_resume / --cmd_shell of the call): this step's part, if it is the
        # step named; 'stopped': a step before was prepared and this one does not run
        decoupled = self.decoupled_mode(ctx)

        if decoupled == 'stopped':
            if chdir:
                os.chdir(cur_dir)
            return {'return': 0, 'returncode': 0, 'stdout': '', 'stderr': '', 'decoupled_stopped': True}

        # (a step resumed keeps the outputs that the run by hand made)
        if clean_files and decoupled != 'resume':
            for cf in clean_files:
               if os.path.isfile(cf):
                   os.remove(cf)

        if save_script and con and verbose:
            save_script = save_script.replace('//', os.sep)
            print ('')
            print (f'{space}INFO: saving script to "{save_script}"')

        if con and verbose and print_line_in_verbose:
            print ('='*80)

        # No limit for None, 0 or "" (from the command line the value comes as a string)
        timeout = deadlines.seconds(timeout)

        # A deadline of the phase this command runs in (the compile phase with --compile_timeout,
        # also for the builds that tools run inside it): the time left to it caps the timeout
        deadline = deadlines.nearest(ctx) if not decoupled else None
        by_deadline = False
        if deadline is not None:
            left = deadlines.time_left(deadline)
            if left <= 0:
                if chdir:
                    os.chdir(cur_dir)
                return self.cm.error(f'CMD "{cmd}" was not started: {deadlines.describe(deadline)} passed', 99)
            if timeout is None or left < timeout:
                timeout = left
                by_deadline = True

        # The variables this command sets that carry a secret (ctask.py, "What a file keeps of an environment"; the
        # names of hide_in_env too) are not written into the script kept for a rerun by hand (save_script), nor in
        # the ENV lines of -v: the engine writes and prints the variables it is given the names of. The command itself
        # gets every one of them. Nothing changes for a command that sets none.
        hidden = self.secret_variables(ctx, (envs, env, genv), hide_in_env)
        if hidden:
            names = print_env_keys if print_env_keys is not None else \
                    [k[1:].strip() if k.startswith('+') else k for e in (envs, env, genv) for k in (e or {}) if isinstance(k, str)]
            upper = {n.upper() for n in hidden}
            print_env_keys = [k for k in names if str(k).upper() not in upper]
            if con and verbose and not skip_print_env:
                for k in sorted(k for k in names if str(k).upper() in upper):
                    print (f'{space}ENV {k}=***')

        started = time.monotonic()              # not the wall clock: NTP or a VM's clock sync can set it meanwhile

        if decoupled:
            result = self.decoupled_run(ctx, decoupled, cmd, cmds, env, envs, genv, os_env, hide_in_cmd, hide_in_env,
                                        print_env_keys, hidden, capture_output, save_script, con, verbose, space)
            if result.get('return', 0) > 0:
                if chdir:
                    os.chdir(cur_dir)
                return result
        else:
            result = self.cm.utils.sys.run(
                cmd,
                cmds = cmds,
                env = env, 
                envs = envs, 
                genv = genv, 
                os_env = os_env,
                hide_in_cmd = hide_in_cmd,
                hide_in_env = hide_in_env,
                timeout = timeout, 
                capture_output = capture_output,
                capture_env = capture_env,
                con = con, 
                verbose = verbose, 
                text_cmd = text_cmd, 
                space = space,
                print_env_keys = print_env_keys,
                print_extra_line = print_extra_line,
                print_cur_dir = print_cur_dir,
                save_script = save_script,
                open_shell = open_shell,
                open_shell_after = open_shell_after,
                skip_print_env = skip_print_env,
            )

        elapsed = time.monotonic() - started

        if hidden and save_script:
            self.say_left_out(save_script, hidden)

        if chdir:
            os.chdir(cur_dir)

        if self.cm.catch_error(result, fail16=True): return result

        returncode = result.get('returncode', 0)

        # utils.sys.run stops a command that runs past the timeout, with its subprocesses, and
        # returns -1, the code it also returns at once when a command cannot be started; an engine
        # that says so (cMeta after 0.35.1: 'timed_out') is believed, an older one is judged by the time
        if 'timed_out' in result:
            timed_out = bool(result['timed_out'])
        else:
            timed_out = timeout is not None and returncode == -1 and elapsed >= timeout
        if timed_out:
            result['timed_out'] = True

        # Any code but 0 fails: a negative one is a signal on Linux and macOS
        if fail_if_nonzero_return_code and returncode != 0:
            failed_cmd = result.get('cmd', cmd)
            if timed_out:
                if by_deadline:
                    return self.cm.error(f'CMD "{failed_cmd}" stopped after {timeout} s (with its subprocesses): '
                                         f'{deadlines.describe(deadline)} passed', 99)
                return self.cm.error(f'CMD "{failed_cmd}" timed out after {timeout} s (stopped with its subprocesses)', 99)
            stderr = result.get('stderr')
            reason = f': {stderr.strip()[-500:]}' if returncode == -1 and isinstance(stderr, str) and stderr.strip() else ''
            return self.cm.error(f'CMD "{failed_cmd}" failed with return code {returncode}{reason}', 99)

        result['env'] = env
        result['cmd'] = cmd

        return result

    ############################################################
    def secret_variables(self, ctx, envs, hide_in_env = None):
        """The names (as they are written, sorted) of the variables of these environments - what a command sets: a "+"
        in front of a name is the engine's word for "put in front" - that carry a secret by the rule of ctask.py, and
        the names a caller hides (hide_in_env)."""
        from task_c36be4b9314a45e0.api.ctask import env_rule, carries_secret

        rule = None
        names = {str(k) for k in (hide_in_env or [])}
        for e in envs:
            for k, v in (e or {}).items():
                if not isinstance(k, str):
                    continue
                if rule is None:
                    rule = env_rule(ctx, self.cm)
                text = os.pathsep.join(str(x) for x in v) if isinstance(v, (list, tuple)) else ('' if v is None else str(v))
                if carries_secret(k, text, rule['marked'], rule['secret'], rule['not_secret']):
                    names.add(k.strip().strip('+').strip())
        return sorted(names)

    ############################################################
    @staticmethod
    def say_left_out(save_script, names):
        """One more line at the end of a saved script: the variables that are not in it, to set before it is run."""
        path = save_script.replace('{{file_ext_bat}}', '.bat' if os.name == 'nt' else '.sh')
        if not os.path.isfile(path):
            return
        note = ('rem' if os.name == 'nt' else '#') + ' cMeta: not written here (they carry a secret) - set before running this script: ' + ', '.join(names)
        try:
            with open(path, 'a', encoding = 'utf-8', newline = '\n') as f:
                f.write(note + '\n')
        except OSError:
            pass

    ############################################################
    # THE DECOUPLED RUN (the task category, "THE DECOUPLED RUN"): at the cmd step a call names, --cmd_prepare writes
    # into the step's folder _run_before (the step as cMeta would run it: its folder, its variables, its commands, the
    # return code into _run_rc.txt - runs without cMeta), _run_after (the same call with --cmd_resume) and
    # _run_state.json, and stops the call; --cmd_resume takes _run_rc.txt (and _run_stdout.txt / _run_stderr.txt of
    # a step whose output is read) instead of running the step; --cmd_shell opens a shell instead of the step.

    BEFORE = '_run_before'
    AFTER = '_run_after'
    STATE = '_run_state.json'
    RC = '_run_rc.txt'
    STDOUT = '_run_stdout.txt'
    STDERR = '_run_stderr.txt'

    @staticmethod
    def decoupled_mode(ctx):
        """'prepare', 'resume' or 'shell' when this cmd step is the step of the call's decoupled run; 'stopped' when
        a step before was prepared; None otherwise."""
        d = ctx['tasks'].get('decoupled')
        if not isinstance(d, dict) or not d.get('mode'):
            return None
        if d.get('stopped'):
            return 'stopped'
        key = (ctx['tasks'].get('run_control') or {}).get('storage_key') or 'cmd'
        step = d.get('step')
        if step == 'all' or key == step:
            return d['mode']
        return None

    @staticmethod
    def masked(commands, hide_in_cmd):
        """The commands as the engine writes them into a script: what follows a word of hide_in_cmd is ***."""
        out = []
        for c in commands:
            for h in hide_in_cmd or []:
                j = c.find(h)
                if j >= 0:
                    j1 = c.find(' ', j + len(h))
                    if j1 < 0:
                        j1 = len(c)
                    c = c[:j + len(h)] + '***' + c[j1:]
            out.append(c)
        return out

    @staticmethod
    def bat_arg(a):
        """One word of a command line in a .bat: as it is when nothing in it is special, else in double quotes with
        the C runtime's escapes; "%" doubled."""
        a = str(a)
        if a and not any(c in a for c in ' \t&|<>^()%!,;="'):
            return a
        out = '"'
        backslashes = 0
        for c in a:
            if c == '\\':
                backslashes += 1
                continue
            if c == '"':
                out += '\\' * (2 * backslashes + 1) + '"'
            else:
                out += '\\' * backslashes + c
            backslashes = 0
        out += '\\' * (2 * backslashes) + '"'
        return out.replace('%', '%%')

    @classmethod
    def command_line_text(cls, words, windows):
        """A command line (a list of words) as one line of a .bat or a .sh."""
        if windows:
            return ' '.join(cls.bat_arg(w) for w in words)
        import shlex
        return ' '.join(shlex.quote(str(w)) for w in words)

    @classmethod
    def script_lines(cls, commands, rc_file, out_file = '', err_file = '', windows = None):
        """The lines of _run_before after its variables: the commands in order, stopping at the first that fails as
        the task does; the return code into rc_file (0 at the end); with out_file / err_file the output of the
        commands kept there too (a step whose output is read by what follows)."""
        if windows is None:
            windows = os.name == 'nt'
        lines = []
        if windows:
            for f in (rc_file, out_file, err_file):
                if f:
                    lines.append(f'if exist "{f}" del "{f}"')
            for c in commands:
                # "call": a command that is a .bat / .cmd comes back to this script
                c = 'call ' + c.replace('%', '%%')
                if out_file:
                    c += f' >> "{out_file}" 2>> "{err_file}"'
                lines.append(c)
                lines.append('set CMETA_RC=%errorlevel%')
                show = (f'if exist "{out_file}" type "{out_file}" & if exist "{err_file}" type "{err_file}" 1>&2 & ') if out_file else ''
                lines.append(f'if not "%CMETA_RC%"=="0" ({show}>"{rc_file}" echo %CMETA_RC%& exit /b %CMETA_RC%)')
            if out_file:
                lines.append(f'if exist "{out_file}" type "{out_file}"')
                lines.append(f'if exist "{err_file}" type "{err_file}" 1>&2')
            lines.append(f'>"{rc_file}" echo 0')
        else:
            import shlex
            q = shlex.quote
            lines.append('rm -f ' + ' '.join(q(f) for f in (rc_file, out_file, err_file) if f))
            for c in commands:
                if out_file:
                    # the output shown as it comes and kept (bash: process substitution)
                    c = f'{c} > >(tee -a {q(out_file)}) 2> >(tee -a {q(err_file)} >&2)'
                lines.append(c)
                lines.append(f'rc=$?; if [ $rc -ne 0 ]; then echo $rc > {q(rc_file)}; exit $rc; fi')
            lines.append(f'echo 0 > {q(rc_file)}')
        return lines

    def decoupled_run(self, ctx, mode, cmd, cmds, env, envs, genv, os_env, hide_in_cmd, hide_in_env, print_env_keys,
                      hidden, capture_output, save_script, con, verbose, space):
        """This step's part of a decoupled run (mode: prepare, resume, shell), in the step's folder (the current one).
        Returns what utils.sys.run returns (returncode, stdout, stderr) plus 'decoupled'."""
        import json
        import datetime

        d = ctx['tasks']['decoupled']
        step = (ctx['tasks'].get('run_control') or {}).get('storage_key') or 'cmd'
        folder = os.getcwd()
        windows = os.name == 'nt'
        ext = '.bat' if windows else '.sh'

        before = os.path.join(folder, self.BEFORE + ext)
        after = os.path.join(folder, self.AFTER + ext)
        state_file = os.path.join(folder, self.STATE)
        rc_file = os.path.join(folder, self.RC)
        out_file = os.path.join(folder, self.STDOUT) if capture_output else ''
        err_file = os.path.join(folder, self.STDERR) if capture_output else ''

        commands = list(cmds) if cmds else ([cmd] if cmd else [])
        shown = self.masked(commands, hide_in_cmd)

        def read_text(path):
            try:
                with open(path, encoding = 'utf-8', errors = 'replace') as f:
                    return f.read()
            except OSError:
                return ''

        def outputs():
            return (read_text(out_file) if out_file else '', read_text(err_file) if err_file else '')

        info = {'mode': mode, 'step': step, 'folder': folder, 'before': before, 'state': state_file, 'rc_file': rc_file}

        # --cmd_resume: what the run by hand left, instead of the run
        if mode == 'resume':
            if not os.path.isfile(state_file):
                return self.cm.error(f'--cmd_resume: the step "{step}" was not prepared in {folder} (no {self.STATE}): '
                                     f'run the call with --cmd_prepare first')
            try:
                with open(state_file, encoding = 'utf-8') as f:
                    state = json.load(f)
            except (OSError, ValueError) as e:
                return self.cm.error(f'--cmd_resume: {state_file} cannot be read: {e}')
            if state.get('commands') != shown:
                return self.cm.error(f'--cmd_resume: the command(s) of the step "{step}" are not the ones prepared in '
                                     f'{state_file} - the request changed: prepare it again (--cmd_prepare)')
            if not os.path.isfile(rc_file):
                return self.cm.error(f'--cmd_resume: the step "{step}" is prepared and was not run to its end (no '
                                     f'{rc_file}): run {before} first')
            try:
                returncode = int(read_text(rc_file).strip())
            except ValueError:
                return self.cm.error(f'--cmd_resume: {rc_file} holds no return code')

            d['done'] = True
            stdout, stderr = outputs()
            if con:
                print('')
                print(f'{space}cMeta info: the step "{step}" ran by hand in {folder}: return code {returncode} (from {self.RC}); the run goes on')
            return {'return': 0, 'returncode': returncode, 'stdout': stdout, 'stderr': stderr,
                    'cmd': commands[-1] if commands else '', 'timed_out': False, 'decoupled': info}

        if mode == 'shell':
            import inspect
            if 'open_shell_instead' not in inspect.signature(self.cm.utils.sys.run).parameters:
                return self.cm.error('--cmd_shell needs a cMeta whose utils.sys.run has open_shell_instead (after 0.49.0): '
                                     'upgrade cMeta, or use --cmd_prepare')

        # What a run by hand of an earlier time left is not this one's: a return code found later was written now
        for f in (rc_file, os.path.join(folder, self.STDOUT), os.path.join(folder, self.STDERR)):
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
            except OSError as e:
                return self.cm.error(f'--cmd_{mode}: {f} of an earlier run cannot be removed: {e}')

        # The script kept for a rerun by hand (save_script of the step), as a run would leave it
        if save_script:
            rs = self.cm.utils.sys.run(cmd, cmds = cmds, env = env, envs = envs, genv = genv, os_env = os_env,
                                       hide_in_cmd = hide_in_cmd, hide_in_env = hide_in_env, print_env_keys = print_env_keys,
                                       save_script = save_script, skip_run = True, con = False)
            if self.cm.catch_error(rs): return rs

        # _run_before: the step's folder, its variables (quoted by the engine), its commands, the return code
        now = datetime.datetime.now().astimezone().isoformat(timespec = 'seconds')
        rem = 'rem' if windows else '#'
        prefix = f'{rem} cMeta: the step "{step}" of a run, prepared {now} - it runs here without cMeta; when it has run,\n'
        prefix += f'{rem} {after if mode == "prepare" else "exit the shell"} lets cMeta finish the run (its return code: {self.RC})\n'
        if hidden:
            prefix += f'{rem} cMeta: not written here (they carry a secret) - set them before running this script: ' + ', '.join(hidden) + '\n'

        lines = self.script_lines(commands, rc_file, out_file, err_file, windows = windows)
        rb = self.cm.utils.sys.run('', cmds = lines, env = env, envs = envs, genv = genv, os_env = os_env,
                                   hide_in_cmd = hide_in_cmd, hide_in_env = hide_in_env, print_env_keys = print_env_keys,
                                   save_script = before, script_prefix = prefix, skip_run = True, con = False)
        if self.cm.catch_error(rb): return rb
        if not windows:
            os.chmod(before, 0o755)

        state = {'step': step, 'mode': mode, 'folder': folder, 'commands': shown, 'prepared': now,
                 'before': before, 'after': after if mode == 'prepare' else None, 'rc_file': rc_file,
                 'stdout_file': out_file or None, 'stderr_file': err_file or None,
                 'command_line': d.get('command_line'), 'command_dir': d.get('command_dir'),
                 'left_out': hidden or []}
        with open(state_file, 'w', encoding = 'utf-8', newline = '\n') as f:
            json.dump(state, f, indent = 2)
            f.write('\n')

        if mode == 'prepare':
            # _run_after: the same call with --cmd_resume, from the folder it was made in
            text = ('@echo off\n' if windows else '#!/bin/bash\n') + '\n'
            text += f'{rem} cMeta: finish the run whose step "{step}" was prepared in {folder} (after {self.BEFORE}{ext})\n\n'
            line = d.get('command_line')
            if line:
                where = d.get('command_dir') or folder
                text += (f'cd /d {self.bat_arg(where)}\n' if windows else f'cd {__import__("shlex").quote(where)}\n')
                text += self.command_line_text(line, windows) + '\n'
            else:
                text += f'{rem} this run was started from Python, not from a command line: call it again with cmd_resume\n'
                text += ('exit /b 1\n' if windows else 'exit 1\n')
            with open(after, 'w', encoding = 'utf-8', newline = '\r\n' if windows else '\n') as f:
                f.write(text)
            if not windows:
                os.chmod(after, 0o755)

            info['after'] = after
            d['stopped'] = info
            d['done'] = True
            return {'return': 0, 'returncode': 0, 'stdout': '', 'stderr': '', 'cmd': commands[-1] if commands else '',
                    'timed_out': False, 'decoupled': info}

        # --cmd_shell: a shell instead of the step; its return code: _run_rc.txt when _run_before ran in it, else
        # the shell's exit code
        if con:
            print('')
            print(f'{space}cMeta info: the step "{step}" - a shell instead of its command(s), in {folder}')
            print(f'{space}cMeta info:   {before} runs it as cMeta would (return code into {self.RC});')
            print(f'{space}cMeta info:   or run the command(s) yourself, changed or under a tool; "exit" (or "exit <code>") goes on')

        rs = self.cm.utils.sys.run(cmd, cmds = cmds, env = env, envs = envs, genv = genv, os_env = os_env,
                                   hide_in_cmd = hide_in_cmd, hide_in_env = hide_in_env, print_env_keys = print_env_keys,
                                   open_shell_instead = True, shell_prompt = 'cmeta', con = con, space = space)
        if self.cm.catch_error(rs): return rs

        # (the return code file of an earlier run was removed above: one found now was written in the shell)
        returncode = rs.get('returncode', 0)
        stdout, stderr = '', rs.get('stderr', '')
        source = 'the exit code of the shell'
        if os.path.isfile(rc_file):
            try:
                returncode = int(read_text(rc_file).strip())
                stdout, stderr = outputs()
                source = self.RC
            except ValueError:
                pass

        d['done'] = True
        if con:
            print(f'{space}cMeta info: the step "{step}": return code {returncode} ({source}); the run goes on')

        return {'return': 0, 'returncode': returncode, 'stdout': stdout, 'stderr': stderr,
                'cmd': commands[-1] if commands else '', 'timed_out': False, 'decoupled': info}

