"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of common_build.python_flags_for_compiler (category/program/api/common_build.py): setuptools adds the
flags a Python records for itself to every C extension it compiles, and an older C compiler may refuse one of them
(the standalone Pythons of uv record -fstack-clash-protection, which gcc knows from version 8). The Python then reads
a copy of its settings without the refused flags. The Python and the compiler are stand-ins here: no compiler runs.
"""

import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

REFUSED = "-fstack-clash-protection"

CFLAGS = ("-Wno-unused-result -Wsign-compare -DNDEBUG -g -fwrapv -O3 -Wall -O3 -fstack-protector "
          + REFUSED + " -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=2 -fno-omit-frame-pointer -fPIC")


@pytest.fixture(scope = "module")
def common_build():
    spec = importlib.util.spec_from_file_location("common_build", REPO_ROOT / "category/program/api/common_build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings(values = None, base_prefix = None):
    """What the stand-in Python answers about itself: the answer of _PYTHON_SETTINGS"""
    return {"name": "_sysconfigdata__linux_aarch64-linux-gnu", "implementation": sys.implementation.name,
            "version": list(sys.version_info[:2]), "base_prefix": base_prefix or sys.base_prefix,
            "values": values if values is not None else {
                "CC": "cc -pthread", "CFLAGS": CFLAGS, "CCSHARED": "-fPIC", "EXT_SUFFIX": ".so", "Py_DEBUG": 0,
                "CONFIG_ARGS": "'CC=clang' 'CFLAGS= -O3 -fstack-protector " + REFUSED + " -fPIC '"}}


class Machine:
    """A stand-in for subprocess.run: the Python tells its settings, the compiler refuses the flags of `refuses`
    (or fails for everything when `broken`), and every command is kept"""

    def __init__(self, answer, refuses = (REFUSED,), broken = False):
        self.answer, self.refuses, self.broken, self.calls = answer, set(refuses), broken, []

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if "-I" in cmd and "-c" in cmd and cmd.index("-I") == 1:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.answer).encode(), b"")
        refused = self.broken or bool(self.refuses & set(cmd))
        return subprocess.CompletedProcess(cmd, 1 if refused else 0, b"", b"unrecognized command line option" if refused else b"")


def compiles(machine):
    return [c for c in machine.calls if "-x" in c]


def test_flag_groups_keep_an_option_with_its_value(common_build):
    groups = common_build.flag_groups("-arch arm64 -O3 -isysroot /sdk -fPIC foo.c")
    assert groups == [["-arch", "arm64"], ["-O3"], ["-isysroot", "/sdk"], ["-fPIC"]]
    assert common_build.flag_groups("") == []
    assert common_build.flag_groups(None) == []


def test_without_flags_takes_out_whole_words_only(common_build):
    values = settings()["values"]
    out = common_build.without_flags(values, [[REFUSED]])
    assert REFUSED not in out["CFLAGS"]
    assert "-fstack-protector" in out["CFLAGS"].split()           # a word that begins the same stays
    assert "  " not in out["CFLAGS"]
    assert REFUSED not in out["CONFIG_ARGS"]                       # inside the quotes of a configure line too
    assert out["CONFIG_ARGS"].startswith("'CC=clang' 'CFLAGS= -O3")
    assert out["Py_DEBUG"] == 0 and out["EXT_SUFFIX"] == ".so"    # other values as they were
    # a flag with its value goes as one
    two = common_build.without_flags({"CFLAGS": "-arch x86_64 -arch arm64 -O2"}, [["-arch", "x86_64"]])
    assert two["CFLAGS"].split() == ["-arch", "arm64", "-O2"]


def test_a_refused_flag_gives_the_python_a_copy_without_it(common_build, tmp_path):
    machine = Machine(settings())
    folder = tmp_path / "python-settings"
    r = common_build.python_flags_for_compiler("/venv/bin/python", "/usr/bin/gcc", str(folder), run = machine)

    assert r["return"] == 0
    assert r["refused"] == [REFUSED]
    assert r["env"] == {"_PYTHON_SYSCONFIGDATA_NAME": common_build.SYSCONFIG_COPY, "+PYTHONPATH": [str(folder)]}

    # the Python is asked in isolation, and the name of a copy the caller's environment gives is not passed on
    ask = machine.calls[0]
    assert ask[:3] == ["/venv/bin/python", "-I", "-c"]

    # the whole set first, then nothing (does the compiler work?), then each flag alone
    first = compiles(machine)
    assert first[0][0] == "/usr/bin/gcc" and REFUSED in first[0] and "-fPIC" in first[0]
    assert first[1][:1] == ["/usr/bin/gcc"] and first[1][1:3] == ["-x", "c"]

    # the copy is a module this very Python reads (the same installation): the settings without the flag
    path = pathlib.Path(r["file"])
    assert path.parent == folder and path.name == common_build.SYSCONFIG_COPY + ".py"
    text = path.read_text(encoding = "utf-8")
    assert REFUSED in text.splitlines()[3]                    # the header names what was taken out ...
    ns = {}
    exec(compile(text, str(path), "exec"), ns)
    copied = ns["build_time_vars"]
    assert REFUSED not in copied["CFLAGS"] and "-fstack-protector" in copied["CFLAGS"]
    assert copied["EXT_SUFFIX"] == ".so"
    assert not (folder / "cmeta_flag_check.c").exists() and not (folder / "cmeta_flag_check.o").exists()


def test_another_python_reads_its_own_settings(common_build, tmp_path):
    machine = Machine(settings(base_prefix = "/another/python"))
    r = common_build.python_flags_for_compiler("/venv/bin/python", "gcc", str(tmp_path), run = machine)
    text = pathlib.Path(r["file"]).read_text(encoding = "utf-8")
    assert "'/another/python')" in text
    assert '"_sysconfigdata_%s_%s_%s" % (sys.abiflags, sys.platform' in text
    if hasattr(sys, "abiflags"):
        # POSIX: this Python is not the one of the copy, so it reads the settings of its own installation
        ns = {}
        exec(compile(text, "copy", "exec"), ns)
        import sysconfig
        assert ns["build_time_vars"]["CFLAGS"] == sysconfig.get_config_var("CFLAGS")


def test_a_compiler_that_takes_every_flag_changes_nothing(common_build, tmp_path):
    machine = Machine(settings(), refuses = ())
    r = common_build.python_flags_for_compiler("/venv/bin/python", "clang", str(tmp_path), run = machine)
    assert r == {"return": 0, "refused": [], "env": {}}
    assert len(compiles(machine)) == 1                         # one compile of the whole set
    assert not (tmp_path / (common_build.SYSCONFIG_COPY + ".py")).exists()


def test_a_compiler_that_fails_for_everything_says_nothing_about_flags(common_build, tmp_path):
    machine = Machine(settings(), broken = True)
    r = common_build.python_flags_for_compiler("/venv/bin/python", "gcc", str(tmp_path), run = machine)
    assert r["refused"] == [] and r["env"] == {} and "did not start" in r["note"]
    assert not (tmp_path / (common_build.SYSCONFIG_COPY + ".py")).exists()


def test_a_python_that_does_not_tell_its_settings_is_left_as_it_is(common_build, tmp_path):
    machine = Machine(dict(settings(), name = ""))
    r = common_build.python_flags_for_compiler("/venv/bin/python", "gcc", str(tmp_path), run = machine)
    assert r["refused"] == [] and r["env"] == {} and "does not tell" in r["note"]
    assert compiles(machine) == []


def test_build_pytorch_reads_the_copy_when_its_compiler_refuses_a_flag():
    src = (REPO_ROOT / "program/build-pytorch/api_v1.py").read_text(encoding = "utf-8")
    assert "common_build.python_flags_for_compiler(python_path, env['CC']" in src
    assert "env['_PYTHON_SYSCONFIGDATA_NAME']" in src
    assert "env['+PYTHONPATH']" in src
