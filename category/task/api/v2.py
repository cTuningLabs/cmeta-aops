"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import sys
import time
import copy
import fnmatch
import json
import platform
import re
import threading
from datetime import datetime, timezone

from cmeta.category import InitCategory
from cmeta.utils.names import parse_cmeta_name


def cli_words(ctx):
    """
    The words of the command line that gave a parameter its value, as (name, value) pairs: --key=value,
    -key=value, key=value and --use.<storage key>.key=value (the name is the last part, "-" read as "_").
    The words after "--" are not read. A flag (--key, --key-), a list (--key,) and the typed values of an
    @file are not words and are never here.
    """
    cmd = ((ctx.get('origin') or {}).get('cli') or {}).get('cmd') or []
    if isinstance(cmd, str):
        import shlex
        cmd = shlex.split(cmd)

    words = set()
    for word in cmd:
        if word == '--':
            break
        if isinstance(word, str) and '=' in word:
            key, value = word.lstrip('-').split('=', 1)
            words.add((key.rsplit('.', 1)[-1].replace('-', '_'), value))

    return words


# The types of a parameter that takes a value (in cli_params or as an annotation of run()), not a flag
VALUE_TYPES = ('str', 'int', 'float')

# ... and described in cli_params only: list - one value is one whole item, more come with --key+=<value> (cMeta
# 0.45.3; an older engine leaves the value a text). An annotation list of run() is not read, as before
DESCRIBED_VALUE_TYPES = VALUE_TYPES + ('list',)


def cli_flags(ctx):
    """
    The names the command line gave as bare flags (--key, -key, --key-; "-" read as "_"), the words after "--" not
    read: a value option given so has no value, and the engine made it True or False.
    """
    cmd = ((ctx.get('origin') or {}).get('cli') or {}).get('cmd') or []
    if isinstance(cmd, str):
        import shlex
        cmd = shlex.split(cmd)

    names = set()
    for word in cmd:
        if word == '--':
            break
        if isinstance(word, str) and word.startswith('-') and '=' not in word and not word.endswith(','):
            key = word.lstrip('-').rstrip('-')
            if key and not key[0].isdigit():
                names.add(key.rsplit('.', 1)[-1].replace('-', '_'))

    return names


def value_params_of(func, described):
    """
    The parameters that take a value: described in cli_params as str, int or float or with a list of values, or
    annotated so by run(), or not annotated with a text or a number as the default; name -> its description (the
    hint and the values it may have).
    """
    out = {}
    try:
        import inspect
        for name, p in inspect.signature(func).parameters.items():
            a = getattr(p.annotation, '__name__', p.annotation)
            default = p.default
            if a in VALUE_TYPES or (p.annotation is inspect.Parameter.empty and not isinstance(default, bool)
                                    and isinstance(default, (str, int, float))):
                out[name] = {}
    except Exception:
        pass

    for name, desc in (described or {}).items():
        d = {'type': desc} if isinstance(desc, str) else (desc if isinstance(desc, dict) else {})
        if str(d.get('type', '')).strip().lower() in DESCRIBED_VALUE_TYPES or d.get('values') is not None:
            out[name] = d
        if d.get('bare'):
            # the task says what the bare flag means ("bare: choose from a list"): it takes a value or none
            out.pop(name, None)

    return out


def bare_value_options(ctx, ctx_tasks, task_api_code, cdesc, artifact_alias):
    """
    A value option given as a bare flag ("--version", not "--version=13.4") arrives as True or False: stop with a
    message that says what the option takes, before the task reads a boolean as a version, a path or a word (a
    traceback, or a tool looked for at the path "True" - 2026-10-30).
    """
    if 'cli' not in ctx.get('origin', {}):
        return {'return': 0}

    params = ctx_tasks['params']
    bare = [k for k in cli_flags(ctx) if isinstance(params.get(k), bool)]
    if not bare:
        return {'return': 0}

    values = value_params_of(getattr(task_api_code, 'run', None), cdesc.get('cli_params'))
    for name in sorted(bare):
        if name in values:
            d = values[name]
            option = '--' + name
            text = f'"{option}" of task "{artifact_alias}" needs a value: {option}=<value>'
            if d.get('values') is not None:
                text += ' (one of ' + ', '.join(map(str, d['values'])) + ')'
            if d.get('hint'):
                text += ' - ' + str(d['hint'])
            return {'return': 1, 'error': text}

    return {'return': 0}


def read_cli_words(cm, ctx, ctx_tasks, task_api_code, cdesc, artifact_alias):
    """
    The words of the command line among this task's parameters, read by what its run() expects (cMeta 0.37+):
    a word for a parameter run() annotates bool becomes a boolean, a word for a parameter the task describes
    in its _desc (cli_params) its described type, checked against the values and the range; any other word
    stops the run with a message naming the parameter and the task. Only the words the command line gave to
    THIS task are read (cli_words): a value a parent's code passes to a sub-task is a Python value and stays
    as it is - a path given to download-file's check_file, then annotated bool, was read as a bool and stopped
    every release download (2026-10-14). Called before the task's init hook (its own words) and again after
    the --use merge (the words for a sub-task); a converted value is no longer a string. An older engine has
    no helper and the words stay text; `cli_types: false` in the task's _desc keeps them text for this task.
    A value option given without its value stops the run first (bare_value_options).
    """
    r = bare_value_options(ctx, ctx_tasks, task_api_code, cdesc, artifact_alias)
    if r['return'] > 0:
        return r

    typed_params_from_cli = getattr(cm.utils, 'typed_params_from_cli', None)

    if typed_params_from_cli is None or 'cli' not in ctx.get('origin', {}) or not cdesc.get('cli_types', True) \
            or not cm.utils.cli_types_enabled():
        return {'return': 0}

    # A task without code (its uses alone) is read by what its cli_params describe: "--shell=bash" for a task
    # that takes cmd, powershell or all stops the run instead of running nothing (2026-10-31)
    run = getattr(task_api_code, 'run', None) if task_api_code is not None else None
    if run is None:
        if not cdesc.get('cli_params'):
            return {'return': 0}
        run = lambda: None

    words = cli_words(ctx)
    typed = {k: v for k, v in ctx_tasks['params'].items() if isinstance(v, str) and (k, v) in words}
    if not typed:
        return {'return': 0}

    r = typed_params_from_cli(run, typed, cdesc.get('cli_params'), where = f' of task "{artifact_alias}"')
    if r['return'] > 0:
        return r

    ctx_tasks['params'].update(typed)

    return {'return': 0}

# The cache attempts begun by the runs of one ctx (id(ctx) -> a stack): released by run() however a run ends
_CACHE_ATTEMPTS = {}

# The task runs of this thread, innermost last (their contexts). A run started from inside a task without that task's
# context is a run of its own: it takes the pins the outer run was given, and nothing else (see Category.run).
_ACTIVE = threading.local()

PLAIN_VERSION = re.compile(r'^\d+(\.\d+)*$')


def alias_part(text):
    """
    A text as a part of an artifact's alias - one name: what would split it into folders (/ and \\) or is refused
    in a file name on some system (: * ? " < > |) becomes "-". The extra part of a cache entry's alias comes from a
    task's parameters (cache_extra_alias: a clone's name and checkout, a model's name), and a checkout such as
    "max/v26.7.0" or "release/2.12" made the entry a nested folder.
    """
    return re.sub(r'[\\/:*?"<>|]+', '-', str(text))


def switched_on(name):
    """An environment switch of the task engine that is on unless it says off (off, no, false, 0)."""
    return str(os.environ.get(name, '')).strip().lower() not in ('off', 'no', 'false', '0')


def plain(x):
    """
    A copy of a request's parameters that a JSON file can hold (a context is written to files: --save, a cache
    entry): dicts, lists, texts, numbers and switches as they are, a tuple or a set as a list, anything else as its
    text.
    """
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [plain(v) for v in x]
    if x is None or isinstance(x, (str, int, float, bool)):
        return x
    return repr(x)[:200]


def request_differences(first, now, result = None):
    """
    What a request of a storage key asks (now: its parameters) that the FIRST request of that key in the run did not
    (first): {parameter path: (asked now, asked first)} - only what the new request says itself; what it leaves open is
    no difference. A version asked now where the first request left it open is no difference when the first result
    has that version (3.13 for a result 3.13.15), and is not judged when it is no plain number (latest, a range). A plain
    version the first result has is no difference whatever the first request asked (2026-12-25: gcc 7.5.0 asked after
    "<9" on a Jetson Nano, whose result was 7.5.0, was said as a conflict).
    """
    out = {}

    def walk(prefix, a, b):
        for k, v in (a or {}).items():
            name = f'{prefix}.{k}' if prefix else str(k)
            old = b.get(k) if isinstance(b, dict) else None
            if isinstance(v, dict):
                walk(name, v, old if isinstance(old, dict) else {})
            elif v is None or v == '' or v == []:
                continue
            elif v != old:
                out[name] = (v, old)

    walk('', now if isinstance(now, dict) else {}, first if isinstance(first, dict) else {})
    v = out.get('version')
    if v:
        asked, have = str(v[0]), str((result or {}).get('version') or '') if isinstance(result, dict) else ''
        has_it = bool(PLAIN_VERSION.match(asked)) and bool(have) and (have == asked or have.startswith(asked + '.'))
        if has_it or (v[1] in (None, '', []) and not PLAIN_VERSION.match(asked)):
            del out['version']
    return out


class Category(InitCategory):
    """
    """

    def __init__(self, *args, **kwargs):

        self.CACHE_FILE_WITH_RESULTS = 'cmeta-task-cached-result.json'
        self.CACHE_FILE_WITH_CTX = 'cmeta-task-cached-ctx.json'
        self.SAVE_FILE_WITH_RESULTS = 'cmeta-task-saved-result.json'
        self.SAVE_FILE_WITH_CTX = 'cmeta-task-saved-ctx.json'

        self.control1 = [
            'arg1', 
            'task_name', 
            'tags', 
            't', 
            'ver', 
            'info', 
            'save', 
            'save_here', 
            'use', 
            'uses',
            'store_global', 
            'storage_key',
            'rem',
            'check_versions',
            'cv',
            'skip_clean_local',
            'on',                # run on any host: --on=<host | docker[:template] | podman[:template] | wsl[:template]>; its options are --on_<name>
            'on_block',          # the "on:" block of the artifact that started the run (a program's, handed over by the program category)
            'cmd_prepare',       # the decoupled run: --cmd_prepare[=<step>] writes _run_before / _run_after at a cmd step and stops there
            'cmd_resume',        # --cmd_resume[=<step>]: that step takes what _run_before left (_run_rc.txt ...) and the run goes on
            'cmd_shell',         # --cmd_shell[=<step>|all]: a shell instead of that step's command(s); the run goes on when it exits
        ]

        # Passed further to customization APIs ...
        self.control2 = [
            'path',
            'skip',
            'cache',
            'cache_repo',
            'cache_repo_key',    # the key of config::task cache_repos that names the repository of this task's cache entries (data tasks: data)
            'cache_name',
            'cache_extra_alias', 
            'cache_extra_params', 
            'cache_extra_tags',
            'update', 
            'clean', 
            'new',
        ]

        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def _unused_pins(self, ctx, given):
        """
        At the end of the outermost run that ended well: the pins given to it (given: the command line's
        --use.<storage key>.<param>, the "use" of a Python caller - not the machine's own defaults, not what a task
        of the run pins for its own sub-tasks) whose storage key no task of the run had, the runs of their own it
        started included. Kept in ctx['tasks']['use_unused'] and said on the console, with the storage keys
        that did run: a pin under a key that is not a task's storage key changes nothing, silently - the version one
        believes to test is not the one that ran. Not judged: a run whose pins went to another machine
        (ctask.run_pins, --on) or that stopped in check_params (help, versions). CMETA_TASK_UNUSED_PINS=off: nothing.
        """
        t = ctx.get('tasks') or {}
        ran = t.get('storage_keys') or {}
        if not isinstance(given, dict) or not given or not ran or t.get('pins_not_judged'):
            return
        unused = sorted(str(k) for k in given if k not in ran)
        t['use_unused'] = unused
        if unused and (ctx.get('control') or {}).get('con'):
            keys = sorted(str(k) for k in ran)
            for k in unused:
                print(f'cMeta info: --use.{k} was given, and no task of this run has the storage key "{k}" - the storage keys of this run: '
                      + ', '.join(keys[:60]) + (f', ... ({len(keys)})' if len(keys) > 60 else ''))

    ############################################################
    def run(
            self,
            params,
    ):
        """
        """
        ctx = params.get('ctx')
        key = id(ctx) if ctx is not None else None
        stack = _CACHE_ATTEMPTS.setdefault(key, []) if key is not None else []
        depth = len(stack)

        # "cx ... -r": the outermost task run of the process writes the reproduction folder when it ends
        # (repro/<stamp>/ in the directory the command was run from, see provenance.write_repro)
        repro = ctx.get('repro') if isinstance(ctx, dict) else None
        if repro is not None:
            repro['_task_depth'] = repro.get('_task_depth', 0) + 1

        active = getattr(_ACTIVE, 'runs', None)
        if active is None:
            active = _ACTIVE.runs = []

        # A run started from inside a task WITHOUT that task's context is a run of its own - nothing the outer run
        # chose is taken (ctx['tasks']['global']), nothing it chooses is seen there. It still takes the pins the
        # outer run was given (--use.<storage key>.<param>, a caller's "use"): a version asked at the top holds for
        # every sub-run, below this call's own "use". Said with -v, kept in ctx['use_inherited'].
        if isinstance(ctx, dict) and 'tasks' not in ctx and active and switched_on('CMETA_TASK_INHERIT_PINS'):
            given = ((active[-1].get('tasks') or {}).get('use_run')) or {}
            own = params.get('use')
            if given and (own is None or isinstance(own, dict)):
                # (its own list replaces the list it would take: a caller that hands the pins on by hand gets no item twice)
                params = dict(params, use = self.cm.utils.common.deep_merge(copy.deepcopy(given), copy.deepcopy(own or {}), append_lists=False))
                ctx['use_inherited'] = copy.deepcopy(given)

        # A sub-task on the context of a task that runs (the same stack): what it changes there is given back to the
        # caller when it ends well (_finish_run) - and, since 2026-11-23, when it FAILS too (below): a caller that goes
        # on after a failure has its own params, local values, control, the results the sub-task took out of the run
        # to choose its own (preserve_global_keys) and its folder again.
        # (the outermost run of this thread says, when it ends well, the pins nothing took - _unused_pins)
        outermost = not active
        top_use = params.get('use') if outermost else None

        before = None
        if isinstance(ctx, dict) and any(x is ctx for x in active) and switched_on('CMETA_TASK_RESTORE'):
            t = ctx.get('tasks') or {}
            before = ({k: t[k] for k in ('params', 'cparams', 'local') if k in t}, ctx.get('control'),
                      dict(t.get('global') or {}), os.getcwd())
        if isinstance(ctx, dict):
            active.append(ctx)

        failed = True
        try:
            result = self._run(params)
            failed = not isinstance(result, dict) or result.get('return', 0) > 0

            if repro is not None and repro.get('_task_depth') == 1:
                self._write_repro(ctx, result)

            if outermost and not failed and isinstance(ctx, dict) and switched_on('CMETA_TASK_UNUSED_PINS'):
                self._unused_pins(ctx, top_use)

            return result

        finally:
            if isinstance(ctx, dict) and active and active[-1] is ctx:
                active.pop()

            # A run of its own that ends: the storage keys it ran are known to the run that started it (a pin of that
            # one that reached a tool here was taken), and so is a hand-over of the pins to another machine
            if isinstance(ctx, dict) and active and not any(x is ctx for x in active):
                mine, up = ctx.get('tasks') or {}, active[-1].setdefault('tasks', {})
                if mine.get('storage_keys'):
                    up.setdefault('storage_keys', {}).update(mine['storage_keys'])
                if mine.get('pins_not_judged'):
                    up['pins_not_judged'] = True

            if failed and before is not None:
                t = ctx.setdefault('tasks', {})
                t.update(before[0])
                if before[1] is not None:
                    ctx['control'] = before[1]
                g = t.setdefault('global', {})
                for k, v in before[2].items():
                    g.setdefault(k, v)
                try:
                    os.chdir(before[3])
                except OSError:
                    pass

            if repro is not None:
                repro['_task_depth'] -= 1

            # Whatever this call began in a cache entry and did not finish (an error return on the way,
            # an exception) is released here: the running file goes, the entry lock is dropped; the
            # entry stays tmp or failed and resumable - never locked by a process that is gone
            while len(stack) > depth:
                self._cache_release_attempt(stack.pop())
            if key is not None and not stack:
                _CACHE_ATTEMPTS.pop(key, None)

    ############################################################
    def _write_repro(self, ctx, result):
        """The reproduction folder of a run started with -r (--repro): repro/<stamp>/ with the request that reruns
        it with every tool pinned to its version (cx @repro/<stamp>/repro.json), the tools and the run's facts."""
        try:
            from task_c36be4b9314a45e0.api import provenance
        except ImportError as e:
            print (f'cMeta warning: the reproduction files were not written (the provenance module could not be loaded: {e})')
            return

        r = provenance.write_repro(self.cm, ctx, result, cmeta_version = getattr(self.cm, '__version__', None))
        con = (ctx.get('control') or {}).get('con', False)
        if r.get('warning'):
            print (f'cMeta warning: {r["warning"]}')
        elif con and r.get('folder'):
            folder = os.path.relpath(r['folder'], (ctx.get('origin') or {}).get('pwd') or os.getcwd())
            print ('')
            print (f'cMeta info: the reproduction files are in {folder} ({len(r.get("pins") or {})} tool version(s) pinned): '
                   f'"cx @{folder.replace(os.sep, "/")}/{provenance.REPRO_REQUEST_FILE}" reruns this command with them')

    ############################################################
    def _run(
            self,
            params,
    ):
        """
        """

        if self.cm.debug:
            self.logger.debug("RUNNING task api v1 run")

        ctx = params['ctx']

        inside_cli = 'cli' in ctx.get('origin',{})

        time_start = time.perf_counter()

        arg1 = params.get('arg1')
        if params.get('task_name'): 
            arg1 = params['task_name']
        tags = params.get('tags')
        if tags is None: 
            tags = params.get('t')
        ver = params.get('ver')
        info = params.get('info')
        use = params.get('use')
        uses = params.get('uses')

        save = params.get('save', False)
        save_here = params.get('save_here', False)
   
        store_global = params.get('store_global')
        storage_key = params.get('storage_key')

        skip_clean_local = params.get('skip_clean_local')

        saved_ctx_control = ctx['control'].copy()

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        ctx_tasks = ctx.setdefault('tasks', {})
        nested_call = ctx_tasks.setdefault('nested_call', 0)
        space = '  ' * nested_call if verbose else ''

        # "Run on any host": --on=<ref> (or the artifact's own "on:" block) on the outermost task of a command line
        # delegates the whole command line to a host - see below, once the task's _desc.yaml is loaded

        check_versions = params.get('check_versions')
        if check_versions is None:
            check_versions = params.get('check_versions')

        # The version check of a cached tool (its entry's version against the tool's real one) runs for the tool asked
        # on the command line of this call only (--check_versions): the global setting below never ran one (the
        # entries' default skipped it), and switching it on for every nested tool cost seconds per reuse (a CUDA
        # chain) and would throw away the entries of tools that update themselves (2026-10-30, the user)
        explicit_check = check_versions is True or str(check_versions).strip().lower() in ('true', 'yes', 'on', '1')

        if check_versions is None:
            check_versions = ctx['tasks'].get('global', {}).get('init', {}).get('tool', {}).get('check_versions')
        if check_versions is None:
            check_versions = False

        cur_dir = os.getcwd()
        cache_path = None
        work_dir = cur_dir

        cache_sep = self.cmeta['cache_alias_separator']

        uses_categories = self.cmeta['uses_categories']

        if use is not None and type(use) != dict:
             return self.cm.error(f'type of "use" is "{type(use)}" in "{__file__}" ({__name__}) but it must be "dict"')

        if use is None:
            use = {}

        ctx_use = ctx_tasks.setdefault('use', {})

        # The machine's own defaults of --use (config::task "use": cx config set task --meta.use.python.tool_path=...;
        # an instance of a stack template gets them from its template, so that a program inside takes the image's own
        # Python), read once by the outermost task of a command line; the command line's --use wins
        if nested_call == 0 and not ctx_tasks.get('use_defaults_read'):
            ctx_tasks['use_defaults_read'] = True
            rc = self.cm.access({'category': 'config,cc6bfe174be847ed', 'command': 'get', 'arg1': 'task', 'con': False})
            defaults = ((rc.get('config_cmeta') or {}).get('use') if rc.get('return', 1) == 0 else None) or {}
            if isinstance(defaults, dict) and defaults:
                ctx_use = self.cm.utils.common.deep_merge(copy.deepcopy(defaults), ctx_use, append_lists=True)
                ctx_tasks['use'] = ctx_use

        if con and verbose and nested_call == 0 and ctx.get('use_inherited'):
            print(f'{space}PINS: this run is started from inside another one and takes the pins that one was given: {ctx["use_inherited"]}')

        if use:
            ctx_use = self.cm.utils.common.deep_merge(ctx_use, copy.deepcopy(use), append_lists=True)

            # The pins given for this run (the command line's --use, a caller's "use") kept apart from the machine's
            # own defaults above: what goes with a sub-run on ANOTHER machine, whose defaults are its own
            # (ctask.run_pins - a job in a pod, a command on a host). Nothing reads it in a run's own process.
            ctx_tasks['use_run'] = self.cm.utils.common.deep_merge(ctx_tasks.get('use_run') or {}, copy.deepcopy(use), append_lists=True)

        ###########################################################################################
        # SELECT TASK ARTIFACT

        self_category = ctx['category'].copy()

        p = {'category':uses_categories['utils'],
             'command':'select_artifact',
             'select_category':self_category,
             'select_artifact':arg1,
             'select_tags':tags,
             'con':con,
             'quiet':quiet,
             'load_files':['_desc'],
             'space':space,
             'load_api': True,
             'load_api_ver': ver,
             'load_api_class': 'CTask',
             'inside_cli': inside_cli,
        }

        r = self.cm.access(p)
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 1
            return r

        artifact = r['artifact']
        cdesc = r['loaded_files']['_desc'].get('data', {})

        task_path = artifact['path']

        ###########################################################################################
        # RUN ON ANY HOST: --on=<ref> on the outermost task of a command line delegates the whole command line, as
        # typed, to that host (a fleet host, or an instance of a container template made on the way) and returns
        # its result; without the word, the artifact's own route ("on:" in its _desc.yaml - the task's, or the
        # program's handed over by the program category) decides: requires_os, a route per OS, a default. The
        # inner run carries CMETA_ON=here and never delegates again. cx program run, cx tool setup and cx app run
        # all pass through here, so one word serves them all

        if nested_call == 0 and os.environ.get('CMETA_ON', '') != 'here':
            on = str(params.get('on') or '').strip()
            if not on:
                r_route = self._route_of(params.get('on_block') or cdesc.get('on') or cdesc.get(True),
                                         (artifact.get('cmeta_ref_parts') or {}).get('artifact_alias') or str(params.get('arg1') or 'the task'))
                if self.cm.catch_error(r_route): return r_route
                on = r_route['route']
            if on and on != 'here':
                # (the pins go with the command line: what takes them is seen on that host, not here)
                ctx_tasks['pins_not_judged'] = True
                return self._run_on(ctx, params, on, con, quiet, verbose)
            screen_option = params.get('on_screen')
            if screen_option is not None and screen_option is not False and str(screen_option).strip().lower() not in ('false', 'no', 'off', '0'):
                return self.cm.error('--on_screen needs --on=<host> (or an artifact route to another host)')

        cmeta = artifact['cmeta']
        cmeta_ref_parts = artifact['cmeta_ref_parts']

        artifact_alias = r['artifact_alias']
        artifact_uid = r['artifact_uid']
        artifact_au = r['artifact_au']

        category_alias = r['category_alias']
        category_uid = r['category_uid']

        # THE DECOUPLED RUN (--cmd_prepare / --cmd_resume / --cmd_shell): read by the outermost task of a call, kept in
        # ctx['tasks']['decoupled'] for the task cmd, which acts at the step it names (see _decoupled_request)
        if nested_call == 0:
            rd = self._decoupled_request(ctx_tasks, params, cdesc, artifact_alias, quiet, inside_cli)
            if self.cm.catch_error(rd): return rd

        task_api_path = r['api_path']
        task_api_code = r['api_code']
        
        if task_api_code is not None:
            task_api_code.cmeta = cmeta
            task_api_code.task_cmeta = self.cmeta
            task_api_code.task_path = task_path
            task_api_code.cache_sep = cache_sep
            task_api_code.cdesc = cdesc
            task_api_code.artifact_alias = artifact_alias
            task_api_code.artifact_uid = artifact_uid
            task_api_code.artifact_au = artifact_au
            task_api_code.artifact_path = task_path
            task_api_code.category_alias = category_alias
            task_api_code.category_uid = category_uid

            load_api_ver_resolved = r.get('load_api_ver_resolved')
            task_api_code.api_ver = load_api_ver_resolved

            if ctx['control'].get('repro', False):
                ctx['repro']['ver'] = load_api_ver_resolved

        ###########################################################################################
        # CHECK INFO (HELP)

        if task_api_code is not None and info:
            r = self.cm.utils.names.restore_cmeta_obj(cmeta_ref_parts, key='artifact', fail_on_error = self.fail_on_error)
            if self.cm.catch_error(r): return r
            category_str = r['obj']

            r = self.cm.utils.sys.get_api_info(task_api_code, 'run', f'task run {artifact_au}')
            if self.cm.catch_error(r): return r

            help_text = r['api_info']

            if con:
                print (help_text)

            return {'return':0, 'help': help_text}

        ###########################################################################################
        # CHECK WINDOWS

        if cdesc.get('fail_if_not_win', False) and os.name != 'nt':
            return self.cm.error(f'the task "{artifact_au}" can run only on Windows')

        ###########################################################################################
        # PRINT SELECTED TASK

        if con and verbose:
            if nested_call>0: print ('')
            print (f'{space}' + '=' * (100-len(space)))
            print (f'{space}TASK: {artifact_alias} ({task_path})')



        ###########################################################################################
        # Unify params to customize task, map for convenience and leave control params
        cparams = {}
        uparams = {}

        for key in params:
            if key in self.control1 + self.control2 or (isinstance(key, str) and key.startswith('on_')):
                cparams[key] = params[key]
            elif key != 'ctx':
                uparams[key] = params[key]

        params_map = cdesc.get('params_map', {})
        if params_map:
            for k in params_map:
                key = params_map[k]

                if k in uparams:
                    if k not in uparams:
                        continue

                    v = uparams.pop(k)

                    if '.' in key:
                        fix_keys = True

                        key_parts = key.split('.')

                        current_dict = {}
                        current_dict_root = current_dict

                        first_key = key_parts[0]
                        
                        # Navigate/create nested structure
                        root_key = True
                        for nested_key in key_parts[:-1]:
                            if root_key and fix_keys:
                                nested_key = nested_key.replace('-', '_')
                            if nested_key not in current_dict:
                                current_dict[nested_key] = {}
                            current_dict = current_dict[nested_key]
                            root_key = False
                        
                        # Set the final value
                        if not isinstance(current_dict, dict):
                            x = type(current_dict).__name__
                            raise TypeError(f"{current_dict} must be a dict, not {x}")

                        current_dict[key_parts[-1]] = v

                        if first_key == 'use':
                            _use = self.cm.utils.common.deep_merge(_use, current_dict_root['use'], append_lists=True)

                        elif first_key == 'ctx':
                            ctx = self.cm.utils.common.deep_merge(ctx, current_dict_root['ctx'], append_lists=True)

                        else:
                            uparams = self.cm.utils.common.deep_merge(uparams, current_dict_root, append_lists=True)

                    else:
                        uparams[key] = v

        ###########################################################################################
        # PREPARE GLOBAL CONTEXT, LOCAL VARS AND DUMMY RESULT
        # SAVE TEMPORAL PARAMS TO RESTORE AT THE END OF THE TASK !
        #   TASK MUST BE ATOMIC UNLESS LOCAL VAR IS SAVED VIA USE

        result = {'return':0}

        ctx_tasks.setdefault('global', {})

        saved_uparams = ctx_tasks.get('params')
        ctx_tasks['params'] = uparams
        saved_cparams = ctx_tasks.get('cparams')
        ctx_tasks['cparams'] = cparams

        # Local is only within a given task and sub functions but deps can't update it
        saved_local = ctx_tasks.get('local')
        if not skip_clean_local:
            ctx_tasks['local'] = {}

        # Useful to aggregate various info for the whole pipeline (such as env for complex run/compilation)
        _aggregated = ctx_tasks.setdefault('aggregated', {})

        ###########################################################################################
        # Save global if needed
        preserve_global = {}
        
        for k in cdesc.get('preserve_global_keys', []):
            if any(c in k for c in ('*', '?', '[')):
                for gk in list(ctx_tasks['global'].keys()):
                    if fnmatch.fnmatch(gk, k):
                        v = ctx_tasks['global'][gk]
                        if v is not None:
                            v = copy.deepcopy(v)
                            preserve_global[gk] = copy.deepcopy(v)
                        del (ctx_tasks['global'][gk])
            else:
                if k in ctx_tasks['global']:
                   v = ctx_tasks['global'][k]
                   if v is not None:
                       v = copy.deepcopy(v)
                       preserve_global[k] = v
                   del (ctx_tasks['global'][k])


        ###########################################################################################
        # CHECK DEPENDENCIES BEFORE INIT CALL TO TASK API (IF EXISTS)
        # Can update global/local deps

        uses_before_init = cdesc.get('uses_before_init', []).copy()
        if uses_before_init:
            r = self.use_(
                  ctx, 
                  desc = uses_before_init, 
#                  local = ctx_tasks['local'],
                  local = None,
                  task_artifact_alias = artifact_alias, 
                  task_artifact_uid = artifact_uid,
                  task_artifact_path = task_path,
                  task_api_code = task_api_code,
                  uparams = uparams,
                  self_desc = cdesc,
            )
            if self.cm.catch_error(r): return r

        ###########################################################################################
        # THE WORDS OF THE COMMAND LINE among this task's own parameters, read by what run() expects (cMeta
        # 0.37+) before the init hook sees them (--versions=no of setup); the --use words follow their merge

        r = read_cli_words(self.cm, ctx, ctx_tasks, task_api_code, cdesc, artifact_alias)
        if self.cm.catch_error(r): return r

        ###########################################################################################
        # RUN INIT FROM TASK CODE IF EXISTS
        # Can check and update params

        task_extra_uses = []
        if task_api_code is not None and hasattr(task_api_code, 'init') and callable(getattr(task_api_code, 'init')):
            r = task_api_code.init(ctx, ctx_tasks['params'])
            if self.cm.catch_error(r): return r

            if r.get('skip_run', False):
                # Early exit !!! local and params may have changed in init ...
#                ctx['tasks']['params'] = saved_uparams if saved_uparams else {}
#                ctx['tasks']['local'] = saved_local if saved_local else {}

                # Do not aggregate - already done!
                r = self._finish_run(
                        ctx, con, verbose, work_dir, cur_dir, space, save, result, save_here, call_repro = None, 
                        aggregate = False, 
                        saved_uparams = saved_uparams, 
                        saved_cparams = saved_cparams, 
                        saved_local = saved_local,
                        saved_ctx_control = saved_ctx_control,
                        preserve_global = preserve_global,
                )
                if self.cm.catch_error(r): return r
    
                # !!! Exit from this function
                return r

            if 'uses' in r:
                task_extra_uses = r['uses']

            # Customized storage_key!
            if r.get('storage_key'):
                storage_key = r['storage_key']

        ###########################################################################################
        # SAVE CALL IF SELF.DEBUG (maybe should use some other flag?)

        call_repro = None
        if self.cm.debug:
            calls = ctx_tasks.setdefault('calls', [])

            call_repro = {'params': ctx_tasks['params'].copy(), 'nested_call': nested_call}

            calls.append(call_repro)

        ###########################################################################################
        # FINISH RESOLVING STORAGE KEY AND WHERE TO STORE RESULT

        if store_global is None:
            store_global = cdesc.get('store_global')

        if not storage_key:
            storage_key = cdesc.get('storage_key')

        if storage_key:
            r = self.cm.utils.common.expand_string(storage_key, ctx_tasks)
            if self.cm.catch_error(r): return r
            storage_key = r['string']

        if not storage_key:
            storage_key = str(artifact_alias)

        # Since we use dots to expand strings as dicts, we have to replace . with _
        storage_key = storage_key.replace('.', '-')



        # (every storage key of the run is kept: at the end of the outermost run a pin whose storage key no task had
        # is said - _unused_pins)
        ctx_tasks.setdefault('storage_keys', {})[storage_key] = True

        ###########################################################################################
        # UPDATE PARAMS FROM USE BASED ON STORAGE KEY ...

        if ctx_use:
            for use_key in ctx_use:
                if use_key == storage_key:
                    use_params = ctx_use[use_key].copy()

                    use_control_params = {}

                    for k in list(use_params.keys()):
                        if k in self.control2:
                            use_control_params[k] = use_params.pop(k)

                    if use_params:
                        ctx_tasks['params'] = self.cm.utils.common.deep_merge(ctx_tasks['params'], use_params, append_lists=True)
                    if use_control_params:
                        cparams = self.cm.utils.common.deep_merge(cparams, use_control_params, append_lists=True)

        ###########################################################################################
        # THE WORDS OF THE COMMAND LINE given through --use.<key>.<param>, read by what run() expects (the
        # task's own words were read before its init hook; see read_cli_words)

        r = read_cli_words(self.cm, ctx, ctx_tasks, task_api_code, cdesc, artifact_alias)
        if self.cm.catch_error(r): return r

        ###########################################################################################
        # A DATA TASK'S REPOSITORY, known before check_params chooses where its files go: cache_repo_key in the
        # task's _desc.yaml (get-hf-model: data) or in the uses entry of its caller, resolved through the key
        # cache_repos.<key> of config::task (task init; --use.init.cache_repos.<key>=<repo> for one run). The
        # entry and its files stay together there (the task ignores file_cache): portable, shared with instances
        # and other hosts. No key, or no repository for it: as before

        if not cparams.get('cache_repo'):
            cache_repo_key = cparams.get('cache_repo_key') or cdesc.get('cache_repo_key')
            if cache_repo_key:
                data_repo = (ctx_tasks.get('global', {}).get('init', {}).get('cache_repos') or {}).get(str(cache_repo_key))
                if data_repo:
                    ctx_tasks['local']['in_data_repository'] = str(data_repo)

        ###########################################################################################
        # CHECK PARAMS INCLUDING FROM --use. ...
        # May do some basic tasks and stop

        if task_api_code is not None and hasattr(task_api_code, 'check_params') and callable(getattr(task_api_code, 'check_params')):
            r = task_api_code.check_params(ctx, ctx_tasks['params'], cparams)
            if self.cm.catch_error(r): return r

            if r.get('stop', False):
                # It's usually done when code should not continue - for example to print versions, help, etc
                # (no sub-task ran: the pins of such a run are not judged)
                ctx_tasks['pins_not_judged'] = True

                # Do not aggregate further - already done!
                rr = self._finish_run(
                        ctx, con, verbose, work_dir, cur_dir, space, save, result, save_here, call_repro,
                        aggregate = False,
                        saved_uparams = saved_uparams,
                        saved_cparams = saved_cparams,
                        saved_local = saved_local,
                        saved_ctx_control = saved_ctx_control,
                        preserve_global = preserve_global,
                )
                if self.cm.catch_error(rr): return rr

                # Hand what check_params produced (versions, status, ...) to the caller
                r.pop('stop', None)

                # !!! Exit from this function
                return r

        ###########################################################################################
        # PRINT FINAL TASK PARAMS

        _params = copy.deepcopy(ctx_tasks['params'])
        if _params and con and verbose:
            print ('')
            print (f'{space}Parameters for task "{artifact_au}":')

            def print_recursive(obj, indent=0):
                space = '  ' * indent + '  '

                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if isinstance(v, (dict, list, tuple, set)):
                            print(f"{space}* {k}:")
                            print_recursive(v, indent + 1)
                        else:
                            print(f"{space}* {k} = {v}")

                elif isinstance(obj, (list, tuple, set)):
                    for item in obj:
                        if isinstance(item, (dict, list, tuple, set)):
                            print(f"{space}-")
                            print_recursive(item, indent + 1)
                        else:
                            print(f"{space}- {item}")

                else:
                    print(f"{space}{obj}")

            print_recursive(_params, nested_call)

#            for k in _params:
#                v = _params[k]
#                if type(v) == list:
#                    print(f'{space}  * {k}:')
#                    for kk in v:
#                        print(f'{space}      - {kk}')
#                elif type(v) == dict:
#                    print(f'{space}  * {k}:')
#                    for kk in v:
#                        vv = v[kk]
#                        if type(vv) == list:
#                            print(f'{space}  * {kk}:')
#                            for kkk in vv:
#                                print(f'{space}      - {kkk}')
#                        else:
#                            print(f'{space}    * {kk} = {vv}')
#                else:
#                    print(f'{space}  * {k} = {v}')


        ###########################################################################################
        # If not local and result already exists in global, reuse result

        if store_global and storage_key and storage_key in ctx_tasks['global']:

            # REUSE DEPENDENCY RESULT FROM GLOBAL CONTEXT!!!
            if con and verbose:
                print ('')
                print (f'{space}REUSE: load task result from ctx["tasks"]["global"]["{storage_key}"]')

            result = copy.deepcopy(ctx_tasks['global'][storage_key])

            # In one run a storage key is ONE choice: this request gets the first result whatever it asks. When it
            # asks another version than the first request (or, with reuse_conflict "all", any other parameter), that
            # is said and kept (ctx['tasks']['reuse_conflicts']): another version needs a storage key or a run of its
            # own. reuse_conflict of config::task, --use.init.reuse_conflict or CMETA_REUSE_CONFLICT: warn (the
            # default), all, error, ignore.
            first_request = (ctx_tasks.get('global_requests') or {}).get(storage_key)
            if first_request is not None:
                asked = request_differences(first_request, plain(_params), result)
                mode = str((ctx_tasks['global'].get('init') or {}).get('reuse_conflict') or os.environ.get('CMETA_REUSE_CONFLICT') or 'warn').strip().lower()
                if mode not in ('all', 'error', 'ignore'):
                    mode = 'warn'
                # (what is said is what is kept: another version - any other parameter too only with "all")
                told = asked if mode == 'all' else {k: v for k, v in asked.items() if k == 'version'}
                if told and mode != 'ignore':
                    record = {'storage_key': storage_key, 'version': result.get('version') if isinstance(result, dict) else None,
                              'asked': {k: v[0] for k, v in told.items()}, 'first': {k: v[1] for k, v in told.items()}}
                    conflicts = ctx_tasks.setdefault('reuse_conflicts', [])
                    new = record not in conflicts
                    if new:
                        conflicts.append(record)
                    text = (f'"{storage_key}" was already chosen in this run' + (f' (version {record["version"]})' if record['version'] else '')
                            + ' and is used again, though this request asks '
                            + ', '.join(f'{k}={v[0]}' + (f' (the first request: {v[1]})' if v[1] not in (None, '', []) else '') for k, v in sorted(told.items()))
                            + ' - in one run a storage key is one choice; another version needs a storage key of its own, or a run of its own')
                    if mode == 'error' and 'version' in told:
                        return self.cm.error(text)
                    if new and con:
                        print(f'cMeta warning: {text}')

            # Dynamic update to result (even if cached)
            if task_api_code is not None and hasattr(task_api_code, 'finish_dynamic_result') and callable(getattr(task_api_code, 'finish_dynamic_result')):
                ctx['control'] = saved_ctx_control.copy()
                r = task_api_code.finish_dynamic_result(ctx, result, _params)
                if self.cm.catch_error(r): return r
                if 'result' in r: result = r['result']

            # Do not aggregate - already done!
            r = self._finish_run(
                    ctx, con, verbose, work_dir, cur_dir, space, save, result, save_here, call_repro, 
                    aggregate = False, 
                    saved_uparams = saved_uparams, 
                    saved_cparams = saved_cparams,
                    saved_local = saved_local,
                    saved_ctx_control = saved_ctx_control,
                    preserve_global = preserve_global,
            )
            if self.cm.catch_error(r): return r
            
            # !!! Exit from this function
            return result

        ###########################################################################################
        # EXPAND ALL CONTROL PARAMS

        path = cparams.get('path')
        skip = cparams.get('skip', False)

        cache = cparams.get('cache')

        cache_repo = cparams.get('cache_repo')

        # A data task's entries go to its data repository (resolved above, before check_params): models and datasets
        # apart from the tools of this machine
        if not cache_repo and ctx_tasks['local'].get('in_data_repository'):
            cache_repo = ctx_tasks['local']['in_data_repository']

        # Check if was forced for the whole run: --use.init.default_cache_repo=<repo> or config::task (task init)
        x_cache_repo = ctx_tasks.get('global', {}).get('init', {}).get('default_cache_repo')
        if x_cache_repo:
            cache_repo = x_cache_repo

        cache_name = cparams.get('cache_name')
        if not cache_name:
            cache_name = cdesc.get('cache_name')
            if cache_name:
                r = self.cm.utils.common.expand_string(cache_name, ctx_tasks)
                if self.cm.catch_error(r): return r
                cache_name = r['string']

        cache_extra_alias = cparams.get('cache_extra_alias')
        if not cache_extra_alias:
            cache_extra_alias = cdesc.get('cache_extra_alias')
            if cache_extra_alias:
                r = self.cm.utils.common.expand_string(cache_extra_alias, ctx_tasks)
                if self.cm.catch_error(r): return r
                cache_extra_alias = r['string']


        cache_extra_params = copy.deepcopy(cdesc.get('cache_extra_params', {}))
        if cache_extra_params:
            r = self.cm.utils.common.expand_strings_in_dict(cache_extra_params, ctx_tasks)
            if self.cm.catch_error(r): return r
        _cache_extra_params = cparams.get('cache_extra_params')
        if _cache_extra_params:
            self.cm.utils.common.deep_merge(cache_extra_params, _cache_extra_params, append_lists=True)


        cache_extra_tags = copy.deepcopy(cdesc.get('cache_extra_tags', []))
        if cache_extra_tags:
            r = self.cm.utils.common.expand_strings_in_list(cache_extra_tags, ctx_tasks)
            if self.cm.catch_error(r): return r
        _cache_extra_tags = cparams.get('cache_extra_tags')
        if _cache_extra_tags:
            if type(_cache_extra_tags)==str:
                _cache_extra_tags = _cache_extra_tags.split(',')
            for x in _cache_extra_tags:
                if x not in cache_extra_tags:
                    cache_extra_tags.append(x)


        update = cparams.get('update', False)
        clean = cparams.get('clean', False)
        new = cparams.get('new', False)

        ###########################################################################################
        # CHECK DEPENDENCIES
        _uses = cdesc.get('uses', []).copy()

        if task_extra_uses:
            _uses += task_extra_uses

        if uses:
            _uses += uses

        # Set up local context
        if _uses:
            r = self.use_(
                    ctx, 
                    desc = _uses, 
#                    local = ctx_tasks['local'],
                    local = None,
                    task_artifact_alias = artifact_alias, 
                    task_artifact_uid = artifact_uid,
                    task_artifact_path = task_path,
                    task_api_code = task_api_code,
                    uparams = uparams,
                    self_desc = cdesc,
            )
            if self.cm.catch_error(r): return r

        ###########################################################################################
        # PROCESS CACHE

        task_result_file = None
        update_cache = False
        attempt = None          # this process's attempt in a cache entry (the lookup sets it)

        cache_params = {}

        cache_features = cdesc.get('cache_features', {})
        if cache_features:
            r = self.cm.utils.common.expand_strings_in_dict(cache_features, ctx_tasks)
            if self.cm.catch_error(r): return r

        if cache_extra_params:
            cache_params = copy.deepcopy(cache_extra_params)

        if cache is None:
            cache = cdesc.get('cache')

        if cache:
            # Check if compatible with cache
            if cdesc.get('no_cache', False):
                return self.cm.error(f'the task "{artifact_au}" does not support cache')

            # May have been updated by various customizations and uses from above ...
            uparams = ctx_tasks['params']

            # Need to prepare alias and tags
            cache_alias_template = f'task{cache_sep}{artifact_alias}{{cache_extra_alias}}'

            # Note that cache_meta will be used first to match existing cache entries 
            # and later updated with extra things that shouldn't be matched, such as path
            cache_meta = {
              'cref':{
                'category_alias': 'task',
                'category_uid': category_uid,
                'artifact_alias': artifact_alias,
                'artifact_uid': artifact_uid,
              },
              'params':{},
            }

            cache_tags = [
              'task', 
              category_uid, 
              artifact_alias, 
              artifact_uid,
            ]

            # Notice that path should also separate entries, i.e.
            # if we want to download a file to a different place, it should have 
            # different cache entry ... If one wants to reuse existing one,
            # they sould use --update
            if path:
                cache_meta['path'] = path

            if cache_extra_tags:
                if type(cache_extra_tags) == list:
                    cache_tags += cache_extra_tags
                else:
                    cache_tags += cache_extra_tags.split(',')

            # Check if params keys are defined in cdesc to be added to cache_tags
            for k in cdesc.get('cache_params', []):
                # Check if need to expand
                v = None

                if k.startswith('{{') and k.endswith('}}'):
                    k = k[2:-2]

                    r = self.cm.utils.common.expand_string(k, ctx_tasks)
                    if self.cm.catch_error(r): return r
                    v = r['string']

                kk = k[1:] if k.startswith('@') else k

                if v is None:
                    v = uparams.get(kk)
    
                if v is not None:
                    cache_params[k] = v

            if task_api_code is not None:
                r = task_api_code.customize_cache_artifact(
                      ctx, 
                      cache_alias_template, 
                      cache_extra_alias, 
                      cache_meta, 
                      cache_tags, 
                      cache_params, 
                      uparams,
                      cache_features = cache_features,
                )
                if self.cm.catch_error(r): return r

                if cache_name is None and 'cache_name' in r: 
                    cache_name = r['cache_name']
                if 'cache_extra_alias' in r: 
                    cache_extra_alias = r['cache_extra_alias']
                if 'cache_alias_template' in r: 
                    cache_alias_template = r['cache_alias_template']

            # Check if exists
            ii = {'category': uses_categories['cache'],
                  'command': 'find',
                 }

            cache_meta['params'] = self.cm.utils.common.deep_merge(cache_meta['params'], cache_params, append_lists=False)

            if cache_name:
                cache_name = cache_name.lower() # Force lower to avoid various issues ...
                ii['arg1'] = cache_name
            else:
                ii['tags'] = cache_tags
                ii['match'] = cache_meta
                ii['match_empty_version'] = True

            if cache_repo and not cache_name:
                ii['arg1'] = cache_repo + ':'

            # The query as the find makes it: with the fuzzy @ keys (versions with conditions)
            find_query = copy.deepcopy(ii)

            # Just for printing later if needed
            cache_meta_params_copy = cache_meta['params'].copy()

            # Clean params in cache_meta that that start from @ -
            # these are fuzzy versions with conditions
            # that should be resolved to the normal key

            for key in list(cache_meta['params'].keys()):
                if key.startswith('@'):
                    del(cache_meta['params'][key])

            for key in list(cache_params.keys()):
                if key.startswith('@'):
                    del(cache_params[key])

            # What this request asked for: recorded in a new entry, and the rule by which a resumable
            # entry is this request's attempt and no other's. Taken BEFORE the fuzzy keys were dropped, under
            # their plain names: a setup asks for its version as `@version`, and without it a failed
            # `--version=9.9.9` entry recorded {name} only and was resumed by the request WITHOUT a version
            # (the torchvision incident again - seen with jq on Windows, 2026-10-09 17:41).
            request_params = {}
            for key, value in copy.deepcopy(cache_meta_params_copy).items():
                request_params[key[1:] if key.startswith('@') else key] = value

            def create_entry():
                """A new entry for this request, tagged tmp, with the request recorded."""
                name = cache_name
                alias = None
                uid = None
                if not name:
                    uid = self.cm.utils.generate_cmeta_uid()
                    extra = '' if cache_extra_alias is None else cache_sep + alias_part(cache_extra_alias)
                    alias = cache_alias_template.replace('{cache_extra_alias}', extra) + cache_sep + uid
                    name = f'{alias},{uid}'.lower()
                    if cache_repo:
                        name = cache_repo + ':' + name

                meta = copy.deepcopy(cache_meta)
                meta['request_params'] = copy.deepcopy(request_params)

                r = self.cm.access({'category':uses_categories['cache'],
                                    'command':'create',
                                    'arg1':name,
                                    'tags':cache_tags + ['tmp'],
                                    'meta':meta
                    })
                if self.cm.catch_error(r, fail16=True):
                    r['return'] = 1
                    return r

                made_meta = r['meta']
                if uid is None:
                    uid = str(made_meta.get('artifact', '')).split(',')[-1].strip()
                if alias is None:
                    alias = os.path.basename(r['path'])

                return {'return':0, 'path': r['path'], 'meta': made_meta, 'name': name,
                        'ref_parts': {'artifact_alias': alias, 'artifact_uid': uid, 'artifact_alias_lowercase': alias.lower()}}

            # ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
            # Search in cache, classify, choose - under the creation lock of the cache repository
            r = self._cache_lookup(ctx, uses_categories, find_query, new, cache_repo, cache_name, request_params, path,
                                   task_api_code, uparams, artifact_alias, create_entry, con, verbose, space)
            if r['return']>0: return r

            cache_artifacts = r['ok']
            tmp_cache_artifacts = r['resumable']
            attempt = r['attempt']

            ###########################################################################################
            # Check if has cache_features
            if cache_features and len(cache_artifacts)>0:
                # First try to find if there are matching ones
                matched_cache_artifacts = []
                unmatched_cache_artifacts = []

                for cache_artifact in cache_artifacts:
                    x = cache_artifact['cmeta'].get('params', {})

                    if self.cm.utils.common.matches_query(x, 
                                                          cache_features, 
                                                          match_version_func = self.cm.repos.match_version_func, 
                                                          match_empty_version = True):
                        matched_cache_artifacts.append(cache_artifact)
                    else:
                        unmatched_cache_artifacts.append(cache_artifact)

                # If have matched artifacts, good - can keep going ...
                if matched_cache_artifacts:
                    cache_artifacts = matched_cache_artifacts

                elif unmatched_cache_artifacts:
                    text = ''

                    if verbose:
                        text += '\n'

                    text += f'{space}WARNING: cache entries found for task "{artifact_alias}"'

                    if cache_meta_params_copy:
                        text += ' with parameters:\n'
                        for p in sorted(cache_meta_params_copy):
                            v = str(cache_meta_params_copy[p])
                            text += f'{space}      * params.{p} = {v}\n'

                    text += f'{space}'

                    if cache_meta_params_copy:
                        text += 'and '

                    text += 'with features:\n'
                    for p in sorted(cache_features):
                        v = str(cache_features[p])
                        text += f'{space}      * params.{p} = {v}\n'

                    if con:
                        print (text)

                    x = f'{space}However, only one cache entry should exist with such parameters and different features.'
                    if quiet or update:
                        print (f'{x} Updating ...')
                    else:
                        r = self._ask(f'{space}{x} Update (Y/n)? ', '-q (--quiet) or --update to update it without asking')
                        if r['return']>0: return r
                        y = r['answer'].strip().lower()

                        if y in ['n', 'no']:
                            return self.cm.error(text + ' Cache update was cancelled by user')

                    update = True
                    cache_artifacts = unmatched_cache_artifacts

            ###########################################################################################
            # Merge back cache_features to cache_params

            if cache_features:
                for key in list(cache_features.keys()):
                    if key.startswith('@'):
                        del(cache_features[key])

                cache_meta['params'] = self.cm.utils.common.deep_merge(cache_meta['params'], cache_features, append_lists=False)
                cache_params = self.cm.utils.common.deep_merge(cache_params, cache_features, append_lists=False)

            ###########################################################################################
            if len(cache_artifacts)>1:

                text = ''

                if verbose:
                    text += '\n'

                text += f'{space}WARNING: More than 1 cache entry found for task "{artifact_alias}"'

                if cache_meta_params_copy:
                    text += ' with parameters:\n'
                    for p in sorted(cache_meta_params_copy):
                        v = str(cache_meta_params_copy[p])
                        text += f'{space}      * params.{p} = {v}\n'
                    text += '\n'
                else:
                    text += '. '

                text += f'{space}Please select'

                # Call base find function to find an artifact with a website
                p = {'category': uses_categories['utils'],
                     'command': 'select_artifact',
                     'select_category': 'cache',
                     'select_text': text,
                     'artifacts': cache_artifacts,
                     'cmeta_params_keys': ['params', 'path'],
                     'skip_uids': True,
                     'con': con,
                     'quiet': quiet,
                     'space': space,
                     'allow_skip': True,
                }

                # The order of the selection: the task's own keys or the default ones, then the entries that
                # are still equal come newest first - the same entry on every machine
                equal_keys, p['sort_keys'] = self._cache_selection_keys(cdesc)

                if not quiet and self._cache_equal_entries(cache_artifacts, equal_keys):
                    p['select_text'] += f' (entries with the same {self._cache_key_names(equal_keys)} are listed newest first)'

                r = self.cm.access(p)
                if self.cm.catch_error(r, fail16 = True):
                    r['return'] = 1
                    return r

                if r.get('skipped', False):
                    cache_artifacts = []
                else:
                    # A quiet selection that only the time of creation decided says so in one line
                    if con and quiet:
                        note = self._cache_newest_note(r['artifacts'], r['artifact'], equal_keys)
                        if note:
                            print (f'{space}{note}')

                    cache_artifacts = [r['artifact']]


            ###########################################################################################
            if len(cache_artifacts) == 1:
                cache_artifact = cache_artifacts[0]

                cache_path = cache_artifact['path']
                cache_meta = cache_artifact['cmeta']

                if not path:
                    path = cache_meta.get('path')


                ###############################################################################################
                if 'tmp' not in cache_artifact['cmeta'].get('tags',[]) and not update and not clean:

                    ###########################################################################################
                    ###########################################################################################
                    ###########################################################################################
                    # RETURN CACHED RESULT IF ENTRY IS VALID!!!!!!

                    cache_artifact_params = cache_artifact['cmeta'].get('params',{})
                    invalidate = False
                    delete = False
                    problem = False

                    x_cache_artifact_alias = cache_artifact['cmeta_ref_parts'].get('artifact_alias')
                    x_cache_artifact_uid = cache_artifact['cmeta_ref_parts']['artifact_uid']

                    # Check if check_cache_path (for example from git that may be deleted)
                    ca_check_path = cache_artifact_params.get('git_path')

                    if ca_check_path and not os.path.isdir(ca_check_path):
                        invalidate = True

                    if not invalidate:
                        # Check if tool path and version is correct
                        ca_check_path = cache_artifact_params.get('tool_path')

                        if check_versions and ca_check_path:
                            if (os.path.isfile(ca_check_path) or os.path.isdir(ca_check_path)):
                                x_version = cache_artifact['cmeta'].get('params', {}).get('version')
                                x_name = cache_artifact['cmeta'].get('params', {}).get('name')
                                skip_cache_version_check = cache_artifact['cmeta'].get('skip_cache_version_check', not explicit_check)
                                if not skip_cache_version_check and x_version and x_name:
                                    x_cref = cache_artifact['cmeta'].get('cref')

                                    if x_cref.get('artifact_uid') in ['a2f9b61079ce4333'] and \
                                       x_cref.get('category_uid') in ['c36be4b9314a45e0']:

                                        if con and verbose:
                                            print ('')
                                            print (f'{space}CHECK: checking version for {x_name} ...')

                                        _con = con
                                        ii = {
                                              'category': self_category,      # task
                                              'command': 'run',
                                              'arg1': x_cref['artifact_uid'], # setup
                                              'name': x_name,
                                              'cache': False,
                                              'skip_detect': False, # Needed for libs and tools that force skip detect
                                              'skip_install': True,
                                              'skip_build': True,
                                              'version_check': True,
                                              'tool_path': ca_check_path,
                                              'timeout': 200,
                                              'quiet': quiet,
                                              'con': False,
                                              'verbose': False,
                                        }

                                        x_with = cache_artifact['cmeta'].get('params',{}).get('with',{})
                                        if x_with:
                                            ii['with'] = x_with

                                        x_use = cache_artifact['cmeta'].get('params',{}).get('use',{})
                                        if x_use:
                                            ii['use'] = x_use

                                        ii['ctx'] = ctx

                                        r = self.cm.access(ii)
                                        # Note that if something goes wrong with detection of the version,
                                        # the command will fail, but we should not fail and quit here but continue working ...
                                        # I also added error 32 if we didn't detect tool or there was some fail.
                                        # We may want to improve this functionality based on convenience...

                                        ctx['control']['con'] = _con

                                        ret = r['return']

    #                                    if self.cm.catch_error(r): return r

                                        if ret >0 :
                                            if con:
                                                print ('')
                                                print (f'{space}WARNING: There is a problem running the tool in cache entry {x_cache_artifact_alias} to check version:')
                                                print ('')
                                                err = r['error']
                                                print (f'{space}  {err}')
                                                print ('')
                                                if quiet:
                                                    # A quiet run asks nothing: the default (the entry is kept)
                                                    x = ''
                                                else:
                                                    r = self._ask(f'{space}Would you like to delete this potentially oudated cache entry (y/N): ',
                                                                  '-q (--quiet) to keep it without asking')
                                                    if r['return']>0: return r
                                                    x = r['answer']
                                                print ('')

                                                if x.strip().lower() in ['y', 'yes']:
                                                    delete = True

                                            # If console, we ask to delete, otherwise we keep running ...

                                        else:
                                            x_detected_version = r['version']

                                            if x_detected_version != x_version:
                                                problem = True

                                                if con:
                                                    print ('')
                                                    print (f'WARNING: The version in cache entry {x_cache_artifact_alias} has changed:')
                                                    print ('')
                                                    print (f'  Cache version: {x_version}')
                                                    print (f'  Detected real version: {x_detected_version}')
                                                    print ('')
                                                    if quiet:
                                                        # A quiet run asks nothing: the default, as for a missing path below
                                                        print ('Quietly deleting this potentially outdated cache entry ...')
                                                        x = 'Y'
                                                    else:
                                                        r = self._ask('Would you like to delete this potentially oudated cache entry (Y/n): ',
                                                                      '-q (--quiet) to delete it without asking')
                                                        if r['return']>0: return r
                                                        x = r['answer']
                                                    print ('')

                                                    if x.strip().lower() in ['', 'y', 'yes']:
                                                        delete = True

                            elif not (os.path.isfile(ca_check_path) or os.path.isdir(ca_check_path)):
                                invalidate = True

                    if invalidate:
                        if con:
                            print ('')
                            print (f'WARNING: Cache entry "{x_cache_artifact_alias}" exists but related path is missing:')
                            print ('')
                            print (f'  {ca_check_path}')
                            print ('')
                            if quiet:
                                print ('Quietly deleting this potentially outdated cache entry ...')
                                print ('')
                                x = 'Y'
                            else:
                                r = self._ask('Would you like to delete this potentially outdated cache entry (Y/n): ',
                                              '-q (--quiet) to delete it without asking')
                                if r['return']>0: return r
                                x = r['answer']
                                print ('')

                            if x.strip().lower() in ['', 'y', 'yes']:
                                delete = True

                    if delete:
                        ii = {'category': uses_categories['cache'],
                              'command': 'delete',

                              # default cache rm is only in local while we need to allow any repo here
                              'arg1': '*:' + x_cache_artifact_uid,
                              'force': True
                        }

                        if con: 
                            ii['con'] = True

                        r = self.cm.access(ii)
                        if self.cm.catch_error(r, fail16=True): 
                            r['return'] = 1
                            return r

                    if problem:
                        return self.cm.error('selected outdated cache entry was deleted - please restart the task')

                    if con and verbose:
                        print ('')
                        print (f'{space}REUSE: load task result from cache entry "{cache_path}"')

                    if not path:
                        path = cache_path

                    task_result_file = os.path.join(path, self.CACHE_FILE_WITH_RESULTS)
                    r = self.cm.utils.files.read_file(task_result_file)
                    if self.cm.catch_error(r): return r

                    # If not found but cache exists, often the path is outside cache and was deleted - need to recreate!
                    # similar to turning --update and or --clean option
                    if r['return'] == 0:
                        result = self._relocate_cached_result(r['data'], path)

                        # Dynamic update to result (even if cached)
                        if task_api_code is not None and hasattr(task_api_code, 'finish_dynamic_result') and callable(getattr(task_api_code, 'finish_dynamic_result')):
                            ctx['control'] = saved_ctx_control.copy()
                            r = task_api_code.finish_dynamic_result(ctx, result, _params)
                            if self.cm.catch_error(r): return r
                            if 'result' in r: result = r['result']

                        if storage_key:
                            if store_global:
                                ctx_tasks['global'][storage_key] = result
                                ctx_tasks.setdefault('global_requests', {})[storage_key] = plain(_params)
                            else:
                                ctx_tasks['local'][storage_key] = result

                        r = self._finish_run(
                                ctx, con, verbose, work_dir, cur_dir, space, save, result, save_here,
                                call_repro, aggregate = True,
                                saved_uparams = saved_uparams, 
                                saved_cparams = saved_cparams,
                                saved_local = saved_local,
                                saved_ctx_control = saved_ctx_control,
                                preserve_global = preserve_global,
                        )
                        if self.cm.catch_error(r): return r

                        # !!! Exit from this function
                        return result



                ###########\####################################################################################
                cache_cmeta_ref_parts = cache_artifact['cmeta_ref_parts']
                cache_alias = cache_cmeta_ref_parts['artifact_alias']
                cache_uid = cache_cmeta_ref_parts['artifact_uid']
                cache_name = f'{cache_alias},{cache_uid}'.lower()
                if cache_repo:
                    cache_name = cache_repo + ':' + cache_name
                update_cache = True


            ###########################################################################################
            if len(cache_artifacts) == 0:
               # The lookup resumed or created the entry of this run and locked it for this process
               update_cache = True

               if attempt is None:
                   return self.cm.error('Inconsistency in task cache handling: no cache entry was chosen for this run')

               cache_path = attempt['path']
               cache_meta = attempt['meta']
               cache_cmeta_ref_parts = attempt['ref_parts']
               cache_alias = cache_cmeta_ref_parts['artifact_alias']
               cache_uid = cache_cmeta_ref_parts['artifact_uid']
               cache_name = f'{cache_alias},{cache_uid}'.lower()
               if cache_repo:
                   cache_name = cache_repo + ':' + cache_name

            if cache_name is None:
                return self.cm.error('Inconsistency in task cache handling since cache_name is None')
            if cache_path is None:
                return self.cm.error('Inconsistency in task cache handling since cache_path is None')

            if attempt is None and update_cache:
                # A usable entry rebuilt with --update or --clean (the user's explicit overwrite): this process's
                # attempt in it, like a resumed one - the entry lock and the running file
                r = self._cache_begin_attempt(ctx, {'path': cache_path, 'cmeta': cache_meta, 'cmeta_ref_parts': cache_cmeta_ref_parts},
                                              'ok', request_params, artifact_alias)
                if r['return']>0:
                    if r.get('busy'):
                        return self.cm.error(f'the cache entry "{cache_name}" is being rebuilt by another process - try again when it is done')
                    return r
                attempt = r['attempt']

            if con and verbose:
                print ('')
                print (f'{space}CACHE: use "{cache_path}"')

            # Check if result already exists in the path and without error - it means rebuilding existing cache entry ...
            if path and os.path.isdir(path):
                task_result_file = os.path.join(path, self.CACHE_FILE_WITH_RESULTS)
                if os.path.isfile(task_result_file) and not update and not clean:
                    r = self.cm.utils.files.read_file(task_result_file)
                    if self.cm.catch_error(r): return r

                    result = self._relocate_cached_result(r['data'], path)
                    
                    if result['return'] == 0:
                        if con and verbose:
                            print ('')
                            print (f'{space}REUSE: result file {task_result_file}')

                        skip = True


        ###########################################################################################
        # PREPARE WORKING DIRECTORY
        if path:
            work_dir = path
        elif cache_path:
            work_dir = cache_path
            
        if not os.path.isdir(work_dir):
            if os.path.isfile(work_dir):
                return self.cm.error(f'working dir "{work_dir}" is a file while it should be a directory')
            os.makedirs(work_dir, exist_ok=True)

        if con and verbose and work_dir != cur_dir:
            print ('')
            print (f'{space}RUN: cd {work_dir}')

        os.chdir(work_dir)

        if task_result_file and os.path.isfile(task_result_file) and (clean or update):
            if con and verbose:
                print ('')
                print (f'{space}RUN: rm {task_result_file}')

            os.remove(task_result_file)



        ###########################################################################################
        # CHECK DEPENDENCIES AFTER CACHE INIT AND BEFORE POSSIBLE PYTHON RUN

        uses2 = cdesc.get('uses2', []).copy()
        if uses2:
            r = self.use_(
                  ctx, 
                  desc = uses2, 

# Careful: reusing local - no complex sub-tasks ...
# Usually just for cmd ...
                  local = ctx_tasks['local'],
#                  local = None,
                  task_artifact_alias = artifact_alias, 
                  task_artifact_uid = artifact_uid,
                  task_artifact_path = task_path,
                  task_api_code = task_api_code,
                  uparams = uparams,
                  self_desc = cdesc,
            )
            if self.cm.catch_error(r): return r


        ###########################################################################################
        # RUN TASK CODE IF EXISTS

        time_start2 = time.perf_counter()

        # A step of this call was prepared (--cmd_prepare) in a sub-task: nothing more runs, this task's code neither
        decoupled_stop = self._decoupled_stopped(ctx_tasks)

        if not skip and not decoupled_stop and task_api_code is not None \
            and hasattr(task_api_code, 'run') and callable(getattr(task_api_code, 'run')):
            if con and verbose:
                print ('')
                print (f'{space}RUN TASK CODE: {task_api_path}')

            save_ctx_tasks_control = ctx['tasks'].get('run_control', {})

            ctx_tasks_control = ctx['tasks']['run_control'] = {}

            if update:
                ctx_tasks_control['update'] = True
            if clean:
                ctx_tasks_control['clean'] = True
            if new:
                ctx_tasks_control['new'] = True

            ctx_tasks_control['cache'] = cache
            ctx_tasks_control['cur_dir'] = cur_dir
            ctx_tasks_control['work_dir'] = work_dir
            ctx_tasks_control['task_path'] = task_path
            ctx_tasks_control['task_api_path'] = task_api_path
            ctx_tasks_control['task_desc'] = cdesc
            # the storage key of this task (the task cmd acts on --cmd_prepare / --cmd_resume / --cmd_shell by it)
            ctx_tasks_control['storage_key'] = storage_key

            if cache_params:
                ctx_tasks_control['cache_params'] = cache_params

            if attempt is not None and attempt.get('state') != 'new':
                # A task that resumes an entry (crashed, failed, broken, or ok with --update / --clean) can check
                # what the entry holds (its content is the task's business); a new entry has nothing to check
                ctx_tasks_control['cache_resumed'] = {'state': attempt['state'], 'params': copy.deepcopy(attempt.get('meta', {}).get('params', {}))}

            #~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
            # Run custom code!
            result = task_api_code.run(ctx, **uparams)
            #~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

            # Restore control
            ctx['tasks']['run_control'] = save_ctx_tasks_control

            # A step this task's code started was prepared (--cmd_prepare): what the code did after it (an output it
            # could not read ...) is a consequence of the stop, not a failure of the task
            decoupled_stop = self._decoupled_stopped(ctx_tasks)

            # Check if success or fail
            if result['return']>0 and not decoupled_stop:
                if cache:
                    # The failed attempt ends: the result (the error) written, the entry tagged `failed`
                    # (resumable by the same request, never served as a result), the lock released
                    r = self._cache_finish_attempt(attempt, ctx, uses_categories, cache_name, cache_params, result,
                                                   failed = True, con = con, verbose = verbose, space = space)
                    if self.cm.catch_error(r): return r

                if save or save_here:
                    r = self._finish_run(
                            ctx, con, verbose, work_dir, cur_dir, space, save, result, save_here,
                            call_repro, aggregate = True,
                            saved_uparams = saved_uparams,
                            saved_cparams = saved_cparams,
                            saved_local = saved_local,
                            saved_ctx_control = saved_ctx_control,
                            preserve_global = preserve_global,
                    )
                    if self.cm.catch_error(r): return r

                # Back to the directory of the caller (the success path does it in _finish_run): a process
                # left inside the entry would keep its folder from being removed on Windows
                if work_dir != cur_dir:
                    try:
                        os.chdir(cur_dir)
                    except OSError:
                        pass

                # the error keeps what the task returned beside it (2026-11-11: the results of a sequence of syncs
                # that stopped at a conflict - the caller shows which step, which file, the counts)
                err = self.cm.error(result['error'], result['return'])
                for key, value in result.items():
                    err.setdefault(key, value)
                return err

        ###########################################################################################
        # THE DECOUPLED RUN STOPPED HERE (--cmd_prepare): an attempt in a cache entry ends as failed - never served
        # as a result, resumed in the same folder by the same request with --cmd_resume -, nothing is stored or
        # aggregated, and the caller is told so; the outermost task says what to run

        if decoupled_stop:
            prepared = (ctx_tasks.get('decoupled') or {}).get('stopped') or {}

            if cache and attempt is not None:
                r = self._cache_finish_attempt(attempt, ctx, uses_categories, cache_name, cache_params,
                                               {'return': 1, 'error': f'the step "{prepared.get("step")}" was prepared '
                                                                      f'(--cmd_prepare) and not run yet'},
                                               failed = True, con = con, verbose = verbose, space = space)
                if self.cm.catch_error(r): return r

            r = self._finish_run(
                    ctx, con, verbose, work_dir, cur_dir, space, save, {'return': 0}, save_here, call_repro,
                    aggregate = False,
                    saved_uparams = saved_uparams,
                    saved_cparams = saved_cparams,
                    saved_local = saved_local,
                    saved_ctx_control = saved_ctx_control,
                    preserve_global = preserve_global,
            )
            if self.cm.catch_error(r): return r

            if nested_call == 0:
                ctx_tasks['pins_not_judged'] = True
                self._decoupled_say(prepared, con)

            return {'return': 0, 'decoupled': copy.deepcopy(prepared)}

        # Check if extra params were produced by the task that should be added to cache entry
        _update_params = result.pop('_update_params', {})
        if len(_update_params)>0 and cache:
            update_cache = True

        if len(_update_params)>0:
            cache_params = self.cm.utils.common.deep_merge(cache_params, _update_params, append_lists=False)

        if len(cache_params)>0:
            result['_params'] = cache_params

        _impact = result.setdefault('_impact', {})
        _impact['self_time'] = time.perf_counter() - time_start2
        _impact['self_time_with_cmeta'] = time.perf_counter() - time_start

        ###########################################################################################
        # UPDATE CACHE: this process's attempt ends with its result and ctx written first, then the entry
        # (its params replaced by this request's plus what the task added, the request recorded, the
        # tmp/failed tags removed), then the running file and the entry lock go

        if cache:
            if attempt is not None:
                r = self._cache_finish_attempt(attempt, ctx, uses_categories, cache_name, cache_params, result,
                                               failed = False, con = con, verbose = verbose, space = space)
                if self.cm.catch_error(r): return r

            else:
                # No attempt of this process (the task was skipped: a usable result in --path): the files as before
                result['_cmeta_entry_path'] = os.getcwd()
                r = self.cm.utils.files.safe_write_file(self.CACHE_FILE_WITH_RESULTS, self._for_file(result, ctx, keep_os_env = True))
                if self.cm.catch_error(r): return r
                r = self.cm.utils.files.safe_write_file(self.CACHE_FILE_WITH_CTX, self._for_file(ctx, ctx), safe_dump = True)
                if self.cm.catch_error(r): return r

        # Dynamic update to result (even if cached)
        if task_api_code is not None and hasattr(task_api_code, 'finish_dynamic_result') and callable(getattr(task_api_code, 'finish_dynamic_result')):
            r = task_api_code.finish_dynamic_result(ctx, result, _params)
            if self.cm.catch_error(r): return r
            if 'result' in r: result = r['result']

        # Finish run
        if storage_key and store_global:
            if store_global:
                ctx_tasks['global'][storage_key] = result
                ctx_tasks.setdefault('global_requests', {})[storage_key] = plain(_params)
            else:
                ctx_tasks['local'][storage_key] = result

        r = self._finish_run(
                ctx, con, verbose, work_dir, cur_dir, space, save, result, save_here,
                call_repro, aggregate = True,
                saved_uparams = saved_uparams, 
                saved_cparams = saved_cparams,
                saved_local = saved_local,
                saved_ctx_control = saved_ctx_control,
                preserve_global = preserve_global,
        )
        if self.cm.catch_error(r): return r

        # Need to duplicate if forced save to local otherwise local will be restored here
        if storage_key and not store_global:
            ctx_tasks['local'][storage_key] = result

            if result.get('add_to_local'):
                self.cm.utils.common.deep_merge(ctx_tasks['local'], result['add_to_local'], append_lists=False)

        # The step a decoupled run named never ran: said (prepare, resume: an error - the run went on whole)
        if nested_call == 0:
            r = self._decoupled_not_met(ctx_tasks, con)
            if self.cm.catch_error(r): return r

        # !!! Exit from this function
        return result


    ###########################################################################################
    # The cache entry of a run (docs/cmeta-aops/task-engine.md, "The cache entry of a run"): the lookup
    # under the creation lock of the cache repository, the states of the entries (the engine's cache
    # category classifies them: ok, running, crashed, failed, broken), the resume rule (an attempt is
    # resumed only by the request it was made for), the entry lock and the running file of an attempt,
    # and the end of an attempt - the result first, then the tags, so that an entry is never "finished"
    # without its result.

    @staticmethod
    def _ask(question, how):
        """A question of the task engine (ask of the task API): nobody to answer = an error that names `how`, no traceback."""
        from task_c36be4b9314a45e0.api.ctask import ask
        return ask(question, how)

    CACHE_WAIT_TIMEOUT_ENV = 'CMETA_CACHE_WAIT_TIMEOUT'   # how long a request waits for the attempt of another process
    CACHE_WAIT_TIMEOUT = 86400
    CACHE_FILE_RUNNING = 'cmeta-task-running.json'        # RUNNING_FILE of the engine's cache category: who runs the attempt

    # The order in which the usable entries of a request are offered, when the task names no `sort_keys`
    CACHE_SORT_KEYS = ['@cmeta.params.version-', 'cmeta.params.priority', 'cmeta.params.path']

    # What decides among the entries that are equal on those keys: the one made last comes first
    CACHE_SORT_KEY_NEWEST = 'cmeta.creation_timestamp-'

    def _reindex_live_repositories(self, host_category, host, apath, con):
        """
        The repositories a WSL host of this machine plugs from /mnt/<drive>/... ("cx repo find" there): each one whose
        first-level folders changed here since that host indexed it is reindexed there (cx repo reindex <alias>); the
        signatures are kept next to the host's artifact, as for an instance (ctask.changed_mounts).
        """
        import re
        from task_c36be4b9314a45e0.api.ctask import changed_mounts, write_signatures

        rr = self.cm.access({'category': host_category, 'command': 'run', 'arg1': host, 'arg2': 'cx repo find',
                             'capture': True, 'con': False, 'quiet': True})
        out = (((rr.get('outputs') or {}).get(host) or {}).get('stdout') or '') if rr.get('return', 1) == 0 else ''
        mounts = []
        for line in out.splitlines():
            m = re.match(r'^/mnt/([a-zA-Z])/(.+?)/?$', line.strip())
            if m:
                local = m.group(1).upper() + ':\\' + m.group(2).replace('/', '\\')
                if os.path.isdir(local):
                    mounts.append({'repo': os.path.basename(local), 'path': local})
        for m in changed_mounts(apath, mounts):
            if con:
                print ('')
                print (f'cMeta info: {m["repo"]} changed here since {host} indexed it: cx repo reindex {m["repo"]} there')
            self.cm.access({'category': host_category, 'command': 'run', 'arg1': host,
                            'arg2': f'cx repo reindex {m["repo"]} -q', 'capture': True, 'con': False, 'quiet': True})
        if mounts:
            write_signatures(apath, mounts)

    def _cache_selection_keys(self, cdesc):
        """
        The sort keys of the selection among the usable entries of a request, as (equal_keys, sort_keys):

        - `equal_keys`: the task's own `sort_keys` (its _desc) or CACHE_SORT_KEYS, then `cmeta.sort` (the
          engine adds it after the caller's keys anyway: named here, it keeps that place);
        - `sort_keys`: the same, then the time of creation, newest first. Before, entries equal on
          `equal_keys` fell to the alias, which ends in a random UID: another entry on another machine.
          Entries without a time of creation come last, in the order of their aliases as before.
        """
        equal_keys = list(cdesc['sort_keys']) if 'sort_keys' in cdesc else list(self.CACHE_SORT_KEYS)

        if 'cmeta.sort' not in equal_keys:
            equal_keys.append('cmeta.sort')

        sort_keys = list(equal_keys)

        if self.CACHE_SORT_KEY_NEWEST not in sort_keys:
            sort_keys.append(self.CACHE_SORT_KEY_NEWEST)

        return equal_keys, sort_keys

    @staticmethod
    def _cache_key_names(equal_keys):
        """The sort keys in words, for a message: '@cmeta.params.version-' -> 'version' (`cmeta.sort` is left out)."""
        names = [k.lstrip('@').rstrip('-').split('.')[-1] for k in equal_keys if k != 'cmeta.sort']

        return ', '.join(names) if names else 'order'

    def _cache_equal_entries(self, artifacts, equal_keys, entry = None):
        """
        The entries that the selection cannot tell apart except by their time of creation: those equal to
        `entry` on `equal_keys`, or, without an entry, those of the first group of two or more.
        """
        build = self.cm.utils.common.build_sort_key

        if entry is not None:
            key = build(entry, equal_keys)
            return [a for a in artifacts if build(a, equal_keys) == key]

        # Equal as the sort sees them (the keys are compared, not their text)
        keys = [build(a, equal_keys) for a in artifacts]

        for key in keys:
            group = [a for a, k in zip(artifacts, keys) if k == key]
            if len(group) > 1:
                return group

        return []

    def _cache_newest_note(self, artifacts, entry, equal_keys):
        """
        One line for a quiet selection that the time of creation decided: how many entries were equal, and
        which one - the newest - was taken. Empty when `entry` had no equal.
        """
        equal = self._cache_equal_entries(artifacts, equal_keys, entry)

        if len(equal) < 2:
            return ''

        parts = entry['cmeta_ref_parts']
        alias = parts.get('artifact_alias') or parts['artifact_uid']
        names = self._cache_key_names(equal_keys)

        # The time as it is recorded, without the fraction of a second
        made = str(entry.get('cmeta', {}).get('creation_timestamp') or '')
        if '.' in made:
            head, _, tail = made.partition('.')
            made = head + tail.lstrip('0123456789')

        # An entry without a time of creation is first only among others without one: its name decided
        if not made:
            return (f'NOTE: {len(equal)} cache entries have the same {names} and no time of creation on record: '
                    f'the first by name is used - {alias}')

        return f'NOTE: {len(equal)} cache entries have the same {names}: the newest is used - {alias}, made {made}'

    def _cache_repo_folder(self, cache_repo):
        """The folder of the cache category in the repository where the entries of this run live."""
        ref = {'category_alias': 'repo', 'category_uid': self.cm.cfg['category_repo_uid']}
        if cache_repo:
            r = self.cm.utils.names.parse_cmeta_obj(cache_repo, key = 'artifact', fail_on_error = False)
            if r['return']>0: return r
            parts = r['obj_parts']
            if parts.get('artifact_uid'): ref['artifact_uid'] = parts['artifact_uid']
            if parts.get('artifact_alias'): ref['artifact_alias'] = parts['artifact_alias']
        else:
            ref['artifact_alias'] = 'local'

        r = self.cm.repos.find(ref)
        if r['return']>0: return r

        artifacts = r.get('artifacts', [])
        if len(artifacts) != 1:
            return self.cm.error(f'cannot find the repository "{cache_repo or "local"}" of the cache entries ({len(artifacts)} found)')

        return {'return':0, 'folder': os.path.join(artifacts[0]['full_path'], 'cache')}

    @staticmethod
    def _cache_normalized(x):
        """Parameters as comparable text: every leaf a string (the CLI gives strings, the API may give numbers)."""
        if isinstance(x, dict):
            return {str(k): Category._cache_normalized(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [Category._cache_normalized(v) for v in x]
        return str(x)

    def _cache_same_request(self, entry, request_params, request_path, cache_name):
        """
        True when `entry` (resumable) is the attempt of THIS request: the same path, and the parameters the
        request was made with (`request_params`, recorded in the entry at its creation) equal to this
        request's. An entry made before that record existed is matched as before: by the subset rule on
        its parameters. A forced cache name is the identity by itself.
        """
        if cache_name:
            return True

        cmeta = entry.get('cmeta', {})

        if (cmeta.get('path') or None) != (request_path or None):
            return False

        recorded = cmeta.get('request_params')
        if recorded is not None:
            return self._cache_normalized(recorded) == self._cache_normalized(request_params)

        return self.cm.utils.common.matches_query(cmeta.get('params', {}), request_params,
                                                  match_version_func = self.cm.repos.match_version_func,
                                                  match_empty_version = True)

    def _cache_begin_attempt(self, ctx, entry, state, request_params, artifact_alias):
        """
        Take the lock of the entry's folder for an attempt of this process (zero wait: a busy lock means
        another process works there and the caller waits for it instead), write the running file (who,
        since when, for which request), and register the attempt so that it is released however the run
        ends. Returns {'return': 0, 'attempt': ...}, or 'busy': True when the lock is held.
        """
        files = self.cm.utils.files

        path = entry['path']
        pid = os.getpid()
        host = platform.node() or 'unknown-host'
        started = datetime.now(timezone.utc).isoformat()
        note = f'task run {artifact_alias} by pid {pid} on {host} since {started}'

        lock = files.PathLock(files._get_lockfile_path(os.path.normpath(path)), logger = self.logger)
        try:
            lock.acquire(timeout = 0, note = note)
        except TimeoutError:
            return {'return':1, 'busy': True, 'error': f'the cache entry {path} is taken by another process'}
        except Exception as e:
            return self.cm.error(f'cannot lock the cache entry {path}: {e}')

        attempt = {
            'path': path,
            'meta': entry.get('cmeta', {}),
            'ref_parts': entry.get('cmeta_ref_parts', {}),
            'lock': lock,
            'state': state,
            'request_params': copy.deepcopy(request_params),
            'running_file': os.path.join(path, self.CACHE_FILE_RUNNING),
            'done': False,
        }

        if not os.path.isdir(path):
            os.makedirs(path, exist_ok = True)

        r = files.safe_write_file(attempt['running_file'], {'pid': pid, 'host': host, 'started': started,
                                                            'task': artifact_alias, 'params': request_params,
                                                            'resumes': state})
        if r['return']>0:
            lock.release()
            return r

        _CACHE_ATTEMPTS.setdefault(id(ctx), []).append(attempt)

        return {'return':0, 'attempt': attempt}

    def _cache_release_attempt(self, attempt):
        """The running file goes and the entry lock is dropped (idempotent; the entry's tags are not touched)."""
        if attempt is None or attempt.get('done'):
            return

        attempt['done'] = True

        # Windows refuses to remove a file that another handle has open, and the running file is read by
        # everyone who classifies this entry - the lookup of another request, `cx cache show`. A short
        # attempt ends while such a reader is there: tried again until the reader is gone (it reads a few
        # lines), or the file stayed in a finished entry (seen 2026-10-12: 2 runs in 6).
        deadline = time.monotonic() + 5

        while True:
            try:
                os.remove(attempt['running_file'])
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.005)
            except OSError:
                break

        try:
            attempt['lock'].release()
        except Exception:
            pass

    def _cache_wait_for(self, entry, info, artifact_alias, con, space):
        """Wait for the attempt of another process in `entry` (up to CMETA_CACHE_WAIT_TIMEOUT seconds, 86400)."""
        files = self.cm.utils.files

        path = entry['path']
        alias = entry.get('cmeta_ref_parts', {}).get('artifact_alias', os.path.basename(path))
        holder = (info or {}).get('holder') or (info or {}).get('why') or 'another process'

        if con:
            print ('')
            print (f'{space}CACHE: the entry "{alias}" is being built by another process ({holder}) - waiting for it ...')

        timeout = files.lock_timeout(self.CACHE_WAIT_TIMEOUT, self.CACHE_WAIT_TIMEOUT_ENV, logger = self.logger)
        lock = files.PathLock(files._get_lockfile_path(os.path.normpath(path)), logger = self.logger)
        try:
            files.acquire_with_notice(lock, timeout, f'the cache entry "{alias}"', 'this request',
                                      self.CACHE_WAIT_TIMEOUT_ENV, logger = self.logger)
        except TimeoutError as e:
            return self.cm.error(str(e))
        except Exception as e:
            return self.cm.error(f'cannot wait for the cache entry "{alias}": {e}')

        lock.release()

        return {'return':0}

    def _route_of(self, block, artifact_alias):
        """
        The route an artifact's "on:" block gives a run started without --on, on this OS:

            on:
              requires_os: [linux]        # the pipeline needs one of these (windows, linux, darwin)
              default: docker:vllm-cuda   # the route when the command line names none: here | <ref of --on>
              windows: wsl                # a route per OS of the machine, when it differs
              darwin: docker

        The OS's own route, else the default; nothing when this OS satisfies requires_os and no route is forced for
        it; an error naming the options when this OS is not allowed and no route is given. Returns {'route': ''}
        for "here".
        """
        if not isinstance(block, dict) or not block:
            return {'return': 0, 'route': ''}
        system = platform.system().lower()
        if system not in ('windows', 'linux', 'darwin'):
            system = 'linux'
        route = str(block.get(system) or block.get('default') or '').strip()
        requires = block.get('requires_os')
        if requires:
            allowed = [str(x).strip().lower() for x in (requires if isinstance(requires, list) else str(requires).split(','))]
            if system not in allowed and not route:
                return self.cm.error(f'"{artifact_alias}" needs {" or ".join(allowed)} (on: requires_os), not {system}: '
                                     f'--on=docker, --on=wsl, --on=<host>, or a route for {system} in its "on:" block')
        return {'return': 0, 'route': '' if route == 'here' else route}

    def _run_on(self, ctx, params, ref, con, quiet, verbose):
        """
        The "run on any host" delegation (the design of 2026-10-15, phase 3, first slice). The words of the command
        line as typed - minus --on and its --on_<name> options - run on the host that --on names, through
        "cx host run", with CMETA_ON=here in front so that the inner run never delegates again:

            --on=<alias>                       a host artifact (a fleet host, an instance made before)
            --on=docker[:<template>]           an instance of the template (ubuntu by default) on this machine's docker,
            --on=podman[:<template>]           made or found by get-host--docker (--on_instance, --on_repos, --on_data,
                                               --on_arch, --on_new_host, --on_template.<key>=<value> go to it;
                                               --on_refresh_cmeta builds the image's uv and cMeta again first); the
                                               compute word of the run picks the template's overlay when it has one
            --on=wsl[:<template>]              the same as a WSL distribution of this Windows machine (get-host--wsl)
            --on=here                          nothing: here, as without the word (the inner run's own value)
            --on_pull                          the run works in ~/work/<run id> there and that folder comes back here
                                               (on-runs/<run id> of the current directory)
            --on_rm                            a throwaway instance: made for this run, destroyed after it

        The data repositories of this machine (config::task cache_repos) are mounted into an instance and indexed
        here again after the run: a model fetched inside lands in the same place as one fetched here.

        The words are quoted for the host's shell: a POSIX one, or PowerShell for a Windows host whose artifact
        declares "access: shell: powershell" (a cmd shell is refused); -q and -v travel as typed, and a terminal
        here is a terminal there (ssh -t, docker exec -it): the inner run asks its questions as a local run would. The result is the inner exit code, and run_on (the host, the words, the engine, whether the
        instance was made now, the terminal), also kept in ctx['on'] for provenance.
        """
        import shlex
        import sys

        words = list(((ctx.get('origin') or {}).get('cli') or {}).get('cmd') or [])
        if not words:
            return self.cm.error('--on delegates a command line: it needs one (cx task run / program run / tool setup ... --on=<host>)')
        inner_words = [w for w in words if not (isinstance(w, str) and (w == '--on' or w.startswith('--on=') or w.startswith('--on_') or w.startswith('--on-') or w.startswith('-on=')))]
        options = {k[3:]: v for k, v in params.items() if isinstance(k, str) and k.startswith('on_')}

        screen = options.get('screen')
        screen = False if screen is None or screen is False or str(screen).strip().lower() in ('false', 'no', 'off', '0') else screen
        if screen == '':
            screen = True
        if screen:
            if screen is True or str(screen).strip().lower() in ('', 'true', 'yes', 'on', '1'):
                # the alias of the artifact named (repo:alias,UID -> alias; an alias may hold commas, only a UID after
                # the last one is cut), else its UID
                name = (parse_cmeta_name(str(inner_words[2]).split(':')[-1]).get('name') or {}) if len(inner_words) > 2 else {}
                screen = name.get('alias') or name.get('uid') or 'cx-task'
            if any(options.get(k) for k in ('detach', 'pull', 'rm', 'isolated')):
                return self.cm.error('--on_screen cannot be combined with --on_detach, --on_pull, --on_rm or --on_isolated')
            try:
                has_terminal = bool(con) and sys.stdin.isatty() and sys.stdout.isatty()
            except (AttributeError, ValueError):
                has_terminal = False
            if not has_terminal:
                return self.cm.error('--on_screen needs a terminal here; use --on_detach for an unattended task')

        host_category = 'host,e4e49c251c814f6d'
        engine, host, made = '', None, None
        shell = 'posix'                    # the words are quoted for the host's shell: POSIX, or PowerShell for a Windows host

        if ref in ('docker', 'podman') or ref.startswith('docker:') or ref.startswith('podman:'):
            engine, _, template = ref.partition(':')

            # A target that needs its device given to the instance says so itself (instance_overlay in its _desc.yaml):
            # the instance is made with the template's compute overlay of that name; any other target: a CPU instance
            from task_c36be4b9314a45e0.api.ctask import targets, instance_compute
            compute = instance_compute(targets(self.cm), params.get('compute'), engine)
            r = self.cm.access({'category': 'task,' + self.cmeta['artifact'], 'command': 'run', 'arg1': 'get-host--docker,08e0250b15e2486a',
                                'name': template or 'ubuntu', 'engine': engine, 'template': options.get('template') or {},
                                'distro': str(options.get('distro') or ''),
                                'compute': compute, 'arch': str(options.get('arch') or ''), 'instance': str(options.get('instance') or ''),
                                'repos': str(options.get('repos') or ''), 'data': str(options.get('data') or ''),
                                'ports': str(options.get('ports') or ''),
                                'artifacts': options.get('artifacts') or {},
                                'new_host': bool(options.get('new_host', False)) or bool(options.get('rm', False)),
                                'refresh_cmeta': str(options.get('refresh_cmeta', '')).strip().lower() in ('1', 'true', 'yes', 'on'),
                                'con': con, 'quiet': quiet, 'verbose': verbose})
            if r['return'] > 0:
                return r
            host, made = r['host'], r
        elif ref == 'wsl' or ref.startswith('wsl:'):
            if os.name != 'nt':
                return self.cm.error('--on=wsl needs Windows (WSL): --on=docker, --on=podman or a host artifact (cx host ls)')
            engine, _, template = ref.partition(':')

            # as for a container: the target says whether a WSL instance needs the template's overlay of its name
            from task_c36be4b9314a45e0.api.ctask import targets, instance_compute
            compute = instance_compute(targets(self.cm), params.get('compute'), 'wsl')
            r = self.cm.access({'category': 'task,' + self.cmeta['artifact'], 'command': 'run', 'arg1': 'get-host--wsl,a3396a4efa35460b',
                                'name': template or 'ubuntu', 'template': options.get('template') or {},
                                'distro': str(options.get('distro') or ''), 'compute': compute,
                                'location': str(options.get('location') or ''),
                                'instance': str(options.get('instance') or ''), 'repos': str(options.get('repos') or ''),
                                'data': str(options.get('data') or ''),
                                'new_host': bool(options.get('new_host', False)) or bool(options.get('rm', False)),
                                'con': con, 'quiet': quiet, 'verbose': verbose})
            if r['return'] > 0:
                return r
            host, made = r['host'], r
        else:
            r = self.cm.access({'category': host_category, 'command': 'find', 'arg1': ref, 'con': False})
            if r['return'] > 0 or not r.get('artifacts'):
                return self.cm.error(f'no host "{ref}" (cx host ls); a container template needs its engine: --on=docker:{ref}')
            a = r['artifacts'][0]
            host = a['cmeta_ref_parts'].get('artifact_alias') or ref
            d = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(a['path'], '_desc'))
            desc = (d.get('data') or {}) if d['return'] == 0 else {}
            declared = str((desc.get('access') or {}).get('shell') or '').strip().lower()

            # A WSL distribution of this machine sees this machine's repositories live through /mnt/<drive>, but its
            # index knows only what it saw: one where an artifact was added here since is reindexed there first
            if str(desc.get('type') or '').lower() == 'wsl' and os.name == 'nt':
                self._reindex_live_repositories(host_category, host, a['path'], con)

            if declared in ('powershell', 'pwsh'):
                shell = 'powershell'
            elif declared == 'cmd' or (not declared and str(desc.get('os', '')).lower() in ('windows', 'win')):
                return self.cm.error(f'{host} runs Windows with the shell "{declared or "cmd"}": --on needs "access: shell: powershell" in its host artifact')

        # A terminal here (someone at the keyboard) is a terminal there - ssh -t, docker exec -it - so that the inner
        # run asks its questions (install a tool?) as a local run would; a run without one (a script, a test round)
        # stays without one, and -q answers there as it does here
        try:
            terminal = bool(con) and sys.stdin.isatty() and sys.stdout.isatty()
        except (AttributeError, ValueError):
            terminal = False

        # The inner run's provenance records where it ran and from where (write_repro reads these)
        image = (made or {}).get('image', '')
        env_pairs = [('CMETA_ON', 'here'), ('CMETA_ON_HOST', str(host)), ('CMETA_ON_FROM', platform.node())]
        if engine:
            env_pairs.append(('CMETA_ON_ENGINE', engine))
        if image:
            env_pairs.append(('CMETA_ON_IMAGE', str(image)))
        # --on_pull: the run works in a folder of its own inside (~/work/<run id>: the repro records of the inner run,
        # what --save_here writes, anything the words leave there) and that folder comes back here afterwards
        pull = bool(options.get('pull', False))
        run_id = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + '-'.join(w for w in inner_words[:3] if w and not w.startswith('-'))[:40]
        work = f'work/{run_id}' if pull else ''

        # --on_detach: the run keeps running there after this command returns (a server: llama-server, vllm serve, an
        # app) - in a session of its own, its output in ~/cmeta-detached/<run id>.log and its process group in a .pid
        # file next to it; POSIX hosts and instances (a Windows host: not yet)
        detach = bool(options.get('detach', False))
        if screen and shell == 'powershell':
            return self.cm.error('--on_screen needs a POSIX host with GNU Screen (Linux/macOS, WSL or a container)')

        # A detached run returns at once and writes to its log: no terminal for it. From a Windows machine the words
        # then reach the host on stdin, from a temporary script (cx host run), where cmd.exe cannot strip the double
        # quotes of the wrapper and of a quoted word (seen 2026-10-22: "syntax error near unexpected token `('")
        if detach:
            terminal = False

        # --on_isolated[=<repo>,<repo>]: an ssh host runs the words on THIS machine's repositories (cmeta-aops by default)
        # in a throwaway home of its own (~/cmeta-tests/on-<run id>), not on its own clones and home - the exact code
        # of here, nothing of the host's home touched; removed after the run unless --on_keep
        isolated = options.get('isolated')
        isolated_repos = []
        if isolated not in (None, False, '', 'false', 'False', 'no'):
            if engine:
                return self.cm.error('--on_isolated is for ssh hosts: an instance mounts this machine\'s repositories already')
            if shell == 'powershell':
                return self.cm.error(f'--on_isolated runs on POSIX hosts; {host} is a Windows host (not yet)')
            names = [x.strip() for x in str(isolated).split(',') if x.strip() and x.strip().lower() not in ('true', 'yes', '1')]
            for alias in names or ['ctuninglabs@cmeta-aops']:
                ra = self.cm.access({'category': 'repo,f4f792ab40c7498f', 'command': 'find', 'arg1': alias, 'con': False})
                if ra.get('return', 1) > 0 or not ra.get('artifacts'):
                    return self.cm.error(f'--on_isolated: repository "{alias}" is not plugged here')
                a = ra['artifacts'][0]
                if (a.get('cmeta') or {}).get('secrets'):
                    return self.cm.error(f'--on_isolated: repository "{alias}" holds secrets and never leaves this machine')
                isolated_repos.append((a['cmeta_ref_parts'].get('artifact_alias') or alias, a.get('full_path') or a['path']))
        if detach and shell == 'powershell':
            return self.cm.error(f'--on_detach runs on POSIX hosts and instances; {host} is a Windows host (not yet)')
        if detach and (pull or bool(options.get('rm', False))):
            return self.cm.error('--on_detach keeps the run going there: --on_pull and --on_rm would wait for it or remove it')

        if isolated_repos:
            # the repositories go to ~/cmeta-tests/on-<run id>/repos/<alias> (rclone copy through cx host push, the
            # usual blacklist: no .git, no caches); the home there is set up by the first cx and plugs them
            iso = f'cmeta-tests/on-{run_id}'
            for alias, local in isolated_repos:
                rp = self.cm.access({'category': host_category, 'command': 'push', 'arg1': host, 'arg2': local,
                                     'to': f'{iso}/repos/{alias}', 'con': False, 'quiet': True})
                if rp.get('return', 1) > 0:
                    return self.cm.error(f'--on_isolated: {alias} could not be pushed to {host} ({rp.get("error", "")})')
            env_pairs.append(('CMETA_HOME', f'$HOME/{iso}/home'))

        if shell == 'powershell':
            import re
            sq = lambda s: "'" + s.replace("'", "''") + "'"                   # a value: always quoted (a bare word after = is a command there)
            psq = lambda s: s if s and not re.search(r'[^A-Za-z0-9_./:=@,+\\-]', s) else sq(s)
            inner = '; '.join(f'$env:{k}={sq(v)}' for k, v in env_pairs) + '; cx ' + ' '.join(psq(str(w)) for w in inner_words)
            if work:
                inner = f'New-Item -ItemType Directory -Force {sq("~/" + work)} | Out-Null; Set-Location {sq("~/" + work)}; ' + inner
        else:
            # $HOME stays unquoted in a value that starts with it (the isolated home), every other value is quoted
            qv = lambda v: ('"' + v.replace('"', '\\"') + '"') if v.startswith('$HOME/') else shlex.quote(v)
            inner = ' '.join(f'{k}={qv(v)}' for k, v in env_pairs) + ' cx ' + ' '.join(shlex.quote(str(w)) for w in inner_words)
            if isolated_repos:
                plug = ' && '.join(f'CMETA_HOME="$HOME/{iso}/home" cx repo plug "$HOME/{iso}/repos/{alias}" -q >/dev/null'
                                   for alias, _ in isolated_repos)
                inner = f'{plug} && cd "$HOME/{iso}" && ' + inner
            if work:
                inner = f'mkdir -p ~/{work} && cd ~/{work} && ' + inner
            if detach:
                # a session of its own (setsid; nohup where there is none: macOS), so that it survives the ssh / docker
                # exec / wsl session that started it; $$ of the wrapper is the process group to stop. Its record keeps
                # the process's start time beside its number, and the stop is a script beside it (<run>.stop) that stops
                # the group only while that process is the one started: after a restart of the host (or of a container)
                # the number may belong to any other program, whose whole group a plain "kill -- -<number>" would end
                base = f'~/cmeta-detached/{run_id}'
                wrapper = shlex.quote(f'echo $$ > {base}.pid; ps -o lstart= -p $$ >> {base}.pid 2>/dev/null; ' + inner)
                stop = ['#!/bin/sh',
                        f'# Stops the detached run {run_id}: its process group, only while the process its record names is the',
                        '# one started (the start time beside the number) - after a restart the number may be another program\'s.',
                        f'f=~/cmeta-detached/{run_id}.pid',
                        'p=$(sed -n 1p "$f" 2>/dev/null); s=$(sed -n 2p "$f" 2>/dev/null); ok=',
                        'if [ -n "$p" ] && [ -n "$s" ]; then [ "$(ps -o lstart= -p "$p" 2>/dev/null)" = "$s" ] && ok=1',
                        'elif [ -n "$p" ]; then kill -0 "$p" 2>/dev/null && ok=1; fi',
                        f'if [ -n "$ok" ]; then kill -- -"$p" && echo "stopped: the run {run_id} (process group $p)"; '
                        f'else echo "not stopped: the run {run_id} does not run (it ended, or the machine restarted since)"; fi']
                inner = (f'mkdir -p ~/cmeta-detached && cd ~ && '
                         f'printf \'%s\\n\' {" ".join(shlex.quote(line) for line in stop)} > {base}.stop && '
                         f'if command -v setsid >/dev/null 2>&1; then setsid -f sh -c {wrapper} > {base}.log 2>&1 < /dev/null; '
                         f'else nohup sh -c {wrapper} > {base}.log 2>&1 < /dev/null & fi; '
                         f'sleep 2; echo "detached: {base}.log (stop: sh {base}.stop)"')
        run_on = {'host': host, 'ref': ref, 'engine': engine, 'words': inner, 'instance_made': bool(made and made.get('made')),
                  'image': image, 'terminal': terminal}
        if work:
            run_on['work'] = work
        if detach:
            base = f'~/cmeta-detached/{run_id}'
            run_on['detached'] = {'log': f'{base}.log', 'pid_file': f'{base}.pid',
                                  'tail': f'cx host run {host} "tail -n 50 {base}.log"',
                                  'stop': f'cx host run {host} "sh {base}.stop"'}
            if made and made.get('ports'):
                run_on['ports'] = made['ports']
        if screen:
            run_on['screen'] = str(screen)
        ctx['on'] = run_on

        if con:
            print ('')
            print (f'cMeta info: running on {host}: {inner}')
            print ('')

        request = {'category': host_category, 'command': 'run', 'arg1': host, 'arg2': inner, 'interactive': terminal,
                   'con': con, 'quiet': quiet, 'verbose': verbose}
        if screen:
            project_words = [str(w) for w in inner_words if str(w).startswith('--project=')]
            request.update(screen=screen, screen_title=' '.join(inner_words[:3] + project_words))
        rr = self.cm.access(request)

        # The data repositories the instance shares with this machine (models, datasets): what the run inside added
        # to them is indexed here now (the index lives in each home, the folder is the same)
        data_repos = list((made or {}).get('data_repos') or [])
        for alias in data_repos:
            self.cm.access({'category': 'repo,f4f792ab40c7498f', 'command': 'reindex', 'arg1': alias, 'con': False})
        run_on['data_repos'] = data_repos

        # --on_pull: the run's work folder comes back here, into on-runs/<run id> of the current directory
        if work:
            pulled = os.path.join(os.getcwd(), 'on-runs', run_id)
            rp = self.cm.access({'category': host_category, 'command': 'pull', 'arg1': host, 'arg2': work, 'to': pulled,
                                 'con': False, 'quiet': True})
            run_on['pulled'] = pulled if rp.get('return', 1) == 0 else ''
            if con:
                print ('')
                print (f'cMeta info: the run\'s folder ~/{work} of {host} ' + (f'is here: {pulled}' if run_on['pulled'] else f'could not be pulled ({rp.get("error", "")})'))

        # --on_isolated: the throwaway home and the copies go, unless --on_keep
        if isolated_repos:
            run_on['isolated'] = f'~/{iso}'
            if not bool(options.get('keep', False)):
                rr2 = self.cm.access({'category': host_category, 'command': 'run', 'arg1': host, 'arg2': f'rm -rf "$HOME/{iso}"',
                                      'capture': True, 'con': False, 'quiet': True})
                run_on['isolated_removed'] = rr2.get('return', 1) == 0

        # --on_rm: a throwaway instance (made for this run, --on_new_host implied), gone with its artifact now
        if engine and bool(options.get('rm', False)):
            rd = self.cm.access({'category': host_category, 'command': 'destroy', 'arg1': host, 'con': con, 'quiet': quiet})
            run_on['destroyed'] = rd.get('return', 1) == 0

        outputs = (rr.get('outputs') or {}).get(host) or {}
        rc = outputs.get('returncode')
        if rc is None:
            rc = rr.get('return', 1)
        run_on['returncode'] = rc

        if rc != 0:
            return {'return': rc if isinstance(rc, int) and 0 < rc < 256 else 1,
                    'error': f'the run on {host} ended with exit code {rc}' + (f' ({rr.get("error")})' if rr.get('return', 0) > 0 and not outputs else ''),
                    'run_on': run_on}

        if con:
            print ('')
            if screen:
                print (f'cMeta info: screen "{screen}" on {host} disconnected or finished; repeat this command to reconnect or start again')
            elif detach:
                d = run_on['detached']
                print (f'cMeta info: running on {host}, detached' + (f' (ports {", ".join(run_on["ports"])} on 127.0.0.1)' if run_on.get('ports') else '')
                       + f'; its output: {d["tail"]}; stop it: {d["stop"]}')
            else:
                print (f'cMeta info: ran on {host}' + (f' ({engine}, image {run_on["image"]})' if engine else '') + f'; shell: cx host ssh {host}')
        return {'return': 0, 'run_on': run_on}

    ############################################################
    def _for_file(self, data, ctx, keep_os_env = False):
        """
        A context or a result as a file keeps it (ctask.py, "What a file keeps of an environment"): a copy without the
        values of the environment that nothing reads back and without the variables that carry a secret, which the
        file names with the length of their values in its record _env_left_out. The run itself goes on with every
        value: `data` is not changed. `keep_os_env` for a file that is used again (a result): its os_env keeps the
        values that carry no secret.
        """
        from task_c36be4b9314a45e0.api.ctask import env_rule, for_file

        return for_file(data, env_rule(ctx, self.cm), keep_os_env)[0]

    ############################################################
    def _relocate_cached_result(self, result, here):
        """
        A cached result reused from another place than it was saved in: the entry moved, or it is shared
        through a data repository mounted elsewhere (D:\\data\\cache\\<entry> on the orchestrator,
        /home/cmeta/data/cache/<entry> inside a container, another home on another host). The save records
        the entry's path as _cmeta_entry_path; at reuse every string of the result that starts with that path
        (either separator) is rewritten to the entry's current path, the rest of it with this OS's separator,
        and a quoted twin (qpath next to path, qpath_root next to path_root) is quoted again for this OS.
        A result without the record, or reused where it was saved, is returned untouched - the entries made
        before this record exist behave as before.
        """

        saved = result.get('_cmeta_entry_path') if isinstance(result, dict) else None
        if not saved or not here:
            return result

        here = str(here).rstrip('/\\')
        saved = str(saved).rstrip('/\\')
        if os.path.normcase(saved.replace('\\', '/')) == os.path.normcase(here.replace('\\', '/')):
            return result

        # A path saved on Windows compares without case, whatever this OS is
        fold = (os.name == 'nt') or ('\\' in saved) or (len(saved) > 1 and saved[1] == ':')
        prefixes = sorted({saved, saved.replace('\\', '/'), saved.replace('/', '\\')}, key = len, reverse = True)

        def fix(s):
            for p in prefixes:
                head = s[:len(p)]
                if (head.lower() == p.lower() if fold else head == p) and (len(s) == len(p) or s[len(p)] in '/\\'):
                    return here + s[len(p):].replace('\\', '/').replace('/', os.sep)
            return s

        def walk(x):
            if isinstance(x, str):
                return fix(x)
            if isinstance(x, list):
                return [walk(v) for v in x]
            if isinstance(x, dict):
                d = {k: walk(v) for k, v in x.items()}
                for k, v in list(d.items()):
                    if isinstance(k, str) and k.startswith('q') and isinstance(v, str) and isinstance(d.get(k[1:]), str):
                        d[k] = self.cm.q(d[k[1:]])
                return d
            return x

        result = walk(result)
        result['_cmeta_entry_path'] = here

        return result

    ############################################################
    def _cache_lookup(self, ctx, uses_categories, find_query, new, cache_repo, cache_name, request_params, request_path,
                      task_api_code, uparams, artifact_alias, create_entry, con, verbose, space):
        """
        The lookup of the cache entry of this run, under the creation lock of the cache repository (the
        sidecar lock of its cache category folder, held for milliseconds): find, classify (the engine's
        cache category), the task's filter hook; then

        - usable (ok) entries: returned for the selection and the cached result, as before;
        - otherwise the resumable entries of THIS request (the same recorded request): a running one is
          waited for (the creation lock released meanwhile) and the lookup starts again; otherwise the
          newest crashed, failed or broken one is resumed in place;
        - otherwise a new entry is created (`create_entry`) under the lock.

        The entry resumed or created is locked for this process's attempt before the creation lock is
        released, so two identical requests never build twice.

        Returns:
            {'return': 0, 'ok': [...], 'resumable': [...], 'states': {uid: info}, 'attempt': ... or None}
        """
        r = self._cache_repo_folder(cache_repo)
        if r['return']>0: return r
        category_folder = r['folder']

        files = self.cm.utils.files

        rounds = 0
        while True:
            rounds += 1
            if rounds > 50:
                return self.cm.error(f'no cache entry could be chosen for "{artifact_alias}" after {rounds} rounds of waiting')

            r = files.lock_path(category_folder, logger = self.logger)
            if r['return']>0:
                return self.cm.error(f'cannot lock the cache entries of {os.path.dirname(category_folder)}: {r.get("error")}')
            creation_lock = r['file_lock']

            wait_for = None
            wait_info = None
            try:
                if new:
                    found = []
                else:
                    r = self.cm.access(find_query)
                    if r['return']>0 and r['return']!=16: return r
                    found = r.get('artifacts', [])

                states = {}
                if found:
                    r = self.cm.access({'category': uses_categories['cache'], 'command': 'classify',
                                        'artifacts': found, 'con': False})
                    if self.cm.catch_error(r): return r
                    states = r['states']

                ok = []
                resumable = []
                for a in found:
                    if states.get(a['cmeta_ref_parts']['artifact_uid'], {}).get('state') == 'ok':
                        ok.append(a)
                    else:
                        resumable.append(a)

                # The task may drop entries that match the query but are not meant for this request
                # (task/setup asks the tool: a python request without a venv path of its own must not
                # reuse the venv of a program). Tasks without this hook keep every entry.
                if (ok or resumable) and task_api_code is not None and \
                   hasattr(task_api_code, 'filter_cache_artifacts') and callable(getattr(task_api_code, 'filter_cache_artifacts')):
                    r = task_api_code.filter_cache_artifacts(ctx, ok, resumable, uparams, path = request_path)
                    if self.cm.catch_error(r): return r

                    ok = r.get('artifacts', ok)
                    resumable = r.get('tmp_artifacts', resumable)

                if ok:
                    return {'return':0, 'ok': ok, 'resumable': resumable, 'states': states, 'attempt': None}

                mine = [a for a in resumable if self._cache_same_request(a, request_params, request_path, cache_name)]

                running = [a for a in mine if states.get(a['cmeta_ref_parts']['artifact_uid'], {}).get('state') == 'running']
                if running:
                    wait_for = running[0]
                    wait_info = states.get(wait_for['cmeta_ref_parts']['artifact_uid'], {})
                else:
                    candidates = [a for a in mine if states.get(a['cmeta_ref_parts']['artifact_uid'], {}).get('state') in ('crashed', 'failed', 'broken')]
                    candidates.sort(key = lambda a: str(a.get('cmeta', {}).get('creation_timestamp', '')), reverse = True)

                    for a in candidates:
                        state = states[a['cmeta_ref_parts']['artifact_uid']]['state']
                        r = self._cache_begin_attempt(ctx, a, state, request_params, artifact_alias)
                        if r['return'] == 0:
                            if con and verbose:
                                print ('')
                                print (f'{space}CACHE: resuming the {state} entry "{a["cmeta_ref_parts"].get("artifact_alias")}"')
                            return {'return':0, 'ok': [], 'resumable': resumable, 'states': states, 'attempt': r['attempt']}
                        if r.get('busy'):
                            wait_for = a
                            wait_info = states.get(a['cmeta_ref_parts']['artifact_uid'], {})
                            break
                        return r

                    if wait_for is None:
                        r = create_entry()
                        if r['return']>0: return r

                        entry = {'path': r['path'], 'cmeta': r['meta'], 'cmeta_ref_parts': r['ref_parts']}
                        r = self._cache_begin_attempt(ctx, entry, 'new', request_params, artifact_alias)
                        if r['return']>0:
                            if r.get('busy'):
                                return self.cm.error(f'the cache entry just created at {entry["path"]} is locked by another process')
                            return r

                        return {'return':0, 'ok': [], 'resumable': resumable, 'states': states, 'attempt': r['attempt']}

            finally:
                try:
                    creation_lock.release()
                except Exception:
                    pass

            r = self._cache_wait_for(wait_for, wait_info, artifact_alias, con, space)
            if r['return']>0: return r

    def _cache_finish_attempt(self, attempt, ctx, uses_categories, cache_name, cache_params, result, failed, con, verbose, space):
        """
        The end of this process's attempt in its entry: the result (and the ctx of a success) written
        first, atomically; then the entry updated - its `params` REPLACED by this request's cache params
        plus what the task added, the recorded request kept, the `tmp` tag removed, `failed` added or
        removed - then the running file removed and the entry lock released.
        """
        if attempt is None or attempt.get('done'):
            return {'return':0}

        files = self.cm.utils.files

        # Where the result is saved: a reuse from another place (the entry moved, a data repository mounted
        # elsewhere) rewrites the paths of the result to the entry's path then (_relocate_cached_result)
        result['_cmeta_entry_path'] = os.getcwd()
        r = files.safe_write_file(self.CACHE_FILE_WITH_RESULTS, self._for_file(result, ctx, keep_os_env = True))
        if self.cm.catch_error(r): return r

        if not failed:
            r = files.safe_write_file(self.CACHE_FILE_WITH_CTX, self._for_file(ctx, ctx), safe_dump = True)
            if self.cm.catch_error(r): return r

        if con and verbose:
            print ('')
            print (f'{space}UPDATE: cache in {cache_name}' + (' (the attempt failed)' if failed else ''))

        # The entry's params = THIS request's full cache meta params (the identity keys AND the constant
        # params a tool adds for the match, e.g. with.compute of llama-cpp - what the find of the next
        # request matches) plus what the task reported (`_update_params`, tool_path, version): nothing
        # of an earlier attempt survives. (Only cache_params here lost the constant params, and the next
        # request made a new entry instead of finding the built one - seen on WSL2, 2026-10-09 17:24.)
        meta = copy.deepcopy(attempt.get('meta') or {})
        request_params = copy.deepcopy(attempt.get('request_params') or {})
        meta['params'] = self.cm.utils.common.deep_merge(request_params, copy.deepcopy(cache_params) if cache_params else {}, append_lists=False)
        if attempt.get('request_params') is not None:
            meta['request_params'] = copy.deepcopy(attempt['request_params'])

        ii = {'category': uses_categories['cache'],
              'command': 'update',
              'arg1': cache_name,
              'replace': True,
              'meta': meta,
              'new_tags': ['tmp-', 'failed'] if failed else ['tmp-', 'failed-'],
              'con': False,
             }

        r = self.cm.access(ii)
        if self.cm.catch_error(r): return r

        self._cache_release_attempt(attempt)

        stack = _CACHE_ATTEMPTS.get(id(ctx))
        if stack and attempt in stack:
            stack.remove(attempt)

        return {'return':0}


    ###########################################################################################
    # Finalize run

    ###########################################################################################
    # THE DECOUPLED RUN: a person runs one cmd step of a call by hand, between cMeta's steps before and after it.
    # --cmd_prepare[=<step>] writes _run_before / _run_after / _run_state.json at that step (the task cmd) and the
    # call stops there; --cmd_resume[=<step>] is the same call again: the steps before come from their caches, that
    # step takes what _run_before left (_run_rc.txt, its outputs) and the call goes on; --cmd_shell[=<step>|all] opens
    # a shell instead of the step's command(s) and goes on when it exits. <step> is the storage key of a cmd step; by
    # default the one the outermost task names (decoupled_step: in its _desc.yaml). The words are control words:
    # they never enter a cache's identity, so nothing is rebuilt.

    DECOUPLED_WORDS = (('cmd_prepare', 'prepare'), ('cmd_resume', 'resume'), ('cmd_shell', 'shell'))

    def _decoupled_request(self, ctx_tasks, params, cdesc, task_name, quiet, inside_cli):
        """The outermost task: the decoupled mode of this call into ctx['tasks']['decoupled'] (mode, step, the command
        line that _run_after repeats), or nothing."""
        ctx_tasks.pop('decoupled', None)

        modes = []
        for word, mode in self.DECOUPLED_WORDS:
            v = params.get(word)
            if v is None or v is False or str(v).strip().lower() in ('', 'no', 'false', 'off', '0'):
                continue
            modes.append((word, mode, v))

        if not modes:
            return {'return': 0}

        if len(modes) > 1:
            return self.cm.error('--' + ', --'.join(m[0] for m in modes) + ': one of them at a time')

        word, mode, v = modes[0]

        step = '' if v is True or str(v).strip().lower() in ('true', 'yes', 'on', '1') else str(v).strip()
        if not step:
            step = str(cdesc.get('decoupled_step') or '').strip()
        if not step:
            return self.cm.error(f'--{word}: the task "{task_name}" names no step for it (decoupled_step: in its _desc.yaml) - '
                                 f'give the storage key of one of its cmd steps: --{word}=<storage key> (-v shows the TASK '
                                 f'lines of a run)')

        if step == 'all' and mode != 'shell':
            return self.cm.error(f'--{word}=all: only --cmd_shell takes "all" (a shell at every cmd step)')

        if mode == 'shell' and quiet:
            return self.cm.error('--cmd_shell opens a shell for a person to use: it does not go with -q (a quiet run)')

        # The command line of this call, as typed, with the word of the mode turned into --cmd_resume: what
        # _run_after runs (a call from Python has none - _run_after then says to call again with cmd_resume)
        line = None
        if inside_cli and sys.argv:
            prog = sys.argv[0]
            full = ''
            if os.path.isfile(prog):
                full = os.path.abspath(prog)
            elif os.path.isfile(prog + '.exe'):
                full = os.path.abspath(prog + '.exe')
            else:
                import shutil
                full = shutil.which(prog) or ''
            if full:
                line = [sys.executable, full] if full.lower().endswith('.py') else [full]
                for a in sys.argv[1:]:
                    w = a.split('=', 1)[0]
                    if w in ('--cmd_prepare', '--cmd_shell'):
                        a = '--cmd_resume' + (('=' + a.split('=', 1)[1]) if '=' in a else '')
                    line.append(a)

        ctx_tasks['decoupled'] = {'mode': mode, 'step': step.replace('.', '-'), 'command_line': line,
                                  'command_dir': os.getcwd()}

        return {'return': 0}

    @staticmethod
    def _decoupled_stopped(ctx_tasks):
        """True when a step of this call was prepared (--cmd_prepare) and the call stops."""
        d = ctx_tasks.get('decoupled')
        return isinstance(d, dict) and bool(d.get('stopped'))

    @staticmethod
    def _decoupled_say(prepared, con):
        """The outermost task, after --cmd_prepare: what to run, where."""
        if not con or not prepared:
            return
        print('')
        print(f'cMeta info: the step "{prepared.get("step")}" is prepared and NOT run, in {prepared.get("folder")}:')
        print(f'cMeta info:   1. run it there, without cMeta (change it, add a tool, debug):  {prepared.get("before")}')
        print(f'cMeta info:   2. then let cMeta finish the run (outputs, checks, records):      {prepared.get("after")}')
        print(f'cMeta info:      (the same command with --cmd_resume; the state of the step: {prepared.get("state")})')

    @staticmethod
    def _decoupled_not_met(ctx_tasks, con):
        """The end of the outermost task: the step of --cmd_prepare / --cmd_resume / --cmd_shell never ran."""
        d = ctx_tasks.get('decoupled')
        if not isinstance(d, dict) or d.get('stopped') or d.get('done'):
            return {'return': 0}
        keys = ', '.join(sorted(str(k) for k in (ctx_tasks.get('storage_keys') or {})))
        what = f'no cmd step "{d.get("step")}" ran in this call (its storage keys: {keys})'
        if d.get('mode') == 'shell':
            if con:
                print(f'cMeta warning: --cmd_shell: {what}: no shell was opened')
            return {'return': 0}
        return {'return': 1, 'error': f'--cmd_{d.get("mode")}: {what}: the call ran as usual and nothing was '
                                      + ('prepared' if d.get('mode') == 'prepare' else 'resumed')}

    def _finish_run(
                   self,
                   ctx = {},
                   con = False,
                   verbose = False,
                   work_dir = None,
                   cur_dir = None,
                   space = '',
                   save = False,
                   result = {},
                   save_here = False,
                   call_repro = None,
                   aggregate = True,
                   saved_uparams = None,
                   saved_cparams = None,
                   saved_local = None,
                   skip_if_exist_in_list = True,
                   saved_ctx_control = None,
                   preserve_global = {},
    ):

        # Save output for reproducibility
        if self.cm.debug:
            call_repro['result'] = copy.deepcopy(result)

        # Check aggregated results
        if aggregate and '_aggregate' in result:
            _aggregate = result['_aggregate']
            ctx_tasks = ctx.setdefault('tasks', {})
            _aggregated = ctx_tasks.setdefault('aggregated', {})

            _aggregated = self.cm.utils.common.deep_merge(
              _aggregated, 
              _aggregate, 
              append_lists = True, 
              prepend_lists = True, 
              skip_if_exist_in_list = True,
            )

        # Save results in the work_dir directory (cache, path, etc)
        if save:
            if con:
                x = os.getcwd()
                print ('')
                print (f'SAVE: context and result in path "{x}"')

            r = self.cm.utils.files.write_file(self.SAVE_FILE_WITH_RESULTS, self._for_file(result, ctx, keep_os_env = True))
            if self.cm.catch_error(r): return r
            r = self.cm.utils.files.write_file(self.SAVE_FILE_WITH_CTX, self._for_file(ctx, ctx))
            if self.cm.catch_error(r): return r

        if con and verbose and work_dir != cur_dir:
            print ('')
            print (f'{space}RUN: cd {cur_dir}')

        os.chdir(cur_dir)

        # Save results in the current directory where this task was called from
        if save_here:
            if con:
                print ('')
                print (f'SAVE: in path "{cur_dir}"')

            r = self.cm.utils.files.write_file(self.SAVE_FILE_WITH_RESULTS, self._for_file(result, ctx, keep_os_env = True), safe_dump = True)
            if self.cm.catch_error(r): return r
            r = self.cm.utils.files.write_file(self.SAVE_FILE_WITH_CTX, self._for_file(ctx, ctx), safe_dump = True)
            if self.cm.catch_error(r): return r

        ctx['tasks']['params'] = saved_uparams if saved_uparams else {}
        ctx['tasks']['cparams'] = saved_cparams if saved_cparams else {}
        ctx['tasks']['local'] = saved_local if saved_local else {}
        ctx['control'] = saved_ctx_control if saved_ctx_control else {}

        # Restore global
        if preserve_global:
            for k in preserve_global:
                v = preserve_global[k]
                if v is None:
                    if k in ctx['tasks']['global']:
                        del(ctx['tasks']['global'][k])
                else:
                    ctx['tasks']['global'][k] = v

        return {'return':0}

    ############################################################
    def kept_(
            self,
            ctx: dict,
            data = None,                    # a context, a result, or any dict with variables in it
            keep_os_env: bool = False,      # the file's os_env is read back: it keeps the values that carry no secret
            record: bool = True,            # the copy names what was left out in its record _env_left_out
    ):
        """
        What a file keeps of an environment - the rule of the task category (api/ctask.py), for every program that
        writes variables into a file: `data` (a context, a result, any dict that holds variables under env, envs,
        os_env, cur_env, env_secrets, secrets, a key env_<...> or <...>_env ...) as a file keeps it - without the
        values that nothing reads back, and without the variables that carry a secret (the secret category or a
        gateway put them into the environment, the machine names them, their name or their value says so), which the
        copy names with the length of their values. `data` itself is not changed. A Python caller only:

            r = cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'kept', 'data': {...}, 'con': False})

        Returns:
            dict: {'return': 0, 'data': the copy, 'left_out': {<path of a block>: {<variable>: <the length of its value>}}}
        """
        if not isinstance(data, (dict, list)):
            return self.cm.error('cx task kept is for a Python caller: cm.access({"category": "task", "command": "kept", '
                                 '"data": <a dict that holds variables>}) gives it back as a file keeps it')

        from task_c36be4b9314a45e0.api.ctask import env_rule, for_file

        kept, left_out = for_file(data, env_rule(ctx, self.cm), bool(keep_os_env), bool(record))

        return {'return': 0, 'data': kept, 'left_out': left_out}

    ############################################################
    # What clean_env_ says of a variable it leaves out (ctask.kept: why)
    CLEAN_ENV_WHY = {'marked': 'named by the secret category or a gateway', 'configured': 'named by this machine (secret_variables)',
                     'value': 'its value (a URL with a password, a credential, a private key)', 'name': 'its name',
                     'secrets': 'handed over as a secret', 'word': 'a word of a command line',
                     'key': 'a key that holds a credential'}

    def clean_env_(
            self,
            ctx: dict,
            path: str = None,           # look in this folder, at any depth, instead of the cache entries of this home
            apply: bool = False,        # change the files; without it the plan is shown and nothing is changed
            dry_run: bool = False,      # the plan, whatever else is said (the default: named for who types it)
    ):
        """
        Leave out, in the files made BEFORE the task engine kept less of an environment, what it no longer keeps
        (api/ctask.py, "What a file keeps of an environment"): the values of the copies of a whole environment
        (os_env, cur_env) and the variables that carry a secret. A file written since needs nothing and is left alone;
        a file is cleaned once (a second run finds nothing in it).

            cx task clean-env                       # the plan for the cache entries of this home: nothing is changed
            cx task clean-env --apply               # ... and the change
            cx task clean-env --path=<folder>       # the plan for every such file in a folder, at any depth
            cx task clean-env --path=<folder> --apply

        Without --path: every cache entry of every repository of this home (cx cache show) - the files of the entry's
        own folder, of the folders inside it two levels down (a program's build folders) and of the folder its meta
        names as its path; an entry that a process is building is passed over, and the change is made under the lock
        of the entry's folder (the one an attempt of the task engine holds; one entry at a time). With --path: every
        file with one of the names below anywhere under the folder (a copy of a cache repository, a folder where
        --save_here or --dump wrote, a program's build folder outside the cache), and the reproduction folders of
        "cx ... -r" (repro/<stamp>/: the request, run.json, the README). A file that is a link is never followed or
        replaced, and a folder that is a link is not entered: each is cleaned where it really lies.

        The files, by their names: cmeta-task-cached-ctx.json, cmeta-task-cached-result.json, cmeta-task-saved-ctx.json,
        cmeta-task-saved-result.json, _repro_ctx_all.json, _repro_ctx_compile.json, _repro_ctx_run.json, cmeta-params.json
        (cx container render --out), cmeta-ctx.json (--dump), cmeta-repro-input.json and cmeta-repro-output.json (-r).

        The plan counts files and variables by their NAMES; a value is never shown, here or in the result. A changed
        file is written beside itself (<file>.new) and put in place with one replace; the rest of its text stays byte
        for byte what it was (a file that was not written the way cMeta writes JSON is written again that way, and
        counted). What this does NOT reach: the copies of these files elsewhere - a backup, another machine, a zip, the
        history of a cache repository kept in git. A secret that was in such a file is renewed, not cleaned.

        Returns:
            dict: return, applied, looked_at, files (a row per file that holds something: file, name, variables,
                  left_out {<path of a block>: {<variable>: <length>}}, changed, as_written, error), by_file
                  ({<file name>: {files, variables}}), by_variable ({<name>: {files, why}}), skipped ({<repository>:
                  <entry>: why}), not_entered ({<folder>: 'a link' or why it cannot be read}).
        """
        from task_c36be4b9314a45e0.api import ctask

        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)
        apply = bool(apply) and not dry_run
        rule = ctask.env_rule(None, self.cm)

        found = []          # (file, in a reproduction folder)
        cleaned = []        # (file, in a reproduction folder, what the clean-up of the file says)
        skipped = {}
        not_entered = {}    # {<folder>: 'a link' or why it cannot be read}
        where = ''

        def is_link(folder):
            return os.path.islink(folder) or getattr(os.path, 'isjunction', lambda _: False)(folder)

        def clean(items):
            for file, repro in items:
                if repro and os.path.basename(file) == ctask.REPRO_README:
                    cleaned.append((file, repro, ctask.clean_repro_readme(file, rule, apply)))
                else:
                    cleaned.append((file, repro, ctask.clean_kept_file(file, rule, apply, repro)))

        def look(folder, deep):
            """The files of KEPT_FILES in a folder, and in the folders inside it `deep` levels down."""
            try:
                entries = sorted(os.scandir(folder), key = lambda e: e.name)
            except OSError as e:
                not_entered[folder] = f'cannot be read ({type(e).__name__})'
                return
            for e in entries:
                if e.is_file() and e.name in ctask.KEPT_FILES:
                    found.append((e.path, False))
                elif deep > 0 and e.is_dir():
                    if is_link(e.path):
                        not_entered[e.path] = 'a link'
                    else:
                        look(e.path, deep - 1)

        if path:
            root = os.path.abspath(os.path.expanduser(str(path)))
            if not os.path.isdir(root):
                return self.cm.error(f'cx task clean-env --path=<folder>: "{path}" is not a folder')
            where = f'under {root}'
            def unread(e):
                not_entered[getattr(e, 'filename', None) or str(e)] = f'cannot be read ({type(e).__name__})'

            for base, dirs, names in os.walk(root, onerror = unread):
                links = [d for d in dirs if is_link(os.path.join(base, d))]
                not_entered.update({os.path.join(base, d): 'a link' for d in links})
                dirs[:] = sorted(d for d in dirs if d not in links)
                for name in sorted(names):
                    if name in ctask.KEPT_FILES:
                        found.append((os.path.join(base, name), False))
                if ctask.is_repro_folder(base):
                    # (the README first: it is cleaned by the words of run.json, while that file still has them)
                    found += [(os.path.join(base, n), True) for n in (ctask.REPRO_README, ctask.REPRO_REQUEST, ctask.REPRO_RUN)]
            clean(found)
        else:
            cache = self.cmeta['uses_categories']['cache']
            r = self.cm.access({'category': cache, 'command': 'classify', 'con': False})
            if r['return'] > 0 and r['return'] != 16:
                return r
            entries = r.get('artifacts', []) if r['return'] == 0 else []
            states = r.get('states', {}) if r['return'] == 0 else {}
            where = f'in the {len(entries)} cache entries of this home'
            seen = set()
            for a in sorted(entries, key = lambda a: a['path']):
                parts = a.get('cmeta_ref_parts', {})
                # an entry is named with its repository: a command that is given a bare name of an entry looks for
                # it in the repository "local" alone
                alias = f"{parts.get('repo_alias') or parts.get('repo_uid') or ''}:{parts.get('artifact_alias') or parts.get('artifact_uid')}".lstrip(':')
                if states.get(parts.get('artifact_uid'), {}).get('state') == 'running':
                    skipped[alias] = 'a process is building it'
                    continue
                lock = None
                if apply:
                    # the lock an attempt of the task engine holds on the entry's folder (zero wait): no run starts
                    # to build in the entry while its files are changed. One entry at a time: a lock is an open file
                    files = self.cm.utils.files
                    lock = files.PathLock(files._get_lockfile_path(os.path.normpath(a['path'])), logger = self.logger)
                    try:
                        lock.acquire(timeout = 0, note = f'cx task clean-env by pid {os.getpid()}')
                    except TimeoutError:
                        skipped[alias] = 'a process is building it'
                        continue
                    except Exception as e:
                        skipped[alias] = f'its folder cannot be locked ({e})'
                        continue
                try:
                    mark = len(found)
                    for folder in (a['path'], (a.get('cmeta') or {}).get('path')):
                        key = os.path.normcase(os.path.abspath(folder)) if folder else None
                        if key and key not in seen and os.path.isdir(folder):
                            seen.add(key)
                            look(folder, 2)
                    clean(found[mark:])
                finally:
                    if lock is not None:
                        try:
                            lock.release()
                        except Exception:
                            pass

        rows, by_file, by_variable = [], {}, {}
        for file, repro, r in cleaned:
            if not r.get('left_out') and not r.get('error'):
                continue
            name = os.path.basename(file) if not repro else 'repro/' + os.path.basename(file)
            names = sorted({n for block in (r.get('left_out') or {}).values() for n in block})
            row = {'file': file, 'name': name, 'variables': len(names), 'left_out': r.get('left_out') or {},
                   'changed': r.get('changed', False), 'as_written': r.get('as_written', True)}
            if r.get('error'):
                row['error'] = r['error']
            rows.append(row)
            if names:
                b = by_file.setdefault(name, {'files': 0, 'variables': 0})
                b['files'] += 1
                b['variables'] += len(names)
            for n in names:
                v = by_variable.setdefault(n, {'files': 0, 'why': 'whole'})
                v['files'] += 1
                if v['why'] == 'whole':
                    v['why'] = (r.get('why') or {}).get(n, 'whole')

        result = {'return': 0, 'applied': apply, 'looked_at': len(found), 'files': rows, 'by_file': by_file,
                  'by_variable': by_variable, 'skipped': skipped, 'not_entered': not_entered}
        links = sorted(p for p, why in not_entered.items() if why == 'a link')
        unread = sorted(p for p in not_entered if p not in links)

        if con:
            holding = [row for row in rows if row['left_out']]
            failed = [row for row in rows if row.get('error')]
            print ('')
            print (f'cx task clean-env: {len(found)} file(s) that keep a context or a result {where}')
            for alias, why in sorted(skipped.items()):
                print (f'  passed over: {alias} ({why})')
            if links:
                print (f'  not entered: {len(links)} folder(s) that are links - each is cleaned where it really lies'
                       + ('' if verbose else '  (-v names them)'))
                if verbose:
                    for p in links:
                        print (f'    {p}')
            for p in unread:
                print (f'  NOT looked into: {p} ({not_entered[p]})')
            if rule.get('config_unread'):
                print (f'  the names this machine gives (secret_variables of config::task) could not be read: none is used ({rule["config_unread"]})')
            print ('')
            if not holding and not failed:
                print ('  Nothing to leave out: no file holds a value that the task engine no longer keeps.')
            if holding:
                print (f'  {len(holding)} file(s) hold what is no longer kept:')
                print ('')
                print (f'    {"files":>7}  {"variables":>9}  file')
                for name, b in sorted(by_file.items()):
                    print (f'    {b["files"]:>7}  {b["variables"]:>9}  {name}')
                secret = {n: v for n, v in by_variable.items() if v['why'] != 'whole'}
                whole = sorted(n for n, v in by_variable.items() if v['why'] == 'whole')
                if secret:
                    print ('')
                    print (f'  Variables that carry a secret ({len(secret)}):')
                    print ('')
                    print (f'    {"files":>7}  variable')
                    for n, v in sorted(secret.items()):
                        print (f'    {v["files"]:>7}  {n}  ({self.CLEAN_ENV_WHY.get(v["why"], v["why"])})')
                if whole:
                    print ('')
                    print (f'  Other variables, left out with the copy of a whole environment that held them: {len(whole)}'
                           + ('' if verbose else '  (-v names them)'))
                    if verbose:
                        for n in whole:
                            print (f'    {by_variable[n]["files"]:>7}  {n}')
            for row in failed:
                print (f'  NOT cleaned: {row["file"]}: {row["error"]}')
            rewritten = [row for row in holding if row['changed'] and not row['as_written']]
            if rewritten:
                print ('')
                print (f'  {len(rewritten)} file(s) were not written the way cMeta writes JSON and were written again that way.')
            print ('')
            if holding and apply:
                print (f'  Changed: {sum(1 for row in holding if row["changed"])} file(s), each written beside itself and put in place.')
            elif holding:
                words = 'cx task clean-env' + (f' --path={path}' if path else '') + ' --apply'
                print (f'  Nothing was changed. "{words}" changes these files in place.')
            if holding:
                print ('  Not reached: the copies of these files elsewhere - a backup, another machine, a zip, the history of a cache')
                print ('  repository kept in git. A secret that was in such a file is renewed, not cleaned.')

        if unread and not any(row.get('error') for row in rows):
            result['return'] = 1
            result['error'] = f'{len(unread)} folder(s) could not be read: what they hold was not looked at'

        if any(row.get('error') for row in rows):
            result['return'] = 1
            result['error'] = f'{sum(1 for row in rows if row.get("error"))} file(s) could not be cleaned (the others were)' if apply \
                              else f'{sum(1 for row in rows if row.get("error"))} file(s) cannot be cleaned as they are (the plan names them)'

        return result

    ############################################################
    def harnesses_(
            self,
            ctx: dict,
            arg1: str = None,       # one harness, by its name or another one
            takes = None,           # only those whose task takes all these words (a list, or a text with commas)
    ):
        """
        The AI harnesses the graph declares: every task tagged ai-harness, in every plugged repository, with the block
        "harness" of its _desc.yaml - its name and other names, a title, its tool, the words of run-ai it takes and
        the facts it declares (task/run-ai/README.md, "Harnesses as artifacts"). A program asks
        cm.access({'category': 'task', 'command': 'harnesses'}); nothing lists them in code.

            cx task harnesses              # the table
            cx task harnesses codex        # one, with every fact it declares (-j: the data)
            cx task harnesses --takes=gateway,output_file    # those whose task takes a gateway and an output file

        A program that hands a harness more than a prompt asks for the harnesses whose task takes those words (the
        list "takes" of the block), so a harness of another repository that takes them is offered as well, and one
        that does not is never offered.

        Returns:
            dict: {'return': 0, 'harnesses': [decl], 'index': {<name>: decl}, 'conflicts': {<name>: [tasks]}}
                (with arg1: also 'harness': its decl), or an error.
        """
        from task_c36be4b9314a45e0.api.ctask import harness_declarations, HARNESS_TAG, HARNESS_BLOCK, HARNESS_TAKES

        if takes is not None and not isinstance(takes, (str, list, tuple)):
            return self.cm.error(f'--takes is a list of the words a harness task takes ({", ".join(HARNESS_TAKES)})')
        words = [str(w).strip() for w in (str(takes).split(',') if isinstance(takes, str) else (takes or [])) if str(w).strip()]

        con = ctx['control'].get('con', False)

        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'find', 'tags': HARNESS_TAG, 'con': False})
        found = []
        for a in (r.get('artifacts') or []) if r.get('return', 1) == 0 else []:
            parts = a.get('cmeta_ref_parts') or {}
            rd = self.cm.utils.files.safe_read_yaml_or_json(os.path.join(a.get('path', ''), '_desc'))
            data = (rd.get('data') or {}) if rd.get('return', 1) == 0 else {}
            found.append((f"{parts.get('artifact_alias')},{parts.get('artifact_uid')}", data.get(HARNESS_BLOCK)))
        h = harness_declarations(found)
        kept = [d for d in h['list'] if all(w in (d.get('takes') or []) for w in words)]
        names = {d['name'] for d in kept}
        out = {'return': 0, 'harnesses': kept, 'index': {k: d for k, d in h['index'].items() if d['name'] in names},
               'conflicts': h['conflicts']}
        if words:
            out['takes'] = words

        if arg1:
            name = str(arg1).strip().lower()
            if name in h['conflicts']:
                return self.cm.error(f'the harness "{name}" is declared by {" and ".join(h["conflicts"][name])}')
            if name not in h['index']:
                return self.cm.error(f'no task declares the harness "{name}" (cx task harnesses lists those that do)')
            if name not in out['index']:
                missing = [w for w in words if w not in (h['index'][name].get('takes') or [])]
                return self.cm.error(f'the task of the harness "{name}" does not take {", ".join(missing)}')
            out['harness'] = h['index'][name]
            if con:
                for k, v in out['harness']['declared'].items():
                    print(f'{k}: {v}')
                print(f'task: {out["harness"]["task"]}')
            return out

        if con:
            rows = [(d['name'] + (f' ({", ".join(d["also"])})' if d['also'] else ''), d['title'], d['task'].split(',')[0])
                    for d in kept]
            if rows:
                w = [max(len(r[i]) for r in rows) for i in range(2)]
                for r in rows:
                    print(f'{r[0]:<{w[0]}}  {r[1]:<{w[1]}}  {r[2]}')
            elif words:
                print(f'no harness task takes {", ".join(words)}')
            else:
                print(f'no task declares a harness (the tag {HARNESS_TAG} and the block "{HARNESS_BLOCK}" of its _desc.yaml)')
            for name, tasks in sorted(h['conflicts'].items()):
                print(f'(the harness "{name}" is declared by {" and ".join(tasks)}: neither is taken)')
        return out


    ############################################################
    def use_(
            self,
            ctx: dict,
            desc: dict = {},
            local = None,
            task_artifact_alias = None,
            task_artifact_uid = None,
            task_artifact_path = None,
            task_api_code = None,
            uparams = {},
            self_desc = {},
    ):

        """
        Resolve sub_tasks

        Args:
            ctx (dict): cMeta context.

        Returns:
            dict: A cMeta dictionary with the following keys:
                - **return** (int): 0 if success, >0 if error.
                - **error** (str): Error message if `return > 0`.
        """

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        ctx_tasks = ctx.setdefault('tasks', {})
        nested_call = ctx_tasks.setdefault('nested_call', 0)
        sub_space = '  ' * (nested_call + 1) if verbose else ''

        # Local may come from some direct calls from sub-tasks or sub-functions
        # In such case, preserve current one and use the required one
        if local is not None:
            saved_local = ctx_tasks.get('local')
            ctx_tasks['local'] = local

        for sub_task_desc in copy.deepcopy(desc):
            # A step of this call was prepared (--cmd_prepare): the steps after it do not run
            if self._decoupled_stopped(ctx_tasks):
                break

            if type(sub_task_desc) != dict:
                return self.cm.error(f'sub-task is not "dict" in task "{task_artifact_alias}" in "{__file__}" ({sub_task_desc})')

            ii = copy.deepcopy(sub_task_desc)

            # Check if _update
            _update = ii.pop('_update', None)
            if _update:
                r = self.cm.utils.common.expand_string(_update, ctx_tasks)
                if self.cm.catch_error(r): return r

                _update = r['value']

                self.cm.utils.common.deep_merge(ii, _update, append_lists=False)

            if ii.pop('skip_if_not_win', False) and os.name != 'nt':
                continue

            # Check OS
            target_os = ii.pop('if_os', None)
            target_os_id = ii.pop('if_os_id', None)
            fail_if_wrong_host_os = ii.pop('fail_if_not_os', False)

            if target_os:
                if type(target_os) == str:
                    target_os = target_os.split(',')

            if target_os_id:
                if type(target_os_id) == str:
                    target_os_id = target_os_id.split(',')

            if target_os or target_os_id:
                uname = ctx['tasks']['global']['host']['os']['uname']
                os_id = ctx['tasks']['global']['host']['os_extra']['id']

                if target_os and uname not in target_os:
                    if fail_if_wrong_host_os:
                        return self.cm.error(f'host OS "{uname}" is not supported for "{task_artifact_alias}" in "{__file__}"')
                    else:
                        continue

                if target_os_id and os_id not in target_os_id:
                    if fail_if_wrong_host_os:
                        return self.cm.error(f'host OS ID "{os_id}" is not supported for "{task_artifact_alias}" in "{__file__}"')
                    else:
                        continue

            # Check generic if
            _if = ii.pop('if', None)
            if _if:
                r = self.cm.utils.common.expand_string(_if, ctx_tasks)
                if self.cm.catch_error(r): return r

                _if = r['string']

                r = self.cm.utils.common.restricted_bool_eval(_if, {})
                if self.cm.catch_error(r): return r

                # If condition is not met, skip sub-task
                if not r['result']:
                    continue

            # Check local update
            _local = ii.pop('local', None)
            if _local:
                ctx_tasks['local'] = self.cm.utils.common.deep_merge(ctx_tasks['local'], _local, append_lists=True)

            # Add extra short-cut params
            ctx_tasks_with_extra_values = ctx_tasks.copy()
            ctx_tasks_with_extra_values['os_sep'] = os.sep
            if task_artifact_path:
                ctx_tasks_with_extra_values['task_artifact_path'] = task_artifact_path
            ctx_tasks_with_extra_values['task_artifact_alias'] = task_artifact_alias
            ctx_tasks_with_extra_values['task_artifact_uid'] = task_artifact_uid

            # {{sys.executable}} - the Python cMeta runs on, a word of the setup task and the python tool (that very
            # Python: no detection, no venv made on it) - passes on as it is in a `uses` entry, as it does from the
            # command line (2026-12-11; before, the expansion stopped: 'Missing key "sys.executable"'). In a
            # `set_env` it is that Python's path. A storage key named sys keeps its own meaning.
            sys_word = 'sys' not in ctx_tasks_with_extra_values
            if sys_word:
                ctx_tasks_with_extra_values['sys'] = {'executable': '{{sys.executable}}'}

            for k in ['file_ext_bat', 'cmd_new_line', 'os_sep', 'os_pathsep']:
                x = ctx['tasks']['global'].get('host',{}).get('vars',{}).get(k)
                if x: 
                    ctx_tasks_with_extra_values[k] = x 

            # Check if set env (in aggregated) used by further tasks
            set_env = ii.pop('set_env', {})
            if set_env:
                r = self.cm.utils.common.expand_strings_in_dict(set_env, dict(ctx_tasks_with_extra_values, sys = {'executable': sys.executable})
                                                                if sys_word else ctx_tasks_with_extra_values)
                if self.cm.catch_error(r): return r

                _aggregated = ctx_tasks.setdefault('aggregated', {})
                _aggregated_env = _aggregated.setdefault('env', {})
                _aggregated_env = self.cm.utils.common.deep_merge(
                  _aggregated_env, 
                  set_env, 
                  append_lists = True, 
                  prepend_lists = True, 
                  skip_if_exist_in_list = True,
                )

            r = self.cm.utils.common.expand_strings_in_dict(ii, ctx_tasks_with_extra_values)
            if self.cm.catch_error(r): return r

            func = ii.pop('internal_func', None)
            task = ii.pop('task', None)

            if ii.pop('reuse_all_params', False) and uparams:
                self.cm.utils.common.deep_merge(ii, uparams, append_lists=True)

            if not task and not func:
                return self.cm.error(f'the requirement in task "{task_artifact_alias}" misses "task" or "internal_func" in "{__file__}" ({sub_task_desc})')

            if task:

                ii['ctx'] = ctx

                ii['arg1'] = task

                ii['category'] = 'task,' + self.cmeta['artifact'] if 'category' not in ii else ii['category']
                ii['command'] = 'run' if 'command' not in ii else ii['command']

                ii['con'] = con
                ii['quiet'] = quiet
                ii['verbose'] = verbose

                # Update context for tasks
                ctx_tasks['nested_call'] += 1

                sub_task_result = self.cm.access(ii)
                if self.cm.catch_error(sub_task_result): 
                    err = sub_task_result['error']

                    j = err.find('unexpected keyword argument')
                    if j>0:
                        j1 = err.find('.', j)
                        if j1>0:
                            sub_task_result['error'] = err[:j1+1] + f'\n(sub task desc = {sub_task_desc})' + err[j1+1:]

                    return sub_task_result

                ctx_tasks['nested_call'] -= 1
            else:
                if verbose:
                    print (f'{sub_space}' + '=' * (100-len(sub_space)))
                    print (f'{sub_space}INTERNAL FUNC: {func} from task "{task_artifact_alias}"')

                internal_func_from_local_key = ii.pop('internal_func_from_local_key', None)
                internal_func_from_global_key = ii.pop('internal_func_from_global_key', None)
                internal_func_safe = ii.pop('internal_func_safe', False)

                if internal_func_from_local_key or internal_func_from_global_key:
                    if internal_func_from_local_key:
                        api_code = ctx_tasks['local'][internal_func_from_local_key].get('api_code')
                        where = f'local context key "{internal_func_from_local_key}"'
                    else:
                        api_code = ctx_tasks['global'][internal_func_from_global_key].get('api_code')
                        where = f'global context key "{internal_func_from_global_key}"'
                else:
                    api_code = task_api_code
                    where = f'task "{task_artifact_alias}"'

                if api_code:
                    task_func = getattr(api_code, func, None)

                    if callable(task_func):
                        r = task_func(ctx, desc = self_desc, params = uparams, extra_desc_params = ii)
                        if self.cm.catch_error(r): return r
                    elif not internal_func_safe:
                        return self.cm.error(f'internal func "{func}" is missing in API code in {where}')

                elif not internal_func_safe:
                    return self.cm.error(f'internal func "{func}" misses api_code in {where}')


        # Restore local if direct call from external source and not from a given task
        if local is not None:
            ctx_tasks['local'] = saved_local

        return {'return':0, 'local': local}

