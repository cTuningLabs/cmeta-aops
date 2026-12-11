"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import glob
import os
import platform
import time

from task_c36be4b9314a45e0.api.ctask import InitCTask


def put_failures_aside(folder, failed, stamp = None):
    """
    The records of failures that a tool keeps in its cache, and replays at the next run instead of trying again,
    renamed to <file>.failed-<time> (the log stays for reading) - so the next run tries again and says what fails now.
    failed: the tool's rule, from the target's tool_caches: {file: <the record>, in: <the folders that hold one, a
    pattern under the cache folder>, unless: <a file beside it that says the work succeeded>}. Returns the records moved.
    """
    if not failed or not failed.get('file'):
        return []
    stamp = stamp or time.strftime('%Y%m%d-%H%M%S')
    moved = []
    for path in sorted(glob.glob(os.path.join(folder, failed.get('in') or '*', failed['file']))):
        if failed.get('unless') and os.path.exists(os.path.join(os.path.dirname(path), failed['unless'])):
            continue
        try:
            os.replace(path, f'{path}.failed-{stamp}')
            moved.append(path)
        except OSError:
            pass
    return moved


def tool_caches(declared, entry, environ = None, stamp = None):
    """
    The caches that a target's tools keep (tool_caches: in the target's _desc.yaml), put in the cMeta home: each in a
    folder of the target's cache entry, named to the tool by its environment variable, its recorded failures put
    aside. A variable the user has set is left alone (the user's place wins); a target without a cache entry leaves
    the tools their own places. Returns (the environment for the runs, {variable: folder}, the failure records moved).
    """
    environ = os.environ if environ is None else environ
    env, places, moved = {}, {}, []
    for item in declared or []:
        name = str((item or {}).get('env') or '').strip()
        if not name:
            continue
        if environ.get(name):
            places[name] = environ[name]
            continue
        if not entry:
            continue
        folder = os.path.join(entry, str(item.get('folder') or name.lower()))
        os.makedirs(folder, exist_ok = True)
        moved += put_failures_aside(folder, item.get('failed'), stamp)
        env[name] = folder
        places[name] = folder
    return env, places, moved


class CTask(InitCTask):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

        self.target_artifact_alias_prefix = 'target--'


    ############################################################
    def run(self,
            ctx: dict,            # cMeta context
            **kwargs
    ):

        """
        Returns:
            dict: A cMeta dictionary with the following keys:
                - **return** (int): 0 if success, >0 if error.
                - **error** (str): Error message if `return > 0`.
        """

        compute = kwargs.get('compute')       # string or list of compute (task::target-{name})
        ask = kwargs.get('ask', False)        # ask for compute if not specified
        add_env = kwargs.get('add_env', True) # add global ENV
        ver = kwargs.get('ver')               # Force sub-version (for example for pip or build)
        _with = kwargs.get('with', {})        

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        ctx_tasks = ctx['tasks']
        nested_call = ctx_tasks.setdefault('nested_call', 0)
        space = '  ' * nested_call if verbose else ''

        if '#target' in ctx_tasks['global']:
            # runner is already running and called from somewhere again
            return {'return':0}

        # Set lock
        ctx_tasks['global']['#target'] = {}

        # Check target compute
        # Simplify CLI
        if compute is True:
            compute = None
            ask = True

        if not compute:
            if ask:
                p = {
                  'category': self.cmeta['uses_categories']['utils'],
                  'command': 'select_artifact',
                  'select_category': self.category_alias + ',' + self.category_uid,
                  'select_artifact': self.target_artifact_alias_prefix + '*',
                  'select_text': 'Select compute targets (one or separated by comma)',
                  'allow_multiple': True,
                  'con': con,
                  'quiet': quiet,
                  'verbose': verbose,
                  'space': space,
                  'print_extra_line': True,
                }

                r = self.cm.access(p)
                if self.cm.catch_error(r, fail16=True): 
                    r['return'] = 99
                    return r

                artifacts = r['artifacts']
                indexes = r['indexes']
                compute = []

                for index in indexes:
                    artifact = artifacts[index]
                    artifact_alias = artifact['cmeta_ref_parts']['artifact_alias']
                    compute.append(artifact_alias[len(self.target_artifact_alias_prefix):].lower())

                if con:
                    print ('')
                    x = ', '.join(compute)
                    print (f'{space}INFO: selected compute: {x}')

            else:
               compute = ['cpu']
        elif type(compute) == str:
            xcompute = []
            for x in compute.split(','):
                x = x.strip().lower()
                if x != '': 
                    xcompute.append(x)
            compute = xcompute

        # Prepare dependencies
        uses = []
        _local = {}
        features = {}

        for c in compute:
            task = self.target_artifact_alias_prefix + c

            # Try to load desc
            r = self.cm.access({
              'category': self.category_alias + ',' + self.category_uid,
              'command': 'read',
              'arg1': task,
              'base': True,
              'load_files':['_desc'],
            })
            if self.cm.catch_error(r, fail16=True): 
                r['return'] = 99
                return r
 
            cdesc = r['loaded_files']['_desc'].get('data', {})

            features[c] = {'desc': cdesc}

            compute_use = {
              'task': task,
            }

            if _with:
                compute_use['with'] = _with

            uses.append(compute_use)


        # Resolve as standard dependency
        ii = {'category': self.category_alias + ',' + self.category_uid,
              'command': 'use',
              'con': con,
              'quiet': quiet,
              'verbose': verbose,
              'ctx': ctx,
              'desc': uses,
              'local': _local,
              'task_artifact_alias': self.artifact_alias,
              'task_artifact_uid': self.artifact_uid,
              'task_artifact_path': self.artifact_path,
             }

        r = self.cm.access(ii)
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 99
            return r

        # Prepare result
        result = {
          'return': 0,
          'compute': compute,
        }

        for c in compute:
            key = self.target_artifact_alias_prefix + c

            ft = ctx['tasks']['global'][key].get('features', {})

            features[c].update(ft)

        result['features'] = features

        # Check environment vars
        p = {
          'category': self.category_alias + ',' + self.category_uid,
          'command': 'find',
          'arg1': self.target_artifact_alias_prefix + '*',
          'load_files':['_desc'],
        }

        r = self.cm.access(p)
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 99
            return r
        
        cmeta_targets = ','.join(compute)
        env = {'CMETA_TARGETS': cmeta_targets}
        result['cmeta_targets'] = cmeta_targets

        # The same for folder names (venv-cpu-cuda): a comma splits an unquoted path in cmd.exe
        # and breaks -Wl,... linker flags
        result['cmeta_targets_tag'] = '-'.join(compute)

        cmake_vars = {}
        env_vars = {}

        for c in r.get('artifacts',[]):
            desc = c['loaded_files']['_desc'].get('data',{})
            compute_alias = c['cmeta_ref_parts']['artifact_alias'][len(self.target_artifact_alias_prefix):].lower()

            env_set = desc.get('env', {})
            env_unset = desc.get('env_if_not_used', {})

            if env_set and env_unset:
                if compute_alias in compute:
                    env_vars.update(env_set)

            cmake_vars_set = desc.get('cmake_vars', {})
            cmake_vars_unset = desc.get('cmake_vars_if_not_used', {})

            if cmake_vars_set and cmake_vars_unset:
                if compute_alias in compute:
                    cmake_vars.update(cmake_vars_set)


        for c in r.get('artifacts',[]):
            desc = c['loaded_files']['_desc'].get('data',{})
            compute_alias = c['cmeta_ref_parts']['artifact_alias'][len(self.target_artifact_alias_prefix):].lower()

            env_set = desc.get('env', {})
            env_unset = desc.get('env_if_not_used', {})

            if env_set and env_unset:
                for k in env_unset:
                    if k not in env_vars:
                        env_vars[k] = env_unset[k]

            cmake_vars_set = desc.get('cmake_vars', {})
            cmake_vars_unset = desc.get('cmake_vars_if_not_used', {})

            if cmake_vars_set and cmake_vars_unset:
                for k in cmake_vars_unset:
                    if k not in cmake_vars:
                        cmake_vars[k] = cmake_vars_unset[k]


        result['cmake_vars'] = cmake_vars

        env.update(env_vars)

        # The caches the tools of a target keep outside cMeta (a compiler's cache in /var/tmp or ~/.cache): a target
        # names them (tool_caches: in its _desc.yaml) and they go to the target's cache entry - in the cMeta home,
        # listed and removed with it, its recorded failures put aside before each run (a tool that replays a failure
        # would repeat it after its cause is gone)
        for c in compute:
            declared = features[c].get('desc', {}).get('tool_caches')
            if not declared:
                continue
            entry = (ctx['tasks']['global'].get(self.target_artifact_alias_prefix + c) or {}).get('_cmeta_entry_path')
            cache_env, places, moved = tool_caches(declared, entry)
            env.update(cache_env)
            if places:
                features[c]['tool_caches'] = places
            if con:
                for path in moved:
                    print(f'{space}cMeta info: {path}: a failure an earlier run left in the cache of {c} - put aside, '
                          f'the work is tried again')

        if add_env:
            _aggregate = result.setdefault('_aggregate', {})
            _aggregate_env = _aggregate.setdefault('env', {})

            _aggregate_env.update(env)

        # Remove lock
        del (ctx_tasks['global']['#target'])

        return result

