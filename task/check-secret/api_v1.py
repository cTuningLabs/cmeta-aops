"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

check-secret - whether the key of a cMeta secret works and what it may do, asked of its service in cMeta's own
process. The value is given to the check by the secret category's call (a function of the value, inside that call
only): it is never printed, written, returned or put on a command line, and no other Python is started. The service
is the secret's own (service: of its _desc.yaml), or --service; the checks of the services are named in this task's
_desc.yaml (services:).

    cx task run check-secret hf-my-read --models+=meta-llama/Meta-Llama-3-70B
    cx task run check-secret ngc-my-key [--images+=nvidia/nemo]
"""

import base64
import json
import os
import urllib.error
import urllib.request

from task_c36be4b9314a45e0.api.ctask import InitCTask

SECRET_CATEGORY = 'secret,9d63451ea1f14010'
USER_AGENT = 'cmeta-check-secret'
HUB = 'https://huggingface.co'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is the answer itself (a readable file is sent on to a CDN): never followed, so a key goes to the
    service alone."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ask(url, headers, method = 'GET', opener = None):
    """(HTTP status, body) of a request; (0, the error) when nothing answered."""
    request = urllib.request.Request(url, method = method, headers = dict(headers, **{'User-Agent': USER_AGENT}))
    try:
        with (opener or urllib.request.build_opener(NoRedirect)).open(request, timeout = 30) as r:
            return r.status, r.read() if method == 'GET' else b''
    except urllib.error.HTTPError as e:
        return e.code, b''
    except OSError as e:
        return 0, str(e).encode()


def check_huggingface(value, models, ask = ask):
    """The account of a Hugging Face token, its role and permissions, and each model's answer to it."""
    code, body = ask(HUB + '/api/whoami-v2', {'Authorization': 'Bearer ' + value})
    if code != 200:
        return {'return': 0, 'ok': False, 'accepted': False, 'status': code,
                'lines': [f'the token: refused by the Hub (http {code})']}

    me = json.loads(body)
    access = (me.get('auth') or {}).get('accessToken') or {}
    fine = access.get('fineGrained') or {}
    scopes = [{'type': (s.get('entity') or {}).get('type'), 'name': (s.get('entity') or {}).get('name'),
               'permissions': list(s.get('permissions') or [])} for s in fine.get('scoped') or []]
    # repo.write changes repositories; user.gated-repos-requests.write only asks for access to a gated model
    writes = access.get('role') == 'write' or 'repo.write' in (fine.get('global') or []) or \
        any('repo.write' in s['permissions'] for s in scopes)

    lines = [f'account:    {me.get("name")}', f'token:      {access.get("displayName") or "?"}, role {access.get("role") or "?"}']
    lines += [f'            {s["type"]} {s["name"]}: {", ".join(s["permissions"])}' for s in scopes]
    if fine.get('global'):
        lines.append(f'            global: {", ".join(fine["global"])}')
    lines.append('writes:     ' + ('YES - it can change repositories: a machine that is not your own should get a '
                                   'read-only token' if writes else 'no - it reads only'))

    verdict = {200: 'readable', 302: 'readable', 307: 'readable', 401: 'refused - the token is not let in',
               403: "gated - this account was not granted it: accept the licence on the model's page, signed in as this account",
               404: 'not found (or private)'}
    answers = {}
    for model in models:
        code, _ = ask(f'{HUB}/{model}/resolve/main/config.json', {'Authorization': 'Bearer ' + value}, 'HEAD')
        answers[model] = code
        lines.append(f'{model:<46} {verdict.get(code, f"http {code}")}')

    return {'return': 0, 'accepted': True, 'ok': all(c in (200, 302, 307) for c in answers.values()), 'account': me.get('name'),
            'role': access.get('role'), 'writes': writes, 'scopes': scopes, 'models': answers, 'lines': lines}


def check_ngc(value, images, ask = ask):
    """
    Whether NGC takes a key: NGC's own answer about the key (its organisation, its kind, the services it may use - the
    call NGC's tools validate a key with; a made-up key is answered 401), and the registry nvcr.io with the user name
    $oauthtoken (what docker, enroot and a Kubernetes pull secret log in with), for each image repository. A public
    image answers without a key too, but a key that is not taken is refused (401), so "accepted" says the key works.
    (authn.nvidia.com's token address answered 401 to a working personal key, 2026-12-04: not the check.)
    """
    basic = {'Authorization': 'Basic ' + base64.b64encode(('$oauthtoken:' + value).encode()).decode()}
    kind = 'a personal key (nvapi-)' if value.startswith('nvapi-') else 'not a personal key - an older API key, or something else'
    lines = [f'the key:    {kind}, {len(value)} characters']

    from urllib.parse import urlencode
    code, body = ask_post('https://api.ngc.nvidia.com/v3/keys/get-caller-info', urlencode({'credentials': value}).encode())
    signin = code
    info = {}
    if code == 200:
        try:
            info = json.loads(body)
        except ValueError:
            info = {}
        products = sorted({str(p.get('name') if isinstance(p, dict) else p) for p in info.get('products') or []})
        lines.append(f'NGC:        accepted - organisation {info.get("orgName") or "?"}, key type {info.get("type") or "?"}'
                     + (f', services: {", ".join(products)}' if products else ''))
    else:
        lines.append(f'NGC:        refused (http {code})')

    registry = {}
    for image in images:
        code, _ = ask(f'https://nvcr.io/proxy_auth?account=%24oauthtoken&scope=repository:{image}:pull', basic,
                      opener = urllib.request.build_opener())
        registry[image] = code
        lines.append(f'registry nvcr.io, {image + ":":<18} {"accepted" if code == 200 else f"refused (http {code})"}')

    ok = signin == 200 and all(c == 200 for c in registry.values())
    return {'return': 0, 'accepted': ok, 'ok': ok, 'ngc': signin, 'organisation': info.get('orgName'),
            'key_type': info.get('type'), 'registry': registry, 'lines': lines}


def ask_post(url, data):
    """(HTTP status, body) of a form sent by POST; (0, the error) when nothing answered."""
    request = urllib.request.Request(url, data = data, method = 'POST', headers = {
        'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout = 30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b''
    except OSError as e:
        return 0, str(e).encode()


CHECKS = {'huggingface': check_huggingface, 'ngc': check_ngc}


def listed(value):
    """A list parameter as given on the command line (--models+=a --models+=b) or as one text (a,b)."""
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value or '').split(',') if v.strip()]


class CTask(InitCTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def run(self,
            ctx: dict,
            secret: str = '',       # the cMeta secret (its alias, alias,UID)
            models = None,          # huggingface: the models asked about (--models+=<owner/name>)
            images = None,          # ngc: the image repositories asked about (--images+=nvidia/nemo)
            service: str = '',      # the service, for a secret that declares none
    ):
        con = ctx['control'].get('con', False)
        if not secret:
            return self.cm.error('cx task run check-secret <secret> (cx secret ls lists them, never a value)')

        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
            import yaml
            services = (yaml.safe_load(f) or {}).get('services') or {}

        r = self.cm.access({'category': SECRET_CATEGORY, 'command': 'find', 'arg1': secret, 'con': False})
        if r['return'] > 0:
            return r
        found = r.get('artifacts') or []
        if len(found) != 1:
            return self.cm.error(f'{secret}: {len(found)} secrets - give alias,UID')
        desc_file = os.path.join(found[0]['path'], '_desc.yaml')
        desc = {}
        if os.path.isfile(desc_file):
            with open(desc_file, encoding = 'utf-8') as f:
                import yaml
                desc = yaml.safe_load(f) or {}

        name = str(service or desc.get('service') or '').strip()
        spec = services.get(name)
        if not spec or spec.get('check') not in CHECKS:
            known = ', '.join(sorted(services))
            return self.cm.error(f'{secret}: ' + (f'its service "{name}" has no check here ({known})' if name else
                                 f'it declares no service: --service=<{known}>'))

        asked = listed({'models': models, 'images': images}.get(spec.get('words')))
        asked = asked or list(spec.get('default') or [])
        check = CHECKS[spec['check']]

        # the value given to the check inside the secret category's call - never returned from it
        result = {}

        def with_value(value):
            out = check(value, asked)
            result.update({k: v for k, v in out.items() if k != 'return'})
            return {'return': 0}

        r = self.cm.access({'category': SECRET_CATEGORY, 'command': 'call', 'arg1': secret,
                            'func': with_value, 'con': con})
        if r['return'] > 0:
            return r

        if con:
            print(f'\n{secret} ({name}: {spec.get("about")})')
            for line in result.get('lines') or []:
                print('  ' + line)
            print('\n' + ('ok: everything asked holds' if result.get('ok') else 'NOT ok: see above'))

        out = {'return': 0, 'secret': secret, 'service': name}
        out.update({k: v for k, v in result.items() if k != 'lines'})
        return out
