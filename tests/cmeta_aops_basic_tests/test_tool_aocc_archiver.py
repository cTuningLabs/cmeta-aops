"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/aocc and tool/aocc-cpp give the archiver of AOCC (tool_lib), as tool/clang does: a program's static library
(lib-xopenme) is made with it, and setup-compile stops without one ("tool_lib is not specified", 2026-11-29: AOCC 5.2.0
on a Ryzen AI laptop, test-nmm-c-cpu). Offline: both modules on stand-in installation folders.
"""

import os
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def module(tool):
    path = os.path.join(ROOT, 'tool', tool, 'api_v1.py')
    with open(path, encoding = 'utf-8') as f:
        src = f.read()
    src = src.replace('from tool_c393ba5c6fa14f66.api.ctool import InitCTool', 'class InitCTool:\n    def __init__(self, *a, **k):\n        pass')
    src = src.replace('from tool_c393ba5c6fa14f66.api.common_deb import sha256_of', 'sha256_of = None')
    ns = {'__name__': 'aocc_under_test_' + tool.replace('-', '_'), '__file__': path}
    exec(compile(src, path, 'exec'), ns)
    return ns


def installation(tmp_path, names):
    bin_dir = tmp_path / 'aocc-compiler-5.2.0' / 'bin'
    bin_dir.mkdir(parents = True)
    for n in names:
        (bin_dir / n).write_text('')
    return bin_dir


@pytest.mark.parametrize('tool, compiler', [('aocc', 'clang'), ('aocc-cpp', 'clang++')])
def test_the_archiver_of_the_installation(tmp_path, tool, compiler):
    m = module(tool)
    bin_dir = installation(tmp_path, [compiler, 'llvm-ar', 'ar'])
    assert m['archiver'](str(bin_dir)) == str(bin_dir / 'llvm-ar')

    # what check_features hands setup-compile
    t = m['CTool']()
    t.cm = SimpleNamespace(q = lambda p: '"%s"' % p, error = lambda e: {'return': 1, 'error': e})
    r = t.check_features({}, [{'path': str(bin_dir / compiler)}], {})
    paths = r['paths'][0]['features']['paths']
    assert r['return'] == 0 and paths['tool_lib'] == os.path.realpath(str(bin_dir / 'llvm-ar'))
    assert paths['bin'] == os.path.realpath(str(bin_dir))


def test_ar_when_there_is_no_llvm_ar_and_an_error_when_there_is_none(tmp_path):
    m = module('aocc')
    bin_dir = installation(tmp_path, ['clang', 'ar'])
    assert m['archiver'](str(bin_dir)) == str(bin_dir / 'ar')
    os.remove(str(bin_dir / 'ar'))
    assert m['archiver'](str(bin_dir)) is None

    t = m['CTool']()
    t.cm = SimpleNamespace(q = lambda p: p, error = lambda e: {'return': 1, 'error': e})
    r = t.check_features({}, [{'path': str(bin_dir / 'clang')}], {})
    assert r['return'] == 1 and 'no archiver' in r['error']
