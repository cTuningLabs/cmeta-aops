"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A version a setup falls back to ("latest" could not be installed, the known one taken) that an earlier run installed
already is found in its cache entry and detected again - not downloaded into one more entry at every run (FastFlowLM
on an XDNA2 NPU, 2026-11-29: "latest" was 1.0.14, which tool/flm could not install yet, and 1.0.7 went into a new entry at
each run). Offline: upgrade.cached_installation with a stand-in for the cache's entries.
"""

import os
import types
from types import SimpleNamespace

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def upgrade_module():
    path = os.path.join(REPO_ROOT, 'task', 'setup', 'upgrade.py')
    up = types.ModuleType('setup_upgrade_fallback_reuse')
    up.__file__ = path
    with open(path, encoding = 'utf-8') as f:
        exec(compile(f.read(), path, 'exec'), up.__dict__)
    return up


def setup_with(entries):
    """A stand-in for the setup task: its cached_tools answers the entries kept under each name."""
    asked = []

    def cached_tools(ctx, name):
        asked.append(name)
        return entries.get(name, [])
    return SimpleNamespace(cached_tools = cached_tools), asked


def test_the_version_fallen_back_to_is_taken_from_its_entry():
    up = upgrade_module()
    setup, asked = setup_with({'flm': [{'path': '/cache/b/flm', 'version': '1.0.13'}, {'path': '/cache/a/flm', 'version': '1.0.7'}]})
    kwargs = {'name': 'flm,0d711a7bc3454056', 'tool_read': {'artifact_au': 'flm'}}

    # a program names the tool with its UID, "cx tool setup" by its alias: both names are looked under
    assert up.cached_installation(setup, {}, kwargs, '1.0.7') == '/cache/a/flm'
    assert asked == ['flm,0d711a7bc3454056', 'flm']


def test_only_that_very_version():
    up = upgrade_module()
    setup, _ = setup_with({'flm': [{'path': '/cache/b/flm', 'version': '1.0.13'}]})
    kwargs = {'name': 'flm', 'tool_read': {'artifact_au': 'flm'}}
    assert up.cached_installation(setup, {}, kwargs, '1.0.7') is None
    assert up.cached_installation(setup, {}, kwargs, '1.0') is None
