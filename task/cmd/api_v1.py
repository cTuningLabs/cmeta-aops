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

        if clean_files:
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
        deadline = deadlines.nearest(ctx)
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

