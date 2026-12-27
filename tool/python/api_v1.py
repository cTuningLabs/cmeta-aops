"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os

from tool_c393ba5c6fa14f66.api.ctool import InitCTool


def same_path(path1, path2):
    """Whether two paths name the same folder (letter case on Windows, links, separators)."""
    def norm(p):
        try:
            p = os.path.realpath(p)
        except (OSError, ValueError):
            pass
        return os.path.normcase(os.path.normpath(p))
    return norm(path1) == norm(path2)


def cache_entry_of(path):
    """The cMeta cache entry (<repository>/cache/<entry>) that contains the path, or None."""
    p = os.path.abspath(path)
    while True:
        parent = os.path.dirname(p)
        if not parent or parent == p:
            return None
        if os.path.basename(parent).lower() == 'cache' and            any(os.path.isfile(os.path.join(os.path.dirname(parent), f)) for f in ('_cmr.yaml', '_cmr.json')):
            return p
        p = parent


def is_venv_python(path):
    """Whether the interpreter at path belongs to a virtual environment (pyvenv.cfg next to its folder)."""
    folder = os.path.dirname(os.path.abspath(path))
    return any(os.path.isfile(os.path.join(f, 'pyvenv.cfg')) for f in (folder, os.path.dirname(folder)))


def venv_root(path):
    """The folder of the virtual environment an interpreter belongs to (the one with its pyvenv.cfg), or None."""
    folder = os.path.dirname(os.path.abspath(path))
    for f in (folder, os.path.dirname(folder)):
        if os.path.isfile(os.path.join(f, 'pyvenv.cfg')):
            return f
    return None


def same_python(path1, path2):
    """
    Whether two interpreters are one environment. A venv's python on Linux and macOS is a link to its base
    interpreter, and two venvs made on one base (uv's: cMeta as a uv tool, and a "uv venv" activated in the shell)
    resolve to the same file: same_path() calls them one, and a plain request took cMeta's own environment instead
    of the activated venv - a program's packages went into the uv tool's env (2026-12-24). A venv is compared by
    its folder; anything else as before.
    """
    root1, root2 = venv_root(path1), venv_root(path2)
    if root1 or root2:
        return bool(root1 and root2) and same_path(root1, root2)
    return same_path(path1, path2)


def venv_home(path):
    """The folder of the base interpreter a venv was made on (the "home" line of its pyvenv.cfg), or None."""
    folder = os.path.dirname(os.path.abspath(path))
    for f in (folder, os.path.dirname(folder)):
        cfg = os.path.join(f, 'pyvenv.cfg')
        if not os.path.isfile(cfg):
            continue
        try:
            with open(cfg, encoding = 'utf-8', errors = 'replace') as fh:
                for line in fh:
                    key, _, value = line.partition('=')
                    if key.strip().lower() == 'home':
                        return value.strip() or None
        except OSError:
            return None
        return None
    return None


def libpython_folder(path_bin, version, isfile = os.path.isfile):
    """
    The folder that holds the shared libpython of the interpreter in path_bin (of its base interpreter for a venv),
    when it is the interpreter's own lib folder: uv's Pythons (python-build-standalone) keep libpython3.x.so.1.0 /
    .dylib there, out of the loader's path. '' when there is none, or when it is a folder the loader searches anyway
    (/usr/lib, /lib, /usr/lib64, /lib64).
    """
    parts = str(version or '').split('.')
    if not path_bin or len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return ''
    mm = f'{parts[0]}.{parts[1]}'
    base_bin = venv_home(os.path.join(path_bin, 'python')) or path_bin
    lib = os.path.join(os.path.dirname(os.path.normpath(base_bin)), 'lib')
    if lib.replace('\\', '/') in ('/usr/lib', '/lib', '/usr/lib64', '/lib64'):
        return ''
    for name in (f'libpython{mm}.so.1.0', f'libpython{mm}t.so.1.0', f'libpython{mm}.dylib', f'libpython{mm}t.dylib'):
        if isfile(os.path.join(lib, name)):
            return lib
    return ''


def truthy(value):
    """A CLI boolean (True, 'true', 'yes', '1', 'on'): the engine hands strings over."""
    return value is True or str(value).strip().lower() in ('true', 'yes', '1', 'on')


def conda_env_python_dir(prefix):
    """Where the python of a conda environment lives: bin/ on POSIX, the environment's root on Windows."""
    return prefix if os.name == 'nt' else os.path.join(prefix, 'bin')


def activated_environment_python():
    """The python of the environment activated in this shell - VIRTUAL_ENV (a venv's activate) or CONDA_PREFIX
    (conda activate <env>) - or None. A conda base (condabin/, pkgs/ or envs/ at its root, as detect-python-env
    tells a base from an environment) does not count: conda init activates it in every shell, so it says nothing."""
    for var in ('VIRTUAL_ENV', 'CONDA_PREFIX'):
        root = os.environ.get(var, '').strip()
        if not root or not os.path.isdir(root):
            continue
        if var == 'CONDA_PREFIX' and any(os.path.isdir(os.path.join(root, d)) for d in ('condabin', 'pkgs', 'envs')):
            continue
        if os.name == 'nt':
            candidates = (os.path.join(root, 'Scripts', 'python.exe'), os.path.join(root, 'python.exe'))
        else:
            candidates = (os.path.join(root, 'bin', 'python'), os.path.join(root, 'bin', 'python3'))
        for path in candidates:
            if os.path.isfile(path):
                return path
    return None


def shareable(artifact):
    """
    Whether a python request without a venv of its own may reuse this cache entry: yes for a python
    detected on the system (no venv path recorded: the system python, an activated venv, the venv cMeta
    runs from), a venv made in the entry itself (a plain request, or one with a version) and a venv at
    a place the user chose (--path, --use.venv.path, venv_here); no for a venv inside another cache
    entry, which belongs to the program or tool that made it there with its venv_path, no for a venv
    made on an interpreter the user named (python_base: a conda or system python), which is the python
    of such requests only, and no for a conda environment cMeta made (conda_env), the python of the
    requests that asked for one (with.conda).
    """
    recorded = artifact.get('cmeta', {}).get('params', {})
    if recorded.get('python_base') or recorded.get('conda_env'):
        return False
    venv_path = recorded.get('venv_path')
    if not venv_path:
        return True
    entry = cache_entry_of(venv_path)
    return entry is None or same_path(entry, artifact['path'])


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)


    ############################################################
    def init(self,
             ctx: dict,
             params: dict = {},
    ):
        """
        Mostly used to update storage_key
        """
        if self.cm.debug:
            self.logger.debug("RUNNING TOOL python api_v1 init")

        result = {'return':0}

        return result

    ############################################################
    def check_params(self,
                     ctx: dict,
                     params: dict = {},
                     cparams: dict = {},
    ):
        """
        """
        if self.cm.debug:
            self.logger.debug("RUNNING TOOL python api_v1 check_params")

        result = {'return':0}

        # Check if venv and set to True by default if none
        _with = params.setdefault('with', {})

        # {{sys.executable}} (2026-12-11): the Python cMeta runs on, taken as it is - in a venv or not, as a task's
        # `uses` or the command line says it. A venv is made ON it only when the request asks for one (with.venv);
        # before, the default venv rejected it and made one on another Python (a uv-managed one)
        if params.get('tool_path') == '{{sys.executable}}' and 'venv' not in _with:
            _with['venv'] = False

        if 'venv' not in _with:
            _with['venv'] = True

        if 'pip' not in _with:
            _with['pip'] = True

        # --use.python.with.conda: a conda environment made by cMeta (task venv --conda) is the python of this
        # request - never a detected python, never a venv; the conda that makes it comes from tool/conda
        _conda = False
        if 'conda' in _with:
            if truthy(_with['conda']):
                _with['conda'] = True
                _conda = True
            else:
                _with.pop('conda')
        for key in ('conda_packages', 'channel'):
            if key in _with and not _with[key]:
                _with.pop(key)
        if _conda and (params.get('tool_path') or params.get('here') or _with.get('here')):
            return self.cm.error('python: with.conda (a conda environment made by cMeta) and a named interpreter '
                                 '(tool_path, here) cannot both be given - the conda to use is chosen with '
                                 '--use.conda.tool_path=<conda>', 1)

        _here = params.get('here')
        if not _here:
            _here = _with.get('here')

        _venv_path = params.get('venv_path')
        if not _venv_path:
            _venv_path = _with.get('venv_path')

        _venv_here = None
        if not _venv_path:
           _venv_here = params.get('venv_here')
           if not _venv_here:
               _venv_here = _with.get('venv_here')

           if _venv_here:
               _venv_path = os.getcwd()

        if _venv_path:
            _venv_path = os.path.abspath(_venv_path)

            # venv_path is the folder that holds the venv (<venv_path>/.venv): a venv named there itself would get a
            # new venv inside it - a second Python with its packages, gigabytes for PyTorch (2026-12-26: a venv of
            # another program, given to share its PyTorch, got a .venv of its own inside)
            if os.path.isfile(os.path.join(_venv_path, 'pyvenv.cfg')) and not os.path.isdir(os.path.join(_venv_path, '.venv')):
                return self.cm.error(f'venv_path={_venv_path} is a venv itself: venv_path is the folder that holds one '
                                     f'(its .venv)' + (f' - venv_path={os.path.dirname(_venv_path)}'
                                                       if os.path.basename(_venv_path) == '.venv' else ''))
            params['venv_path'] = _venv_path

            # Detect only the venv in venv_path: a venv found elsewhere (on PATH, activated, or the one
            # cMeta runs from) is not the venv of this request, and was recorded under its venv_path
            # (a conda request: the conda environment there, .conda-env)
            if not _here and not params.get('tool_path') and not params.get('paths'):
                if _conda:
                    params['paths'] = [conda_env_python_dir(os.path.join(_venv_path, '.conda-env'))]
                else:
                    params['paths'] = [os.path.join(_venv_path, '.venv', 'Scripts' if os.name == 'nt' else 'bin')]

        if _venv_path or _venv_here:
            ctx_tasks = ctx.setdefault('tasks', {})
            ctx_tasks_use = ctx_tasks.setdefault('use', {})
            ctx_tasks_use_venv = ctx_tasks_use.setdefault('venv', {})

            if _venv_path:
                ctx_tasks_use_venv['path'] = _venv_path
#            if _venv_here:
#                ctx_tasks_use_venv['here'] = _venv_here

        # Check if here and try to find python in current directory
        if _here:
            cur_dir = os.path.join(os.getcwd(), '**', '.*', '**')

            ii = {'category': 'tool,c393ba5c6fa14f66',
                  'command': 'find_path',
                  'paths': [cur_dir],
                  'ctx': ctx,
                  'context': ctx['tasks'],
                  'desc': self.cdesc,
                  'con': True,
                  'verbose': True,
            }

            r = self.cm.access(ii)
            if self.cm.catch_error(r): return r

            found_paths = r.get('found_paths', [])
            if found_paths:
                # This should force task to search in cache with this path
                # and if it's not found, register it ...
                params['tool_path'] = found_paths[0]
            else:
                return self.cm.error(f'python not found in "{cur_dir}"')

        # A requested interpreter that is no venv (a conda env's python, a system python, --here) while a
        # venv is wanted: the venv is made ON it (python_base -> task venv --python), in an entry of its own
        # (python_base is a cache param and makes the entry unshareable), never replaced by a uv-managed python.
        # With a venv path of the request as well (a program's venv in its build folder), the venv there is
        # made on it too - until 2026-10-07 such a request kept the venv path and dropped the interpreter.
        tool_path = params.get('tool_path')
        if tool_path == '{{sys.executable}}' and _with.get('venv'):
            import sys
            tool_path = sys.executable
        if tool_path and _with.get('venv') and not params.get('python_base') \
                and os.path.isfile(tool_path) and not is_venv_python(tool_path):
            if params.get('version'):
                return self.cm.error(f'python: a requested interpreter ({tool_path}) and a version ({params["version"]}) '
                                     'cannot both be given - the interpreter decides the version', 1)
            params['python_base'] = os.path.normpath(os.path.abspath(tool_path))

            # The request is matched on python_base, not on the path: the entry records the venv's python as
            # its tool_path (the setup task rewrites it to what was selected), so a second request with the
            # same interpreter would never match and would make one venv per run. Detection is kept to the
            # venv of the request's venv path when there is one (a venv already made there, checked against
            # the base in check_features), else to the interpreter's own folder, where the base is found and
            # left aside (no venv): then the cache, then the venv task.
            params.pop('tool_path')
            if not params.get('paths'):
                if _venv_path:
                    params['paths'] = [os.path.join(_venv_path, '.venv', 'Scripts' if os.name == 'nt' else 'bin')]
                else:
                    params['paths'] = [os.path.dirname(params['python_base'])]

        # A conda request detects only the environment at the request's venv path, when there is one (set
        # above); else nothing at all - the matching cache entry, or the venv task, is the answer
        if _conda and not params.get('paths'):
            params['skip_detect'] = True

        return result

    ############################################################
    def filter_tool_cache_artifacts(self,
                                    ctx: dict,
                                    artifacts: list,
                                    tmp_artifacts: list,
                                    params: dict,
                                    path: str = None,
                                    **extra,
    ):
        """
        A request that names no venv (venv_path, venv_here), no python (tool_path, here) and no path
        reuses the entries that shareable() allows: detected pythons, venvs made in their own entry and
        venvs at places the user chose; not the venv of a program or of another tool inside its cache
        entry (made with venv_path). Such a venv matched before (its parameters contain the request's),
        and in quiet mode the highest version won, often such a venv, so its packages got mixed with
        others. Requests that name a venv, a python or a path match as before; a request for a venv on
        a named interpreter (python_base, from tool_path) takes only the entries made on that interpreter.
        """
        if params.get('venv_path') or params.get('tool_path') or path:
            return {'return':0}

        if truthy((params.get('with') or {}).get('conda')):
            def conda_made(a):
                return bool(a.get('cmeta', {}).get('params', {}).get('conda_env'))
            return {'return':0,
                    'artifacts': [a for a in artifacts if conda_made(a)],
                    'tmp_artifacts': [a for a in tmp_artifacts if conda_made(a)]}

        base = params.get('python_base')
        if base:
            def on_base(a):
                recorded = a.get('cmeta', {}).get('params', {}).get('python_base')
                return bool(recorded) and same_path(recorded, base)
            return {'return':0,
                    'artifacts': [a for a in artifacts if on_base(a)],
                    'tmp_artifacts': [a for a in tmp_artifacts if on_base(a)]}

        return {'return':0,
                'artifacts': [a for a in artifacts if shareable(a)],
                'tmp_artifacts': [a for a in tmp_artifacts if shareable(a)]}

    ############################################################
    def update_paths(self,
                     ctx: dict,
                     paths: dict,
                     params: dict = {},
    ):
        """
        """
        if self.cm.debug:
            self.logger.debug("RUNNING TOOL python api_v1 update_paths")

        import sys
        self_python_path = sys.executable

        if self_python_path in paths:
            paths.remove(self_python_path)

        # ! tells setup to keep this path on top during sorting (priority key)
        paths.insert(0, '!' + self_python_path)

        # The environment activated in the shell comes before the python cMeta runs on: "conda activate <env>"
        # (CONDA_PREFIX) or a venv's activate (VIRTUAL_ENV) is the user's choice for this shell, while cMeta's own
        # python may be a uv tool's venv of its own - which took precedence on a Mac (2026-11-01): a plain
        # request ran the program on it, without the activated environment's packages. A conda base is left where
        # the PATH puts it (see activated_environment_python).
        activated = activated_environment_python()
        if activated and not same_python(activated, self_python_path):
            paths[:] = [p for p in paths if not same_python(p[1:] if p.startswith('!') else p, activated)]
            paths.insert(0, '!' + activated)

#        # Check if .venv in the current directory
#        path_scripts = 'Scripts' if os.name == 'nt' else 'bin'
#        exe = '.exe' if os.name == 'nt' else ''
#        path_venv_scripts = os.path.join(ctx['origin']['pwd'], '.venv', path_scripts)
#        path_venv_python = os.path.join(path_venv_scripts, 'python'+exe)
#
#        if os.path.isfile(path_venv_python):
#            paths.insert(0, '!' + path_venv_python)


        return {'return':0, 'paths':paths}

    ############################################################
    def sort_paths(self,
                   ctx: dict,
                   paths: dict,
    ):
        """
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TOOL python api_v1 sort_paths")

        return {'return':0}


    ############################################################
    def check_features(self,
                       ctx: dict,
                       paths: list,
                       params: dict,
    ):
        """
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TOOL python api_v1 check_features")

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        con = False if not verbose else con

        _with = params.get('with', {})
        venv = _with.get('venv')
        pip = _with.get('pip')
        env = _with.get('env', {})
        timeout = _with.get('timeout')

#        # Check if .venv in the current directory
#        path_scripts = 'Scripts' if os.name == 'nt' else 'bin'
#        exe = '.exe' if os.name == 'nt' else ''
#        path_venv_scripts = os.path.join(ctx['origin']['pwd'], '.venv', path_scripts)
#        path_venv_python = os.path.join(path_venv_scripts, 'python'+exe)
#
#        if os.path.isfile(path_venv_python):
#            paths.insert(0, '!' + path_venv_python)

        # If venv is True (default), leave only ones with virtual env
        final_paths = []

        for p in paths:
            python_path = p['path']

            features = {}

            to_add = True

            ii = {'category': 'task,c36be4b9314a45e0',
                  'command': 'run',
                  'arg1': 'detect-python-env,8b55a595f3284ceb',
                  'ctx': ctx,
                  'python_path': python_path,
            }

            r = self.cm.access(ii)
            if self.cm.catch_error(r): return r

            is_virtual = r['is_virtual']
            features['is_virtual'] = is_virtual

            if venv:
                to_add = False

                # The interpreter a venv is to be made on (python_base) is never the venv itself, even where
                # detect-python-env calls it virtual: a conda base (its root has condabin/) on Linux and macOS
                # was accepted as the venv before (2026-10-07), so no venv was made and pip installed into the
                # user's conda base - while on Windows the same request got its venv
                # (a venv's python on Linux and macOS is a symlink to its base: resolved paths would call the
                # venv just made on the base "the base" and refuse it - a venv python is never the base)
                on_base = bool(params.get('python_base')) and not is_venv_python(python_path) \
                    and same_path(python_path, params['python_base'])
                if on_base and ctx['control'].get('con', False):
                    print ('')
                    print (f'INFO: the requested python {python_path} is not a venv: a venv is made on it '
                           f'(--use.python.with.venv- runs it directly)')

                # A venv found for a request on a named interpreter must have been made on that interpreter
                # (the "home" of its pyvenv.cfg): a venv at the request's venv path made earlier on another
                # python is left aside, and the venv task makes the right one
                other_base = False
                if is_virtual and not on_base and params.get('python_base'):
                    home = venv_home(python_path)
                    other_base = bool(home) and not same_path(home, os.path.dirname(params['python_base']))
                    if other_base and ctx['control'].get('con', False) and verbose:
                        print (f'INFO: the venv of {python_path} was made on {home}, not on the requested '
                               f'{params["python_base"]}: not taken')

                if is_virtual and not on_base and not other_base:
                    to_add = True

                    features['venv'] = True
                    features['venv_extra'] = r

                    activate_script_path = r.get('script_path')
                    if activate_script_path:
                        host = ctx['tasks']['global']['host']

                        # Quoted: a space or a comma in the venv's path would split it in cmd.exe
                        cmd_activate_script_path = host['vars']['call_script'] + ' ' + \
                            self.cm.utils.files.quote_path(activate_script_path)

                        features['cmd_venv_activate_scipt'] = cmd_activate_script_path

                        ii = {'category': 'task,c36be4b9314a45e0',
                              'command': 'run',
                              'ctx': ctx,
                              'arg1': 'cmd,c9ba0a88df394d7f',
                              'cmd': cmd_activate_script_path,
                              'env': env,
                              'timeout': timeout,
                              'con': con, 
                              'quiet': quiet, 
                              'verbose': verbose, 
                              'text_cmd': 'RUN:', 
                              'capture_output': True,
                              'capture_env': True,

                              # Important to be able to continue processing detect/install/build
                              'fail_if_nonzero_return_code': False, 
                        }

                        rx = self.cm.access(ii)
                        if self.cm.catch_error(rx): return rx

                        if rx['returncode'] == 0:
                            features['venv_extra_env'] = rx['env_added']

                    elif r.get('kind') in ('conda-env', 'conda-base'):
                        # No activation script is run for a conda environment: what "conda activate" would add is
                        # its folders first on the PATH and CONDA_PREFIX (aggregated with --with.activate)
                        root = r.get('env_path') or os.path.dirname(python_path)
                        bins = [os.path.join(root, 'Scripts'), os.path.join(root, 'Library', 'bin'), root] if os.name == 'nt' \
                            else [os.path.join(root, 'bin')]
                        features['venv_extra_env'] = {'PATH': os.pathsep.join(bins), 'CONDA_PREFIX': root}
                        if r.get('kind') == 'conda-env':
                            features['conda_env'] = root

            else:
                features['venv'] = venv

            if to_add and pip:
                # Run check for pip
                pip_cmd = self.cm.utils.files.quote_path(python_path) + ' -m pip --version'

                ii = {'category': 'task,c36be4b9314a45e0',
                      'command': 'run',
                      'ctx': ctx,
                      'arg1': 'cmd,c9ba0a88df394d7f',
                      'cmd': pip_cmd,
                      'env': env,
                      'timeout': timeout,
                      'con': con, 
                      'quiet': quiet, 
                      'verbose': verbose, 
                      'text_cmd': 'RUN:', 
                      'capture_output': True,

                      # Important to be able to continue processing detect/install/build
                      'fail_if_nonzero_return_code': False, 
                }

                rx = self.cm.access(ii)
                if self.cm.catch_error(rx): return rx

                returncode = rx['returncode']

                if returncode>0:
                    to_add = False
                else:
                    features['pip'] = True


            if to_add:
                # Check pip and activate ...
                if features:
                    p['features'] = features

                final_paths.append(p)

        return {'return':0, 'paths':final_paths}


    ############################################################
    def post_detect(self,
                    ctx: dict,
                    result: dict,
                    params: dict,
    ):
        """
        """

        if params.get('with',{}).get('activate',False):
            venv_extra_env = result.get('features',{}).get('venv_extra_env',{})
            if venv_extra_env:
                env_added = venv_extra_env.copy()
                for key in self.cdesc['add_env_path_keys']:
                    if key in list(env_added.keys()):
                        env_added['+'+key] = env_added.pop(key).split(os.pathsep)
                result['_aggregate'] = {'env': env_added}

        return {'return':0}

    ############################################################
    def install(self,
                ctx: dict,
                params: dict,
                install_cmd: str = None,
                *misc: dict,
    ):
        """
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TOOL python api_v1 install")

        ctx_tasks = ctx['tasks']

        _global = ctx['tasks']['global']

        path_to_python = _global['venv']['path_to_python']

        # venv_path specify root venv that we force append '.venv' to.
        # that's why we need to go 1 level above here
        _update_params = {'venv_path': os.path.dirname(_global['venv']['path_to_venv'])}
        if _global['venv'].get('python_base'):
            _update_params['python_base'] = _global['venv']['python_base']
        if _global['venv'].get('env_kind') == 'conda':
            # a conda environment (task venv --conda): the entry says so, and is never shared with a venv request
            _update_params['conda_env'] = _global['venv']['path_to_venv']

        return {
          'return': 0, 
          'install_cmd': None, 
          'found_path': path_to_python, 
          '_update_params': _update_params,
        }

    ############################################################
    def finish_dynamic_result(self,
                              ctx: dict,
                              result: dict = {},
                              params: dict = {},
    ):
        """
        """

        _result = {'return':0}

        _with = params.get('with',{})

        path_bin = result['path_bin']

        path_home = os.path.dirname(path_bin)
        qpath_home = self.cm.q(path_home)

        result['path_home'] = path_home
        result['qpath_home'] = qpath_home

        # The folder of the base interpreter's shared libpython, when it keeps one beside itself (uv's Pythons are
        # linked statically and keep libpython3.x.so.1.0 in their own lib folder, out of the loader's path): a wheel
        # that links against libpython (torch-xla's _XLAC: "libpython3.13.so.1.0: cannot open shared object file",
        # 2026-12-01) needs it in LD_LIBRARY_PATH - a program says "+LD_LIBRARY_PATH: ['{{global.python.path_libpython|}}']".
        # '' when there is none there (a system Python finds its own; Windows keeps the DLL beside python.exe)
        result['path_libpython'] = libpython_folder(path_bin, result.get('version'), os.path.isfile)

        # The conda environment this python belongs to (a conda request, or a detected one): the conda tools
        # install into it with "conda install -p {{global.python.qconda_env}}"
        conda_env = params.get('conda_env') or (result.get('features') or {}).get('conda_env')
        if conda_env:
            result['conda_env'] = conda_env
            result['qconda_env'] = self.cm.q(conda_env)

        return _result

