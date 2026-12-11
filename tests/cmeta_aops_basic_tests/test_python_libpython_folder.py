"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

tool/python (2026-12-01): path_libpython - the folder of the base interpreter's shared libpython when it keeps one in
its own lib folder (uv's Pythons are linked statically and keep libpython3.x.so.1.0 there; torch-xla's _XLAC links
against it), for a venv and for the interpreter itself; '' for a system folder the loader searches anyway, a missing
library, an unknown version. Offline: stand-in folders.
"""

import os
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope = 'module')
def py():
    path = REPO_ROOT / 'tool' / 'python' / 'api_v1.py'
    src = path.read_text(encoding = 'utf-8').replace('from tool_c393ba5c6fa14f66.api.ctool import InitCTool',
                                                     'class InitCTool: pass')
    ns = {'__name__': 'tool_python', '__file__': str(path)}
    exec(compile(src, str(path), 'exec'), ns)
    return ns


def uv_python(root, version = '3.13', name = None):
    """A stand-in uv Python: <root>/bin/python3, <root>/lib/libpython<version>.so.1.0."""
    (root / 'bin').mkdir(parents = True)
    (root / 'bin' / 'python3').write_text('')
    (root / 'lib').mkdir()
    (root / 'lib' / (name or f'libpython{version}.so.1.0')).write_text('')
    return root


def test_a_venv_on_a_uv_python(py, tmp_path):
    base = uv_python(tmp_path / 'cpython-3.13.18-linux-x86_64-gnu')
    venv = tmp_path / 'venv'
    (venv / 'bin').mkdir(parents = True)
    (venv / 'pyvenv.cfg').write_text(f'home = {base / "bin"}\nimplementation = CPython\n')
    assert py['libpython_folder'](str(venv / 'bin'), '3.13.18') == str(base / 'lib')
    # the interpreter itself
    assert py['libpython_folder'](str(base / 'bin'), '3.13.18') == str(base / 'lib')


def test_macos_and_free_threaded(py, tmp_path):
    mac = uv_python(tmp_path / 'mac', name = 'libpython3.12.dylib')
    assert py['libpython_folder'](str(mac / 'bin'), '3.12.9') == str(mac / 'lib')
    ft = uv_python(tmp_path / 'ft', name = 'libpython3.14t.so.1.0')
    assert py['libpython_folder'](str(ft / 'bin'), '3.14.2') == str(ft / 'lib')


def test_nothing_to_add(py, tmp_path):
    other = uv_python(tmp_path / 'other', version = '3.12')
    assert py['libpython_folder'](str(other / 'bin'), '3.13.1') == ''                # not this version's library
    assert py['libpython_folder'](str(other / 'bin'), '') == ''                      # the version not known
    assert py['libpython_folder']('', '3.13.1') == ''
    # a system Python: its lib folder is searched by the loader anyway (even if the library is there)
    assert py['libpython_folder']('/usr/bin', '3.12.3', isfile = lambda p: True) == ''
