"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

from pathlib import Path
import glob
import os
import re
import logging
import tempfile
import time

# The longest prompt that travels as a command line argument. An interactive agent session preloads its
# first prompt that way (the terminal UI owns stdin), and some CLIs have no stdin mode at all. An OS caps a
# command line: 32767 characters for the whole line on Windows, 128 KB per argument on Linux. Over this
# length a prompt is written to a file and the argument becomes a one-line request to read it first
# (prompt_via_file below); the session reads it, follows it and stays interactive as before.
MAX_PROMPT_ARG_CHARS = 30000


def duration_text(seconds):
    """A duration for a person: 7.4s, 45s, 10m32s, 2h34m20s, 6d05h07m11s - a session of an AI harness may stay open
    for days, and bare seconds then say little. What is no number, or not above zero, reads as 0.0s."""
    try:
        x = float(seconds or 0)
    except (TypeError, ValueError):
        x = 0.0
    if not (0 < x < float('inf')):
        return '0.0s'
    if x < 9.95:
        return f'{x:.1f}s'
    s = int(round(x))
    if s < 60:
        return f'{s}s'
    if s < 3600:
        return f'{s // 60}m{s % 60:02d}s'
    if s < 86400:
        return f'{s // 3600}h{(s % 3600) // 60:02d}m{s % 60:02d}s'
    return f'{s // 86400}d{(s % 86400) // 3600:02d}h{(s % 3600) // 60:02d}m{s % 60:02d}s'

# Model providers in the environment of an AI harness (2026-10-30). A run of a cMeta gateway (set-ai-gateway) names the
# variables it puts into its process in GATEWAY_VARS, and every run of a harness - Claude Code, Codex, OpenCode,
# OpenClaw, Gemini CLI, agy, Hermes - drops those of a parent's gateway first: a session that runs through a company
# gateway and starts another agent no longer hands it the gateway (its key, its URL, its model names). A login run of
# a harness that can take a gateway also drops what that harness itself would reach its models with, wherever it came
# from - the login means the tool's own account; a key is a gateway (an ai.gateway artifact). The user's own keys stay
# for the other harnesses, whose keys are one of their ways in (GEMINI_API_KEY for Gemini CLI, Hermes' providers).
GATEWAY_VARS = 'CMETA_AI_GATEWAY_VARS'
PROVIDERS = ('ANTHROPIC_', 'OPENAI_', 'AZURE_OPENAI_', 'MISTRAL_', 'GEMINI_', 'GOOGLE_API_KEY', 'GOOGLE_GENAI_',
             'GOOGLE_GENERATIVE_AI_API_KEY', 'OPENROUTER_', 'GROQ_', 'DEEPSEEK_', 'XAI_', 'TOGETHER_', 'FIREWORKS_',
             'CEREBRAS_', 'CMETA_AI_GATEWAY_KEY')

# Claude Code's provider switches: each sends a session to Bedrock, Vertex, Foundry ... - away from both the claude.ai
# login and a gateway's URL
CLAUDE_SWITCHES = ('CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY',
                   'CLAUDE_CODE_USE_ANTHROPIC_AWS', 'CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD', 'CLAUDE_CODE_USE_MANTLE',
                   'CLAUDE_CODE_USE_GATEWAY')
LOGIN_DROPS = {'claude': ('ANTHROPIC_',) + CLAUDE_SWITCHES,           # CLAUDE_CODE_OAUTH_TOKEN stays: the login as a token
               'codex': ('OPENAI_', 'AZURE_OPENAI_', 'CODEX_API_KEY', 'CMETA_AI_GATEWAY_KEY'),
               'opencode': PROVIDERS}                                    # OpenCode takes every provider it finds

# A gateway run of Claude Code takes the key through an apiKeyHelper (2026-11-01): the user's own Anthropic key, token,
# URL or model names would compete with it - a 401 "invalid subscription key" from the gateway, which got the user's
# ANTHROPIC_* in its place - as would a claude.ai token or a provider switch. Codex and OpenCode name the gateway's
# provider on their command line or in their config, where the user's own keys do not compete: theirs stay.
GATEWAY_DROPS = {'claude': ('ANTHROPIC_', 'CLAUDE_CODE_OAUTH_TOKEN') + CLAUDE_SWITCHES}


def drop_provider_variables(harness='', login=False, env=None, gateway=False):
    """
    Removes from "env" (this process's environment by default, which the harness inherits) the variables a parent's
    gateway put there and, for a login run of claude / codex / opencode, the ones that harness takes its models from;
    for a gateway run ("gateway"), those that would compete with the gateway there (GATEWAY_DROPS: Claude Code's).
    Returns the names removed (sorted), so that the caller can say it.
    """
    env = os.environ if env is None else env
    names = {n for n in str(env.get(GATEWAY_VARS) or '').split(',') if n.strip()}
    h = str(harness or '').lower()
    starts = (LOGIN_DROPS.get(h, ()) if login else ()) + (GATEWAY_DROPS.get(h, ()) if gateway else ())
    if starts:
        names |= {n for n in env if n.startswith(starts)}
    dropped = sorted(n for n in names if env.pop(n, None) is not None)
    env.pop(GATEWAY_VARS, None)
    return dropped


def gateway_into_environment(variables, env=None):
    """A gateway's variables into "env" (this process's by default), with their names in GATEWAY_VARS for the runs below."""
    env = os.environ if env is None else env
    env.update({k: str(v) for k, v in (variables or {}).items()})
    if variables:
        env[GATEWAY_VARS] = ','.join(sorted(variables))


# The AI gateways - the category ai.gateway and the task set-ai-gateway (cmeta-aops) - in one place for the harness
# tasks: where the task is not found (a trimmed copy of cmeta-aops) a run is a login run, and a gateway asked for is
# an error that says why - never the login in a gateway's place without a word.
GATEWAY_TASK = 'set-ai-gateway,e10aa0a00edd4a2c'
NO_GATEWAYS = ('no AI gateway can be used here: no plugged repository provides the task set-ai-gateway and the category '
               'ai.gateway (cx repo list) - -ln, or no gateway flag, runs on the tool\'s own login')


def gateways_here(cm):
    """Whether a repository that provides the AI gateways (the task set-ai-gateway) is plugged on this machine."""
    try:
        r = cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'find', 'arg1': GATEWAY_TASK, 'con': False})
    except Exception:
        return False
    return r.get('return', 1) == 0 and bool(r.get('artifacts'))


def gateway_asked(gateway='', gw=''):
    """Whether a gateway was named for a run: --gateway=<alias> (not "login"), or -gw bare or with an alias."""
    named = str(gateway or '').strip().lower()
    return (bool(named) and named != 'login') or gw not in (None, False, '', 'False', 'false')


def choose_gateway(cm, ctx, harness, gateway='', gw='', ln=False):
    """Login or a gateway for a harness run (run-claude, run-codex, run-opencode): what set-ai-gateway decides where
    a repository provides it; else a login run - and a gateway asked for is an error (NO_GATEWAYS)."""
    if not gateways_here(cm):
        if gateway_asked(gateway, gw):
            return {'return': 1, 'error': NO_GATEWAYS}
        return {'return': 0, 'gateway': 'login', 'how': 'no AI gateways on this machine'}
    r = cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': GATEWAY_TASK, 'ctx': ctx,
                   'harness': harness, 'gateway': gateway, 'gw': gw, 'ln': ln, 'con': False,
                   'quiet': ctx['control'].get('quiet', False)})

    # What a gateway gives - its key in "env" and in OpenCode's providers - is for this caller alone ("never for a
    # record", the gateway category says): the task engine also keeps a task's result in the caller's context, which
    # --save and --save_here write to a file. Nothing reads it there.
    local = (ctx.get('tasks') or {}).get('local') if isinstance(ctx, dict) else None
    if isinstance(local, dict):
        local.pop(GATEWAY_TASK.split(',')[0], None)

    return r


# A terminal that keeps the history of what runs in it (2026-11-18). A program on the terminal's alternate screen
# redraws its window in place, so nothing it shows ever reaches the history one scrolls back to: Claude Code's
# fullscreen renderer (its setting "tui": "fullscreen", which Claude Code may save by itself) and Codex's TUI (on the
# alternate screen by default) left only the lines printed before them. A terminal that wants the whole history - the
# sessions of /ai.sessions, recorded and replayed in every browser that attaches, on any OS - sets
# CMETA_NO_ALT_SCREEN=1, and a harness run asks its harness for the inline mode (main_screen below). A harness not in
# main_screen has no known inline mode: it keeps its history inside itself (the page passes it the wheel).
NO_ALT_SCREEN = 'CMETA_NO_ALT_SCREEN'


def main_screen_asked(env=None):
    """Whether the terminal of this run asked its programs to keep the main screen (CMETA_NO_ALT_SCREEN = 1, yes,
    true or on)."""
    env = os.environ if env is None else env
    return str(env.get(NO_ALT_SCREEN) or '').strip().lower() in ('1', 'yes', 'true', 'on')


def main_screen(harness, flags=(), env=None):
    """
    The main screen for an interactive run of "harness" when its terminal asked for it (CMETA_NO_ALT_SCREEN): the
    harness's own variable set in "env" (this process's environment by default, which the harness inherits), or the
    flags to add to its command - never one the run was given already, nor against a choice made there.
    Returns (flags to add, what was done in a few words; '' when nothing was).
    """
    env = os.environ if env is None else env
    if not main_screen_asked(env):
        return [], ''
    given = [str(f) for f in (flags or [])]
    names = [f.split('=')[0] for f in given]
    h = str(harness or '').lower()
    if h == 'claude':
        # Claude Code: the classic renderer, whatever its settings say (its own words: "CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1
        # forces that any time"), set here unless the terminal set it already; not against CLAUDE_CODE_NO_FLICKER, the
        # renderer chosen in the run's environment
        if env.get('CLAUDE_CODE_NO_FLICKER') and not env.get('CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN'):
            return [], ''
        if not env.get('CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN'):
            env['CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN'] = '1'
        return [], 'CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 (the classic renderer)'
    if h == 'codex':
        # Codex: "--no-alt-screen - runs the TUI in inline mode, preserving terminal scrollback history" (also on
        # "codex resume"); not when the run sets the mode itself (-c tui.alternate_screen=...)
        if '--no-alt-screen' in names or any('tui.alternate_screen' in f for f in given):
            return [], ''
        return ['--no-alt-screen'], '--no-alt-screen (the TUI inline)'
    if h == 'hermes':
        # Hermes Agent: its classic REPL is inline; its TUI (--tui) keeps the terminal's scrollback with --native
        if '--tui' in names and not ({'--native', '--tui-native'} & set(names)):
            return ['--native'], '--native (the TUI on the terminal\'s scrollback)'
        return [], ''
    return [], ''


def prompt_via_file(prompt, tool, when=True, path='', prompt_file='', force=False, why='',
                    limit=MAX_PROMPT_ARG_CHARS, con=False, space=''):
    """
    The text to put on a command line in place of a prompt that cannot travel as an argument.

    A prompt that fits (at most "limit" characters, and no "force") - or any prompt when "when" is False,
    i.e. it goes another way such as stdin - is returned as it is. Otherwise it is written to a file and
    the returned text is a one-line request to read that file first and follow it: the agent reads it,
    does what it says and the session goes on as it would have with the prompt itself (interactive
    sessions stay interactive). The file is "path" when given (run-ai names one in the project's !AI/log),
    else "<prompt_file without extension>-prompt.md" next to the prompt file, else a temporary file that
    the caller removes after the run with prompt_via_file_done().

    "force" asks for the file whatever the length (a launcher script that would mangle the argument), with
    "why" as the reason to print.

    Returns {'return': 0, 'text': <command line text>, 'file': <file written or ''>, 'temporary': bool,
             'reason': <why the file was used or ''>}, or {'return': 1, 'error': ...} when the file
    cannot be written.
    """

    if not when or not prompt or (len(prompt) <= limit and not force):
        return {'return': 0, 'text': prompt, 'file': '', 'temporary': False, 'reason': ''}

    reason = ('too long for a command line argument (%d characters)' % len(prompt)) if len(prompt) > limit \
        else (why or 'it cannot travel as a command line argument')

    temporary = False
    if path:
        file = os.path.abspath(os.path.expanduser(path))
    elif prompt_file:
        file = os.path.splitext(os.path.abspath(os.path.expanduser(prompt_file)))[0] + '-prompt.md'
    else:
        try:
            handle, file = tempfile.mkstemp(prefix='run-%s-prompt-' % tool, suffix='.md')
            os.close(handle)
        except Exception as e:
            return {'return': 1, 'error': 'cannot create a temporary file for the prompt: %s' % e}
        temporary = True

    try:
        folder = os.path.dirname(file)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(file, 'w', encoding='utf-8', newline='\n') as f:
            f.write(prompt if prompt.endswith('\n') else prompt + '\n')
    except Exception as e:
        return {'return': 1, 'error': 'cannot write the prompt to %s: %s' % (file, e)}

    text = ('Read the whole file "%s" first - in several reads if one read truncates it. It holds the first '
            'request of this session (%d characters); then follow it.' % (file.replace('\\', '/'), len(prompt)))

    if con:
        print('')
        print('%sINFO: the prompt is %s - it is written to %s and %s is asked to read it first%s' % (
            space, reason, file, tool, ' (the file is removed after the run)' if temporary else ''))

    return {'return': 0, 'text': text, 'file': file, 'temporary': temporary, 'reason': reason}


def prompt_via_file_done(result):
    """Remove the temporary file prompt_via_file() made, if any (a file named by the caller is kept)."""

    if result and result.get('temporary') and result.get('file'):
        try:
            os.remove(result['file'])
        except Exception:
            pass
        result['temporary'] = False

    return {'return': 0}


def ask(question, how='-q (--quiet) to take the default answers', optional=False):
    """
    A question to the person who runs the command (every prompt of a task goes through here).

    input() raises when nobody can answer: EOFError when the standard input is closed or at its end (a
    detached job, nohup, a CI step, a pipe that has no more lines), RuntimeError when Python has no
    standard input at all, OSError or ValueError when its handle is invalid or closed (a job started
    without a console on Windows) - and the run ended in a traceback in the middle of an install. Here that is an
    error of the run that says how to answer in advance ("how": the flag that makes the question
    unnecessary). An answer is never made up: the default of "install (Y/n)?" may install with sudo. An
    answer that is piped in (echo y | cx ...) is read as before.

    "optional": no answer is the empty answer (a pause before going on, a choice whose default changes
    nothing) instead of an error.

    Returns {'return': 0, 'answer': <the line typed>}, or {'return': 1, 'error': ..., 'no_terminal': True}.
    """

    try:
        return {'return': 0, 'answer': input(question)}
    except (EOFError, OSError):
        # the end of the input, or a standard input that cannot be read (an invalid handle, a terminal that hung up)
        pass
    except (RuntimeError, ValueError) as e:
        # "input(): lost sys.stdin", "I/O operation on closed file" - anything else is not ours
        if 'stdin' not in str(e) and 'closed file' not in str(e):
            raise

    # The prompt was printed and its line left open
    print('')

    if optional:
        return {'return': 0, 'answer': '', 'no_terminal': True}

    text = ' '.join(str(question).split())
    return {'return': 1,
            'error': 'no answer to "%s": there is no terminal to answer in (the standard input is closed). '
                     'Run the command in a terminal, or add %s' % (text, how),
            'no_terminal': True}


# Where the NVIDIA driver for Windows keeps RmProfilingAdminOnly, below HKEY_LOCAL_MACHINE: the first is where the
# NVIDIA Control Panel of a current driver writes it and what that driver obeys (616.92, 2026-11-26: Nsight Compute
# ran for a user who is no administrator with the value there alone); the second is the place older descriptions name
NVIDIA_TWEAK_KEYS = (('SYSTEM', 'CurrentControlSet', 'Services', 'nvlddmkm', 'Parameters', 'Global', 'NVTweak'),
                     ('SYSTEM', 'CurrentControlSet', 'Services', 'nvlddmkm', 'Global', 'NVTweak'))


def nvidia_tweak_value(name, read = None):
    """
    A setting of the NVIDIA driver for Windows among its NVTweak values: (the value, the key that has it) of the
    first of NVIDIA_TWEAK_KEYS that has it; (None, None) when a key is there and none has the value; ValueError when
    no key is there (no NVIDIA driver). read(key parts, name) -> the value, None for no such value, OSError for no
    such key - the registry's by default (a test gives its own).
    """
    def registry(parts, value_name):
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, chr(92).join(parts)) as k:
            try:
                return winreg.QueryValueEx(k, value_name)[0]
            except FileNotFoundError:
                return None

    read = read or registry
    there = 0
    for parts in NVIDIA_TWEAK_KEYS:
        try:
            value = read(parts, name)
        except OSError:
            continue
        there += 1
        if value is not None:
            return value, chr(92).join(parts)
    if not there:
        raise ValueError('no NVTweak key of the NVIDIA driver in the registry')
    return None, None


def nvidia_counters_for_admins_only(params_text = None, read = None):
    """
    Whether this machine's NVIDIA driver lets only administrators read the GPU's performance counters, which Nsight
    Compute (ncu) needs - it stops with ERR_NVGPUCTRPERM otherwise. Linux: RmProfilingAdminOnly of
    /proc/driver/nvidia/params (params_text: that file's text, for a test); Windows: the driver's value of that name
    among its NVTweak settings (nvidia_tweak_value; none there: the driver's default, administrators only). True,
    False, or None when it cannot be read (no NVIDIA driver here).
    """
    if params_text is None and (os.name == 'nt' or read is not None):
        try:
            value, key = nvidia_tweak_value('RmProfilingAdminOnly', read)
        except ValueError:
            return None
        return True if value is None else bool(value)
    if params_text is None:
        try:
            with open('/proc/driver/nvidia/params', encoding = 'utf-8') as f:
                params_text = f.read()
        except OSError:
            return None
    for line in params_text.splitlines():
        if line.startswith('RmProfilingAdminOnly:'):
            return line.split(':', 1)[1].strip() == '1'
    return None


def running_as_administrator():
    """An administrator's process (Windows) or root's (Linux, macOS)."""
    if os.name == 'nt':
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False
    return hasattr(os, 'geteuid') and os.geteuid() == 0


def supported_options(program, help_words, options, timeout = 60):
    """
    Which of these options a program takes, whatever its version: the ones its own help names (program + help_words,
    e.g. ['profile', '--help']). A tool adapts to the version it wraps by asking it - never by a version number, never
    by a guess. An option is found as a whole word of the help's text. A program that cannot be run or prints no help
    takes none.

        extra = supported_options(nsys, ['profile', '--help'], ['--trace-fork-before-exec'])
    """
    import re
    import subprocess

    try:
        p = subprocess.run([str(program)] + [str(w) for w in help_words], stdout = subprocess.PIPE, stderr = subprocess.STDOUT,
                           stdin = subprocess.DEVNULL, timeout = timeout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    text = p.stdout.decode('utf-8', 'replace')
    return [o for o in options if re.search(r'(?<![\w-])' + re.escape(str(o)) + r'(?![\w-])', text)]


def pins(ctx):
    """
    A copy of the pins of a run: what "--use.<storage key>.<param>=<value>" (and the machine's own defaults, the key
    "use" of config::task) put into ctx['tasks']['use'] - the versions and settings the outermost command line asks of
    the sub-tasks, by their storage keys.

    How the pins reach the tasks a task starts (the three ways a task starts another one):

      1. A sub-task of the SAME STACK (its tools must agree with the caller's: a tool set up for the run, a compiler):
         the caller's context itself - {'ctx': ctx, ...} in the call. The pins reach it, a tool already chosen in this
         run is the same one for it (ctx['tasks']['global'], by storage key: in one run a storage key is one choice -
         a second request that asks another version gets the first choice, and the engine says so), and what it adds
         to the run's environment is seen by the caller. The engine gives the caller back its own params, local
         values and control afterwards - also when the sub-task fails.

      2. A RUN OF ITS OWN in this process (one variant of an exploration, one host of many, a sub-run whose tools
         must not be taken from the caller's): no ctx in the call. It starts as an outermost run - nothing the
         caller or an earlier variant chose is seen by it - and the engine gives it the pins the caller's run was
         given, below its own "use": {'use': {<storage key>: {'version': ...}}} is what a variant adds or changes.
         Nothing to hand on by hand (before 2026-11-23: {'use': pins(ctx)} - still right, and no longer needed).

      3. A run in ANOTHER PROCESS, here or on another host (cx host run, a pod, a Slurm job, a container): the pins
         as words of its command line - use_words(run_pins(ctx)) after "cx task run <task>" / "cx program run
         <program>". The machine's own defaults are not sent: every machine, and every process, reads its own.

    This function gives everything in force (for a record, a message); what is handed on is run_pins(ctx).
    """
    import copy

    return copy.deepcopy((((ctx or {}).get('tasks') or {}).get('use')) or {})


def run_pins(ctx):
    """
    A copy of the pins GIVEN FOR THIS RUN - by the command line's --use.<storage key>.<param>=<value> and by the callers'
    "use" - without the machine's own defaults (the key "use" of config::task, which pins(ctx) holds too): what goes
    with a sub-run on another machine, which has defaults of its own (a path of this machine's Python means nothing
    there). The task engine keeps them in ctx['tasks']['use_run'].

    Asking for them says that they go with a run the engine of this process does not see: the engine then does not
    judge, at the end of the outermost run, which pins no task took (ctx['tasks']['pins_not_judged']).
    """
    import copy

    tasks = (ctx or {}).get('tasks') if isinstance(ctx, dict) else None
    given = (tasks or {}).get('use_run') or {}
    if given and isinstance(tasks, dict):
        tasks['pins_not_judged'] = True
    return copy.deepcopy(given)


def use_words(use):
    """
    The pins of a run (a dict as pins(ctx) gives it) as the command line words that make them again:
    {'python': {'version': '3.12'}, 'nvcc': {'with': {'debug': True}}} -> ['--use.python.version=3.12',
    '--use.nvcc.with.debug'] - what the engine's command line reads back into the same dict (key=value: the value as
    text, typed by the task that takes it; a key alone: True; "key-": False; "key,=a,b": a list). The words are not
    quoted: a caller that builds a shell line quotes each one. ValueError for what a command line cannot carry (a key
    with a dot, "=", "," or a space; a list item with a comma; a value that is not text, a number, a switch or a list).
    """
    words = []

    def walk(prefix, value):
        for key, v in value.items():
            key = str(key)
            if not key or any(c in key for c in '.=, \t\n') or key.endswith('-'):
                raise ValueError(f'the pin key "{key}" (under {prefix}) cannot be written on a command line')
            name = f'{prefix}.{key}'
            if isinstance(v, dict):
                walk(name, v)
            elif v is None:
                continue
            elif v is True:
                words.append(name)
            elif v is False:
                words.append(name + '-')
            elif isinstance(v, (list, tuple)):
                items = [str(x) for x in v]
                if any(',' in x for x in items) or not all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in v):
                    raise ValueError(f'the pin {name} is a list a command line cannot carry: {v!r}')
                words.append(f'{name},={",".join(items)}')
            elif isinstance(v, (str, int, float)):
                words.append(f'{name}={v}')
            else:
                raise ValueError(f'the pin {name} is a {type(v).__name__}: a command line cannot carry it')

    walk('--use', use or {})
    return words


def folder_as_named(named, base=None):
    """
    The current directory under the name the request gave it.

    A task runs in the folder it was asked to work in (--path, the venv path of a python request) and
    os.getcwd() names that folder by its physical path: on Linux and macOS every link in the path is
    resolved (/home/me/work -> /mnt/disk/work, ~/CMETA moved to another disk behind a link, /tmp ->
    /private/tmp on every Mac), while the next request names the folder as before. What a task records
    from os.getcwd() is then not what the next request looks for: a venv made at <link>/venv was recorded
    under its physical path and found under its name, so one venv became two pythons, each with its own
    record of every package. cMeta records a folder as it was named and resolves no link (the two names can
    mean different things: the link is what survives when the disk behind it changes); Windows does so
    by itself (its current directory keeps the name it was given).

    Returns "named" (made absolute against "base", the directory the request was made in, and
    normalised) when it is the current directory under another name, else os.getcwd() - also when
    "named" is empty or is not the current directory at all.
    """

    here = os.getcwd()

    if not named:
        return here

    path = named if os.path.isabs(named) else os.path.join(base or here, named)
    path = os.path.normpath(path)

    if os.path.normcase(path) == os.path.normcase(here):
        return here

    try:
        if os.path.samefile(path, here):
            return path
    except OSError:
        pass

    return here


# The key of the generator record that names what launched the agent or the task: "via: cmeta <engine version>".
# A record {"method": "agent", "agent": "Claude Code 2.1.292", "by": ..., "model": ...} then says that the agent ran
# through a cMeta task (run-ai, run-claude, ...) rather than by hand. One constant, so the word can change in one place.
GENERATOR_VIA_KEY = 'via'


AI_RUN_ENV = 'CMETA_AI_RUN'      # set by run-ai for the harness it starts: the run it belongs to (run-ai's RUN_REF_ENV)
UID16 = re.compile(r'^[0-9a-fA-F]{16}$')     # a cMeta UID: 16 hex digits in either case (kept in lower case)


def ai_run_record(harness=''):
    """
    What the generator record of an agent that run-ai (cxai) started adds (the user, 2026-11-19: "can we add
    cmeta_task: run-ai along with harness"): {'cmeta_task': 'run-ai', 'harness': <name>, 'ai_run': {'project':
    '<category UID>::<artifact UID>', 'conversation': <id>, 'run': <stamp>}}, from CMETA_AI_RUN. The project is named
    by its UIDs alone - it resolves on any machine that has it (cx utils cref), while the artifacts that carry the
    record may be public and its name private; a project without a cRef (a plain folder) is left out. {} outside
    run-ai.
    """
    import urllib.parse
    ref = os.environ.get(AI_RUN_ENV, '')
    if not ref:
        return {}
    fields = {}
    for part in ref.split(';'):
        k, _, v = part.partition('=')
        if k.strip() and v:
            fields[k.strip()] = urllib.parse.unquote(v)
    run = {}
    cat, sep, art = fields.get('project', '').partition('::')
    if sep:
        cu, au = cat.split(',')[-1].strip(), art.split(',')[-1].strip()
        if UID16.match(cu) and UID16.match(au):
            run['project'] = cu.lower() + '::' + au.lower()
    for k in ('conversation', 'run'):
        if fields.get(k):
            run[k] = fields[k]
    out = {'cmeta_task': 'run-ai'}
    if harness:
        out['harness'] = harness
    if run:
        out['ai_run'] = run
    return out


def generator_via():
    """'cmeta <version>' of the engine this task runs in ('cmeta' when the version cannot be read)."""
    try:
        from cmeta.version import __version__
        return 'cmeta ' + str(__version__)
    except Exception:
        return 'cmeta'


def tree_signature(path):
    """
    A cheap signature of a repository on this machine: the modification times of its folder and of its first-level
    folders (a category folder changes when an artifact is added, moved or removed in it) - one directory listing.
    os.stat of each folder itself: on Windows a listing's entry carries the time the parent's index cached, which NTFS
    updates later (a tool added a moment ago did not show).
    """
    try:
        stamps = [os.stat(path).st_mtime_ns]
        with os.scandir(path) as entries:
            stamps += [os.stat(e.path).st_mtime_ns for e in entries
                       if e.is_dir(follow_symlinks=False) and not e.name.startswith('.')]
        return str(max(stamps))
    except OSError:
        return ''


MOUNTED_SIGNATURES = 'mounted-signatures.json'


def write_signatures(folder, mounts):
    """
    The signatures of repositories seen live by another system (an instance, a WSL distribution: [{repo, path}]) as
    that system has just indexed them, into <folder>/mounted-signatures.json (the folder of its host artifact).
    """
    import json
    try:
        with open(os.path.join(folder, MOUNTED_SIGNATURES), 'w', encoding='utf-8') as f:
            json.dump({m['repo']: tree_signature(m['path']) for m in mounts if m.get('path')}, f, indent=1, sort_keys=True)
    except OSError:
        pass


def changed_mounts(folder, mounts):
    """
    The repositories of mounts that changed here since the other system indexed them: its index knows only what it
    saw, so these are reindexed there before a run (cx repo reindex <alias>). Never recorded: all of them.
    """
    import json
    try:
        with open(os.path.join(folder, MOUNTED_SIGNATURES), encoding='utf-8') as f:
            known = json.load(f) or {}
    except (OSError, ValueError):
        known = {}
    return [m for m in mounts if m.get('path') and known.get(m['repo']) != tree_signature(m['path'])]


# A process a task recorded (a server's number in a file) is still the one it started only while the record was
# written after the machine's last boot and the process did not start after the record was written: after a reboot
# the numbers are given out again, and the same number may belong to any program - or to the task's own new process
# tree (2026-11-13: a website's start said "Already running" over a helper of its own start and stayed down; a stop
# would have killed that process). Every task that keeps a process number asks recorded_process_alive() before it
# says "running" or stops anything (the website runtime of manage-cmeta-project has the same three functions).

def boot_time():
    """When this machine started (seconds since the epoch), or 0 when the system does not say."""
    import subprocess
    import sys
    import time
    try:
        if sys.platform.startswith('linux'):
            with open('/proc/stat', encoding='ascii', errors='replace') as f:
                for line in f:
                    if line.startswith('btime '):
                        return float(line.split()[1])
        elif os.name == 'nt':
            import ctypes
            ticks = ctypes.windll.kernel32.GetTickCount64
            ticks.restype = ctypes.c_ulonglong
            return time.time() - ticks() / 1000.0     # the wall clock minus the time since the start
        else:                                          # macOS and the BSDs: "{ sec = 1794470153, usec = 0 } ..."
            import re
            out = subprocess.run(['sysctl', '-n', 'kern.boottime'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 stdin=subprocess.DEVNULL, text=True, timeout=10).stdout
            m = re.search(r'sec\s*=\s*(\d+)', out)
            if m:
                return float(m.group(1))
    except Exception:
        pass
    return 0.0


def process_started(pid):
    """When a process started (seconds since the epoch), or None when the system does not say."""
    import subprocess
    import sys
    import time
    try:
        pid = int(pid)
        if sys.platform.startswith('linux'):
            with open('/proc/%d/stat' % pid, encoding='ascii', errors='replace') as f:
                fields = f.read().rsplit(')', 1)[-1].split()
            boot = boot_time()
            # starttime, the 22nd field: clock ticks after the boot (the 20th after the name)
            return boot + int(fields[19]) / os.sysconf('SC_CLK_TCK') if boot else None
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                times = [wintypes.FILETIME() for _ in range(4)]
                if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                    return None
                created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
                return created / 1e7 - 11644473600.0     # 100 ns since 1601 -> seconds since 1970
            finally:
                kernel32.CloseHandle(handle)
        out = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, text=True, timeout=10, env=dict(os.environ, LC_ALL='C')).stdout.strip()
        if out:
            return time.mktime(time.strptime(out, '%a %b %d %H:%M:%S %Y'))
    except Exception:
        pass
    return None


def process_exists(pid):
    """Whether a process of this number runs on this machine: the engine's pid_exists (cMeta 0.38.12+), else
    os.kill(pid, 0) - a process this one may not signal exists too."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        from cmeta.utils.sys import pid_exists
        return bool(pid_exists(pid))
    except ImportError:
        pass
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def recorded_process_alive(pid, written, alive=None):
    """Whether the process a record names (pid) is still the one the record was written for: written (the record's
    time - a pid file's mtime, or the time.time() kept in it) after the machine's last boot, the process alive (alive(pid)
    when the task has its own check - the program's name, say -, else process_exists), and not started more than 5 s
    after written (a task writes its record right after starting the process)."""
    try:
        pid = int(pid)
        written = float(written)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    boot = boot_time()
    if boot and written < boot - 2:
        return False
    if not (alive(pid) if alive else process_exists(pid)):
        return False
    started = process_started(pid)
    return not (started is not None and started > written + 5)


def recorded_file_alive(pid_file, pid=None, alive=None):
    """recorded_process_alive() for a pid file: its number (or pid, when the caller read it already) and its mtime."""
    try:
        written = os.path.getmtime(pid_file)
        if pid is None:
            with open(pid_file, encoding='utf-8', errors='replace') as f:
                pid = int((f.read().split() or ['0'])[0])
    except (OSError, ValueError):
        return False
    return recorded_process_alive(pid, written, alive)


# A server started on Windows by a command that is run with a time limit dies with that command: the engine's run()
# puts a timed command in a job that ends everything it started when it returns (KILL_ON_JOB_CLOSE), and "cx host up
# <host> --project=..." - the Start button of the hosts page - runs a server's start command that way (2026-11-18: a
# server came up and was gone a second later). Breaking away from the job does not help: for a direct child the
# engine's job refuses it, and from a cx command it "succeeds" out of the launcher's inner job only. So the system
# itself starts the process (Win32_Process.Create): it belongs to no job of the caller. Such a process gets the user's
# own environment (what Windows keeps for the account), not the caller's - a server does not inherit the keys of the
# session that asked for it - and no stream of the caller: it writes its own log, or shows its own console window.

def start_by_system(line, cwd='', window=False, timeout=60):
    """Windows: start a command line as a process of its own, by the system, outside every job of this process ->
    (its process number, '') or (0, why not). window: a console window of its own on the desktop of this session
    (False: no window at all). The line travels in a variable: no quoting of PowerShell touches it."""
    import subprocess
    if os.name != 'nt':
        return 0, 'Windows only'
    script = ('$s = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]%d }; '
              '$a = @{ CommandLine = $env:CMETA_START_LINE; ProcessStartupInformation = $s }; '
              'if ($env:CMETA_START_DIR) { $a.CurrentDirectory = $env:CMETA_START_DIR }; '
              '$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a; '
              "if ($r.ReturnValue -ne 0) { Write-Output ('failed ' + $r.ReturnValue); exit 1 }; "
              "Write-Output ('started ' + $r.ProcessId)") % (1 if window else 0)       # SW_SHOWNORMAL | SW_HIDE
    env = dict(os.environ, CMETA_START_LINE=str(line), CMETA_START_DIR=str(cwd or ''))
    try:
        r = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 0, 'PowerShell could not ask the system: %s' % e
    words = r.stdout.decode('utf-8', 'replace').split()
    if r.returncode == 0 and len(words) >= 2 and words[-2] == 'started' and words[-1].isdigit():
        return int(words[-1]), ''
    said = (r.stdout + b' ' + r.stderr).decode('utf-8', 'replace').strip()
    # Win32_Process.Create's own codes: 2 access denied, 3 insufficient privilege, 8 unknown failure, 9 path not found
    return 0, 'Win32_Process.Create did not start it: %s' % (' '.join(said.split())[-300:] or 'no answer')


# The file cache: the folders outside the cache entries that keep large downloads and clones (the keys file_cache and
# hf.cache of config::task - one place, or several separated as PATH is, the first one first). The rule (2026-11-17:
# a model was downloaded a second time to another drive while the USB drive of the cache was away, and nothing said so):
#   - a place that is there is used; one whose folder is missing where its parent folder is there is made - its last
#     folder only, so that a path of a drive that is away never becomes a folder of the machine's own disk;
#   - a place that is away (its drive is not connected, its parent folder does not exist, it cannot be made) is passed
#     over for the next one of the list, and the run says so in one line;
#   - what is asked for (a model, a clone) is taken from the place that has it already, whichever it is, before a new
#     copy is made in the first one;
#   - no place of the list is there: the run stops and says what to do - never a silent download somewhere else.
# A drive that is there but does not answer yet (Windows: "the device is not ready", after a standby) is given a
# moment; a drive letter that does not exist is not waited for.
FILE_CACHE_WAIT = 3.0                 # seconds
FILE_CACHE_NOT_READY = (21, 31, 55, 1167)      # Windows: not ready, not functioning, no longer available, not connected
_FILE_CACHE_SAID = set()              # the lines said already in this process (a run asks for the cache several times)


def file_cache_place(place):
    """A place of the file cache now: ('there', '') | ('to make', '') - its last folder is missing, its parent is
    there | ('not ready', why) - its drive is there but does not answer | ('away', why)."""
    if os.path.isdir(place):
        return 'there', ''

    full = os.path.abspath(place)
    drive = os.path.splitdrive(full)[0]
    if drive:
        try:
            os.stat(drive + os.sep)
        except OSError as e:
            name = 'the drive %s' % drive if len(drive) == 2 else drive
            if getattr(e, 'winerror', None) in FILE_CACHE_NOT_READY:
                return 'not ready', '%s does not answer' % name
            return 'away', '%s is not connected' % name

    if os.path.exists(full):
        return 'away', 'it is a file, not a folder'
    parent = os.path.dirname(full)
    if not os.path.isdir(parent):
        return 'away', 'its folder %s does not exist' % parent
    return 'to make', ''


def file_cache_folder(places, sub_folder='', key='file_cache', con=False, space='', wait=FILE_CACHE_WAIT):
    """The folder of the file cache to use now, by the rule above.

    places: the value of the config key (one place, or several separated as PATH is); sub_folder: what the caller
    keeps there (get-hf-model/<repository>) - a place that has it already is taken first; key: the key of
    config::task the places come from, for the messages; con: say on the console that a place was passed over.

    Returns {'return': 0, 'path': the folder (made when its last folder was missing), 'away': {place: why},
    'note': the line about a place passed over, or ''} - 'path' is '' when no place is given - or
    {'return': 1, 'error': ..., 'away': ...} when no place of the list can be used."""
    listed = [p.strip() for p in str(places or '').split(os.pathsep) if p.strip()]
    if not listed:
        return {'return': 0, 'path': '', 'away': {}, 'note': ''}

    states, away = {}, {}
    deadline = time.monotonic() + wait
    for place in listed:
        state, why = file_cache_place(place)
        while state == 'not ready' and time.monotonic() < deadline:
            time.sleep(0.25)
            state, why = file_cache_place(place)
        states[place] = state
        if why:
            away[place] = why

    # what is asked for is taken where it is already; else the first place that is there or can be made
    usable = [p for p in listed if p not in away]
    having = [p for p in usable if sub_folder and os.path.isdir(os.path.join(p, sub_folder))]
    path = ''
    for place in having + [p for p in usable if p not in having]:
        if states[place] == 'to make':
            try:
                os.mkdir(place)
            except OSError as e:
                away[place] = 'it cannot be made (%s)' % (e.strerror or e)
                continue
        path = place
        break

    change = 'cx config set task "--meta.%s=<a folder>%s<another folder>"' % (key, os.pathsep)
    if not path:
        if len(listed) == 1:
            text = 'the file cache %s is not available: %s. Connect its drive, or name a second place for such a ' \
                   'day (%s)' % (listed[0], away[listed[0]], change)
        else:
            text = 'no place of the file cache is available: %s. Connect one of the drives, or change the key %s ' \
                   'of the task config (%s)' % ('; '.join('%s - %s' % (p, away[p]) for p in listed), key, change)
        return {'return': 1, 'error': text, 'away': away}

    note = ''
    before = [p for p in listed[:listed.index(path)] if p in away]
    if before:
        note = 'the file cache %s is not available (%s): using %s' % (before[0], away[before[0]], path)
        if con and note not in _FILE_CACHE_SAID:
            _FILE_CACHE_SAID.add(note)
            print('%sWARNING: %s' % (space, note))
    return {'return': 0, 'path': path, 'away': away, 'note': note}


# The Intel GPU of a Linux machine, from sysfs (no lspci, no root). What a task asks before it sets up Intel's GPU
# compute runtime (tool/intel-gpu-runtime), which only such a machine can use. In WSL2 the GPU is behind /dev/dxg
# and is not on this bus.
def intel_gpu_on_pci(sys_pci = '/sys/bus/pci/devices'):
    """Whether an Intel display controller (vendor 0x8086, class 0x03xxxx) is on the PCI bus."""
    for d in glob.glob(os.path.join(sys_pci, '*')):
        try:
            with open(os.path.join(d, 'vendor')) as f:
                vendor = f.read().strip().lower()
            with open(os.path.join(d, 'class')) as f:
                cls = f.read().strip().lower()
        except OSError:
            continue
        if vendor == '0x8086' and cls.startswith('0x03'):
            return True
    return False


# The compute targets are artifacts of the graph (2026-11-27, the user: targets by query, no names hard-wired in shared
# code): task::target--<name> in any repository - a private backend is a target of a private repository - each with what
# it is in its _desc.yaml: `support` (its kind, the OSes, device_os when it is another device), `probe` and `auto`
# (task/detect-targets), `backends` (the backend of a tool that it selects). Shared code asks for them here and reads
# those facts. A target's name stays in code only where an adaptor chooses among what ITS tool or library supports (the
# wheel index of a CUDA version, a build flag of one backend, a vendor's own check).
TARGET_PREFIX = 'target--'


def targets(cm):
    """
    The compute targets this call sees: {name: its _desc.yaml} of every task::target--<name>, from all the repositories
    plugged in (task/target/README.tech.md says how one is added). A description that cannot be read is an empty one.
    """
    r = cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'find', 'arg1': TARGET_PREFIX + '*',
                   'load_files': ['_desc'], 'con': False})
    out = {}
    if not isinstance(r, dict) or r.get('return', 1) > 0:
        return out
    for a in r.get('artifacts') or []:
        alias = (a.get('cmeta_ref_parts') or {}).get('artifact_alias') or ''
        if alias.startswith(TARGET_PREFIX):
            out[alias[len(TARGET_PREFIX):]] = ((a.get('loaded_files') or {}).get('_desc') or {}).get('data') or {}
    return out


def instance_compute(found, compute, kind):
    """
    The compute overlay that an instance of this kind (docker, podman, wsl: --on=<kind>) is made with for the targets
    of a request: the first of them that says it needs its device given to such an instance - `instance_overlay:
    [docker, podman, wsl]` in the target's _desc.yaml, the template's overlay of the target's name (its image, its
    run flags). No such target: 'cpu'. compute: a list, or the text of a command line (names separated by commas).
    found: what targets() gave.
    """
    names = [str(c).strip() for c in (compute if isinstance(compute, (list, tuple)) else str(compute or '').split(','))
             if str(c).strip()]
    return next((c for c in names if kind in ((found.get(c) or {}).get('instance_overlay') or [])), 'cpu')


def targets_on_device(found, compute, device_os):
    """
    Whether one of the targets of a request is another device of this OS, driven from this machine (`support.device_os`
    of the target: android, ios). found: what targets() gave.
    """
    return any(((found.get(c) or {}).get('support') or {}).get('device_os') == device_os for c in compute or [])


def built_like(found, compute):
    """
    The targets a compiler is chosen for: each target of a request as its programs are built. A target whose programs
    are built like another target's says so (`built_like: <target>` in its _desc.yaml: the programs of a DSP of an
    Android device are Android programs that call the DSP) and counts as that target; a chain is followed, a name met
    again ends it. The order is kept, each name once. compute: a list, or the text of a command line (names separated
    by commas). found: what targets() gave.
    """
    names = [str(c).strip() for c in (compute if isinstance(compute, (list, tuple)) else str(compute or '').split(','))
             if str(c).strip()]
    out = []
    for c in names:
        seen = [c]
        while True:
            like = str((found.get(c) or {}).get('built_like') or '').strip()
            if not like or like in seen:
                break
            seen.append(like)
            c = like
        if c not in out:
            out.append(c)
    return out


# The AI harnesses are artifacts of the graph (2026-11-25, the user: selectors from the graph, never a table in code):
# a task that runs one carries the tag ai-harness and declares it in the block "harness" of its _desc.yaml. The task
# category's command "harnesses" (cx task harnesses) finds them in every plugged repository; run-ai, ai.gateway,
# ai-account-status and the pages that offer a harness ask it (task/run-ai/README.md, "Harnesses as artifacts").
HARNESS_TAG = 'ai-harness'
HARNESS_BLOCK = 'harness'
HARNESS_TAKES = ('yes', 'long_prompt_file', 'gateway', 'main_screen', 'output_file')


def harness_declarations(found):
    """
    The harnesses the graph declares. found: [(the task's alias,UID, the "harness" block of its _desc.yaml)] of the
    tasks tagged ai-harness (a task without a block, or with no name in it, is left out).
    -> {'list': [decl] sorted by (sort, name), 'index': {<every name and other name>: decl},
        'conflicts': {<a name two tasks declare>: [their tasks]}} - a name in conflict is resolved by neither;
    decl = {name, also, title, task, tool, sort, takes, read_only, cache_ttl_minutes, declared} - takes, read_only and
    cache_ttl_minutes are None where the block does not say (the caller's fallback then); declared is the block as it
    is, for the facts a caller reads by their own key (wires, login_pass_through, resume, ...).
    """
    decls = []
    for cref, block in found or []:
        if not isinstance(block, dict) or not str(block.get('name') or '').strip():
            continue
        name = str(block['name']).strip().lower()
        also = [str(x).strip().lower() for x in (block.get('also') or []) if str(x).strip() and str(x).strip().lower() != name]
        try:
            sort = float(block.get('sort', 1000))
        except (TypeError, ValueError):
            sort = 1000.0
        decls.append({'name': name, 'also': also, 'title': str(block.get('title') or '').strip(), 'task': str(cref),
                      'tool': str(block.get('tool') or name).strip(), 'sort': sort,
                      # (an unquoted yes in YAML is True: the one word of HARNESS_TAKES it can be)
                      'takes': ['yes' if x is True else str(x) for x in block['takes']] if isinstance(block.get('takes'), list) else None,
                      'read_only': [str(x) for x in block['read_only']] if isinstance(block.get('read_only'), list) else None,
                      'cache_ttl_minutes': block.get('cache_ttl_minutes'),
                      'declared': dict(block)})
    decls.sort(key = lambda d: (d['sort'], d['name'], d['task']))
    claims = {}
    for d in decls:
        for n in [d['name']] + d['also']:
            if d not in claims.setdefault(n, []):
                claims[n].append(d)
    return {'list': decls,
            'index': {n: ds[0] for n, ds in claims.items() if len(ds) == 1},
            'conflicts': {n: [d['task'] for d in ds] for n, ds in claims.items() if len(ds) > 1}}


def harness_fact(harnesses, harness, key, fallback = None):
    """
    A fact a harness declares (a key of its "harness" block: wires, login_pass_through, resume, ...), from the answer
    of "cx task harnesses" (or harness_declarations); fallback(harness) - a caller's table of before - when the harness
    or the key is not declared.
    """
    d = ((harnesses or {}).get('index') or {}).get(str(harness or '').strip().lower())
    if d is not None and key in (d.get('declared') or {}):
        return d['declared'][key]
    return fallback(harness) if callable(fallback) else fallback


def harness_takes(harnesses, harness, word, fallback = ()):
    """Whether the task of a harness takes a word (HARNESS_TAKES): what it declares, else harness in fallback."""
    d = ((harnesses or {}).get('index') or {}).get(str(harness or '').strip().lower())
    if d is not None and d.get('takes') is not None:
        return word in d['takes']
    return str(harness or '').strip().lower() in tuple(fallback or ())


###################################################################################################
# What a file keeps of an environment (2026-12-15)
#
# The task engine writes its context and its results into files: a cache entry (cmeta-task-cached-ctx.json and
# cmeta-task-cached-result.json), the folder of --save and --save_here (cmeta-task-saved-*.json), the build folder of a
# program (_repro_ctx_*.json), a reproduction folder (repro/<stamp>/). A context holds the environment of the process -
# the host task's os_env, the cur_env of every command - with whatever was in it: the key of an AI gateway a session
# runs through, a token that "cx secret run" gave the process. A cache repository is copied by backups and syncs.
# The rule, in this one place, for every writer:
#
#   - The NAMES of the variables are kept. A variable that is left out is REMOVED from its block, and the file says so
#     in its record ENV_LEFT_OUT: {<path of the block>: {<name>: <the length of its value>}}. Nothing stands in the
#     place of a value: a kept context is merged back into a running one (a program's build, _repro_ctx_compile.json)
#     and a kept result gives its variables to the next commands - a text left there would become a command's
#     environment, in this code and in every older one that reads the file.
#   - A VALUE is kept only where something reads it back, and never when the variable carries a secret:
#       a copy of a whole environment (ENV_WHOLE) keeps no value - nothing reads one back; the one exception is the
#       os_env of a file whose content is used again (a cached result, the compile context of a program's build:
#       keep_os_env), which keeps the values that carry no secret, as the reuse always had them;
#       the variables a task, a tool or a caller sets (ENV_SET; a key that starts with env_ or ends with _env) keep
#       their values - a reused result hands them to the next command - unless the variable carries a secret;
#       what was handed over as secrets (ENV_SECRETS) keeps no value.
#   - A variable CARRIES A SECRET when (carries_secret, in this order):
#       the secret category or a gateway put it into the environment - they say so by name: the lists of names in the
#       variables ENV_MARKS, which travel with the environment to every process below;
#       the machine names it (the key secret_variables of config::task: names or wildcards);
#       its value says it (SECRET_VALUES: a URL with a password or a token inside, a credential among the parameters
#       of a URL or of a connection string, an authorization header, a private key);
#       its name says so (SECRET_NAMES, SECRET_WORDS, SECRET_PARTS, SECRET_ENDS, SECRET_LAST) and it is no false
#       friend: a name of NOT_SECRET or of the key not_secret_variables of config::task, a name that ends with a
#       word for a place (NOT_SECRET_LAST: ..._PATH, ..._FILE, ..._DIR), a switch (its value is yes or no).
#     An empty value carries nothing and stays: a variable that a run blanked on purpose is blank at the reuse too.
#   - A key that holds a credential by its very name (SECRET_KEYS: apiKey) is left out wherever it stands.
#   - A word of a command line that sets such a variable (--env.<NAME>=<value>, kept in a context as the words of
#     the command) keeps its name, and LEFT_OUT in the place of its value: words are a text for people, never an
#     environment.
#
# The reusing process gets a variable that was left out from its own environment, when it has one: a token is never
# taken from a cache.

ENV_LEFT_OUT = '_env_left_out'              # the record of a file: {<path of a block>: {<variable>: <length of its value>}}
LEFT_OUT = '<left out: {n} character{s}>'   # in the place of a value in a TEXT (a word of a command line), never in a block
LEFT_OUT_RE = re.compile(r'<left out: \d+ characters?>')

# The names of the variables that carry a secret, said by who put them into the environment (a list with commas):
# "cx secret run" for the variables of its command (the secret category's SECRET_VARS), a gateway run for the
# gateway's (GATEWAY_VARS above)
SECRET_VARS = 'CMETA_SECRET_VARS'
ENV_MARKS = (SECRET_VARS, GATEWAY_VARS)

# The keys of a context or a result that hold variables (a dict <name>: <value>)
ENV_WHOLE = ('os_env', 'cur_env', 'collected_env_before', 'collected_env_after', 'os_environ')   # a copy of a whole environment
ENV_SECRETS = ('secrets', 'env_secrets')                                            # handed over as secrets
ENV_SET = ('env', 'envs', 'genv', 'environ', 'environment', 'headers', 'request_headers', 'tool_caches')
                                                    # set by a task, a tool, a caller (and env_<...>, <...>_env, <...>_envs)

# A key that holds a credential by its very name, wherever it stands (the key of a gateway among OpenCode's providers)
SECRET_KEYS = ('apiKey',)

# A name says that its variable carries a secret (names are compared in upper case; a part is what stands between
# "_", "-", "." and the ends of the name, without the digits at its end):
SECRET_NAMES = ('SSHPASS', 'OPENCODE_CONFIG_CONTENT')            # these very names (the second holds a gateway's key)
SECRET_WORDS = ('SECRET', 'PASSWORD', 'PASSWD', 'PASSPHRASE', 'PASSCODE', 'CREDENTIAL', 'COOKIE', 'BEARER',
                'SIGNATURE', 'AUTHORIZATION', 'WEBHOOK', 'CONNECTION_STRING', 'CONNECTIONSTRING')   # anywhere in the name
SECRET_PARTS = ('KEYS', 'PAT', 'DSN', 'PASS', 'PWD', 'PSK', 'JWT', 'PRIVATE')   # a whole part: GITHUB_PAT, MYSQL_PWD, DB_PASS
SECRET_ENDS = ('KEY', 'TOKEN', 'AUTH', 'SESSID', 'SESSIONID')    # a part, or the end of one: API_KEY, APIKEY, TS_AUTHKEY,
                                                                 # GH_TOKEN, ACCESSTOKEN, OAUTH, PHPSESSID
SECRET_LAST = ('SESSION', 'HEADERS')    # the last part alone: MYAPP_SESSION holds a session (..._SESSION_ID,
                                        # ..._SESSION_DIR, XDG_SESSION_TYPE name one), ..._HEADERS the headers of a
                                        # request, an authorization among them

# ... and the false friends that stay (names or wildcards): the working directory, the sockets and terminals of ssh
# and gpg, the sessions of a desktop and a terminal, the lists of names themselves. Names that the words above do not
# catch need no line here (OLDPWD, GPG_TTY, XAUTHORITY, SESSIONNAME, KEYBOARD_LAYOUT, TOKENIZERS_PARALLELISM,
# GIT_ASKPASS, MAX_TOKENS: the tests name them).
NOT_SECRET = ('PWD', 'SSH_AUTH_SOCK', 'DESKTOP_SESSION', 'WT_SESSION', 'SECURITYSESSIONID', 'CMETA_TEST_SESSION',
              'CMETA_SECRET_VARS',
              # the name of a setting of git (its value: GIT_CONFIG_VALUE_<n>), a public key, the file with the
              # credentials of an application, and settings of tools whose names hold one of the words
              'GIT_CONFIG_KEY_*', '*PUBLIC_KEY', '*PUBKEY', 'GOOGLE_APPLICATION_CREDENTIALS', 'LESSKEY',
              'CIBW_ENVIRONMENT_PASS_*', 'APT_KEY_DONT_WARN_ON_DANGEROUS_USAGE', 'CLAUDE_CODE_API_KEY_HELPER_TTL_MS')

# ... a name that ends with a word for a place or for a setting holds where the thing is or how it is used, not the
# thing (SSH_KEY_PATH, HF_TOKEN_PATH, ..._CREDENTIALS_FILE, ..._SESSION_DIR, ..._KEY_PREFIX, ..._AUTH_MODE), and a
# switch holds yes or no (HF_HUB_DISABLE_IMPLICIT_TOKEN=1)
NOT_SECRET_LAST = ('PATH', 'FILE', 'DIR', 'FOLDER', 'HOME', 'PREFIX', 'PORT', 'ALIAS', 'MODE', 'TYPE', 'TTL', 'TIMEOUT')
SWITCH_VALUES = ('0', '1', 'true', 'false', 'yes', 'no', 'on', 'off')

# A value says it: a URL with a password inside (scheme://user:password@host, the password may be empty) or with a
# long text alone before the @ (a token), a credential among the parameters of a URL (?sig=..., &access_token=...,
# &<a provider's>-signature=...: the word, or a name that ends with it after "_" or "-"; a long
# value of ?key=, ?auth=, ?code= - a short one is a word: &key=map) or of a connection string (AccountKey=...;
# Password=...), an authorization header, a private key. Each of them starts at a
# fixed text and reads on once: the time grows with the length of a value and no faster, however long the value is.
SECRET_VALUES = (re.compile(r'://[^/\s:@]*:[^/\s@]*@'),
                 re.compile(r'://[^/\s:@]{16,}@'),
                 re.compile(r'[?&](?:[A-Za-z0-9_\-]*[_\-])?(?:password|passwd|pwd|secret|token|apikey|api_key|sig|signature)'
                            r'=[^&\s]', re.I),
                 re.compile(r'[?&](?:key|auth|code)=[^&\s]{16,}', re.I),
                 re.compile(r'(?<![A-Za-z0-9_])(?:accountkey|sharedaccesskey|sharedaccesssignature|password|pwd)\s*=\s*[^;\s]', re.I),
                 re.compile(r'(?<![A-Za-z0-9_])(?:authorization|x-api-key)\s*:\s*\S', re.I),
                 re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY'))


def env_block(key):
    """What the dict under this key of a context or a result holds: 'whole' (a copy of a whole environment),
    'secrets' (variables handed over as secrets), 'set' (variables a task, a tool or a caller sets), or '' (no
    variables)."""
    if not isinstance(key, str):
        return ''
    key = key.lower()
    if key in ENV_WHOLE:
        return 'whole'
    if key in ENV_SECRETS:
        return 'secrets'
    if key in ENV_SET or key.startswith('env_') or key.endswith(('_env', '_envs')):
        return 'set'
    return ''


def env_names(names):
    """Names of variables (or wildcards) as a list in upper case, from a list or from a text with commas, semicolons
    or spaces (a key of a config, a list variable of the environment)."""
    if isinstance(names, str):
        names = re.split(r'[,;\s]+', names)
    elif not isinstance(names, (list, tuple, set, frozenset)):
        names = ()                      # a key of a config that holds something else (true, a number): no names
    return [str(n).strip().upper() for n in names if isinstance(n, str) and n.strip()]


def env_marked(env):
    """The names that an environment itself says carry a secret: the lists of names in its variables ENV_MARKS."""
    names = set()
    if isinstance(env, dict) or hasattr(env, 'get'):
        for mark in ENV_MARKS:
            value = env.get(mark)
            if isinstance(value, str):
                names.update(env_names(value))
    return names


def carries_secret(name, value = None, marked = (), secret = (), not_secret = ()):
    """
    Why the variable `name` carries a secret, or '' when nothing says so: 'marked' (the secret category or a gateway
    put it into the environment: `marked`, the names of ENV_MARKS), 'configured' (the machine names it: `secret`),
    'value' (its value says it: SECRET_VALUES), 'name' (its name says so and it is no false friend: NOT_SECRET and
    `not_secret`, a name that ends with a word for a place, a switch). Names are compared in upper case, a "+" in
    front (the engine's word for "put in front of the variable") is not part of a name; `secret` and `not_secret`
    take wildcards.
    """
    import fnmatch

    n = str(name or '').strip().strip('+').upper()
    if not n:
        return ''
    if n in marked:
        return 'marked'
    if any(fnmatch.fnmatchcase(n, p) for p in secret):
        return 'configured'
    if isinstance(value, str) and value and any(p.search(value) for p in SECRET_VALUES):
        return 'value'
    if any(fnmatch.fnmatchcase(n, p) for p in tuple(not_secret) + NOT_SECRET):
        return ''
    if isinstance(value, str) and value.strip().lower() in SWITCH_VALUES:
        return ''
    parts = [part.rstrip('0123456789') for part in re.split(r'[^A-Z0-9]+', n)]
    parts = [part for part in parts if part]
    if n in SECRET_NAMES:
        return 'name'
    if parts and parts[-1] in NOT_SECRET_LAST:
        return ''
    if any(w in n for w in SECRET_WORDS):
        return 'name'
    if any(part in SECRET_PARTS or part.endswith(SECRET_ENDS) for part in parts) or (parts and parts[-1] in SECRET_LAST):
        return 'name'
    return ''


def env_rule(ctx = None, cm = None, environ = None):
    """
    What a run knows about the variables that carry a secret, for kept(): {'marked': the names the environment of
    this process and the host task's copy of it mark (ENV_MARKS), 'secret' and 'not_secret': the machine's own words -
    the keys secret_variables and not_secret_variables of config::task, which the task init reads into global.init
    (--use.init.secret_variables=<names> for one run); a run that had no init asks the config category (`cm`)}.
    """
    marked = env_marked(os.environ if environ is None else environ)
    found = ((ctx.get('tasks') or {}).get('global') or {}) if isinstance(ctx, dict) else {}
    host = found.get('host') if isinstance(found.get('host'), dict) else {}
    marked |= env_marked(host.get('os_env'))

    config = found.get('init') if isinstance(found.get('init'), dict) else None
    unread = ''
    if config is None and cm is not None:
        try:
            r = cm.access({'category': 'config,cc6bfe174be847ed', 'command': 'get', 'arg1': 'task', 'con': False})
            config = r.get('config_cmeta') if r.get('return', 1) == 0 else None
            if r.get('return', 1) not in (0, 16):       # 16: there is no such config - it names nothing
                unread = str(r.get('error') or 'an error')
        except Exception as e:
            config = None               # a config that cannot be read names nothing: the run goes on
            unread = type(e).__name__

    config = config if isinstance(config, dict) else {}
    rule = {'marked': marked, 'secret': env_names(config.get('secret_variables')),
            'not_secret': env_names(config.get('not_secret_variables'))}
    if unread:
        rule['config_unread'] = unread          # for who can say it (cx task clean-env)
    return rule


def left_out(value):
    """What stands for a value in a text: that it was left out, and how long it was."""
    n = len(str(value))
    return LEFT_OUT.format(n = n, s = '' if n == 1 else 's')


def kept_words(words, rule = None):
    """
    The words of a command line as a file keeps them, and what was left out ({<name>: <length>}): a word that gives a
    variable its value - --env.<NAME>=<value>, --use.<key>.env.<NAME>=<value>, --secrets.<NAME>=<value> - keeps its
    name and gets LEFT_OUT for a value that the rule does not keep. The words after "--" are another program's and
    stay as they are, as does everything that is not a text.
    """
    rule = rule or {}
    out, left = [], {}
    for i, word in enumerate(words):
        if word == '--':
            out.extend(words[i:])
            break
        if isinstance(word, str) and '=' in word:
            key, value = word.split('=', 1)
            # a key as the engine's command line reads it: "+" and "," at its end say "one more item" and "a list",
            # a "-" in its first part is a "_", and a variable may stand in a group (--env.linux.<NAME>=...)
            bare = key.lstrip('-')
            bare = bare[:-1] if bare.endswith('+') else bare
            bare = bare[:-1] if bare.endswith(',') else bare
            parts = bare.split('.')
            kinds = [env_block(p.replace('-', '_') if j == 0 else p) for j, p in enumerate(parts[:-1])]
            kind = ([k for k in kinds if k] or [''])[0]
            if kind and value and not LEFT_OUT_RE.fullmatch(value):
                name = parts[-1].strip('+')
                if kind == 'secrets' or carries_secret(name, value, rule.get('marked') or (), rule.get('secret') or (),
                                                       rule.get('not_secret') or ()):
                    left[name] = len(value)
                    word = key + '=' + left_out(value)
        out.append(word)
    return out, left


# A word of a command line inside a text: a whole word in quotes ('--<key>=<value>', as a shell is given a value
# with a space: its value ends at the quote that ends the word, whatever stands inside), or -<key>=<value> /
# --<key>=<value> after a space, a quote or the start of the text, whose value may stand in quotes. A value that
# says "left out" already is one value: a text is cleaned once.
WORD_IN_TEXT = re.compile(r'(?P<q>["\'])(?P<qk>-{1,2}[A-Za-z0-9_.+,\-]+=)(?P<qv>.*?)(?P=q)(?=\s|$)'
                          r'|(?<![^\s"\'`(])(?P<k>-{1,2}[A-Za-z0-9_.+,\-]+=)'
                          r'(?P<v>(?:<left out: \d+ characters?>|"(?:[^"\\]|\\.)*"|\'[^\']*\'|[^\s"\'`])+)', re.M)


def kept_text(text, rule = None):
    """
    A text that holds the words of a command line - the line of a delegated run, the README of a reproduction
    folder - as a file keeps it: (the text, what was left out as {<name>: <length>}). Each word that gives a
    variable its value is judged as kept_words() judges it; the rest of the text is not touched.
    """
    left = {}

    def one(m):
        q = m.group('q') or ''
        key, value = (m.group('qk'), m.group('qv')) if q else (m.group('k'), m.group('v'))
        bare = value[1:-1] if not q and len(value) > 1 and value[0] == value[-1] and value[0] in '"\'' else value
        words, gone = kept_words([key + bare], rule)
        if not gone:
            return m.group(0)
        left.update(gone)
        return q + words[0] + q

    return (WORD_IN_TEXT.sub(one, text), left) if isinstance(text, str) else (text, left)


def kept(data, rule = None, keep_os_env = False, why = None):
    """
    A context or a result as a file keeps it (the rule above): (the copy, what was left out as {<path of a block>:
    {<variable>: <the length of its value>}}). `data` itself is not changed - the run goes on with every value: dicts
    and lists are copied on the way down, everything else is the same object. `rule` is what env_rule() gives; the
    names that a whole environment inside `data` marks itself (ENV_MARKS) count for all of `data`. `keep_os_env`: the
    file's os_env is read back (a cached result, the compile context of a program's build) and keeps the values that
    carry no secret. A record ENV_LEFT_OUT that `data` holds already (a result read from a file) is kept as it is.
    `why` (a dict) is filled with the reason for each variable: {<variable>: 'whole' (a copy of a whole environment),
    'secrets' (handed over as a secret), or what carries_secret() says}.
    """
    rule = rule or {}
    marked = set(rule.get('marked') or ())
    secret = tuple(rule.get('secret') or ())
    not_secret = tuple(rule.get('not_secret') or ())

    # the names that the whole environments of this data mark themselves (each dict and list is looked at once)
    todo, looked = [data], set()
    while todo:
        x = todo.pop()
        if id(x) in looked:
            continue
        looked.add(id(x))
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, dict) and env_block(k) == 'whole':
                    marked |= env_marked(v)
                if isinstance(v, (dict, list, tuple)) and k != ENV_LEFT_OUT:
                    todo.append(v)
        elif isinstance(x, (list, tuple)):
            todo.extend(v for v in x if isinstance(v, (dict, list, tuple)))

    words_rule = {'marked': marked, 'secret': secret, 'not_secret': not_secret}
    left = {}
    said = why

    def plain(value):
        return value is None or isinstance(value, (str, int, float, bytes, bytearray))

    def as_text(value):
        if isinstance(value, (bytes, bytearray)):
            return bytes(value).decode('utf-8', 'replace')
        return '' if value is None else str(value)

    def judge(name, text, kind, key, switch = False):
        """Why the variable `name` with the value `text` is left out of a block of this kind, or ''."""
        if kind == 'whole' and not (keep_os_env and key == 'os_env'):
            # no value of such a copy is kept: why a variable would carry a secret is asked only for who asks (why)
            return (carries_secret(name, text, marked, secret, not_secret) if said is not None else '') or 'whole'
        if not text:
            return ''                   # an empty value carries nothing: a variable blanked on purpose stays blank
        if kind == 'secrets':
            return '' if switch else 'secrets'
        return carries_secret(name, text, marked, secret, not_secret)

    def items(env, path, kind, key):
        """Variables as a list of texts NAME=value (the way the file of a container names them): each is judged as
        a variable of a block; a text without "=" is a name alone and stays, as does everything that is no text."""
        out, gone = [], {}
        for n, item in enumerate(env):
            if isinstance(item, str) and '=' in item:
                name, text = item.split('=', 1)
                reason = judge(name, text, kind, key)
                if reason:
                    gone[name] = len(text)
                    if said is not None and said.get(name, 'whole') == 'whole':
                        said[name] = reason
                else:
                    out.append(item)
            else:
                out.append(walk(item, f'{path}/{n}'))
        if gone:
            left.setdefault(path, {}).update(gone)
        return out

    def block(env, path, kind, key):
        out, gone = {}, {}
        for name, value in env.items():
            several = isinstance(value, (list, tuple)) and all(plain(v) for v in value)
            if isinstance(name, str) and not (plain(value) or several):
                # a structure under a name. One that a secret would stand under is left out whole (a variable
                # given as {value: ...}; anything handed over as a secret); another is variables in a group (per
                # system ...) or no variable at all
                if value and (kind == 'secrets' or carries_secret(name, None, marked, secret, not_secret)):
                    gone[name] = len(str(value))
                    if said is not None and said.get(name, 'whole') == 'whole':
                        said[name] = 'secrets' if kind == 'secrets' else carries_secret(name, None, marked, secret, not_secret)
                elif isinstance(value, dict):
                    out[name] = block(value, f'{path}/{name}', kind, key)
                else:
                    out[name] = walk(value, f'{path}/{name}')
                continue
            if not isinstance(name, str):
                out[name] = walk(value, f'{path}/{name}')
                continue
            text = os.pathsep.join(as_text(v) for v in value) if several else as_text(value)
            reason = judge(name, text, kind, key, isinstance(value, bool))
            if reason:
                gone[name] = len(text)
                if said is not None and said.get(name, 'whole') == 'whole':
                    said[name] = reason
            else:
                out[name] = value
        if gone:
            left.setdefault(path, {}).update(gone)
        return out

    inside = set()          # the dicts and lists on the way down: data that holds itself cannot be written anyway

    def walk(x, path):
        if isinstance(x, (dict, list, tuple)):
            if id(x) in inside:
                raise ValueError('Circular reference detected')
            inside.add(id(x))
            try:
                return walk_in(x, path)
            finally:
                inside.discard(id(x))
        return x

    def walk_in(x, path):
        if isinstance(x, dict):
            out = {}
            for k, v in x.items():
                p = f'{path}/{k}' if path else str(k)
                kind = env_block(k) if isinstance(v, dict) else ''
                if k == ENV_LEFT_OUT:
                    # a record of before (a result read from a file): names and lengths, nothing else
                    out[k] = {str(b): {str(n): (c if isinstance(c, int) and not isinstance(c, bool) else 0) for n, c in names.items()}
                              for b, names in v.items() if isinstance(names, dict)} if isinstance(v, dict) else {}
                elif kind:
                    out[k] = block(v, p, kind, k)
                elif isinstance(v, (list, tuple)) and env_block(k) and any(isinstance(i, str) and '=' in i for i in v):
                    out[k] = items(v, p, env_block(k), k)
                elif k in SECRET_KEYS and isinstance(v, (str, bytes, bytearray)) and v:
                    left.setdefault(path or '.', {})[k] = len(v)
                    if said is not None:
                        said[k] = 'key'
                elif k in ('on', 'run_on') and isinstance(v, dict) and isinstance(v.get('words'), str):
                    text, gone = kept_text(v['words'], words_rule)      # the line of a run delegated with --on
                    out[k] = {kk: (text if kk == 'words' else walk(vv, f'{p}/{kk}')) for kk, vv in v.items()}
                    if gone:
                        left.setdefault(f'{p}/words', {}).update(gone)
                        if said is not None:
                            said.update({name: 'word' for name in gone if said.get(name, 'whole') == 'whole'})
                elif k in ('cli', '_cli') and isinstance(v, dict) and isinstance(v.get('cmd'), list):
                    words, gone = kept_words(v['cmd'], words_rule)
                    out[k] = {kk: (words if kk == 'cmd' else walk(vv, f'{p}/{kk}')) for kk, vv in v.items()}
                    if gone:
                        left.setdefault(f'{p}/cmd', {}).update(gone)
                        if said is not None:
                            said.update({name: 'word' for name in gone if said.get(name, 'whole') == 'whole'})
                else:
                    out[k] = walk(v, p)
            return out
        if isinstance(x, (list, tuple)):
            return [walk(v, f'{path}/{i}' if path else str(i)) for i, v in enumerate(x)]
        return x

    return walk(data, ''), left


def for_file(data, rule = None, keep_os_env = False, record = True, why = None):
    """
    What a writer hands to its file in the place of a context or a result: the copy of kept(), with what was left out
    in its record ENV_LEFT_OUT (beside what a record already there says). `record = False` for a file whose keys are
    the parameters of a request (it is given to a command again: a key more would be a parameter more). Returns (the
    copy, what was left out now).
    """
    copy_, left = kept(data, rule, keep_os_env, why)
    if record and isinstance(copy_, dict):
        before = copy_.get(ENV_LEFT_OUT)
        merged = {str(p): dict(names) for p, names in before.items() if isinstance(names, dict)} if isinstance(before, dict) else {}
        for p, names in left.items():
            merged.setdefault(p, {}).update(names)
        if merged:
            copy_[ENV_LEFT_OUT] = merged
    return copy_, left


# The files that keep a context or a result, by their names - what "cx task clean-env" looks for when it leaves out, in
# the files made before the rule, what the rule no longer keeps: the task engine's own (a cache entry, --save and
# --save_here), a program's build folder, "cx container render --out", and the engine's own --dump and -r.
# keep_os_env: the file is used again (kept() says what that means); record: False for a request - its keys are the
# parameters of a command.
KEPT_FILES = {
    'cmeta-task-cached-ctx.json':    {},
    'cmeta-task-cached-result.json': {'keep_os_env': True},
    'cmeta-task-saved-ctx.json':     {},
    'cmeta-task-saved-result.json':  {'keep_os_env': True},
    '_repro_ctx_all.json':           {},
    '_repro_ctx_compile.json':       {'keep_os_env': True},
    '_repro_ctx_run.json':           {},
    'cmeta-params.json':             {},
    'cmeta-ctx.json':                {},
    'cmeta-repro-input.json':        {'record': False},
    'cmeta-repro-output.json':       {'keep_os_env': True},
}

# ... and a reproduction folder of "cx ... -r" (repro/<stamp>/ with these four files): the request, the words of the
# command line in run.json and in the README
REPRO_REQUEST, REPRO_RUN, REPRO_TOOLS, REPRO_README = 'repro.json', 'run.json', 'tools.json', 'README.md'


def is_repro_folder(folder):
    """Whether a folder is a reproduction folder of the task engine: repro/<stamp>/ with its four files."""
    return os.path.basename(os.path.dirname(os.path.abspath(folder))) == 'repro' and \
           all(os.path.isfile(os.path.join(folder, n)) for n in (REPRO_REQUEST, REPRO_RUN, REPRO_TOOLS, REPRO_README))


def json_style(text, data):
    """How a JSON text was written, among the ways the writers of cMeta write one: (indent, sort_keys, ensure_ascii,
    what ends it) such that writing `data` (the text, read) so gives the text again - or None: no such way."""
    import json

    for indent in (2, 1, 4, None):
        for sort_keys in (True, False):
            for ascii_only in (True, False):
                body = json.dumps(data, indent = indent, sort_keys = sort_keys, ensure_ascii = ascii_only)
                for end in ('\n', ''):
                    if body + end == text:
                        return indent, sort_keys, ascii_only, end
    return None


def clean_kept_text(text, name, rule = None, repro = False):
    """
    The text of a file that keeps a context or a result (`name`: its file name, one of KEPT_FILES; with `repro`, a
    file of a reproduction folder), as the rule keeps it. Returns {'text': the new text - None when the rule leaves
    nothing out: a file is cleaned once -, 'left_out': {<path of a block>: {<variable>: <length>}}, 'why':
    {<variable>: the reason}, 'as_written': whether the rest of the text is byte for byte what it was (the file was
    written one of the ways json_style() knows; otherwise it is written again the task engine's way)} or {'error'}.
    Only the blocks named in left_out change, and the record ENV_LEFT_OUT is added where the file takes one.
    """
    import json

    bom = text.startswith('\ufeff')
    body = text[1:] if bom else text
    crlf = '\r\n' in body
    mixed = crlf and '\n' in body.replace('\r\n', '')      # both ways of ending a line: no way of writing gives it again
    if crlf:
        body = body.replace('\r\n', '\n')

    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as e:
        return {'error': f'not JSON ({e})'}
    if not isinstance(data, (dict, list)):
        return {'text': None, 'left_out': {}, 'why': {}, 'as_written': True}

    why = {}
    if repro and name == REPRO_RUN and isinstance(data, dict):
        # the words of the command line: a list, or one text
        words = data.get('command_line')
        cleaned, left = dict(data), {}
        if isinstance(words, (list, str)):
            words, gone = kept_words(words, rule) if isinstance(words, list) else kept_text(words, rule)
            if gone:
                left = {'command_line': gone}
                why.update({n: 'word' for n in gone})
                cleaned['command_line'] = words
                before = data.get('env_left_out')
                cleaned['env_left_out'] = dict(before if isinstance(before, dict) else {}, command_line = gone)
    else:
        spec = {'record': False} if repro else KEPT_FILES.get(name, {})
        try:
            cleaned, left = for_file(data, rule, spec.get('keep_os_env', False), spec.get('record', True), why)
        except (RecursionError, ValueError) as e:
            return {'error': f'cannot be walked ({type(e).__name__})'}

    if not left:
        return {'text': None, 'left_out': {}, 'why': {}, 'as_written': True}

    style = None if mixed else json_style(body, data)
    indent, sort_keys, ascii_only, end = style or (2, True, True, '\n')
    try:
        new = json.dumps(cleaned, indent = indent, sort_keys = sort_keys, ensure_ascii = ascii_only) + end
        if json.loads(new) != json.loads(json.dumps(cleaned)):
            return {'error': 'the cleaned text does not read back as what was meant'}
    except (ValueError, TypeError, RecursionError) as e:
        return {'error': f'cannot be written again ({e})'}
    if crlf:
        new = new.replace('\n', '\r\n')

    return {'text': ('\ufeff' if bom else '') + new, 'left_out': left, 'why': why, 'as_written': style is not None}


def clean_kept_file(path, rule = None, apply = False, repro = False):
    """
    One file made before the rule, cleaned in place (clean_kept_text): read, and with `apply` written beside itself
    (<file>.new, with the file's mode) and put in its place with one replace - a reader never sees half a file, and a
    failure leaves the file as it was. A file that is a link is not followed and not replaced (the file it names
    is cleaned where it lies), and nothing is ever written through a link that stands where <file>.new would be.
    Returns what clean_kept_text() says, with 'changed' (the file was replaced) and without the text.
    """
    if os.path.islink(path):
        return {'error': 'a link: not followed (the file it names is cleaned where it lies)', 'changed': False}
    try:
        with open(path, 'rb') as f:
            raw = f.read()
        text = raw.decode('utf-8')
    except (OSError, UnicodeDecodeError) as e:
        return {'error': f'cannot be read ({e})', 'changed': False}

    r = clean_kept_text(text, os.path.basename(path), rule, repro)
    new = r.pop('text', None)
    r['changed'] = False
    if r.get('error') or new is None or not apply:
        return r

    error = write_beside(path, new.encode('utf-8'))
    if error:
        r['error'] = error
        return r

    r['changed'] = True
    return r


def write_beside(path, data):
    """
    New content for a file, written beside it (<file>.new, made new: a file of that name left by a run that was
    stopped is removed first, anything else of that name - a link, a folder - is refused) with the file's mode, and
    put in its place with one replace. A file that is read-only on Windows is replaced too and stays read-only.
    Returns '' or why it could not be done; the file is then as it was and nothing is left beside it.
    """
    import stat

    beside = path + '.new'
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
        if os.path.lexists(beside):
            if os.path.islink(beside) or not os.path.isfile(beside):
                return f'cannot be written ({os.path.basename(beside)} stands beside it and is no plain file)'
            os.chmod(beside, stat.S_IWRITE | stat.S_IREAD)
            os.remove(beside)
        fd = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        try:
            os.replace(beside, path)
        except PermissionError:
            if os.name != 'nt' or os.access(path, os.W_OK):
                raise
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)         # read-only on Windows: replaced, and read-only again
            os.replace(beside, path)
        os.chmod(path, mode)
    except OSError as e:
        try:
            if os.path.isfile(beside) and not os.path.islink(beside):
                os.chmod(beside, stat.S_IWRITE | stat.S_IREAD)
                os.remove(beside)
        except OSError:
            pass
        return f'cannot be written ({e})'
    return ''


def clean_repro_readme(path, rule = None, apply = False):
    """
    The README of a reproduction folder names the command by its words: each word that gives a variable a value
    the rule does not keep gets LEFT_OUT in its place - first the very words of run.json beside it, while that file
    still has them (a value with a space in it is one word there, and goes whole), then every such word the text
    itself shows (kept_text), whatever the other files of the folder say: a clean-up that was stopped half way is
    finished by the next one. Returns {'left_out': {'README.md': {<name>: <length>}} or {}, 'why', 'changed',
    'as_written': True} or {'error', 'changed': False}.
    """
    import json

    if os.path.islink(path):
        return {'error': 'a link: not followed (the file it names is cleaned where it lies)', 'changed': False}
    try:
        with open(path, 'rb') as f:
            raw = f.read()
        text = raw.decode('utf-8')
    except (OSError, UnicodeDecodeError) as e:
        return {'error': f'cannot be read ({e})', 'changed': False}

    new, gone = text, {}
    try:
        with open(os.path.join(os.path.dirname(path), REPRO_RUN), encoding = 'utf-8') as f:
            words = json.load(f).get('command_line')
    except (OSError, ValueError, AttributeError, RecursionError):
        words = None
    for word in (words if isinstance(words, list) else []):
        if word == '--':
            break
        if isinstance(word, str):
            kept_word, left = kept_words([word], rule)
            if left and word in new:
                new = new.replace(word, kept_word[0])
                gone.update(left)
    new, left = kept_text(new, rule)
    gone.update(left)
    r = {'left_out': {REPRO_README: gone} if gone else {}, 'why': {name: 'word' for name in gone}, 'changed': False, 'as_written': True}
    if gone and apply:
        error = write_beside(path, new.encode('utf-8'))
        if error:
            r['error'] = error
        else:
            r['changed'] = True
    return r


class InitCTask:
    """
    """

    ############################################################
    def __init__(self,
                 cm = None,
                 module_file_path = None,
                 logger: logging.Logger = None):

        self.cm = cm

        file_path = Path(module_file_path)

        module_name = file_path.stem

        path_parts = file_path.parts
        
        task_module_name = '___' + path_parts[-3] + '___.' + path_parts[-2] + '.' + module_name

        module_path = os.path.dirname(module_file_path)
        path = os.path.dirname(module_path)

        self.module_file_path = module_file_path
        self.module_path = module_path
        self.module_name = module_name
        self.path = path
        self.task_module_name = task_module_name

        # Create a child logger that inherits CMeta's configuration
        self.logger = logger if logger is not None else self.cm.logger.getChild(self.task_module_name)

        if self.cm.debug:
            import inspect

            stack = inspect.stack()

            caller_frame = stack[1]

            self.logger.debug(f"Initializing CTask class from: {caller_frame.filename}:{caller_frame.lineno}")

    ############################################################
    def init_call(self,
                  ctx,
                  category = None,
                  command = None,
                  task = None,
        ):

        params = {}

        params['category'] = category if category else ctx['category']
        params['command'] = command if command else 'run'
        if task: params['arg1'] = task

        ctx_control = ctx['control']

        for key in ['con', 'verbose', 'quiet']:
            if key in ctx_control:
                params[key] = ctx_control[key]
            
        return {'return':0, 'params': params}


    ############################################################
    def customize_cache_artifact(self, 
                                 *args, 
                                 **params
        ):
        return {'return':0}
 
