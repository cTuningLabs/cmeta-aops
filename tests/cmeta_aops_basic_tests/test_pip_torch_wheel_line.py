"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of the wheel line (CUDA cu130, ROCm rocm7.2) that tool/pip takes for torch and the packages
built against it (torchvision, torchaudio, ...) when the request names none: the torch that is already in
the Python of the request decides - its packages come from its index, and a request for torch itself that the
installed torch satisfies keeps it. Until 0.45.0 the newest line of the machine was taken whatever was
installed: a quiet run replaced torch 2.14.1+cu130 by 2.14.1+cu132 and gave a cu130 torch a cu132 torchvision.
A line that is named (with.ver, an index, the target's) is taken as before, whatever is installed.

ROCm (2026-12-07): a request that names no line and has no installed torch to follow reads the lines from PyTorch's
index (its page of the package lists the wheels of every line) - here a page made up like the real one, so nothing is
asked of the network: the newest line with the package for this Python not newer than the machine's ROCm, else the
newest line (the wheels carry their own ROCm runtime). Before, a fixed list (7.2 ... 6.3) was compared with the
machine's ROCm: a machine older than every line (a distribution's rocm-smi 6.1.2 on an MI300X node) got no index, and
pip took PyPI's torch for CUDA without a word.

CUDA and the GPU (2026-12-25): a line whose CUDA builds for newer GPUs than the machine's oldest (CUDA 13 builds for
sm_75 and newer) is not taken; when the driver runs such lines, the line is read from PyTorch's index (a page made up
like the real one here): the line of the newest version for this GPU, else an error that names that version and the
CPU. Before, a GeForce 940MX (sm_50) with a driver of CUDA 13.0 got torch 2.14.1+cu130, which stopped at its first kernel.
"""

import pathlib
import sys
import types

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CU = 'https://download.pytorch.org/whl/cu'
ROCM = 'https://download.pytorch.org/whl/rocm'


# A page of PyTorch's index as it is (download.pytorch.org/whl/<package>/ lists every wheel of every line), cut short
WHEELS = ['2.15.0+rocm10.0', '2.15.0+rocm7.14', '2.14.1+rocm7.14', '2.14.1+rocm7.2', '2.13.0+rocm7.2', '2.13.0+rocm7.1',
          '2.10.0+rocm7.0', '2.9.1+rocm6.4']
PAGE = '\n'.join('<a href="/whl/rocm%s/torch-%s-%s-%s-manylinux_2_28_%s.whl#sha256=00">torch-%s-%s-%s-manylinux_2_28_%s.whl</a><br/>'
                 % ((w.split('+rocm')[1], w, py, abi, machine) + (w, py, abi, machine))
                 for w in WHEELS for py, abi, machine in (('cp314', 'cp314', 'x86_64'), ('cp313', 'cp313', 'x86_64'))) + \
       '\n<a href="/whl/torch-2.15.0-cp314-cp314-win_amd64.whl">torch-2.15.0-cp314-cp314-win_amd64.whl</a><br/>' + \
       '\n<a href="/whl/cu130/torch-2.15.0+cu130-cp314-cp314-manylinux_2_28_x86_64.whl">x</a><br/>' + \
       '\n<a href="/whl/rocm7.2/torch-2.14.1+rocm7.2-cp314-cp314t-manylinux_2_28_x86_64.whl">x</a><br/>' + \
       '\n<a href="/whl/rocm6.3/torch-2.9.1+rocm6.3-cp314-cp314-manylinux_2_28_aarch64.whl">x</a><br/>'
TORCH_PAGE = 'https://download.pytorch.org/whl/torch/'


@pytest.fixture(scope = 'module')
def pip(cm):
    # the tool category's package (common_pyvenv, imported by tool/pip) is loaded by cMeta when the category is first
    # used: asked here, so that this file passes on its own and not only after another test used the category
    assert cm.access({'category': 'tool,c393ba5c6fa14f66', 'command': 'find', 'arg1': 'pip', 'con': False})['return'] == 0
    path = REPO_ROOT / 'tool' / 'pip' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8').replace('from tool_c393ba5c6fa14f66.api.ctool import InitCTool',
                                                     'class InitCTool: pass')
    ns = {'__name__': 'tool_pip', '__file__': str(path)}
    exec(compile(src, str(path), 'exec'), ns)
    ns['INDEX_PAGES'][TORCH_PAGE] = PAGE                           # nothing asked of the network
    return ns


class Engine:
    """The engine as tool/pip uses it here: the real version matching, a Python whose torch is `installed`."""

    def __init__(self, cm, installed):
        self.utils = types.SimpleNamespace(common = cm.utils.common, sys = types.SimpleNamespace(run = self.run))
        self.repos = cm.repos
        self.installed = installed
        self.asked = []

    def q(self, path):
        return '"' + path + '"'

    def run(self, cmd, **kw):
        self.asked.append(cmd)
        if self.installed is None:
            return {'return': 0, 'returncode': 1, 'stdout': '', 'stderr': 'importlib.metadata.PackageNotFoundError: torch'}
        return {'return': 0, 'returncode': 0, 'stdout': self.installed + '\n', 'stderr': ''}

    def error(self, text, code = 1):
        return {'return': code, 'error': text}


def setup(pip, cm, installed, package = 'torch', version = None, compute = 'cuda', machine = '13.3', python = True,
          con = False, target_ver = None, **with_):
    """_common_compute_init for a request; returns (the compute variations, post_flags, what was asked of the Python)."""
    tool = pip['CTool'].__new__(pip['CTool'])
    tool.cm = Engine(cm, installed)
    tool.logger = None
    features = {'cuda': {'versions': {'cuda version': machine}},
                'rocm': {'rocm_version': machine, 'gfx': ['gfx942']}}[compute]
    if target_ver:
        features['ver'] = target_ver
    ctx = {'control': {'con': con},
           'tasks': {'global': {'target': {'compute': [compute, 'cpu'], 'features': {compute: features}}}}}
    if python:
        ctx['tasks']['global']['python'] = {'path': sys.executable}
    params = {'with': dict({'package': package}, **with_)}
    if version:
        params['version'] = version
    r = tool._common_compute_init(ctx, params, skip_extras = True)
    assert r['return'] == 0, r.get('error')
    return params['with']['variations']['compute'], params['with'].get('post_flags', ''), tool.cm.asked


def refused(pip, cm, **words):
    """_common_compute_init for a ROCm request that must be refused: its error."""
    tool = pip['CTool'].__new__(pip['CTool'])
    tool.cm = Engine(cm, None)
    tool.logger = None
    rocm = {'rocm_version': words.pop('machine', '10.1'), 'gfx': ['gfx942']}
    ctx = {'control': {'con': False},
           'tasks': {'global': {'target': {'compute': ['rocm', 'cpu'], 'features': {'rocm': rocm}},
                                'python': {'path': sys.executable}}}}
    params = {'with': {'package': 'torch'}}
    if words.get('version'):
        params['version'] = words['version']
    r = tool._common_compute_init(ctx, params, skip_extras = True)
    assert r['return'] > 0 and 'post_flags' not in params['with']
    return r['error']


###################################################################################################

@pytest.mark.parametrize('version, kind, line', [
    ('2.14.1+cu130', 'cu', '130'),
    ('2.11.0+cu128', 'cu', '128'),
    ('2.5.1+cu118', 'cu', '118'),
    ('2.14.1+rocm7.2', 'rocm', '7.2'),
    ('2.14.0+rocm10.1.0', 'rocm', None),        # AMD's build: another source, not a line of PyTorch's index
    ('2.14.1+cpu', 'cu', None),
    ('2.14.1', 'cu', None),
    ('2.14.0a0+git0d62256', 'cu', None),        # a source build
    ('2.14.1+cu130', 'rocm', None),
    ('2.14.1+rocm7.2', 'cu', None),
    ('', 'cu', None),
    (None, 'cu', None),
])
def test_wheel_line(pip, version, kind, line):
    assert pip['wheel_line'](version, kind) == line


def test_no_torch_installed_takes_the_line_of_the_machine(pip, cm):
    variations, flags, asked = setup(pip, cm, None)
    assert variations == ['cuda', 'cu132', 'cpu'] and flags == f'--index-url {CU}132'
    assert len(asked) == 1 and 'importlib.metadata' in asked[0] and sys.executable in asked[0]


def test_an_installed_torch_keeps_its_line(pip, cm):
    """The incident: torch 2.14.1+cu130 in the venv, a request that names neither a version nor a line."""
    variations, flags, _ = setup(pip, cm, '2.14.1+cu130')
    assert variations == ['cuda', 'cu130', 'cpu'] and flags == f'--index-url {CU}130'


@pytest.mark.parametrize('version', ['2.14.1', '==2.14.1', '>=2.13', '>=2.14.1'])
def test_a_request_for_the_installed_version_keeps_its_line(pip, cm, version):
    variations, flags, _ = setup(pip, cm, '2.14.1+cu130', version = version)
    assert variations == ['cuda', 'cu130', 'cpu'] and flags == f'--index-url {CU}130'


@pytest.mark.parametrize('version', ['2.13.0', '==2.11.0', '<2.14', '>=2.15'])
def test_a_request_for_another_torch_takes_the_line_of_the_machine(pip, cm, version):
    """Replacing the torch is what was asked: as before (the older line may not even carry that version)."""
    variations, flags, _ = setup(pip, cm, '2.14.1+cu130', version = version)
    assert variations == ['cuda', 'cu132', 'cpu'] and flags == f'--index-url {CU}132'


@pytest.mark.parametrize('package, version', [('torchvision', None), ('torchvision', '0.29.1'), ('torchaudio', None),
                                              ('torchaudio', '2.13.0'), ('flash-attn', None)])
def test_packages_built_against_torch_follow_its_line(pip, cm, package, version):
    """torchvision for a cu130 torch comes from the cu130 index, whatever version of it is asked."""
    variations, flags, _ = setup(pip, cm, '2.14.1+cu130', package = package, version = version)
    assert variations == ['cuda', 'cu130', 'cpu'] and flags == f'--index-url {CU}130'


@pytest.mark.parametrize('installed', ['2.14.1+cpu', '2.14.1', '2.14.0a0+git0d62256', '2.14.0+rocm10.1.0'])
def test_a_torch_without_a_cuda_line_has_no_say(pip, cm, installed):
    """A CPU wheel or a source build on a CUDA target: the line of the machine, as before."""
    for package in ('torch', 'torchvision'):
        variations, flags, _ = setup(pip, cm, installed, package = package)
        assert variations == ['cuda', 'cu132', 'cpu'] and flags == f'--index-url {CU}132'


def test_a_named_line_is_taken_whatever_is_installed(pip, cm):
    variations, flags, asked = setup(pip, cm, '2.14.1+cu130', ver = '12.8')
    assert variations == ['cuda', 'cu128', 'cpu'] and flags == f'--index-url {CU}128'
    assert asked == []                                           # nothing to ask the Python


def test_a_named_index_is_taken_whatever_is_installed(pip, cm):
    variations, flags, asked = setup(pip, cm, '2.14.1+cu130', post_flags = '--index-url https://example.org/whl/cu126')
    assert variations == ['cuda', 'cpu'] and flags == '--index-url https://example.org/whl/cu126'
    assert asked == []


def test_the_line_of_the_target_is_taken_whatever_is_installed(pip, cm):
    variations, flags, asked = setup(pip, cm, '2.14.1+cu130', target_ver = '12.6')
    assert variations == ['cuda', 'cu126', 'cpu'] and flags == f'--index-url {CU}126'
    assert asked == []


def test_an_installed_line_the_machine_would_not_pick(pip, cm):
    """A machine older than every line of the list: no index before, the installed torch's now."""
    variations, flags, _ = setup(pip, cm, None, machine = '11.0')
    assert variations == ['cuda', 'cpu'] and flags == ''
    variations, flags, _ = setup(pip, cm, '2.5.1+cu118', machine = '11.0')
    assert variations == ['cuda', 'cu118', 'cpu'] and flags == f'--index-url {CU}118'


def test_other_flags_of_the_request_are_kept(pip, cm):
    variations, flags, _ = setup(pip, cm, '2.14.1+cu130', package = 'torchvision', post_flags = '--no-deps')
    assert flags == f'--no-deps --index-url {CU}130'


def test_no_python_yet(pip, cm):
    variations, flags, asked = setup(pip, cm, '2.14.1+cu130', python = False)
    assert variations == ['cuda', 'cu132', 'cpu'] and asked == []


def test_it_says_so_when_the_line_is_not_the_one_of_the_machine(pip, cm, capsys):
    setup(pip, cm, '2.14.1+cu130', package = 'torchvision', con = True)
    out = capsys.readouterr().out
    assert 'torch 2.14.1+cu130 is in this Python' in out and 'cu130' in out and '--use.pip-torchvision.with.ver=' in out
    setup(pip, cm, '2.14.1+cu132', package = 'torchvision', con = True)       # the line the machine picks anyway
    assert capsys.readouterr().out == ''
    setup(pip, cm, '2.14.1+cu130', package = 'torchvision', con = False)
    assert capsys.readouterr().out == ''


###################################################################################################
# ROCm, PyTorch's own index

def test_rocm_no_torch_installed(pip, cm):
    # the newest line of PyTorch's index not newer than the machine's ROCm: 10.0 for ROCm 10.1 (the fixed list of
    # before ended at 7.2), 7.2 for ROCm 7.2 - as before
    variations, flags, _ = setup(pip, cm, None, compute = 'rocm', machine = '10.1')
    assert variations == ['rocm', 'rocm10.0', 'cpu'] and flags == f'--index-url {ROCM}10.0'
    variations, flags, _ = setup(pip, cm, None, compute = 'rocm', machine = '7.2')
    assert variations == ['rocm', 'rocm7.2', 'cpu'] and flags == f'--index-url {ROCM}7.2'
    variations, flags, _ = setup(pip, cm, None, compute = 'rocm', machine = '7.1.3')
    assert variations == ['rocm', 'rocm7.1', 'cpu'] and flags == f'--index-url {ROCM}7.1'


def test_rocm_a_machine_older_than_every_line_gets_the_newest_never_no_index(pip, cm, capsys):
    """The MI300X node of 2026-12-07: Debian's rocm-smi said 6.1.2; no line was taken and pip installed PyPI's torch
    for CUDA. Now the newest line, said."""
    for machine in ('6.1.2', '0'):
        variations, flags, _ = setup(pip, cm, None, compute = 'rocm', machine = machine, con = True)
        assert variations == ['rocm', 'rocm10.0', 'cpu'] and flags == f'--index-url {ROCM}10.0'
    out = capsys.readouterr().out
    assert 'rocm10.0 (torch 2.15.0 there)' in out and "this machine's ROCm 6.1.2 is older than every line" in out
    assert '--use.pip-torch.with.ver=<line>' in out


def test_rocm_the_lines_that_have_the_version_asked(pip, cm):
    # 2.14.1: in 7.14 and 7.2 (7.14 is the newer line); 2.13.0: 7.2 and 7.1; 2.9.1 on a machine with ROCm 7.0: 6.4
    for version, machine, line in (('2.14.1', '10.1', '7.14'), ('==2.13.0', '10.1', '7.2'), ('<2.14', '7.1', '7.1'),
                                   ('2.9.1', '7.0', '6.4'), ('2.15.0', '7.2', '10.0')):
        variations, flags, _ = setup(pip, cm, None, version = version, compute = 'rocm', machine = machine)
        assert variations == ['rocm', 'rocm' + line, 'cpu'] and flags == f'--index-url {ROCM}{line}', version


def test_rocm_the_lines_a_run_may_take(pip, cm):
    """--with.rocm_lines=7.2,7.1 (or a list): only those lines, by the same rule."""
    for lines in ('7.2,7.1', ['7.2', '7.1']):
        variations, flags, _ = setup(pip, cm, None, compute = 'rocm', machine = '10.1', rocm_lines = lines)
        assert variations == ['rocm', 'rocm7.2', 'cpu'] and flags == f'--index-url {ROCM}7.2'


def test_rocm_no_line_has_it_or_the_index_cannot_be_read(pip, cm):
    error = refused(pip, cm, version = '2.16.0')
    assert "PyTorch's index has no torch 2.16.0 for ROCm" in error and '10.0, 7.14, 7.2' in error and 'rocm_source=amd' in error

    def unreachable(url):
        raise OSError('no network')
    kept = pip['index_page']
    pip['index_page'] = unreachable
    try:
        error = refused(pip, cm)
    finally:
        pip['index_page'] = kept
    assert "PyTorch's index could not be read" in error and 'no network' in error and '--use.pip-torch.with.ver=<line>' in error


def test_rocm_wheels_this_python_takes(pip):
    lines = pip['rocm_wheels'](PAGE, 'torch', ('cp314', 'cp314', 'x86_64'))
    assert list(lines) == ['10.0', '7.14', '7.2', '7.1', '7.0', '6.4'] and lines['7.2'] == ['2.14.1', '2.13.0']
    assert pip['rocm_wheels'](PAGE, 'torch', ('cp314', 'cp314t', 'x86_64')) == {'7.2': ['2.14.1']}
    assert pip['rocm_wheels'](PAGE, 'torch', ('cp314', 'cp314', 'aarch64')) == {'6.3': ['2.9.1']}
    assert pip['rocm_wheels'](PAGE, 'torch', ('cp314', 'cp314', 'amd64')) == {}
    assert pip['rocm_wheels'](PAGE, 'torchvision') == {}


def test_rocm_an_installed_torch_keeps_its_line(pip, cm):
    for package in ('torch', 'torchvision'):
        variations, flags, _ = setup(pip, cm, '2.13.0+rocm7.1', package = package, compute = 'rocm', machine = '10.1')
        assert variations == ['rocm', 'rocm7.1', 'cpu'] and flags == f'--index-url {ROCM}7.1'


def test_rocm_another_torch_version_takes_the_line_of_the_machine(pip, cm):
    variations, flags, _ = setup(pip, cm, '2.13.0+rocm7.1', version = '2.14.1', compute = 'rocm', machine = '10.1')
    assert variations == ['rocm', 'rocm7.14', 'cpu'] and flags == f'--index-url {ROCM}7.14'


def test_rocm_a_build_of_amd_has_no_say_here(pip, cm):
    """torch from AMD's index (+rocm10.1.0) is another source (with.rocm_source): as before."""
    variations, flags, _ = setup(pip, cm, '2.14.0+rocm10.1.0', compute = 'rocm', machine = '10.1')
    assert variations == ['rocm', 'rocm10.0', 'cpu'] and flags == f'--index-url {ROCM}10.0'


def test_rocm_a_named_line(pip, cm):
    variations, flags, asked = setup(pip, cm, '2.13.0+rocm7.1', compute = 'rocm', machine = '10.1', ver = '7.0')
    assert variations == ['rocm', 'rocm7.0', 'cpu'] and flags == f'--index-url {ROCM}7.0' and asked == []


def test_a_setup_of_its_own_runs_the_target_task_first(pip, cm):
    """cx tool setup pip --with.package=torch [--with.compute=xpu] outside a program: the run has no target yet, so the
    tool runs the target task with --with.compute (cpu without it) - before, KeyError 'target'."""
    for asked, expected in (('xpu', 'xpu'), (None, 'cpu')):
        tool = pip['CTool'].__new__(pip['CTool'])
        engine = Engine(cm, None)
        calls = []

        def access(ii, calls = calls):
            calls.append(ii)
            ii['ctx']['tasks']['global']['target'] = {'compute': sorted({ii['compute'], 'cpu'}), 'features': {}}
            return {'return': 0}

        engine.access = access
        tool.cm = engine
        tool.logger = None
        ctx = {'control': {'con': False}, 'tasks': {'global': {'python': {'path': sys.executable}}}}
        params = {'with': dict({'package': 'torch'}, **({'compute': asked} if asked else {}))}
        r = tool._common_compute_init(ctx, params, skip_extras = True)
        assert r['return'] == 0, r.get('error')
        assert calls[0]['arg1'].startswith('target,') and calls[0]['compute'] == expected
        assert ('download.pytorch.org/whl/xpu' in params['with'].get('post_flags', '')) == (asked == 'xpu')


###################################################################################################
# CUDA and the GPU: the lines whose CUDA builds for it

# A page of PyTorch's index with CUDA wheels as the real one has them on 2026-12-25 (cut short, versions made up below
# the newest): 2.16.0 for cu134 and cu132 only, 2.14.1 also for cu130 and cu126, cu129 up to 2.13.0
CU_WHEELS = ['2.16.0+cu134', '2.16.0+cu132', '2.15.0+cu134', '2.15.0+cu132', '2.14.1+cu132', '2.14.1+cu130',
             '2.14.1+cu126', '2.13.0+cu129', '2.13.0+cu126', '2.11.0+cu128']
CU_PAGE = '\n'.join('<a href="/whl/cu%s/torch-%s-cp313-cp313-%s.whl#sha256=00">torch-%s-cp313-cp313-%s.whl</a><br/>'
                     % (w.split('+cu')[1], w, where, w, where)
                     for w in CU_WHEELS for where in ('manylinux_2_28_x86_64', 'win_amd64'))


def cuda_setup(pip, cm, monkeypatch, gpu_arch, machine = '13.0', installed = None, version = None, con = False,
               page = CU_PAGE, **with_):
    """_common_compute_init for a CUDA request on a GPU of this compute capability (x 10); -> (r, params['with'], tool)."""
    monkeypatch.setitem(pip['INDEX_PAGES'], TORCH_PAGE, page)
    tool = pip['CTool'].__new__(pip['CTool'])
    tool.cm = Engine(cm, installed)
    tool.logger = None
    features = {'versions': {'cuda version': machine}}
    if gpu_arch is not None:
        features['compute_cap_int_min'] = gpu_arch
    ctx = {'control': {'con': con},
           'tasks': {'global': {'target': {'compute': ['cuda', 'cpu'], 'features': {'cuda': features}},
                                'python': {'path': sys.executable}}}}
    params = {'with': dict({'package': 'torch'}, **with_)}
    if version:
        params['version'] = version
    r = tool._common_compute_init(ctx, params, skip_extras = True)
    return r, params['with'], tool


@pytest.mark.parametrize('line, major, version', [('13.0', 13, '13.0'), ('130', 13, '13.0'), ('cu126', 12, '12.6'),
                                                  ('118', 11, '11.8'), ('rocm7.2', None, 'rocm7.2')])
def test_cuda_line_major_and_version(pip, line, major, version):
    assert pip['cuda_line_major'](line) == major
    if major:
        assert pip['cuda_line_version'](line) == version


def test_cuda_line_fits(pip):
    fits = pip['cuda_line_fits']
    assert not fits('13.0', 50) and not fits('130', 70) and fits('13.2', 75) and fits('13.0', 120)
    assert fits('12.6', 50) and not fits('12.6', 37) and fits('11.8', 37)
    assert fits('13.0', None) and fits('13.0', '') and fits('x', 50) and fits('13.0', 50, {})   # unknown: no verdict


def test_cuda_wheels_of_the_page(pip):
    found = pip['cuda_wheels'](CU_PAGE, 'torch')
    assert list(found) == ['134', '132', '130', '129', '128', '126'] and found['126'] == ['2.14.1', '2.13.0']
    assert pip['cuda_wheels'](CU_PAGE, 'torch', ('cp313', 'cp313', 'amd64'))['126'] == ['2.14.1', '2.13.0']   # Windows
    assert pip['cuda_wheels'](CU_PAGE, 'torch', ('cp314', 'cp314', 'x86_64')) == {}
    assert pip['cuda_wheels'](CU_PAGE, 'torch', ('cp313', 'cp313', 'aarch64')) == {}


def test_an_old_gpu_takes_the_line_of_the_newest_torch_built_for_it(pip, cm, monkeypatch, capsys):
    """The incident: a GeForce 940MX (sm_50), a driver of CUDA 13.0: cu130 builds for sm_75 and newer. Of the lines
    for it, cu126 has the newest torch (2.14.1); cu129, a newer line, stops at 2.13.0."""
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, con = True)
    assert r['return'] == 0, r.get('error')
    assert w['variations']['compute'] == ['cuda', 'cu126', 'cpu'] and w['post_flags'] == f'--index-url {CU}126'
    out = capsys.readouterr().out
    assert 'cu126 (torch 2.14.1 there)' in out and 'sm_50' in out and 'CUDA 13 builds for sm_75' in out

    # a version asked that a line for it has: that line
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, version = '2.13.0')
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}129'


def test_an_old_gpu_and_a_version_no_line_has_for_it(pip, cm, monkeypatch):
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, version = '2.16.0')
    assert r['return'] == 1 and 'post_flags' not in w
    e = r['error']
    assert 'no torch 2.16.0 with kernels for this GPU (sm_50' in e and 'built for cu134, cu132' in e
    assert 'The newest torch for this GPU and driver: 2.14.1 (cu126) - --use.pip-torch.version=2.14.1' in e
    assert '--compute=cpu' in e

    # no line for the GPU at all (a Kepler GPU, sm_37, and an index of CUDA 12 / 13 wheels only)
    r, _, _ = cuda_setup(pip, cm, monkeypatch, 37)
    assert r['return'] == 1 and 'No line of PyTorch\'s index has a torch for this GPU and driver' in r['error']


def test_a_recent_gpu_asks_no_index(pip, cm, monkeypatch):
    """Every line the driver runs builds for it: the newest line of the list, as before, and no page is read."""
    def no_index(url):
        raise AssertionError('no index page for a recent GPU: ' + url)
    monkeypatch.setitem(pip, 'index_page', no_index)
    for arch, machine, line in ((86, '13.0', '130'), (75, '13.3', '132'), (120, '12.9', '129'), (None, '13.0', '130')):
        r, w, _ = cuda_setup(pip, cm, monkeypatch, arch, machine = machine)
        assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}{line}', (arch, machine, w)


def test_an_old_gpu_whose_driver_runs_no_cuda_13(pip, cm, monkeypatch):
    """A driver of CUDA 12.8 on a Maxwell GPU: no line was left out for the GPU, so the list decides, as before."""
    monkeypatch.setitem(pip, 'index_page', lambda url: (_ for _ in ()).throw(AssertionError(url)))
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, machine = '12.8')
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}128'


def test_an_installed_torch_of_a_line_without_kernels_for_the_gpu_has_no_say(pip, cm, monkeypatch, capsys):
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, installed = '2.14.1+cu130', con = True)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}126'
    assert 'its line cu130 is not kept' in capsys.readouterr().out
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, installed = '2.14.1+cu126')            # one that runs: kept
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}126'


def test_an_index_that_cannot_be_read_leaves_the_list_its_choice(pip, cm, monkeypatch, capsys):
    def unreadable(url):
        raise OSError('no network')
    monkeypatch.setitem(pip, 'index_page', unreadable)
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, con = True)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}129'      # the newest line of the list for sm_50
    assert 'could not be read' in capsys.readouterr().out


def test_a_named_line_or_any_arch_is_taken_as_it_is(pip, cm, monkeypatch, capsys):
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, ver = '13.0', con = True)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}130'
    assert 'builds for newer GPUs than this one' in capsys.readouterr().out
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 50, any_arch = True)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}130'



def test_a_driver_of_cuda_13_4_takes_cu134_without_an_index(pip, cm, monkeypatch):
    """D53 (2026-12-25): PyTorch's cu134 line is in the list; with no version asked the list decides, no page is read."""
    monkeypatch.setitem(pip, 'index_page', lambda url: (_ for _ in ()).throw(AssertionError(url)))
    for machine, line in (('13.4', '134'), ('13.5', '134'), ('13.3', '132')):
        r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = machine)
        assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}{line}', (machine, w)


def test_a_version_asked_takes_the_newest_line_that_has_it(pip, cm, monkeypatch, capsys):
    """torch 2.14.1 has no cu134 wheel: a driver of CUDA 13.4 takes cu132 for it (PyTorch's index), cu134 for 2.16.0."""
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.14.1', con = True)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}132'
    assert 'cu132 (torch 2.14.1 there): the newest line that has torch 2.14.1' in capsys.readouterr().out
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.16.0', con = True)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}134'
    assert 'INFO' not in capsys.readouterr().out                       # the list's choice has it: nothing to say
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.13.0')
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}129'

    # a version no line has: the list's choice, as before (pip says that it has no such version)
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.12.0')
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}134'


def test_a_version_asked_keeps_the_list_without_an_index(pip, cm, monkeypatch):
    # the index cannot be read, or has no CUDA wheel of the package at all: the list's choice, as before
    monkeypatch.setitem(pip, 'index_page', lambda url: (_ for _ in ()).throw(OSError('no network')))
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.14.1')
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}134'
    monkeypatch.undo()
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.14.1', page = '<html></html>')
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}134'

    # a page that does not list the list's line at all says nothing of it: the list's choice
    page = '\n'.join(x for x in CU_PAGE.split('\n') if '/cu134/' not in x)
    r, w, _ = cuda_setup(pip, cm, monkeypatch, 120, machine = '13.4', version = '2.14.1', page = page)
    assert r['return'] == 0 and w['post_flags'] == f'--index-url {CU}134'


def test_the_lists_of_the_pytorch_tools_have_cu134(repo_root):
    for tool in ('pip', 'pip-torch', 'pip-torchvision'):
        text = (repo_root / 'tool' / tool / 'api_v1.py').read_text(encoding = 'utf-8')
        assert "['13.4', '13.2', '13.0'," in text, tool


def cuda_lists():
    """The CUDA lines of the pip tool's default and of the three tools of PyTorch, read from their source."""
    import ast
    found = {}
    for tool in ('pip', 'pip-torch', 'pip-torchvision', 'pip-torchaudio'):
        tree = ast.parse((REPO_ROOT / 'tool' / tool / 'api_v1.py').read_text(encoding = 'utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == 'cuda_vers':
                        found[tool] = ast.literal_eval(kw.value)
            if isinstance(node, ast.FunctionDef) and node.name == '_common_compute_init':
                args = node.args.args[-len(node.args.defaults):]
                for arg, default in zip(args, node.args.defaults):
                    if arg.arg == 'cuda_vers':
                        found[tool] = ast.literal_eval(default)
    return found


def test_torch_torchvision_and_torchaudio_take_the_same_cuda_lines():
    # torchvision and torchaudio follow torch's line once torch is there; alone, they take the first line of their
    # own list that the driver runs - torchaudio's stopped at 13.0 and took cu130 on a 13.4 driver (2026-12-25)
    lists = cuda_lists()
    assert set(lists) == {'pip', 'pip-torch', 'pip-torchvision', 'pip-torchaudio'}
    assert lists['pip-torchaudio'] == lists['pip-torch'] == lists['pip-torchvision'] == lists['pip']
    assert lists['pip-torch'] == sorted(lists['pip-torch'], key = lambda v: tuple(int(x) for x in v.split('.')), reverse = True)


def test_a_setup_of_the_tool_alone_takes_every_with_word_the_pip_tools_read():
    # pip's init checks the words of --with against a list; a word a helper reads but the list leaves out works only
    # through --use.pip-<package>.with.<word> - "cx tool setup pip --with.package=torch --with.compute=cuda" was
    # refused with: unknown input parameter "compute" (2026-12-25)
    import ast
    import re
    tree = ast.parse((REPO_ROOT / 'tool' / 'pip' / 'api_v1.py').read_text(encoding = 'utf-8'))
    accepted = None
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'check_params' and node.args
                and getattr(node.args[0], 'id', '') == '_with'):
            accepted = set(ast.literal_eval(node.args[1]))
    assert accepted, 'the check of the with-words in tool/pip/api_v1.py'
    read = set()
    for path in [REPO_ROOT / 'tool' / 'pip' / 'api_v1.py'] + sorted((REPO_ROOT / 'tool').glob('pip-*/api_v1.py')):
        read |= set(re.findall(r"_with(?:\.get\(|\[|\.setdefault\(|\.pop\()'([a-z_0-9]+)'", path.read_text(encoding = 'utf-8')))
    assert {'compute', 'ver', 'package'} <= read
    assert sorted(read - accepted) == []
