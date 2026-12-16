"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

What a file keeps of an environment - the rule of category/task/api/ctask.py, offline (no engine):

- the names that carry a secret and the false friends that stay; a value that says it (a URL with a password inside,
  a private key); the names the secret category or a gateway mark, and the machine's own words;
- a context and a result as a file keeps them: a copy of a whole environment keeps no value, the variables a task
  sets keep theirs unless they carry a secret, what is left out is REMOVED from its block and named in the record of
  the file - no text ever stands in the place of a value - and the data of the run itself is not touched;
- the words of a command line; a request (no record: its keys are parameters);
- the variables this repository's own artifacts set are not taken for secrets (a guard for the list of words);
- the writers beside the task engine: the result of the host task that comes from a file, what a gateway gives,
  the machine's words for one run (task init), the names "cx secret run" gives.

The clean-up of the files made before the rule: test_task_clean_env.py. End to end: test_task_env_kept_runs.py.
"""

import copy
import importlib.util
import json
import pathlib

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

VALUE = 'zq-canary-value-1234'      # a made-up secret: never a real one


@pytest.fixture(scope = 'module')
def rule():
    spec = importlib.util.spec_from_file_location('ctask_env_kept_under_test', str(REPO_ROOT / 'category' / 'task' / 'api' / 'ctask.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SECRET = '''ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN OPENAI_API_KEY AZURE_OPENAI_API_KEY GEMINI_API_KEY GOOGLE_API_KEY HF_TOKEN
HUGGING_FACE_HUB_TOKEN GITHUB_TOKEN GH_TOKEN GITHUB_PAT FORGE_TOKEN CI_JOB_TOKEN NPM_TOKEN NODE_AUTH_TOKEN TWINE_PASSWORD
UV_PUBLISH_TOKEN CLOUD_ACCESS_KEY_ID CLOUD_SECRET_ACCESS_KEY CLOUD_SESSION_TOKEN AZURE_CLIENT_SECRET AZURE_STORAGE_KEY
AZURE_STORAGE_CONNECTION_STRING DOCKER_PASSWORD DOCKER_AUTH_CONFIG VAULT_TOKEN TS_AUTHKEY
CLOUDFLARE_API_TOKEN TRACKER_API_KEY ERRORS_DSN CHAT_WEBHOOK_URL PAYMENTS_SECRET_KEY SMS_AUTH_TOKEN SMTP_PASSWORD SMTP_PASS
PGPASSWORD MYSQL_PWD RESTIC_PASSWORD BORG_PASSPHRASE SSHPASS SSH_PRIVATE_KEY KEYSTORE_PASSWORD LICENSE_KEY
CMETA_AI_GATEWAY_KEY CMETA_AI_GATEWAY_CLIENT_KEY CMETA_PROTECTION_PASSPHRASE CLAUDE_CODE_OAUTH_TOKEN CODEX_API_KEY JWT_SECRET
SESSION_SECRET COOKIE_SECRET CSRF_TOKEN ACCESS_TOKEN BEARER_TOKEN OAUTH_TOKEN CLIENT_SECRET ENCRYPTION_KEY MASTER_KEY
HTTP_AUTHORIZATION BASIC_AUTH HTPASSWD API_KEY APIKEY X_APIKEY KEY TOKEN SECRET PASSWORD AUTH DB_PASS WIFI_PSK MY_JWT
PUZZLE_SESSION PHPSESSID JSESSIONID ORG_GRADLE_PROJECT_signingKey ORG_GRADLE_PROJECT_signingPassword API_KEY_2 TOKEN1
OPENCODE_CONFIG_CONTENT ZQ_CANARY_TOKEN +HF_TOKEN x-api-key Authorization Cookie Proxy-Authorization X-Auth-Token
RCLONE_CONFIG_PASS SIGNATURE_KEY PRIVATE_REGISTRY MONITOR_LICENSE_KEY DATA_SITE_KEY COMPUTE_TOKEN_ID METRICS_APP_KEY
ANTHROPIC_CUSTOM_HEADERS TRACES_EXPORTER_HEADERS REGISTRY_PRIVATE MYAPP_SESSION GPG_KEY CACHE_KEY'''.split()

# The false friends: the working directory, the sockets and terminals of ssh and gpg, the X authority file (a path),
# keyboards, sessions of a desktop and a terminal, counts of tokens, programs that ask for a password, paths; the
# name of a setting of git, public keys, names that end with a word for a place or for a setting (where a key is,
# how long a token lives), the identifiers of sessions
STAY = '''PATH +PATH LD_LIBRARY_PATH DYLD_LIBRARY_PATH LIBRARY_PATH CPATH PYTHONPATH CLASSPATH PKG_CONFIG_PATH CMAKE_PREFIX_PATH
HOME USERPROFILE APPDATA LOCALAPPDATA TEMP TMP TMPDIR PWD OLDPWD SHELL TERM LANG LC_ALL USER USERNAME LOGNAME HOSTNAME
COMPUTERNAME SESSIONNAME DISPLAY XAUTHORITY SSH_AUTH_SOCK SSH_AGENT_PID GPG_TTY GPG_AGENT_INFO XDG_SESSION_ID XDG_SESSION_TYPE
XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS DESKTOP_SESSION GDMSESSION SESSION_MANAGER TERM_SESSION_ID WT_SESSION
CMETA_TEST_SESSION CMETA_SECRET_VARS CMETA_AI_GATEWAY_VARS CC CXX CFLAGS JAVA_HOME ANDROID_HOME CUDA_HOME CUDA_PATH
CUDA_VISIBLE_DEVICES HF_HOME HF_HUB_CACHE TOKENIZERS_PARALLELISM CARGO_HOME RUSTUP_HOME VIRTUAL_ENV CONDA_PREFIX
OMP_NUM_THREADS HSA_OVERRIDE_GFX_VERSION OCL_ICD_FILENAMES VULKAN_SDK SDKROOT MOJO_PYTHON MAX_TOKENS
CLAUDE_CODE_MAX_OUTPUT_TOKENS MAX_THINKING_TOKENS KEYBOARD_LAYOUT KEYTIMEOUT XKB_DEFAULT_LAYOUT DOCKER_BUILDKIT DOCKER_HOST
KUBECONFIG CMETA_HOME CMETA_ON CMETA_GENERATOR CMETA_AI_RUN GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_ASKPASS
SSH_ASKPASS SUDO_ASKPASS VSCODE_GIT_ASKPASS_NODE GIT_TERMINAL_PROMPT GNUPGHOME HTTP_PROXY HTTPS_PROXY NO_PROXY SSL_CERT_FILE
NUMBER_OF_PROCESSORS PROCESSOR_IDENTIFIER PATHEXT COMSPEC SYSTEMROOT PSMODULEPATH VSINSTALLDIR INCLUDE LIB LIBPATH
__VSCMD_PREINIT_PATH VSCMD_ARG_app_plat MSYSTEM WSL_DISTRO_NAME TERM_PROGRAM CLOUD_PROFILE CLOUD_REGION AZURE_TENANT_ID
AZURE_CLIENT_ID ANTHROPIC_BASE_URL ANTHROPIC_MODEL OPENAI_BASE_URL OLLAMA_HOST LLAMA_CACHE DEBSIGN_KEYID KEYMAP_FILE
PASSTHROUGH BYPASS_CHECKS TWINE_USERNAME DATA_SITE_USERNAME ProgramFiles(x86) CommonProgramW6432 Content-Type Accept User-Agent
ONEAPI_ROOT MKLROOT TBBROOT CMPLR_ROOT INTEL_TARGET_ARCH SETVARS_COMPLETED WindowsSdkDir VCToolsInstallDir UCRTVersion
JAVA_PATH ANDROID_SDK_ROOT OCL_ICD_VENDORS _OLD_VIRTUAL_PATH PS1 CONDA_DEFAULT_ENV CMETA_TARGETS PIP_INDEX_URL
GIT_CONFIG_KEY_0 GIT_CONFIG_COUNT GIT_CONFIG_VALUE_0 GOPRIVATE HF_TOKEN_PATH BIGTOKEN_CACHE_DIR BUILD_CACHE_KEY_PREFIX
SSH_KEY_PATH DEPLOY_PRIVATE_KEY_FILE CLOUD_SHARED_CREDENTIALS_FILE GOOGLE_APPLICATION_CREDENTIALS LESSKEY
CIBW_ENVIRONMENT_PASS_LINUX APT_KEY_DONT_WARN_ON_DANGEROUS_USAGE CLAUDE_CODE_API_KEY_HELPER_TTL_MS SSH_PUBLIC_KEY
SIGNING_PUBKEY KEY_ALIAS OAUTH_CALLBACK_PORT SECURITYSESSIONID GNOME_SHELL_SESSION_MODE PI_CODING_AGENT_SESSION_DIR
CLAUDE_CODE_SESSION_ID AUTH_MODE TOKEN_TYPE TOKEN_TIMEOUT SESSION_TOKEN_TTL'''.split()


def test_the_names_that_carry_a_secret_and_the_false_friends(rule):
    assert [n for n in SECRET if rule.carries_secret(n, 'x') != 'name'] == []
    assert [n for n in STAY if rule.carries_secret(n, 'x')] == []

    # ... in any case, and whatever the value: a name alone decides (an empty value too)
    assert rule.carries_secret('hf_token') == 'name' and rule.carries_secret('Gh_Token', '') == 'name'
    assert rule.carries_secret('') == '' and rule.carries_secret(None) == ''

    # ... but for a switch: it says yes or no, whatever it is called (the same name with another value is a secret's)
    for name in ('HF_HUB_DISABLE_IMPLICIT_TOKEN', 'DEPLOY_HOST_KEY_CHECKING', 'CLAUDE_CODE_SKIP_BEDROCK_AUTH'):
        assert [rule.carries_secret(name, v) for v in ('1', '0', 'true', 'False', ' no ', 'x')] == [''] * 5 + ['name'], name

    # a session is the last word of a name (MYAPP_SESSION); its identifier, its folder, its kind are not one
    assert rule.carries_secret('ZQ_SESSION', 'x') == 'name' and rule.carries_secret('ZQ_SESSION_KIND', 'x') == ''


def test_a_value_says_it(rule):
    assert rule.carries_secret('PIP_INDEX_URL', 'https://someone:' + VALUE + '@example.org/simple') == 'value'
    assert rule.carries_secret('HTTPS_PROXY', 'http://someone:' + VALUE + '@proxy.example.org:8080') == 'value'
    assert rule.carries_secret('REDIS', 'redis://:' + VALUE + '@example.org:6379/0') == 'value'       # no user, a password
    assert rule.carries_secret('DEPLOY', 'x\n-----BEGIN OPENSSH PRIVATE KEY-----\nabc') == 'value'
    assert rule.carries_secret('DEPLOY', '-----BEGIN PGP PRIVATE KEY BLOCK-----\nabc') == 'value'

    # a token alone before the @, a password that is empty, a connection string, a signed URL, a header
    assert rule.carries_secret('GIT_URL', 'https://' + VALUE + '@example.org/x/y.git') == 'value'
    assert rule.carries_secret('GIT_URL', 'https://someone:@example.org/x/y.git') == 'value'
    assert rule.carries_secret('STORE', 'DefaultEndpointsProtocol=https;AccountName=zq;AccountKey=' + VALUE) == 'value'
    assert rule.carries_secret('DATABASE', 'Server=db.example.org;User Id=zq;Password=' + VALUE + ';') == 'value'
    assert rule.carries_secret('MODEL_URL', 'https://example.org/m.bin?X-Zq-Date=1&X-Zq-Signature=' + VALUE) == 'value'
    assert rule.carries_secret('MODEL_URL', 'https://example.org/m.bin?access_token=' + VALUE + '&page=2') == 'value'
    assert rule.carries_secret('MODEL_URL', 'https://example.org/m.bin?max_tokens=5&sort_key=name&designature=x') == ''
    assert rule.carries_secret('MODEL_URL', 'https://example.org/m.bin?key=' + VALUE) == 'value'
    assert rule.carries_secret('GIT_CONFIG_VALUE_0', 'Authorization: Bearer ' + VALUE) == 'value'
    assert rule.carries_secret('ZQ_EXTRA', 'x-api-key: ' + VALUE) == 'value'
    assert rule.carries_secret('STORE', 'AccountName=zq;EndpointSuffix=example.org') == ''
    assert rule.carries_secret('NOTE', 'the password = is not said here') == 'value', 'a text that names a password is taken for one'

    # a URL without a password, a user alone (ssh://git@...), a path with a colon and an @: no secret
    assert rule.carries_secret('HTTPS_PROXY', 'http://proxy.example.org:8080') == ''
    assert rule.carries_secret('GIT_URL', 'ssh://git@example.org/x/y.git') == ''
    assert rule.carries_secret('PIP_INDEX_URL', 'https://example.org/simple') == ''
    assert rule.carries_secret('PATH', 'C:\\a;D:\\b@c') == ''


def test_marks_and_the_machines_own_words(rule):
    # the secret category or a gateway put the variable there: whatever it is called
    assert rule.carries_secret('ZQ_INNOCENT', 'x', marked = {'ZQ_INNOCENT'}) == 'marked'
    env = {'ZQ_INNOCENT': VALUE, 'CMETA_SECRET_VARS': 'ZQ_INNOCENT, ZQ_OTHER', 'CMETA_AI_GATEWAY_VARS': 'ANTHROPIC_BASE_URL,zq_header_1'}
    assert rule.env_marked(env) == {'ZQ_INNOCENT', 'ZQ_OTHER', 'ANTHROPIC_BASE_URL', 'ZQ_HEADER_1'}
    assert rule.env_marked({}) == set() and rule.env_marked(None) == set()

    # the machine names a variable (wildcards), or says that a name only looks like a secret's
    assert rule.carries_secret('CORP_LICENSE', 'x', secret = ('CORP_*',)) == 'configured'
    assert rule.carries_secret('KEY_OF_THE_MAP', 'x') == 'name'
    assert rule.carries_secret('KEY_OF_THE_MAP', 'x', not_secret = ('KEY_OF_THE_MAP',)) == ''

    # ... which never undoes a mark, a configured name or a value that says it
    assert rule.carries_secret('KEY_OF_THE_MAP', 'x', marked = {'KEY_OF_THE_MAP'}, not_secret = ('KEY_OF_THE_MAP',)) == 'marked'
    assert rule.carries_secret('PLAIN', 'https://a:' + VALUE + '@example.org', not_secret = ('PLAIN',)) == 'value'

    assert rule.env_names('a, B;c  d') == ['A', 'B', 'C', 'D'] and rule.env_names(['x', ' y ']) == ['X', 'Y'] and rule.env_names(None) == []

    # a key of a config that holds something else names nothing (and takes no run down)
    assert [rule.env_names(x) for x in (True, 5, 1.5, {'a': 1})] == [[]] * 4 and rule.env_names(['a', 5, None, True]) == ['A']


def test_env_rule_reads_the_environment_the_host_copy_and_the_config(rule):
    ctx = {'tasks': {'global': {'host': {'os_env': {'CMETA_AI_GATEWAY_VARS': 'ZQ_GW'}},
                                'init': {'secret_variables': 'corp_*, zq_named', 'not_secret_variables': ['KEY_OF_THE_MAP']}}}}
    r = rule.env_rule(ctx, None, environ = {'CMETA_SECRET_VARS': 'ZQ_FROM_RUN'})
    assert r == {'marked': {'ZQ_GW', 'ZQ_FROM_RUN'}, 'secret': ['CORP_*', 'ZQ_NAMED'], 'not_secret': ['KEY_OF_THE_MAP']}

    # a run without the task init asks the config category
    class CM:
        def access(self, request):
            assert request['category'].startswith('config') and request['command'] == 'get' and request['arg1'] == 'task'
            return {'return': 0, 'config_cmeta': {'secret_variables': ['zq_one']}}

    assert rule.env_rule({}, CM(), environ = {})['secret'] == ['ZQ_ONE']
    assert rule.env_rule(None, None, environ = {}) == {'marked': set(), 'secret': [], 'not_secret': []}

    # a config that holds something else, that is not there (16), that cannot be read: no names, and the run goes on -
    # who can say it (cx task clean-env) is told that the machine's words were not read
    class Odd:
        def __init__(self, answer):
            self.answer = answer

        def access(self, request):
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    assert rule.env_rule({}, Odd({'return': 0, 'config_cmeta': {'secret_variables': True, 'not_secret_variables': 5}}), environ = {}) == \
        {'marked': set(), 'secret': [], 'not_secret': []}
    assert rule.env_rule({}, Odd({'return': 16, 'error': 'not found'}), environ = {}) == {'marked': set(), 'secret': [], 'not_secret': []}
    assert rule.env_rule({}, Odd({'return': 1, 'error': 'zq-broken'}), environ = {})['config_unread'] == 'zq-broken'
    assert rule.env_rule({}, Odd(RuntimeError('zq')), environ = {})['config_unread'] == 'RuntimeError'


def test_which_keys_hold_variables(rule):
    assert [rule.env_block(k) for k in ('os_env', 'cur_env', 'collected_env_before', 'collected_env_after', 'os_environ', 'OS_ENV')] == ['whole'] * 6
    assert [rule.env_block(k) for k in ('secrets', 'env_secrets', 'Secrets')] == ['secrets'] * 3
    assert [rule.env_block(k) for k in ('env', 'envs', 'genv', 'env_added', 'env_removed', 'run_time_env', 'venv_extra_env',
                                        'pip_install_env', 'headers', 'request_headers', 'tool_caches', 'ENV', 'environ',
                                        'environment', 'extra_envs')] == ['set'] * 15
    assert [rule.env_block(k) for k in ('venv', 'detect-python-env', 'params', 'tool_path', 'key', 'variables', 7, None)] == [''] * 8


def context():
    """A context as the task engine holds one: the host's copy of the environment, the last command's, what the
    tools added, the parameters and the words of the command line."""
    process = {'PATH': 'zq-path', 'HOME': 'zq-home', 'ZQ_CANARY_TOKEN': VALUE, 'ZQ_INNOCENT': 'zq-innocent-value-9999',
               'CMETA_SECRET_VARS': 'ZQ_INNOCENT', 'EMPTY': ''}
    return {
        'origin': {'cli': {'caller': 'cx', 'cmd': ['task', 'run', 'x', '--env.ZQ_WORD_TOKEN=' + VALUE, '--env.ZQ_PLAIN=plain',
                                                 '--use.tool.env.+ZQ_KEYS=' + VALUE, '--', '--env.AFTER_TOKEN=another-programs-word']},
                   'params': {'env': {'ZQ_WORD_TOKEN': VALUE, 'ZQ_PLAIN': 'plain'}, 'arg1': 'x'}},
        'tasks': {
            'global': {'host': {'os': {'uname': 'zq'}, 'os_env': dict(process), 'vars': {'os_sep': '/'}},
                       'tool': {'path': 'zq-tool', '_aggregate': {'env': {'+PATH': ['zq-a', 'zq-b'], 'ZQ_TOOL_HOME': 'zq-home',
                                                                           'ZQ_TOOL_TOKEN': VALUE}},
                                '_env_left_out': {'_aggregate/env': {'ZQ_EARLIER_KEY': 9}}}},
            'local': {'cmd': {'cur_env': dict(process, ZQ_SET='1'), 'env': {'ZQ_SET': '1'}, 'cmd': 'echo zq', 'returncode': 0,
                              'env_added': {'ZQ_ADDED': 'added', 'ZQ_ADDED_SECRET': VALUE}}},
            'aggregated': {'env': {'+PATH': ['zq-a', 'zq-b'], 'ZQ_TOOL_HOME': 'zq-home', 'ZQ_TOOL_TOKEN': VALUE, 'ZQ_INNOCENT': 'copied'}},
            'params': {'secrets': {'ZQ_BUILD': VALUE, 'names': ['A', 'B'], 'on': True, 'none': ''},
                       'env_secrets': {'ZQ_RUN': VALUE}, 'headers': {'Authorization': 'Bearer ' + VALUE, 'Accept': 'text/plain'},
                       'per_system': {'env': {'linux': {'ZQ_DEEP_TOKEN': VALUE, 'ZQ_DEEP': 'deep'}, 'steps': [{'env': {'ZQ_STEP_KEY': VALUE}}]}}},
        },
    }


def test_a_context_as_a_file_keeps_it(rule):
    ctx = context()
    before = copy.deepcopy(ctx)
    why = {}

    kept, left = rule.kept(ctx, rule.env_rule(ctx, None, environ = {}), why = why)

    assert ctx == before, 'the run goes on with every value: its context is not touched'
    assert VALUE not in json.dumps(kept) and 'zq-innocent-value-9999' not in json.dumps(kept)
    assert rule.LEFT_OUT_RE.search(json.dumps([v for k, v in kept.items() if k != 'origin'])) is None, \
        'nothing stands in the place of a value in a block'

    # a copy of a whole environment keeps no value: every name is in the record, with the length of its value
    host, cmd = kept['tasks']['global']['host'], kept['tasks']['local']['cmd']
    assert host['os_env'] == {} and cmd['cur_env'] == {}
    assert left['tasks/global/host/os_env'] == {'PATH': 7, 'HOME': 7, 'ZQ_CANARY_TOKEN': len(VALUE), 'ZQ_INNOCENT': 22,
                                                'CMETA_SECRET_VARS': 11, 'EMPTY': 0}
    assert set(left['tasks/local/cmd/cur_env']) == set(left['tasks/global/host/os_env']) | {'ZQ_SET'}
    assert host['os'] == {'uname': 'zq'} and host['vars'] == {'os_sep': '/'}, 'what is no variable stays'

    # the variables a task sets keep their values, unless they carry a secret: by name, by the mark of the secret category
    assert kept['tasks']['aggregated']['env'] == {'+PATH': ['zq-a', 'zq-b'], 'ZQ_TOOL_HOME': 'zq-home'}
    assert left['tasks/aggregated/env'] == {'ZQ_TOOL_TOKEN': len(VALUE), 'ZQ_INNOCENT': 6}
    assert kept['tasks']['global']['tool']['_aggregate']['env'] == {'+PATH': ['zq-a', 'zq-b'], 'ZQ_TOOL_HOME': 'zq-home'}
    assert cmd['env'] == {'ZQ_SET': '1'} and cmd['env_added'] == {'ZQ_ADDED': 'added'} and cmd['cmd'] == 'echo zq'
    assert kept['origin']['params'] == {'env': {'ZQ_PLAIN': 'plain'}, 'arg1': 'x'}

    # what was handed over as secrets keeps no value - a list under a name is one too; a switch and an empty text are none
    assert kept['tasks']['params']['secrets'] == {'on': True, 'none': ''}
    assert set(left['tasks/params/secrets']) == {'ZQ_BUILD', 'names'}
    assert kept['tasks']['params']['env_secrets'] == {} and left['tasks/params/env_secrets'] == {'ZQ_RUN': len(VALUE)}
    assert kept['tasks']['params']['headers'] == {'Accept': 'text/plain'}

    # variables in groups (per system) are variables; a list under such a key is looked into as any other structure
    assert kept['tasks']['params']['per_system'] == {'env': {'linux': {'ZQ_DEEP': 'deep'}, 'steps': [{'env': {}}]}}
    assert left['tasks/params/per_system/env/linux'] == {'ZQ_DEEP_TOKEN': len(VALUE)}
    assert left['tasks/params/per_system/env/steps/0/env'] == {'ZQ_STEP_KEY': len(VALUE)}

    # the record a result brought from its file stays as it is
    assert kept['tasks']['global']['tool']['_env_left_out'] == {'_aggregate/env': {'ZQ_EARLIER_KEY': 9}}

    # the words of the command line: the name stays, a text says that the value was left out; after "--" nothing is read
    assert kept['origin']['cli']['cmd'] == ['task', 'run', 'x', '--env.ZQ_WORD_TOKEN=<left out: 20 characters>', '--env.ZQ_PLAIN=plain',
                                             '--use.tool.env.+ZQ_KEYS=<left out: 20 characters>', '--', '--env.AFTER_TOKEN=another-programs-word']
    assert left['origin/cli/cmd'] == {'ZQ_WORD_TOKEN': 20, 'ZQ_KEYS': 20}

    assert why['ZQ_CANARY_TOKEN'] == 'name' and why['ZQ_INNOCENT'] == 'marked' and why['PATH'] == 'whole' and why['ZQ_RUN'] == 'secrets'


def test_a_result_as_a_file_keeps_it_and_its_record(rule):
    process = {'PATH': 'zq-path', 'ZQ_CANARY_TOKEN': VALUE, 'ZQ_GATEWAY_URL': 'zq-url', 'CMETA_AI_GATEWAY_VARS': 'ZQ_GATEWAY_URL'}
    result = {'return': 0, 'path': 'zq-tool', 'os_env': dict(process), 'cur_env': dict(process),
              '_aggregate': {'env': {'ZQ_TOOL_HOME': 'zq-home', 'ZQ_TOOL_TOKEN': VALUE}},
              'features': {'venv_extra_env': {'VIRTUAL_ENV': 'zq-venv', '_OLD_VIRTUAL_PATH': 'zq-old'}},
              'uname': ('zq', 1)}

    # a file that is used again: its os_env keeps the values that carry no secret (a command gets them at reuse),
    # the copy of a command's environment, which nothing reads, keeps none
    kept, left = rule.for_file(result, {}, keep_os_env = True)
    assert kept['os_env'] == {'PATH': 'zq-path', 'CMETA_AI_GATEWAY_VARS': 'ZQ_GATEWAY_URL'} and kept['cur_env'] == {}
    assert kept['_aggregate']['env'] == {'ZQ_TOOL_HOME': 'zq-home'}
    assert kept['features'] == result['features'] and kept['uname'] == ['zq', 1] and kept['path'] == 'zq-tool'
    assert kept['_env_left_out'] == left == {'os_env': {'ZQ_CANARY_TOKEN': 20, 'ZQ_GATEWAY_URL': 6},
                                              'cur_env': {'PATH': 7, 'ZQ_CANARY_TOKEN': 20, 'ZQ_GATEWAY_URL': 6, 'CMETA_AI_GATEWAY_VARS': 14},
                                              '_aggregate/env': {'ZQ_TOOL_TOKEN': 20}}
    assert '_env_left_out' not in result and result['os_env'] == process, 'the result of the run is not touched'

    # ... and a file that is never read back keeps no value of a whole environment
    kept_ctx, _ = rule.for_file(result, {})
    assert kept_ctx['os_env'] == {} and len(kept_ctx['_env_left_out']['os_env']) == 4

    # written again (a result that was read from its file, then saved): nothing more to leave out, the record stays
    again, left_again = rule.for_file(json.loads(json.dumps(kept)), {}, keep_os_env = True)
    assert left_again == {} and again == json.loads(json.dumps(kept))

    # a later save that leaves out more adds to the record
    more = json.loads(json.dumps(kept))
    more['_aggregate']['env']['ZQ_NEW_KEY'] = VALUE
    again, left_again = rule.for_file(more, {}, keep_os_env = True)
    assert left_again == {'_aggregate/env': {'ZQ_NEW_KEY': 20}}
    assert again['_env_left_out']['_aggregate/env'] == {'ZQ_TOOL_TOKEN': 20, 'ZQ_NEW_KEY': 20} and 'os_env' in again['_env_left_out']

    # nothing left out: no record
    kept, left = rule.for_file({'return': 0, 'env': {'ZQ_PLAIN': '1'}}, {})
    assert kept == {'return': 0, 'env': {'ZQ_PLAIN': '1'}} and left == {}


def test_a_request_gets_no_record(rule):
    request = {'category': 'task', 'command': 'run', 'arg1': 'x', 'env': {'ZQ_CANARY_TOKEN': VALUE, 'ZQ_PLAIN': '1'},
               'use': {'tool': {'env': {'ZQ_TOOL_KEY': VALUE}}}}
    kept, left = rule.for_file(request, {}, record = False)
    assert kept == {'category': 'task', 'command': 'run', 'arg1': 'x', 'env': {'ZQ_PLAIN': '1'}, 'use': {'tool': {'env': {}}}}
    assert left == {'env': {'ZQ_CANARY_TOKEN': 20}, 'use/tool/env': {'ZQ_TOOL_KEY': 20}}


def test_the_words_of_a_command_line(rule):
    words = ['tool', 'run', 'x', '--env.HF_TOKEN=' + VALUE, '-env.GH_TOKEN=' + VALUE, 'env.DB_PASS=' + VALUE, '--env.+PATH=zq-dir',
             '--secrets.ZQ_ANY=' + VALUE, '--env_secrets.ZQ_OTHER=' + VALUE, '--env.ZQ_URL=https://a:b@example.org/x',
             '--env.HF_TOKEN', '--token=not-a-variable', 7, '--', 'echo', '--env.API_KEY=the-programs-own-word']
    kept, left = rule.kept_words(words, {})
    n = '<left out: 20 characters>'
    assert kept == ['tool', 'run', 'x', '--env.HF_TOKEN=' + n, '-env.GH_TOKEN=' + n, 'env.DB_PASS=' + n, '--env.+PATH=zq-dir',
                    '--secrets.ZQ_ANY=' + n, '--env_secrets.ZQ_OTHER=' + n, '--env.ZQ_URL=<left out: 25 characters>',
                    '--env.HF_TOKEN', '--token=not-a-variable', 7, '--', 'echo', '--env.API_KEY=the-programs-own-word']
    assert left == {'HF_TOKEN': 20, 'GH_TOKEN': 20, 'DB_PASS': 20, 'ZQ_ANY': 20, 'ZQ_OTHER': 20, 'ZQ_URL': 25}
    assert words[3] == '--env.HF_TOKEN=' + VALUE, 'the words of the run are not touched'

    # once: a word that says "left out" already is not left out again
    assert rule.kept_words(kept, {}) == (kept, {})
    assert rule.left_out('x') == '<left out: 1 character>' and rule.left_out('') == '<left out: 0 characters>'
    assert rule.LEFT_OUT_RE.fullmatch(rule.left_out('x' * 300))


def variables_the_artifacts_set(rule):
    """{name: the files that set it} for every variable under a key that holds variables, in the descriptions and metas
    of this repository's artifacts."""
    found = {}

    def walk(x, file):
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, dict) and rule.env_block(k):
                    for name, value in v.items():
                        if isinstance(name, str) and not isinstance(value, dict):
                            found.setdefault(name, set()).add(file)
                walk(v, file)
        elif isinstance(x, list):
            for v in x:
                walk(v, file)

    for file in list(REPO_ROOT.glob('*/*/_desc.yaml')) + list(REPO_ROOT.glob('*/*/_cmeta.yaml')) + list(REPO_ROOT.glob('category/*/_desc.yaml')):
        try:
            walk(yaml.safe_load(file.read_text(encoding = 'utf-8')), file.parent.name)
        except yaml.YAMLError:
            continue
    return found


def test_the_variables_this_repository_sets_are_no_secrets_but_the_two_that_are(rule):
    """The words of the rule against the names the artifacts of this repository really set: a new artifact whose
    variable the rule would take for a secret (and leave out of a reused result) is seen here, and either renamed, or
    named in NOT_SECRET, or - when it does carry a secret - added below."""
    found = variables_the_artifacts_set(rule)
    assert len(found) > 50, 'the artifacts were read'

    taken = {name: sorted(files) for name, files in found.items() if rule.carries_secret(name, 'x')}
    assert taken == {'HF_TOKEN': ['upload-to-hf'], 'TWINE_PASSWORD': ['upload-to-pypi']}

    # what the tools put into the environment of the commands that follow them (their finish_dynamic_result): paths and switches
    for name in ('JAVA_HOME', 'JAVA_PATH', 'ANDROID_HOME', 'ANDROID_SDK_ROOT', 'HF_HOME', 'SDKROOT', 'MOJO_PYTHON', 'CUDA_HOME', 'CUDA_PATH',
                 'CARGO_HOME', 'RUSTUP_HOME', 'VULKAN_SDK', 'OCL_ICD_VENDORS', 'HSA_OVERRIDE_GFX_VERSION', '+PATH', '+LD_LIBRARY_PATH',
                 '+DYLD_LIBRARY_PATH', '+OCL_ICD_FILENAMES', '+CPATH', '+LIBRARY_PATH', '+PYTHONPATH', '+_OLD_VIRTUAL_PATH', 'VIRTUAL_ENV',
                 'INCLUDE', 'LIB', 'LIBPATH', 'DOCKER_BUILDKIT', 'CMETA_TARGETS', 'PYTHONPATH'):
        assert rule.carries_secret(name, 'x') == '', name


def test_the_secret_category_names_the_variables_it_fills(rule):
    spec = importlib.util.spec_from_file_location('secret_api_env_kept_under_test', str(REPO_ROOT / 'category' / 'secret' / 'api' / 'v1.py'))
    try:
        secret = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(secret)
    except ImportError:
        pytest.skip('the secret category needs cMeta to load')

    assert secret.SECRET_VARS == rule.SECRET_VARS == 'CMETA_SECRET_VARS', 'one name on both sides'
    assert rule.SECRET_VARS in rule.ENV_MARKS and rule.GATEWAY_VARS in rule.ENV_MARKS

    assert secret.secret_vars({}, ['TWINE_PASSWORD']) == 'TWINE_PASSWORD'
    assert secret.secret_vars({'CMETA_SECRET_VARS': 'GH_TOKEN, ZQ_B'}, ['ZQ_A', '', 'GH_TOKEN']) == 'GH_TOKEN,ZQ_A,ZQ_B'
    assert secret.secret_vars(None, []) == ''

    # ... and the rule reads the list back as names
    assert rule.env_marked({'CMETA_SECRET_VARS': secret.secret_vars({}, ['zq_innocent', 'TWINE_PASSWORD'])}) == {'ZQ_INNOCENT', 'TWINE_PASSWORD'}


def test_a_url_with_a_credential_among_its_parameters_says_it_and_a_long_value_is_read_once(rule):
    assert rule.carries_secret('MODEL_URL', 'https://example.org/model.bin?sv=1&sig=' + VALUE) == 'value'
    assert rule.carries_secret('MODEL_URL', 'https://example.org/model.bin?Token=' + VALUE) == 'value'
    assert rule.carries_secret('MODEL_URL', 'https://example.org/model.bin?page=2&key=map&tokens=5') == ''
    assert rule.carries_secret('MODEL_URL', 'https://example.org/model.bin?sig=') == ''

    # the time to read a value grows with its length and no faster: a megabyte of the texts that make a careless
    # pattern start again at every character
    import time
    n = 1000000
    started = time.monotonic()
    for value in ('a' * n, '://a' + ':b' * (n // 2), '-----BEGIN ' + 'A' * n, '&x=1' * (n // 4), 'a://' * (n // 4), '?sig' * (n // 4)):
        assert rule.carries_secret('ZQ_PLAIN', value) == ''
    assert time.monotonic() - started < 20


def test_a_copy_of_a_whole_environment_is_left_out_without_a_look_at_its_values(rule, monkeypatch):
    # the task engine writes a context after every cached task: a copy of a whole environment that keeps no value
    # costs no check per variable - unless the caller asks why (the clean-up's plan)
    asked = []
    real = rule.carries_secret
    monkeypatch.setattr(rule, 'carries_secret', lambda name, *a, **k: asked.append(name) or real(name, *a, **k))
    data = {'os_env': {'PATH': 'zq-path', 'ZQ_CANARY_TOKEN': VALUE}, 'cur_env': {'PATH': 'zq-path'}, 'env': {'ZQ_SET': 'x'}}

    kept, left = rule.kept(data)
    assert asked == ['ZQ_SET'] and kept == {'os_env': {}, 'cur_env': {}, 'env': {'ZQ_SET': 'x'}}

    del asked[:]
    why = {}
    assert rule.kept(data, why = why)[0] == kept and sorted(asked) == ['PATH', 'PATH', 'ZQ_CANARY_TOKEN', 'ZQ_SET']
    assert why == {'PATH': 'whole', 'ZQ_CANARY_TOKEN': 'name'}

    # a file that is read back: its os_env is looked at, variable by variable
    del asked[:]
    kept, left = rule.kept(data, keep_os_env = True)
    assert kept['os_env'] == {'PATH': 'zq-path'} and left['os_env'] == {'ZQ_CANARY_TOKEN': len(VALUE)} and 'ZQ_CANARY_TOKEN' in asked


def test_the_result_of_the_host_task_from_a_file_takes_what_was_left_out_from_this_process(task_namespace, monkeypatch):
    # task/host: a result that comes from a file (the task run with a cache) has an os_env without the variables
    # that carry a secret; the commands of the run get them from the environment of this process, where it has them
    CTask = task_namespace('host')['CTask']
    task = CTask.__new__(CTask)
    monkeypatch.setenv('ZQ_CANARY_TOKEN', 'zq-of-today')
    monkeypatch.delenv('ZQ_GONE_TOKEN', raising = False)

    result = {'return': 0, 'os_env': {'PATH': 'zq-path'}, '_env_left_out': {'os_env': {'ZQ_CANARY_TOKEN': 20, 'ZQ_GONE_TOKEN': 5}}}
    r = task.finish_dynamic_result({}, result, {})
    assert r['return'] == 0 and r['result']['os_env'] == {'PATH': 'zq-path', 'ZQ_CANARY_TOKEN': 'zq-of-today'}

    # a result made in this run has no such record and stays as it is; a variable the file kept is not replaced
    made = {'return': 0, 'os_env': {'PATH': 'zq-path'}}
    assert task.finish_dynamic_result({}, made, {})['result'] == {'return': 0, 'os_env': {'PATH': 'zq-path'}}
    kept = {'return': 0, 'os_env': {'ZQ_CANARY_TOKEN': 'zq-kept'}, '_env_left_out': {'os_env': {'ZQ_CANARY_TOKEN': 7}}}
    assert task.finish_dynamic_result({}, kept, {})['result']['os_env'] == {'ZQ_CANARY_TOKEN': 'zq-kept'}


def test_what_a_gateway_gives_does_not_stay_in_the_context_of_its_caller(rule):
    # the task engine keeps the result of a task in the caller's context, which --save writes to a file: the result
    # of the gateway task (a key for the harness's environment, OpenCode's providers) is for the caller alone
    class CM:
        def access(self, request):
            if request['command'] == 'find':
                return {'return': 0, 'artifacts': [{}]}
            assert request['command'] == 'run' and request['arg1'] == rule.GATEWAY_TASK
            given = {'return': 0, 'gateway': 'made-up', 'env': {'ZQ_GATEWAY_KEY': VALUE}, 'opencode_config': {'provider': {'x': {'options': {'apiKey': VALUE}}}}}
            request['ctx']['tasks']['local']['set-ai-gateway'] = given
            return given

    ctx = {'control': {}, 'tasks': {'local': {'other': {'return': 0}}}}
    r = rule.choose_gateway(CM(), ctx, 'claude', gw = True)
    assert r['gateway'] == 'made-up' and r['env'] == {'ZQ_GATEWAY_KEY': VALUE}, 'the caller has everything'
    assert ctx['tasks']['local'] == {'other': {'return': 0}} and VALUE not in json.dumps(ctx)

    # a context without tasks (a caller outside the task engine) is no error
    assert rule.choose_gateway(CM(), {'control': {}, 'tasks': {'local': {}}}, 'claude')['gateway'] == 'made-up'


def test_the_task_init_takes_the_machines_words_for_one_run(rule, monkeypatch):
    # --use.init.secret_variables=<names>, --use.init.not_secret_variables=<names>: beside the keys of config::task
    import sys
    import types

    package, api = types.ModuleType('task_c36be4b9314a45e0'), types.ModuleType('task_c36be4b9314a45e0.api')
    package.api, api.ctask = api, rule
    for name, module in (('task_c36be4b9314a45e0', package), ('task_c36be4b9314a45e0.api', api), ('task_c36be4b9314a45e0.api.ctask', rule)):
        monkeypatch.setitem(sys.modules, name, module)

    path = REPO_ROOT / 'task' / 'init' / 'api_v1.py'
    source = path.read_text(encoding = 'utf-8').replace('from task_c36be4b9314a45e0.api.ctask import InitCTask', 'class InitCTask:\n    pass')
    namespace = {'__name__': 'task_init_env_kept_under_test', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), namespace)

    class CM:
        def __init__(self, config):
            self.config = config

        def catch_error(self, r, fail16 = False):
            return r['return'] > 0

        def access(self, request):
            return {'return': 0, 'config_cmeta': dict(self.config)}

    def init(config, **params):
        task = namespace['CTask'].__new__(namespace['CTask'])
        task.cm = CM(config)
        return task.run({}, **params)

    r = init({'secret_variables': 'corp_*'}, secret_variables = 'zq_one, CORP_*;zq_two', not_secret_variables = 'key_of_the_map')
    assert r['secret_variables'] == ['CORP_*', 'ZQ_ONE', 'ZQ_TWO'] and r['not_secret_variables'] == ['KEY_OF_THE_MAP']

    # nothing said for the run: the config's own keys as they are, and none where it has none
    assert init({'secret_variables': 'corp_*'})['secret_variables'] == 'corp_*' and 'secret_variables' not in init({})
    assert rule.env_rule({'tasks': {'global': {'init': init({'secret_variables': 'corp_*'})}}}, None, environ = {})['secret'] == ['CORP_*']


def test_data_that_holds_itself_is_refused_and_data_held_twice_is_kept_twice(rule):
    # a context that holds itself cannot be written as JSON at all: the same error as the writer's, never an endless walk
    ctx = {'tasks': {'local': {'cmd': {'cur_env': {'PATH': 'zq-path'}}}}}
    ctx['tasks']['local']['again'] = ctx
    with pytest.raises(ValueError, match = 'Circular reference'):
        rule.kept(ctx)
    items = [1]
    items.append(items)
    with pytest.raises(ValueError, match = 'Circular reference'):
        rule.kept({'list': items})

    # the same dict in two places is no circle: both places are kept, each with what was left out of it
    env = {'ZQ_CANARY_TOKEN': VALUE, 'ZQ_PLAIN': 'x'}
    kept, left = rule.kept({'a': {'env': env}, 'b': {'env': env}, 'twice': [env, env]})
    assert kept == {'a': {'env': {'ZQ_PLAIN': 'x'}}, 'b': {'env': {'ZQ_PLAIN': 'x'}}, 'twice': [env, env]}
    assert left == {'a/env': {'ZQ_CANARY_TOKEN': len(VALUE)}, 'b/env': {'ZQ_CANARY_TOKEN': len(VALUE)}}


def test_the_words_as_the_command_line_of_the_engine_reads_them(rule):
    # the engine reads a "-" in the first part of a key as "_", a "+" or a "," at the end of a key as "one more item"
    # and "a list", and a variable may stand in a group (--env.linux.<NAME>=...)
    n = '<left out: 20 characters>'
    words = ['--env-secrets.DB=' + VALUE, '--run-time-env.API_TOKEN=' + VALUE, '--env.linux.API_TOKEN=' + VALUE,
             '--env.GH_TOKEN+=' + VALUE, '--env.ZQ_MARKED,=' + VALUE, '--use.tool.env.HF_TOKEN=' + VALUE,
             '--env.ZQ_PLAIN,=a,b', '--run-time-env.ZQ_PLAIN=1', '--venv.API_TOKEN=not-a-block']
    kept, left = rule.kept_words(words, {'marked': {'ZQ_MARKED'}})
    assert kept == ['--env-secrets.DB=' + n, '--run-time-env.API_TOKEN=' + n, '--env.linux.API_TOKEN=' + n,
                    '--env.GH_TOKEN+=' + n, '--env.ZQ_MARKED,=' + n, '--use.tool.env.HF_TOKEN=' + n,
                    '--env.ZQ_PLAIN,=a,b', '--run-time-env.ZQ_PLAIN=1', '--venv.API_TOKEN=not-a-block']
    assert left == {'DB': 20, 'API_TOKEN': 20, 'GH_TOKEN': 20, 'ZQ_MARKED': 20, 'HF_TOKEN': 20}


def test_a_text_that_holds_the_words_of_a_command_line(rule):
    # the line of a run delegated to another machine, the README of a reproduction folder: one text, not a list
    n = '<left out: 20 characters>'
    text = 'CMETA_ON=1 cx task run x --env.HF_TOKEN=%s --env.ZQ_NOTE=\'a b\' --secrets.ZQ_ANY="%s" --env.ZQ_PLAIN=1 -q' % (VALUE, VALUE)
    kept, left = rule.kept_text(text, {})
    assert kept == 'CMETA_ON=1 cx task run x --env.HF_TOKEN=' + n + ' --env.ZQ_NOTE=\'a b\' --secrets.ZQ_ANY=' + n + ' --env.ZQ_PLAIN=1 -q'
    assert left == {'HF_TOKEN': 20, 'ZQ_ANY': 20}

    # a whole word in quotes (a value with a space, as a shell is given it; a quote inside it, as a shell escapes one)
    # loses its whole value
    for word, length in (("'--env.DB_PASS=zq a b'", 6), ("'--env.DB_PASS=zq'\"'\"'s a'", 10), ('"--env.DB_PASS=zq a b"', 6)):
        kept, left = rule.kept_text('cx task run x ' + word + ' -q\nnext line', {})
        assert kept == 'cx task run x %s--env.DB_PASS=<left out: %d characters>%s -q\nnext line' % (word[0], length, word[0]), word
        assert left == {'DB_PASS': length} and rule.kept_text(kept, {}) == (kept, {}), 'once'

    # once: a text that says "left out" already is not cleaned again; a text without such words, and what is no text
    kept, _ = rule.kept_text(text, {})
    assert rule.kept_text(kept, {}) == (kept, {})
    assert rule.kept_text('no words here', {}) == ('no words here', {}) and rule.kept_text(None, {}) == (None, {})


def test_the_shapes_a_variable_may_take(rule):
    # a variable blanked on purpose stays blank (a reuse must not let the command inherit the real one)
    data = {'env': {'GH_TOKEN': '', 'ZQ_PLAIN': '1'}, 'secrets': {'ZQ_ANY': ''}}
    assert rule.for_file(data, {}) == (data, {})

    # a variable given as a structure, a list handed over as a secret, bytes: what a secret would stand under goes whole
    data = {'env': {'API_TOKEN': {'value': VALUE}, 'ZQ_GROUP': {'ZQ_PLAIN': '1', 'HF_TOKEN': VALUE}, 'GH_TOKEN': VALUE.encode(),
                    'ZQ_BYTES': b'zq-plain'},
            'secrets': {'ZQ_LIST': [VALUE, 'zq-b'], 'ZQ_DICT': {'a': VALUE}}}
    kept, left = rule.for_file(data, {}, record = False)
    assert kept == {'env': {'ZQ_GROUP': {'ZQ_PLAIN': '1'}, 'ZQ_BYTES': b'zq-plain'}, 'secrets': {}}
    assert set(left) == {'env', 'env/ZQ_GROUP', 'secrets'} and set(left['env']) == {'API_TOKEN', 'GH_TOKEN'}
    assert left['env/ZQ_GROUP'] == {'HF_TOKEN': 20} and set(left['secrets']) == {'ZQ_LIST', 'ZQ_DICT'}

    # variables as a list of NAME=value (the way the file of a container names them), keys in other cases and names
    data = {'ENV': {'HF_TOKEN': VALUE, 'ZQ_PLAIN': '1'}, 'Environ': {'API_KEY': VALUE},
            'environment': ['HF_TOKEN=' + VALUE, 'ZQ_PLAIN=1', 'ZQ_NAME_ALONE', 'ZQ_URL=https://a:b@example.org', 'GH_TOKEN=', 7],
            'extra_envs': {'DB_PASS': VALUE}, 'os_environ': {'PATH': 'zq-path'}, 'hide_in_env': ['HF_TOKEN', 'ZQ_PLAIN']}
    kept, left = rule.for_file(data, {}, record = False)
    assert kept == {'ENV': {'ZQ_PLAIN': '1'}, 'Environ': {}, 'environment': ['ZQ_PLAIN=1', 'ZQ_NAME_ALONE', 'GH_TOKEN=', 7],
                    'extra_envs': {}, 'os_environ': {}, 'hide_in_env': ['HF_TOKEN', 'ZQ_PLAIN']}
    assert left == {'ENV': {'HF_TOKEN': 20}, 'Environ': {'API_KEY': 20}, 'environment': {'HF_TOKEN': 20, 'ZQ_URL': 23},
                    'extra_envs': {'DB_PASS': 20}, 'os_environ': {'PATH': 7}}
    assert VALUE not in repr(kept)


def test_a_key_that_holds_a_credential_the_line_of_a_delegated_run_and_a_record_of_before(rule):
    # the key of a gateway among the providers of a harness: in the result of the task that chose the gateway (--save_here)
    # and, in a debug run, in the calls a context keeps
    gateway = {'return': 0, 'opencode_config': {'provider': {'zq': {'options': {'apiKey': VALUE, 'baseURL': 'https://example.org/v1'}}}}}
    kept, left = rule.for_file({'tasks': {'calls': [{'task': 'zq', 'result': gateway}]}, 'result': gateway}, {})
    assert VALUE not in json.dumps(kept) and kept['result']['opencode_config']['provider']['zq']['options'] == {'baseURL': 'https://example.org/v1'}
    assert left == {'result/opencode_config/provider/zq/options': {'apiKey': 20},
                    'tasks/calls/0/result/opencode_config/provider/zq/options': {'apiKey': 20}}
    why = {}
    rule.kept(gateway, {}, why = why)
    assert why == {'apiKey': 'key'}

    # the line of a run delegated with --on, kept in the context (on) and in the result (run_on) as one text
    line = "CMETA_ON=1 cx task run x --env.HF_TOKEN=%s '--env.DB_PASS=zq a b' -q" % VALUE
    data = {'on': {'host': 'zq-host', 'words': line}, 'result': {'run_on': {'host': 'zq-host', 'words': line, 'returncode': 0}}}
    kept, left = rule.for_file(data, {}, record = False)
    said = "CMETA_ON=1 cx task run x --env.HF_TOKEN=<left out: 20 characters> '--env.DB_PASS=<left out: 6 characters>' -q"
    assert kept == {'on': {'host': 'zq-host', 'words': said}, 'result': {'run_on': {'host': 'zq-host', 'words': said, 'returncode': 0}}}
    assert left == {'on/words': {'HF_TOKEN': 20, 'DB_PASS': 6}, 'result/run_on/words': {'HF_TOKEN': 20, 'DB_PASS': 6}}
    assert data['on']['words'] == line, 'the run goes on with its own line'

    # a record that came with the data (a result read from a file) is names and lengths, at any depth - nothing else
    # passes under its key
    data = {'_env_left_out': {'os_env': {'ZQ_A': 3, 'ZQ_B': VALUE, 'ZQ_C': True}, 'zq': VALUE, 'env': [VALUE]},
            'deep': {'_env_left_out': VALUE}}
    kept, left = rule.for_file(data, {})
    assert kept == {'_env_left_out': {'os_env': {'ZQ_A': 3, 'ZQ_B': 0, 'ZQ_C': 0}}, 'deep': {'_env_left_out': {}}} and left == {}


def test_a_command_gets_the_left_out_variables_of_a_host_result_and_hidden_ones_are_shown_as_stars(monkeypatch, capsys):
    """task/cmd: every command builds its environment from the host task's os_env. A host result that came from a
    file has an os_env without the variables that carry a secret (the file names them): the command gets them from
    this process - also under the task engine v1, whose reuse of an entry does not ask the host task (v2 does, and
    the host task gives them back itself). And a variable a caller hides (hide_in_env) is shown under -v as its name
    and three stars, as before, never with its value."""
    import types

    source = (REPO_ROOT / 'task' / 'cmd' / 'api_v1.py').read_text(encoding = 'utf-8')
    spec = importlib.util.spec_from_file_location('deadlines_under_test', str(REPO_ROOT / 'category' / 'task' / 'api' / 'deadlines.py'))
    deadlines = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(deadlines)
    for line, stand_in in (('from task_c36be4b9314a45e0.api.ctask import InitCTask', 'InitCTask = object'),
                           ('from task_c36be4b9314a45e0.api import deadlines', 'deadlines = _deadlines')):
        assert source.count(line) == 1
        source = source.replace(line, stand_in)
    namespace = {'__file__': str(REPO_ROOT / 'task' / 'cmd' / 'api_v1.py'), '__name__': 'task_cmd_under_test', '_deadlines': deadlines}
    exec(compile(source, namespace['__file__'], 'exec'), namespace)

    calls = []

    def run(cmd, **params):
        calls.append(params)
        return {'return': 0, 'returncode': 0}

    task = namespace['CTask'].__new__(namespace['CTask'])
    task.logger = types.SimpleNamespace(debug = lambda *a, **k: None)
    task.cm = types.SimpleNamespace(utils = types.SimpleNamespace(sys = types.SimpleNamespace(run = run)),
                                    catch_error = lambda result, **k: result['return'] > 0)
    task.secret_variables = lambda ctx, envs, hide_in_env = None: sorted(hide_in_env or [])

    monkeypatch.setenv('ZQ_CANARY_TOKEN', 'zq-of-today')
    monkeypatch.setenv('ZQ_KEPT_TOKEN', 'zq-of-today')
    monkeypatch.delenv('ZQ_GONE_TOKEN', raising = False)
    host = {'os_env': {'PATH': 'zq-path', 'ZQ_KEPT_TOKEN': 'zq-kept'},
            '_env_left_out': {'os_env': {'ZQ_CANARY_TOKEN': 20, 'ZQ_GONE_TOKEN': 5, 'ZQ_KEPT_TOKEN': 7}}}
    ctx = {'control': {'con': True, 'verbose': True}, 'tasks': {'nested_call': 0, 'global': {'host': host}, 'aggregated': {}}}

    r = task.run(ctx, cmd = 'zq-command', env = {'ZQ_HIDDEN': VALUE, 'ZQ_SHOWN': 'zq-shown'}, hide_in_env = ['ZQ_HIDDEN'],
                 skip_print_env = False)
    assert r['return'] == 0 and len(calls) == 1
    assert calls[0]['os_env'] == {'PATH': 'zq-path', 'ZQ_KEPT_TOKEN': 'zq-kept', 'ZQ_CANARY_TOKEN': 'zq-of-today'}
    assert host['os_env'] == {'PATH': 'zq-path', 'ZQ_KEPT_TOKEN': 'zq-kept'}, 'the result of the host task is not changed'
    assert calls[0]['print_env_keys'] == ['ZQ_SHOWN'] and calls[0]['env']['ZQ_HIDDEN'] == VALUE, 'the command itself gets every variable'
    out = capsys.readouterr().out
    assert 'ENV ZQ_HIDDEN=***' in out and VALUE not in out

    # a host result made in this run (no record), and a record that is no dict: the os_env as it is
    for odd in ({'os_env': {'PATH': 'zq-path'}}, {'os_env': {'PATH': 'zq-path'}, '_env_left_out': 'zq'},
                {'os_env': {'PATH': 'zq-path'}, '_env_left_out': {'os_env': ['ZQ_CANARY_TOKEN']}}):
        ctx['tasks']['global']['host'] = odd
        task.run(ctx, cmd = 'zq-command')
        assert calls[-1]['os_env'] is odd['os_env']
    assert 'ENV ZQ_HIDDEN' not in capsys.readouterr().out
