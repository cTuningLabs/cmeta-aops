"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Tests of the category mcp: the actions from a shell (cx mcp tools / call), the MCP server over stdio in both
protocol eras (the revision 2026-07-28 and the ones with an `initialize` handshake), the scope of a caller, and the
rules of a message that came over HTTP (the command "message").

They READ the cMeta home they run in and write nothing: the artifact they look for is the category `mcp` itself.

    python -m pytest test_mcp.py -q -p no:cacheprovider
"""

import base64
import json
import subprocess

import pytest

from cmeta import CMeta

V = '2026-07-28'
P = 'io.modelcontextprotocol/'
MODERN = {'_meta': {P + 'protocolVersion': V, P + 'clientCapabilities': {}, P + 'clientInfo': {'name': 'test', 'version': '0'}}}
READ = ['whoami', 'repositories', 'categories', 'search', 'artifacts', 'get', 'files', 'file', 'graph', 'records']
ME = {'q': 'mcp', 'category': 'category', 'limit': 50}          # finds the category artifact of these tests


def cx(*args, data = None, timeout = 300):
    return subprocess.run(['cx'] + list(args), input = data, capture_output = True, timeout = timeout,
                          stdin = None if data is not None else subprocess.DEVNULL)


def rpc(messages, *flags):
    """One `cx mcp serve` session: the messages in, the answers out. Every line of its stdout must be JSON."""
    data = b''.join((m if isinstance(m, bytes) else json.dumps(m).encode('utf-8')) + b'\n' for m in messages)
    p = cx('mcp', 'serve', *flags, data = data)
    assert p.returncode == 0, p.stderr.decode('utf-8', 'replace')[-800:]
    out = [json.loads(line) for line in p.stdout.decode('utf-8').splitlines() if line.strip()]
    assert all(o.get('jsonrpc') == '2.0' for o in out)
    return out


def modern(method, mid, **params):
    return {'jsonrpc': '2.0', 'id': mid, 'method': method, 'params': dict(params, **json.loads(json.dumps(MODERN)))}


def legacy(method, mid, **params):
    return {'jsonrpc': '2.0', 'id': mid, 'method': method, 'params': params}


@pytest.fixture(scope = 'module')
def cm():
    return CMeta()


def call(cm, action, args = None, **more):
    return cm.access(dict({'category': 'mcp', 'command': 'call', 'arg1': action, 'args': args or {}, 'con': False}, **more))


def message(cm, msg, headers = None, **more):
    r = cm.access(dict({'category': 'mcp', 'command': 'message', 'message': msg, 'headers': headers, 'con': False}, **more))
    assert r['return'] == 0
    return r['response'], r['status']


############################################################ from a shell
def test_tools_lists_the_read_actions():
    p = cx('mcp', 'tools', '--schemas')
    assert p.returncode == 0, p.stderr
    tools = json.loads(p.stdout.decode('utf-8'))
    assert [t['name'] for t in tools] == READ
    for t in tools:
        assert t['inputSchema']['type'] == 'object' and t['description'] and t['title']
        assert t['annotations']['readOnlyHint'] is True


def test_call_from_a_shell_and_a_failure_has_an_exit_code():
    p = cx('mcp', 'call', 'search', '--query=mcp', '--cats=category', '--limit=50')
    assert p.returncode == 0, p.stderr
    rows = json.loads(p.stdout.decode('utf-8'))['rows']
    assert any(r['alias'] == 'mcp' and r['category'] == 'category' for r in rows)

    p = cx('mcp', 'call', 'get', '--cref=no-such-artifact-zzz')
    assert p.returncode == 16
    assert p.stdout.strip() == b''


############################################################ the actions
def test_search_get_files_file(cm):
    r = call(cm, 'search', ME)
    assert r['return'] == 0 and r['total'] >= 1
    row = next(x for x in r['rows'] if x['alias'] == 'mcp' and x['category'] == 'category')
    assert row['cref'].startswith('category::mcp,') and row['repository']

    g = call(cm, 'get', {'cref': row['cref']})
    assert g['return'] == 0 and g['alias'] == 'mcp' and g['cref'] == row['cref']
    assert g['meta'].get('artifact') == row['cref'].split(',')[-1]

    f = call(cm, 'files', {'cref': row['cref']})
    assert f['return'] == 0 and 'api/v1.py' in [x['path'] for x in f['files']]

    one = call(cm, 'file', {'cref': row['cref'], 'path': 'api/v1.py', 'max_kb': 1})
    assert one['return'] == 0 and len(one['text']) == 1000 and one['more'] is True and 'offset=1000' in one['hint']
    two = call(cm, 'file', {'cref': row['cref'], 'path': 'api/v1.py', 'max_kb': 1, 'offset': 1000})
    assert two['text'] and two['text'] != one['text']


def test_paging_says_when_there_is_more(cm):
    r = call(cm, 'search', {'limit': 1})
    assert r['return'] == 0 and len(r['rows']) == 1
    if r['total'] > 1:
        assert r['more'] is True and 'offset=1' in r['hint']


def test_repositories_categories_whoami_graph_records(cm):
    r = call(cm, 'repositories')
    assert r['return'] == 0 and r['repositories'] and r['artifacts'] > 0
    c = call(cm, 'categories')
    assert c['return'] == 0 and any(x['category'] == 'category' for x in c['categories'])
    w = call(cm, 'whoami')
    assert w['return'] == 0 and w['clearance'] == '' and w['write'] is True and w['repositories']

    row = next(x for x in call(cm, 'search', ME)['rows'] if x['alias'] == 'mcp' and x['category'] == 'category')
    g = call(cm, 'graph', {'cref': row['cref'], 'depth': 1})
    assert g['return'] == 0 and isinstance(g['nodes'], list)
    rec = call(cm, 'records', {'cref': row['cref']})
    assert rec['return'] == 0 and rec['records'] == [] and rec['total'] == 0


def test_failures_an_agent_can_act_on(cm):
    r = call(cm, 'get', {'cref': 'no-such-artifact-zzz'})
    assert r['return'] == 16 and r['code'] == 'not_found' and 'search' in r['hint']
    r = call(cm, 'get', {})
    assert r['return'] > 0 and r['code'] == 'bad_argument'
    r = call(cm, 'artifacts', {})
    assert r['return'] > 0 and r['code'] == 'bad_argument'
    r = call(cm, 'no-such-action')
    assert r['return'] > 0 and r['code'] == 'unknown_action' and 'search' in r['hint']


############################################################ the scope of a caller
def test_a_scope_narrows_what_is_read(cm):
    # cleared for public only, on a server where an unlabelled repository counts as general
    scope = {'clearance': 'public', 'default_sensitivity': 'general'}
    w = call(cm, 'whoami', scope = scope, caller = {'who': 'someone', 'door': 'test'})
    assert w['return'] == 0 and w['clearance'] == 'public' and w['who'] == 'someone' and w['write'] is False
    names = [x['repository'] for x in w['repositories']]
    assert 'local' not in names and all(x['read'] for x in w['repositories'])
    assert len(names) < len(call(cm, 'whoami')['repositories'])

    # the repository of these tests is unlabelled, so it is out of that scope: nothing of it is found or read
    row = next(x for x in call(cm, 'search', ME)['rows'] if x['alias'] == 'mcp' and x['category'] == 'category')
    r = call(cm, 'search', ME, scope = scope)
    assert r['return'] == 0 and not any(x['alias'] == 'mcp' and x['category'] == 'category' for x in r['rows'])
    assert call(cm, 'get', {'cref': row['cref']}, scope = scope)['return'] == 16
    assert call(cm, 'file', {'cref': row['cref'], 'path': 'api/v1.py'}, scope = scope)['return'] == 16

    # and the scope is gone after the call
    assert call(cm, 'get', {'cref': row['cref']})['return'] == 0


def names(w):
    return [x['repository'] for x in w['repositories']]


def test_the_ceiling_of_a_door(cm):
    # the server's owner reads everything, the machine's local repository too ...
    owner = {'clearance': 'personal', 'default_sensitivity': 'general'}
    w = call(cm, 'whoami', scope = owner)
    assert w['clearance'] == 'personal' and 'local' in names(w)

    # ... but through a door whose ceiling is "general" they read as a general person does
    w = call(cm, 'whoami', scope = owner, ceiling = 'general')
    assert w['clearance'] == 'general' and 'local' not in names(w)

    # a named grant opens a repository above the clearance - and does not reach over a ceiling
    granted = {'clearance': 'public', 'default_sensitivity': 'general', 'allow_repos': ['local']}
    assert 'local' in names(call(cm, 'whoami', scope = granted))
    assert 'local' not in names(call(cm, 'whoami', scope = granted, ceiling = 'highly-confidential'))

    # the lower of the two clearances holds
    assert call(cm, 'whoami', scope = {'clearance': 'public'}, ceiling = 'confidential')['clearance'] == 'public'

    # on one's own machine a ceiling narrows a session; a word that is no label is refused
    w = call(cm, 'whoami', ceiling = 'highly-confidential')
    assert w['clearance'] == 'highly-confidential' and 'local' not in names(w)
    r = call(cm, 'whoami', ceiling = 'top-secret')
    assert r['return'] > 0 and r['code'] == 'bad_scope'


def test_a_repositorys_registry_record_is_no_way_around_a_scope(cm):
    # the record of a repository (category repo) has the whole repository as its folder: on one's own machine it
    # is an artifact like another ...
    assert call(cm, 'get', {'cref': 'repo::local'})['return'] == 0

    # ... and under a scope it is not served: not the record of a repository the scope hides, nor of one it reads
    for scope in ({'clearance': 'public', 'default_sensitivity': 'general'}, {'hide_repos': ['local']},
                  {'clearance': 'personal'}):
        for cref in ('repo::local', 'repo::internal'):
            for action, args in (('get', {}), ('files', {}), ('file', {'path': '_cmr.yaml'}), ('records', {}),
                                 ('graph', {})):
                r = call(cm, action, dict(args, cref = cref), scope = scope)
                assert r['return'] == 16 and r['code'] == 'not_found', (scope, cref, action, r)
        r = call(cm, 'search', {'category': 'repo', 'limit': 100}, scope = scope)
        assert r['return'] == 0 and r['rows'] == [], (scope, r)
    assert call(cm, 'get', {'cref': 'repo::local'}, ceiling = 'general')['return'] == 16


def test_an_unknown_clearance_is_refused(cm):
    r = call(cm, 'whoami', scope = {'clearance': 'everything-please'})
    assert r['return'] > 0 and r['code'] == 'bad_scope'


def test_a_caller_that_may_not_write_sees_only_read_actions(cm):
    r = cm.access({'category': 'mcp', 'command': 'tools', 'caller': {'who': 'x', 'write': False}, 'con': False})
    assert [t['name'] for t in r['tools']] == READ


############################################################ stdio, the legacy era
def test_stdio_with_the_initialize_handshake():
    out = rpc([legacy('initialize', 1, protocolVersion = '2025-06-18', capabilities = {},
                      clientInfo = {'name': 'test', 'version': '0'}),
               {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
               legacy('tools/list', 2),
               legacy('tools/call', 3, name = 'search', arguments = ME),
               legacy('ping', 4),
               legacy('tools/call', 5, name = 'get', arguments = {'cref': 'no-such-artifact-zzz'}),
               legacy('tools/call', 6, name = 'no-such-tool', arguments = {}),
               legacy('resources/list', 7)])
    assert [o['id'] for o in out] == [1, 2, 3, 4, 5, 6, 7]         # the notification got no answer
    init = out[0]['result']
    assert init['protocolVersion'] == '2025-06-18' and init['serverInfo']['name'] == 'cmeta'
    assert init['capabilities'] == {'tools': {'listChanged': False}} and init['instructions']
    assert 'resultType' not in init
    assert [t['name'] for t in out[1]['result']['tools']] == READ
    found = out[2]['result']
    assert found['isError'] is False and found['content'][0]['type'] == 'text'
    assert json.loads(found['content'][0]['text']) == found['structuredContent']
    assert any(r['alias'] == 'mcp' for r in found['structuredContent']['rows'])
    assert out[3]['result'] == {}
    failed = out[4]['result']
    assert failed['isError'] is True and failed['structuredContent']['code'] == 'not_found'
    assert out[5]['error']['code'] == -32602 and 'Unknown tool' in out[5]['error']['message']
    assert out[6]['error']['code'] == -32601


def test_stdio_an_unknown_legacy_version_gets_the_newest_legacy_one():
    out = rpc([legacy('initialize', 1, protocolVersion = '1999-01-01', capabilities = {})])
    assert out[0]['result']['protocolVersion'] == '2025-11-25'


############################################################ stdio, the modern era
def test_stdio_without_a_handshake():
    out = rpc([modern('server/discover', 'd'),
               modern('tools/list', 1),
               modern('tools/call', 2, name = 'whoami', arguments = {})])
    d = out[0]['result']
    assert out[0]['id'] == 'd' and d['resultType'] == 'complete'
    assert V in d['supportedVersions'] and '2025-11-25' in d['supportedVersions']
    assert d['capabilities'] == {'tools': {'listChanged': False}} and d['instructions']
    assert d['_meta'][P + 'serverInfo']['name'] == 'cmeta'
    assert out[1]['result']['resultType'] == 'complete' and [t['name'] for t in out[1]['result']['tools']] == READ
    who = out[2]['result']
    assert who['resultType'] == 'complete' and who['isError'] is False and who['structuredContent']['door'] == 'stdio'

    # the two answers a tool may keep say for how long and for whom; the result of a call does not
    assert d['ttlMs'] >= 0 and d['cacheScope'] == 'private'
    assert out[1]['result']['ttlMs'] >= 0 and out[1]['result']['cacheScope'] == 'private'
    assert 'ttlMs' not in who and 'cacheScope' not in who


def test_stdio_modern_errors():
    bad_version = modern('tools/list', 1)
    bad_version['params']['_meta'][P + 'protocolVersion'] = '1900-01-01'
    no_caps = modern('tools/list', 2)
    del no_caps['params']['_meta'][P + 'clientCapabilities']
    out = rpc([bad_version, no_caps,
               modern('no/such-method', 3),
               legacy('server/discover', 4),
               b'this is not json',
               modern('tools/call', 5, name = 'no-such-tool', arguments = {}),
               [modern('ping', 6)]])
    assert out[0]['error']['code'] == -32022
    assert out[0]['error']['data']['requested'] == '1900-01-01' and V in out[0]['error']['data']['supported']
    assert out[1]['error']['code'] == -32602
    assert out[2]['error']['code'] == -32601
    assert out[3]['error']['code'] == -32602
    assert out[4]['error']['code'] == -32700 and 'id' not in out[4]
    assert out[5]['error']['code'] == -32602
    assert out[6]['error']['code'] == -32600                         # a batch is not a message


def test_stdio_serves_both_eras_in_one_process():
    out = rpc([legacy('initialize', 1, protocolVersion = '2025-11-25', capabilities = {}),
               modern('tools/list', 2),
               legacy('tools/list', 3)])
    assert 'resultType' not in out[0]['result']
    assert out[1]['result']['resultType'] == 'complete'
    assert 'resultType' not in out[2]['result']


def test_stdio_read_only_and_a_narrowed_session():
    out = rpc([modern('tools/call', 1, name = 'whoami', arguments = {})], '--read_only')
    assert out[0]['result']['structuredContent']['write'] is False
    out = rpc([modern('tools/call', 1, name = 'whoami', arguments = {})], '--scope.clearance=public',
              '--scope.default_sensitivity=general')
    assert out[0]['result']['structuredContent']['clearance'] == 'public'
    out = rpc([modern('tools/call', 1, name = 'whoami', arguments = {})], '--ceiling=general')
    who = out[0]['result']['structuredContent']
    assert who['clearance'] == 'general' and 'local' not in [x['repository'] for x in who['repositories']]


############################################################ a message over HTTP
def headers(msg, **more):
    h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
         'MCP-Protocol-Version': V, 'Mcp-Method': msg['method']}
    if msg['method'] == 'tools/call':
        h['Mcp-Name'] = msg['params']['name']
    h.update(more)
    return h


def test_http_a_modern_request(cm):
    msg = modern('tools/list', 1)
    r, status = message(cm, msg, headers(msg))
    assert status == 200 and r['result']['resultType'] == 'complete' and len(r['result']['tools']) == len(READ)

    msg = modern('tools/call', 2, name = 'search', arguments = ME)
    r, status = message(cm, json.dumps(msg), headers(msg))             # the body as text works too
    assert status == 200 and r['result']['isError'] is False

    # the name may travel in MCP's base64 form
    h = headers(msg, **{'Mcp-Name': '=?base64?%s?=' % base64.b64encode(b'search').decode('ascii')})
    assert message(cm, msg, h)[1] == 200


def test_http_headers_must_say_what_the_body_says(cm):
    msg = modern('tools/call', 1, name = 'search', arguments = ME)
    for h in (headers(msg, **{'Mcp-Method': 'tools/list'}), headers(msg, **{'Mcp-Name': 'get'}),
              headers(msg, **{'MCP-Protocol-Version': '2025-11-25'})):
        r, status = message(cm, msg, h)
        assert status == 400 and r['error']['code'] == -32020
    h = headers(msg)
    del h['Mcp-Name']
    r, status = message(cm, msg, h)
    assert status == 400 and r['error']['code'] == -32020


def test_http_statuses(cm):
    msg = modern('no/such-method', 1)
    r, status = message(cm, msg, headers(msg))
    assert status == 404 and r['error']['code'] == -32601

    msg = modern('tools/list', 2)
    msg['params']['_meta'][P + 'protocolVersion'] = '2030-01-01'
    r, status = message(cm, msg, headers(msg, **{'MCP-Protocol-Version': '2030-01-01'}))
    assert status == 400 and r['error']['code'] == -32022

    r, status = message(cm, {'jsonrpc': '2.0', 'method': 'notifications/initialized'}, {})
    assert r is None and status == 202

    r, status = message(cm, 'not json at all', {})
    assert status == 400 and r['error']['code'] == -32700


def test_http_a_legacy_client(cm):
    r, status = message(cm, legacy('initialize', 1, protocolVersion = '2025-11-25', capabilities = {}),
                        {'Content-Type': 'application/json'})
    assert status == 200 and r['result']['protocolVersion'] == '2025-11-25'
    r, status = message(cm, legacy('tools/list', 2), {'MCP-Protocol-Version': '2025-11-25'})
    assert status == 200 and len(r['result']['tools']) == len(READ) and 'resultType' not in r['result']


# What the schema of the revision 2026-07-28 requires of each result (DiscoverResult, ListToolsResult and
# CallToolResult of the specification's schema/2026-07-28/schema.json). A tool that checks an answer against the
# schema refuses one that lacks a field: "Couldn't reload tools from the server" (2026-12-06).
REQUIRED = {'server/discover': {'resultType', 'supportedVersions', 'capabilities', 'ttlMs', 'cacheScope'},
            'tools/list': {'resultType', 'tools', 'ttlMs', 'cacheScope'},
            'tools/call': {'resultType', 'content'}}


def test_http_modern_answers_hold_what_the_schema_requires(cm):
    for method, more in (('server/discover', {}), ('tools/list', {}),
                         ('tools/call', {'name': 'whoami', 'arguments': {}})):
        msg = modern(method, 1, **more)
        r, status = message(cm, msg, headers(msg))
        result = r['result']
        assert status == 200 and REQUIRED[method] <= set(result), (method, sorted(REQUIRED[method] - set(result)))
        assert result['resultType'] == 'complete'
        assert {'name', 'version'} <= set(result['_meta'][P + 'serverInfo'])

        if 'ttlMs' in REQUIRED[method]:
            # how long a tool may keep the answer, and for whom: the tools depend on who asks
            assert type(result['ttlMs']) is int and result['ttlMs'] >= 0
            assert result['cacheScope'] == 'private'
        else:
            assert 'ttlMs' not in result and 'cacheScope' not in result


def test_http_legacy_answers_stay_as_they_were(cm):
    # the earlier revisions know none of these fields: their answers are unchanged
    newer = {'ttlMs', 'cacheScope', 'resultType'}
    r, status = message(cm, legacy('initialize', 1, protocolVersion = '2025-11-25', capabilities = {}),
                        {'Content-Type': 'application/json'})
    assert status == 200 and not newer & set(r['result'])
    r, status = message(cm, legacy('tools/list', 2), {'MCP-Protocol-Version': '2025-11-25'})
    assert status == 200 and not newer & set(r['result'])


def test_http_the_scope_of_the_caller_holds(cm):
    scope = {'clearance': 'public', 'default_sensitivity': 'general'}
    msg = modern('tools/call', 1, name = 'search', arguments = ME)
    r, status = message(cm, msg, headers(msg), scope = scope, caller = {'who': 'someone', 'door': 'mcp'})
    assert status == 200 and not any(x['alias'] == 'mcp' and x['category'] == 'category'
                                     for x in r['result']['structuredContent']['rows'])


def test_a_message_says_what_was_asked_for_the_hosts_log(cm):
    def said(msg, h = None):
        r = cm.access({'category': 'mcp', 'command': 'message', 'message': msg, 'headers': h, 'con': False})
        assert r['return'] == 0
        return r['said']

    # the method, the tool and the outcome: never an argument or an answer
    msg = modern('tools/call', 1, name = 'search', arguments = dict(ME, q = 'a-word-nobody-logs'))
    s = said(msg, headers(msg))
    assert s == {'method': 'tools/call', 'tool': 'search', 'version': V, 'outcome': 'ok'}

    msg = modern('tools/call', 2, name = 'get', arguments = {'cref': 'category::no-such-artifact-anywhere'})
    s = said(msg, headers(msg))
    assert s['tool'] == 'get' and s['outcome'].startswith('the action failed (')

    s = said(legacy('initialize', 3, protocolVersion = '2025-11-25', capabilities = {}), {})
    assert s == {'method': 'initialize', 'tool': '', 'version': '2025-11-25', 'outcome': 'ok'}
    assert said(legacy('tools/list', 4), {}) == {'method': 'tools/list', 'tool': '', 'version': '', 'outcome': 'ok'}
    assert said({'jsonrpc': '2.0', 'method': 'notifications/initialized'}, {})['outcome'] == 'a notification'
    assert said(legacy('resources/list', 5), {}) == {'method': 'resources/list', 'tool': '', 'version': '', 'outcome': 'error -32601'}
    assert said('not json at all', {}) == {'method': '', 'tool': '', 'version': '', 'outcome': 'error -32700'}

    # a caller's own words are cut and cleaned before they reach a log
    s = said(legacy('x' * 200 + '\n[mcp] a line of its own', 6), {})
    assert len(s['method']) == 60 and '\n' not in s['method']
    s = said(legacy('tools/call', 7, name = 'sea\nrch\x1b[0m', arguments = {}), {})
    assert s['tool'] == 'search[0m'
