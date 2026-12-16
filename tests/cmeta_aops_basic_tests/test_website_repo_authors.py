"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Who a new repository of a website state names as its authors (task/run-website, 2026-12-16): the first preparation
creates the source and the input repositories of the state (their _cmr.yaml). They name the person who prepares the
state - CMETA_AUTHORS, the variable cMeta reads for the person at work (or the one its configuration names) - and
carry no authors line when nobody is named; never a fixed name. Offline: the task's hook file is loaded with a
stand-in for the task engine's base class, the repositories are folders of tmp_path.
"""

import pathlib
import types

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

IMPORT = '    from task_c36be4b9314a45e0.api.ctask import InitCTask\n'


@pytest.fixture(scope='module')
def CTask():
    path = REPO_ROOT / 'task' / 'run-website' / 'api_v1.py'
    source = path.read_text(encoding='utf-8')
    assert source.count(IMPORT) == 1
    namespace = {'__file__': str(path), '__name__': 'task_run_website_under_test'}
    exec(compile(source.replace(IMPORT, '    InitCTask = object\n'), str(path), 'exec'), namespace)
    return namespace['CTask']


def task(CTask, cfg=None):
    t = CTask.__new__(CTask)
    t.cm = types.SimpleNamespace(cfg=cfg if cfg is not None else {'env_var_cmeta_authors': 'CMETA_AUTHORS'})
    t.cmeta = {'uses_categories': {'repo': 'repo,f4f792ab40c7498f'}}
    return t


def seeded(t, folder):
    t.seed_repo(folder, 'website-probe-source')
    text = (folder / '_cmr.yaml').read_text(encoding='utf-8')
    return text, yaml.safe_load(text)


def test_the_person_who_prepares_the_state_is_its_author(CTask, tmp_path, monkeypatch):
    monkeypatch.setenv('CMETA_AUTHORS', 'Alice Example')
    text, meta = seeded(task(CTask), tmp_path / 'src')
    assert meta['authors'] == 'Alice Example'
    assert meta['artifact'].startswith('website-probe-source,') and meta['category'] == 'repo,f4f792ab40c7498f'
    assert text.count('authors:') == 1

    # a name YAML would read otherwise stays the same name
    monkeypatch.setenv('CMETA_AUTHORS', 'Zoë O\'Example: #1 "lab"')
    assert seeded(task(CTask), tmp_path / 'inputs')[1]['authors'] == 'Zoë O\'Example: #1 "lab"'


def test_nobody_named_no_authors_line(CTask, tmp_path, monkeypatch):
    monkeypatch.delenv('CMETA_AUTHORS', raising=False)
    text, meta = seeded(task(CTask), tmp_path / 'src')
    assert 'authors' not in text and set(meta) == {'artifact', 'category'}

    monkeypatch.setenv('CMETA_AUTHORS', '   ')
    text, meta = seeded(task(CTask), tmp_path / 'inputs')
    assert 'authors' not in text


def test_the_variable_the_configuration_names(CTask, tmp_path, monkeypatch):
    monkeypatch.setenv('CMETA_AUTHORS', 'Not This One')
    monkeypatch.setenv('MY_AUTHORS', 'Alice Example')
    assert seeded(task(CTask, {'env_var_cmeta_authors': 'MY_AUTHORS'}), tmp_path / 'a')[1]['authors'] == 'Alice Example'
    # an engine without a configuration: the usual variable
    assert seeded(task(CTask, {}), tmp_path / 'b')[1]['authors'] == 'Not This One'


def test_an_existing_repository_is_left_as_it_is(CTask, tmp_path, monkeypatch):
    monkeypatch.setenv('CMETA_AUTHORS', 'Alice Example')
    folder = tmp_path / 'src'
    folder.mkdir()
    (folder / '_cmr.yaml').write_text('artifact: kept,0123456789abcdef\ncategory: repo,f4f792ab40c7498f\n', encoding='utf-8')
    task(CTask).seed_repo(folder, 'website-probe-source')
    assert (folder / '_cmr.yaml').read_text(encoding='utf-8') == 'artifact: kept,0123456789abcdef\ncategory: repo,f4f792ab40c7498f\n'
