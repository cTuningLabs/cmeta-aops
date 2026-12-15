"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

What the files of a run keep of an environment, end to end (category/task/api/ctask.py; the task engine v2 and v1,
the secret category, the container category, the clean-up "cx task clean-env"), with a made-up tool in a made-up
repository, made-up secrets in a made-up vault and a throwaway home of this module alone. Every run is a process of
its own (python -m cmeta) with the environment the test gives it, and its CMETA_HOME is always that throwaway home:

- a tool set up with secrets in the environment of the process (a variable whose name says so, one that the secret
  category marks, one of a gateway), on its command line and among the variables the tool itself sets: no value is in
  ANY file under the home afterwards (the whole home is walked), the names are;
- the entry is reused by a fresh process without the variables and by one that has them with other values: the same
  entry (its key never depended on a value), the commands get what the process has, never what a file had, and no
  command ever gets a text that says "left out" - the check that looks for such a text is shown to find a planted one;
- the false friends of secrets (SSH_AUTH_SOCK, GPG_TTY, XAUTHORITY, KEYBOARD_LAYOUT) stay and come back at reuse;
- "cx secret run" names the variables it fills, and a value under an innocent name is not kept because of that;
- the machine's own words: for one run (--use.init.secret_variables, --use.init.not_secret_variables) and kept in
  config::task;
- the task engine v1 keeps the same;
- a reproduction folder (-r) and the parameters of a rendered container (--out) keep no secret;
- the clean-up of an entry made before: a plan that changes nothing and shows no value, the change, once; an entry
  that a process is building is passed over; --path for a copy elsewhere.

The secrets are made-up texts (zq-...): never a real one. A failed check shows names and these made-up texts only.
"""

import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

TOOL, TOOL_UID = 'test-env-kept', '7a51c0de0e5b4a01'
SHOW, SHOW_UID = 'test-env-kept-show', '7a51c0de0e5b4a02'

CANARY = 'zq-canary-value-1234'             # in a variable whose name says secret (ZQ_CANARY_TOKEN)
INNOCENT = 'zq-innocent-value-9999'         # in a variable with an innocent name that the secret category marks
GATEWAY = 'zq-gateway-header-5555'          # in a variable with an innocent name that a gateway run names
WORD = 'zq-word-value-2468'                 # given on the command line (--env.ZQ_WORD_TOKEN=...)
STEP = 'zq-step-token-value-3333'           # set by the tool for one of its own commands
TOOL_TOKEN = 'zq-tool-token-value-7777'     # set by the tool for the commands that follow it
VAULT = 'zq-vault-value-8642'               # kept by a secret of the made-up vault
MACHINE = 'zq-machine-says-secret-4321'     # in a variable that this machine names for one run
OTHER, OTHER_TOOL = 'zq-other-value-1357', 'zq-other-tool-value-9753'
SECRETS = (CANARY, INNOCENT, GATEWAY, WORD, STEP, TOOL_TOKEN, VAULT, MACHINE, OTHER, OTHER_TOOL)

# the false friends of secrets that a tool may set for the commands after it (a shell keeps them as they are)
FRIENDS = {'SSH_AUTH_SOCK': 'zq-agent-socket', 'GPG_TTY': 'zq-tty', 'XAUTHORITY': 'zq-xauthority', 'KEYBOARD_LAYOUT': 'zq-keyboard'}

TOOL_DESC = '''authors: Grigori Fursin
cache: True
cache_params:
  - name
uses:
  - task: runner,1e48cc0c5f6041a5
'''

TOOL_API = '''"""A made-up tool of the tests of what a file keeps of an environment: it runs one command with a variable of its
own (so that the context of its entry holds the environment of a command), counts its runs in its entry, and gives
the commands that follow it variables - a place, a list, false friends of secrets, one that carries a secret, and
the variables of this process that it is asked to hand on (forward)."""
import os
import sys

from task_c36be4b9314a45e0.api.ctask import InitCTask

FRIENDS = %(friends)r


class CTask(InitCTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    def run(self, ctx, name: str = 'thing', env: dict = None, forward: str = '', **kwargs):
        p = os.path.join(os.getcwd(), 'runs.txt')
        n = int(open(p).read().strip()) + 1 if os.path.isfile(p) else 1
        with open(p, 'w') as f:
            f.write(str(n))

        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'cmd,c9ba0a88df394d7f', 'ctx': ctx,
                            'cmd': '"' + sys.executable + '" -c "pass"', 'env': dict(env or {}, ZQ_STEP_TOKEN = %(step)r),
                            'save_script': 'zq-saved-script{{file_ext_bat}}', 'con': False})
        if r['return'] > 0:
            return r

        added = {'ZQ_TOOL_HOME': 'zq-tool-home-value', '+ZQ_TOOL_PATH': ['zq-a', 'zq-b'], 'ZQ_TOOL_TOKEN': %(tool_token)r}
        added.update(FRIENDS)
        for v in str(forward or '').split(','):
            if v.strip() and os.environ.get(v.strip()):
                added[v.strip()] = os.environ[v.strip()]

        return {'return': 0, 'runs': n, '_aggregate': {'env': added}}
'''

SHOW_DESC = '''authors: Grigori Fursin
cache: False
uses:
  - task: runner,1e48cc0c5f6041a5
'''

SHOW_API = '''"""The made-up tool (found in its cache entry, or set up) and then a command that writes down the environment it
got: the variables of the tests by name, and the names of the variables whose value says "left out"."""
import os
import sys

from task_c36be4b9314a45e0.api.ctask import InitCTask


class CTask(InitCTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    def run(self, ctx, show: str = '', name: str = 'thing', env: dict = None, forward: str = '', **kwargs):
        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': %(tool)r, 'ctx': ctx,
                            'name': name, 'env': env or {}, 'forward': forward, 'con': False})
        if r['return'] > 0:
            return r

        script = os.path.join(self.artifact_path, 'show_env.py')
        rr = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'cmd,c9ba0a88df394d7f', 'ctx': ctx,
                             'cmd': '"' + sys.executable + '" "' + script + '" "' + show + '"', 'con': False})
        if rr['return'] > 0:
            return rr

        return {'return': 0, 'runs': r.get('runs')}
'''

SHOW_SCRIPT = '''import json
import os
import re
import sys

names = ('ZQ_', 'CMETA_SECRET_VARS') + %(friends)r
with open(sys.argv[1], 'w', encoding = 'utf-8') as f:
    json.dump({'variables': {k: v for k, v in os.environ.items() if k.startswith(names)},
               'left_out': sorted(k for k, v in os.environ.items() if re.search(r'<left out: \\d+ characters?>', v))}, f)
'''


def made_up_repository(root):
    repo = root / 'made-up-env-kept'
    (repo / 'task').mkdir(parents = True)
    (repo / '_cmr.yaml').write_text('artifact: made-up-env-kept,7a51c0de0e5b4a00\ncategory: repo,f4f792ab40c7498f\n', encoding = 'utf-8')

    for alias, uid, desc, api in ((TOOL, TOOL_UID, TOOL_DESC, TOOL_API % {'friends': FRIENDS, 'step': STEP, 'tool_token': TOOL_TOKEN}),
                                  (SHOW, SHOW_UID, SHOW_DESC, SHOW_API % {'tool': f'{TOOL},{TOOL_UID}'})):
        task = repo / 'task' / alias
        task.mkdir()
        (task / '_cmeta.yaml').write_text(f'artifact: {alias},{uid}\ncategory: task,c36be4b9314a45e0\n', encoding = 'utf-8')
        (task / '_desc.yaml').write_text(desc, encoding = 'utf-8')
        (task / 'api_v1.py').write_text(api, encoding = 'utf-8')
    (repo / 'task' / SHOW / 'show_env.py').write_text(SHOW_SCRIPT % {'friends': tuple(FRIENDS)}, encoding = 'utf-8')

    return repo


def made_up_vault(root):
    """Two token secrets: one keeps its value in a file, the other takes it from a variable of the process."""
    vault = root / 'made-up-vault'
    vault.mkdir()
    (vault / '_cmr.yaml').write_text('artifact: made-up-vault,7a51c0de0e5b4a10\ncategory: repo,f4f792ab40c7498f\nsecrets: true\n', encoding = 'utf-8')
    for alias, uid, desc in (('zq-token', '7a51c0de0e5b4a11', 'kind: token\ntoken:\n  file: files/token\n'),
                             ('zq-from-variable', '7a51c0de0e5b4a12', 'kind: token\ntoken:\n  env: ZQ_SOURCE\n')):
        folder = vault / 'secret' / alias
        (folder / 'files').mkdir(parents = True)
        (folder / '_cmeta.yaml').write_text(f'artifact: {alias},{uid}\ncategory: secret,9d63451ea1f14010\n', encoding = 'utf-8')
        (folder / '_desc.yaml').write_text(desc, encoding = 'utf-8')
    token = vault / 'secret' / 'zq-token' / 'files' / 'token'
    token.write_text(VAULT + '\n', encoding = 'utf-8')
    os.chmod(token, 0o600)
    return vault


def the_rule():
    """category/task/api/ctask.py loaded on its own (it needs no cMeta)."""
    spec = importlib.util.spec_from_file_location('ctask_env_kept_runs', str(REPO_ROOT / 'category' / 'task' / 'api' / 'ctask.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Place:
    """The throwaway home of this module, and the runs in it."""

    def __init__(self, root):
        self.root = root
        self.home = root / 'home'
        self.work = self.home / 'work'              # inside the home: what a run writes where it stands is walked too
        self.work.mkdir(parents = True)
        self.shown = root / 'shown'                 # outside: what the last command of a run saw
        self.shown.mkdir()
        self.rule = the_rule()

    def env(self, **more):
        """The environment of a run: this process's without a home, a mark or a variable of the tests - and the
        throwaway home, always."""
        drop = ('CMETA_HOME', 'CMETA_HOME2', 'VIRTUAL_ENV', 'CONDA_PREFIX', 'CMETA_SECRET_VARS', 'CMETA_AI_GATEWAY_VARS', 'CMETA_ON',
                'CMETA_VERBOSE', 'CMETA_DEBUG') + tuple(FRIENDS)
        env = {k: v for k, v in os.environ.items() if k not in drop and not k.startswith('ZQ_')}
        env.update(CMETA_HOME = str(self.home), PYTHONIOENCODING = 'utf-8')
        env.update(more)
        return env

    def cx(self, *words, env = None, cwd = None, ok = True):
        """python -m cmeta <words> in a process of its own; (exit code, what it printed)."""
        p = subprocess.run([sys.executable, '-m', 'cmeta'] + [str(w) for w in words], env = self.env(**(env or {})),
                           cwd = str(cwd or self.work), stdin = subprocess.DEVNULL, stdout = subprocess.PIPE, stderr = subprocess.STDOUT,
                           timeout = 900)
        out = p.stdout.decode('utf-8', 'replace').replace('\r\n', '\n')
        if ok:
            assert p.returncode == 0, out[-3000:]
        return p.returncode, out

    def show(self, name, *words, env = None):
        """The made-up tool `name` (set up, or found in its entry), then the command that writes down its environment:
        what that command saw."""
        file = self.shown / f'{name}-{len(list(self.shown.iterdir()))}.json'
        self.cx('task', 'run', SHOW, f'--name={name}', f'--show={file}', '--quiet', *words, env = env)
        return json.loads(file.read_text(encoding = 'utf-8'))

    def entries(self, name = None):
        found = []
        for meta in sorted((self.home / 'repos' / 'local' / 'cache').glob(f'task--{TOOL}--*/_cmeta.json')):
            data = json.loads(meta.read_text(encoding = 'utf-8'))
            if name is None or (data.get('params') or {}).get('name') == name:
                found.append(meta.parent)
        return found

    def count(self, text, under = None):
        """How many files under the home (or a folder) hold a text, in any of the ways a file may hold it."""
        forms = {text.encode('utf-8'), text.encode('utf-16-le'), json.dumps(text)[1:-1].encode('utf-8')}
        files = 0
        for base, _, names in os.walk(str(under or self.home)):
            for n in names:
                try:
                    data = pathlib.Path(base, n).read_bytes()
                except OSError:
                    continue
                files += any(form in data for form in forms)
        return files

    def no_secret(self, under = None):
        """{} when no file under the home (or a folder) holds one of the made-up secrets, else {the secret: files}."""
        return {s: n for s, n in ((s, self.count(s, under)) for s in SECRETS) if n}

    def blocks_with_a_left_out_text(self):
        """The places, in every JSON file under the home, where the value of a variable in a block of variables is a
        text that says "left out": there must be none - such a text is only ever a word of a command line."""
        found = []

        def walk(x, where, inside):
            if isinstance(x, dict):
                for k, v in x.items():
                    walk(v, f'{where}/{k}', inside or bool(self.rule.env_block(k)))
            elif isinstance(x, list):
                for v in x:
                    walk(v, where, inside)
            elif inside and isinstance(x, str) and self.rule.LEFT_OUT_RE.search(x):
                found.append(where)

        for file in self.home.rglob('*.json'):
            try:
                walk(json.loads(file.read_text(encoding = 'utf-8')), file.name, False)
            except (ValueError, OSError, UnicodeDecodeError):
                continue
        return found


@pytest.fixture(scope = 'module')
def place(tmp_path_factory):
    root = tmp_path_factory.mktemp('env-kept')
    place = Place(root)
    for repo in (REPO_ROOT, made_up_repository(root), made_up_vault(root)):
        place.cx('repo', 'plug', repo, '-q', cwd = root)
    return place


def read(file):
    return json.loads(pathlib.Path(file).read_text(encoding = 'utf-8'))


WITH_SECRETS = {'ZQ_CANARY_TOKEN': CANARY, 'ZQ_INNOCENT': INNOCENT, 'CMETA_SECRET_VARS': 'ZQ_INNOCENT',
                'ZQ_GATEWAY_HEADER_1': GATEWAY, 'CMETA_AI_GATEWAY_VARS': 'ZQ_GATEWAY_HEADER_1', 'ZQ_PLAIN': 'zq-plain-value'}


def test_a_tool_set_up_with_secrets_around_keeps_no_value_in_any_file_of_the_home(place):
    saw = place.show('one', f'--env.ZQ_WORD_TOKEN={WORD}', '--env.ZQ_WORD_PLAIN=zq-word-plain', '--forward=ZQ_INNOCENT,ZQ_PLAIN',
                     '--save', '--save_here', env = WITH_SECRETS)

    # the run itself had every value: the command after the tool got the variables of the process and of the tool
    v = saw['variables']
    assert v['ZQ_CANARY_TOKEN'] == CANARY and v['ZQ_INNOCENT'] == INNOCENT and v['ZQ_TOOL_TOKEN'] == TOOL_TOKEN
    assert v['ZQ_TOOL_HOME'] == 'zq-tool-home-value' and v['ZQ_TOOL_PATH'].split(os.pathsep)[:2] == ['zq-a', 'zq-b']
    assert {k: v[k] for k in FRIENDS} == FRIENDS and saw['left_out'] == []

    # ... and no file under the home holds a secret: the whole home is walked
    entry, = place.entries('one')
    assert sorted(p.name for p in entry.iterdir() if p.suffix == '.json') == ['_cmeta.json', 'cmeta-task-cached-ctx.json', 'cmeta-task-cached-result.json']
    assert (place.work / 'cmeta-task-saved-ctx.json').is_file() and (place.work / 'cmeta-task-saved-result.json').is_file()
    assert place.no_secret() == {}
    assert place.blocks_with_a_left_out_text() == []

    # the names are kept, with the length of what was left out; a value that carries no secret stays where it is read back
    ctx = read(entry / 'cmeta-task-cached-ctx.json')
    record = ctx['_env_left_out']
    assert ctx['tasks']['global']['host']['os_env'] == {} and ctx['tasks']['local']['cmd']['cur_env'] == {}
    whole = record['tasks/global/host/os_env']
    assert whole['ZQ_CANARY_TOKEN'] == len(CANARY) and whole['ZQ_INNOCENT'] == len(INNOCENT) and whole['ZQ_PLAIN'] == len('zq-plain-value')
    assert whole['ZQ_GATEWAY_HEADER_1'] == len(GATEWAY) and 'PATH' in {k.upper() for k in whole} and len(whole) > 10
    assert set(record['tasks/local/cmd/cur_env']) >= set(whole) | {'ZQ_STEP_TOKEN', 'ZQ_WORD_TOKEN', 'ZQ_WORD_PLAIN'}
    assert record['tasks/local/cmd/env'] == {'ZQ_WORD_TOKEN': len(WORD), 'ZQ_STEP_TOKEN': len(STEP)}
    assert ctx['tasks']['local']['cmd']['env'] == {'ZQ_WORD_PLAIN': 'zq-word-plain'}
    assert record['origin/cli/cmd'] == {'ZQ_WORD_TOKEN': len(WORD)}
    assert f'--env.ZQ_WORD_TOKEN=<left out: {len(WORD)} characters>' in ctx['origin']['cli']['cmd']
    assert '--env.ZQ_WORD_PLAIN=zq-word-plain' in ctx['origin']['cli']['cmd']

    result = read(entry / 'cmeta-task-cached-result.json')
    assert result['_aggregate']['env'] == dict({'ZQ_TOOL_HOME': 'zq-tool-home-value', '+ZQ_TOOL_PATH': ['zq-a', 'zq-b'], 'ZQ_PLAIN': 'zq-plain-value'},
                                               **FRIENDS)
    assert result['_env_left_out'] == {'_aggregate/env': {'ZQ_TOOL_TOKEN': len(TOOL_TOKEN), 'ZQ_INNOCENT': len(INNOCENT)}}

    # what --save and --save_here wrote of the run around the tool
    saved = read(place.work / 'cmeta-task-saved-ctx.json')
    assert saved['tasks']['global']['host']['os_env'] == {} and saved['_env_left_out']['tasks/global/host/os_env']['ZQ_CANARY_TOKEN'] == len(CANARY)
    assert saved['tasks']['params']['env'] == {'ZQ_WORD_PLAIN': 'zq-word-plain'} and saved['_env_left_out']['tasks/params/env'] == {'ZQ_WORD_TOKEN': len(WORD)}

    # the key of the entry is its request: nothing of an environment
    meta = read(entry / '_cmeta.json')
    assert meta['params'] == {'name': 'one'} and meta['request_params'] == {'name': 'one'}

    # the script the tool kept of its command sets the variables that carry no secret, and names the others
    script = (entry / ('zq-saved-script' + ('.bat' if os.name == 'nt' else '.sh'))).read_text(encoding = 'utf-8')
    assert 'ZQ_WORD_PLAIN=zq-word-plain' in script and 'ZQ_STEP_TOKEN=' not in script and 'ZQ_WORD_TOKEN=' not in script
    assert script.rstrip().endswith('set before running this script: ZQ_STEP_TOKEN, ZQ_WORD_TOKEN')


def test_the_entry_is_reused_without_the_variables(place):
    saw = place.show('one')

    v = saw['variables']
    assert 'ZQ_CANARY_TOKEN' not in v and 'ZQ_INNOCENT' not in v, 'the process has none, and no file gave one'
    assert 'ZQ_TOOL_TOKEN' not in v, 'what the tool set and carries a secret is never taken from the cache'
    assert v['ZQ_TOOL_HOME'] == 'zq-tool-home-value' and v['ZQ_TOOL_PATH'].split(os.pathsep)[:2] == ['zq-a', 'zq-b']
    assert v['ZQ_PLAIN'] == 'zq-plain-value', 'a variable the tool handed on without a secret comes back'
    assert {k: v[k] for k in FRIENDS} == FRIENDS, 'the false friends come back with the reused result'
    assert saw['left_out'] == [], 'no command gets a text that says "left out"'

    entry, = place.entries('one')
    assert (entry / 'runs.txt').read_text().strip() == '1', 'reused: the tool did not run again'
    assert place.no_secret() == {}


def test_the_entry_is_reused_with_other_values_and_the_process_wins(place):
    saw = place.show('one', env = {'ZQ_CANARY_TOKEN': OTHER, 'ZQ_TOOL_TOKEN': OTHER_TOOL, 'ZQ_INNOCENT': 'zq-innocent-today'})

    v = saw['variables']
    assert v['ZQ_CANARY_TOKEN'] == OTHER and v['ZQ_TOOL_TOKEN'] == OTHER_TOOL and v['ZQ_INNOCENT'] == 'zq-innocent-today'
    assert v['ZQ_TOOL_HOME'] == 'zq-tool-home-value' and saw['left_out'] == []

    entry, = place.entries('one')
    assert (entry / 'runs.txt').read_text().strip() == '1', 'the same entry: its key never depended on a value'
    assert place.no_secret() == {}
    assert place.blocks_with_a_left_out_text() == []


def test_the_checks_for_a_left_out_text_find_a_planted_one(place):
    # No writer puts a text that says "left out" into a block of variables. If one did, the next command would get
    # it as a value - and the two checks used above would say so: shown here with a text planted into a result by hand.
    place.show('planted')
    entry, = place.entries('planted')
    file = entry / 'cmeta-task-cached-result.json'
    kept = file.read_bytes()
    result = json.loads(kept)
    result['_aggregate']['env']['ZQ_PLANTED'] = '<left out: 20 characters>'
    file.write_text(json.dumps(result, indent = 2, sort_keys = True) + '\n', encoding = 'utf-8')
    try:
        assert place.blocks_with_a_left_out_text() == ['cmeta-task-cached-result.json/_aggregate/env/ZQ_PLANTED']
        assert place.show('planted')['left_out'] == ['ZQ_PLANTED']
    finally:
        file.write_bytes(kept)
    assert place.blocks_with_a_left_out_text() == [] and place.show('planted')['left_out'] == []


def test_the_secret_category_names_what_it_fills_and_an_innocent_name_is_not_kept(place):
    # cx secret run <secret> --env.<an innocent name>={secret} -- <a cMeta command that sets the tool up and hands the variable on>
    file = place.shown / 'two.json'
    place.cx('secret', 'run', 'zq-token', '--env.ZQ_QUIET={secret}', '--env.ZQ_NOTE=zq-note', '--',
             sys.executable, '-m', 'cmeta', 'task', 'run', SHOW, '--name=two', f'--show={file}', '--forward=ZQ_QUIET,ZQ_NOTE', '--quiet')
    v = read(file)['variables']
    assert v['ZQ_QUIET'] == VAULT and v['ZQ_NOTE'] == 'zq-note' and v['CMETA_SECRET_VARS'] == 'ZQ_QUIET'

    entry, = place.entries('two')
    assert place.count(VAULT) == 0, 'the vault is outside the home: nothing in the home holds its value'
    result = read(entry / 'cmeta-task-cached-result.json')
    assert 'ZQ_QUIET' not in result['_aggregate']['env'] and result['_aggregate']['env']['ZQ_NOTE'] == 'zq-note'
    assert result['_env_left_out']['_aggregate/env']['ZQ_QUIET'] == len(VAULT)

    # the same variable without the secret category: an innocent name that nobody marked is kept - the mark decided
    place.show('three', '--forward=ZQ_QUIET', env = {'ZQ_QUIET': 'zq-not-a-secret'})
    entry3, = place.entries('three')
    assert read(entry3 / 'cmeta-task-cached-result.json')['_aggregate']['env']['ZQ_QUIET'] == 'zq-not-a-secret'

    # a secret that takes its value from a variable: the command inherits that variable too, and both are named; a
    # command of "cx secret run" that runs under another one keeps the names it was given
    file = place.shown / 'from-variable.json'
    place.cx('secret', 'run', 'zq-from-variable', '--env.ZQ_TARGET={secret}', '--',
             sys.executable, '-m', 'cmeta', 'task', 'run', SHOW, '--name=from-variable', f'--show={file}', '--forward=ZQ_TARGET,ZQ_SOURCE',
             '--quiet', env = {'ZQ_SOURCE': INNOCENT, 'CMETA_SECRET_VARS': 'ZQ_EARLIER'})
    v = read(file)['variables']
    assert v['ZQ_TARGET'] == INNOCENT and v['CMETA_SECRET_VARS'] == 'ZQ_EARLIER,ZQ_SOURCE,ZQ_TARGET'
    entry4, = place.entries('from-variable')
    assert read(entry4 / 'cmeta-task-cached-result.json')['_env_left_out']['_aggregate/env'] == \
        {'ZQ_TOOL_TOKEN': len(TOOL_TOKEN), 'ZQ_TARGET': len(INNOCENT), 'ZQ_SOURCE': len(INNOCENT)}
    assert place.no_secret() == {}


def test_this_machine_names_a_variable_for_one_run(place):
    # --use.init.secret_variables=<names or wildcards>: a variable with an innocent name carries a secret here;
    # --use.init.not_secret_variables=<names>: one whose name says "secret" does not (the keys of config::task, for one run)
    place.show('four', '--forward=ZQ_SETTING', '--use.init.secret_variables=ZQ_SET*', '--use.init.not_secret_variables=ZQ_TOOL_TOKEN',
               env = {'ZQ_SETTING': MACHINE})

    entry, = place.entries('four')
    result = read(entry / 'cmeta-task-cached-result.json')
    assert result['_env_left_out'] == {'_aggregate/env': {'ZQ_SETTING': len(MACHINE)}}
    assert result['_aggregate']['env']['ZQ_TOOL_TOKEN'] == TOOL_TOKEN, 'this machine said: no secret'
    assert place.count(MACHINE) == 0 and place.count(TOOL_TOKEN) == 1

    # the next run, without these words, gets from the entry what the file kept
    saw = place.show('four')
    assert saw['variables']['ZQ_TOOL_TOKEN'] == TOOL_TOKEN and 'ZQ_SETTING' not in saw['variables'] and saw['left_out'] == []

    # the entry goes: the checks below count the made-up secrets in the whole home again
    shutil.rmtree(entry)
    assert place.no_secret() == {}

    # the same word kept by this machine: the key secret_variables of config::task (cx config set task --meta.<key>=...)
    place.cx('config', 'set', 'task', '--meta.secret_variables=ZQ_SET*,CORP_LICENSE')
    try:
        place.show('five', '--forward=ZQ_SETTING', env = {'ZQ_SETTING': MACHINE})
        entry5, = place.entries('five')
        assert read(entry5 / 'cmeta-task-cached-result.json')['_env_left_out'] == \
            {'_aggregate/env': {'ZQ_SETTING': len(MACHINE), 'ZQ_TOOL_TOKEN': len(TOOL_TOKEN)}}
    finally:
        place.cx('config', 'set', 'task', '--meta.secret_variables', '--unset')
    assert place.no_secret() == {}


def test_the_task_engine_v1_keeps_the_same(place):
    place.cx('task', 'run', TOOL, '--api=1', '--name=by-v1', f'--env.ZQ_WORD_TOKEN={WORD}', '--quiet', env = WITH_SECRETS)

    entry, = place.entries('by-v1')
    result = read(entry / 'cmeta-task-cached-result.json')
    assert '_cmeta_entry_path' not in result, 'written by the engine v1 (v2 records the place of the entry)'
    assert result['_aggregate']['env']['ZQ_TOOL_HOME'] == 'zq-tool-home-value' and 'ZQ_TOOL_TOKEN' not in result['_aggregate']['env']
    assert result['_env_left_out'] == {'_aggregate/env': {'ZQ_TOOL_TOKEN': len(TOOL_TOKEN)}}
    ctx = read(entry / 'cmeta-task-cached-ctx.json')
    assert ctx['tasks']['global']['host']['os_env'] == {} and ctx['_env_left_out']['tasks/global/host/os_env']['ZQ_CANARY_TOKEN'] == len(CANARY)
    assert place.no_secret() == {}

    # reused by v1, in a process without the variables
    place.cx('task', 'run', TOOL, '--api=1', '--name=by-v1', '--quiet')
    assert (entry / 'runs.txt').read_text().strip() == '1'
    assert place.blocks_with_a_left_out_text() == []


def test_a_reproduction_folder_keeps_no_secret(place):
    # cx ... -r: the request that reruns the command, the words of the command line in run.json and in the README
    work = place.work / 'repro-run'
    work.mkdir()
    place.cx('task', 'run', TOOL, '--name=for-repro', f'--env.ZQ_WORD_TOKEN={WORD}', '--env.ZQ_WORD_PLAIN=zq-word-plain', '-r', '--quiet',
             cwd = work, env = WITH_SECRETS)

    folder, = [p for p in (work / 'repro').iterdir() if p.is_dir()]
    request = read(folder / 'repro.json')
    assert request['env'] == {'ZQ_WORD_PLAIN': 'zq-word-plain'} and '_env_left_out' not in request, 'a request has no key but its parameters'
    run = read(folder / 'run.json')
    assert f'--env.ZQ_WORD_TOKEN=<left out: {len(WORD)} characters>' in run['command_line']
    assert run['env_left_out'] == {'env': {'ZQ_WORD_TOKEN': len(WORD)}, 'command_line': {'ZQ_WORD_TOKEN': len(WORD)}}
    assert f'--env.ZQ_WORD_TOKEN=<left out: {len(WORD)} characters>' in (folder / 'README.md').read_text(encoding = 'utf-8')
    assert place.no_secret(work / 'repro') == {}

    # Beside the folder, the cMeta engine itself writes the request and the result of a run with -r as they are
    # (cmeta-repro-input.json, cmeta-repro-output.json: its files, not the task category's). The clean-up knows them
    # by their names: the request stays a request (no key but its parameters), the result names what was left out.
    place.cx('task', 'clean-env', f'--path={work}', '--apply')
    assert place.no_secret() == {}
    if (work / 'cmeta-repro-input.json').is_file():
        again = read(work / 'cmeta-repro-input.json')
        assert again['env'] == {'ZQ_WORD_PLAIN': 'zq-word-plain'} and '_env_left_out' not in again
    if (work / 'cmeta-repro-output.json').is_file():
        assert 'ZQ_TOOL_TOKEN' not in read(work / 'cmeta-repro-output.json')['_aggregate']['env']

    # the rerun from the request takes the variable from its own environment
    place.cx('@' + str(folder / 'repro.json'), cwd = work, env = {'ZQ_WORD_TOKEN': OTHER})
    assert place.no_secret() == {}


def test_the_parameters_of_a_rendered_container_keep_no_secret(place):
    # cx container render <template> --out=<folder> writes cmeta-params.json: through the task category's rule
    # (its command "kept", for a Python caller alone)
    out = place.work / 'rendered'
    place.cx('container', 'render', 'debian', '--engine=docker', f'--out={out}', f'--env.ZQ_API_TOKEN={CANARY}', '--env.ZQ_MODE=zq-mode')

    params = read(out / 'debian' / 'cmeta-params.json')
    assert params['run']['env']['ZQ_MODE'] == 'zq-mode' and 'ZQ_API_TOKEN' not in params['run']['env']
    assert params['_env_left_out'] == {'run/env': {'ZQ_API_TOKEN': len(CANARY)}}
    assert place.no_secret() == {}

    code, out = place.cx('task', 'kept', ok = False)
    assert code != 0 and 'is for a Python caller' in out


def old_text(data):
    """A file as the task engine wrote it before the rule: every value in it."""
    return (json.dumps(data, indent = 2, sort_keys = True) + '\n').encode('utf-8')


def lines_that_went(old, new):
    """The lines of a text that are not in the new one (a comma at the end of a line is no difference)."""
    kept = {x.rstrip(',') for x in new.splitlines()}
    return [x for x in old.splitlines() if x.rstrip(',') not in kept]


def test_the_clean_up_of_an_entry_made_before(place):
    # an entry of today, given back the files of before: the environment with its values in the context of the
    # entry, a secret among the variables of its result, a program's build folder inside it, and what --save wrote
    place.show('before')
    entry, = place.entries('before')
    process = {'PATH': 'zq-path-of-before', 'ZQ_CANARY_TOKEN': CANARY, 'ZQ_INNOCENT': INNOCENT, 'CMETA_SECRET_VARS': 'ZQ_INNOCENT'}

    ctx = read(entry / 'cmeta-task-cached-ctx.json')
    ctx.pop('_env_left_out')
    ctx['tasks']['global']['host']['os_env'] = dict(process)
    ctx['tasks']['local']['cmd']['cur_env'] = dict(process)
    result = read(entry / 'cmeta-task-cached-result.json')
    result.pop('_env_left_out')
    result['_aggregate']['env']['ZQ_TOOL_TOKEN'] = TOOL_TOKEN

    (entry / 'tmp').mkdir()
    files = {entry / 'cmeta-task-cached-ctx.json': old_text(ctx), entry / 'cmeta-task-cached-result.json': old_text(result),
             entry / 'cmeta-task-saved-ctx.json': old_text(ctx), entry / 'tmp' / '_repro_ctx_compile.json': old_text({'ctx': ctx, 'result': result}),
             entry / 'tmp' / '_repro_ctx_run.json': old_text({'ctx': ctx, 'result': {'return': 0}})}
    for file, text in files.items():
        file.write_bytes(text)
    assert place.count(CANARY) == 4 and place.count(INNOCENT) == 4 and place.count(TOOL_TOKEN) == 2

    # an entry made before is read as it is: its result still hands on what it kept
    assert place.show('before')['variables']['ZQ_TOOL_TOKEN'] == TOOL_TOKEN

    # a copy of the entry outside the home, with a reproduction folder beside it: for --path
    copy = place.root / 'copy-of-a-cache'
    shutil.copytree(entry, copy / 'cache' / entry.name)
    repro = copy / 'repro' / '20261215-200000'
    repro.mkdir(parents = True)
    words = ['task', 'run', 'x', f'--env.ZQ_WORD_TOKEN={WORD}']
    (repro / 'repro.json').write_bytes(old_text({'arg1': 'x', 'env': {'ZQ_WORD_TOKEN': WORD}}))
    (repro / 'run.json').write_bytes(old_text({'command_line': words, 'return': 0}))
    (repro / 'tools.json').write_bytes(b'{}\n')
    (repro / 'README.md').write_text('# Reproduce this run\n\n    ' + ' '.join(words) + '\n', encoding = 'utf-8')

    # the plan: counts by file and by the NAME of a variable, no value, nothing changed
    code, plan = place.cx('task', 'clean-env')
    assert not any(s in plan for s in SECRETS), 'a plan never shows a value'
    assert '5 file(s) hold what is no longer kept' in plan and 'Nothing was changed' in plan and 'Not reached' in plan
    for name in ('cmeta-task-cached-ctx.json', 'cmeta-task-cached-result.json', 'cmeta-task-saved-ctx.json', '_repro_ctx_compile.json', '_repro_ctx_run.json'):
        assert re.search(r'^\s+1\s+\d+\s+%s$' % re.escape(name), plan, re.M), name
    assert re.search(r'^\s+4\s+ZQ_CANARY_TOKEN  \(its name\)$', plan, re.M) and re.search(r'^\s+2\s+ZQ_TOOL_TOKEN  \(its name\)$', plan, re.M)
    assert re.search(r'^\s+4\s+ZQ_INNOCENT  \(named by the secret category or a gateway\)$', plan, re.M)
    assert all(file.read_bytes() == text for file, text in files.items())

    # a word the command does not know is refused: nothing is cleaned by a mistyped line
    code, out = place.cx('task', 'clean-env', '--aply', ok = False)
    assert code != 0 and all(file.read_bytes() == text for file, text in files.items())

    # an entry that a process is building is passed over, and said
    from cmeta.utils import files as engine_files
    lock = engine_files.PathLock(engine_files._get_lockfile_path(os.path.normpath(str(entry))))
    lock.acquire(timeout = 0)
    try:
        code, out = place.cx('task', 'clean-env', '--apply')
        # (named with its repository: a command that is given a bare name of an entry looks in "local" alone)
        assert re.search(r'passed over: local:%s \(a process is building it\)' % re.escape(entry.name.split(',')[0]), out), out[-2000:]
        assert 'Nothing to leave out' in out and all(file.read_bytes() == text for file, text in files.items())
    finally:
        lock.release()

    # the change
    code, out = place.cx('task', 'clean-env', '--apply')
    assert 'Changed: 5 file(s)' in out and not any(s in out for s in SECRETS)
    assert place.no_secret() == {}
    assert not list(entry.rglob('*.new')), 'nothing is left beside the files'
    assert place.blocks_with_a_left_out_text() == []

    # ... and the rest of each file is what it was: the lines that went are the variables that were left out and the
    # first lines of their blocks, the text ends as it did
    for file, text in files.items():
        went = lines_that_went(text.decode('utf-8'), file.read_text(encoding = 'utf-8'))
        assert went and all(re.search(r'^\s*"(PATH|ZQ_CANARY_TOKEN|ZQ_INNOCENT|CMETA_SECRET_VARS|ZQ_TOOL_TOKEN|os_env|cur_env)": ', x) for x in went), (file.name, went)
        assert file.read_bytes().endswith(b'}\n') and b'\r' not in file.read_bytes()

    # a file that is used again keeps the values of its os_env that carry no secret; a file nothing reads keeps none
    kept = read(entry / 'tmp' / '_repro_ctx_compile.json')
    assert kept['ctx']['tasks']['global']['host']['os_env'] == {'PATH': 'zq-path-of-before', 'CMETA_SECRET_VARS': 'ZQ_INNOCENT'}
    assert kept['_env_left_out']['ctx/tasks/global/host/os_env'] == {'ZQ_CANARY_TOKEN': len(CANARY), 'ZQ_INNOCENT': len(INNOCENT)}
    kept = read(entry / 'tmp' / '_repro_ctx_run.json')
    assert kept['ctx']['tasks']['global']['host']['os_env'] == {} and len(kept['_env_left_out']['ctx/tasks/global/host/os_env']) == 4

    # once: a second run finds nothing, and the entry is still the tool's
    code, out = place.cx('task', 'clean-env', '--apply')
    assert 'Nothing to leave out' in out
    saw = place.show('before')
    assert (entry / 'runs.txt').read_text().strip() == '1' and saw['left_out'] == [] and 'ZQ_TOOL_TOKEN' not in saw['variables']

    # --path: every such file under a folder, and a reproduction folder; the plan first
    assert place.count(CANARY, copy) == 4 and place.count(WORD, copy) == 3
    code, plan = place.cx('task', 'clean-env', f'--path={copy}')
    assert '8 file(s) hold what is no longer kept' in plan and place.count(CANARY, copy) == 4 and not any(s in plan for s in SECRETS)
    assert re.search(r'^\s+1\s+1\s+repro/README\.md$', plan, re.M), 'the README of a reproduction folder is a file of its own'
    code, out = place.cx('task', 'clean-env', f'--path={copy}', '--apply')
    assert 'Changed: 8 file(s)' in out and place.no_secret(copy) == {}
    assert (repro / 'README.md').read_text(encoding = 'utf-8') == \
        f'# Reproduce this run\n\n    task run x --env.ZQ_WORD_TOKEN=<left out: {len(WORD)} characters>\n'
    assert read(repro / 'repro.json') == {'arg1': 'x', 'env': {}}
    code, out = place.cx('task', 'clean-env', f'--path={copy}', '--apply')
    assert 'Nothing to leave out' in out

    code, out = place.cx('task', 'clean-env', f'--path={copy / "none"}', ok = False)
    assert code != 0 and 'is not a folder' in out


def test_the_clean_up_holds_the_lock_of_one_entry_at_a_time(place):
    """A lock is an open file. The change locks each entry while its files are changed - and lets go of it before
    the next: a home with more entries than a process may hold open files (hundreds; 256 on one system) is cleaned
    like a small one, and no entry stays locked for the whole run."""
    assert len(list((place.home / 'repos' / 'local' / 'cache').glob('*/_cmeta.json'))) >= 3, 'the tests before left entries'
    code = '''
import json
import cmeta.utils.files as files
from cmeta import CMeta

held = {'now': 0, 'most': 0, 'all': 0}

class Counting(files.PathLock):
    def acquire(self, *args, **params):
        r = super().acquire(*args, **params)
        if 'clean-env' in str(params.get('note')):
            self.counted = True
            held['now'] += 1
            held['all'] += 1
            held['most'] = max(held['most'], held['now'])
        return r

    def release(self, *args, **params):
        if getattr(self, 'counted', False):
            self.counted = False
            held['now'] -= 1
        return super().release(*args, **params)

files.PathLock = Counting
r = CMeta().access({'category': 'task', 'command': 'clean_env', 'apply': True, 'con': False})
print('ZQ-LOCKS ' + json.dumps(dict(held, **{'return': r['return'], 'skipped': len(r.get('skipped') or {})})))
'''
    p = subprocess.run([sys.executable, '-c', code], env = place.env(), cwd = str(place.work), stdin = subprocess.DEVNULL,
                       stdout = subprocess.PIPE, stderr = subprocess.STDOUT, timeout = 900)
    out = p.stdout.decode('utf-8', 'replace')
    said = [line for line in out.splitlines() if line.startswith('ZQ-LOCKS ')]
    assert p.returncode == 0 and said, out[-3000:]
    held = json.loads(said[-1][len('ZQ-LOCKS '):])
    assert held['return'] == 0 and held['skipped'] == 0 and held['all'] >= 3, held
    assert held['most'] == 1 and held['now'] == 0, f'{held["most"]} entries were locked at once'
