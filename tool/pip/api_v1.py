"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import re

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_pyvenv import resolution_date


def wheel_line(version, kind):
    """
    The wheel line in the local tag of an installed torch: "130" for 2.14.1+cu130 (kind "cu"), "7.2" for
    2.14.1+rocm7.2 (kind "rocm" - PyTorch's own index; AMD's builds, +rocm10.1.0, are another source and
    give None). None for any other build: a CPU wheel (+cpu, or no tag), a source build (+git0d62256).
    """
    tag = str(version or '').partition('+')[2]
    m = re.fullmatch(r'cu(\d+)', tag) if kind == 'cu' else re.fullmatch(r'rocm(\d+\.\d+)', tag) if kind == 'rocm' else None
    return m.group(1) if m else None


def version_key(text):
    """A version as numbers, for an order ("10.0" after "7.14" after "7.2")."""
    return [int(x) for x in re.findall(r'\d+', str(text))]


def rocm_wheels(page, package, tags = None):
    """
    The ROCm wheels of a package a page of PyTorch's index lists (download.pytorch.org/whl/<package>/ lists the
    wheels of every line) -> {line: [versions]}, the lines and the versions newest first. tags: (python, abi,
    machine) - only the wheels this Python on this machine can take ('cp314', 'cp314t', 'x86_64'); None: all.
    """
    name = re.escape(package.replace('-', '_'))
    out = {}
    for version, line, python, abi, where in re.findall(
            r'%s-([0-9][0-9A-Za-z.]*)\+rocm([0-9]+(?:\.[0-9]+)*)-(cp[0-9]+)-([a-z0-9_]+)-([a-z0-9_]+)\.whl' % name, page):
        if tags and (python != tags[0] or abi != tags[1] or not re.fullmatch(r'(many)?linux[0-9_]*_%s' % re.escape(tags[2]), where)):
            continue
        out.setdefault(line, set()).add(version)
    return {line: sorted(out[line], key = version_key, reverse = True) for line in sorted(out, key = version_key, reverse = True)}


INDEX_PAGES = {}                     # the pages of an index read in this process: one request a package


def index_page(url):
    """The text of a page of a wheel index (kept for the process), or raises OSError."""
    if url not in INDEX_PAGES:
        import urllib.request
        request = urllib.request.Request(url, headers = {'User-Agent': 'cmeta-tool-pip'})
        with urllib.request.urlopen(request, timeout = 60) as f:
            INDEX_PAGES[url] = f.read().decode('utf-8', 'replace')
    return INDEX_PAGES[url]


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def customize_code(self,
                       ctx: dict,
                       params: dict = {},
    ):
        # Just check for extra code and base
        _with = params.get('with', {})

        package = _with.get('package')
        if not package:
            package = params.get('arg3')

        r = {'return':0, 'artifacts':[]}
        if package:
            sub_tool = f'pip-{package}'

            ii = {
              'category':self.cmeta['category'],
              'command':'find',
              'arg1':sub_tool,
            }

            r = self.cm.access(ii)
            if self.cm.catch_error(r): return r

            if r['return'] == 16:
                r['artifacts'] = []

        return r

    ############################################################
    def init(self,
             ctx: dict,
             params: dict = {},
    ):
        """
        Mostly used to update storage_key
        We need to check package before further key expansions from desc
        """

        if self.cm.debug:
            self.logger.debug("RUNNING TOOL pip api_v1 init")

        result = {'return':0}

        _with = params.setdefault('with', {})

        # Check _with parameters (others are checked in "setup" task)
        r = self.cm.check_params(_with, [
                'arg3', 
                'package', 
                'extras', 
                'variations',
                'file', 
                'url', 
                'url_tag',
                'flags', 
                'post_flags',
                'skip_force_reinstall',
                'exclude_newer',
            ], __name__)
        if self.cm.catch_error(r): return r

        # --with.exclude_newer: a day or the word "release" - said here, also when nothing has to be installed
        if _with.get('exclude_newer') not in (None, '', False):
            word = str(_with['exclude_newer']).strip()
            if word.lower() != 'release' and not re.fullmatch(r'\d{4}-\d{2}-\d{2}([T ].*)?', word):
                return self.cm.error(f'--with.exclude_newer: a day (YYYY-MM-DD) or the word "release" (got "{word}")')

        package = _with.get('package')
        if not package:
            package = params.get('arg3')
            if package:
                _with['package'] = params.pop('arg3')

        if not package:
            return self.cm.error(f'"package" is not defined @ "init" ({__file__})')

        extras = _with.get('extras')
        if not extras:
            extras = params.get('arg4')
            if extras:
                _with['extras'] = params.pop('extras')

        extras = _with.get('extras')
        if extras and type(extras) == str:
            _with['extras'] = [item.strip().lower() for item in extras.split(",")]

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
            self.logger.debug("RUNNING TOOL pip api_v1 check_params")

        result = {'return':0}

        return result

    ############################################################
    def customize_install_cmd(self,
                              ctx: dict,
                              install_cmd: str = None,
                              params: dict = {},
                              env: dict = {},
                              timeout: int = None,
                              uninstall_cmd: str = None,
                              *misc: dict,
    ):
        """
        """

        quiet = params.get('control', {}).get('quiet', False)

        result = {'return':0}

        _control = params.get('control', {})
        _with = params.get('with', {})

        force_update = _control.get('clean', False) or _control.get('update', False) or _control.get('new', False)

        flags = _with.get('flags')

        extras = _with.get('extras')
        package_file = _with.get('file')
        package_url = _with.get('url')
        package_url_tag = _with.get('url_tag') # to assemble url[extras]@version

        version = params.get('version')
        version_pip = params.get('version_pip')
        version_simple = params.get('version_simple')

        custom_version = ''
        if package_file:
            custom_package = '{{params.with.file}}'
            # version is ignored here

        elif package_url:
            custom_package = '{{params.with.url}}'

            # version is ignored here
            if package_url_tag:
                custom_package += '@' + package_url_tag
        else:
            custom_package = '{{params.with.package}}'
            if version_pip:
                custom_version = f'"{version_pip}"' # We need "" to prepare install cmd potentially with special characters such as <, >, etc

        if extras:
            x = ','.join(extras)
            custom_package += f'[{x}]'

        custom_package += custom_version

        install_cmd = install_cmd.replace('{{custom_package}}', custom_package)

        # --with.exclude_newer=<YYYY-MM-DD | release>: the package's dependencies as they were on that day (pip's
        # --uploaded-prior-to, pip 26.0 and later - asked of this pip's own help); "release": the day after the
        # pinned version was uploaded to PyPI
        if _with.get('exclude_newer'):
            try:
                day = resolution_date(_with['exclude_newer'], _with.get('package'), version_simple)
            except ValueError as e:
                return self.cm.error(str(e))
            if day:
                from task_c36be4b9314a45e0.api.ctask import supported_options
                python = ((ctx.get('tasks') or {}).get('global') or {}).get('python', {}).get('path')
                if not python or not supported_options(python, ['-m', 'pip', 'install', '--help'], ['--uploaded-prior-to']):
                    return self.cm.error(f'--with.exclude_newer={_with["exclude_newer"]}: the pip of this Python ({python}) has no '
                                         f'--uploaded-prior-to (pip 26.0 and later): upgrade it there (python -m pip install -U pip), '
                                         f'or drop the option')
                flags = ((flags or '') + f' --uploaded-prior-to={day}T00:00:00Z').strip()
                _with['flags'] = flags
                result['resolution_date'] = day

        # Check force update
        if force_update:
#            if not flags:
#                flags = ''
#
#            if not _with.get('skip_force_reinstall', False) and '--force-reinstall' not in flags:
#                if flags != '': flags += ' '
#                flags += '--force-reinstall'
#
#            # To avoid reinstalling sub-deps that may be in workflow separately
#            if '--no-deps' not in flags:
#                if flags != '': flags += ' '
#                flags +='--no-deps'
#
#            _with['flags'] = flags.strip()   

            if package_file or package_url:
                if not flags:
                    flags = ''
    
                # To avoid reinstalling sub-deps that may be in workflow separately
                if '-U' not in flags:
                    if flags != '': flags += ' '
                    flags +='-U'
    
                _with['flags'] = flags.strip()   
            else:    
                uninstall_cmd = uninstall_cmd.replace('{{custom_package}}', custom_package)

                if quiet:
                    uninstall_cmd += ' -y'

                result['uninstall_cmd'] = uninstall_cmd
                result['run_uninstall_cmd'] = True

        result['install_cmd'] = install_cmd

        return result

    ############################################################
    def customize_tool_cache_artifact(self,
                                      ctx,
                                      result,
                                      params,
                                      cache_tags,
                                      cache_params,
                                      cache_features,
                                      cache_meta,
        ):

        if self.cm.debug:
            self.logger.debug("RUNNING TASK tool python customize_tool_cache_artifact")

        _with = params.get('with', {})
#        if _with:
#            cache_params_with = cache_params.setdefault('with',{})
#            cache_params_with.update(_with)

        package = _with['package']

        cache_extra_alias = result['cache_extra_alias']
        cache_extra_alias += self.cache_sep + package
        result['cache_extra_alias'] = cache_extra_alias

        # We need to move @version from cache_params (if present)
        # to cache_features since we can install only 1 pip package with the same version!
        if '@version' in cache_params:
            ver = cache_params.pop('@version')
            if '@version' not in cache_features:
                cache_features['@version'] = ver

        return {'return':0}

    ############################################################
    def _installed_version(self,
                           ctx: dict,
                           package: str,
    ):
        """
        The version of a package in the Python of this request ("2.14.1+cu130"), or None: not installed,
        or no Python set up yet. Asked from the interpreter itself (importlib.metadata), which costs a
        Python start and no pip.
        """
        python = (ctx['tasks']['global'].get('python') or {}).get('path')
        if not python or not os.path.isfile(python):
            return None

        cmd = f'{self.cm.q(python)} -c "import importlib.metadata as m; print(m.version(\'{package}\'))"'
        r = self.cm.utils.sys.run(cmd, capture_output = True, fail_on_error = False, logger = self.logger)
        if r.get('return', 0) > 0 or r.get('returncode') != 0:
            return None

        lines = (r.get('stdout') or '').strip().splitlines()
        return lines[-1].strip() if lines else None

    ############################################################
    def _line_of_installed_torch(self,
                                 ctx: dict,
                                 params: dict,
                                 kind: str,          # cu | rocm
    ):
        """
        The wheel line (CUDA: "130", ROCm: "7.2") a request that names none is to take from the torch that
        is already in its Python, with that torch's version; (None, version or None) when it has no say.

        The packages built against torch (torchvision, torchaudio, ...) come from the index of the torch
        that is there. A request for torch itself keeps the line of the installed torch when that torch
        is what the request asks for (the same version, or no version at all): only a request for another
        version is a request to replace it, and takes the line of the machine as before.
        """
        installed = self._installed_version(ctx, 'torch')
        line = wheel_line(installed, kind)
        if not line:
            return None, installed

        if (params.get('with') or {}).get('package') == 'torch':
            wanted = params.get('version')
            if wanted:
                public = installed.partition('+')[0]
                try:
                    same = self.cm.utils.common.matches_query({'version': public}, {'@version': str(wanted)},
                                                              match_version_func = self.cm.repos.match_version_func)
                except Exception:
                    same = str(wanted).lstrip('=') == public
                if not same:
                    return None, installed

        return line, installed

    ############################################################
    def _python_tags(self, ctx):
        """The tags of the wheels the Python of this request takes: ('cp314', 'cp314' or 'cp314t', 'x86_64'), asked
        of the interpreter itself; None when no Python is set up yet."""
        python = (ctx['tasks']['global'].get('python') or {}).get('path')
        if not python or not os.path.isfile(python):
            return None
        code = ("import sys, sysconfig, platform; v = sys.version_info; "
                "print('cp' + str(v[0]) + str(v[1]), 1 if sysconfig.get_config_var('Py_GIL_DISABLED') else 0, platform.machine())")
        r = self.cm.utils.sys.run(f'{self.cm.q(python)} -c "{code}"', capture_output = True, fail_on_error = False, logger = self.logger)
        words = ((r.get('stdout') or '').strip().splitlines() or [''])[-1].split()
        if r.get('return', 0) > 0 or r.get('returncode') != 0 or len(words) != 3:
            return None
        return words[0], words[0] + ('t' if words[1] == '1' else ''), words[2].lower()

    ############################################################
    def _pytorch_rocm_line(self,
                           ctx: dict,
                           params: dict,
                           machine_rocm: str,    # the ROCm of the machine, as the rocm target reads it ('0': none)
                           lines: list,          # the lines a caller allows (rocm_vers), or None: every line
                           base: str,            # PyTorch's index: https://download.pytorch.org/whl/<url_extra>
    ):
        """
        The line of PyTorch's ROCm wheels (7.2, 7.14, 10.0 ...) for a request that names none, read from PyTorch's
        index - its page of the package lists every wheel of every line: the lines that have the package (the
        version asked) for this Python on this machine; of them the newest not newer than the machine's ROCm (as
        before), else the newest - PyTorch's ROCm wheels carry their own ROCm runtime and need the kernel's driver
        alone. -> {'return': 0, 'line', 'note'}; an error when no line has such a wheel, never another index.

        Until 2026-12-07 a fixed list of lines (7.2 ... 6.3) was compared with the machine's ROCm: a machine whose
        number was older than every line (a distribution's rocm-smi 6.1.2 on an Instinct MI300X node) added no index,
        and pip took PyPI's torch for CUDA without a word; and a torch the list's lines lacked (2.15.0: rocm10.0 and
        rocm7.14 only) could not be had.
        """
        package = str((params.get('with') or {}).get('package') or 'torch').lower().replace('_', '-')
        url = f'{base}{package}/'
        try:
            page = index_page(url)
        except (OSError, ValueError) as e:
            return self.cm.error(f'PyTorch\'s index could not be read ({url}: {e}): name the ROCm line '
                                 f'(--use.pip-{package}.with.ver=<line>) or a wheel index of one\'s own (--with.post_flags="--index-url ...")')

        tags = self._python_tags(ctx)
        found = rocm_wheels(page, package, tags)
        if lines:
            found = {line: v for line, v in found.items() if line in [str(x) for x in lines]}

        wanted = params.get('version')
        if wanted:
            def asked(version):
                try:
                    return self.cm.utils.common.matches_query({'version': version}, {'@version': str(wanted)},
                                                              match_version_func = self.cm.repos.match_version_func)
                except Exception:
                    return str(wanted).lstrip('=') == version
            found = {line: [v for v in versions if asked(v)] for line, versions in found.items()}
            found = {line: v for line, v in found.items() if v}

        python = f'{tags[1]} on {tags[2]}' if tags else 'any Python'
        if not found:
            every = sorted(rocm_wheels(page, package), key = version_key, reverse = True)
            return self.cm.error(f'PyTorch\'s index has no {package}{" " + str(wanted) if wanted else ""} for ROCm for {python} '
                                 f'(its ROCm lines of {package}: {", ".join(every[:8]) or "none"}; {url}): name a line '
                                 f'(--use.pip-{package}.with.ver=<line>), another version, or AMD\'s builds (--use.pip-{package}.with.rocm_source=amd)')

        newest = list(found)[0]
        below = [line for line in found if str(machine_rocm or '0') != '0' and version_key(line) <= version_key(machine_rocm)]
        if below:
            line = below[0]
            note = f'the newest line of {package} for {python} not newer than this machine\'s ROCm {machine_rocm}'
        else:
            line = newest
            note = (f'the newest line of {package} for {python}' + (f' - this machine\'s ROCm {machine_rocm} is older than every line that has it; '
                    f'the wheels carry their own ROCm runtime and need the kernel\'s driver alone' if str(machine_rocm or '0') != '0' else ''))
        return {'return': 0, 'line': line, 'note': f'rocm{line} ({package} {found[line][0]} there): {note} '
                                                   f'(lines with it: {", ".join(found)}; --use.pip-{package}.with.ver=<line> names another)'}

    ############################################################
    def _common_compute_init(self,
            ctx: dict,
            params: dict,
            skip_extras: bool = False,
            cuda_url_prefix: str = 'https://download.pytorch.org/whl/{url_extra}cu',
            cuda_vers: list = ['13.2', '13.0', '12.9', '12.8', '12.6', '12.4', '12.1', '11.8'],
            rocm_url_prefix: str = 'https://download.pytorch.org/whl/{url_extra}rocm',
            rocm_vers: list = None,          # the ROCm lines allowed (None: every line PyTorch's index has)
            xpu_url_prefix: str = 'https://download.pytorch.org/whl/{url_extra}xpu',
    ):
        """
        """

        _with = params.get('with', {})

        flags = _with.get('flags')
        if not flags: flags = ''

        url_extra = _with.get('url_extra')
        if not url_extra: url_extra = ''

        post_flags = _with.get('post_flags')
        if not post_flags: post_flags = ''

        extras = _with.setdefault('extras', [])

        # We need variations to differentiate different installations with different features (cpu, gpu ...)
        variations = _with.setdefault('variations', {})
        variations_compute = variations.setdefault('compute', [])

        result = {'return':0}

        # Check target compute: the run's target, as a program sets it up before its tools; a setup of the tool alone
        # (cx tool setup pip --with.package=torch --with.compute=xpu) runs the target task first - with --with.compute,
        # else cpu - where it failed with KeyError 'target' before (2026-11-25)
        if 'target' not in ctx['tasks']['global']:
            c = ctx['control']
            r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'target,94decb2ddd28441f',
                                'compute': _with.get('compute') or 'cpu', 'ctx': ctx, 'con': c.get('con', False),
                                'quiet': c.get('quiet', False), 'verbose': c.get('verbose', False)})
            if r.get('return', 1) > 0:
                return r
            if 'target' not in ctx['tasks']['global']:
                return self.cm.error('the target task gave this run no compute (task::target)')
        target = ctx['tasks']['global']['target']

        compute = target['compute']

        ver = _with.get('ver')

        ###########################################################################################
        # Set CUDA if in compute

        if 'cuda' in compute:

            if not skip_extras and 'cuda' not in extras:
                extras.append('cuda')

            if 'cuda' not in variations_compute:
                variations_compute.append('cuda')

            # Check CUDA wheel
            if '--index-url ' not in post_flags:
                compute_features = target['features']['cuda']

                if not ver:
                    ver = compute_features.get('ver')
                if ver:
                    found = True
                else:
                    cuda_version = compute_features['versions']['cuda version']

                    found = False
                    ver_lists = cuda_vers

                    for ver in ver_lists:
                        r = self.cm.utils.common.compare_versions(cuda_version, ver)
                        if r['return'] == 0 and (r['comparison'] == '>' or r['comparison'] == '='):
                            found = True
                            break

                    # No CUDA line was named (with.ver, an index, the target): the torch that is already in
                    # this Python decides, when it has a say (_line_of_installed_torch). Until 0.45.0 the
                    # newest line of the machine was taken whatever was installed: a quiet run replaced
                    # torch 2.14.1+cu130 by 2.14.1+cu132 and gave a cu130 torch a cu132 torchvision.
                    line, installed = self._line_of_installed_torch(ctx, params, 'cu')
                    if line:
                        if (not found or line != ver.replace('.','')) and ctx['control'].get('con', False):
                            package = _with.get('package')
                            print ('')
                            print (f'INFO: torch {installed} is in this Python: {package} keeps its CUDA line cu{line} '
                                   f'(--use.pip-{package}.with.ver=<CUDA version> names another)')
                        ver = line
                        found = True

                if found:
                    if post_flags != '': post_flags += ' '
                    ver = ver.replace('.','')

                    variations_compute.append(f'cu{ver}')

                    post_flags += f'--index-url {cuda_url_prefix}{ver}'.replace('{url_extra}', url_extra)


        elif 'rocm' in compute:
            if not skip_extras and 'rocm' not in extras:
                extras.append('rocm')

            if 'rocm' not in variations_compute:
                variations_compute.append('rocm')
                
            # Check ROCm wheel
            if '--index-url ' not in post_flags:
                compute_features = target['features']['rocm']
                versions = compute_features.get('versions', {})

                # The ROCm version itself (amd-smi, rocm-sdk, /opt/rocm/.info: tool/rocm), else what
                # rocm-smi's library says (the only number older detections had)
                rocm_version = compute_features.get('rocm_version') or versions.get('rocm') or versions.get('rocm-smi-lib version') or '0'

                # The GPU family from the kernel (gfx942, gfx1152), when the target knows it
                gfx = (compute_features.get('gfx') or [None])[0]

                # Two sources of wheels: PyTorch's own index per ROCm line (rocm7.2 ...), whose kernels
                # cover the GPU families below (read from the rocBLAS library of the 2.14.1+rocm7.2
                # wheel on 2026-10-08; a wheel for ROCm 7.2 runs on a machine with ROCm 10.1: it carries
                # its own runtime), and AMD's index of its Python distribution of ROCm (TheRock), with
                # torch built against each ROCm 10 release for each GPU family as an extra
                # (torch[device-gfx1152]: the way for a GPU whose family PyTorch's wheels lack).
                # --with.rocm_source=pytorch|amd|auto; auto takes AMD's index only for a GPU family
                # PyTorch's wheels do not carry (--with.rocm_channel=stable|nightly|rc|dev picks AMD's
                # channel). AMD's index may lag on torchvision (see tool/pip-torchvision).
                pytorch_wheel_gfx = {'gfx908', 'gfx90a', 'gfx942', 'gfx950', 'gfx1030', 'gfx1100', 'gfx1101', 'gfx1102',
                                     'gfx1150', 'gfx1151', 'gfx1200', 'gfx1201'}
                source = str(_with.get('rocm_source') or 'auto').lower()
                channel = str(_with.get('rocm_channel') or 'stable').lower()
                amd = source == 'amd' or (source == 'auto' and gfx and gfx not in pytorch_wheel_gfx)

                if amd:
                    if not gfx:
                        return self.cm.error('the GPU family (gfx...) is not known: AMD\'s index needs it for torch[device-<gfx>] (the rocm target reads it from /sys/class/kfd)')
                    extra = f'device-{gfx}'
                    if extra not in extras:
                        extras.append(extra)
                    variations_compute.append(f'rocm-amd-{channel}-{gfx}')
                    if post_flags != '': post_flags += ' '
                    post_flags += f'--index-url https://{channel}.repo.amd.com/rocm/whl-next/'
                else:
                    if not ver:
                        ver = compute_features.get('ver')
                    if ver:
                        found = True
                    else:
                        # As for CUDA: no ROCm line was named, so the torch already in this Python decides; else
                        # the line is read from PyTorch's index (_pytorch_rocm_line) - never no index at all, which
                        # gave PyPI's torch for CUDA on a ROCm machine (2026-12-07)
                        line, installed = self._line_of_installed_torch(ctx, params, 'rocm')
                        package = _with.get('package')
                        if line:
                            if ctx['control'].get('con', False):
                                print ('')
                                print (f'INFO: torch {installed} is in this Python: {package} keeps its ROCm line rocm{line} '
                                       f'(--use.pip-{package}.with.ver=<ROCm version> names another)')
                            ver = line
                        else:
                            # --with.rocm_lines=10.0,7.2: the lines a run may take (by default every line)
                            allowed = _with.get('rocm_lines') or rocm_vers
                            if isinstance(allowed, str):
                                allowed = [x.strip() for x in allowed.split(',') if x.strip()]
                            prefix = rocm_url_prefix.replace('{url_extra}', url_extra)
                            r = self._pytorch_rocm_line(ctx, params, str(rocm_version), allowed,
                                                        prefix[:-len('rocm')] if prefix.endswith('rocm') else prefix.rsplit('/', 1)[0] + '/')
                            if r['return'] > 0:
                                return r
                            ver = r['line']
                            if ctx['control'].get('con', False):
                                print ('')
                                print (f'INFO: {r["note"]}')
                        found = True

                    if found:
                        if post_flags != '': post_flags += ' '
                        variations_compute.append(f'rocm{ver}')
                        post_flags += f'--index-url {rocm_url_prefix}{ver}'.replace('{url_extra}', url_extra)

        elif 'xpu' in compute:
            if not skip_extras and 'xpu' not in extras:
                extras.append('xpu')

            if 'xpu' not in variations_compute:
                variations_compute.append('xpu')
                
            # Check XPU wheel
            if '--index-url ' not in post_flags:
                if post_flags != '': post_flags += ' '
                post_flags += f'--index-url {xpu_url_prefix}'.replace('{url_extra}', url_extra)

        ###########################################################################################
        # Add CPU as default base
        if not skip_extras and 'cpu' not in extras:
            extras.append('cpu')

        if 'cpu' not in variations_compute:
            variations_compute.append('cpu')

        if post_flags:
            _with['post_flags'] = post_flags

        return result


