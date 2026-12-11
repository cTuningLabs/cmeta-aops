"""
Offline tests of check-secret's checks: the services' answers are stand-ins (the shapes the Hub and NGC answered on
2026-12-04), nothing is asked of a network and no cMeta is needed. What is checked: what is said of a key, and that the
key itself is in no line, no answer and no request but the ones to its own service.

    python -B -m pytest tests -q -p no:cacheprovider --basetemp=<a folder outside the repositories>
"""

import importlib.util
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

KEY = 'hf_' + 'x' * 34
NGC_KEY = 'nvapi-' + 'y' * 64


def task():
    """api_v1.py without cMeta: the class it extends is the only thing it takes from there."""
    name = 'task_c36be4b9314a45e0.api.ctask'
    if name not in sys.modules:
        for part in ('task_c36be4b9314a45e0', 'task_c36be4b9314a45e0.api'):
            sys.modules.setdefault(part, types.ModuleType(part))
        module = types.ModuleType(name)
        module.InitCTask = object
        sys.modules[name] = module
    spec = importlib.util.spec_from_file_location('check_secret_under_test', os.path.join(ROOT, 'api_v1.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


t = task()


def hub(models, role = 'fineGrained', scoped = None):
    """A stand-in of the Hub: whoami-v2 and a HEAD of a model's config.json; every request kept."""
    asked = []

    def ask(url, headers, method = 'GET', opener = None):
        asked.append((url, dict(headers), method))
        if headers.get('Authorization') != 'Bearer ' + KEY:
            return 401, b''
        if url.endswith('/api/whoami-v2'):
            return 200, json.dumps({'name': 'someone', 'auth': {'accessToken': {
                'displayName': 'read-gated', 'role': role,
                'fineGrained': {'scoped': scoped if scoped is not None else [
                    {'entity': {'type': 'user', 'name': 'someone'}, 'permissions': ['repo.content.read', 'user.gated-repos-requests.write']}],
                    'global': []}}}}).encode()
        name = url.split('huggingface.co/', 1)[1].rsplit('/resolve/', 1)[0]
        return models.get(name, 404), b''
    return ask, asked


def test_a_token_that_reads_the_gated_models():
    ask, asked = hub({'meta-llama/Meta-Llama-3-70B': 307, 'Qwen/Qwen3-32B': 302})
    r = t.check_huggingface(KEY, ['meta-llama/Meta-Llama-3-70B', 'Qwen/Qwen3-32B'], ask = ask)

    assert r['ok'] and r['accepted'] and r['account'] == 'someone' and r['writes'] is False
    assert r['models'] == {'meta-llama/Meta-Llama-3-70B': 307, 'Qwen/Qwen3-32B': 302}
    assert 'writes:     no - it reads only' in r['lines']               # asking for a gated model is no write
    assert all(KEY not in line for line in r['lines']) and KEY not in json.dumps({k: v for k, v in r.items() if k != 'lines'})
    assert all(url.startswith('https://huggingface.co/') for url, _, _ in asked)      # the token goes to the Hub alone
    assert [m for _, _, m in asked] == ['GET', 'HEAD', 'HEAD']


def test_a_gated_model_not_granted_and_a_token_that_writes():
    ask, _ = hub({'meta-llama/Meta-Llama-3.1-405B': 403},
                 scoped = [{'entity': {'type': 'user', 'name': 'someone'}, 'permissions': ['repo.content.read', 'repo.write']}])
    r = t.check_huggingface(KEY, ['meta-llama/Meta-Llama-3.1-405B', 'nobody/nothing'], ask = ask)

    assert r['ok'] is False and r['accepted'] and r['writes'] is True
    said = '\n'.join(r['lines'])
    assert 'gated - this account was not granted it' in said and 'not found (or private)' in said
    assert 'YES - it can change repositories' in said


def test_a_token_the_hub_refuses():
    ask, asked = hub({})
    r = t.check_huggingface('hf_wrong', ['a/b'], ask = ask)
    assert r == {'return': 0, 'ok': False, 'accepted': False, 'status': 401,
                 'lines': ['the token: refused by the Hub (http 401)']}
    assert len(asked) == 1                                          # nothing else asked with a refused token


def test_an_ngc_key(monkeypatch):
    sent = []

    def post(url, data):
        sent.append((url, data))
        from urllib.parse import parse_qs
        if parse_qs(data.decode()).get('credentials') == [NGC_KEY]:
            return 200, json.dumps({'orgName': '1234', 'type': 'PERSONAL_KEY', 'products': [{'name': 'artifact-catalog'}],
                                    'user': {'name': 'someone'}, 'userId': 1}).encode()
        return 401, b''

    def ask(url, headers, method = 'GET', opener = None):
        import base64
        good = headers.get('Authorization') == 'Basic ' + base64.b64encode(('$oauthtoken:' + NGC_KEY).encode()).decode()
        return (200 if good else 401), b''

    monkeypatch.setattr(t, 'ask_post', post)
    r = t.check_ngc(NGC_KEY, ['nvidia/nemo', 'nvidia/pytorch'], ask = ask)
    assert r['ok'] and r['organisation'] == '1234' and r['key_type'] == 'PERSONAL_KEY'
    assert r['registry'] == {'nvidia/nemo': 200, 'nvidia/pytorch': 200}
    assert 'NGC:        accepted - organisation 1234, key type PERSONAL_KEY, services: artifact-catalog' in r['lines']
    assert all(NGC_KEY not in line for line in r['lines'])
    assert sent[0][0] == 'https://api.ngc.nvidia.com/v3/keys/get-caller-info'

    r = t.check_ngc('nvapi-wrong', ['nvidia/nemo'], ask = ask)
    assert r['ok'] is False and r['registry'] == {'nvidia/nemo': 401} and 'NGC:        refused (http 401)' in r['lines']


def test_the_services_are_the_data_of_the_task():
    import yaml
    with open(os.path.join(ROOT, '_desc.yaml'), encoding = 'utf-8') as f:
        services = yaml.safe_load(f)['services']
    assert set(services) == set(t.CHECKS)                            # each service of the data has its check
    assert all(s['check'] in t.CHECKS and s['words'] in ('models', 'images') for s in services.values())
    assert t.listed(['a', ' b ', '']) == ['a', 'b'] and t.listed('a, b') == ['a', 'b'] and t.listed(None) == []
