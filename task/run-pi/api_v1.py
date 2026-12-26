"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

run-pi - Pi (https://pi.dev, https://github.com/earendil-works/pi: a minimal terminal coding agent) as a sibling of the
tasks "run-claude", "run-codex", "run-opencode", "run-gemini", "run-hermes" and "run-vibe" of cmeta-aops, with the same
flags, and the harness "pi" of run-ai.

What is specific to pi (checked with 1.6.0: "pi --help", the documentation in its package, and runs of the real
program against a stand-in model on loopback - never a model that costs):
- headless mode is "pi -p": a prompt piped on stdin is read as the prompt, so this task sends it there and no command
  line carries it. "--mode json" (--stats) writes one JSON record per line: the session header ({"type": "session",
  "id": ...}), then agent / turn / message / tool events; an answer's final record ("message_end", role assistant)
  carries its text, the model, the provider, the tokens and the cost, and why it stopped;
- a JSON run that failed still exits with 0: its last answer says so (stopReason "error" or "aborted", errorMessage),
  and this task reads it. A text run ("-p") exits with 1 and says why on stderr;
- pi asks nothing before a tool call (no approval prompts): --yes changes nothing. A headless pi ignores the project's
  own .pi settings and .agents/skills unless they are trusted ("--approve" after "--");
- an interactive session takes its first prompt as an argument: one too long for a command line, or one that starts
  with "-" (an option) or "@" (a file to attach), is written to a file the session is asked to read first;
- "--session-id <id>" (0.76.0 and newer) opens the session of this folder with that id, or makes it; "--session <id>"
  resumes one. A session is <pi's folder>/sessions/--<the folder's path>--/<time>_<id>.jsonl (~/.pi/agent;
  PI_CODING_AGENT_DIR moves the folder, PI_CODING_AGENT_SESSION_DIR the sessions);
- the interactive screen is full-screen by default since 1.0.0: "--tui-mode regular" (0.84.0 and newer) keeps the
  terminal's own history, asked for by a terminal that wants it (CMETA_NO_ALT_SCREEN);
- a model is "--provider <name> --model <id>" (or "--model <provider>/<id>"), the reasoning effort "--thinking <level>".

Login or a gateway, as for the other harnesses:
- a login run is pi's own logins and stored keys (/login inside pi). The provider variables of the environment
  (ANTHROPIC_*, OPENAI_*, ...) are left out of it, as for OpenCode: pi takes every provider it finds a key for, and in
  cMeta a key is a gateway;
- a gateway run registers the gateway's providers for this run alone, through the extension files/cmeta-gateway.ts
  ("pi -e <file>", pi.registerProvider - 0.50.0 and newer): one provider per wire the gateway offers (<alias> for the
  Anthropic Messages wire, <alias>-openai for the OpenAI chat-completions wire when it offers both, as OpenCode's
  are named), its models from the gateway's catalog. Nothing is written into pi's own folder. What the gateway asks
  with each request (its key's header, a client key, the run's reference) is sent as headers whose values pi reads
  from variables of this run's environment - a key is never on a command line, in a file or in what is printed.
  How a value names its variable follows the version of pi: "$NAME" since 0.77.0, the bare name before.

Windows: pi runs its bash tool through Git Bash. The pi that cMeta installs has it on its PATH (tool/pi); for any
other pi this task puts the bin folder of cMeta's Git first on the PATH of the run.
"""

import json
import os
import re
import subprocess
import threading
import time

from task_c36be4b9314a45e0.api.ctask import InitCTask, MAX_PROMPT_ARG_CHARS, PROVIDERS, GATEWAY_TASK, NO_GATEWAYS, GENERATOR_VIA_KEY, prompt_via_file, prompt_via_file_done, drop_provider_variables, gateway_into_environment, gateways_here, gateway_asked, main_screen_asked, generator_via, ai_run_record, duration_text

OUTPUT_FILE_SUFFIX = '-output.txt'
DEFAULT_OUTPUT_FILE = 'run-pi-output.txt'

TASK_CATEGORY = 'task,c36be4b9314a45e0'
CONFIG_CATEGORY = 'config,cc6bfe174be847ed'
CONFIG = 'task-run-pi'              # this task's settings on a machine (the configs: block of _desc.yaml describes its keys)
GATEWAY_CATEGORY = 'ai.gateway,ae1ae632e0ec4f75'
HARNESS = 'pi'

# The flags of pi this task reads or adds (pi --help)
MODEL_FLAGS = ('--model',)
PROVIDER_FLAGS = ('--provider', '--api-key')
THINKING_FLAGS = ('--thinking',)
MODE_FLAGS = ('--mode',)
PRINT_FLAGS = ('--print', '-p')
SESSION_ID_FLAGS = ('--session-id',)
TUI_FLAGS = ('--tui-mode',)

STATS_FLAGS = ['--mode', 'json']
MAIN_SCREEN_FLAGS = ['--tui-mode', 'regular']

# --reproducible: nothing of this machine's own configuration is loaded (a flag the user passed, in either form, is
# not added again). The gateway's extension, named with -e, still loads. pi's output is never deterministic.
REPRODUCIBLE_FLAGS = (('--no-extensions', '-ne'), ('--no-skills', '-ns'), ('--no-prompt-templates', '-np'))

# What a version of pi can do (its CHANGELOG)
SESSION_ID_SINCE = (0, 76, 0)       # --session-id
TUI_MODE_SINCE = (0, 84, 0)         # --tui-mode
PROVIDERS_SINCE = (0, 50, 0)        # pi.registerProvider in an extension
DOLLAR_SINCE = (0, 77, 0)           # a key or a header's value names a variable as "$NAME"; before, by the bare name

# An interactive session takes its first prompt as a command line argument, which the OS caps (MAX_PROMPT_ARG_CHARS
# of the task category API): a longer prompt is written to a file the session is asked to read first. So is one that
# pi would read as something else (an option, a file to attach). A launcher script (a pi.cmd the user installed) runs
# through cmd.exe, where an argument with these, or longer than this, does not arrive as it was written
ARGUMENT_UNSAFE_STARTS = ('-', '@')
SCRIPT_UNSAFE = ('\n', '\r', '%', '"')
SCRIPT_MAX_ARG_CHARS = 7000

# What the pi tool of cMeta leaves beside its launcher: the Node.js, the script, what goes first on the PATH and the
# variables the launcher sets - so that the program is started without a shell in between (no cmd.exe: an argument
# arrives as written, Ctrl+C asks no "Terminate batch job")
LAUNCH_RECORD = 'pi-launch.json'

# A gateway's providers for one run (files/cmeta-gateway.ts reads the first; pi reads the others for the headers)
EXTENSION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'files', 'cmeta-gateway.ts')
PROVIDERS_VAR = 'CMETA_PI_PROVIDERS'
KEY_VAR = 'CMETA_AI_GATEWAY_KEY'                    # a bearer key by itself (the gateway category's KEY_VAR)
HEADER_VAR = 'CMETA_PI_GATEWAY_HEADER_%d'           # the value of one request header
PLACEHOLDER_KEY = 'local'                           # what pi is given as a key when the gateway's key is a header of its own, or it has none
WIRES = ('anthropic', 'openai')                     # the wires pi speaks, in the order a default model is looked for
WIRE_API = {'anthropic': 'anthropic-messages', 'openai': 'openai-completions'}

# What a gateway's catalog does not say about a model: pi wants both numbers (--context_window / --max_tokens)
DEFAULT_CONTEXT_WINDOW = 128000
DEFAULT_MAX_TOKENS = 16384

# What a failed run most likely needs, by the text pi printed (the first match wins)
FAILURE_HINTS = (
    (('No models available',),
     'pi has no model it can reach here: sign in once ("cxt run-ai --harness=pi --login", then /login inside pi), or '
     'run through a gateway (-gw=<alias>: cx ai.gateway ls)'),
    (('No API key found',),
     'pi has no login or key for the provider of this model: /login inside pi ("cxt run-ai --harness=pi --login"), '
     'or a gateway (-gw=<alias>)'),
    (('No project session found', 'No session found'),
     'the session to resume is not one of this folder'),
)


def _failure_hint(output):
    """The hint for a failed run, from what pi printed, or ''."""
    for needles, hint in FAILURE_HINTS:
        if any(n in output for n in needles):
            return hint
    return ''


def version_tuple(text):
    """"1.6.0" -> (1, 6, 0); None without three numbers."""
    m = re.search(r'(\d+)\.(\d+)\.(\d+)', str(text or ''))
    return tuple(int(x) for x in m.groups()) if m else None


def said_version(texts):
    """The version pi printed: the first line that is nothing but a version ("1.6.0"), in these texts in their order
    (its stdout, then its stderr: an older pi says it there). None when no line is one."""
    for text in texts:
        for line in str(text or '').splitlines():
            m = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', line.strip())
            if m:
                return tuple(int(x) for x in m.groups())
    return None


def _flag_value(flags, names):
    """The value of "<name> value" or "<name>=value" in a command line, or ''."""
    for index, flag in enumerate(flags):
        if flag.split('=')[0] in names:
            if '=' in flag:
                return flag.split('=', 1)[1]
            if index + 1 < len(flags):
                return flags[index + 1]
    return ''


def _without_flag(flags, names):
    """A command line without "<name> value" / "<name>=value" -> (what stays, what left)."""
    kept, left, skip = [], [], False
    for flag in flags:
        if skip:
            left.append(flag)
            skip = False
        elif flag.split('=')[0] in names:
            left.append(flag)
            skip = '=' not in flag
        else:
            kept.append(flag)
    return kept, left


# Windows: the shell pi gives the model (--windows_shell, else the key windows_shell of config::task-run-pi) and what pi
# takes for it - its own --tools: bash is Git Bash, pi's default; powershell replaces bash; both adds PowerShell beside
# it. pi has its powershell tool only as a native Windows process; its "!" commands use bash in every case.
WINDOWS_SHELLS = {'bash': '', 'powershell': '-bash,+powershell', 'both': '+powershell'}
TOOLS_FLAGS = ('--tools', '-t', '--no-tools', '-nt', '--no-builtin-tools', '-nbt')


def on_windows():
    return os.name == 'nt'


def windows_shell_flags(shell, windows, extra_keys, help_text):
    """
    The flags a choice of the model's shell on Windows adds to pi's command line.

    shell: bash | powershell | both (empty: bash); windows: this system is Windows; extra_keys: the names of the flags
    the run brings itself (after "--", or run-ai's read-only tools); help_text: this pi's own --help (asked only when
    PowerShell is wanted on Windows).

    -> {'flags': [...], 'note': what was decided, in words} or {'error': ...}. Nothing is added: for bash; outside
    Windows; when the run names its tools itself (they are its own choice - a read-only run stays read-only). A pi
    whose help names no powershell tool, or no "+name" form of --tools, is an error: never a silent bash.
    """
    word = str(shell or 'bash').strip().lower()
    if word not in WINDOWS_SHELLS:
        return {'error': f'windows_shell: bash, powershell or both (got "{shell}")'}
    if word == 'bash':
        return {'flags': [], 'note': ''}
    if not windows:
        return {'flags': [], 'note': f'windows_shell={word} is for Windows (pi has its powershell tool only there): nothing is added here'}
    own = [x for x in extra_keys if x in TOOLS_FLAGS]
    if own:
        return {'flags': [], 'note': f'windows_shell={word} adds nothing: the tools of this run are its own ({own[0]})'}
    lines = str(help_text or '').splitlines()
    if not lines:
        return {'error': f'windows_shell={word}: the help of this pi could not be read, so whether it has a powershell tool is not known - '
                         f'set windows_shell back to bash, or pass the tools yourself after "--" (--tools ...)'}
    has_tool = any(line.split()[:2] == ['powershell', '-'] for line in lines)
    has_form = any('--tools +' in line for line in lines)
    if not has_tool or not has_form:
        missing = 'no powershell tool' if not has_tool else 'no "+name" form of --tools'
        return {'error': f'windows_shell={word}: this pi has {missing} (its --help names none) - a newer pi has both '
                         f'(cx tool setup pi --update), or set windows_shell back to bash'}
    return {'flags': ['--tools', WINDOWS_SHELLS[word]],
            'note': 'the model\'s shell: PowerShell ' + ('instead of' if word == 'powershell' else 'beside') +
                    f' Git Bash (windows_shell={word}: --tools {WINDOWS_SHELLS[word]}); pi\'s "!" commands use bash'}


def launch_of(pi_path):
    """How a pi is started -> (the first words of its command, the folders to put first on the PATH, the variables to
    set unless they are): from the record the pi tool of cMeta leaves beside its launcher, when its Node.js and its
    script are there; any other pi is started as it is."""
    try:
        with open(os.path.join(os.path.dirname(pi_path), LAUNCH_RECORD), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = None
    if isinstance(d, dict) and os.path.isfile(str(d.get('node') or '')) and os.path.isfile(str(d.get('script') or '')):
        defaults = d.get('env_defaults') if isinstance(d.get('env_defaults'), dict) else {}
        first = d.get('path_first') if isinstance(d.get('path_first'), list) else []
        return [str(d['node']), str(d['script'])], [str(x) for x in first], {str(k): str(v) for k, v in defaults.items()}
    return [pi_path], [], {}


def git_bash_dir(git, run=subprocess.run):
    """The bin folder of the Git for Windows a git.exe belongs to - <root>\\bin, which holds bash.exe - asked of git
    itself ("git --exec-path": <root>/<mingw64 | clangarm64 | mingw32>/libexec/git-core). '' when that git has no
    bash.exe there. (The same as in tool/pi/api_v1.py: a task cannot load a tool's code.)"""
    try:
        p = run([git, '--exec-path'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        exec_path = p.stdout.decode('utf-8', 'replace').strip()
    except OSError:
        return ''
    if not exec_path:
        return ''
    bin_dir = os.path.join(os.path.normpath(os.path.join(exec_path, '..', '..', '..')), 'bin')
    return bin_dir if os.path.isfile(os.path.join(bin_dir, 'bash.exe')) else ''


def run_environment(path_first, env_defaults, env=None):
    """The environment of a run of pi: the caller's, with these folders first on the PATH (one that is there already is
    not added again) and these variables where the caller set none."""
    out = dict(os.environ if env is None else env)
    key = next((k for k in out if k.upper() == 'PATH'), 'PATH')
    have = [p for p in str(out.get(key) or '').split(os.pathsep) if p]
    seen = {os.path.normcase(os.path.normpath(p)) for p in have}
    first = []
    for p in path_first:
        n = os.path.normcase(os.path.normpath(p))
        if p and n not in seen:
            first.append(p)
            seen.add(n)
    out[key] = os.pathsep.join(first + have)
    for name, value in env_defaults.items():
        out.setdefault(name, value)
    return out


def gateway_url(base_url, path):
    """The address of a wire: the gateway's base and the wire's path (as the gateway category joins them)."""
    base = str(base_url or '').rstrip('/')
    path = str(path or '')
    return base + (path if (not path or path.startswith('/')) else '/' + path)


def gateway_providers(alias, base_url, wires, headers, catalogs, model='', default='', reasoning=False,
                      context_window=DEFAULT_CONTEXT_WINDOW, max_tokens=DEFAULT_MAX_TOKENS, bare_names=False):
    """
    What pi is given to run through a gateway -> {'providers': the list for files/cmeta-gateway.ts ([{id, config}]),
    'env': the variables that hold the values ({name: value}), 'provider', 'model': the model of the run, 'wire'}, or
    {'error': ...}.

    "wires": {wire: its path under the base} as the gateway offers them; "headers": what it asks with each request
    ({name: value}: its key, a client key, the run's reference); "catalogs": {wire: [model ids]}, a wire whose catalog
    could not be read missing; "model": the model the run names (a bare id, or <provider>/<id>), "default": the one
    the gateway declares.

    The rules, none of them a guess:
    - a provider per wire pi speaks: <alias> for the anthropic wire, <alias>-openai for the openai wire beside it,
      <alias> for the openai wire alone (the names OpenCode's providers get);
    - every header goes to both providers by name, its value in a variable pi reads: named "$NAME", or by the bare
      name for a pi that reads it so ("bare_names": before 0.77.0 a value equal to a variable's name meant it). The key
      also goes where the wire itself sends one, so that nothing depends on which of two equal headers wins: a bearer
      key as pi's key of the openai wire (Authorization) and of the anthropic wire (x-api-key, where the header
      Authorization is added), an x-api-key as pi's key of the anthropic wire; else a placeholder;
    - a model with a provider's name in front goes to that provider. A bare id goes to the one wire whose catalog
      lists it; listed by both or by none, to the anthropic wire when its id starts with "claude" or there is no
      openai wire, else to the openai wire (the gateway category's own rule for OpenCode);
    - no model named: the gateway's declared default, else the first id of the first catalog (anthropic, openai).
    """
    alias = str(alias)
    avail = [w for w in WIRES if w in (wires or {})]
    if not avail:
        return {'error': 'the gateway "%s" offers %s: pi speaks the %s wire' % (
            alias, ', '.join(sorted(wires or {})) or 'no wire', ' or the '.join(WIRES))}
    ids = {}
    if 'anthropic' in avail:
        ids['anthropic'] = alias
    if 'openai' in avail:
        ids['openai'] = alias + '-openai' if 'anthropic' in avail else alias
    catalogs = {w: [str(n) for n in (catalogs or {}).get(w) or []] for w in avail}

    named = (lambda variable: variable) if bare_names else (lambda variable: '$' + variable)

    # the values: one variable per header (by the header's name, so the numbers are the same from run to run), and the
    # bearer key by itself
    env, refs, bearer, x_api_key = {}, {}, '', ''
    for n, name in enumerate(sorted(headers or {}, key=lambda h: str(h).lower()), 1):
        value = str(headers[name])
        env[HEADER_VAR % n] = value
        refs[str(name)] = named(HEADER_VAR % n)
        if str(name).lower() == 'authorization' and value.startswith('Bearer '):
            bearer = str(name)
            env[KEY_VAR] = value[len('Bearer '):]
        elif str(name).lower() == 'x-api-key':
            x_api_key = str(name)

    def wire_of(mid):
        listed = [w for w in avail if mid in catalogs[w]]
        if len(listed) == 1:
            return listed[0]
        if 'anthropic' in avail and (mid.lower().startswith('claude') or 'openai' not in avail):
            return 'anthropic'
        return 'openai'

    def placed(name):
        """A model as named -> (wire, id): a provider's name in front decides, else wire_of."""
        for w in avail:
            if name.startswith(ids[w] + '/') and len(name) > len(ids[w]) + 1:
                return w, name[len(ids[w]) + 1:]
        return wire_of(name), name

    wire = mid = ''
    for name in (str(model or '').strip(), str(default or '').strip()):
        if name:
            wire, mid = placed(name)
            break
    if not mid:
        for w in avail:
            if catalogs[w]:
                wire, mid = w, catalogs[w][0]
                break
    if not mid:
        return {'error': 'no model for pi through the gateway "%s": it declares none (models: pi: default: in its _desc.yaml, or a '
                         'default for every harness) and its catalog gave none - name one: --model=<id> (cx ai.gateway models %s)' % (alias, alias)}

    def entry(name):
        return {'id': name, 'name': name, 'reasoning': bool(reasoning), 'input': ['text'],
                'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0},
                'contextWindow': int(context_window), 'maxTokens': int(max_tokens)}

    providers = []
    for w in avail:
        names = list(catalogs[w])
        if w == wire and mid not in names:
            names.append(mid)
        if w == 'anthropic':
            own = x_api_key or ''                               # the header the wire sends by itself, with pi's key
            key = refs[x_api_key] if x_api_key else (named(KEY_VAR) if bearer else PLACEHOLDER_KEY)
        else:
            own = bearer or ''
            key = named(KEY_VAR) if bearer else PLACEHOLDER_KEY
        config = {'name': '%s (%s wire)' % (alias, w), 'baseUrl': gateway_url(base_url, wires[w]), 'api': WIRE_API[w],
                  'apiKey': key, 'models': [entry(n) for n in names]}
        extra = {name: ref for name, ref in refs.items() if name != own}
        if extra:
            config['headers'] = extra
        providers.append({'id': ids[w], 'config': config})
    return {'providers': providers, 'env': env, 'provider': ids[wire], 'model': mid, 'wire': wire}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _shorten(text, length=120):
    text = ' '.join(str(text).split())
    return text[:length] + ' ...' if len(text) > length else text


def parse_event(line, run_stats, state):
    """
    One line of "pi --mode json" -> the readable text it adds ([] for none); the statistics are collected in
    "run_stats" on the way, "state" keeps what one answer needs from line to line. A line that is no JSON record is a
    word of pi itself (a warning on stderr) and passes as it is.

    The records read: the session header (its id), "message_update" (an answer's text as it is written),
    "tool_execution_start" / "tool_execution_end" (a tool call as one line, a failed one with its words),
    "message_end" of an answer (its model and provider, its tokens and cost, why it stopped, its error),
    "compaction_start" and "agent_settled". The other records add nothing.
    """
    line = line.rstrip('\r\n')
    if line.strip() == '':
        return []
    try:
        event = json.loads(line)
    except ValueError:
        return [line + '\n']
    if not isinstance(event, dict) or not isinstance(event.get('type'), str):
        return [line + '\n']
    kind = event['type']

    if kind == 'session':
        if isinstance(event.get('id'), str) and event['id']:
            run_stats['session_id'] = event['id']
        return []

    if kind == 'message_update':
        e = event.get('assistantMessageEvent') if isinstance(event.get('assistantMessageEvent'), dict) else {}
        if e.get('type') == 'text_delta' and isinstance(e.get('delta'), str) and e['delta']:
            state['written'] = state.get('written', '') + e['delta']
            return [e['delta']]
        return []

    if kind == 'tool_execution_start':
        out = []
        if state.get('written') and not state['written'].endswith('\n'):
            out.append('\n')                            # the text before the call ends its line
            state['written'] += '\n'
        args = event.get('args') if isinstance(event.get('args'), dict) else {}
        hint = next((str(args[k]) for k in ('command', 'path', 'file_path', 'pattern', 'url', 'query', 'description') if args.get(k)), '')
        run_stats['tool_calls'] = run_stats.get('tool_calls', 0) + 1
        return out + [_shorten('[tool: %s] %s' % (event.get('toolName') or '?', hint)) + '\n']

    if kind == 'tool_execution_end':
        if event.get('isError'):
            result = event.get('result') if isinstance(event.get('result'), dict) else {}
            words = ' '.join(str(c.get('text') or '') for c in result.get('content') or [] if isinstance(c, dict))
            return [_shorten('[tool error] ' + words, 300) + '\n']
        return []

    if kind == 'message_end':
        message = event.get('message') if isinstance(event.get('message'), dict) else {}
        if message.get('role') != 'assistant':
            return []
        out = []
        written = state.pop('written', '')
        if not written:
            # an answer that was not written piece by piece: its text now
            content = message.get('content')
            text = content if isinstance(content, str) else ''.join(
                str(c.get('text') or '') for c in content or [] if isinstance(c, dict) and c.get('type') == 'text')
            if text.strip():
                out.append(text.rstrip() + '\n')
        elif not written.endswith('\n'):
            out.append('\n')

        usage = message.get('usage') if isinstance(message.get('usage'), dict) else {}
        totals = run_stats.setdefault('usage', {})
        for key in ('input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens'):
            if _number(usage.get(key)):
                totals[key] = totals.get(key, 0) + usage[key]
        cost = usage.get('cost') if isinstance(usage.get('cost'), dict) else {}
        if _number(cost.get('total')):
            totals['cost'] = totals.get('cost', 0) + cost['total']
        run_stats['turns'] = run_stats.get('turns', 0) + 1
        if message.get('model'):
            name = ('%s/%s' % (message['provider'], message['model'])) if message.get('provider') else str(message['model'])
            run_stats['model'] = name
            if name not in run_stats.setdefault('models', []):
                run_stats['models'].append(name)

        # why the answer stopped: the last one says how the run ended (an error may be followed by a retry that works)
        run_stats['status'] = str(message.get('stopReason') or '')
        run_stats.pop('error', None)
        if run_stats['status'] in ('error', 'aborted'):
            run_stats['error'] = ' '.join(str(message.get('errorMessage') or run_stats['status']).split())
            out.append(_shorten('[error] ' + run_stats['error'], 400) + '\n')
        return out

    if kind == 'compaction_start':
        return ['[compaction: %s]\n' % (event.get('reason') or '?')]

    if kind == 'agent_settled':
        if event.get('aborted'):
            run_stats['status'] = 'aborted'
            run_stats.setdefault('error', 'aborted')
        return []

    return []


def tokens_of(run_stats):
    """The token counters of a run, as the sister tasks give them: "sent" is everything pi sent to the model (new
    input, what was written to the prompt cache and what was read back from it)."""
    u = run_stats.get('usage') or {}
    tokens = {'input': u.get('input', 0) or 0, 'cache_write': u.get('cacheWrite', 0) or 0, 'cache_read': u.get('cacheRead', 0) or 0,
              'output': u.get('output', 0) or 0}
    tokens['sent'] = tokens['input'] + tokens['cache_write'] + tokens['cache_read']

    # pi's own total when it gives one, else the sum
    tokens['total'] = u.get('totalTokens') or (tokens['sent'] + tokens['output'])
    tokens['cost_usd'] = u.get('cost', 0) or 0
    return tokens


def format_stats(run_stats):
    if not run_stats.get('usage'):
        return []
    t = tokens_of(run_stats)
    lines = ['Statistics for this prompt:',
             f'  Tokens sent:     {t["sent"]} (new: {t["input"]}, cache write: {t["cache_write"]}, cache read: {t["cache_read"]})',
             f'  Tokens received: {t["output"]}',
             f'  Tokens total:    {t["total"]}',
             f'  Cost:            ${t["cost_usd"]:.4f}']
    if run_stats.get('model'):
        used = [m for m in run_stats.get('models') or [] if m != run_stats['model']]
        lines.append(f'  Model:           {run_stats["model"]}' + (f' ({", ".join(used)})' if used else ''))
    if run_stats.get('turns'):
        lines.append(f'  Answers:         {run_stats["turns"]} (tool calls: {run_stats.get("tool_calls", 0)})')
    if run_stats.get('session_id'):
        lines.append(f'  Session ID:      {run_stats["session_id"]}')
    return lines


def _agent_generator(version, flags, gateway=''):
    """The CMETA_GENERATOR record of a pi session: the agent and its version, the model it was started with, the
    gateway; started by run-ai (cxai): the run it belongs to."""
    rec = {'method': 'agent', 'agent': 'Pi' + ((' ' + '.'.join(map(str, version))) if version else ''), GENERATOR_VIA_KEY: generator_via()}
    model = _flag_value(flags, MODEL_FLAGS)
    if model:
        provider = _flag_value(flags, ('--provider',))
        rec['model'] = (provider + '/' + model) if provider else model
    if gateway and gateway != 'login':
        rec['gateway'] = gateway
    rec.update(ai_run_record(HARNESS))
    return rec


class CTask(InitCTask):
    """run-pi: run Pi on an assembled prompt, headless or interactive, on its own logins or through a gateway, and
    record the output."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path=__file__, **kwargs)

    # ------------------------------------------------------------------ login or a gateway
    def _gateway(self, ctx, gateway, gw, ln, extra_flags, version, context_window, max_tokens):
        """
        Login or a gateway for this run (the task set-ai-gateway: the flag, this machine's config, else login) ->
        {'gateway': <alias> | 'login', 'how', 'flags': what pi is given for it, 'extra': the user's flags that stay}.
        With a gateway, the variables of its providers go into this process - pi inherits them.
        """
        con = ctx['control'].get('con', False)
        if not gateways_here(self.cm):
            # a trimmed copy of cmeta-aops: a login run - and a gateway asked for is an error that says why
            if gateway_asked(gateway, gw):
                return {'return': 1, 'error': NO_GATEWAYS}
            choice = {'return': 0, 'gateway': 'login', 'how': 'no AI gateways on this machine'}
        else:
            choice = self.cm.access({'category': TASK_CATEGORY, 'command': 'run', 'arg1': GATEWAY_TASK, 'ctx': ctx, 'harness': HARNESS,
                                     'gateway': gateway, 'gw': gw, 'ln': ln, 'connect': False, 'con': False,
                                     'quiet': ctx['control'].get('quiet', False)})
            if choice.get('return', 1) > 0:
                return choice
        alias, how = choice['gateway'], choice.get('how', '')
        login = alias == 'login'

        # what a parent's gateway put into the environment never reaches this run; a login run (pi's own logins)
        # also starts without the variables of every provider pi would take a key from, wherever they came from
        dropped = drop_provider_variables(HARNESS)
        if login:
            for name in sorted(n for n in os.environ if n.startswith(PROVIDERS)):
                os.environ.pop(name, None)
                dropped.append(name)
        if dropped and con:
            print('')
            print('AI gateway: %s - %s inherited from the parent left the environment of this run' % (alias, ', '.join(sorted(dropped))))
        if login:
            return {'return': 0, 'gateway': 'login', 'how': how, 'flags': [], 'extra': extra_flags}

        if not version:
            # how pi reads a key from a variable depends on its version: without one, nothing is written for it
            return self.cm.error('a gateway run needs the version of pi, and "pi --version" gave none (cx tool run pi -- --version) - '
                                 '-ln for its own login', 1)
        if version < PROVIDERS_SINCE:
            return self.cm.error('a gateway needs pi %s or newer (an extension registers its providers); this pi is %s - '
                                 'cx tool setup pi --version=<a newer one> --new, or -ln for its own login' % (
                                     '.'.join(map(str, PROVIDERS_SINCE)), '.'.join(map(str, version))), 1)
        own = [x for x in extra_flags if x.split('=')[0] in PROVIDER_FLAGS]
        if own:
            return self.cm.error('the gateway "%s" (%s) and %s after "--" were both given: one of them (-ln for pi\'s own providers)' % (
                alias, how, ' '.join(sorted({x.split('=')[0] for x in own}))), 1)

        asked = _flag_value(extra_flags, MODEL_FLAGS)
        r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'connect', 'arg1': alias, 'harness': HARNESS, 'model': asked, 'con': False})
        if r.get('return', 1) > 0:
            return self.cm.error('gateway "%s" for pi: %s' % (alias, r.get('error', 'cannot connect')), 1)

        # the catalog of each wire, as the gateway lists it now; one that does not answer is said, and the model named
        # (or declared) is registered all the same
        m = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'models', 'arg1': alias, 'harness': HARNESS, 'con': False})
        notes = list(r.get('notes') or [])
        if m.get('return', 1) == 0:
            catalogs = m.get('models') or {}
            for wire, why in sorted((m.get('errors') or {}).items()):
                if why and wire in (r.get('wires') or {}):
                    notes.append('the catalog of the %s wire is not readable (%s): only the model of this run is registered there' % (wire, why))
        else:
            catalogs = {}
            notes.append('the catalogs of the gateway are not readable (%s): only the model of this run is registered' % m.get('error', 'no answer'))

        thinking = _flag_value(extra_flags, THINKING_FLAGS).strip().lower()
        p = gateway_providers(alias, r.get('base_url'), r.get('wires'), r.get('request_headers'), catalogs,
                              model=asked, default=r.get('model'), reasoning=bool(thinking) and thinking != 'off',
                              context_window=context_window or DEFAULT_CONTEXT_WINDOW, max_tokens=max_tokens or DEFAULT_MAX_TOKENS,
                              bare_names=version < DOLLAR_SINCE)
        if p.get('error'):
            return self.cm.error(p['error'], 1)
        gateway_into_environment(dict(p['env'], **{PROVIDERS_VAR: json.dumps(p['providers'])}))

        if con:
            print('')
            print('AI gateway: %s (%s) - the %s wire of %s; model %s' % (alias, how, p['wire'], r.get('base_url', ''), p['model']))
            print('  providers: %s (registered for this run by %s)' % (', '.join(x['id'] for x in p['providers']), os.path.basename(EXTENSION_FILE)))
            for n in notes:
                print('  note: ' + n)
        kept, _ = _without_flag(extra_flags, MODEL_FLAGS)
        return {'return': 0, 'gateway': alias, 'how': how, 'extra': kept,
                'flags': ['--extension', EXTENSION_FILE, '--provider', p['provider'], '--model', p['model']]}

    # ------------------------------------------------------------------ run
    def _config(self, ctx):
        """The settings of this task on this machine (config::task-run-pi, read - never created); {} when it has none."""
        r = self.cm.access({'category': CONFIG_CATEGORY, 'command': 'read', 'arg1': CONFIG, 'ctx': ctx, 'con': False, 'quiet': True})
        return ((r.get('config_cmeta') or r.get('meta') or {}) if r.get('return', 1) == 0 else {}) or {}

    ############################################################
    def run(self,
            ctx: dict,                      # cMeta context
            prompt: str = '',               # prompt text
            prompt_file: str = '',          # file with the prompt text
            long_prompt_file: str = '',     # where a prompt that cannot be a command line argument is written for the session to read
            interactive: bool = False,      # run the prompt, then stay in the interactive pi session
            i: bool = False,                # short alias of "interactive" (--i / -i)
            yes: bool = False,              # nothing to add: pi asks nothing before a tool call
            reproducible: bool = False,     # none of this machine's extensions, skills and prompt templates; pin the model after "--"
            stats: bool = False,            # print the token usage and the cost at the end (JSON event stream, turned back into text)
            stats_file: str = '',           # record the statistics to this file (.json = JSON, otherwise text)
            output_file: str = '',          # where to record the output
            skip_output_file: bool = False, # do not record the output at all
            append_output_file: bool = False, # append to the output file instead of overwriting it
            skip_output_header: bool = False, # do not add the summary header to the output file
            gateway: str = '',              # an ai.gateway alias (a company's gateway, a llama.cpp server, ...) or "login"; empty: this machine's config, else login
            gw: str = '',                   # the short form of --gateway: bare = the configured gateway, -gw=<alias>
            ln: bool = False,               # pi's own logins, whatever the config says
            context_window: int = 0,        # a gateway run: the context window of its models (the catalog does not say; default 128000)
            max_tokens: int = 0,            # a gateway run: the longest answer of its models (default 16384)
            windows_shell: str = '',        # Windows: the shell pi gives the model - bash (Git Bash, the default), powershell, both; empty: this machine's config
            unparsed: list = None,          # extra flags for pi (everything after "--")
    ):
        """Assemble a prompt and run pi on it (pi -p, the prompt on stdin), or open an interactive session."""
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)
        space = '  ' * (ctx['tasks']['nested_call'] + 1) if verbose else ''
        _global = ctx['tasks']['global']

        pi_path = _global.get('pi', {}).get('path', '')
        if not pi_path:
            return self.cm.error('the "pi" tool was not set up (no path in the global context)', 1)

        interactive = interactive or i

        # ---- how this pi is started: the pi of cMeta without a shell in between, any other as it is; on Windows the
        # Git Bash of cMeta's Git first on its PATH (pi runs its bash tool with it)
        base_cmd, path_first, env_defaults = launch_of(pi_path)
        if os.name == 'nt':
            git = _global.get('git', {}).get('path', '')
            bash_dir = git_bash_dir(git) if git else ''
            if bash_dir:
                path_first = [bash_dir] + [p for p in path_first if os.path.normcase(p) != os.path.normcase(bash_dir)]
        launcher = len(base_cmd) == 1 and os.path.splitext(pi_path)[1].lower() in ('.cmd', '.bat')

        try:
            p = subprocess.run(base_cmd + ['--version'], capture_output=True, text=True, timeout=60, shell=False,
                               stdin=subprocess.DEVNULL, env=run_environment(path_first, env_defaults))
            said = [p.stdout, p.stderr]
        except Exception:
            said = []
        version = said_version(said)

        # ---- the prompt: prompt file text + "\n" + prompt text
        texts = []
        if prompt_file:
            prompt_file = os.path.abspath(os.path.expanduser(prompt_file))
            if not os.path.isfile(prompt_file):
                return self.cm.error(f'prompt file was not found: {prompt_file}', 1)
            try:
                with open(prompt_file, 'r', encoding='utf-8-sig', errors='replace') as f:
                    texts.append(f.read().strip())
            except Exception as e:
                return self.cm.error(f'cannot read prompt file {prompt_file}: {e}', 1)
        if prompt:
            texts.append(prompt.strip())
        full_prompt = '\n'.join([t for t in texts if t != ''])

        if full_prompt == '' and not interactive:
            interactive = True
            if con:
                print('')
                print(f'{space}INFO: no prompt was given (--prompt / --prompt_file) - opening an interactive pi session')

        # An interactive session takes its first prompt as a command line argument: a long one, one pi would read as
        # an option or a file to attach, or - through a pi.cmd launcher - one that cmd.exe would mangle is written to
        # a file and the session is asked to read it first. A headless run sends the prompt on stdin.
        unsafe = full_prompt.startswith(ARGUMENT_UNSAFE_STARTS) or (launcher and any(c in full_prompt for c in SCRIPT_UNSAFE))
        pr = prompt_via_file(full_prompt, 'pi', when=interactive, path=long_prompt_file, prompt_file=prompt_file, force=unsafe,
                             why='one pi would not read as a prompt on its command line (it starts with "-" or "@", or the launcher '
                                 'script %s would mangle it)' % os.path.basename(pi_path),
                             limit=SCRIPT_MAX_ARG_CHARS if launcher else MAX_PROMPT_ARG_CHARS, con=con, space=space)
        if pr['return'] > 0:
            return pr

        # ---- the output and statistics files
        if interactive:
            if con and (stats or stats_file or output_file):
                print('')
                print(f'{space}INFO: --interactive keeps the terminal - the output and the statistics of the session cannot be collected')
            stats = False
            stats_file = ''
        elif stats_file:
            stats_file = os.path.abspath(os.path.expanduser(stats_file))
            stats = True

        if interactive or skip_output_file:
            output_file = ''
        else:
            if not output_file:
                output_file = os.path.splitext(prompt_file)[0] + OUTPUT_FILE_SUFFIX if prompt_file else DEFAULT_OUTPUT_FILE
            output_file = os.path.abspath(os.path.expanduser(output_file))

        # ---- the command line
        flags = []
        extra_flags = [str(u) for u in unparsed] if unparsed else []

        # login or a gateway (set-ai-gateway: the flag, this machine's config): the gateway's providers, its model
        gwc = self._gateway(ctx, gateway, gw, ln, extra_flags, version, context_window, max_tokens)
        if gwc.get('return', 0) > 0:
            return gwc
        flags += gwc['flags']
        extra_flags = gwc['extra']
        extra_keys = [x.split('=')[0] for x in extra_flags]

        if reproducible:
            for names in REPRODUCIBLE_FLAGS:
                if not [x for x in extra_keys if x in names]:
                    flags.append(names[0])
            if con and gwc['gateway'] == 'login' and not [x for x in extra_keys if x in MODEL_FLAGS]:
                print('')
                print(f'{space}WARNING: --reproducible: no model was pinned - pi takes the default of its settings, which may change')
                print(f'{space}         pass one after "--", i.e. --model anthropic/claude-sonnet-5-5')

        # a session under an id of the caller's choice: a pi that has no such flag starts a session of its own
        if version and version < SESSION_ID_SINCE and [x for x in extra_keys if x in SESSION_ID_FLAGS]:
            extra_flags, left = _without_flag(extra_flags, SESSION_ID_FLAGS)
            extra_keys = [x.split('=')[0] for x in extra_flags]
            if con:
                print('')
                print(f'{space}INFO: pi {".".join(map(str, version))} has no --session-id ({".".join(map(str, SESSION_ID_SINCE))} and newer): '
                      f'{" ".join(left)} is left out, the session gets an id of pi\'s own')

        parse_stream = False
        user_mode = [x for x in extra_flags if x.split('=')[0] in MODE_FLAGS]
        if stats:
            if user_mode:
                if con:
                    print('')
                    print(f'{space}INFO: --stats is ignored - an output mode was passed after "--": {" ".join(user_mode)}')
            else:
                flags += STATS_FLAGS
                parse_stream = True

        screen = ''
        if interactive:
            # the flags that end a session after one prompt are for headless runs
            dropped_flags = [x for x in extra_flags if x.split('=')[0] in MODE_FLAGS + PRINT_FLAGS]
            if dropped_flags:
                extra_flags, _ = _without_flag(extra_flags, MODE_FLAGS)
                extra_flags = [x for x in extra_flags if x not in PRINT_FLAGS]
                extra_keys = [x.split('=')[0] for x in extra_flags]
                if con:
                    print('')
                    print(f'{space}INFO: pi takes these in headless mode only, so they are dropped from the session: {" ".join(dropped_flags)}')

            # the terminal's main screen when it asked for it (CMETA_NO_ALT_SCREEN): pi's regular mode, where pi has
            # the choice - an older pi has only that mode
            if main_screen_asked() and not [x for x in extra_keys if x in TUI_FLAGS]:
                if version and version >= TUI_MODE_SINCE:
                    flags += MAIN_SCREEN_FLAGS
                    screen = ' '.join(MAIN_SCREEN_FLAGS) + ' (the terminal keeps its history)'
                elif not version:
                    screen = 'not asked of pi: its version could not be read, so whether it takes --tui-mode is not known'

        # Windows: the shell pi gives the model (the flag, else this machine's config, else bash - Git Bash, pi's own
        # default). pi is asked for its help only when PowerShell is wanted there and the run names no tools itself.
        shell = str(windows_shell or self._config(ctx).get('windows_shell') or 'bash').strip().lower()
        shell_note = ''
        if shell != 'bash':
            help_text = ''
            if on_windows() and shell in WINDOWS_SHELLS and not [x for x in extra_keys if x in TOOLS_FLAGS]:
                try:
                    p = subprocess.run(base_cmd + ['--help'], capture_output=True, text=True, timeout=60, shell=False,
                                       stdin=subprocess.DEVNULL, env=run_environment(path_first, env_defaults))
                    help_text = (p.stdout or '') + (p.stderr or '')
                except Exception:
                    help_text = ''
            ws = windows_shell_flags(shell, on_windows(), extra_keys, help_text)
            if ws.get('error'):
                return self.cm.error(ws['error'], 1)
            flags += ws['flags']
            shell_note = ws['note']

        flags += extra_flags

        if interactive:
            # the prompt, or the one-line request to read its file (see prompt_via_file above)
            cmd = base_cmd + flags + ([pr['text']] if full_prompt else [])
        else:
            # the prompt goes on stdin; "-p" switches to headless mode (the JSON mode is headless by itself)
            own_print = parse_stream or user_mode or [x for x in extra_flags if x in PRINT_FLAGS]
            cmd = base_cmd + flags + ([] if own_print else ['-p'])

        if con:
            print('')
            print(f'{space}RUN: {" ".join(base_cmd + flags if interactive else cmd)}'
                  + (' <prompt>' if interactive and full_prompt else (' < <prompt>' if not interactive else '')))
            if full_prompt:
                print(f'{space}     (prompt: {len(full_prompt)} chars ' + ('in a file the session is asked to read first: %s)' % pr['file'] if pr['file']
                                                                           else ('as an argument)' if interactive else 'on stdin)')))
            if interactive:
                print(f'{space}     (interactive session - pi keeps this terminal)')
            if screen:
                print(f'{space}     (main screen: {screen})')
            if shell_note:
                print(f'{space}     ({shell_note})')
            if output_file:
                print(f'{space}     (output: {output_file})')
            print('')

        if not os.environ.get('CMETA_GENERATOR'):
            os.environ['CMETA_GENERATOR'] = json.dumps(_agent_generator(version, flags, gwc['gateway']))

        run_env = run_environment(path_first, env_defaults)

        # The run's duration, on the monotonic clock: the wall clock can be set while it runs
        start_time = time.monotonic()

        # ---- interactive: hand the terminal over
        if interactive:
            try:
                returncode = subprocess.call(cmd, env=run_env)
            except KeyboardInterrupt:
                returncode = 1
            except Exception as e:
                prompt_via_file_done(pr)
                return self.cm.error(f'cannot run "{pi_path}": {e}', 1)
            prompt_via_file_done(pr)
            duration = time.monotonic() - start_time
            if con:
                print('')
                if returncode != 0:
                    print(f'{space}INFO: pi exited with return code {returncode}')
                print(f'{space}Duration: {duration_text(duration)}')
            return {'return': 0, 'output': '', 'output_file': '', 'prompt': full_prompt, 'long_prompt_file': pr['file'],
                    'returncode': returncode, 'duration': duration, 'interactive': True, 'stats_file': '', 'gateway': gwc['gateway']}

        # ---- headless: run and collect everything (what pi says on stderr with it: its warnings and its errors)
        try:
            process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding='utf-8', errors='replace', bufsize=1, env=run_env)
        except Exception as e:
            return self.cm.error(f'cannot run "{pi_path}": {e}', 1)

        def send_prompt():
            # bytes, so that the text arrives as it is (no new-line translation), from a thread, so that a long prompt
            # cannot block against the output pi writes meanwhile
            try:
                process.stdin.buffer.write(full_prompt.encode('utf-8'))
                process.stdin.close()
            except Exception:
                pass
        sender = threading.Thread(target=send_prompt, daemon=True)
        sender.start()

        lines = []
        run_stats = {}
        state = {}
        try:
            for line in process.stdout:
                for text in (parse_event(line, run_stats, state) if parse_stream else [line]):
                    lines.append(text)
                    if con:
                        print(text, end='', flush=True)
        except KeyboardInterrupt:
            process.kill()
            process.wait()
            return self.cm.error('interrupted by the user', 1)
        returncode = process.wait()
        duration = time.monotonic() - start_time
        output = ''.join(lines)

        stats_lines = format_stats(run_stats)
        if stats and parse_stream and not stats_lines and con:
            print('')
            print(f'{space}WARNING: pi did not report any statistics for this run')

        run_info = {'task': 'run-pi', 'date': time.strftime('%Y-%m-%d %H:%M:%S'), 'pi': pi_path,
                    'pi_version': '.'.join(map(str, version)) if version else '', 'prompt_file': prompt_file,
                    'prompt_size': len(full_prompt), 'extra_flags': flags, 'gateway': gwc['gateway'],
                    'duration': round(duration, 1), 'return_code': returncode, 'output_file': output_file}
        info_lines = [f'task: {run_info["task"]}', f'date: {run_info["date"]}', f'pi: {pi_path}' + (f' ({run_info["pi_version"]})' if version else ''),
                      f'prompt file: {prompt_file if prompt_file else "(none)"}', f'prompt size: {len(full_prompt)} chars',
                      f'extra flags: {" ".join(flags) if flags else "(none)"}', f'gateway: {gwc["gateway"]}',
                      f'duration: {duration:.1f} sec', f'return code: {returncode}']

        if output_file:
            text = output if skip_output_header else '\n'.join(['# ' + x for x in info_lines + stats_lines] + ['', '']) + output
            if append_output_file and os.path.isfile(output_file):
                try:
                    with open(output_file, 'a', encoding='utf-8', newline='\n') as f:
                        f.write('\n' + text)
                except Exception as e:
                    return self.cm.error(f'cannot append to the output file {output_file}: {e}', 1)
            else:
                r = self.cm.utils.files.write_file(output_file, text, file_format='text', encoding='utf-8')
                if self.cm.catch_error(r):
                    return r
            if con:
                print('')
                print(f'{space}Output was recorded to "{output_file}"')

        if stats_file:
            if not run_stats.get('usage'):
                if con:
                    print('')
                    print(f'{space}WARNING: no statistics to record to "{stats_file}"')
                stats_file = ''
            else:
                if os.path.splitext(stats_file)[1].lower() == '.json':
                    data = dict(run_info)
                    data['tokens'] = tokens_of(run_stats)
                    data['pi_result'] = run_stats
                    r = self.cm.utils.files.write_file(stats_file, data, file_format='json', sort_keys=False)
                else:
                    r = self.cm.utils.files.write_file(stats_file, '\n'.join(info_lines + stats_lines) + '\n', file_format='text', encoding='utf-8')
                if self.cm.catch_error(r):
                    return r
                if con:
                    print('')
                    print(f'{space}Statistics were recorded to "{stats_file}"')

        if con and stats_lines:
            print('')
            for x in stats_lines:
                print(f'{space}{x}')
        if con:
            print('')
            print(f'{space}Duration: {duration_text(duration)}')

        # a text run exits with 1 when it failed; a JSON run exits with 0 whatever happened: its last answer says how
        # it ended
        failed = returncode != 0 or run_stats.get('status') in ('error', 'aborted')
        if failed:
            hint = _failure_hint(output) or (run_stats.get('error') or '')
            return self.cm.error(f'pi failed with return code {returncode}' + (f': {hint}' if hint else ''), 99)

        result = {'return': 0, 'output': output, 'output_file': output_file, 'prompt': full_prompt, 'returncode': returncode,
                  'duration': duration, 'interactive': False, 'gateway': gwc['gateway']}
        if run_stats:
            result['stats'] = run_stats
            if run_stats.get('usage'):
                result['tokens'] = tokens_of(run_stats)
            if run_stats.get('session_id'):
                result['conversation_id'] = run_stats['session_id']
        result['stats_file'] = stats_file
        return result
