"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of common_build.apply_source_fixes (category/program/api/common_build.py) and of the source fixes that
build-pytorch declares (source_fixes: in its _desc.yaml): a file is changed only while it holds the text, a second run
changes nothing, a missing file is passed over. The header text below has the shape of PyTorch's missing_vld1_neon.h
(the three forms of its helpers); nothing is built.
"""

import importlib.util
import pathlib

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

HEADER = '''/* Workaround for missing vld1_*_x2 and vst1_*_x2 intrinsics in gcc-7.  */

__extension__ extern __inline uint8x8x2_t
__attribute__ ((__always_inline__, __gnu_inline__, __artificial__))
vld1_u8_x2 (const uint8_t *__a)
{
  uint8x8x2_t ret;
  asm volatile("ld1 {%S0.8b - %T0.8b}, %1" : "=w" (ret) : "Q"(*__a));
  return ret;
}

__extension__ extern __inline int64x1x2_t
__attribute__ ((__always_inline__, __gnu_inline__, __artificial__))
vld1_s64_x2 (const int64_t *__a)
{
  int64x1x2_t ret;
  __builtin_aarch64_simd_oi __o;
  asm volatile("ld1 {%S0.1d - %T0.1d}, %1" : "=w" (ret) : "Q"(*__a));
  return ret;
}

__extension__ extern __inline float32x4x2_t
__attribute__ ((__always_inline__, __gnu_inline__, __artificial__))
vld1q_f32_x2 (const float32_t *__a)
{
  float32x4x2_t ret;
  asm volatile("ld1 {%S0.4s - %T0.4s}, %1" : "=w" (ret) : "Q"(*__a));
  return ret;
}

__extension__ extern __inline void
__attribute__ ((__always_inline__, __gnu_inline__, __artificial__))
vst1q_f32_x2 (float32_t * __a, float32x4x2_t val)
{
  asm volatile("st1 {%S1.4s - %T1.4s}, %0" : "=Q" (*__a) : "w" (val));
}
'''

VLD1 = "aten/src/ATen/cpu/vec/vec256/missing_vld1_neon.h"
VST1 = "aten/src/ATen/cpu/vec/vec256/missing_vst1_neon.h"


@pytest.fixture(scope = "module")
def common_build():
    spec = importlib.util.spec_from_file_location("common_build", REPO_ROOT / "category/program/api/common_build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope = "module")
def fixes():
    desc = yaml.safe_load((REPO_ROOT / "program/build-pytorch/_desc.yaml").read_text(encoding = "utf-8"))
    return desc["source_fixes"]


def tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path.joinpath(*rel.split("/"))
        p.parent.mkdir(parents = True, exist_ok = True)
        p.write_bytes(text.encode("utf-8"))
    return tmp_path


def test_the_neon_fix_gives_each_operand_the_pair_it_moves(common_build, fixes, tmp_path):
    vst1 = HEADER[HEADER.index("__extension__ extern __inline void"):]
    root = tree(tmp_path, {VLD1: HEADER, VST1: vst1})
    r = common_build.apply_source_fixes(str(root), fixes, facts = {"uarch": "arm64", "system": "linux"})
    assert r["return"] == 0 and r["checked"] == 2
    assert [(a["name"], a["file"], a["changes"]) for a in r["applied"]] == [
        ("neon-x2-operand-sizes", VLD1, 4), ("neon-x2-operand-sizes", VST1, 1)]

    text = root.joinpath(*VLD1.split("/")).read_text(encoding = "utf-8")
    assert '"Q"(*(const uint8x8x2_t *)__a)' in text
    assert '"Q"(*(const int64x1x2_t *)__a)' in text           # the helper with a declaration more
    assert '"Q"(*(const float32x4x2_t *)__a)' in text
    assert '"=Q" (*(float32x4x2_t *)__a)' in text
    assert "(*__a)" not in text
    assert text.replace("(*(const uint8x8x2_t *)__a)", "(*__a)").replace("(*(const int64x1x2_t *)__a)", "(*__a)") \
               .replace("(*(const float32x4x2_t *)__a)", "(*__a)").replace("(*(float32x4x2_t *)__a)", "(*__a)") == HEADER

    # a second run changes nothing
    again = common_build.apply_source_fixes(str(root), fixes)
    assert again["applied"] == [] and again["checked"] == 2


def test_a_source_without_the_files_or_the_text_is_left_as_it_is(common_build, fixes, tmp_path):
    assert common_build.apply_source_fixes(str(tmp_path), fixes) == {"return": 0, "applied": [], "checked": 0,
                                                                      "not_here": []}
    other = "/* a later version */\nstatic inline void f(void) {}\n"
    root = tree(tmp_path, {VLD1: other})
    r = common_build.apply_source_fixes(str(root), fixes)
    assert r["applied"] == [] and r["checked"] == 1
    assert root.joinpath(*VLD1.split("/")).read_text(encoding = "utf-8") == other


def test_a_fix_for_another_architecture_is_passed_over(common_build, fixes, tmp_path):
    root = tree(tmp_path, {VLD1: HEADER})
    r = common_build.apply_source_fixes(str(root), fixes, facts = {"uarch": "amd64", "system": "linux"})
    assert r["applied"] == [] and r["not_here"] == ["neon-x2-operand-sizes"] and r["checked"] == 0
    assert root.joinpath(*VLD1.split("/")).read_text(encoding = "utf-8") == HEADER


def test_line_ends_are_kept_and_no_file_is_left_beside(common_build, tmp_path):
    fix = [{"name": "t", "files": ["a.h"], "rules": [{"regex": "old", "replace": "new"}]}]
    root = tree(tmp_path, {"a.h": "old\r\nkeep\r\n"})
    r = common_build.apply_source_fixes(str(root), fix)
    assert r["applied"] == [{"name": "t", "file": "a.h", "changes": 1}]
    assert (root / "a.h").read_bytes() == b"new\r\nkeep\r\n"
    assert sorted(p.name for p in root.iterdir()) == ["a.h"]


def test_a_rule_that_is_not_a_regular_expression_is_an_error(common_build, tmp_path):
    r = common_build.apply_source_fixes(str(tmp_path), [{"name": "bad", "files": ["a.h"], "rules": [{"regex": "("}]}])
    assert r["return"] == 1 and 'source fix "bad"' in r["error"]


def test_every_declared_fix_says_what_why_and_since(fixes):
    for fix in fixes:
        assert fix["name"] and fix["desc"] and fix["since"] and fix["files"] and fix["rules"]
        for rule in fix["rules"]:
            assert set(rule) == {"regex", "replace"}


def test_build_pytorch_applies_its_fixes_before_the_build():
    src = (REPO_ROOT / "program/build-pytorch/api_v1.py").read_text(encoding = "utf-8")
    assert "common_build.apply_source_fixes(git_repo, own.get('source_fixes') or []," in src
    assert src.index("apply_source_fixes") < src.index("_local['pip_install_env'] = env")
    assert "facts = {'uarch': _global['host']['os'].get('uarch'), 'system': uname}" in src
