"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import copy 

from task_c36be4b9314a45e0.api.ctask import InitCTask, ask

from . import build
from . import common
from . import detect
from . import install
from . import upgrade

TRUE_WORDS = ('1', 'true', 'yes', 'on')


def with_word(value, default):
    """A --with word as compared for the cache: its default when it is not given; yes/no words as one boolean when
    the default is a boolean; otherwise the text, without the case."""
    if value is None or (isinstance(value, str) and not value.strip()):
        value = default
    if isinstance(default, bool):
        return value if isinstance(value, bool) else str(value).strip().lower() in TRUE_WORDS
    return '' if value is None else str(value).strip().lower()


def same_build_words(defaults, asked, made):
    """The words of with_defaults (a tool's _desc.yaml) of a request and of a cache entry are the same, a word left
    out on either side counted as its default. Words the tool does not declare are not compared here."""
    asked, made = asked or {}, made or {}
    return all(with_word(asked.get(k), d) == with_word(made.get(k), d) for k, d in (defaults or {}).items())



def without_defaults(defaults, asked):
    """The --with words of a request for the cache query: a word asked with its default value is left out (the same
    build as a request without it)."""
    return {k: v for k, v in (asked or {}).items()
            if k not in (defaults or {}) or with_word(v, defaults[k]) != with_word(None, defaults[k])}


class CTask(InitCTask):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    install_tool = install.install_tool
    build_tool = build.build_tool
    read_tool = common.read_tool
    detect_existing_tool = detect.detect_existing_tool

    # --status / --upgrade (task/setup/upgrade.py)
    status_tool = upgrade.status_tool
    upgrade_tool = upgrade.upgrade_tool
    prepare_upgrade_version = upgrade.prepare_upgrade_version
    version_policy = upgrade.version_policy
    versions_folder = upgrade.versions_folder
    lookup_versions = upgrade.lookup_versions
    newest_allowed = upgrade.newest_allowed
    resolve_version = upgrade.resolve_version
    version_in_range = upgrade.version_in_range
    fallback_version = upgrade.fallback_version
    describe_channels = upgrade.describe_channels
    find_latest = upgrade.find_latest
    list_versions = upgrade.list_versions
    resolve_package_name = upgrade.resolve_package_name
    _detect_kwargs = upgrade._detect_kwargs
    _install_uses = upgrade._install_uses
    cached_tools = upgrade.cached_tools
    _run_capture = upgrade._run_capture
    _use = upgrade._use

    x = None

    ############################################################
    def init(self,
             ctx: dict,
             params: dict,
    ):
        """
        We need this function to resolve name if not provided,
        to be able to customize storage_key and cache_artifact properly.

        We can also add extra checks on unified params here.
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TASK setup init")

        r = self.cm.check_params(params, [
                'detect','install', 'build', 'versions',
                'status', 'upgrade',
                'skip_detect', 'skip_install', 'skip_build',
                'skip_install_uses', 'skip_build_uses',
                'skip_cache_version_check',
                'skip_size_check', 'sizes', 'skip_hardware_check',
                'name', 'tool_tags', 'tool_api_ver', 'tool_path', 'paths',
                'version', 'env', 'timeout', 'with', 'arg3',
                'version_check', 'version_policy', 'version_word', 'refresh_versions', 'check_update',
                'ignore_install_errors', 'ignore_build_errors',
                'custom_install', 'custom_build',
                'add_tool_path_to_env', 'force_add_tool_path_to_env',
            ], __name__)
        if self.cm.catch_error(r): return r

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        ctx_tasks = ctx['tasks']
        nested_call = ctx_tasks.setdefault('nested_call', 0)
        space = '  ' * nested_call if verbose else ''

        name = params.get('name')
        tool_tags = params.get('tool_tags')
        tool_api_ver = params.get('tool_api_ver')

        if con and verbose:
            print ('')
            print (f'{space}RUN SETUP TASK INIT: {name} ("{__file__})')

        ###########################################################################################
        # SELECT TOOL ARTIFACT
        r = self.read_tool(
            ctx=ctx,
            name=name,
            tool_tags=tool_tags,
            tool_api_ver=tool_api_ver,
            skip_uses = True,
            params = params,
        )
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 1
            return r

        desc = r['desc']
        tool_api_code = r['tool_api_code']
        tool_api_code2 = r.get('tool_api_code2')
        artifact_au = r['artifact_au']
        artifact_print_name = r['artifact_print_name']

        result = {'return':0}

        # --versions sets up the helpers of the lookup (and installs a missing one). A version check
        # (--check_update, "cx tool check-updates") does not come here: its lookup uses only the helpers already
        # on the machine (never_install, as --status), a missing one is a note and the answer "unknown"
        if params.get('versions', False):
            # A tool without cmd_get_versions still has a newest version (its channel, cmd_get_latest_version)
            if desc.get('cmd_get_versions_uses'):
                _uses = desc['cmd_get_versions_uses']

                ii = {'category': self.category_alias + ',' + self.category_uid,
                      'command': 'use',
                      'con': con,
                      'quiet': quiet,
                      'verbose': verbose,
                      'ctx': ctx,
                      'desc': _uses,
                      'local': {},
                      'task_artifact_alias': self.artifact_alias,
                      'task_artifact_uid': self.artifact_uid,
                      'task_artifact_path': self.artifact_path,
                     }

                r = self.cm.access(ii)
                if self.cm.catch_error(r): return r


        if 'uses' in desc:
            result['uses'] = desc['uses']

        # Update params
        _update_params = r.get('_update_params')
        if _update_params:
            params = self.cm.utils.common.deep_merge(params, _update_params, append_lists=True)

        params['name'] = artifact_au

        storage_key = desc.get('storage_key')

        # Check if extra init from a tool
        if tool_api_code2 and hasattr(tool_api_code2, 'init2') and callable(getattr(tool_api_code2, 'init2')):
            r = tool_api_code2.init2(ctx, params)
            if self.cm.catch_error(r): return r

        if hasattr(tool_api_code, 'init') and callable(getattr(tool_api_code, 'init')):
            r = tool_api_code.init(ctx, params)
            if self.cm.catch_error(r): return r

            if r.get('storage_key'):
                storage_key = r['storage_key']

        if storage_key:
            result['storage_key'] = storage_key

        return result

    ############################################################
    def check_params(self,
                     ctx: dict,
                     params: dict,
                     cparams: dict = {},
    ):
        """
        """

        name = params.get('name')
        tool_tags = params.get('tool_tags')
        tool_api_ver = params.get('tool_api_ver')

        ctx_tasks = ctx['tasks']

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        ###########################################################################################
        # SELECT TOOL ARTIFACT

        r = self.read_tool(
            ctx=ctx,
            name=name,
            tool_tags=tool_tags,
            tool_api_ver=tool_api_ver,
            params = params,
        )
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 1
            return r

        tool_read = r

        desc = r['desc']
        tool_api_code = r['tool_api_code']
        tool_api_code2 = r.get('tool_api_code2')
        artifact_au = r['artifact_au']
        artifact_print_name = r['artifact_print_name']

        result = {'return': 0}

        # Check if extra init from a tool. A version check (--check_update) installs nothing, so a tool's own
        # condition for an install (lib-openssl-android: an Android target) is a note there, not a stop
        hook_notes = []
        if hasattr(tool_api_code, 'check_params') and callable(getattr(tool_api_code, 'check_params')):
            r = tool_api_code.check_params(ctx, params, cparams)
            if r['return'] > 0 and params.get('check_update', False):
                hook_notes.append(str(r.get('error') or '').strip())
            elif self.cm.catch_error(r): return r

        if tool_api_code2 and hasattr(tool_api_code2, 'check_params2') and callable(getattr(tool_api_code2, 'check_params2')):
            r = tool_api_code2.check_params2(ctx, params, cparams)
            if r['return'] > 0 and params.get('check_update', False):
                hook_notes.append(str(r.get('error') or '').strip())
            elif self.cm.catch_error(r): return r

        # Check tool path
        tool_path = params.get('tool_path')
        if tool_path:
            if tool_path == '{{sys.executable}}':
                import sys
                tool_path = sys.executable

            if not os.path.isfile(tool_path):
                return self.cm.error(f'path to tool "{tool_path}" not found in "{__file__}"')

            params['tool_path'] = os.path.normpath(tool_path)


        ###########################################################################################
        # --check_update: the version cMeta installs by default (known) against the newest one the channel or
        # upstream offers (latest, the cached lookup of --versions); nothing is detected or installed. "cx tool
        # check-updates" asks it of every tool
        if params.get('check_update', False):
            record = self.lookup_versions(ctx, desc, tool_read, params, refresh = bool(params.get('refresh_versions')))
            latest, limit = self.newest_allowed(ctx, desc, tool_read, params, record)
            status, step = upgrade.update_status(record.get('known'), latest)
            unpinned = upgrade.unpinned_reason(desc)

            result.update({'stop': True, 'tool': artifact_au, 'known': record.get('known'), 'unpinned': unpinned,
                           'latest': latest, 'latest_source': record.get('source'),
                           'newest': record.get('latest'), 'limit': limit,
                           'limit_text': upgrade.limit_text(limit) if limit else None,
                           'status': status, 'step': step, 'notes': hook_notes + (record.get('notes') or []),
                           'asked_at': record.get('asked_at'), 'from_cache': record.get('from_cache')})

            if con:
                print (f'{artifact_print_name}: known {record.get("known") or "-"}, newest {latest or "-"}'
                       f' - {status}{" (" + step + ")" if step else ""}' +
                       (f' on purpose: {unpinned}' if unpinned else '') +
                       (f'; {record.get("latest")} is {upgrade.limit_text(limit)}' if limit else ''))

            return result

        ###########################################################################################
        # --versions: every version the tool publishes, the newest one its channel or upstream offers, the one
        # known to cMeta and the policy of a request without a version; the lookup is cached (--refresh_versions)
        if params.get('versions', False):
            record = self.lookup_versions(ctx, desc, tool_read, params, refresh = bool(params.get('refresh_versions')),
                                          list_all = True)
            versions = record.get('versions')
            if not versions and not record.get('latest'):
                return self.cm.error(f'no versions of tool "{artifact_print_name}" could be found ({"; ".join(record.get("notes") or []) or "no cmd_get_versions and no source of the newest version"})')

            policy, policy_source = self.version_policy(ctx, desc, params)
            latest, limit = self.newest_allowed(ctx, desc, tool_read, params, record)

            result['stop'] = True
            result['versions'] = versions or []
            result['known'] = record.get('known')
            result['latest'] = latest
            result['latest_source'] = record.get('source')
            result['newest'] = record.get('latest')
            result['limit'] = limit
            result['latest_limits'] = upgrade.latest_limits(desc, ctx)
            result['policy'] = policy
            result['versions_lookup'] = record

            if con:
                print ('')
                if versions:
                    print ('Detected versions:')
                    print ('')
                    print (', '.join(versions))
                    print ('')
                cached = ' (cached)' if record.get('from_cache') else ''
                print (f'Known to cMeta (default_version): {record.get("known") or "-"}')
                print (f'Newest available: {record.get("latest") or "-"}' +
                       (f' ({record.get("source")}{cached})' if record.get('latest') else ''))
                if limit:
                    print (f'Newest allowed by the latest_limits of the tool: {latest or "-"} '
                           f'({record.get("latest")} is {upgrade.limit_text(limit)})')
                for other in upgrade.latest_limits(desc, ctx):
                    if other is not limit:
                        print (f'Limit of "latest": {upgrade.limit_text(other)}')
                print (f'Policy of a request without a version: {policy} ({policy_source})')
                for note in record.get('notes') or []:
                    print (f'Note: {note}')

            return result

        ###########################################################################################
        # --sizes: the disk sizes that finished setups of this tool recorded, and the rules of a
        # _desc_sizes.yaml to suggest from them; stops (nothing is installed or cached)
        if params.get('sizes', False):
            r = self.report_sizes(ctx, params, tool_read)
            if self.cm.catch_error(r): return r

            r['stop'] = True
            return r

        ###########################################################################################
        # --status: report installed vs newest versions and stop (nothing is installed or cached)
        if params.get('status', False):
            r = self.status_tool(ctx, params, tool_read)
            if self.cm.catch_error(r): return r

            r['stop'] = True
            return r

        ###########################################################################################
        # --upgrade: the cached result must not be replayed, and the cache entry must record
        # the new version afterwards - both are what the engine's "update" switch does
        if params.get('upgrade', False):
            cparams['update'] = True

        ###########################################################################################
        # --version=known|latest, or no version under a policy: a concrete version before the cache lookup
        if not params.get('upgrade', False):
            r = self.resolve_version(ctx, params, tool_read)
            if self.cm.catch_error(r): return r

            if r.get('resolved'):
                result['version_resolved'] = r['resolved']

        return result

    ############################################################
    def customize_cache_artifact(self,
                                 ctx,
                                 cache_alias_template,
                                 cache_extra_alias,
                                 cache_meta,
                                 cache_tags,
                                 cache_params,
                                 params,
                                 **extra,
        ):

        if self.cm.debug:
            self.logger.debug("RUNNING TASK setup customize_cache_artifact")

        result = {'return':0}

        name = params.get('name')

        if cache_extra_alias is None: 
            cache_extra_alias = ''

        if cache_extra_alias !='':
            cache_extra_alias += self.cache_sep

        cache_extra_alias += f'{name}'

        result['cache_extra_alias'] = cache_extra_alias

        cache_features = extra['cache_features']

        name = params.get('name')
        tool_tags = params.get('tool_tags')
        tool_api_ver = params.get('tool_api_ver')

        ###########################################################################################
        # SELECT TOOL ARTIFACT
        r = self.read_tool(
            ctx = ctx,
            name = name,
            tool_tags = tool_tags,
            tool_api_ver = tool_api_ver,
            params = params,
        )
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 1
            return r

        desc = r['desc']
        tool_api_code = r['tool_api_code']
        artifact_au = r['artifact_au']

        uname = ctx['tasks']['global']['host']['os']['uname']

        # Check if params keys are defined in cdesc to be added to cache_tags
        desc_cache_params = desc.get('cache_params', [])
        desc_cache_features = desc.get('cache_features', [])
        desc_cache_meta = desc.get('cache_meta', [])

        for dsc in [
                   (desc_cache_params, cache_params),
                   (desc_cache_features, cache_features),
                   (desc_cache_meta, cache_meta),
            ]:

            for k in dsc[0]:

                # Check if need to expand
                v = None

                if k.startswith('{{') or k.startswith('}}'):
                    k = k[2:-2]

                    kk = k[1:] if k.startswith('@') else k

                    r = self.cm.utils.common.expand_string('{{'+kk+'}}', ctx['tasks'])
                    if self.cm.catch_error(r): return r

                    v = r['string']

                else:
                    kk = k[1:] if k.startswith('@') else k

                    v = self.cm.utils.common.smart_get(params, kk, None)

                if v is not None:
                     self.cm.utils.common.smart_set(dsc[1], k, v)

        desc_cache_features_const = desc.get('cache_features_const')
        if desc_cache_features_const:
            desc_cache_features_const_copy = copy.deepcopy(desc_cache_features_const)
            r = self.cm.utils.common.expand_strings_in_dict(desc_cache_features_const_copy, ctx['tasks'])
            if self.cm.catch_error(r): return r
            cache_features = self.cm.utils.common.deep_merge(cache_features, desc_cache_features_const_copy, append_lists=True)

        desc_cache_meta_const = desc.get('cache_meta_const')
        if desc_cache_meta_const:
            desc_cache_meta_const_copy = copy.deepcopy(desc_cache_meta_const)
            r = self.cm.utils.common.expand_strings_in_dict(desc_cache_meta_const_copy, ctx['tasks'])
            if self.cm.catch_error(r): return r
            cache_meta = self.cm.utils.common.deep_merge(cache_meta, desc_cache_meta_const_copy, append_lists = True, remove_if_none = True)

        if desc.get('cache_params_with', False):
            if 'with' in params:
                cache_params['with'] = params['with']

                # with_defaults: a word asked with its default value is the request without it (the same build), so
                # the query finds the entries made without the word too (the filter below compares the rest)
                defaults = desc.get('with_defaults')
                if isinstance(defaults, dict) and defaults and isinstance(params['with'], dict):
                    kept = without_defaults(defaults, params['with'])
                    if kept:
                        cache_params['with'] = kept
                    else:
                        del cache_params['with']

        desc_cache_params_use = desc.get('cache_params_use')
        if desc_cache_params_use:
            v = None
            if 'all' in desc_cache_params_use:
                v = desc_cache_params_use['all']
            elif uname in desc_cache_params_use:
                v = desc_cache_params_use[uname]
            elif uname !='windows' and 'linux' in desc_cache_params_use:
                v = desc_cache_params_use['linux']

            if v:
                v = v.copy()

                r = self.cm.utils.common.expand_strings_in_dict(v, ctx['tasks'])
                if self.cm.catch_error(r): return r

                # CREATE IN cache_params['use']
                cache_params_use = cache_params.setdefault('use', {})
                cache_params_use = self.cm.utils.common.deep_merge(cache_params_use, v, append_lists=True)

        # Check if extra init from a tool
        if hasattr(tool_api_code, 'customize_tool_cache_artifact') and callable(getattr(tool_api_code, 'customize_tool_cache_artifact')):
            r = tool_api_code.customize_tool_cache_artifact(
                 ctx, 
                 result, 
                 params, 
                 cache_tags, 
                 cache_params,
                 cache_features,
                 cache_meta = cache_meta,
            )
            if self.cm.catch_error(r): return r

            if 'result' in r: result = r['result']

        return result

    ############################################################
    def filter_cache_artifacts(self,
                               ctx,
                               artifacts,
                               tmp_artifacts,
                               params,
                               **extra,
        ):
        """
        Called by the task engine with the cache entries that match the cache query (artifacts) and the
        unfinished or broken ones (tmp_artifacts): the tool may drop entries that are not meant for this
        request: the words of with_defaults in its _desc.yaml are compared with a word left out counted as its
        default, then its own filter_tool_cache_artifacts in its api_v1.py (e.g. tool/python) has the rest. Without
        either every entry is kept.
        """

        r = self.read_tool(
            ctx = ctx,
            name = params.get('name'),
            tool_tags = params.get('tool_tags'),
            tool_api_ver = params.get('tool_api_ver'),
            params = params,
        )
        if self.cm.catch_error(r, fail16=True):
            r['return'] = 1
            return r

        tool_api_code = r['tool_api_code']

        # with_defaults of the tool: the cache takes an entry whose --with words include the request's, so a request
        # that leaves a word out took an entry made with any value of it (a plain lib-blis took AMD's AOCL build,
        # 2026-12-29). For the words it declares, a word left out means its default, on both sides (2026-12-31)
        defaults = (r.get('desc') or {}).get('with_defaults')
        if isinstance(defaults, dict) and defaults:
            asked = params.get('with') if isinstance(params.get('with'), dict) else {}

            def same(a):
                made = ((a.get('cmeta') or {}).get('params') or {}).get('with')
                return same_build_words(defaults, asked, made if isinstance(made, dict) else {})

            artifacts = [a for a in artifacts if same(a)]
            tmp_artifacts = [a for a in tmp_artifacts if same(a)]

        if hasattr(tool_api_code, 'filter_tool_cache_artifacts') and callable(getattr(tool_api_code, 'filter_tool_cache_artifacts')):
            return tool_api_code.filter_tool_cache_artifacts(ctx, artifacts, tmp_artifacts, params, **extra)

        if isinstance(defaults, dict) and defaults:
            return {'return': 0, 'artifacts': artifacts, 'tmp_artifacts': tmp_artifacts}

        return {'return':0}

    ############################################################
    def check_disk_space(self,
                         ctx: dict,
                         method: str,        # install or build
                         kwargs: dict,       # the setup's parameters (tool_read, version, with, ...)
    ):
        """
        Before an install or a build: the rule of the tool's _desc_sizes.yaml for this request (version,
        OS, CPU, method, with) gives the space it needs during the setup (peak); the configured minimum
        of free space (cx config set task --meta.min_free_gb=<GB>) applies to every tool. The folder
        that receives the data is the cache entry (the current folder) or --path. Below that: a quiet
        run (-q) stops before downloading anything, else a warning and the question whether to go on.
        --skip_size_check skips it. Tools without _desc_sizes.yaml and no minimum: no check, no output.
        """

        from tool_c393ba5c6fa14f66.api import common_sizes as sizes

        kwargs['_disk_method'] = method

        if kwargs.get('skip_size_check', False):
            return {'return': 0}

        ctx_tasks = ctx['tasks']
        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)
        space = '  ' * ctx_tasks.get('nested_call', 0) if verbose else ''

        tool_read = kwargs.get('tool_read', {})
        tool_path = tool_read.get('artifact_path')
        rules = sizes.load_sizes(tool_path) if tool_path else []

        floor = ctx_tasks.get('global', {}).get('init', {}).get('min_free_gb')
        try:
            floor = float(floor) if floor not in (None, '', False) else None
        except (TypeError, ValueError):
            return self.cm.error(f'the configured minimum of free space "min_free_gb" is not a number: {floor}')

        if not rules and floor is None:
            return {'return': 0}

        host = ctx_tasks['global']['host']['os']
        facts = sizes.request_facts(version = kwargs.get('version_simple') or kwargs.get('version') or None,
                                    os_name = host['uname'], arch = host.get('uarch'), method = method,
                                    compute = kwargs.get('with', {}).get('compute'), with_ = kwargs.get('with'))
        rule = sizes.select_rule(rules, facts, self.cm.utils.common.matches_query,
                                 match_version_func = self.cm.repos.match_version_func)
        needed = rule.get('peak') if rule else None
        if needed is not None:
            kwargs['_disk_rule'] = rule

        folder = os.getcwd()
        ok, free, required = sizes.check_space(needed, folder, floor_gb = floor)
        if ok:
            if verbose and con and required is not None:
                print (f'{space}INFO: disk space for the {method}: {free:.1f} GB free in {folder}, about {required:g} GB needed')
            return {'return': 0}

        tool_name = tool_read.get('artifact_print_name') or kwargs.get('name')
        message = sizes.shortage_message(tool_name, facts.get('version'), method, host['uname'], required, free, folder,
                                         rule_based = needed is not None and needed >= (floor or 0))

        if quiet or not con:
            return self.cm.error(message)

        print ('')
        print (f'{space}WARNING: {message}')
        r = ask(f'{space}Continue anyway (y/N)? ', how = '--skip_size_check to go on without this check')
        if r['return'] > 0: return r
        x = r['answer'].strip().lower()
        if x not in ['y', 'yes']:
            return self.cm.error(f'{method} of "{tool_name}" cancelled: not enough disk space')

        return {'return': 0}

    ############################################################
    def check_hardware(self,
                       ctx: dict,
                       method: str,        # install or build
                       kwargs: dict,       # the setup's parameters (tool_read, version, ...)
    ):
        """
        Before an install or a build: what this machine must have for this version of the tool - the "hardware"
        rules of its _desc.yaml (docs/cmeta-aops/tool-hardware.md) -, checked before anything is downloaded:

            hardware:
              - versions: '>=1.0.13'        # the versions a rule is for (a fuzzy version, as in _desc_sizes.yaml);
                                            # none: every version
                cpu_features: [avx512f]     # as task::target--cpu names them (avx2, avx512f, sve, ...)
                why: the 1.0.13 builds use AVX-512

        A machine without a required feature gets "not supported on this machine" with the reason - an error, so
        the setup says it at once and explore-tool-versions records "not supported here". A feature that this
        machine's inventory cannot tell (no CPU flags read, a name Windows' list does not cover) only warns: an
        unseen system is never refused. --skip_hardware_check skips it. Tools without rules: no check, no output.
        """

        rules = ((kwargs.get('tool_read') or {}).get('desc') or {}).get('hardware')
        if not rules or kwargs.get('skip_hardware_check', False):
            return {'return': 0}

        ctx_tasks = ctx['tasks']
        _global = ctx_tasks['global']
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)
        space = '  ' * ctx_tasks.get('nested_call', 0) if verbose else ''

        # the CPU inventory: the pipeline's, else task::target--cpu (cached per machine); unreadable: nothing refused
        inventory = (_global.get('target--cpu') or {}).get('features')
        if inventory is None:
            r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'target--cpu,309b284325874aa7',
                                'ctx': ctx, 'con': False, 'quiet': True})
            inventory = (_global.get('target--cpu') or {}).get('features') or (r.get('features') if r['return'] == 0 else None) or {}

        def version_matches(version, spec):
            return self.cm.utils.common.matches_query({'version': version}, {'@version': spec},
                                                      match_version_func = self.cm.repos.match_version_func,
                                                      match_empty_version = False)

        version = kwargs.get('version_simple') or kwargs.get('version') or None
        if version is True:
            version = kwargs.get('version')
        missing, unknown = install.hardware_verdict(rules, version, inventory, version_matches)

        tool_read = kwargs.get('tool_read', {})
        tool_name = tool_read.get('artifact_print_name') or kwargs.get('name')
        what = f'{tool_name}' + (f' {version}' if version else '')

        if unknown and con:
            names = ', '.join(sorted({f for f, _ in unknown}))
            print (f'{space}WARNING: {what} needs the CPU feature(s) {names}; this machine cannot tell whether it has '
                   f'them - going on (the {method} may fail)')

        if not missing:
            return {'return': 0}

        names = ', '.join(sorted({f for f, _ in missing}))
        whys = '; '.join(dict.fromkeys(str(rule['why']) for _, rule in missing if rule.get('why')))
        cpu = install.processor_name(inventory)
        return {'return': 1, 'unsupported_hardware': sorted({f for f, _ in missing}),
                'error': f'{what} is not supported on this machine: it needs the CPU feature(s) {names}, which this '
                         f'processor{" (" + cpu + ")" if cpu else ""} does not have' + (f' - {whys}' if whys else '') +
                         ' (--skip_hardware_check to try anyway)'}

    ############################################################
    def record_disk_size(self,
                         ctx: dict,
                         result: dict,
                         method: str,
                         kwargs: dict,
    ):
        """
        After a successful install or build in the cache: the size of the cache entry (and of --path
        when the data went there) as result["_impact"]["disk_gb"], with the method, OS and CPU, so
        that "cx tool setup <tool> --sizes" can suggest the rules of _desc_sizes.yaml. The peak
        (peak_gb) is what a custom install measured right after unpacking, when it reports one.
        """

        from tool_c393ba5c6fa14f66.api import common_sizes as sizes

        if not ctx['tasks']['run_control'].get('cache', False):
            return {'return': 0}

        host = ctx['tasks']['global']['host']['os']
        folder = os.getcwd()
        impact = result.setdefault('_impact', {})
        impact['disk_gb'] = round(sizes.folder_gb(folder), 6)
        impact['disk_method'] = method
        impact['disk_os'] = host['uname']
        impact['disk_arch'] = host.get('uarch')

        # The peak: the largest of what install() reported, what the downloads into this entry took at
        # their peak (archive + unpacked tree, recorded by download-file) and the entry's size now
        peaks = [impact['disk_gb']]
        if kwargs.get('_disk_peak_gb') is not None:
            peaks.append(float(kwargs['_disk_peak_gb']))
        downloads = sizes.read_download_sizes(folder)
        if downloads:
            peaks.append(sizes.peak_of_downloads(downloads) / sizes.GB)
            impact['download_gb'] = round(sum(d.get('download_bytes') or 0 for d in downloads) / sizes.GB, 6)
        if len(peaks) > 1:
            impact['peak_gb'] = round(max(peaks), 6)

        return {'return': 0}

    ############################################################
    def report_sizes(self,
                     ctx: dict,
                     params: dict,
                     tool_read: dict,
    ):
        """
        "cx tool setup <tool> --sizes": the sizes that finished installs and builds of the tool recorded
        in their cache entries (_impact.disk_gb, peak_gb), the rules of its _desc_sizes.yaml, and the
        rules to suggest from the records (about 20% above the largest sizes seen).
        """

        from tool_c393ba5c6fa14f66.api import common_sizes as sizes

        con = ctx['control'].get('con', False)
        name = tool_read['artifact_au']      # the tool's alias (commas and all) or its UID: params.name of its entries

        r = self.cm.access({'category': upgrade.CACHE_CATEGORY, 'command': 'find',
                            'tags': ['task', self.category_uid, 'setup', self.artifact_uid],
                            'match': {'params': {'name': name}}})
        if r['return'] > 0 and r['return'] != 16: return r

        entries = [a['path'] for a in r.get('artifacts', [])]
        records = sizes.records_from_cache(entries)
        rules = sizes.load_sizes(tool_read['artifact_path'])
        suggested = sizes.suggest_rules(records)

        if con:
            print ('')
            print (f'Disk sizes recorded for "{name}" ({len(records)} of {len(entries)} cache entries):')
            print ('')
            for rec in sorted(records, key = lambda x: -(x['peak_gb'] or x['kept_gb'])):
                peak = f', peak {rec["peak_gb"]:.3g} GB' if rec.get('peak_gb') else ''
                print (f'  {rec["version"] or "-":12} {rec["method"] or "-":8} {rec["os"] or "-":8} {rec["arch"] or "-":6} '
                       f'kept {rec["kept_gb"]:.3g} GB{peak}  {rec["entry"]}')
            if not records:
                print ('  (none: installs and builds record their size since this feature; detected tools have none)')
            print ('')
            print (f'Rules in _desc_sizes.yaml: {len(rules)}')
            if suggested:
                print ('')
                print ('Suggested _desc_sizes.yaml (about 20% above the largest sizes seen; adjust and paste):')
                print ('')
                print (sizes.rules_to_yaml(suggested))

        return {'return': 0, 'records': records, 'rules': rules, 'suggested': suggested}

    ############################################################
    def run(self, ctx, **kwargs):
        """
        Setup a tool with possible install and build
        """

        task_desc = self.cdesc

        name = kwargs.get('name')
        tool_tags = kwargs.get('tool_tags')
        tool_api_ver = kwargs.get('tool_api_ver')
        version = kwargs.get('version', '')

        install = kwargs.get('install')
        build = kwargs.get('build')

        ignore_install_errors = kwargs.get('ignore_install_errors', False)
        ignore_build_errors = kwargs.get('ignore_build_errors', False)

        kwargs_copy = kwargs.copy()

        here = kwargs_copy.get('here', False)
        if here:
            kwargs_copy['paths'] = [os.path.join(ctx['origin']['pwd'], '**', '.*', '**')]

        detect = kwargs_copy.pop('detect', None)
        skip_detect = kwargs_copy.pop('skip_detect', None)
        skip_install = kwargs_copy.pop('skip_install', None)
        skip_install_uses = kwargs_copy.get('skip_install_uses', False)
        skip_build = kwargs_copy.pop('skip_build', None)
        skip_build_uses = kwargs_copy.get('skip_build_uses', False)
        skip_cache_version_check = kwargs_copy.get('skip_cache_version_check')

        # --upgrade: detect, then upgrade (or install) through the tool's channel, then detect
        # again - see task/setup/upgrade.py. --status stops earlier, in check_params.
        upgrade_requested = kwargs_copy.pop('upgrade', False)
        kwargs_copy.pop('status', None)

        result = {'return': 0}

        ctx_tasks = ctx['tasks']

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        nested_call = ctx_tasks.setdefault('nested_call', 0)
        space = '  ' * nested_call if verbose else ''

        cache_params = ctx_tasks['run_control'].get('cache_params')

        clean = ctx_tasks['run_control'].get('clean', False)
        update = ctx_tasks['run_control'].get('update', False)
        new = ctx_tasks['run_control'].get('new', False)

        if name == 'pip' and update:
            # Usually update happens for new pip features while package can be only one
            # so force install/build ... (--upgrade switches "update" on too, so pip packages
            # are upgraded by pip's own uninstall + install logic in customize_install_cmd)
            skip_detect = True

        # TBD: add better support for clean, update and new in tools
        #  for now:
        #  * partial support in pip only ...
        #  * just for simplicity, if any of these is set,
        #    force skip detect to go to install or build

        if clean or update:
            if con and verbose:
                print ('')
                print (f'{space}INFO: starting update ...')

             # Should specify explicitly
             # We may use it just to retun setup ...
#            skip_detect = True

        # Read tool
        r = self.read_tool(
            ctx = ctx,
            name = name,
            tool_tags = tool_tags,
            tool_api_ver = tool_api_ver,
            params = kwargs,
        )
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 1
            return r

        kwargs_copy['tool_read'] = r
        kwargs_copy['task_desc'] = self.cdesc
        kwargs_copy['task_extra_control'] = {
          'clean': clean, 
          'update': update,
          'new': new,
        }

        cmeta = r['meta']
        desc = r['desc']
        artifact_au = r['artifact_au']
        artifact_print_name = r['artifact_print_name']

        uname = ctx_tasks['global']['host']['os']['uname']

        if skip_cache_version_check is None:
            skip_cache_version_check = desc.get('skip_cache_version_check', False)

        if skip_detect is None and 'skip_detect' in desc:
            skip_detect = desc['skip_detect']

        # Checking various conditions
        if detect is None and install is None and build is None:
            detect = True
            install = True
            build = True
        else:
            if detect is True:
                if install is None: install = False
                if build is None: build = False

            if install is True:
                if detect is None: detect = False
                if build is None: build = False

            if build is True:
                if detect is None: detect = False
                if install is None: install = False

        if upgrade_requested:
            # The user asked for the upgrade: no "install (Y/n)?" prompt, and the
            # not-installed case installs the newest version
            detect = True
            install = True

            # The engine has already picked this run's cache entry (the one "cx tool setup"
            # replays): the tool it points to is the one to upgrade, wherever the PATH leads
            if not kwargs_copy.get('tool_path') and ctx_tasks['run_control'].get('cache', False):
                cached_path = upgrade.cached_tool_path(os.getcwd())
                if cached_path:
                    kwargs_copy['tool_path'] = cached_path

        success = False

        warning = ''
        install_refused = None
        install_gave = None     # the versions an installation gave instead of the one asked
        install_declined = None # why a custom installation declined (a release with no download for this system)

        ##############################################################################
        # A version chosen by a word ("latest", "known") that this tool handed to a tool it is set up through (clang
        # and clang-cpp through llvm): when that tool could not obtain it and fell back, this one follows - with one
        # warning line, and the version obtained in its record
        followed = None
        if version and kwargs_copy.get('version_word') and kwargs_copy.get('tool_read'):
            version, followed = upgrade.follow_used_fallback(ctx, kwargs_copy['tool_read'].get('desc') or {}, version,
                                                             kwargs_copy.get('version_word'))
            if followed:
                kwargs_copy['version'] = version
                if con:
                    print ('')
                    print (f'{space}cMeta warning: version {followed["from"]} of "{kwargs_copy["tool_read"].get("artifact_print_name") or name}" '
                           f'("{kwargs_copy["version_word"]}") is not what "{followed["through"]}", which it is set up through, '
                           f'obtained - taking {followed["to"]}' + (f' ({followed["why"]})' if followed.get('why') else ''))

        ##############################################################################
        if version:
            # Prepare various versions for further reuse
            version_pip = '==' + version if version and version[0].isdigit() else version
            version_simple = True
            version_major = None

            for k in ['>', '<', '*', '?']:
                if k in version:
                    version_simple = None
                    break

            if version_simple is True:
                version_simple = version
                if version_simple.startswith('=='):
                    version_simple = version_simple[2:]

                version_major = version_simple
                j = version_major.find('.')
                if j>0:
                    version_major = version_major[:j]

            kwargs_copy['version_pip'] = version_pip
            kwargs_copy['version_simple'] = version_simple
            kwargs_copy['version_major'] = version_major

        ##############################################################################
        if detect and not skip_detect:
            # Attempt to detect tool

            r = self.detect_existing_tool(ctx, **kwargs_copy)

            # Fail if return error > 0 and return error !=16
            # If want to fail on error 16, add "r, fail16=True")
            if self.cm.catch_error(r): return r
            if r['return'] == 0:
                result = r
                success = True

            else:
                x = ''
                if version:
                    x += f' with version "{version}"'
                if cache_params:
                    if x != '': x += ' and'
                    x += f' with cache params "{cache_params}"'

                err = r['error'] + x

                if con:
                    print ('')
                    print (f'{space}WARNING: {err} !')

        ##############################################################################
        if upgrade_requested and success:
            # Upgrade the detected tool through its channel and detect it again
            r = self.upgrade_tool(ctx, result, **kwargs_copy)
            if self.cm.catch_error(r): return r

            result = r

        elif upgrade_requested and install and not skip_install:
            # Not installed: release downloads get the newest release instead of the pinned default
            r = self.prepare_upgrade_version(ctx, kwargs_copy)
            if self.cm.catch_error(r): return r

            if r.get('version'):
                version = r['version']

        ##############################################################################
        if not success and install and not skip_install:
            # The hardware this version needs (the tool's "hardware" rules), before anything is downloaded
            r = self.check_hardware(ctx, 'install', kwargs_copy)
            if self.cm.catch_error(r): return r

            # Enough disk space for the install? (the tool's _desc_sizes.yaml, the configured minimum)
            r = self.check_disk_space(ctx, 'install', kwargs_copy)
            if self.cm.catch_error(r): return r

            # A range or a pattern (">=3.27"): one version in it is installed - the one cMeta knows when it is in
            # the range, else the newest listed in it; the entry then records that version (2026-12-06)
            version_range = None
            if upgrade.is_version_range(version) and not upgrade_requested:
                chosen, where = self.version_in_range(ctx, kwargs_copy['tool_read'], kwargs_copy, version)
                if chosen:
                    if con:
                        print ('')
                        print (f'{space}INFO: version "{version}" of "{kwargs_copy["tool_read"].get("artifact_print_name") or name}": '
                               f'{chosen} is installed ({where})')
                    version_range = {'from': version, 'to': chosen}
                    version = chosen
                    kwargs_copy['version'] = chosen
                    kwargs_copy.update(upgrade.split_version(chosen))
                    # the tool's install_uses read the request's own words ({{params.version}}: the venv task of
                    # tool/python) - they install the version chosen too, not the range (2026-12-07: ">=3.12" chose
                    # 3.14.10 within the tool's latest_limits, the venv task got the range and uv made 3.15.2:
                    # "version 3.14.10 not found" at the first run in a new home, the second run took that venv)
                    upgrade.use_version_in_words(ctx, version_range['from'], chosen)

            # Attempt to install tool

            r = self.install_tool(ctx, result, **kwargs_copy)

            # A version chosen by a word ("known", "latest") that could not be installed: the other one, once,
            # with a warning; the entry then records the version obtained (a version the request named fails)
            version_fallback = None
            if r['return'] > 0 or r.get('failed', False):
                other = self.fallback_version(ctx, kwargs_copy, r.get('error'))
                if other:
                    version_fallback = {'from': version, 'to': other, 'why': r.get('error') or 'the install failed'}
                    upgrade.use_version_in_words(ctx, version, other)
                    version = other
                    kwargs_copy['version'] = other
                    kwargs_copy.update(upgrade.split_version(other))

                    # that version installed before, in an entry of its own: its installation detected again, not a
                    # new download and one more copy on every run (FastFlowLM, 2026-11-29: "latest" was a release the
                    # tool could not install, and 1.0.7 went into a new entry at each run)
                    reused = upgrade.cached_installation(self, ctx, kwargs_copy, other)
                    if reused:
                        if con:
                            print (f'{space}INFO: version {other} is installed in the cache already - {reused}')
                        r = {'return': 0, 'found_path': reused}
                    else:
                        r = self.install_tool(ctx, result, **kwargs_copy)

            if not ignore_install_errors and self.cm.catch_error(r): return r

            # An install a quiet run did not start (administrator rights on Windows): the reason goes into the error
            if r.get('refused'):
                install_refused = r.get('warning')

            # A custom installation that declined (16) and nothing installed after it: its words go into the error
            if r['return'] == 16 and r.get('error'):
                install_declined = r['error']

            _update_params = r.get('_update_params')
            if (version_fallback or version_range) and r['return'] == 0 and not r.get('failed', False):
                _update_params = dict(_update_params or {}, version = version)

            # A custom install may report the space it took at its peak (archive + unpacked tree)
            if r.get('peak_gb') is not None:
                kwargs_copy['_disk_peak_gb'] = r['peak_gb']

            if r['return'] == 0 or ignore_install_errors:
                if ignore_install_errors or not r.get('failed', False):
                    found_path = r.get('found_path')
                    found_paths = r.get('found_paths')

                    if found_path:
                        kwargs_copy['tool_path'] = found_path
                    if found_paths:
                        kwargs_copy['paths'] = found_paths

                    r = self.detect_existing_tool(ctx, **kwargs_copy)
                    if self.cm.catch_error(r): return r

                    if r['return'] == 0:
                        result = r
                        success = True

                        if _update_params:
                            _result_update_params = result.setdefault('_update_params', {})
                            _result_update_params = self.cm.utils.common.deep_merge(_result_update_params, _update_params, append_lists=True)

                        if version_fallback:
                            result['version_fallback'] = version_fallback

                    elif version and r.get('other_versions'):
                        # The installation ran and the tool is there at another version: the way it is installed
                        # here does not offer the one asked (a distribution's package, an older winget or brew)
                        install_gave = r['other_versions']

            xerror = r.get('error')
            xwarning = r.get('warning')

            if xwarning:
                if warning:
                    warning += '\n\n'
                warning += xwarning

            if xerror and con:
                print ('')
                print (f'{space}INSTALL WARNING: {xerror} !')
            if verbose and xwarning:
                print (f'\n{space}Extra install warning:\n\n{xwarning} !')




        ##############################################################################
        if not success and build and not skip_build:
            # The hardware this version needs, then enough disk space for the build?
            r = self.check_hardware(ctx, 'build', kwargs_copy)
            if self.cm.catch_error(r): return r

            r = self.check_disk_space(ctx, 'build', kwargs_copy)
            if self.cm.catch_error(r): return r

            # Attempt to build tool

            r = self.build_tool(ctx, result, **kwargs_copy)
            if not ignore_build_errors and self.cm.catch_error(r): return r

            _update_params = r.get('_update_params')

            if r['return'] == 0 or ignore_install_errors:
                if ignore_install_errors or not r.get('failed', False):
                    found_path = r.get('found_path')
                    found_paths = r.get('found_paths')

                    if found_path:
                        kwargs_copy['tool_path'] = found_path
                    if found_paths:
                        kwargs_copy['paths'] = found_paths

                    r = self.detect_existing_tool(ctx, **kwargs_copy)
                    if self.cm.catch_error(r): return r

                    if r['return'] == 0:
                        result = r

                        success = True

                        if _update_params:
                            _result_update_params = result.setdefault('_update_params', {})
                            _result_update_params = self.cm.utils.common.deep_merge(_result_update_params, _update_params, append_lists=True)

            xerror = r.get('error')
            xwarning = r.get('warning')
            
            if xwarning:
                warning += xwarning

            if xerror and con:
                print ('')
                print (f'{space}BUILD WARNING: {xerror} !')
            if verbose and xwarning:
                print (f'\n{space}Extra build warning:\n\n{xwarning} !')

        ##############################################################################
        if not success:
            if con:
                helper_text = desc.get('install_help_text', '')

                if not helper_text:
                    helper = desc.get('install_help', {})
                    key = uname if uname in helper else 'linux'
                    helper_text = helper.get(key)

                if helper_text:
                    print ('')
                    print ('='*80)
                    print (helper_text)
                    print ('='*80)

            x = f' with version "{version}"' if version else ''
            _with = kwargs.get('with',{})
            if _with:
                if x != '': x += ' and'
                x += f' with params "{_with}"'

            extra = {}
            if warning:
                extra['warning'] = warning

            why = install_refused
            if not why and install_gave:
                why = f'version {version} not available from its installation here (it gave {", ".join(install_gave)})'
            if not why and install_declined:
                why = install_declined

            # Normally, should not be 16 here and not 16 since setup task failed at this stage
            return self.cm.error(f'failed to setup tool "{artifact_print_name}"{x} in "{__file__}"' +
                                 (f': {why}' if why else ''), 32, extra = extra)

        ##############################################################################
        if upgrade_requested and 'last_upgrade' not in result:
            # --upgrade of a tool that was not installed: record the fresh install
            result['last_upgrade'] = {'from': None,
                                      'to': result.get('version'),
                                      'path': result.get('path'),
                                      'changed': True,
                                      'installed': True,
                                      'timestamp': upgrade.now_iso()}

            if con:
                print ('')
                print (f'{space}UPGRADE: "{artifact_print_name}" was not installed - installed {result.get("version")} ({result.get("path")})')

        ##############################################################################
        # Add cache path if in cache
        in_cache = ctx_tasks['run_control'].get('cache', False)
        if in_cache:
            path_cmeta_cache = os.getcwd()
            result['path_cmeta_cache'] = path_cmeta_cache
            result['qpath_cmeta_cache'] = self.cm.utils.files.quote_path(path_cmeta_cache)

        # What this install or build took on disk (learning for _desc_sizes.yaml: "cx tool setup <tool> --sizes")
        method = kwargs_copy.get('_disk_method')
        if method:
            r = self.record_disk_size(ctx, result, method, kwargs_copy)
            if self.cm.catch_error(r): return r

        ##############################################################################
        # Check path to tool
        tool_path = result.get('path')

        if not tool_path:
            tool_path = kwargs.get('tool_path')

        if tool_path:
            tool_path = os.path.normpath(tool_path)
            _update_params = result.setdefault('_update_params',{})
            if 'tool_path' not in _update_params:
                _update_params['tool_path'] = tool_path

        if warning:
            result['warning'] = warning

        # The word the version came from ("known", "latest") and the version it became, for the record
        if kwargs_copy.get('version_word'):
            result['version_resolved'] = {'word': kwargs_copy['version_word'], 'version': version}

        # ... and, when it followed the tool it is set up through, the version obtained (the cache entry records it)
        if followed:
            result.setdefault('version_fallback', {'from': followed['from'], 'to': followed['to'],
                                                   'why': f'{followed["through"]}: {followed["why"]}'.rstrip(': ')})
            result.setdefault('_update_params', {}).setdefault('version', version)

        if skip_cache_version_check:
            result['skip_cache_version_check'] = True

        constraints = cmeta.get('constraints')
        if constraints:
            result['constraints'] = constraints

        return result


    ############################################################
    def finish_dynamic_result(self,
                              ctx: dict,
                              result: dict = {},
                              params: dict = {},
    ):
        """
        Mostly used to update storage_key
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TASK setup finish_dynamic_result")

        _result = {'return':0}

        name = params.get('name')
        tool_tags = params.get('tool_tags')
        tool_api_ver = params.get('tool_api_ver')

        r = self.read_tool(
            ctx = ctx,
            name = name,
            tool_tags = tool_tags,
            tool_api_ver = tool_api_ver,
            params = params,
        )
        if self.cm.catch_error(r, fail16=True): 
            r['return'] = 1
            return r

        tool_api_code = r['tool_api_code']
        tool_api_code2 = r.get('tool_api_code2')
        desc = r.get('desc') or {}

        # The features of a reused result are completed from the tool's current _desc.yaml: a key the
        # meta gained after the entry was cached (a compiler flag, for example) is there on every use,
        # without --update; what was detected keeps its value, and the cache entry is not written
        added = common.layer_desc_features(desc, result, ctx['tasks']['global']['host']['os']['uname'],
                                           self.cm.utils.common.deep_merge)
        if added:
            _result['result'] = result

            if self.cm.debug:
                self.logger.debug(f'task setup: features of "{name}" completed from its _desc.yaml: {added}')

            if ctx['control'].get('con', False) and ctx['control'].get('verbose', False):
                space = '  ' * ctx['tasks'].setdefault('nested_call', 0)
                print (f'{space}INFO: features of "{name}" completed from its current _desc.yaml: {", ".join(added)}')

        if hasattr(tool_api_code, 'finish_dynamic_result') and callable(getattr(tool_api_code, 'finish_dynamic_result')):
            r = tool_api_code.finish_dynamic_result(
                 ctx,
                 result,
                 params,
            )
            if self.cm.catch_error(r): return r

            if 'result' in r:
                result = r['result']
                _result['result'] = result

        # The hook of a package's own tool under a generic one (tool/pip-vllm under tool/pip), after the generic one's,
        # as init2 and check_params2: what it exports for the steps that follow, also when the entry is reused
        if tool_api_code2 and hasattr(tool_api_code2, 'finish_dynamic_result') and callable(getattr(tool_api_code2, 'finish_dynamic_result')):
            r = tool_api_code2.finish_dynamic_result(ctx, result, params)
            if self.cm.catch_error(r): return r

            if 'result' in r:
                result = r['result']
                _result['result'] = result

        if params.get('add_tool_path_to_env', False) or params.get('force_add_tool_path_to_env', False):
            path_bin = result.get('path_bin')
            if path_bin and os.path.isdir(path_bin):
                _aggregate = result.setdefault('_aggregate', {})
                _aggregate_env = _aggregate.setdefault('env', {})
                _aggregate_env_path = _aggregate_env.setdefault('+PATH', [])
                if path_bin not in _aggregate_env_path or params.get('force_add_tool_path_to_env', False):
                    _aggregate_env_path.insert(0, path_bin)

                _result['result'] = result

        return _result


