"""
The task run-pi without Pi and without a model: its code is loaded by its path, with the real helpers of the task
category of cmeta-aops (found through cMeta: cx utils find_by_cid), and what is tested are its rules - how a pi is
started, what a version of pi can do, how a gateway becomes providers of one run (where a key travels, which wire a
model goes to), how the JSON event stream becomes text and statistics, and the runs themselves with a stand-in for the
program (the command lines, the prompt on stdin, a failed run, an interactive session).

    python -m pytest task/run-pi/tests -q -p no:cacheprovider --basetemp=<a scratch folder>

The event lines and the session shapes are those of Pi 1.6.0 (a run of the real program against a stand-in model,
2026-11-24). The real program is tried by "cx tool setup pi" / "cx tool run pi -- --version" on each system.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TASK = os.path.dirname(HERE)
AOPS = 'repo::ctuninglabs@cmeta-aops,3cb4ee4f444048f6'


def aops_ctask():
    """category/task/api/ctask.py of the cmeta-aops this machine's cMeta has plugged, or '' with the reason."""
    cx = shutil.which('cx')
    if not cx:
        return '', 'no cx on the PATH'
    # this machine's cMeta: a virtual environment of the test runner (uv run --with ...) would give cx a home of its own
    env = {k: v for k, v in os.environ.items() if k != 'VIRTUAL_ENV'}
    p = subprocess.run([cx, 'utils', 'find_by_cid', AOPS], stdin = subprocess.DEVNULL, stdout = subprocess.PIPE,
                       stderr = subprocess.DEVNULL, env = env)
    lines = [x.strip() for x in p.stdout.decode('utf-8', 'replace').splitlines() if x.strip()]
    path = os.path.join(lines[-1], 'category', 'task', 'api', 'ctask.py') if lines else ''
    return (path, '') if path and os.path.isfile(path) else ('', 'cx utils find_by_cid %s gave no folder with the task category' % AOPS)


@pytest.fixture(scope = 'session')
def module():
    """api_v1.py of the task, loaded with the task category's own helpers (ctask.py needs no cMeta to load)."""
    path, why = aops_ctask()
    if not path:
        pytest.skip('the task category of cmeta-aops is not found here: ' + why)
    spec = importlib.util.spec_from_file_location('ctask_for_run_pi', path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    for name in ('task_c36be4b9314a45e0', 'task_c36be4b9314a45e0.api'):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules['task_c36be4b9314a45e0.api.ctask'] = base
    sys.modules['task_c36be4b9314a45e0.api'].ctask = base
    spec = importlib.util.spec_from_file_location('run_pi_under_test', os.path.join(TASK, 'api_v1.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def environment():
    """The environment as it was, put back after a test: the task changes its own process's (a gateway's variables,
    the provider variables a login run drops, the generator record)."""
    before = dict(os.environ)
    for name in [n for n in os.environ if n.startswith(('CMETA_', 'ANTHROPIC_', 'OPENAI_', 'PI_'))]:
        del os.environ[name]
    yield os.environ
    os.environ.clear()
    os.environ.update(before)


# ------------------------------------------------------------------------------------------ small rules
def test_versions_and_flags(module):
    assert module.version_tuple('1.6.0\n') == (1, 6, 0) and module.version_tuple('pi v0.76.12') == (0, 76, 12)
    assert module.version_tuple('') is None and module.version_tuple('1.6') is None

    # the version pi printed: a line of its own, on stdout or (an older pi) on stderr - never a number inside other words
    assert module.said_version(['1.6.0\n', '']) == (1, 6, 0) and module.said_version(['', '0.73.1\n']) == (0, 73, 1)
    assert module.said_version(['', 'a warning about Node.js 24.18.0\n0.73.1\n']) == (0, 73, 1)
    assert module.said_version(['', 'a warning about Node.js 24.18.0\n']) is None and module.said_version([]) is None
    flags = ['--thinking', 'high', '--model=acme/claude-x', '-e', 'x.ts']
    assert module._flag_value(flags, ('--model',)) == 'acme/claude-x' and module._flag_value(flags, ('--thinking',)) == 'high'
    assert module._flag_value(flags, ('--provider',)) == ''
    assert module._without_flag(flags, ('--model',)) == (['--thinking', 'high', '-e', 'x.ts'], ['--model=acme/claude-x'])
    assert module._without_flag(flags, ('--thinking',)) == (['--model=acme/claude-x', '-e', 'x.ts'], ['--thinking', 'high'])


def test_how_a_pi_is_started(module, tmp_path):
    bin_dir = tmp_path / 'content' / 'bin'
    bin_dir.mkdir(parents = True)
    pi = str(bin_dir / 'pi.cmd')
    assert module.launch_of(pi) == ([pi], [], {})                                   # a pi of the user's: as it is

    node, script = tmp_path / 'node.exe', tmp_path / 'cli.js'
    node.write_text('')
    script.write_text('')
    record = {'node': str(node), 'script': str(script), 'path_first': ['C:\\Git\\bin', str(tmp_path)],
              'env_defaults': {'PI_SKIP_VERSION_CHECK': '1', 'PI_TELEMETRY': '0'}, 'version': '1.6.0'}
    (bin_dir / module.LAUNCH_RECORD).write_text(json.dumps(record))
    assert module.launch_of(pi) == ([str(node), str(script)], ['C:\\Git\\bin', str(tmp_path)],
                                    {'PI_SKIP_VERSION_CHECK': '1', 'PI_TELEMETRY': '0'})  # the pi of cMeta: no shell in between

    node.unlink()                                                                   # its Node.js is gone: the launcher says so itself
    assert module.launch_of(pi) == ([pi], [], {})
    (bin_dir / module.LAUNCH_RECORD).write_text('not json')
    assert module.launch_of(pi) == ([pi], [], {})


def test_the_environment_of_a_run(module):
    sep = os.pathsep
    env = module.run_environment(['/git/bin', '/node'], {'PI_TELEMETRY': '0', 'PI_SKIP_VERSION_CHECK': '1'},
                                 {'PATH': '/usr/bin' + sep + '/node', 'PI_TELEMETRY': '1'})
    assert env['PATH'] == sep.join(['/git/bin', '/usr/bin', '/node'])               # a folder that is there is not added again
    assert env['PI_TELEMETRY'] == '1' and env['PI_SKIP_VERSION_CHECK'] == '1'       # the caller's word stays
    assert module.run_environment([], {}, {'Path': 'a'}) == {'Path': 'a'}


def test_git_bash_is_asked_of_git_itself(module, tmp_path):
    root = tmp_path / 'Git'
    (root / 'bin').mkdir(parents = True)
    (root / 'bin' / 'bash.exe').write_text('')
    answer = lambda text: (lambda *a, **k: types.SimpleNamespace(stdout = text.encode()))
    exec_path = str(root / 'mingw64' / 'libexec' / 'git-core').replace('\\', '/')
    assert module.git_bash_dir('git', run = answer(exec_path + '\n')) == str(root / 'bin')
    (root / 'bin' / 'bash.exe').unlink()                                            # a git without a bash of its own
    assert module.git_bash_dir('git', run = answer(exec_path + '\n')) == ''
    assert module.git_bash_dir('git', run = answer('')) == ''

    def missing(*a, **k):
        raise OSError('no such program')
    assert module.git_bash_dir('git', run = missing) == ''


# ------------------------------------------------------------------------------------------ a gateway's providers
WIRES = {'anthropic': '/anthropic', 'openai': '/openai/v1'}


def test_a_gateway_with_both_wires_and_a_key_in_a_header_of_its_own(module):
    headers = {'x-api-key': 'KEY-VALUE', 'x-client-key': 'CLIENT-VALUE', 'x-run': 'project=p'}
    p = module.gateway_providers('acme', 'http://gw:8401/acme/', WIRES, headers,
                                 {'anthropic': ['claude-x', 'claude-y'], 'openai': ['gpt-x', 'claude-x']}, default = 'claude-y')
    assert 'error' not in p and (p['provider'], p['model'], p['wire']) == ('acme', 'claude-y', 'anthropic')
    ant, oai = p['providers']
    assert (ant['id'], oai['id']) == ('acme', 'acme-openai')                        # the names OpenCode's providers get
    assert ant['config']['baseUrl'] == 'http://gw:8401/acme/anthropic' and ant['config']['api'] == 'anthropic-messages'
    assert oai['config']['baseUrl'] == 'http://gw:8401/acme/openai/v1' and oai['config']['api'] == 'openai-completions'
    assert [m['id'] for m in ant['config']['models']] == ['claude-x', 'claude-y']
    assert [m['id'] for m in oai['config']['models']] == ['gpt-x', 'claude-x']

    # the values are in variables; what pi is given names the variables only
    assert p['env'] == {'CMETA_PI_GATEWAY_HEADER_1': 'KEY-VALUE', 'CMETA_PI_GATEWAY_HEADER_2': 'CLIENT-VALUE',
                        'CMETA_PI_GATEWAY_HEADER_3': 'project=p'}
    text = json.dumps(p['providers'])
    assert 'KEY-VALUE' not in text and 'CLIENT-VALUE' not in text

    # the anthropic wire sends x-api-key by itself: pi's key there; the openai wire gets it as a header beside a placeholder
    assert ant['config']['apiKey'] == '$CMETA_PI_GATEWAY_HEADER_1'
    assert ant['config']['headers'] == {'x-client-key': '$CMETA_PI_GATEWAY_HEADER_2', 'x-run': '$CMETA_PI_GATEWAY_HEADER_3'}
    assert oai['config']['apiKey'] == 'local'
    assert oai['config']['headers'] == {'x-api-key': '$CMETA_PI_GATEWAY_HEADER_1', 'x-client-key': '$CMETA_PI_GATEWAY_HEADER_2',
                                        'x-run': '$CMETA_PI_GATEWAY_HEADER_3'}
    model = ant['config']['models'][0]
    assert model['reasoning'] is False and model['contextWindow'] == 128000 and model['maxTokens'] == 16384 and model['input'] == ['text']


def test_which_wire_a_model_goes_to(module):
    lists = {'anthropic': ['claude-x'], 'openai': ['gpt-x', 'Qwen/Qwen3-8B', 'both'], }
    go = lambda model = '', default = '', catalogs = lists, wires = WIRES: module.gateway_providers(
        'acme', 'http://gw', wires, {}, catalogs, model = model, default = default)
    place = lambda p: (p['provider'], p['model'])
    assert place(go('gpt-x')) == ('acme-openai', 'gpt-x')                           # the one catalog that lists it
    assert place(go('claude-x')) == ('acme', 'claude-x')
    assert place(go('Qwen/Qwen3-8B')) == ('acme-openai', 'Qwen/Qwen3-8B')           # a slash is part of an id, no provider
    assert place(go('acme-openai/Qwen/Qwen3-8B')) == ('acme-openai', 'Qwen/Qwen3-8B')
    assert place(go('acme/gpt-x')) == ('acme', 'gpt-x')                             # a provider named in front decides
    assert place(go('claude-new')) == ('acme', 'claude-new')                        # listed nowhere: claude* to the anthropic wire
    assert place(go('llama-new')) == ('acme-openai', 'llama-new')                   # ... anything else to the openai wire
    assert place(go('both', catalogs = {'anthropic': ['both'], 'openai': ['both']})) == ('acme-openai', 'both')
    assert place(go('gpt-x', default = 'claude-x')) == ('acme-openai', 'gpt-x')     # the run's model before the declared one
    assert place(go(default = 'claude-x')) == ('acme', 'claude-x')
    assert place(go()) == ('acme', 'claude-x')                                      # none named: the first of the first catalog
    assert place(go(catalogs = {'openai': ['gpt-x']})) == ('acme-openai', 'gpt-x')

    # a model the catalog does not list is registered where it goes, so that pi knows it
    p = go('llama-new')
    assert [m['id'] for m in p['providers'][1]['config']['models']] == ['gpt-x', 'Qwen/Qwen3-8B', 'both', 'llama-new']
    assert [m['id'] for m in p['providers'][0]['config']['models']] == ['claude-x']

    # one wire only: the provider has the gateway's own name
    assert place(go('anything', wires = {'openai': '/v1'}, catalogs = {})) == ('acme', 'anything')
    assert place(go('anything', wires = {'anthropic': ''}, catalogs = {})) == ('acme', 'anything')

    # nothing to run with is said, never chosen
    assert 'no model for pi' in go(catalogs = {})['error']
    assert 'pi speaks the anthropic or the openai wire' in go('x', wires = {'gemini': '/v1'})['error']


def test_a_bearer_key_and_no_key(module):
    p = module.gateway_providers('acme', 'http://gw', WIRES, {'Authorization': 'Bearer KEY-VALUE'}, {}, model = 'gpt-x', reasoning = True,
                                 context_window = 32000, max_tokens = 4096)
    ant, oai = p['providers']
    assert p['env'] == {'CMETA_PI_GATEWAY_HEADER_1': 'Bearer KEY-VALUE', 'CMETA_AI_GATEWAY_KEY': 'KEY-VALUE'}

    # the openai wire sends "Authorization: Bearer <pi's key>" by itself; the anthropic wire gets the header beside it
    assert oai['config']['apiKey'] == '$CMETA_AI_GATEWAY_KEY' and 'headers' not in oai['config']
    assert ant['config']['apiKey'] == '$CMETA_AI_GATEWAY_KEY' and ant['config']['headers'] == {'Authorization': '$CMETA_PI_GATEWAY_HEADER_1'}
    model = oai['config']['models'][0]
    assert model['reasoning'] is True and model['contextWindow'] == 32000 and model['maxTokens'] == 4096

    # a pi older than 0.77.0 reads a variable by its bare name
    p = module.gateway_providers('acme', 'http://gw', WIRES, {'Authorization': 'Bearer KEY-VALUE', 'x-client-key': 'C'}, {}, model = 'gpt-x', bare_names = True)
    ant, oai = p['providers']
    assert oai['config']['apiKey'] == 'CMETA_AI_GATEWAY_KEY' and oai['config']['headers'] == {'x-client-key': 'CMETA_PI_GATEWAY_HEADER_2'}
    assert ant['config']['headers'] == {'Authorization': 'CMETA_PI_GATEWAY_HEADER_1', 'x-client-key': 'CMETA_PI_GATEWAY_HEADER_2'}
    assert 'KEY-VALUE' not in json.dumps(p['providers'])

    p = module.gateway_providers('local', 'http://127.0.0.1:8080', {'openai': '/v1', 'anthropic': ''}, {}, {'openai': ['qwen']})
    assert p['env'] == {} and [x['config']['apiKey'] for x in p['providers']] == ['local', 'local']
    assert all('headers' not in x['config'] for x in p['providers'])
    assert [x['config']['baseUrl'] for x in p['providers']] == ['http://127.0.0.1:8080', 'http://127.0.0.1:8080/v1']
    assert (p['provider'], p['model']) == ('local-openai', 'qwen')


def test_the_extension_reads_the_variable_the_task_writes(module):
    assert os.path.isfile(module.EXTENSION_FILE)
    with open(module.EXTENSION_FILE, encoding = 'utf-8') as f:
        text = f.read()
    assert 'process.env.' + module.PROVIDERS_VAR in text and 'pi.registerProvider(p.id, p.config)' in text


# ------------------------------------------------------------------------------------------ the JSON event stream
USAGE = lambda i, o: {'input': i, 'output': o, 'cacheRead': 0, 'cacheWrite': 0, 'reasoning': 0, 'totalTokens': i + o,
                      'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0, 'total': 0.001}}
SID = '11111111-2222-3333-4444-555555555555'
RUN = [
    "Warning: No project session found with id '%s'; creating a new session with that id." % SID,
    {'type': 'session', 'version': 3, 'id': SID, 'timestamp': '2026-11-24T12:36:22.833Z', 'cwd': '/work'},
    {'type': 'agent_start'},
    {'type': 'turn_start'},
    {'type': 'message_start', 'message': {'role': 'system', 'content': ''}},
    {'type': 'message_end', 'message': {'role': 'system', 'content': ''}},
    {'type': 'message_end', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'Run the command.'}]}},
    {'type': 'message_start', 'message': {'role': 'assistant', 'content': [], 'stopReason': 'pending'}},
    {'type': 'message_update', 'usage': USAGE(0, 0), 'assistantMessageEvent': {'type': 'text_start', 'contentIndex': 0}},
    {'type': 'message_update', 'usage': USAGE(0, 0), 'assistantMessageEvent': {'type': 'text_delta', 'contentIndex': 0, 'delta': 'I run '}},
    {'type': 'message_update', 'usage': USAGE(0, 0), 'assistantMessageEvent': {'type': 'text_delta', 'contentIndex': 0, 'delta': 'a command.'}},
    {'type': 'message_update', 'usage': USAGE(0, 0), 'assistantMessageEvent': {'type': 'toolcall_start', 'contentIndex': 1, 'id': 'call_1', 'toolName': 'bash'}},
    {'type': 'message_end', 'message': {'role': 'assistant', 'provider': 'gw', 'model': 'mock-model', 'stopReason': 'toolUse', 'usage': USAGE(30, 9),
                                        'content': [{'type': 'text', 'text': 'I run a command.'},
                                                    {'type': 'toolCall', 'id': 'call_1', 'name': 'bash', 'arguments': {'command': 'echo it-works'}}]}},
    {'type': 'tool_execution_start', 'toolCallId': 'call_1', 'toolName': 'bash', 'args': {'command': 'echo it-works'}},
    {'type': 'tool_execution_update', 'toolCallId': 'call_1', 'toolName': 'bash', 'args': {}, 'partialResult': {}},
    {'type': 'tool_execution_end', 'toolCallId': 'call_1', 'toolName': 'bash', 'isError': False, 'durationMs': 51,
     'result': {'content': [{'type': 'text', 'text': 'it-works\n'}]}},
    {'type': 'message_end', 'message': {'role': 'toolResult', 'toolCallId': 'call_1', 'content': [{'type': 'text', 'text': 'it-works\n'}]}},
    {'type': 'turn_end', 'message': {}, 'toolResults': []},
    {'type': 'turn_start'},
    {'type': 'message_end', 'message': {'role': 'assistant', 'provider': 'gw', 'model': 'mock-model', 'stopReason': 'stop', 'usage': USAGE(40, 6),
                                        'content': [{'type': 'text', 'text': 'The command printed its words.'}]}},
    {'type': 'agent_end', 'messages': [], 'willRetry': False},
    {'type': 'agent_settled', 'aborted': False},
]


def lines_of(records):
    return [(r if isinstance(r, str) else json.dumps(r)) + '\n' for r in records]


def read_stream(module, records):
    stats, state, out = {}, {}, []
    for line in lines_of(records):
        out += module.parse_event(line, stats, state)
    return ''.join(out), stats


def test_a_json_run_becomes_text_and_statistics(module):
    text, stats = read_stream(module, RUN)
    assert text == ("Warning: No project session found with id '%s'; creating a new session with that id.\n" % SID +
                    'I run a command.\n'
                    '[tool: bash] echo it-works\n'
                    'The command printed its words.\n')
    assert stats['session_id'] == SID and stats['model'] == 'gw/mock-model' and stats['models'] == ['gw/mock-model']
    assert stats['turns'] == 2 and stats['tool_calls'] == 1 and stats['status'] == 'stop' and 'error' not in stats
    tokens = module.tokens_of(stats)
    assert tokens['input'] == 70 and tokens['output'] == 15 and tokens['sent'] == 70 and tokens['total'] == 85
    assert tokens['cost_usd'] == pytest.approx(0.002)
    said = module.format_stats(stats)
    assert said[0] == 'Statistics for this prompt:' and any(SID in x for x in said) and any('gw/mock-model' in x for x in said)
    assert module.format_stats({}) == [] and module.tokens_of({})['total'] == 0


def test_a_failed_answer_and_a_failed_tool(module):
    failed = {'type': 'message_end', 'message': {'role': 'assistant', 'stopReason': 'error', 'content': [],
                                                 'errorMessage': '401: {"message": "the key is not accepted"}'}}
    text, stats = read_stream(module, RUN[1:4] + [failed, {'type': 'agent_settled', 'aborted': False}])
    assert stats['status'] == 'error' and 'the key is not accepted' in stats['error'] and text.startswith('[error] 401')

    # an error followed by an answer that works (pi tried again): the run ended well
    text, stats = read_stream(module, RUN[1:4] + [failed, RUN[-3]])
    assert stats['status'] == 'stop' and 'error' not in stats

    text, stats = read_stream(module, [{'type': 'tool_execution_end', 'toolName': 'bash', 'isError': True,
                                        'result': {'content': [{'type': 'text', 'text': 'bash: no such  command'}]}},
                                       {'type': 'compaction_start', 'reason': 'threshold'},
                                       {'type': 'agent_settled', 'aborted': True}, 'a word of pi itself', '[1, 2]', ''])
    assert text == '[tool error] bash: no such command\n[compaction: threshold]\na word of pi itself\n[1, 2]\n'
    assert stats['status'] == 'aborted' and stats['error'] == 'aborted'


# ------------------------------------------------------------------------------------------ the runs
class Stdin:
    def __init__(self, process):
        self.buffer = self
        self.process = process

    def write(self, data):
        self.process.sent = data.decode('utf-8')

    def close(self):
        pass


class FakeProcess:
    """What stands in for pi: it keeps what it was started with and sent, and says what the test gives it."""

    def __init__(self, cmd, lines, code = 0, env = None):
        self.cmd, self.code, self.env, self.sent = cmd, code, env, None
        self.stdin = Stdin(self)
        self.stdout = iter(lines)

    def wait(self):
        return self.code


class Gateways:
    """A cMeta that has the AI gateways: the choice (set-ai-gateway), what a gateway gives (connect), its catalogs."""

    def __init__(self, choice = 'login', here = True, connect = None, models = None):
        self.choice, self.here, self.connect, self.models, self.asked = choice, here, connect, models, []
        self.utils = types.SimpleNamespace(files = types.SimpleNamespace(write_file = self.write_file))

    def error(self, message, code = 1):
        return {'return': code, 'error': message}

    def catch_error(self, r):
        return r.get('return', 0) > 0

    def write_file(self, path, data, file_format = 'text', **more):
        with open(path, 'w', encoding = 'utf-8') as f:
            f.write(data if file_format == 'text' else json.dumps(data))
        return {'return': 0}

    def access(self, request):
        self.asked.append(request)
        if request.get('command') == 'find':
            return {'return': 0, 'artifacts': [{'path': 'x'}] if self.here else []}
        if request.get('category', '').startswith('task') and request.get('command') == 'run':
            assert request['harness'] == 'pi' and request['connect'] is False       # the choice only: the task connects itself
            if request.get('ln'):
                return {'return': 0, 'gateway': 'login', 'how': 'the flag -ln'}
            return {'return': 0, 'gateway': request.get('gateway') or self.choice, 'how': 'the flag --gateway' if request.get('gateway') else 'the default'}
        if request.get('command') == 'connect':
            assert request['harness'] == 'pi'
            return self.connect or {'return': 1, 'error': 'the gateway does not answer'}
        if request.get('command') == 'models':
            return self.models or {'return': 0, 'models': {}, 'errors': {'openai': 'no answer'}}
        return {'return': 1, 'error': 'not asked in these tests'}


CONNECT = {'return': 0, 'gateway': 'acme', 'base_url': 'http://gw:8401/acme', 'wires': {'anthropic': '/anthropic', 'openai': '/openai/v1'},
           'request_headers': {'x-api-key': 'KEY-VALUE'}, 'model': 'claude-x', 'env': {}, 'args': [], 'notes': ['a note of the gateway']}
MODELS = {'return': 0, 'models': {'anthropic': ['claude-x'], 'openai': ['gpt-x']}, 'errors': {}}


def task(module, monkeypatch, calls, lines = ('ok\n',), code = 0, version = '1.6.0', cm = None):
    t = module.CTask.__new__(module.CTask)
    t.cm = cm or Gateways()

    def popen(cmd, **kwargs):
        p = FakeProcess(cmd, list(lines), code, kwargs.get('env'))
        calls.append(p)
        return p

    def call(cmd, **kwargs):
        calls.append(FakeProcess(cmd, [], code, kwargs.get('env')))
        return code

    monkeypatch.setattr(module.subprocess, 'Popen', popen)
    monkeypatch.setattr(module.subprocess, 'call', call)
    monkeypatch.setattr(module.subprocess, 'run', lambda cmd, **kwargs: types.SimpleNamespace(stdout = version + '\n', stderr = ''))
    return t


CTX = {'control': {'con': False}, 'tasks': {'nested_call': 0, 'global': {'pi': {'path': 'pi'}}}}


def test_a_headless_run_sends_the_prompt_on_stdin(module, monkeypatch, environment):
    calls = []
    environment['OPENAI_API_KEY'] = 'a key of the terminal'
    r = task(module, monkeypatch, calls).run(CTX, prompt = 'Say ok', yes = True, skip_output_file = True, unparsed = ['--thinking', 'high'])
    assert r['return'] == 0 and r['output'] == 'ok\n' and r['gateway'] == 'login' and not r['interactive']
    assert calls[0].cmd == ['pi', '--thinking', 'high', '-p'] and calls[0].sent == 'Say ok'     # --yes adds nothing: pi asks nothing

    # a login run is pi's own logins: a provider's key of the terminal does not reach it
    assert 'OPENAI_API_KEY' not in os.environ
    assert json.loads(os.environ['CMETA_GENERATOR'])['agent'] == 'Pi 1.6.0'


def test_statistics_come_from_the_json_events(module, monkeypatch, environment, tmp_path):
    calls = []
    out, stats_file = tmp_path / 'out.txt', tmp_path / 'stats.json'
    r = task(module, monkeypatch, calls, lines = lines_of(RUN)).run(CTX, prompt = 'Run the command.', stats = True, output_file = str(out),
                                                                   stats_file = str(stats_file), unparsed = ['--session-id', SID])
    assert r['return'] == 0 and calls[0].cmd == ['pi', '--mode', 'json', '--session-id', SID]    # the JSON mode is headless by itself
    assert r['output'].endswith('I run a command.\n[tool: bash] echo it-works\nThe command printed its words.\n')
    assert r['tokens']['sent'] == 70 and r['tokens']['output'] == 15 and r['conversation_id'] == SID
    assert '# Statistics for this prompt:' in out.read_text(encoding = 'utf-8')
    recorded = json.loads(stats_file.read_text(encoding = 'utf-8'))
    assert recorded['tokens']['total'] == 85 and recorded['pi_version'] == '1.6.0' and recorded['gateway'] == 'login'

    # a JSON run that failed exits with 0: its last answer says so
    failed = {'type': 'message_end', 'message': {'role': 'assistant', 'stopReason': 'error', 'content': [], 'errorMessage': '401 the key is not accepted'}}
    r = task(module, monkeypatch, calls, lines = lines_of([RUN[1], failed])).run(CTX, prompt = 'x', stats = True, skip_output_file = True)
    assert r['return'] == 99 and 'the key is not accepted' in r['error']

    # a text run that failed says why on its way out
    r = task(module, monkeypatch, calls, lines = ['No models available. Use /login to log into a provider\n'], code = 1).run(
        CTX, prompt = 'x', skip_output_file = True)
    assert r['return'] == 99 and 'cxt run-ai --harness=pi --login' in r['error']


def test_an_interactive_session(module, monkeypatch, environment):
    calls = []
    t = task(module, monkeypatch, calls)
    r = t.run(CTX, prompt = 'Start here', interactive = True, unparsed = ['--mode', 'json', '-p', '--model', 'anthropic/claude-x'])
    assert r['return'] == 0 and r['interactive']
    assert calls[0].cmd == ['pi', '--model', 'anthropic/claude-x', 'Start here']                # the headless flags are dropped

    # a prompt pi would read as an option or as a file to attach goes through a file the session is asked to read
    for n, first in enumerate(('- a list item', '@notes.md is the file'), 1):
        r = t.run(CTX, prompt = first, interactive = True)
        assert r['return'] == 0 and calls[n].cmd[0] == 'pi' and calls[n].cmd[-1].startswith('Read the whole file "')
        assert not os.path.exists(r['long_prompt_file'])                                        # a file of its own, removed

    # no prompt at all: a session
    r = t.run(CTX)
    assert r['interactive'] and calls[3].cmd == ['pi']


def test_the_main_screen_is_asked_of_a_pi_that_has_the_choice(module, monkeypatch, environment):
    calls = []
    environment['CMETA_NO_ALT_SCREEN'] = '1'
    assert task(module, monkeypatch, calls).run(CTX, prompt = 'x', interactive = True)['return'] == 0
    assert calls[0].cmd == ['pi', '--tui-mode', 'regular', 'x']
    assert task(module, monkeypatch, calls, version = '0.80.0').run(CTX, prompt = 'x', interactive = True)['return'] == 0
    assert calls[1].cmd == ['pi', 'x']                                                          # an older pi has only that mode
    assert task(module, monkeypatch, calls).run(CTX, prompt = 'x', interactive = True, unparsed = ['--tui-mode', 'fullscreen'])['return'] == 0
    assert calls[2].cmd == ['pi', '--tui-mode', 'fullscreen', 'x']                              # the run's own word stays
    assert task(module, monkeypatch, calls).run(CTX, prompt = 'x', skip_output_file = True)['return'] == 0
    assert calls[3].cmd == ['pi', '-p']                                                         # a headless run has no screen
    del environment['CMETA_NO_ALT_SCREEN']
    assert task(module, monkeypatch, calls).run(CTX, prompt = 'x', interactive = True)['return'] == 0
    assert calls[4].cmd == ['pi', 'x']


def test_what_an_older_pi_cannot_do_is_left_out(module, monkeypatch, environment):
    calls = []
    r = task(module, monkeypatch, calls, version = '0.75.3').run(CTX, prompt = 'x', skip_output_file = True, unparsed = ['--session-id', SID, '--thinking', 'low'])
    assert r['return'] == 0 and calls[0].cmd == ['pi', '--thinking', 'low', '-p']
    r = task(module, monkeypatch, calls, version = '0.76.0').run(CTX, prompt = 'x', skip_output_file = True, unparsed = ['--session-id', SID])
    assert calls[1].cmd == ['pi', '--session-id', SID, '-p']

    # a pi whose version cannot be read is given what the run asks for
    r = task(module, monkeypatch, calls, version = '').run(CTX, prompt = 'x', skip_output_file = True, unparsed = ['--session-id', SID])
    assert calls[2].cmd == ['pi', '--session-id', SID, '-p']


HELP = """pi - AI coding assistant with read, bash, edit, write tools

Options:
  --tools, -t <tools>            Comma-separated allowlist of tool names or patterns (*) to enable

Examples:
  # Add codemode to the default tools
  pi --tools +codemode

Available Tools (default: read, bash, edit, write):
  bash       - Execute bash commands
  powershell - Execute PowerShell commands on Windows
"""
OLD_HELP = """pi - AI coding assistant with read, bash, edit, write tools

Options:
  --tools <tools>                Comma-separated list of tools to enable

Available Tools (default: read, bash, edit, write):
  bash       - Execute bash commands
"""


@pytest.mark.parametrize('shell, windows, extra, help_text, flags, words', [
    ('', True, [], HELP, [], ''),                                                          # nothing asked: bash, pi's default
    ('bash', True, [], '', [], ''),                                                        # ... and pi is not asked
    ('powershell', True, [], HELP, ['--tools', '-bash,+powershell'], 'instead of Git Bash'),
    ('Both', True, ['--thinking'], HELP, ['--tools', '+powershell'], 'beside Git Bash'),
    ('both', False, [], HELP, [], 'is for Windows'),                                       # Linux, macOS: pi has no such tool
    ('powershell', True, ['--tools'], HELP, [], 'its own (--tools)'),                      # the run's own tools stay (a read-only run)
    ('both', True, ['-nt'], HELP, [], 'its own (-nt)'),
])
def test_the_shell_the_model_gets_on_windows(module, shell, windows, extra, help_text, flags, words):
    r = module.windows_shell_flags(shell, windows, extra, help_text)
    assert r.get('flags') == flags and words in r['note'], r


@pytest.mark.parametrize('shell, help_text, words', [
    ('cmd', HELP, 'bash, powershell or both'),
    ('powershell', OLD_HELP, 'no powershell tool'),
    ('both', OLD_HELP + '  powershell - Execute PowerShell commands on Windows', 'no "+name" form'),
    ('both', '', 'could not be read'),
])
def test_a_shell_this_pi_cannot_give_is_an_error(module, shell, help_text, words):
    r = module.windows_shell_flags(shell, True, [], help_text)
    assert words in r['error'] and 'flags' not in r, r


class Settings(Gateways):
    """A cMeta whose config::task-run-pi says something."""

    def __init__(self, meta):
        super().__init__()
        self.meta = meta

    def access(self, request):
        if request.get('command') == 'read':
            assert request['arg1'] == 'task-run-pi'
            self.asked.append(request)
            return {'return': 0, 'meta': self.meta}
        return super().access(request)


def shell_task(module, monkeypatch, calls, windows, cm = None, help_text = HELP):
    t = task(module, monkeypatch, calls, cm = cm)
    asked = []

    def run(cmd, **kwargs):
        asked.append(cmd)
        return types.SimpleNamespace(stdout = help_text if '--help' in cmd else '1.6.0' + chr(10), stderr = '')

    monkeypatch.setattr(module.subprocess, 'run', run)
    monkeypatch.setattr(module, 'on_windows', lambda: windows)
    return t, asked


def test_the_machines_setting_gives_the_model_powershell_on_windows(module, monkeypatch, environment):
    calls = []
    t, asked = shell_task(module, monkeypatch, calls, True, Settings({'windows_shell': 'both'}))
    r = t.run(CTX, prompt = 'x', skip_output_file = True, unparsed = ['--thinking', 'low'])
    assert r['return'] == 0 and calls[0].cmd == ['pi', '--tools', '+powershell', '--thinking', 'low', '-p']
    assert ['pi', '--help'] in asked

    # the flag of one run wins over the machine's setting
    t, asked = shell_task(module, monkeypatch, calls, True, Settings({'windows_shell': 'both'}))
    r = t.run(CTX, prompt = 'x', skip_output_file = True, windows_shell = 'powershell')
    assert calls[1].cmd == ['pi', '--tools', '-bash,+powershell', '-p']
    t, asked = shell_task(module, monkeypatch, calls, True, Settings({'windows_shell': 'both'}))
    r = t.run(CTX, prompt = 'x', skip_output_file = True, windows_shell = 'bash')
    assert calls[2].cmd == ['pi', '-p'] and ['pi', '--help'] not in asked


def test_without_a_setting_nothing_changes_and_pi_is_not_asked_for_its_help(module, monkeypatch, environment):
    calls = []
    for cm in (None, Settings({}), Settings({'windows_shell': 'bash'})):
        t, asked = shell_task(module, monkeypatch, calls, True, cm)
        assert t.run(CTX, prompt = 'x', skip_output_file = True)['return'] == 0
        assert calls[-1].cmd == ['pi', '-p'] and ['pi', '--help'] not in asked


def test_the_setting_adds_nothing_outside_windows_nor_to_a_run_with_tools_of_its_own(module, monkeypatch, environment):
    calls = []
    t, asked = shell_task(module, monkeypatch, calls, False, Settings({'windows_shell': 'powershell'}))
    assert t.run(CTX, prompt = 'x', skip_output_file = True)['return'] == 0
    assert calls[0].cmd == ['pi', '-p'] and ['pi', '--help'] not in asked

    # a read-only run of run-ai brings --tools read,grep,find,ls: it stays read-only
    t, asked = shell_task(module, monkeypatch, calls, True, Settings({'windows_shell': 'powershell'}))
    r = t.run(CTX, prompt = 'x', skip_output_file = True, unparsed = ['--tools', 'read,grep,find,ls'])
    assert r['return'] == 0 and calls[1].cmd == ['pi', '--tools', 'read,grep,find,ls', '-p'] and ['pi', '--help'] not in asked


def test_a_pi_without_the_powershell_tool_stops_the_run(module, monkeypatch, environment):
    calls = []
    t, asked = shell_task(module, monkeypatch, calls, True, Settings({'windows_shell': 'powershell'}), help_text = OLD_HELP)
    r = t.run(CTX, prompt = 'x', skip_output_file = True)
    assert r['return'] > 0 and 'no powershell tool' in r['error'] and calls == []           # pi was not started
    t, asked = shell_task(module, monkeypatch, calls, True, Settings({'windows_shell': 'cmd'}))
    r = t.run(CTX, prompt = 'x', skip_output_file = True)
    assert r['return'] > 0 and 'bash, powershell or both' in r['error'] and calls == []


def test_the_setting_is_described_for_the_configs_and_settings_pages():
    import yaml
    with open(os.path.join(TASK, '_desc.yaml'), encoding = 'utf-8') as f:
        desc = yaml.safe_load(f)
    key = desc['configs']['task-run-pi']['keys']['windows_shell']
    assert key['type'] == 'text' and key['default'] == 'bash' and key['example'] == 'both'
    assert all(word in key['desc'] for word in ('bash', 'powershell', 'both', 'Windows only'))


def test_reproducible_loads_nothing_of_this_machine(module, monkeypatch, environment):
    calls = []
    t = task(module, monkeypatch, calls)
    assert t.run(CTX, prompt = 'x', reproducible = True, skip_output_file = True)['return'] == 0
    assert calls[0].cmd == ['pi', '--no-extensions', '--no-skills', '--no-prompt-templates', '-p']
    assert t.run(CTX, prompt = 'x', reproducible = True, skip_output_file = True, unparsed = ['-ns'])['return'] == 0
    assert calls[1].cmd == ['pi', '--no-extensions', '--no-prompt-templates', '-ns', '-p']


def test_a_gateway_run(module, monkeypatch, environment):
    calls = []
    cm = Gateways(connect = CONNECT, models = MODELS)
    environment['OPENAI_API_KEY'] = 'a key of the terminal'
    r = task(module, monkeypatch, calls, cm = cm).run(CTX, prompt = 'Say ok', gateway = 'acme', skip_output_file = True,
                                                     unparsed = ['--model', 'gpt-x', '--thinking', 'high'])
    assert r['return'] == 0 and r['gateway'] == 'acme'
    assert calls[0].cmd == ['pi', '--extension', module.EXTENSION_FILE, '--provider', 'acme-openai', '--model', 'gpt-x', '--thinking', 'high', '-p']

    # the providers and the key reach pi through the environment of the run: names in one variable, the value in another
    env = calls[0].env
    providers = json.loads(env['CMETA_PI_PROVIDERS'])
    assert [p['id'] for p in providers] == ['acme', 'acme-openai'] and 'KEY-VALUE' not in env['CMETA_PI_PROVIDERS']
    assert env['CMETA_PI_GATEWAY_HEADER_1'] == 'KEY-VALUE' and providers[1]['config']['headers'] == {'x-api-key': '$CMETA_PI_GATEWAY_HEADER_1'}
    assert providers[1]['config']['models'][0]['reasoning'] is True                             # the run names a thinking level
    assert 'KEY-VALUE' not in ' '.join(calls[0].cmd)

    # an agent this session starts drops them: their names are recorded for it
    assert set(env['CMETA_AI_GATEWAY_VARS'].split(',')) == {'CMETA_PI_PROVIDERS', 'CMETA_PI_GATEWAY_HEADER_1'}
    assert env['OPENAI_API_KEY'] == 'a key of the terminal'                                     # the provider is named: the user's key does not compete
    assert json.loads(os.environ['CMETA_GENERATOR'])['gateway'] == 'acme'

    # the gateway's declared model when the run names none
    r = task(module, monkeypatch, calls, cm = cm).run(CTX, prompt = 'x', gateway = 'acme', skip_output_file = True)
    assert calls[1].cmd == ['pi', '--extension', module.EXTENSION_FILE, '--provider', 'acme', '--model', 'claude-x', '-p']

    # an older pi is given the bare name of the variable, as it reads it
    r = task(module, monkeypatch, calls, cm = cm, version = '0.73.1').run(CTX, prompt = 'x', gateway = 'acme', skip_output_file = True)
    providers = json.loads(calls[2].env['CMETA_PI_PROVIDERS'])
    assert r['return'] == 0 and providers[0]['config']['apiKey'] == 'CMETA_PI_GATEWAY_HEADER_1'
    assert providers[1]['config']['headers'] == {'x-api-key': 'CMETA_PI_GATEWAY_HEADER_1'}

    # a provider of pi's own beside a gateway, a pi too old for one or of no known version, a gateway that does not
    # answer: said, never a run
    r = task(module, monkeypatch, calls, cm = cm, version = '').run(CTX, prompt = 'x', gateway = 'acme')
    assert r['return'] > 0 and 'needs the version of pi' in r['error']
    r = task(module, monkeypatch, calls, cm = cm).run(CTX, prompt = 'x', gateway = 'acme', unparsed = ['--provider', 'openai', '--model', 'gpt-x'])
    assert r['return'] > 0 and 'were both given' in r['error']
    r = task(module, monkeypatch, calls, cm = cm, version = '0.49.9').run(CTX, prompt = 'x', gateway = 'acme')
    assert r['return'] > 0 and 'needs pi 0.50.0 or newer' in r['error']
    r = task(module, monkeypatch, calls, cm = Gateways()).run(CTX, prompt = 'x', gateway = 'acme')
    assert r['return'] > 0 and 'gateway "acme" for pi: the gateway does not answer' in r['error']
    assert len(calls) == 3


def test_no_gateways_on_this_machine(module, monkeypatch, environment):
    calls = []
    r = task(module, monkeypatch, calls, cm = Gateways(here = False)).run(CTX, prompt = 'x', skip_output_file = True)
    assert r['return'] == 0 and r['gateway'] == 'login'
    r = task(module, monkeypatch, calls, cm = Gateways(here = False)).run(CTX, prompt = 'x', gateway = 'acme')
    assert r['return'] > 0 and 'no AI gateway can be used here' in r['error'] and len(calls) == 1


def test_the_pi_of_cmeta_is_started_without_a_shell(module, monkeypatch, environment, tmp_path):
    bin_dir = tmp_path / 'content' / 'bin'
    bin_dir.mkdir(parents = True)
    node, script = tmp_path / 'node', tmp_path / 'cli.js'
    node.write_text('')
    script.write_text('')
    (bin_dir / module.LAUNCH_RECORD).write_text(json.dumps({'node': str(node), 'script': str(script), 'path_first': [str(tmp_path / 'first')],
                                                            'env_defaults': {'PI_TELEMETRY': '0'}}))
    ctx = {'control': {'con': False}, 'tasks': {'nested_call': 0, 'global': {'pi': {'path': str(bin_dir / 'pi.cmd')}}}}
    calls = []
    r = task(module, monkeypatch, calls).run(ctx, prompt = 'a "quoted" 100% prompt\nof two lines', interactive = True)
    assert r['return'] == 0

    # no launcher script in between: the prompt is an argument as it is written
    assert calls[0].cmd == [str(node), str(script), 'a "quoted" 100% prompt\nof two lines']
    assert calls[0].env['PATH'].split(os.pathsep)[0] == str(tmp_path / 'first') and calls[0].env['PI_TELEMETRY'] == '0'

    # a pi.cmd of the user's own runs through cmd.exe: such a prompt goes through a file
    ctx['tasks']['global']['pi']['path'] = str(tmp_path / 'pi.cmd')
    r = task(module, monkeypatch, calls).run(ctx, prompt = 'a "quoted" 100% prompt\nof two lines', interactive = True)
    assert calls[1].cmd[0] == str(tmp_path / 'pi.cmd') and calls[1].cmd[-1].startswith('Read the whole file "')
