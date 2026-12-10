"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Tests of what the category mcp gained with its artifacts: a described server (mcp::cmeta) started by name, fewer
tools and another name for a door, a session kept to named repositories, the pointer from a name in the wrong
category, and the change of one member of a settings file that holds comments (how OpenCode is registered).

They READ the cMeta home they run in and write nothing.

    python -B -m pytest test_mcp_servers.py -q -p no:cacheprovider
"""

import importlib.util
import json
import os
import subprocess

import pytest

from cmeta import CMeta

HERE = os.path.dirname(os.path.abspath(__file__))
READ = ['whoami', 'repositories', 'categories', 'search', 'artifacts', 'get', 'files', 'file', 'graph', 'records']


def cx(*args, data = None, timeout = 300):
    return subprocess.run(['cx'] + list(args), input = data, capture_output = True, timeout = timeout,
                          stdin = None if data is not None else subprocess.DEVNULL)


def rpc(messages, *flags):
    """One `cx mcp serve` session: the messages in, the answers out."""
    data = b''.join(json.dumps(m).encode('utf-8') + b'\n' for m in messages)
    p = cx('mcp', 'serve', *flags, data = data)
    return p, [json.loads(line) for line in p.stdout.decode('utf-8').splitlines() if line.strip()]


def tool(name, *flags, **args):
    p, out = rpc([{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}], *flags)
    assert p.returncode == 0 and out, p.stderr.decode('utf-8', 'replace')[-600:]
    return out[0]['result']['structuredContent']


@pytest.fixture(scope = 'module')
def cm():
    return CMeta()


@pytest.fixture(scope = 'module')
def code():
    """The category's own module, for the functions that need no cMeta."""
    spec = importlib.util.spec_from_file_location('mcp_v1_under_test', os.path.join(os.path.dirname(HERE), 'api', 'v1.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def message(cm, msg, **caller):
    r = cm.access({'category': 'mcp', 'command': 'message', 'message': msg, 'con': False,
                   'caller': dict({'who': 'test', 'door': 'mcp', 'write': False}, **caller)})
    assert r['return'] == 0
    return r['response']


# ------------------------------------------------------------------ a described server
def test_the_servers_described_here_include_this_cmeta(cm):
    r = cm.access({'category': 'mcp', 'command': 'list', 'con': False})
    rows = {x['alias']: x for x in r['servers']}
    assert rows['cmeta']['kind'] == 'child'


def test_a_named_server_answers_with_its_own_title_and_guide():
    p, out = rpc([{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '0'}}}], 'cmeta')
    result = out[0]['result']
    assert result['serverInfo']['name'] == 'cmeta' and result['serverInfo']['title'] == 'cMeta on this machine'
    assert result['instructions'].startswith('cMeta keeps knowledge as artifacts') and '<site>/mcp' in result['instructions']


def test_a_named_server_offers_the_tools_its_artifact_names():
    p, out = rpc([{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}], 'cmeta')
    assert [t['name'] for t in out[0]['result']['tools']] == READ


def test_a_named_server_reads_under_the_ceiling_of_its_artifact():
    who = tool('whoami', 'cmeta')
    assert who['clearance'] == 'general' and who['write'] is False
    assert not any(r['repository'] == 'local' for r in who['repositories'])


def test_the_command_line_narrows_a_named_server():
    assert tool('whoami', 'cmeta', '--ceiling=public')['clearance'] == 'public'


def test_a_session_kept_to_named_repositories_reads_them_and_the_engine_only(cm):
    # the repository to name: the one that holds this category - asked of cMeta, whatever its name is here
    r = cm.access({'category': 'mcp', 'command': 'call', 'arg1': 'search', 'con': False,
                   'args': {'q': 'mcp', 'category': 'category', 'limit': 50}})
    mine = next(x['repository'] for x in r['rows'] if x['alias'] == 'mcp' and x['category'] == 'category')
    assert mine and mine != 'internal'
    r = tool('repositories', 'cmeta', '--repos=' + mine)
    assert {x['repository'] for x in r['repositories']} == {mine, 'internal'}
    r = tool('repositories', '--repos=' + mine)                     # without an artifact too
    assert {x['repository'] for x in r['repositories']} == {mine, 'internal'}


def test_a_repository_that_is_not_here_is_refused_not_guessed():
    p, out = rpc([{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}], 'cmeta', '--repos=no-such-repository')
    assert p.returncode != 0 and not out and 'is no repository here' in p.stderr.decode('utf-8', 'replace')


def test_a_name_that_is_no_server_is_refused():
    p, out = rpc([{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}], 'no-such-server')
    assert p.returncode != 0 and not out


def test_a_plain_serve_is_as_before():
    p, out = rpc([{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '0'}}}])
    assert out[0]['result']['serverInfo']['title'] == 'cMeta'
    assert tool('whoami')['clearance'] == ''                        # no ceiling: as a shell


# ------------------------------------------------------------------ what a door may change
def test_a_door_offers_fewer_tools_and_never_more(cm):
    r = message(cm, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, tools = ['search', 'get', 'no-such-tool'])
    assert [t['name'] for t in r['result']['tools']] == ['search', 'get']
    r = message(cm, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'whoami', 'arguments': {}}}, tools = ['search', 'get'])
    assert 'Unknown tool' in r['error']['message']


def test_a_door_answers_under_its_own_name_with_its_own_guide(cm):
    r = message(cm, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
                server = {'name': 'some-site', 'title': 'Some site'}, instructions = 'The guide of this place.')
    assert r['result']['serverInfo']['name'] == 'some-site' and r['result']['serverInfo']['title'] == 'Some site'
    assert r['result']['instructions'] == 'The guide of this place.'


# ------------------------------------------------------------------ a settings file with comments, changed in place
MINE = '''// my own settings
{
  "$schema": "https://example.org/config.json",
  // the theme I like
  "theme": "system",
  "mcp": {
    // a server of my own
    "mine": { "type": "local", "command": ["echo", "hi"], "enabled": false },
  },
}
'''
ENTRY = {'type': 'local', 'command': ['python', '-m', 'cmeta', '--home=D:\\a b', 'mcp', 'serve'], 'enabled': True}


def test_a_member_is_set_and_everything_else_stays(code):
    new = code._jsonc_set(MINE, ['mcp', 'cmeta'], ENTRY)
    data = code._jsonc_load(new)
    assert data['mcp']['cmeta'] == ENTRY and data['mcp']['mine']['command'] == ['echo', 'hi'] and data['theme'] == 'system'
    for line in ('// my own settings', '// the theme I like', '// a server of my own'):
        assert line in new


def test_taking_it_out_again_gives_the_file_back_as_it_was(code):
    new = code._jsonc_set(MINE, ['mcp', 'cmeta'], ENTRY)
    assert code._jsonc_set(new, ['mcp', 'cmeta'], None) == MINE


def test_setting_it_twice_replaces_it(code):
    once = code._jsonc_set(MINE, ['mcp', 'cmeta'], ENTRY)
    twice = code._jsonc_set(once, ['mcp', 'cmeta'], dict(ENTRY, enabled = False))
    assert code._jsonc_load(twice)['mcp']['cmeta']['enabled'] is False and twice.count('"cmeta":') == 1


@pytest.mark.parametrize('text', ['', '{}', '{\n}\n', '// nothing yet\n', '{ "theme": "dark" }', '{\n  "mcp": {}\n}\n',
                                  '{\r\n  "theme": "dark",\r\n}\r\n'])
def test_the_objects_on_the_way_are_made(code, text):
    new = code._jsonc_set(text, ['mcp', 'cmeta'], ENTRY)
    assert code._jsonc_load(new)['mcp']['cmeta'] == ENTRY
    if '\r\n' in text:
        assert '\n' not in new.replace('\r\n', '')                  # the line ends of the file are kept
    back = code._jsonc_load(code._jsonc_set(new, ['mcp', 'cmeta'], None))
    assert 'cmeta' not in (back.get('mcp') or {})


def test_the_last_member_goes_with_the_comma_before_it(code):
    text = '{\n  "mcp": {\n    "a": {"x": 1},\n    "cmeta": {"y": 2}\n  }\n}\n'
    new = code._jsonc_set(text, ['mcp', 'cmeta'], None)
    assert json.loads(new) == {'mcp': {'a': {'x': 1}}}


@pytest.mark.parametrize('text', ['{ "mcp": [1, 2] }', '{ "mcp": "text" }', '{ "a": ', '{ /* not closed', '[1, 2]'])
def test_a_file_that_is_not_what_it_should_be_is_refused(code, text):
    with pytest.raises(ValueError):
        code._jsonc_set(text, ['mcp', 'cmeta'], ENTRY)


def test_words_inside_strings_and_comments_are_not_taken_for_members(code):
    text = '{\n  // "mcp": {"cmeta": 1}\n  "note": "the \\"mcp\\": {} of a harness",\n  "mcp": {}\n}\n'
    new = code._jsonc_set(text, ['mcp', 'cmeta'], ENTRY)
    data = code._jsonc_load(new)
    assert data['mcp'] == {'cmeta': ENTRY} and data['note'] == 'the "mcp": {} of a harness'
    assert '// "mcp": {"cmeta": 1}' in new
