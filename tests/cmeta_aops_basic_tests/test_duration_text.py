"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A duration for a person (category/task/api/ctask.py: duration_text): a session of an AI harness may stay open for
days, and the line "Duration:" at its end said bare seconds ("536831.0 sec"). Every harness task says it through the
one helper: 7.4s, 45s, 10m32s, 2h34m20s, 6d05h07m11s.
"""

import importlib.util
import pathlib
import re

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
HARNESS_TASKS = sorted(p for p in (REPO_ROOT / 'task').glob('run-*/api_v1.py') if 'Duration:' in p.read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def ctask():
    spec = importlib.util.spec_from_file_location('ctask_duration_under_test', str(REPO_ROOT / 'category' / 'task' / 'api' / 'ctask.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('seconds, text', [
    (0, '0.0s'),
    (0.04, '0.0s'),
    (7.44, '7.4s'),
    (9.94, '9.9s'),
    (9.96, '10s'),
    (45, '45s'),
    (59.4, '59s'),
    (59.6, '1m00s'),
    (632.3, '10m32s'),
    (3599.6, '1h00m00s'),
    (9260, '2h34m20s'),
    (86399.4, '23h59m59s'),
    (86399.6, '1d00h00m00s'),
    (86400, '1d00h00m00s'),
    (536831.0, '6d05h07m11s'),
    (100 * 86400 + 3661, '100d01h01m01s'),
])
def test_a_duration_reads_as_a_person_says_it(ctask, seconds, text):
    said = ctask.duration_text(seconds)
    assert said == text


@pytest.mark.parametrize('odd', [None, '', -5, float('nan'), float('inf'), 'soon', [], {}])
def test_what_is_no_duration_reads_as_nothing_and_never_raises(ctask, odd):
    said = ctask.duration_text(odd)
    assert said == '0.0s'


def test_a_number_as_text_is_taken_as_the_number(ctask):
    said = ctask.duration_text('9260')
    assert said == '2h34m20s'


def test_there_are_harness_tasks_to_look_at():
    names = [p.parent.name for p in HARNESS_TASKS]
    assert len(names) >= 9 and 'run-claude' in names and 'run-codex' in names, names


@pytest.mark.parametrize('path', HARNESS_TASKS, ids=lambda p: p.parent.name)
def test_every_harness_task_says_its_duration_through_the_helper(path):
    text = path.read_text(encoding='utf-8')
    lines = [line.strip() for line in text.splitlines() if 'Duration:' in line and 'print' in line]
    assert lines, path
    bare = [line for line in lines if re.search(r'\{duration[^}]*\}\s*sec', line)]
    assert not bare, (path.parent.name, bare)
    through = [line for line in lines if 'duration_text(' in line or '_seconds_text(' in line]
    assert through == lines, (path.parent.name, lines)
    assert re.search(r'^from task_c36be4b9314a45e0\.api\.ctask import .*\bduration_text\b', text, re.M), path.parent.name
