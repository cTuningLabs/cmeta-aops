"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A setup that installs one version for a range (">=3.12") puts that version into the request's own words too, which a
tool's install_uses read as {{params.version}}: tool/python's venv task then makes the venv of the version chosen,
not of the range (uv chose a newer Python than the one the setup then looked for: "version ... not found" at the first
run in a new home, the second run took that venv). Offline: upgrade.use_version_in_words on a stand-in context.
"""

import os
import types

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def upgrade_module():
    path = os.path.join(REPO_ROOT, 'task', 'setup', 'upgrade.py')
    up = types.ModuleType('setup_upgrade_range_in_words')
    up.__file__ = path
    with open(path, encoding = 'utf-8') as f:
        exec(compile(f.read(), path, 'exec'), up.__dict__)
    return up


def test_the_range_becomes_the_version_chosen():
    up = upgrade_module()
    ctx = {'tasks': {'params': {'name': 'python', 'version': '>=3.12', 'with': {'venv': True}}}}
    assert up.use_version_in_words(ctx, '>=3.12', '3.14.10') is True
    assert ctx['tasks']['params']['version'] == '3.14.10'
    assert ctx['tasks']['params']['with'] == {'venv': True}


def test_other_words_stay():
    up = upgrade_module()
    # the words say another version (set otherwise): kept
    ctx = {'tasks': {'params': {'version': '3.13.2'}}}
    assert up.use_version_in_words(ctx, '>=3.12', '3.14.10') is False
    assert ctx['tasks']['params']['version'] == '3.13.2'
    # no words, no version chosen: nothing changes, nothing fails
    assert up.use_version_in_words({'tasks': {}}, '>=3.12', '3.14.10') is False
    assert up.use_version_in_words({}, '>=3.12', '3.14.10') is False
    ctx = {'tasks': {'params': {'version': '>=3.12'}}}
    assert up.use_version_in_words(ctx, '>=3.12', None) is False and ctx['tasks']['params']['version'] == '>=3.12'
