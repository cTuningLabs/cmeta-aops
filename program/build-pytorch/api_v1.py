"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import os
import shutil
import sys

import re

import yaml

from program_22788f3c30d04e6d.api.cprogram import InitCProgram
from program_22788f3c30d04e6d.api import common_build


def source_version(git_repo):
    """The version of a PyTorch source tree (its version.txt: 2.15.0a0), or None."""
    try:
        with open(os.path.join(git_repo or '', 'version.txt'), encoding = 'utf-8') as f:
            return f.read().strip() or None
    except OSError:
        return None


def kineto_notes(proven, targets, versions):
    """
    Why a build of Kineto may fail on this system, from what it was built with here (proven: the system's entry of
    the part's "proven" in _desc.yaml, target -> {tool: version}; versions: tool -> the version of this build): a
    target it was not built for yet, a tool older than the one it was built with, a tool whose version is not known.
    [] when none.
    """
    notes = []
    for target in targets:
        built = (proven or {}).get(target)
        if not built:
            notes.append(f'it was not built here for {target} yet' + (f' (only for {", ".join(sorted(proven))})' if proven else ''))
            continue
        for tool, need in built.items():
            have = versions.get(tool)
            if not have:
                notes.append(f'the version of {tool} is not known (it was built with {need})')
            elif common_build.version_key(have) < common_build.version_key(need):
                notes.append(f'{tool} {have} is older than the {need} it was built with')
    return notes


class CProgram(InitCProgram):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def customize1(self,
                   ctx: dict,
                   desc: dict = {},
                   **params,
    ):

        _local = ctx['tasks']['local']
        _global = ctx['tasks']['global']

        compute = _global['target']['compute']

        if 'cuda' in compute:
            _local['lang'] = 'cuda'

        # The targets the host compilers are asked for (the compiler steps of _desc.yaml read it): on Linux an xpu
        # build keeps the machine's compiler, and PyTorch finds icpx of oneAPI for its SYCL kernels
        system = _global['host']['os']['uname']
        _local['pytorch_host_compute'] = common_build.host_compute(compute, system)
        if _local['pytorch_host_compute'] != list(compute) and ctx['control'].get('con', False):
            print('')
            print(f'INFO: the host compilers of this build are asked for {",".join(_local["pytorch_host_compute"])}, not '
                  f'{",".join(compute)}: PyTorch builds for an Intel GPU with the compiler of the machine, and compiles its SYCL '
                  f'kernels with icpx of oneAPI, which it finds in the oneAPI environment (--use.compiler-cpp.name=<tool> '
                  f'names another host compiler)')

        return self.toolkits_of_targets(ctx, compute, params.get('params') or {})

    ############################################################
    def toolkits_of_targets(self,
                            ctx: dict,
                            compute: list,
                            run_params: dict,
    ):
        """
        After the targets are known and before the compiler is set up: the release of a vendor's toolkit this
        version of PyTorch is built with, where _desc.yaml declares it (toolkits: <target>: <tool>; xpu and
        oneapi today - Intel names one release of oneAPI per PyTorch release; all: what every build needs - the
        CMake its CMakeLists.txt asks for).

        When the request names no version of the tool, the declared one is asked for THIS run (a pin of the run,
        as --use.<tool>.version=<it> would be): the tool finds it on the machine or installs it, and the console
        says which and where it comes from. A version the request names is taken as asked, with a line when it is
        outside what the build is known to work with. A PyTorch version no rule names (a branch, a release older
        or newer than the table) asks nothing: the build goes on with what the machine has.
        """
        con = ctx['control'].get('con', False)

        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
            desc = yaml.safe_load(f) or {}
        toolkits, drivers = desc.get('toolkits') or {}, desc.get('drivers') or {}

        checkout = str(run_params.get('checkout') or 'v2.16.0')   # the default of the clone step in _desc.yaml
        built = checkout[1:] if checkout.startswith('v') and checkout[1:2].isdigit() else ''

        def matches(spec, version):
            return self.cm.packages.match_version(spec, version).get('matched', False)

        use = ctx['tasks'].setdefault('use', {})
        for target, tools in toolkits.items():
            # all: what every build of this version needs, whatever its targets (CMake)
            if target != 'all' and target not in compute:
                continue
            for tool, rules in (tools or {}).items():
                asked = str((use.get(tool) or {}).get('version') or '').strip()
                r = common_build.toolkit_request(rules, built, asked, matches)
                rule = r['rule']
                if r['version']:
                    use.setdefault(tool, {})['version'] = r['version']
                    ctx['tasks']['local'].setdefault('pytorch_toolkits', {})[tool] = {'version': r['version'], 'for': built}
                    if con:
                        print('')
                        print(f'INFO: PyTorch {built}' + ('' if target == 'all' else f' for {target}') +
                              f' is built with {tool} {r["version"]} ({rule.get("source") or "declared in the program"})')
                        print(f'      (this run only; --use.{tool}.version=<version> names another one)')
                elif r['outside'] and con:
                    print('')
                    print(f'WARNING: {tool} {asked} is asked for, and PyTorch {built}' +
                          ('' if target == 'all' else f' for {target}') + f' is built with '
                          f'{rule.get("works_with") or rule["version"]}: {rule.get("reason") or rule.get("source") or "declared in the program"}')

        # The driver the vendor names for this version, against the ones the target read on this machine: a line
        # when one is older. The build goes on - the driver matters when the result runs
        system = ctx['tasks']['global']['host']['os']['uname']
        for target, systems in drivers.items():
            if target not in compute:
                continue
            devices = ((ctx['tasks']['global'].get('target--' + target) or {}).get('features') or {}).get('devices') or []
            have = [d['driver_version'] for d in devices if isinstance(d, dict) and d.get('driver_version')]
            rule, older = common_build.drivers_older_than_named((systems or {}).get(system), built, have, matches)
            if older and con:
                print('')
                print(f'WARNING: the {target} driver of this machine ({", ".join(older)}) is older than {rule["min"]}, which its '
                      f'vendor names for PyTorch {built} ({rule.get("source") or "declared in the program"}): the build goes on, '
                      f'the result may not run on the device until the driver is updated')

        return {'return': 0}

    ############################################################
    def plan_clone(self, ctx, desc = {}, **misc):
        """
        The step before the clone: a build of a variation or of named parts (--compile.variation, --compile.components)
        reads one commit of the superproject - cloned shallow, its tag alone (clone-git takes it with --branch; depth is
        part of the clone's identity and folder, so it is a clone of its own beside the full one). Any other build
        clones it whole, as before.
        """
        compile_params = (misc.get('params') or {}).get('compile') or {}
        if compile_params.get('variation') not in (None, '', False) or compile_params.get('components'):
            ctx['tasks']['local']['pytorch_superproject_depth'] = 1
        return {'return': 0}

    ############################################################
    def customize(self,
                  ctx: dict,
                  desc: dict = {},
                  **misc,
    ):
        """
        The first step of the pipeline, before the template sets the compiler up: the host compiler of this build
        where its _desc.yaml declares limits (compiler_limits: <system>: <tool>; Windows and msvc today).

        The machine's compilers are listed, the newest first. When the newest is one a limit excludes, the newest
        one outside the limits becomes the msvc of THIS run (a pin of the run, as --use.msvc.version=<it> would be -
        nothing of the machine changes, every other request keeps the newest), and the console says which and why.
        When the machine has no other, the run stops with the reason and what to install. Nothing is changed when
        the request names its compiler itself (it is taken as asked, with a line when a limit excludes it), when
        the newest compiler is fine, and when the compilers cannot be listed (the build then goes on as before).
        """
        _global = ctx['tasks']['global']
        con = ctx['control'].get('con', False)

        system = _global['host']['os']['uname']
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
            limits = (((yaml.safe_load(f) or {}).get('compiler_limits') or {}).get(system) or {}).get('msvc') or []
        if system != 'windows' or not limits:
            return {'return': 0}

        def matches(spec, version):
            return self.cm.packages.match_version(spec, version).get('matched', False)

        use = ctx['tasks'].setdefault('use', {})

        def same_installation(version):
            # The installation of Visual Studio follows the msvc of the run (both carry cl.exe's version): a step that
            # sets Visual Studio up before msvc - oneAPI for xpu, which asks for no version - would otherwise take the
            # newest installation, and msvc then finds its version taken (2026-11-25: an xpu build stopped at once)
            vs = use.setdefault('microsoft-visual-studio', {})
            if not str(vs.get('version') or '').strip():
                vs['version'] = version

        asked = str((use.get('msvc') or {}).get('version') or '').strip()
        if asked:
            same_installation(asked)
            why = next((str(l.get('reason')) for l in limits if common_build.version_key(asked) != () and
                        re.fullmatch(r'=*[0-9.]+', asked) and matches(str(l['exclude']), asked.lstrip('='))), None)
            if why and con:
                print('')
                print(f'WARNING: MSVC {asked} is asked for, and this build is known not to configure with it: {why}')
            return {'return': 0}

        r = common_build.compiler_outside_limits(common_build.msvc_installed(), limits, matches)
        if r['none_left']:
            version, where, why = r['excluded'][0]
            return self.cm.error(f'this build does not configure with the MSVC of this machine ({version}, {where}): {why}. '
                                 f'The machine has no other one: install one outside that limit beside it - the Build Tools of '
                                 f'Visual Studio 2022: cx tool setup microsoft.visual-studio --install --with.year=2022 - '
                                 f'or name a compiler yourself (--use.msvc.version=<version>)')
        if r['choice']:
            version, where = r['choice']
            use.setdefault('msvc', {})['version'] = version
            same_installation(version)
            _global_note = {'version': version, 'instead_of': r['excluded'][0][0], 'why': r['excluded'][0][2]}
            ctx['tasks']['local']['pytorch_host_compiler'] = _global_note
            if con:
                print('')
                print(f'INFO: the host compiler of this build is MSVC {version} ({where}), not the newest of this machine '
                      f'({r["excluded"][0][0]}): {r["excluded"][0][2]}')
                print('      (this run only; --use.msvc.version=<version> names another one)')
        return {'return': 0}

    ############################################################
    def plan_components(self,
                        ctx: dict,
                        desc: dict = {},
                        **misc,
    ):
        """
        The optional parts of the build (components: and variations: of this program's _desc.yaml), resolved for this
        system and these targets when the request names a variation (--compile.variation=<name>) or a part
        (--compile.components.<name>, <name>-): the table on the console, the build variables for customize_pytorch
        (local.pytorch_component_flags), the plan of the submodules for the clone step - shallow, and those of the
        parts that are off without their own (local.pytorch_submodules_depth / _not_recursive). Without either the
        request is the one of before: every submodule with everything under it, the variables of customize_pytorch.
        """
        _local = ctx['tasks']['local']
        _global = ctx['tasks']['global']
        con = ctx['control'].get('con', False)

        compile_params = (misc.get('params') or {}).get('compile') or {}
        variation = compile_params.get('variation')
        asked = compile_params.get('components') or {}
        if not isinstance(asked, dict):
            return self.cm.error('--compile.components.<name> (on) or --compile.components.<name>- (off): one part at a time')

        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
            own = yaml.safe_load(f) or {}

        # the build variables the request set itself: its word for their parts (the program's own defaults in
        # params.compile.d are the parts' defaults now, and no request)
        defaults = ((own.get('params') or {}).get('compile') or {}).get('d') or {}
        given = {k: v for k, v in (compile_params.get('d') or {}).items() if str(defaults.get(k)) != str(v)}

        if variation in (None, '', False) and not asked:
            # The build of before the parts were declared - but with the parts its targets cannot do without
            # (required_for: oneDNN for xpu), over the defaults of customize_pytorch
            r = common_build.required_flags(own.get('components'), list(_global['target']['compute']), given)
            if r['return'] > 0:
                return self.cm.error(r['error'])
            if r['flags']:
                _local['pytorch_component_flags'] = r['flags']
                if con:
                    print('')
                    for part, target, why in r['reasons']:
                        print(f'INFO: the part {part} of this build is on: the target {target} needs it ({why})')
            return {'return': 0}

        # the submodules this version of the source has (2.15 carries kineto in its own tree, 2.14 as a submodule)
        git_repo = _global['clone-git-to-cache-src-pytorch']['path_to_git_repo']

        r = common_build.resolve_components(own.get('components'), own.get('variations'), variation, asked,
                                            {'os': _global['host']['os']['uname'], 'targets': list(_global['target']['compute']),
                                             'submodules': common_build.source_submodules(git_repo)}, given)
        if r['return'] > 0:
            return self.cm.error(r['error'])

        # What the package's own metadata names inside the submodules (project.license-files of pyproject.toml - PEP 639:
        # a listed file that is missing stops the build; 2.15 lists licence texts of nested submodules): the nested
        # submodules that hold them are still fetched. A Python that cannot read the list leaves nothing out.
        listed = common_build.declared_license_files(git_repo)
        not_recursive = r['not_recursive'] if listed is not None else []

        _local['pytorch_component_flags'] = r['flags']
        _local['pytorch_submodules_depth'] = 1
        _local['pytorch_submodules_not_recursive'] = not_recursive
        _local['pytorch_submodules_files'] = [x for x in (listed or []) if any(x.startswith(s + '/') for s in not_recursive)]
        _local['pytorch_components'] = {'variation': r['variation'], 'parts': {k: v['state'] for k, v in r['parts'].items()}}
        if con:
            print('')
            for line in r['lines']:
                print(line)
            print('  the submodules: shallow' + (', and without their own: ' + ', '.join(not_recursive) if not_recursive else '') +
                  (f' (but with the ones that hold the {len(_local["pytorch_submodules_files"])} licence files the package lists in them)'
                   if _local['pytorch_submodules_files'] else '') +
                  (' - all of them whole: this Python reads no pyproject.toml (before 3.11), so nothing is left out'
                   if listed is None and r['not_recursive'] else ''))
        return {'return': 0}

    ############################################################
    def kineto_proven(self, system):
        """What the part kineto was built with here on a system (its "proven" in _desc.yaml): target -> {tool: version}."""
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
            own = yaml.safe_load(f) or {}
        return (((own.get('components') or {}).get('kineto') or {}).get('proven') or {}).get(system) or {}

    ############################################################
    def customize_pytorch(self,
                          ctx: dict,
                          desc: dict = {},
                          **misc,
    ):
        _local = ctx['tasks']['local']
        _global = ctx['tasks']['global']
        _run_control = ctx['tasks']['run_control']

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        ctx_tasks = ctx['tasks']
        nested_call = ctx_tasks.setdefault('nested_call', 0)
        space = '  ' * nested_call if verbose else ''

        clean = _run_control.get('clean', False)

        # pip install always writes cmake intermediates to {git_src}/build/ and ignores BUILD_DIR.
        # Delete that directory when --clean is requested so the next build starts from scratch.
        if clean:
            git_repo = _global.get('clone-git-to-cache-src-pytorch', {}).get('path_to_git_repo', '')
            if git_repo:
                cmake_build = os.path.join(git_repo, 'build')
                if os.path.isdir(cmake_build):
                    if con and verbose:
                        print ('')
                        print (f'{space}INFO: rmtree {cmake_build}')

                    r = self.cm.utils.files.remove_files_and_dirs_in_path(cmake_build)
                    if self.cm.catch_error(r): return r

        compute = _global['target']['compute']
        uname = _global['host']['os']['uname']

        params = misc.get('params', {})
        _compile = params.get('compile')
        if not _compile:
            _compile = {}

        debug_info = _compile.get('debug_info', False)
        strict_compute = _compile.get('strict_compute')

        # compile.d: originally cmake -D flags; we translate ON/OFF → 1/0 for setup.py env vars
        d = _compile.get('d') or {}

        # -----------------------------------------------------------------------
        # Venv site-packages: where pip will install torch
        python_path = _global['python']['path']
        python_root = _global['python']['path_home']

        if uname == 'windows':
            venv_site = os.path.join(python_root, 'Lib', 'site-packages')
        else:
            # The venv's Python, not the one running cMeta
            py_ver = 'python' + '.'.join(str(_global['python'].get('version', '')).split('.')[:2])
            if py_ver == 'python':
                py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
            venv_site = os.path.join(python_root, 'lib', py_ver, 'site-packages')

        # -----------------------------------------------------------------------
        # Build env vars consumed by PyTorch's setup.py / cmake step.
        # compile.d ON/OFF values are translated to 1/0 (setup.py uses check_env_flag).
        env = {}

        def _to_01(v):
            return '1' if v else '0'

        # the parts of the build (plan_components): their variables are over this program's own defaults of compile.d;
        # a variable the request set itself is none of them (the request's word decided its part)
        d = dict(d, **(_local.get('pytorch_component_flags') or {}))

        for k, v in d.items():
            v_str = str(v)
            upper = v_str.upper()
            if upper in ('ON', 'OFF', 'TRUE', 'FALSE', 'YES', 'NO'):
                env[k] = '1' if upper in ('ON', 'TRUE', 'YES') else '0'
            else:
                env[k] = v_str

        # Compute backends (override whatever came from d)
        env['USE_CPU']  = _to_01('cpu'  in compute)
        env['USE_CUDA']  = _to_01('cuda'  in compute)
        env['USE_ROCM']  = _to_01('rocm'  in compute)
        env['USE_MPS']   = _to_01('metal' in compute)
        env['USE_XPU']   = _to_01('xpu'   in compute)


        # Minimalistic build for tests (can be extended later)!
        use_cudnn = params.get('use_cudnn')
        if 'cuda' in compute and use_cudnn:
            env.setdefault('USE_CUDNN', '1')
        elif strict_compute:
            env.setdefault('USE_CUDNN', '0')

        # Build type / misc
        env.setdefault('DEBUG', '1' if debug_info else '0')
        env.setdefault('CMAKE_BUILD_TYPE', 'Debug' if debug_info else 'Release')

        # Tests are not needed to use or benchmark the build and double its time
        env.setdefault('BUILD_TEST', '0')

        # setup.py starts one compile job per CPU, too many for the RAM of a laptop building CUDA kernels
        device = next((c for c in ('cuda', 'rocm', 'xpu') if c in compute), 'cpu')
        env.setdefault('MAX_JOBS', str(params.get('max_jobs') or common_build.default_max_jobs(device)))
        env.setdefault('PYTHONUNBUFFERED', '1')

        # CMake 4 no longer configures projects that require CMake < 3.5, like the helper
        # projects NNPACK downloads; this keeps them configuring (CMake 3.x ignores it)
        env.setdefault('CMAKE_POLICY_VERSION_MINIMUM', '3.5')

        git_repo = _global.get('clone-git-to-cache-src-pytorch', {}).get('path_to_git_repo', '')

        # The fixes of the source this program declares (source_fixes: in _desc.yaml), applied where the file still holds
        # the text: a later version is left as it is (the files that changed are rebuilt by the build's own dependencies)
        if git_repo and os.path.isdir(git_repo):
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
                own = yaml.safe_load(f) or {}
            r = common_build.apply_source_fixes(git_repo, own.get('source_fixes') or [],
                                                facts = {'uarch': _global['host']['os'].get('uarch'), 'system': uname})
            if self.cm.catch_error(r): return r
            for a in r['applied']:
                if con:
                    print ('')
                    print (f'{space}INFO: the source fix "{a["name"]}" of build-pytorch changed {a["file"]} '
                           f'({a["changes"]} {"place" if a["changes"] == 1 else "places"}; _desc.yaml, source_fixes)')
            _local['pytorch_source_fixes'] = r['applied']

        # A tag checkout builds as 2.14.1a0+git<sha> unless the version is given
        checkout = str(params.get('checkout') or 'v2.16.0')   # the default of the clone step in _desc.yaml
        if checkout.startswith('v') and checkout[1:2].isdigit():
            env.setdefault('PYTORCH_BUILD_VERSION', checkout[1:])
            env.setdefault('PYTORCH_BUILD_NUMBER', '1')

        # The build requirements of this source tree
        for name in ('requirements-build.txt', 'requirements.txt'):
            p = os.path.join(git_repo, name)
            if os.path.isfile(p):
                _local['pytorch_build_requirements'] = self.cm.q(p)
                break

        if 'cuda' in compute and 'TORCH_CUDA_ARCH_LIST' not in env:
            # Unset, PyTorch detects the visible GPUs, and without one it falls back to a list that
            # starts at compute 5.0, which CUDA 13 rejects: name the GPUs of this machine
            devices = _global.get('target', {}).get('features', {}).get('cuda', {}).get('devices', [])
            caps = sorted({dv.get('compute_cap') for dv in devices if dv.get('compute_cap')})
            if caps:
                env['TORCH_CUDA_ARCH_LIST'] = ';'.join(caps)

        if uname == 'windows':
            # setuptools must use the MSVC environment set up by the msvc tool (vcvars)
            env.setdefault('DISTUTILS_USE_SDK', '1')

        # Ninja: setup.py reads CMAKE_GENERATOR to pick the cmake generator
        env.setdefault('CMAKE_GENERATOR', 'Ninja')
        ninja_path = _global['ninja']['path']
        env.setdefault('CMAKE_MAKE_PROGRAM', ninja_path)

        # cmake and ninja live in cMeta tool cache dirs, not on system PATH.
        # PyTorch's setup.py searches PATH for "cmake" by name, so we must
        # prepend those dirs explicitly.
        cmake_path = _global['cmake']['path'] #.get('path') or _global['cmake']['qpath'].strip('"').strip("'")

        extra_dirs = [os.path.dirname(p) for p in (cmake_path, ninja_path) if p]
        extra_dirs = list(dict.fromkeys(p for p in extra_dirs if p))  # dedupe, preserve order

        existing_path = env.setdefault('+PATH', [])
        env['+PATH'] = extra_dirs + existing_path



        # C/C++ compilers.
        # cmake reads CC/CXX from env during initial configuration (before cache).
        # CMAKE_C/CXX_COMPILER are also set for older PyTorch versions that forward them as -D flags.

        # HOST SHOULD ALWAYS BE CL on Windows, gcc/clang on Linux and clang on MacOS
        if uname == 'windows':
            # Kineto (torch.profiler's library) is built on Windows too since 2026-11-26 - PyTorch's own default. Before,
            # this program turned it off there (build problems met with older versions): what it was built with since is
            # the part's "proven" in _desc.yaml, and a build that differs is told so (kineto_notes)
            if str(env.get('USE_KINETO', '1')).upper() not in ('0', 'OFF', 'FALSE', 'NO'):
                notes = kineto_notes(self.kineto_proven('windows'), [t for t in compute if t != 'cpu'] or ['cpu'],
                                     {'pytorch': source_version(git_repo),
                                      'msvc': (_global.get('msvc') or {}).get('version'),
                                      'oneapi': (_global.get('oneapi') or {}).get('version')})
                if notes and con:
                    print ('')
                    print (f'{space}WARNING: Kineto (the library of torch.profiler) is built on Windows: '
                           + '; '.join(notes) + ' - its build may fail (--compile.components.kineto- turns it off)')

            if 'xpu' in compute:
                if 'TORCH_XPU_ARCH_LIST' not in env: 
                    env['TORCH_XPU_ARCH_LIST'] = 'bmg' # reducing compilation time for a test
                if 'USE_SYSTEM_XNNPACK' not in env:
                    env['USE_SYSTEM_XNNPACK'] = 'OFF'
                if 'USE_XNNPACK' not in env:
                    env['USE_XNNPACK'] = 'OFF'
                # (oneDNN is not turned off here: an xpu build cannot do without it - required_for of the part mkldnn in
                # _desc.yaml, whose flag plan_components set above)

#                cflags = env.setdefault('CFLAGS', '')
#                cflags += ' -DSLEEF_ENABLE_FLOAT128=OFF -DENABLEFLOAT128=OFF'
#                cflags = cflags.strip()
#                env['CFLAGS'] = cflags

            if params.get('use_mkl'):
                env.setdefault('USE_MKL', '1')
            else:
                env.setdefault('USE_MKL', '0')

            if 'USE_XNNPACK' not in env:
                env['USE_XNNPACK'] = 'OFF' # various issues - though may need for XPU ???
            if 'USE_MKLDNN' not in env:
                env['USE_MKLDNN'] = 'OFF' # various issues (not for xpu: it needs oneDNN - set ON above, from _desc.yaml)

            msvc_compiler_path = _global['msvc']['path']

            env.setdefault('CC', msvc_compiler_path)
            env.setdefault('CXX', msvc_compiler_path)
            env.setdefault('CMAKE_C_COMPILER', msvc_compiler_path)
            env.setdefault('CMAKE_CXX_COMPILER', msvc_compiler_path)
            env.setdefault('CL', '/D_CRT_SECURE_NO_WARNINGS')

            if 'compiler-cpp' in _global:
                if _global['compiler-cpp'].get('features', {}).get('id') == 'Intel':
                    cxx_path = _global['compiler-cpp']['path']
#                    cxx_path = os.path.join(_global['compiler-cpp']['path_bin'], 'icx-cl.exe')
                    env.setdefault('CMAKE_CXX_SYCL_COMPILER', cxx_path)
        else:
            # To be improved!
            if 'compiler-c' in _global:
                cc_path = _global['compiler-c']['path']
                env.setdefault('CC', cc_path)
                env.setdefault('CMAKE_C_COMPILER', cc_path)
            if 'compiler-cpp' in _global:
                cxx_path = _global['compiler-cpp']['path']
                if uname == 'windows' and _global['compiler-cpp'].get('features', {}).get('id') == 'Intel':
                    cxx_path = env.get('CC', cxx_path)
                env.setdefault('CXX', cxx_path)
                env.setdefault('CMAKE_CXX_COMPILER', cxx_path)

            # setuptools compiles the C files of torch._C with CC and the flags the venv's Python records for itself;
            # a Python built with a newer compiler records flags an older CC refuses (uv's Pythons and gcc 7.5 on a
            # Jetson Nano: -fstack-clash-protection, at the very end of the build) - the Python then reads a copy
            # of its settings without them (common_build.python_flags_for_compiler; nothing changes when CC takes all)
            target_path = _local.get('target_path')
            if env.get('CC') and target_path:
                r = common_build.python_flags_for_compiler(python_path, env['CC'],
                                                           os.path.join(target_path, 'python-settings'))
                if r.get('refused'):
                    env['_PYTHON_SYSCONFIGDATA_NAME'] = r['env']['_PYTHON_SYSCONFIGDATA_NAME']
                    env['+PYTHONPATH'] = r['env']['+PYTHONPATH'] + list(env.get('+PYTHONPATH') or [])
                    if con:
                        print ('')
                        print (f'{space}INFO: the C compiler {env["CC"]} refuses {", ".join(r["refused"])} that the '
                               f'Python of the build records for itself: setuptools reads its settings without '
                               f'{"it" if len(r["refused"]) == 1 else "them"} ({r["file"]})')
                elif r.get('note') and con and verbose:
                    print ('')
                    print (f'{space}INFO: the flags the Python of the build records were not checked: {r["note"]}')


        # MKL: pip-installed mkl-devel puts headers/libs inside site-packages/mkl/
        if uname in ('windows', 'linux') and any(c in compute for c in ('cpu', 'xpu')) and params.get('use_mkl'):
            _mkl_dir = os.path.join(venv_site, 'mkl')
            if os.path.isdir(_mkl_dir):
                env.setdefault('INTEL_MKL_DIR', _mkl_dir)
                env.setdefault('INTEL_OMP_DIR', _mkl_dir)
            env.setdefault('CMAKE_PREFIX_PATH', venv_site)

        # CUDA compiler path
        if 'cuda' in compute and 'nvcc' in _global:
            nvcc_path = _global['nvcc']['path'] #.get('path') or _global['nvcc']['qpath'].strip('"').strip("'")
            cuda_home = os.path.dirname(os.path.dirname(nvcc_path))

            env.setdefault('CUDA_HOME', cuda_home)
            env.setdefault('CUDA_PATH', cuda_home)

            # ... and CMake's own CUDA language takes the same compiler: without it, the nvcc of the PATH (another
            # toolkit of the system) compiled while PyTorch read CUDA_HOME - two toolkits in one build
            env.setdefault('CUDACXX', nvcc_path)

            if use_cudnn:
                cudnn_paths = _global['lib-cudnn']['features']['paths']

                cudnn_home = cudnn_paths['home']

                cudnn_include = cudnn_paths['include']
                cudnn_static_lib = cudnn_paths['lib']
                cudnn_dynamic_lib = cudnn_paths['dynamic_lib']

                env.setdefault('CUDNN_INCLUDE_DIR', cudnn_include)
                env.setdefault('CUDNN_LIBRARY', cudnn_static_lib)

        # OpenMP (Clang-provided, Linux / macOS)
        if 'lib-openmp' in _global:
            omp_path = _global['lib-openmp']['path'] #.get('path') or _global['lib-openmp']['qpath'].strip('"').strip("'")
            env.setdefault('OpenMP_omp_LIBRARY', omp_path)

        # XPU: Kineto enables XPUPTI (GPU profiling) which requires Intel PTI SDK.
        # PTI is a separate optional oneAPI component and may not be installed.
        # Search for its cmake config under the oneAPI root; if absent, disable
        # xpupti via LIBKINETO_NOXPUPTI so the build succeeds without profiling.

        _local['pip_install_env'] = env

        # -----------------------------------------------------------------------
        # Check file: torch/__init__.py in venv after pip install
        _local['target_path_exe'] = os.path.join(venv_site, 'torch', '__init__.py')
        _local['target_path_lib'] = venv_site

        # PYTHONPATH: venv site-packages (pip installs there; also already in sys.path)
        _local.setdefault('run_time_env', {})['PYTHONPATH'] = venv_site

        _local['skip_template_compile'] = True

        return {'return': 0}
