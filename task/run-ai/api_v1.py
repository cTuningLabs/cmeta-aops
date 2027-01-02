"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

run-ai - one front door to the coding-agent harnesses cMeta runs (Claude Code, Codex, OpenCode, OpenClaw, Antigravity
CLI, Gemini CLI, ...), with the agent's memory, skills, logs and conversations kept INSIDE the cMeta artifact it works on, in a
folder named !AI, so that a project carries its own AI knowledge wherever it goes - and so that "cxt run-ai" picks up
where the last run stopped, with any harness and any model.

    cxt run-ai [--harness=claude|codex|opencode|openclaw|antigravity|gemini|hermes] [--project=<cref>] [-i] [prompt] [-- <harness flags>]
    cxt run-ai                                             # continue the latest conversation of the project, interactively
    cxt run-ai -l                                          # a fresh dated scratch workspace in log::local:task-run-ai
    cxt run-ai -l="quick question"                         # add this label to the workspace's directory name
    cxt run-ai "one prompt"                                # one more turn of that conversation, then exit
    cxt run-ai --new "..."                                 # start a new conversation (the memory and skills stay)
    cxt run-ai --conversation=20261004-18 "..."            # continue a given conversation (id or prefix)
    cxt run-ai --conversations                             # list the conversations of the project and their runs (--cs is the same)
    cxt run-ai --summarize                                 # a summary of the latest conversation (claude: haiku), read first at a hand-over
    cxt run-ai --harness=codex --model=gpt-6.1-sol,high    # the same conversation, now with codex: the transcript is handed over
    cxt run-ai --harness=codex --list_models               # the models and efforts of a harness, every combination ready to copy
    cxt run-ai --list_models                               # the same for every harness, compact
    cxt run-ai --dry_run                                   # the project, its !AI, the conversation and the command - nothing runs
    cxt run-ai -w "..."                                    # no questions, write anywhere - also the used artifacts' memory (--write=all)
    cxt run-ai --prompt_cache_minutes=60                   # ask the provider to keep the prompt cache for an hour (claude: 5 or 60)
    cxt run-ai --pending                                  # the changes staged for the artifacts this project uses (ai_uses)
    cxt run-ai --apply_pending                             # show each of them and apply it on your word

The harness (--harness; the old name --agent is still accepted) is the CLI that runs the model: claude, codex,
opencode, openclaw, antigravity (also agy), gemini, hermes, or any <x> for which a task run-<x> exists.

The model and the effort (--model, --effort) are given in the harness's own names and turned into its flags from the
tool's _desc_models.yaml (tool/<harness>/_desc_models.yaml: the models, the efforts, the flags, a description and the
price per model, "disabled: true" for retired ones kept for reproducibility). An unknown or retired name is passed
through with a warning: the list may be behind the vendor, and the harness decides.

The project, in this order:
    --project=<cref>     category::artifact (alias or alias,UID on either side); the agent works in its folder
    (nothing given)      the cMeta artifact the current directory is in (any folder inside it; the detection behind
                         "cx . <command>"); the agent then works in the artifact's root folder
    (none detected)      the current directory itself
    --project=.          the current directory itself, no detection
    -l[=<label>]         a new log/task-run-ai/YYYYMMDD-HHMM[.<label>] workspace in the active home's local repo

Without an explicit project, the nearest existing !AI directory identifies its workspace (within the detected
cMeta artifact or up to a repository boundary). This also resumes dated scratch sessions without another flag.

The !AI folder of the project (created on the first run):
    !AI/memory/                        the agent's persistent memory: MEMORY.md (the index) + one file per memory
    !AI/skills/<name>/SKILL.md         the project's skills (claude loads them as a plugin: !AI/.claude-plugin/plugin.json;
                                       the other harnesses get the list in the prompt and read the SKILL.md files)
    !AI/log/<stamp>.<harness>.run.md   how this run was made: harness, task, project, model, conversation, flags, result
    !AI/log/<stamp>.<harness>.output.txt / .stats.json      the agent's output and its token use and cost
    !AI/log/<id>.conversation.json     a conversation: its runs and, per harness, the native session it continues
    !AI/log/<id>.transcript.md         the whole conversation, re-exported from the harnesses' own stores after every run
    !AI/log/<id>.summary.md            its summary, on request (--summarize)

Conversations (conversations.py): a run continues the conversation with the latest run unless --new or
--conversation=<id> says otherwise. The harness that holds a native session for it resumes it natively (claude
--resume <id>, codex resume <id> / codex exec resume <id>, agy --conversation <id>, opencode --session <id>, openclaw
--session-id <id>, gemini --resume <id>); another harness - or a harness whose session is gone - starts a new native
session and is handed the transcript in the prompt. So one can quit at any time and come back with another model or another harness. No
resume scripts are needed: run-ai is the way back.

How each harness is pointed at !AI - the tool's own settings, no API keys:
    claude     --settings {"autoMemoryDirectory": "<project>/!AI/memory"}  (read AND written);
               --plugin-dir <project>/!AI for the skills; --add-dir and --append-system-prompt-file for the context
    opencode   OPENCODE_CONFIG_CONTENT = {"instructions": [!AI/MEMORY.md, !AI/memory/*.md, the context file]}  (read only);
               context folders allowed by the permission external_directory; one-prompt runs continue after a refusal
    codex      the !AI index, the skills and the context are prepended to the prompt (read only); its own memory across
               sessions is switched off (--disable memories); its SQLite state (the index of its threads, their
               history) stays in its home, as every harness's store - the session's own file travels in !AI/sessions
               (--codex_state=project: that state in <project>/!AI/codex, CODEX_SQLITE_HOME - a self-contained folder)
    antigravity (agy)  as codex; context folders are mounted with --add-dir  (read only; agy has conversations, no memory)
    gemini     as codex; context folders join the workspace with --include-directories  (read only). Gemini CLI serves
               Code Assist Standard/Enterprise licences and API keys; personal Google accounts use antigravity
    hermes     as codex (read only); hermes also reads AGENTS.md from the project folder by itself and keeps its own
               memory and skills in HERMES_HOME (~/.hermes); its sessions are in state.db there (--resume <id>)

The first run of a project with an empty !AI/memory copies the memory Claude Code keeps for that folder
(~/.claude/projects/<slug>/memory) into it, so nothing is lost; --no_seed starts with an empty memory instead.

Context: the memory and skills of other artifacts, read-only - in this order: --context (";"-separated: cRefs, or
claude:<folder> for the memory Claude Code keeps for a folder), the project's own `ai_uses` list (_desc.yaml), the
`ai_uses` default of its repository (_cmr.yaml), and this machine's mapping: the config artifact "task-run-ai" of the
local repository, key "local_ai_uses" = {<repository alias,UID | alias | UID, or an artifact cRef | UID>: "<cref>[;<cref>...]"}
(cx config set task-run-ai --meta.local_ai_uses.<repository alias,UID>=<cref>) - for repositories that are shared and
must not name a private artifact themselves. --skip_ai_uses skips the last three; --context_depth follows them further.
An artifact of those lists that has no !AI memory or skills (a page's category, a tool, a data artifact the project
works with) is a plain source (2026-11-10): the harness is told what it is and where its folder is on this machine
(its name and desc from its _cmeta), and may read it, so it goes there instead of searching; nothing of it is staged
or guarded.

After a run with a conversation, this machine's commands of the key "after_run" of the same config artifact are run
(2027-01-02): {<name>: {command: [...], when_context: [<cRef with its UID>, ...], timeout: <s>}} - see _after_run.

The memory and skills of the artifacts a project uses (its `ai_uses`, --context) are read-only for a run, and changed
only on the user's word (pending.py) - by run-ai itself, so the same for every harness, platform and
permission mode: a session that wants to change one stages the new version under the project's own
!AI/pending/<alias>--<UID>/ (memory/<name>.md, <file>.append, <file>.delete, _note.md); "cxt run-ai --pending" lists
what is staged and "cxt run-ai --apply_pending" shows each difference and applies it after a question (-q or --yes:
without one). After every run the used artifacts' memory/ and skills/ are compared with a snapshot taken before it:
for a direct change the user is asked whether to keep it (--context_guard=ask, the default); if not - or with nobody
to ask: -q, --yes, no terminal - it is turned into such a proposal and the file is put back ("restore" does that
without asking, "report" only reports, "keep" keeps and records it, "off" does not look).

What a run may write is one switch: --write=ask|project|all|none, -w for "all", and the key "write" of the config
"task-run-ai" as this machine's default (cx config set task-run-ai --meta.write=all); a flag wins over the config.
    ask      (the default) the harness asks before it edits or runs a command; the used artifacts take proposals
    project  the harness asks nothing (what --yes does); the used artifacts still take proposals only
    all      the same, and the memory and skills of the used artifacts may be changed directly - run-ai lists the
             changes, records them in the artifact and keeps the versions before the run in !AI/log/<stamp>.before/
    none     read-only: the harness runs in its plan / read-only mode (claude, codex, opencode, agy, gemini, pi)

How long the model's provider keeps the prompt cache of the conversation is one number: --prompt_cache_minutes, and
the key "prompt_cache_minutes" of the config "task-run-ai" as this machine's default for a run on a key (60 when it is
not there; 0: the harness's own). A harness is told the way its task declares (the block prompt_cache of the
_desc.yaml of run-claude); a run on the harness's own login is left to the harness (_prompt_cache).

Everything else - the prompt, --prompt_file, -i, --yes, --stats, --reproducible, --add_repos (claude) and the
flags after "--" - goes to run-<harness> unchanged. The task engine changes into the project folder for the
sub-task (its "path" control parameter), so the agent also finds the project's own CLAUDE.md / AGENTS.md.
"""

import datetime
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time

import yaml

from cmeta.utils.names import parse_cmeta_name

from task_c36be4b9314a45e0.api.ctask import InitCTask, recorded_process_alive, gateways_here, gateway_asked, NO_GATEWAYS, harness_declarations, HARNESS_TAG, HARNESS_BLOCK, HARNESS_TAKES

TASK_CATEGORY = 'task,c36be4b9314a45e0'
TOOL_CATEGORY = 'tool,c393ba5c6fa14f66'
LOG_CATEGORY = 'log,487a7639093a4685'
REPO_CATEGORY = 'repo,f4f792ab40c7498f'
LOG_PROJECT = 'task-run-ai'
MODELS_FILE = '_desc_models.yaml'

# The harnesses are artifacts of the graph: a task that runs one carries the tag ai-harness and declares it in the
# block "harness" of its _desc.yaml (its name and other names, a title, the tool that holds its model list, where it
# sorts, the words of run-ai its run() takes, its read-only flags) - run-ai lists and resolves them from there, so a
# harness of any plugged repository (a user's own) is found without a word here (README.md, "Harnesses as
# artifacts"). The tables of this file are the fallback of a task that declares nothing: an older copy of a
# repository, or any --harness=<x>, which tries the task run-<x> and the tool <x>.

# The fallback: the harnesses of this repository, the tasks that run them and the tools that hold their model lists
# (alias,UID: rename-safe). Any other --harness=<x> tries the task run-<x> and the tool <x> of a plugged repository.
HARNESSES = {
    'claude':      {'task': 'run-claude,38be73ffceaa4f67',   'tool': 'claude,383841b240c74e88'},
    'codex':       {'task': 'run-codex,ad2fd6be195a4e36',    'tool': 'codex,cdbf5f6e6882460f'},
    'opencode':    {'task': 'run-opencode,7f1b96c011fb436f', 'tool': 'opencode,7777071804e84fb5'},
    'openclaw':    {'task': 'run-openclaw,91724507fb354b79', 'tool': 'openclaw,1776c76162b14545'},
    'antigravity': {'task': 'run-agy,fe910b4a9c88448f',      'tool': 'agy,433f36c666ce47f1'},       # Antigravity CLI ("agy"), Google's successor of Gemini CLI for personal accounts
    'agy':         {'task': 'run-agy,fe910b4a9c88448f',      'tool': 'agy,433f36c666ce47f1'},       # the same, by the command name
    'gemini':      {'task': 'run-gemini,af663bab27bb4725',   'tool': 'gemini,40a20e8dca604ece'},    # Gemini CLI: Code Assist Standard/Enterprise licences and API keys
    'hermes':      {'task': 'run-hermes,324010c67e7a41c2',   'tool': 'hermes,94ea5f9134034cfd'},    # Hermes Agent (Nous Research): many providers, its own skills and memory
    'vibe':        {'task': 'run-vibe,b83de5abf84c4455',     'tool': 'vibe,ba9c17947415491b'},      # Mistral Vibe: a Mistral account or a MISTRAL_API_KEY
    'pi':          {'task': 'run-pi,e09024944b584215',       'tool': 'pi,b9da93b6b4094df3'},        # Pi (pi.dev): a minimal coding agent, many providers (its own logins, or a gateway)
}

AI_DIR = '!AI'
MEMORY_DIR = 'memory'
SKILLS_DIR = 'skills'
LOG_DIR = 'log'
STAMP_LOCK = '.lock'        # <stamp>.lock in !AI/log: the stamp of a run that is starting (see _new_stamp)
SKILL_SOURCES_FILE = '.sources.json'    # !AI/skills/.sources.json: where import-ai copied each skill from (see _skill_drift)
INDEX_FILE = 'MEMORY.md'
SESSION_FILE = '_info_cxai_session.md'  # in the artifact's own folder: ONE record of the sessions with it, all days (the owner, 2026-12-20)
PLUGIN_DIR = '.claude-plugin'
PLUGIN_FILE = 'plugin.json'

# Where the context comes from: the `ai_uses` list of the project's _desc - the artifacts whose memory and skills this
# project's AI sessions read, in the spirit of `uses` in tasks: one list, one direction, one meaning. `connections` stay
# the undirected links of the knowledge graph and are not used for memory. The list is followed transitively to
# --context_depth (1 by default: the list is what you get). An entry is a cRef string ("category,UID::artifact,UID") or
# a dict with "cref" (and an optional "note"). The same list in a repository's _cmr.yaml is the default of all its
# artifacts; the machine-local mapping (below) adds entries on one machine only.
AI_USES_KEY = 'ai_uses'
AI_GATEWAY_KEY = 'ai_gateway'           # the project's _desc.yaml: an ai.gateway alias, or "login", for its runs
RUN_AI_CONFIG_KEY = 'run_ai_config'     # the project's _desc.yaml: the harness, model, effort and gateway (or login) its runs take without flags (its last run's)
SET_AI_GATEWAY = 'set-ai-gateway,e10aa0a00edd4a2c'
GATEWAY_HARNESSES = ('claude', 'codex', 'opencode', 'pi')   # the run-<harness> tasks that take --gateway
NO_GATEWAY_SUPPORT = 'the harness "%%s" has no gateway support (%s have): -ln for its own login' % ', '.join(GATEWAY_HARNESSES)
GATEWAY_CATEGORY = 'ai.gateway,ae1ae632e0ec4f75'

# The config artifact of this task (cx config ...: in the local repository, so on this machine only; named after the
# task because config artifacts are global): "local_ai_uses" maps a repository or an artifact to the cRefs its sessions
# read here, "max_context_tokens" is the limit of the context estimate
CONFIG_CATEGORY = 'config,cc6bfe174be847ed'
CONFIG_ARTIFACT = 'task-run-ai'
LOCAL_AI_USES_KEY = 'local_ai_uses'
CONFIG_TOKENS_KEY = 'max_context_tokens'
CONFIG_TRIM_KEY = 'trim_context'        # true: --trim_context on every run of this machine
CONFIG_OTHER_RUNS_KEY = 'other_runs'    # report (default) | ask | refuse: a run of this project recorded as running on another machine
CONFIG_AFTER_RUN_KEY = 'after_run'      # {<name>: {command, when_context, timeout}}: run after each run of this machine (_after_run)
AFTER_RUN_TIMEOUT = 300                 # seconds a command after a run may take, unless its entry says otherwise
AFTER_RUN_NAMES = ('project', 'conversation', 'harness', 'session', 'log', 'python')     # {name} in a command's words
OTHER_RUNS_MODES = ('report', 'ask', 'refuse')
RUN_REF_ENV = 'CMETA_AI_RUN'                    # the run a request belongs to, for a gateway that asks for it (ai.gateway RUN_VAR)
SEND_SECONDS = 20                               # --send: how long typing a message into another run's console may take
SEND_MAX = 20000                                # --send: the longest message, in characters
RUNNING_MARKER_ENV = 'CMETA_RUN_AI_MARKER'      # the session's own marker (<stamp>.running), for the commands it runs: a
                                                # sync of its own never leaves out its own folders (cx host sync)
SUMMARY_CLAUDE_MODEL = 'haiku'          # --summarize with claude and no --model: Claude Code's alias of its current Haiku
SUMMARY_INLINE_CHARS = 120000           # a longer transcript is read by the agent from its file instead of in the prompt

# The context estimate before a run: chars / TOKEN_CHARS (within about 25% for English and Markdown), compared with
# --max_context_tokens, else the config key above (or the older key below in the config "default"), else the default;
# over it the run fails under -q / --yes / no terminal, and asks otherwise. The harness's own counters are recorded
# after the run, next to the estimate.
TOKEN_CHARS = 4
DEFAULT_MAX_CONTEXT_TOKENS = 30000
CONFIG_MAX_TOKENS_KEY = 'run_ai_max_context_tokens'

# How long a harness keeps a prompt cached, so that "last turn N minutes ago" can say whether the context is probably
# still warm (Claude: 5 minutes by default, 60 with extended caching; OpenAI's prompt cache for Codex: typically 5 to
# 10 minutes, up to an hour off-peak - 10 taken; the others when known)
CACHE_TTL_MINUTES = {'claude': 5, 'codex': 10}

# How long the provider is asked to keep the prompt cache of a run's conversation (--prompt_cache_minutes). A harness
# that can be told declares how in the block "prompt_cache" of its task's _desc.yaml (run-claude does). Without the
# flag: a run on a key takes the config key below (60 when it is not there; 0: the harness's own lifetime), since a
# harness on a key asks for the short lifetime by itself; a run on the harness's own login is left to the harness.
PROMPT_CACHE_KEY = 'prompt_cache'
CONFIG_PROMPT_CACHE_KEY = 'prompt_cache_minutes'
DEFAULT_PROMPT_CACHE_MINUTES = 60

# The keys a gateway's line can keep of a run reference: lower-case letters and "_", at most 16 (the reader of the
# gateway server, which also keeps only so many pairs - the first ones, so the order below is by what matters most)
RUN_REF_KEY = re.compile(r'^[a-z_]{1,16}$')

# The screen of an interactive run (2026-11-23): --main_screen keeps the harness on the terminal's main screen, so that
# what it shows stays in the history one scrolls back to (a full-screen harness redraws its window in place and leaves
# nothing there). Asked by the flag; else by the terminal itself (CMETA_NO_ALT_SCREEN - every session of /ai.sessions);
# else by the config key below (every run of this machine); else the harness's own setting. The harness tasks know how
# (main_screen of the task engine): claude, codex and hermes; run-pi asks pi itself (its regular mode); another harness
# is said to have no known way.
NO_ALT_SCREEN_ENV = 'CMETA_NO_ALT_SCREEN'           # the task engine's NO_ALT_SCREEN
CONFIG_MAIN_SCREEN_KEY = 'main_screen'
MAIN_SCREEN_HARNESSES = ('claude', 'codex', 'hermes', 'pi')
HARNESS_SCREEN_VARIABLES = ('CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN',)   # a harness's own: not passed on when the flag says no

# The auto-compact window of a run (--autocompact): the size at which the harness summarises its conversation - every
# request reads the whole conversation, so a smaller window makes each one cheaper and summarises more. A harness that
# can be told declares how in the block "autocompact" of its task's _desc.yaml (run-claude: its own --autocompact, by
# version); the flag, else the config key below; not given: the harness's own window.
AUTOCOMPACT_KEY = 'autocompact'
CONFIG_AUTOCOMPACT_KEY = 'autocompact'
AUTOCOMPACT_RE = re.compile(r'^(auto|\d+(\.\d+)?[kKmM]?)$')

# What a run records of the harness's own settings, with every request a gateway of one's own sees (2026-11-23, the
# user: "record settings for each harness"): the block "run_settings" of the harness task's _desc.yaml names its
# settings file and the keys and variables that decide what a session costs, each with the key of the run reference
RUN_SETTINGS_KEY = 'run_settings'
RUN_SETTING_CHARS = 40                              # a value longer than this is cut (a per-model dict, a long list)


def _truthy(value):
    """A flag or a config value as it arrives (True, "true", "1", "yes", "on"; a missing value is False)."""
    return value is True or str(value or '').strip().lower() in ('1', 'true', 'yes', 'on')


def harness_settings(block, environ=None, home=None):
    """
    The harness's own settings a run records (the block "run_settings" of its task's _desc.yaml) -> [(key of the
    run reference, value as text)], in the order the block names them; a setting that is not set is left out.

      file      the settings file, "~" for the user's home; home_env: a variable that names the folder in its place
                (CLAUDE_CONFIG_DIR, CODEX_HOME) - then file_name inside it
      format    json | toml (tomllib: Python 3.11+; an older Python records none of the file's keys)
      keys      {<key of the file, dotted for a nested one>: <key of the run reference>}
      env       {<variable>: <key of the run reference>} - the run's environment first, then the file's "env" block
                (a JSON settings file of Claude Code carries one)

    Nothing else of the file is read; a file that is not there or not readable gives no pairs.
    """
    if not isinstance(block, dict):
        return []
    environ = os.environ if environ is None else environ
    path = ''
    home_env = str(block.get('home_env') or '')
    if home_env and environ.get(home_env):
        path = os.path.join(environ[home_env], str(block.get('file_name') or os.path.basename(str(block.get('file') or ''))))
    elif block.get('file'):
        path = str(block['file'])
        if path.startswith('~'):
            path = os.path.join(home or os.path.expanduser('~'), path[2:] if path[1:2] in ('/', '\\') else path[1:])
    doc = {}
    if path and os.path.isfile(path):
        try:
            if str(block.get('format') or 'json') == 'toml':
                import tomllib
                with open(path, 'rb') as f:
                    doc = tomllib.load(f)
            else:
                with open(path, encoding='utf-8') as f:
                    doc = json.load(f)
        except Exception:
            doc = {}
    doc = doc if isinstance(doc, dict) else {}

    def text(value):
        t = value if isinstance(value, str) else json.dumps(value, separators=(',', ':'))
        t = ('yes' if value else 'no') if isinstance(value, bool) else t
        return t[:RUN_SETTING_CHARS]

    out, seen = [], set()
    for name, key in (block.get('keys') or {}).items():
        node = doc
        for part in str(name).split('.'):
            node = node.get(part) if isinstance(node, dict) else None
        if node not in (None, '') and RUN_REF_KEY.match(str(key)) and key not in seen:
            out.append((str(key), text(node)))
            seen.add(key)
    file_env = doc.get('env') if isinstance(doc.get('env'), dict) else {}
    for name, key in (block.get('env') or {}).items():
        value = environ.get(str(name))
        if value in (None, ''):
            value = file_env.get(str(name))
        if value not in (None, '') and RUN_REF_KEY.match(str(key)) and key not in seen:
            out.append((str(key), text(value)))
            seen.add(key)
    return out


def run_reference(project, conversation, stamp, settings=None):
    """The run a request belongs to, for a gateway that asks for it: "project=<cRef>;conversation=<id>;run=<stamp>",
    each value percent-encoded (a header carries no spaces or other letters than ASCII safely) - then, when given,
    what the run was started with (`settings`: (key, value) pairs in the order they are to be kept - the lifetime of
    its prompt cache, its mode, the versions of cMeta and of this repository, ...), so that a gateway's lines say
    under which settings a request was made. A pair without a value, or with a key a gateway's line cannot keep,
    is left out."""
    import urllib.parse
    parts = [('project', project), ('conversation', conversation), ('run', stamp)]
    parts += [(str(k), v) for k, v in (settings or []) if RUN_REF_KEY.match(str(k)) and str(k) not in ('project', 'conversation', 'run')]
    return ';'.join('%s=%s' % (k, urllib.parse.quote(str(v), safe=':,@./_-')) for k, v in parts if v not in (None, ''))


def _bare_flag(value):
    """A flag that takes a word, given without one (-gw): True from the command line, or the word made of it."""
    return value is True or str(value).strip().lower() == 'true'


def _glob(directory, *pattern):
    """glob.glob in a directory whose own name is taken as it is: a folder called "notes [draft]" is not a pattern."""
    return glob.glob(os.path.join(glob.escape(directory), *pattern))


def _load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONV = _load_module('run_ai_conversations', 'conversations.py')
PEND = _load_module('run_ai_pending', 'pending.py')

# What a run does about direct changes in the memory and skills of the artifacts it uses (pending.py)
GUARD_MODES = ('ask', 'restore', 'report', 'keep', 'off')

# What a run may write - one switch (--write=<mode>, -w = all; the config key "write" is this machine's default; a
# flag wins over the config) over the two things that decide it: the harness's own approvals and sandbox, and the
# guard of the artifacts the project uses.
#   ask      the harness's own default: it asks before it edits or runs a command (a one-prompt run has nobody to
#            ask, so it mostly cannot write); the used artifacts take proposals only
#   project  the harness asks nothing and may write (what --yes does); the used artifacts take proposals only
#   all      the same, and the memory and skills of the used artifacts may be changed directly: kept, recorded in
#            the artifact, the versions before the run saved in the project's !AI/log
#   none     read-only: the harness runs in its plan / read-only mode and is told to change nothing
WRITE_MODES = ('ask', 'project', 'all', 'none')
CONFIG_WRITE_KEY = 'write'
WRITE_GUARD = {'ask': 'ask', 'project': 'restore', 'all': 'keep', 'none': 'restore'}    # unless --context_guard says otherwise
WRITE_WORDS = {'all': ('all', 'true', 'yes', 'on', '1', 'everywhere', 'full'), 'project': ('project',), 'ask': ('ask', 'default'),
               'none': ('none', 'no', 'false', 'off', '0', 'read-only', 'readonly', 'read_only', 'ro')}

# The flags that put a harness into its read-only mode (--write=none), from each CLI's own help; a harness that is
# not listed (OpenClaw, any run-<x>) has no such switch run-ai knows and is only told to change nothing. Codex takes
# the setting as a config override because "codex exec resume" has no --sandbox.
READ_ONLY_FLAGS = {
    'claude': ['--permission-mode', 'plan'],
    'codex': ['-c', 'sandbox_mode="read-only"'],
    'opencode': ['--agent', 'plan'],
    'agy': ['--mode', 'plan'],
    'gemini': ['--approval-mode', 'plan'],
    'pi': ['--tools', 'read,grep,find,ls'],     # Pi has no plan mode: the tools that only read (no bash, edit, write)
}

# The harness tasks that take "yes" (their own flags that stop the questions and lift the sandbox); run-openclaw has
# none - OpenClaw follows its own settings. A task run-<x> that is not listed gets it only from --yes itself.
YES_HARNESSES = ('claude', 'codex', 'opencode', 'agy', 'gemini', 'hermes', 'vibe', 'pi')

# The harness tasks that take "long_prompt_file": where they write a prompt too long for a command line argument (an
# interactive session preloads its first prompt that way; opencode and openclaw have no stdin mode at all) and ask the
# agent to read it first. run-ai names that file in !AI/log; a task run-<x> that is not listed is not given it.
LONG_PROMPT_HARNESSES = ('claude', 'codex', 'opencode', 'openclaw', 'agy', 'gemini', 'hermes', 'vibe', 'pi')


def harness_choice(harness, agent, cx = False):
    """
    The harness of a run from --harness (or its old name, --agent) and the short --cx (= --harness=codex):
    (the name as given or '', the harness to run, an error or None).
    """
    given = str(harness or agent or '').strip().lower()
    if cx:
        if given and given != 'codex':
            return given, given, '--cx is --harness=codex in short: not together with --harness=%s' % given
        given = 'codex'
    return given, given or 'claude', None


def harness_answer(answer, names, index = None, default = ''):
    """
    The harness an answer to the question of a bare --harness names: its number in the list, its name, another name
    of a listed one (index: harness_declarations), or nothing (Enter) for the default. -> the name as listed, or ''.
    """
    answer = str(answer or '').strip().lower() or str(default or '').strip().lower()
    if answer.isdigit():
        return names[int(answer) - 1] if 1 <= int(answer) <= len(names) else ''
    if answer in names:
        return answer
    d = (index or {}).get(answer)
    return d['name'] if d and d['name'] in names else ''


def run_ai_config_text(text, values):
    """
    The text of a _desc.yaml with its run_ai_config block set to `values` (harness, model, effort, gateway - the last
    an ai.gateway as alias,UID (a bare alias of before is read too), or "login"; the empty ones left out): the block
    replaced where it is (its indented lines, or a one-line value), else appended after an empty line. Every other line
    of the file - its comments too - stays as it was, and so do its line endings.
    """
    def word(v):
        # bare only when YAML reads it back as the same text: "on", "no", "3.5" or "null" would come back as
        # something else
        v = str(v)
        try:
            same = re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/@+-]*', v) and yaml.safe_load(v) == v
        except yaml.YAMLError:
            same = False
        return v if same else "'" + v.replace("'", "''") + "'"

    nl = '\r\n' if '\r\n' in text else '\n'
    block = ['%s:                     # what cxai / run-ai takes without flags: its last run\'s (a flag changes it)' % RUN_AI_CONFIG_KEY]
    block += ['  %s: %s' % (k, word(values[k])) for k in ('harness', 'model', 'effort', 'gateway') if values.get(k)]
    # what the last run's session says it ran with (2026-11-03): the harness's own choice when no model was given -
    # shown by the next run, never passed to the harness
    seen = values.get('last_seen')
    if isinstance(seen, dict) and seen.get('model'):
        block.append('  last_seen:                     # what its last run\'s session says it ran with: shown, never passed on')
        block += ['    %s: %s' % (k, word(seen[k])) for k in ('harness', 'model', 'effort', 'since') if seen.get(k)]
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r'%s\s*:' % RUN_AI_CONFIG_KEY, line)), None)
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ([''] if lines else []) + block
    else:
        end = start + 1
        while end < len(lines) and (lines[end].startswith((' ', '\t')) or
                                    (not lines[end].strip() and end + 1 < len(lines) and lines[end + 1].startswith((' ', '\t')))):
            end += 1
        lines[start:end] = block
    return nl.join(lines) + nl


class CTask(InitCTask):
    """run-ai: run a coding agent on a cMeta artifact, with its memory, skills and conversations in the artifact's !AI folder."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path=__file__, **kwargs)

    # ------------------------------------------------------------------ the project
    def _send_message(self, text, to, conversation, as_typed, con, ai_dir=AI_DIR):
        """
        --send (2026-12-21, the user: "maybe we can use it to send messages from one session to another, i.e. I ask
        something like: please send message "xyz" to session "UID" to avoid writing names that may change" - "Can we
        actually accept cRef there? ... It should be a part of cxai"): the text typed into the console of the live run
        of another project, as if typed there, then Enter.

        --to names the project as the engine resolves a cRef (utils find_by_cid): its UID alone, category::artifact
        with an alias, alias,UID or the UID on either side, {{{...}}} - exactly one artifact, else an error. Its run is
        found by run-ai's own marker (!AI/log/<stamp>.running) of this machine whose process is the one that wrote it,
        this run's own left out; with two live runs of that project --conversation=<id or prefix> chooses - never a
        guess. A run started with a prompt reads no input: refused. In front of the text, who sends it: the run this
        command runs in (CMETA_AI_RUN: its project's cRef, conversation, harness), else a terminal of this machine;
        --as_typed: the text alone. Typed by console_input.py, started with no console of its own (Windows); a
        terminal of Linux or macOS cannot be typed into from outside.
        """
        import subprocess
        import urllib.parse
        to = str(to or '').strip()
        text = str(text or '').replace('\r\n', '\n')
        if not to:
            return self.cm.error('--send needs --to=<the UID or cRef of the project whose run gets it>')
        if not text.strip():
            return self.cm.error('--send: no text (--send="..." or a prompt)')
        if len(text) > SEND_MAX:
            return self.cm.error('--send: the message is too long (%d characters at most)' % SEND_MAX)
        r = self.cm.access({'category': 'utils', 'command': 'find_by_cid', 'arg1': to, 'con': False})
        if r.get('return', 1) > 0:
            # a UID alone that names nothing: the engine's answer names the last category it looked in - said plainly
            bare_uid = r.get('return') == 16 and re.fullmatch(r'[0-9a-fA-F]{16}', to)
            return self.cm.error('--to %s: %s' % (to, 'no artifact of this machine has this UID' if bare_uid else r.get('error', 'not found')))
        arts = r.get('artifacts') or []
        if len(arts) != 1:
            return self.cm.error('--to %s resolves to %d artifacts%s' % (to, len(arts), (': ' + ', '.join(a.get('path', '') for a in arts)) if arts else ''))
        p = arts[0].get('cmeta_ref_parts') or {}
        cref = '%s,%s::%s,%s' % (p.get('category_alias', ''), p.get('category_uid', ''), p.get('artifact_alias', ''), p.get('artifact_uid', ''))
        path = os.path.normpath(arts[0]['path'])
        log_dir = os.path.join(path, ai_dir, LOG_DIR)
        elsewhere, here, _ = (CONV.other_runs(log_dir, mine=os.environ.get(RUNNING_MARKER_ENV, ''), recorded=recorded_process_alive)
                              if os.path.isdir(log_dir) else ([], [], []))
        live = [d for d in here if not conversation or str(d.get('conversation') or '').startswith(conversation)]
        if not live:
            far = ['%s on %s (since %s)' % (d.get('harness') or 'a run', d.get('host') or '?', str(d.get('started') or '?')[:16]) for d in elsewhere]
            return self.cm.error('no live run of run-ai in %s on this machine%s%s' % (
                cref, (' with a conversation %s...' % conversation) if conversation else '',
                ('; recorded on other machines: %s' % ', '.join(far)) if far else ''))
        if len(live) > 1:
            return self.cm.error('%d runs of %s are live on this machine - choose one with --conversation=<id>: %s' % (
                len(live), cref, '; '.join('conversation %s (%s, pid %s, since %s)' % (
                    d.get('conversation') or '?', d.get('harness') or '?', d.get('pid'), str(d.get('started') or '?')[11:16]) for d in live)))
        run = live[0]
        conv = CONV._read_json(os.path.join(log_dir, str(run.get('conversation') or '') + CONV.CONVERSATION_SUFFIX)) if run.get('conversation') else None
        conv = conv if isinstance(conv, dict) else {}
        entry = next((x for x in (conv.get('runs') or []) if isinstance(x, dict) and x.get('stamp') == run.get('stamp')), {})
        if entry.get('mode') and entry['mode'] != 'interactive':
            return self.cm.error('the run %s of %s was started with a prompt: it reads no input' % (run.get('stamp'), cref))

        if not as_typed:
            mine = dict(x.split('=', 1) for x in os.environ.get(RUN_REF_ENV, '').split(';') if '=' in x)
            mine = {k: urllib.parse.unquote(v) for k, v in mine.items()}
            who = ('the AI session of %s (conversation %s, %s, on %s)' % (mine['project'], mine.get('conversation') or '?',
                                                                         mine.get('harness') or '?', mine.get('host') or CONV.host_name())
                   if mine.get('project') else 'a terminal of %s, not an AI session' % CONV.host_name())
            text = '[a message from %s, sent with cxt run-ai --send] %s' % (who, text)
        if os.name != 'nt':
            return self.cm.error('the run %s of %s is in a terminal of %s: a program cannot type into it from outside (Windows only)' % (
                run.get('stamp'), cref, sys.platform))
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'console_input.py')
        # a harness whose task declares console_message: paste gets a message as a bracketed paste (a "!" typed key by
        # key switched OpenCode's prompt to its shell); --as_typed: keys, as a person types them (an answer to a question)
        decl = self._harness_decl(run.get('harness') or entry.get('harness') or '') or {}
        paste = not as_typed and str((decl.get('declared') or {}).get('console_message') or '') == 'paste'
        try:
            pr = subprocess.run([sys.executable, helper, str(run.get('pid')), '1'] + (['paste'] if paste else []), input=text.encode('utf-8'),
                                capture_output=True, timeout=SEND_SECONDS, creationflags=0x00000008)     # DETACHED_PROCESS: no console
        except subprocess.TimeoutExpired:
            return self.cm.error('not sent to %s: no answer within %d s' % (cref, SEND_SECONDS))
        lines = [x for x in pr.stdout.decode('utf-8', 'replace').splitlines() if x.strip().startswith('{')]
        answer = json.loads(lines[-1]) if lines else {'error': pr.stderr.decode('utf-8', 'replace').strip()[-300:] or 'no answer'}
        if answer.get('error'):
            # the run may have ended on the text itself (or its console closed meanwhile): typed, its Enter not
            return self.cm.error('%s %s: %s' % ('sent without its Enter to' if answer['error'].startswith('the text was typed')
                                                else 'not sent to', cref, answer['error']))
        if con:
            print('cMeta info: sent to %s - conversation %s, %s, pid %s on this machine: %d characters%s' % (
                cref, run.get('conversation') or '?', run.get('harness') or '?', run.get('pid'), len(text),
                ', as typed' if as_typed else ''))
        return {'return': 0, 'sent': len(text), 'typed': answer.get('typed', 0), 'to': cref, 'path': path,
                'run': run.get('stamp', ''), 'conversation': run.get('conversation', ''), 'harness': run.get('harness', ''),
                'pid': run.get('pid')}

    def _resolve_project(self, project, con, space, ai_dir=AI_DIR):
        """-> (path, cref or '', how) or an error dict."""
        if project == '.':
            cwd = os.path.normpath(os.getcwd())
            return cwd, '', 'the current directory (--project=.)'
        if project:
            if '::' not in project:
                return self.cm.error('--project must be a cRef "category::artifact" (alias or alias,UID), e.g. '
                                     '--project="project::my-app"')
            cat, art = [x.strip() for x in project.split('::', 1)]
            r = self.cm.access({'category': cat, 'command': 'find', 'arg1': art, 'con': False})
            if r.get('return', 1) > 0:
                return self.cm.error('--project: %s' % r.get('error', 'not found'))
            arts = r.get('artifacts') or []
            if len(arts) != 1:
                return self.cm.error('--project "%s" resolves to %d artifacts%s' % (
                    project, len(arts), (': ' + ', '.join(a.get('path', '') for a in arts)) if arts else ''))
            a = arts[0]
            p = a.get('cmeta_ref_parts') or {}
            cref = '%s,%s::%s,%s' % (p.get('category_alias', cat), p.get('category_uid', ''),
                                     p.get('artifact_alias', art), p.get('artifact_uid', ''))
            return os.path.normpath(a['path']), cref, '--project'

        # Find the cMeta artifact boundary first, then prefer the nearest established AI workspace inside it.
        cwd = os.path.normpath(os.getcwd())
        detected = (cwd, '', 'the current directory (no cMeta artifact detected)')
        r = self.cm.utils.common.detect_cid_in_the_current_directory(self.cm)
        if r.get('return', 1) == 0 and (r.get('artifact_alias') or r.get('artifact_uid')):
            cat = r.get('category_obj') or r.get('category_alias')
            art = r.get('artifact_name') or r.get('artifact_alias') or r.get('artifact_uid')
            rr = self.cm.access({'category': cat, 'command': 'find', 'arg1': art, 'con': False})
            for a in (rr.get('artifacts') or []) if rr.get('return', 1) == 0 else []:
                ap = os.path.normpath(os.path.abspath(a['path']))
                if self.cm.utils.files.is_path_within(ap, cwd):
                    p = a.get('cmeta_ref_parts') or {}
                    cref = '%s,%s::%s,%s' % (p.get('category_alias', ''), p.get('category_uid', ''),
                                             p.get('artifact_alias', ''), p.get('artifact_uid', ''))
                    detected = (ap, cref, 'detected from the current directory')
                    break

        boundary = os.path.normcase(detected[0]) if detected[1] else ''
        directory = cwd
        while not os.path.isabs(ai_dir):
            if os.path.isdir(os.path.join(directory, ai_dir)):
                if os.path.normcase(directory) == boundary:
                    return detected
                return directory, '', 'existing %s detected from the current directory' % ai_dir
            if os.path.normcase(directory) == boundary:
                break
            # Outside a known artifact, do not inherit a workspace from above a repository root.
            if not boundary and any(os.path.isfile(os.path.join(directory, name)) for name in ('_cmr.yaml', '_cmr.json')):
                break
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent
        return detected

    @staticmethod
    def _alias_of(cref, project_path):
        """A short name of the project for session names and plugin names."""
        if cref and '::' in cref:
            # the artifact part of the cRef without its UID; an alias may contain commas itself
            alias = re.sub(r'\s*,\s*[0-9a-fA-F]{16}\s*$', '', cref.split('::', 1)[1]).strip()
        else:
            alias = os.path.basename(os.path.normpath(project_path))
        return alias or 'project'

    def _log_project(self, label, dry_run):
        """One dated workspace below the local log artifact; mkdir reserves its name atomically."""
        label = '' if label is True else str(label or '')
        label = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', label).strip(' .')[:80].rstrip(' .')
        ref = 'local:' + LOG_PROJECT
        r = self.cm.access({'category': LOG_CATEGORY, 'command': 'find', 'arg1': ref, 'con': False})
        if r.get('return', 1) not in (0, 16):
            return r
        artifacts = r.get('artifacts') or []
        if not artifacts and not dry_run:
            r = self.cm.access({'category': LOG_CATEGORY, 'command': 'create', 'arg1': ref, 'yaml': True,
                                'tags': ['run-ai', 'scratch'], 'con': False, 'quiet': True,
                                'meta': {'desc': 'Dated scratch projects of run-ai; each workspace keeps its own !AI.'}})
            if r.get('return', 1) not in (0, 8):
                return r
            r = self.cm.access({'category': LOG_CATEGORY, 'command': 'find', 'arg1': ref, 'con': False})
            if r.get('return', 1) > 0:
                return r
            artifacts = r.get('artifacts') or []
        if artifacts:
            base = artifacts[0]['path']
        else:
            # A dry run predicts the same path without making the artifact or its index entry.
            repo = self.cm.access({'category': REPO_CATEGORY, 'command': 'find', 'arg1': 'local', 'con': False})
            if repo.get('return', 1) > 0 or len(repo.get('artifacts') or []) != 1:
                return self.cm.error('run-ai -l: cannot find the active home\'s local repository')
            category = self.cm.access({'category': 'category,dd9ea50e7f76467f', 'command': 'find',
                                       'arg1': LOG_CATEGORY, 'con': False})
            if category.get('return', 1) > 0 or not category.get('artifacts'):
                return self.cm.error('run-ai -l: cannot find the log category')
            a, cat = repo['artifacts'][0], category['artifacts'][0]
            cat_name = cat['cmeta_ref_parts']['artifact_alias']
            slices = (a.get('cmeta') or {}).get('sharding_slices', {}).get(LOG_CATEGORY.split(',')[1],
                                                                                     (cat.get('cmeta') or {}).get('sharding_slices'))
            r = self.cm.utils.files.apply_sharding_to_path(os.path.join(a['path'], cat_name), LOG_PROJECT, slices)
            if r['return'] > 0:
                return r
            base = r['sharded_path']

        name = datetime.datetime.now().strftime('%Y%m%d-%H%M') + ('.' + label if label else '')
        number = 1
        while True:
            path = os.path.join(base, name + ('-%d' % number if number > 1 else ''))
            if dry_run:
                if not os.path.lexists(path):
                    break
            else:
                try:
                    os.mkdir(path)
                    break
                except FileExistsError:
                    pass
            number += 1
        return {'return': 0, 'path': os.path.abspath(path)}

    def _confirm_new_ai(self, ctx, project_path, ai_root):
        """A first run outside cMeta needs consent before it creates its memory and records."""
        if os.path.exists(ai_root) or self._repo_meta(project_path):
            return {'return': 0}
        con = ctx['control'].get('con', False)
        if con:
            print('cMeta warning: this directory is outside a cMeta repository: %s' % project_path)
            print('cMeta info: run-ai will create: %s' % ai_root)
        if ctx['control'].get('quiet', False):
            return {'return': 0}
        if not con:
            return self.cm.error('run-ai would create "%s" outside cMeta; use -q to continue here, or -l for a scratch project' % ai_root)
        r = self.cm.utils.common.ask('Create "%s" and continue? [Y/n] ' % ai_root,
                                     how='-q to create it here, or -l for a scratch project')
        if r['return'] > 0:
            return r
        if r['answer'].strip().lower() not in ('', 'y', 'yes'):
            return self.cm.error('stopped: no !AI was created in "%s"' % project_path)
        return {'return': 0}

    @staticmethod
    def _new_stamp(log_dir, reserve):
        """The stamp that names the records of a run and, for a new conversation, the conversation: YYYYMMDD-HHMMSS,
        then -2, -3, ... when taken. Two runs of one project started within the same second (a script, two terminals)
        must not share it, so a run that writes records reserves it (reserve=True) by creating <stamp>.lock
        exclusively - one atomic step, which looking for the files first is not - and releases the lock once its run
        record holds the stamp. A lock left by a run that died is harmless (no later run takes a past second) and the
        next run clears it: one that is ten minutes older than the lock this run has just made - by the times the
        folder gives its files, not by this machine's clock, which a network share or a Windows drive inside WSL2
        does not keep. -> (stamp, lock file or '')."""
        base = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        n = 1
        while True:
            stamp = base if n == 1 else '%s-%d' % (base, n)
            n += 1
            if _glob(log_dir, stamp + '.*'):
                continue
            if not reserve:
                return stamp, ''
            lock = os.path.join(log_dir, stamp + STAMP_LOCK)
            try:
                os.makedirs(log_dir, exist_ok=True)
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            except OSError:
                return stamp, ''        # a log folder that cannot be written: the run says so when it writes there
            try:
                made = os.path.getmtime(lock)
            except OSError:
                return stamp, lock
            for old in _glob(log_dir, '*' + STAMP_LOCK):
                try:
                    if old != lock and made - os.path.getmtime(old) > 600:
                        os.remove(old)
                except OSError:
                    pass
            return stamp, lock

    @staticmethod
    def _release_stamp(lock, made=()):
        """Removes the lock of _new_stamp and, for a run that stops before writing anything, the folders the
        reservation created (made: the deepest first), when they are still empty."""
        if lock:
            try:
                os.remove(lock)
            except OSError:
                pass
        for d in made:
            try:
                os.rmdir(d)
            except OSError:
                pass

    # ------------------------------------------------------------------ the memory index
    @staticmethod
    def _memory_text(ai_root, limit=12000):
        """What a read-only harness (codex, agy, gemini, ...) is told about the project's memory: the index, else the
        list of memory files. Empty when there is nothing yet."""
        mem = os.path.join(ai_root, MEMORY_DIR)
        index = os.path.join(mem, INDEX_FILE)
        if os.path.isfile(index):
            with open(index, encoding='utf-8', errors='replace') as f:
                text = f.read().strip()
            if text:
                return ('Project memory (the index of %s/%s/%s of this cMeta artifact; read a file for the details):\n%s\n'
                        % (AI_DIR, MEMORY_DIR, INDEX_FILE, text[:limit]))
        files = sorted(os.path.basename(x) for x in _glob(mem, '*.md') if not x.endswith(INDEX_FILE))
        if files:
            return 'Project memory files in %s/%s/ of this cMeta artifact: %s\n' % (AI_DIR, MEMORY_DIR, ', '.join(files))
        return ''

    # ------------------------------------------------------------------ skills
    @staticmethod
    def _tree_hash(root):
        """A sha256 of a folder's files (their paths and contents, caches left out) - the same as import-ai's."""
        files = []
        for d, dirs, names in os.walk(root):
            dirs[:] = [x for x in dirs if x != '__pycache__']
            files += [os.path.join(d, n) for n in names if not n.endswith('.pyc')]
        h = hashlib.sha256()
        for fp in sorted(files, key=lambda x: os.path.relpath(x, root).replace('\\', '/')):
            h.update(os.path.relpath(fp, root).replace('\\', '/').encode('utf-8') + b'\0')
            with open(fp, 'rb') as f:
                h.update(f.read())
            h.update(b'\0')
        return h.hexdigest()

    @classmethod
    def _skill_drift(cls, skills_dir):
        """The copies in !AI/skills that went apart from the skill import-ai copied them from (its record
        !AI/skills/.sources.json), when that source is on this machine -> [(name, which changed since the import:
        'source', 'copy' or 'both', the source folder)]."""
        try:
            with open(os.path.join(skills_dir, SKILL_SOURCES_FILE), encoding='utf-8-sig') as f:
                sources = json.load(f)
        except (OSError, ValueError):
            return []
        out = []
        for name, rec in sorted(sources.items() if isinstance(sources, dict) else []):
            copy, src = os.path.join(skills_dir, name), str((rec or {}).get('source') or '')
            if not (src and os.path.isdir(copy) and os.path.isdir(src)):
                continue
            try:
                h_copy, h_src = cls._tree_hash(copy), cls._tree_hash(src)
            except OSError:
                continue
            if h_copy == h_src:
                continue
            out.append((name, 'source' if h_copy == rec.get('hash') else ('copy' if h_src == rec.get('hash') else 'both'), src))
        return out

    @staticmethod
    def _list_skills(skills_dir):
        """[(name, description, path of SKILL.md)] from <skills_dir>/<name>/SKILL.md (name and description from the
        front matter, else the folder name)."""
        out = []
        for fp in sorted(_glob(skills_dir, '*', 'SKILL.md')):
            name, desc = os.path.basename(os.path.dirname(fp)), ''
            try:
                with open(fp, encoding='utf-8-sig', errors='replace') as f:
                    head = f.read(4000)
                m = re.match(r'^---\s*\n(.*?)\n---', head, re.S)
                if m:
                    fm = yaml.safe_load(m.group(1)) or {}
                    if isinstance(fm, dict):
                        name = str(fm.get('name') or name)
                        desc = ' '.join(str(fm.get('description') or '').split())
            except Exception:
                pass
            out.append((name, desc, fp))
        return out

    @staticmethod
    def _plugin_name(alias):
        name = re.sub(r'[^A-Za-z0-9]+', '-', alias).strip('-').lower()
        return name or 'project'

    def _ensure_plugin(self, ai_root, alias, cref, apply):
        """!AI/.claude-plugin/plugin.json, so that claude loads !AI/skills with --plugin-dir !AI. -> (path, created)."""
        fp = os.path.join(ai_root, PLUGIN_DIR, PLUGIN_FILE)
        if os.path.isfile(fp):
            return fp, False
        if apply:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, 'w', encoding='utf-8', newline='\n') as f:
                json.dump({'name': self._plugin_name(alias), 'version': '0.1.0',
                           'description': 'The skills of the cMeta artifact %s (its %s/%s folder), written by run-ai' % (cref or alias, AI_DIR, SKILLS_DIR)},
                          f, indent=1)
                f.write('\n')
        return fp, True

    @staticmethod
    def _skills_text(label, skills):
        lines = ['## Skills of %s (read the SKILL.md of a skill before using it)' % label]
        for name, desc, fp in skills:
            lines.append('- %s: %s(%s)' % (name, (desc + ' ') if desc else '', fp.replace('\\', '/')))
        return '\n'.join(lines) + '\n'

    # ------------------------------------------------------------------ claude: the native memory, the settings
    def _seed_memory(self, project_path, mem_dir, apply):
        """The first run of a project (model A): when !AI/memory holds no memory yet and Claude's native folder for
        this path does, the native files are copied in, so nothing the user had is lost; the native folder is left as
        it is. -> (files copied, native dir)."""
        if _glob(mem_dir, '*.md'):
            return 0, ''
        for native in [os.path.join(d, MEMORY_DIR) for d in CONV.claude_project_dirs(project_path)]:
            files = sorted(_glob(native, '*.md'))

            # a folder that holds only the index (a pointer left behind when the memories moved elsewhere) has
            # nothing to seed
            if files and all(os.path.basename(f) == INDEX_FILE for f in files):
                files = []
            if files:
                if apply:
                    os.makedirs(mem_dir, exist_ok=True)
                    for f in files:
                        shutil.copy2(f, os.path.join(mem_dir, os.path.basename(f)))
                return len(files), native
        return 0, ''

    @staticmethod
    def _user_settings(extra):
        """A --settings <file-or-json> the user passed after "--": taken out of the flags and parsed, so that it can be
        merged with run-ai's own settings. -> (dict or None, the flags without it, warning or '')."""
        out, user, warn = [], None, ''
        k = 0
        while k < len(extra):
            x = extra[k]
            if x == '--settings' or x.startswith('--settings='):
                val = x.split('=', 1)[1] if '=' in x else (extra[k + 1] if k + 1 < len(extra) else '')
                k += 1 if '=' in x else 2
                try:
                    if os.path.isfile(val):
                        with open(val, encoding='utf-8') as f:
                            user = json.load(f)
                    else:
                        user = json.loads(val)
                except Exception as e:
                    warn = ('WARNING: the --settings passed after "--" could not be read (%s): it goes to claude as it is, '
                            'and run-ai adds no setting of its own (no memory in !AI)' % e)
                    out += [x] if '=' in x else [x, val]
                continue
            out.append(x)
            k += 1
        return user, out, warn

    @staticmethod
    def _claude_settings(mem_posix, user):
        """The settings of one run: the memory folder over what the user passed with --settings."""
        settings = dict(user or {})
        settings['autoMemoryDirectory'] = mem_posix
        return settings

    # ------------------------------------------------------------------ context: other artifacts' memory and skills, read-only
    def _find_artifact(self, cref):
        """'category::artifact' (alias or alias,UID on either side) -> (path, cref with UIDs), or (None, why)."""
        if '::' not in cref:
            return None, 'not a cRef (category::artifact)'
        cat, art = [x.strip() for x in cref.split('::', 1)]
        r = self.cm.access({'category': cat, 'command': 'find', 'arg1': art, 'con': False})
        arts = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
        if len(arts) != 1:
            return None, 'not found' if not arts else '%d artifacts match' % len(arts)
        a = arts[0]
        p = a.get('cmeta_ref_parts') or {}
        return os.path.normpath(a['path']), '%s,%s::%s,%s' % (p.get('category_alias', cat), p.get('category_uid', ''),
                                                               p.get('artifact_alias', art), p.get('artifact_uid', ''))

    @staticmethod
    def _read_desc(path):
        """The _desc.yaml or _desc.json of an artifact folder, or {}."""
        for fn in ('_desc.yaml', '_desc.json'):
            fp = os.path.join(path, fn)
            if os.path.isfile(fp):
                try:
                    with open(fp, encoding='utf-8') as f:
                        d = yaml.safe_load(f) if fn.endswith('.yaml') else json.load(f)
                except Exception:
                    return {}
                return d if isinstance(d, dict) else {}
        return {}

    def _desc_connections(self, project_path):
        """The connections of the project, from its _desc.yaml or _desc.json (the knowledge graph's own links)."""
        return [str(x) for x in (self._read_desc(project_path).get('connections') or []) if x]

    @staticmethod
    def _uses_entries(value):
        """An `ai_uses`-style value -> [(cref, note)]: a list of cRef strings or {cref, note} dicts, or one string with
        cRefs separated by ";" (what "cx config set ... --meta.<key>=<a>;<b>" gives: cRefs contain commas)."""
        if isinstance(value, (str, dict)):
            value = [value]
        out = []
        for e in value or []:
            if isinstance(e, dict):
                if e.get('cref'):
                    out.append((str(e['cref']).strip(), str(e.get('note') or '')))
            elif e:
                out += [(x.strip(), '') for x in re.split(r'[;\n]', str(e)) if x.strip()]
        return out

    def _ai_uses(self, path):
        """The `ai_uses` list of an artifact's _desc -> [(cref, note)]; an entry is a cRef string or {cref, note}."""
        return self._uses_entries(self._read_desc(path).get(AI_USES_KEY))

    @staticmethod
    def _repo_meta(project_path):
        """The _cmr.yaml / _cmr.json of the repository the project lives in (the first one found walking up from the
        project folder) -> dict, or {}."""
        d = os.path.normpath(project_path)
        while True:
            for fn in ('_cmr.yaml', '_cmr.json'):
                fp = os.path.join(d, fn)
                if os.path.isfile(fp):
                    try:
                        with open(fp, encoding='utf-8') as f:
                            meta = yaml.safe_load(f) if fn.endswith('.yaml') else json.load(f)
                    except Exception:
                        return {}
                    return meta if isinstance(meta, dict) else {}
            parent = os.path.dirname(d)
            if parent == d:
                return {}
            d = parent

    def _repo_ai_uses(self, project_path):
        """The repository-wide default: an `ai_uses` list in the _cmr.yaml / _cmr.json of the repository the project
        lives in -> [(cref, note)]. Every artifact of that repository then reads those artifacts' memory and skills
        without a list of its own (all the work folders of a private repository read their organisation, say)."""
        return self._uses_entries(self._repo_meta(project_path).get(AI_USES_KEY))

    def _saved_run_config(self, project, log_project, l, space, ai_dir):
        """The run_ai_config of the project a run will take, its values as words: {} for a scratch workspace (-l), a
        folder that is no cMeta artifact, or a project without one."""
        if (log_project is not None and log_project is not False) or (l is not None and l is not False):
            return {}
        r = self._resolve_project(project, False, '', ai_dir)
        if isinstance(r, dict) or not r[1]:
            return {}
        cfg = self._read_desc(r[0]).get(RUN_AI_CONFIG_KEY)
        if not isinstance(cfg, dict):
            return {}
        out = {k: str(v).strip() for k, v in cfg.items() if v is not None and not isinstance(v, dict) and str(v).strip()}
        if isinstance(cfg.get('last_seen'), dict):
            out['last_seen'] = cfg['last_seen']           # what the last run's session ran with: for a note, never a flag
        return out

    def _record_run_config(self, project_path, values):
        """run_ai_config of the project's _desc.yaml set to what this run is made with, when it differs (only that block
        changes: run_ai_config_text; its last_seen stays). -> a note for the run, or '' when nothing changed."""
        values = {k: str(v) for k, v in values.items() if v}
        yaml_path = os.path.join(project_path, '_desc.yaml')
        if not os.path.isfile(yaml_path) and os.path.isfile(os.path.join(project_path, '_desc.json')):
            return "%s not recorded: the project's _desc is JSON (YAML is the rule: a _desc.yaml in its place keeps it)" % RUN_AI_CONFIG_KEY
        cfg = self._read_desc(project_path).get(RUN_AI_CONFIG_KEY)
        cfg = cfg if isinstance(cfg, dict) else {}
        old = {k: str(v) for k, v in cfg.items() if v and not isinstance(v, dict)}
        if old == values:
            return ''
        try:
            with open(yaml_path, encoding='utf-8', newline='') as f:
                text = f.read()
        except OSError:
            text = ''
        tmp = yaml_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            f.write(run_ai_config_text(text, dict(values, last_seen=cfg.get('last_seen'))))
        os.replace(tmp, yaml_path)
        return "%s of the project's _desc.yaml: %s" % (RUN_AI_CONFIG_KEY, ', '.join('%s %s' % (k, v) for k, v in values.items()))

    def _record_last_seen(self, project_path, harness, seen):
        """run_ai_config.last_seen of the project's _desc.yaml (2026-11-03): the harness, model and effort its last run's
        session says it ran with (CONV.seen_in_session) and since when - shown by the next run, never passed to the
        harness (what a run is given stays run_ai_config.model / effort). Written when they change, so that a plain
        run does not rewrite the file. -> a note, or '' when nothing changed or nothing is known."""
        yaml_path = os.path.join(project_path, '_desc.yaml')
        if not (seen or {}).get('model') or not os.path.isfile(yaml_path):
            return ''
        cfg = self._read_desc(project_path).get(RUN_AI_CONFIG_KEY)
        cfg = cfg if isinstance(cfg, dict) else {}
        new = {'harness': CONV.harness_key(harness), 'model': seen['model'], 'effort': seen.get('effort') or '',
               'since': seen.get('since') or CONV.now_iso()}
        old = cfg.get('last_seen') if isinstance(cfg.get('last_seen'), dict) else {}
        if all(str(old.get(k) or '') == str(new[k]) for k in ('harness', 'model', 'effort')):
            return ''
        with open(yaml_path, encoding='utf-8', newline='') as f:
            text = f.read()
        flat = {k: str(v) for k, v in cfg.items() if v and not isinstance(v, dict)}
        tmp = yaml_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            f.write(run_ai_config_text(text, dict(flat, last_seen=new)))
        os.replace(tmp, yaml_path)
        return '%s.last_seen of the project\'s _desc.yaml: %s, model %s%s (what the session ran with)' % (
            RUN_AI_CONFIG_KEY, new['harness'], new['model'], ', effort ' + new['effort'] if new['effort'] else '')

    def _run_ai_config(self):
        """The data of the config artifact task-run-ai, read without creating it ("config get" would) -> dict."""
        try:
            r = self.cm.access({'category': CONFIG_CATEGORY, 'command': 'read', 'arg1': CONFIG_ARTIFACT, 'con': False})
            cfg = r.get('config_cmeta', {}) if r.get('return', 1) == 0 else {}
            return cfg if isinstance(cfg, dict) else {}
        except Exception:
            return {}

    def _after_run(self, project_path, cref, conv_id, harness, session, sources, log_dir):
        """This machine's commands after a run with a conversation (2027-01-02, the owner: the session file of a
        project kept whole whatever the harness): the key after_run of the config artifact task-run-ai,
        {<name>: {"command": [<word>, ...], "when_context": [<cRef with its UID>, ...], "timeout": <seconds>}}.
        A word may hold {project} {conversation} {harness} {session} {log} {python} and a path {{{<cRef>}}}/<path>
        (found through the engine, as utils find_by_cid does); when_context: only after a run whose project or context
        is one of these artifacts, compared by their UIDs. The command runs in the project's folder with no input,
        its output kept; it never changes how the run ended. -> [notes for the run's record]."""
        entries = self._run_ai_config().get(CONFIG_AFTER_RUN_KEY)
        if not isinstance(entries, dict) or not entries:
            return []
        import subprocess
        try:
            from cmeta.utils.sys import decode_output
        except ImportError:                                     # (an engine before decode_output)
            decode_output = lambda b: b.decode('utf-8', 'replace')
        here = {self._cref_parts(s.get('label') or '')[3] for s in sources or []} | {self._cref_parts(cref or '')[3]}
        here.discard('')
        values = {'project': project_path, 'conversation': conv_id or '', 'harness': harness or '', 'session': session or '',
                  'log': log_dir or '', 'python': sys.executable}
        notes = []
        for name, entry in sorted(entries.items()):
            entry = entry if isinstance(entry, dict) else {'command': entry}
            words = entry.get('command')
            words = [words] if isinstance(words, str) else words
            if not isinstance(words, list) or not words:
                notes.append('after_run %s: no command - nothing run' % name)
                continue
            wanted = entry.get('when_context')
            if wanted:
                wanted = [wanted] if isinstance(wanted, str) else wanted
                uids = [self._cref_parts(w)[3] for w in wanted]
                if not all(uids):
                    notes.append('after_run %s: when_context names an artifact without its UID - nothing run' % name)
                    continue
                if not here & set(uids):
                    continue                                    # (not for this run: no note)
            argv, missing = [], []
            for w in words:
                w = str(w)
                for m in re.findall(r'\{\{\{[^{}]+\}\}\}[^\s"\']*', w):
                    r = self.cm.access({'category': 'utils', 'command': 'find_by_cid', 'arg1': m, 'con': False})
                    if r.get('return', 1) == 0 and r.get('path'):
                        w = w.replace(m, r['path'])
                    else:
                        missing.append(m)
                for k in AFTER_RUN_NAMES:
                    w = w.replace('{%s}' % k, values[k])
                argv.append(w)
            if missing:
                notes.append('after_run %s: not found on this machine: %s - nothing run' % (name, ', '.join(missing)))
                continue
            try:
                timeout = float(entry.get('timeout') or AFTER_RUN_TIMEOUT)
            except (TypeError, ValueError):
                timeout = AFTER_RUN_TIMEOUT
            t0 = time.monotonic()
            try:
                pr = subprocess.run(argv, cwd=project_path, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                notes.append('after_run %s: stopped after %.0f s' % (name, timeout))
                continue
            except OSError as e:
                notes.append('after_run %s: could not start (%s)' % (name, e))
                continue
            said = [x.strip() for x in (decode_output(pr.stdout) + '\n' + decode_output(pr.stderr)).splitlines() if x.strip()]
            notes.append('after_run %s: %s in %.1f s%s' % (name, 'done' if pr.returncode == 0 else 'exit code %s' % pr.returncode,
                                                          time.monotonic() - t0, (' - ' + said[-1][:300]) if said else ''))
        return notes

    @staticmethod
    def _cref_parts(c):
        """'category[,UID]::artifact[,UID]' -> (category alias, category UID, artifact alias, artifact UID), lower case;
        an alias may contain commas, so a UID is the part after the last one when it is a UID (either case)."""
        cat, _, art = str(c).partition('::')
        cat, art = parse_cmeta_name(cat).get('name') or {}, parse_cmeta_name(art).get('name') or {}
        return (str(cat.get('alias') or '').lower(), cat.get('uid') or '',
                str(art.get('alias') or '').lower(), art.get('uid') or '')

    @classmethod
    def _cref_matches(cls, key, cref):
        """Does a cRef key (UIDs optional on either side) name the artifact `cref`?"""
        k, c = cls._cref_parts(key), cls._cref_parts(cref)
        same_cat = (k[1] and k[1] == c[1]) or (k[0] and k[0] == c[0])
        same_art = (k[3] and k[3] == c[3]) or (k[2] and k[2] == c[2])
        return bool(same_cat and same_art)

    def _local_ai_uses(self, project_path, cref):
        """This machine's mapping: the key local_ai_uses of the config artifact task-run-ai, {<key>: <cref>[;<cref>] or
        a list}, where <key> is the project's repository (alias,UID; alias; UID) or the project itself (its cRef, UIDs
        optional; or its UID). The CLI splits a key at its dots ("--meta.local_ai_uses.<key>=..."), so nested levels
        are joined back with dots. -> [(cref, note, key)]."""
        mapping = self._run_ai_config().get(LOCAL_AI_USES_KEY)
        if not isinstance(mapping, dict) or not mapping:
            return []
        flat = {}

        def walk(d, prefix):
            for k, v in d.items():
                key = '%s.%s' % (prefix, k) if prefix else str(k)
                if isinstance(v, dict) and 'cref' not in v:
                    walk(v, key)
                else:
                    flat[key] = v
        walk(mapping, '')
        repo = str(self._repo_meta(project_path).get('artifact') or '').strip()
        named = parse_cmeta_name(repo).get('name') or {}      # alias,UID: an alias may hold commas, a UID only follows the last one
        repo_keys = {x.strip().lower() for x in (repo, named.get('alias') or '', named.get('uid') or '') if x.strip()}
        art_uid = self._cref_parts(cref)[3] if cref else ''
        out = []
        for key, value in flat.items():
            k = key.strip().lower()
            if k in repo_keys or (art_uid and k == art_uid) or ('::' in k and cref and self._cref_matches(k, cref)):
                out += [(c, n, key) for c, n in self._uses_entries(value)]
        return out

    @staticmethod
    def _context_items(context):
        """--context -> its entries: separated by ";" (or new lines) - never by ",", which cRefs and folder names
        contain; a list (--context,=...) is taken as it is."""
        items = context if isinstance(context, (list, tuple)) else re.split(r'[;\n]', str(context or ''))
        return [str(x).strip() for x in items if str(x).strip()]

    def _context_crefs(self, item):
        """A --context entry -> the cRefs it names: a cRef as it is; a template alias or an artifact alias through
        the engine's `utils ai_context` (the rule of `cx <category> add -ai`); the entry itself when the engine has
        no such command (before cMeta 0.38.0) or cannot resolve it."""
        if '::' in item or os.sep in item or '/' in item:
            return [item]
        try:
            r = self.cm.access({'category': 'utils', 'command': 'ai_context', 'names': item, 'con': False})
        except Exception:
            return [item]
        if r.get('return', 1) == 0 and r.get('crefs'):
            return list(r['crefs'])
        return [item]

    def _context_sources(self, project_path, context, depth, limit, skip_ai_uses=False, project_cref=''):
        """--context entries (a cRef, or claude:<folder> for the memory Claude Code keeps for a folder), then the
        project's `ai_uses` - its own list, the default of its repository's _cmr.yaml, this machine's mapping (config
        task-run-ai, local_ai_uses) - followed transitively to `depth` (what they use, what those use ...). Kept: the
        ones that hold memory or skills; the others are listed as skipped, with the reason.
        -> (sources, skipped: [(label, why)])."""
        try:
            limit = int(limit)              # a string when it comes from the command line
        except (TypeError, ValueError):
            limit = 20
        wanted = []
        for item in self._context_items(context):
            if item.lower().startswith('claude:'):
                wanted.append((item, 'claude', item.split(':', 1)[1].strip(), 0))
            else:
                # a template alias (template: ai_uses: {alias} in an artifact's meta - what `cx <category> add -ai`
                # takes) or an artifact alias in any category: the engine's resolver (cx utils ai_context, cMeta dev
                # of 2026-11-02) gives the full cRef; an engine without it, or a name it cannot resolve, leaves the
                # entry as typed for _find_artifact
                for spec in self._context_crefs(item):
                    wanted.append((item, 'context', spec, 1))
        if not skip_ai_uses:
            wanted += [(c, 'ai_uses', c, 1) for c, note in self._ai_uses(project_path)]
            wanted += [(c, 'ai_uses, repository default', c, 1) for c, note in self._repo_ai_uses(project_path)]
            wanted += [(c, 'ai_uses, machine-local: %s' % key, c, 1) for c, note, key in self._local_ai_uses(project_path, project_cref)]
        sources, skipped, seen = [], [], {os.path.normcase(os.path.normpath(project_path))}
        k = 0
        while k < len(wanted):
            label, kind, spec, level = wanted[k]
            k += 1
            skills, plugin = [], ''
            if kind == 'claude':
                dirs = [os.path.join(d, MEMORY_DIR) for d in CONV.claude_project_dirs(spec)]
                dirs = [d for d in dirs if _glob(d, '*.md')]
                if not dirs:
                    skipped.append((label, 'no native Claude memory for that folder'))
                    continue
                root = mem = dirs[0]
            else:
                path, info = self._find_artifact(spec)
                if not path:
                    skipped.append((label, info))
                    continue
                if os.path.normcase(path) in seen:
                    continue        # the project itself, or a source already taken
                root, label = path, info
                mem = os.path.join(path, AI_DIR, MEMORY_DIR)
                skills = self._list_skills(os.path.join(path, AI_DIR, SKILLS_DIR))
                if skills and os.path.isfile(os.path.join(path, AI_DIR, PLUGIN_DIR, PLUGIN_FILE)):
                    plugin = os.path.join(path, AI_DIR)
                if (kind == 'context' or kind.startswith('ai_uses')) and level < depth:
                    # what this source uses comes next, one level deeper (its own list, its repository's default and
                    # this machine's mapping)
                    wanted += [(c, 'ai_uses', c, level + 1) for c, note in self._ai_uses(path) + self._repo_ai_uses(path)]
                    wanted += [(c, 'ai_uses', c, level + 1) for c, note, key in self._local_ai_uses(path, info)]
            if os.path.normcase(root) in seen:
                continue
            seen.add(os.path.normcase(root))
            if len(sources) >= limit:
                skipped.append((label, 'over --context_limit=%d' % limit))
                continue
            # an artifact without memory or skills (no !AI yet) is a plain source (2026-11-10, the user: "quick add of
            # various other artifacts without context but just to use them quickly" - a page's category, a tool ...):
            # the harness is told where it is and what it is, and may read its folder; nothing of it is staged or guarded
            plain = kind != 'claude' and not _glob(mem, '*.md') and not skills
            source = {'label': label, 'kind': kind if not kind.startswith('ai_uses') or level == 1 else ('%s, depth %d' % (kind, level)),
                      'root': root, 'memory_dir': mem, 'has_memory': bool(_glob(mem, '*.md')), 'skills': skills, 'plugin': plugin}
            if plain:
                meta = self._meta_of(root)
                source.update(plain=True, name=str(meta.get('name') or '').strip(), desc=str(meta.get('desc') or '').strip())
            sources.append(source)
        return sources, skipped

    @staticmethod
    def _meta_of(path):
        """The _cmeta.yaml or _cmeta.json of an artifact folder (what it is: its name, its desc), or {}."""
        for fn in ('_cmeta.yaml', '_cmeta.json'):
            fp = os.path.join(path, fn)
            if os.path.isfile(fp):
                try:
                    with open(fp, encoding='utf-8') as f:
                        d = yaml.safe_load(f) if fn.endswith('.yaml') else json.load(f)
                except Exception:
                    return {}
                return d if isinstance(d, dict) else {}
        return {}

    # ------------------------------------------------------------------ used artifacts: proposals and the guard (pending.py)
    @staticmethod
    def _stage_sources(sources, ai_root):
        """Give every used artifact its staging folder under the project's !AI/pending (kept in the source dict for
        the context text) -> [{label, key, ai}] for pending.py. A folder's native Claude memory (--context=claude:...)
        is no artifact: it gets none."""
        guarded, taken = [], set()
        for s in sources:
            if s['kind'] == 'claude' or s.get('plain'):
                continue        # a plain artifact (no !AI) has nothing to stage or guard
            key = PEND.stage_key(s['label'], s['root'])
            n = 2
            while key in taken:                     # two artifacts with one alias and no UID
                key, n = '%s-%d' % (PEND.stage_key(s['label'], s['root']), n), n + 1
            taken.add(key)
            s['stage_dir'] = os.path.join(ai_root, PEND.PENDING_DIR, key)
            guarded.append({'label': s['label'], 'key': key, 'ai': os.path.join(s['root'], AI_DIR)})
        return guarded

    @staticmethod
    def _ask(question):
        """The user's answer to a question on the terminal, lower case ('' when there is none or on Ctrl+C)."""
        try:
            return input(question).strip().lower()
        except (Exception, KeyboardInterrupt):
            return ''

    def _pending(self, ai_root, log_dir, project, guarded, apply, no_question, con, space, stamp):
        """--pending / --apply_pending: the changes staged under the project's !AI/pending for the artifacts it uses.
        Listing shows every difference; applying asks once per artifact - all its changes, or one question per change
        ("e") - (no question with -q or --yes; without a terminal and without them nothing is applied) and leaves a
        record in the artifact's !AI/log."""
        pending_root = os.path.join(ai_root, PEND.PENDING_DIR)
        targets, unknown = PEND.staged(pending_root, guarded)
        text = []

        def say(line=''):
            text.append(line)
            if con:
                print(space + line)

        say('')
        say('RUN-AI: changes staged for the artifacts this project uses (%s)' % pending_root)
        if not targets and not unknown:
            say('  none')
        listed, applied, left = [], [], []
        terminal = bool(getattr(sys.stdin, 'isatty', lambda: False)())
        for t in targets:
            say('')
            say('  %s' % t['label'])
            say('    in %s' % t['ai'])
            for line in t['note'].splitlines()[:12]:
                say('    note: %s' % line)
            for item in t['items']:
                say('    %-7s %s' % ((item['action'] or 'refused').upper(), item['rel']))
                for line in PEND.diff(item):
                    say('    ' + line)
                listed.append({'label': t['label'], 'rel': item['rel'], 'action': item['action'] or 'refused', 'problem': item['problem']})
            if not apply:
                continue
            todo = [i for i in t['items'] if not i['problem'] and i['action'] != 'same']
            for item in t['items']:
                if not item['problem'] and item['action'] == 'same':
                    PEND.clear(item, t['dir'])              # the artifact has it already
            if todo:
                if no_question:
                    chosen = todo
                elif not (con and terminal):
                    chosen = []
                    say('    not applied: there is nobody to ask (-q or --yes applies without a question)')
                else:
                    # all of an artifact's changes at once, or one question per change
                    answer = self._ask('%s    Apply %d change(s) to %s? [y]es, all / [e]ach, one by one / [N]o ' % (space, len(todo), t['label']))
                    if answer in ('e', 'each'):
                        chosen = [i for i in todo if self._ask('%s      %s %s? [y/N] ' % (space, i['action'].upper(), i['rel'])) in ('y', 'yes')]
                    else:
                        chosen = todo if answer in ('y', 'yes') else []
                kept = [i for i in todo if i not in chosen]
                if kept:
                    left += [{'label': t['label'], 'rel': i['rel'], 'action': i['action']} for i in kept]
                    say('    left staged: %s' % ('all' if not chosen else ', '.join(i['rel'] for i in kept)))
                if not chosen:
                    PEND.finish_target(t['dir'], pending_root)
                    continue
                records = []
                for item in chosen:
                    try:
                        r = PEND.apply(item)
                    except OSError as e:
                        say('    FAILED  %s: %s' % (item['rel'], e))
                        left.append({'label': t['label'], 'rel': item['rel'], 'action': item['action']})
                        continue
                    if r:
                        records.append(r)
                        PEND.clear(item, t['dir'])
                if records:
                    fp = PEND.record_applied(t['ai'], stamp, project, records)
                    say('    applied %d change(s); the record: %s' % (len(records), fp))
                    applied += [dict(r, label=t['label']) for r in records]
            PEND.finish_target(t['dir'], pending_root)
        for key in unknown:
            say('  %s: no artifact this project uses has that name - left alone' % key)
        todo_n = sum(1 for x in listed if x['action'] not in ('same', 'refused'))
        if not apply and todo_n:
            say('')
            say('  "cxt run-ai --apply_pending" shows them again and applies them on your word')
        if applied and log_dir:
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, '%s.apply_pending.md' % stamp), 'w', encoding='utf-8', newline='\n') as f:
                f.write('# run-ai %s - changes applied to used artifacts on the user\'s word\n\n' % stamp)
                f.write(''.join('- %s: %s `%s`\n' % (a['label'], a['action'], a['rel']) for a in applied))
        return {'return': 0, 'pending': listed, 'applied': applied, 'left': left, 'unknown': unknown, 'text': '\n'.join(text) + '\n'}

    # ------------------------------------------------------------------ the context estimate
    @staticmethod
    def _estimate(parts):
        """[(label, text, note)] -> [(label, tokens, note)], total; tokens = chars / TOKEN_CHARS, rounded up."""
        rows, total = [], 0
        for label, text, note in parts:
            n = -(-len(text or '') // TOKEN_CHARS)
            if n or label == 'prompt':
                rows.append((label, n, note))
            total += n
        return rows, total

    def _token_limit(self, max_context_tokens):
        """--max_context_tokens, else the config task-run-ai (max_context_tokens), else the older key of the config
        "default" (run_ai_max_context_tokens), else the default -> (limit, where it came from)."""
        if max_context_tokens:
            return int(max_context_tokens), '--max_context_tokens'
        try:
            n = self._run_ai_config().get(CONFIG_TOKENS_KEY)
            if n:
                return int(n), 'config %s %s' % (CONFIG_ARTIFACT, CONFIG_TOKENS_KEY)
            r = self.cm.access({'category': CONFIG_CATEGORY, 'command': 'read', 'arg1': 'default', 'con': False})
            cfg = r.get('config_cmeta', {}) if r.get('return', 1) == 0 else {}
            if isinstance(cfg, dict) and cfg.get(CONFIG_MAX_TOKENS_KEY):
                return int(cfg[CONFIG_MAX_TOKENS_KEY]), 'config default %s' % CONFIG_MAX_TOKENS_KEY
        except Exception:
            pass
        return DEFAULT_MAX_CONTEXT_TOKENS, 'default (cx config set %s --meta.%s=<n> changes it)' % (CONFIG_ARTIFACT, CONFIG_TOKENS_KEY)

    def _cache_line(self, harness, conv):
        """"last turn N min ago" and, for a harness with a known prompt-cache TTL, whether the context is probably warm."""
        runs = (conv or {}).get('runs') or []
        last = (runs[-1].get('finished') or runs[-1].get('started')) if runs else ''
        if not last:
            return ''
        try:
            minutes = (datetime.datetime.now() - datetime.datetime.fromisoformat(last)).total_seconds() / 60.0
        except Exception:
            return ''
        ttl = self._harness_value(harness, 'cache_ttl_minutes', CACHE_TTL_MINUTES)
        text = 'last turn %s ago' % ('%.0f min' % minutes if minutes < 120 else '%.1f h' % (minutes / 60))

        # the lifetime that run itself asked for (--prompt_cache_minutes, recorded with it) says more than the table
        asked = runs[-1].get(CONFIG_PROMPT_CACHE_KEY)
        if isinstance(asked, int) and not isinstance(asked, bool) and asked > 0 and runs[-1].get('harness') == harness:
            text += '; the harness\'s prompt cache is probably %s (that run asked for %d min)' % (
                'still warm' if minutes <= asked else 'cold', asked)
        elif ttl:
            text += '; the harness\'s prompt cache is probably %s (TTL %d min%s)' % (
                'still warm' if minutes <= ttl else 'cold', ttl, ', 60 with extended caching' if CONV.harness_key(harness) == 'claude' else '')
        return text

    @staticmethod
    def _render_context(sources, skills_too, writable=False):
        """One Markdown text: per source its memory index, the links turned into absolute paths so that a memory can
        be read from the project (the agent is given access to those folders); the skills of the sources whose plugin
        is not loaded natively (skills_too: all sources). writable: this run may change them directly (--write=all)."""
        lines = ["# Context from other cMeta artifacts (%s). This project's own memory is in %s/%s/." % (
            'this run may change their memory and skills directly' if writable else 'read-only', AI_DIR, MEMORY_DIR), '']
        for s in sources:
            lines += ['## %s' % s['label']]
            if s.get('plain'):
                # an artifact without memory or skills: what it is and where, so that the agent works with it at once
                # instead of searching for it (its folder may be read; it is not a place for this project's own notes)
                lines += ['a cMeta artifact this project works with (no %s memory or skills of its own): its folder on this '
                          'machine is %s - read its files there; what you keep for yourself stays in this project\'s %s.' % (
                              AI_DIR, s['root'].replace('\\', '/'), AI_DIR)]
                if s.get('name'):
                    lines += ['name: %s' % s['name']]
                if s.get('desc'):
                    lines += ['desc: %s' % s['desc']]
                lines.append('')
                continue
            if s.get('stage_dir') and not writable:
                lines += ['read-only; a change to it is proposed under: %s/' % s['stage_dir'].replace('\\', '/')]
            if s['has_memory']:
                lines += ['memory folder: %s' % s['memory_dir'].replace('\\', '/'), '']
                index = os.path.join(s['memory_dir'], INDEX_FILE)
                if os.path.isfile(index):
                    with open(index, encoding='utf-8', errors='replace') as f:
                        for line in f.read().splitlines():
                            lines.append(re.sub(r'\]\(([^)/\\:]+\.md)\)',
                                                lambda m, d=s['memory_dir']: '](%s)' % os.path.join(d, m.group(1)).replace('\\', '/'), line))
                else:
                    lines += ['- %s' % fp.replace('\\', '/') for fp in sorted(_glob(s['memory_dir'], '*.md'))]
                lines.append('')
            if s['skills'] and (skills_too or not s['plugin']):
                lines += ['skills (read the SKILL.md of a skill before using it):']
                lines += ['- %s: %s(%s)' % (n, (d + ' ') if d else '', fp.replace('\\', '/')) for n, d, fp in s['skills']]
                lines.append('')
        return '\n'.join(lines) + '\n'

    def _test_place(self):
        """This machine's test place and its days (the task test-session --where, 2026-12-12): {'place', 'keep_days'}, or
        {} when the machine declares none or the task cannot say."""
        try:
            r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'test-session,33b25e8340de4d8e',
                                'where': True, 'con': False, 'quiet': True})
        except Exception:
            return {}
        return r if r.get('return') == 0 and r.get('place') else {}

    @staticmethod
    def _orientation(ai_root, conv, conv_how, log_dir, own_skills, sources=(), guard='ask', own_workspace='', write='ask',
                     conflicts=(), elsewhere=(), test_place=None):
        """What every harness is told first: where this project keeps its memory, skills and conversations, and which
        conversation this run is - so that "what was our last conversation?" is answered from !AI/log and not from the
        harness's own history (~/.claude/projects, CODEX_HOME, ...) - and how a change to a used artifact is proposed
        (guard "keep": that it may be made directly). own_workspace: the harness works in a folder of its own, not in
        the project (OpenClaw), and is told where the project is. write "none": the run is read-only. conflicts: the
        files of !AI the sync kept two versions of [(path under !AI, [copies])]; elsewhere: the runs of this project
        recorded as running on other machines."""
        posix = ai_root.replace('\\', '/')
        lines = ['# This project is run through cMeta run-ai']
        if write == 'none':
            lines.append('- This run is read-only (--write=none): change no file - not in the project, not in its %s folder, nowhere '
                         'else - and run no command that changes anything. Answer from what you read, and say what you would change.' % AI_DIR)
        if own_workspace:
            lines.append('- The project folder is %s. You work in a workspace of your own (%s), not in it: read and write the '
                         'files of the project by their absolute paths in that folder, and keep nothing of the project in your '
                         'workspace.' % (os.path.dirname(posix), own_workspace))
        lines.append('- Its memory is %s/%s/ (MEMORY.md is the index)%s.' % (
            posix, MEMORY_DIR, ('; its skills are in %s/%s/' % (posix, SKILLS_DIR)) if own_skills else ''))
        with_ai = [s for s in sources if not s.get('plain')]
        plain = [s for s in sources if s.get('plain')]
        if with_ai:
            lines.append('- It also reads%s the memory and skills of the artifacts it uses (its `%s`: the list of its _desc, '
                         'its repository\'s default, this machine\'s mapping; and --context; their indexes follow below): %s.' % (
                             ' - and in this run may change -' if guard == 'keep' else ', read-only,',
                             AI_USES_KEY, '; '.join(s['label'] for s in with_ai)))
        if plain:
            lines.append('- It works with these artifacts too, which have no %s memory or skills yet (its `%s` names them; their '
                         'folders on this machine follow below - go to them, do not search for them): %s.' % (
                             AI_DIR, AI_USES_KEY, '; '.join(s['label'] for s in plain)))
        if sources:
            if guard == 'keep':
                lines.append('- This run has write access to those artifacts (--write=all): change their memory and skills where they '
                             'are, when it serves the request. Keep the format of the files (a memory is one fact in a Markdown file '
                             'with its front matter; a skill is a folder with a SKILL.md) and keep each %s index in step with its '
                             'files. run-ai lists what changed after the run, records it in the artifact\'s %s/%s and keeps the '
                             'versions before the run.' % (INDEX_FILE, AI_DIR, LOG_DIR))
            elif write == 'none':
                pass        # a read-only run stages no proposal either: it says what it would change
            elif any(s.get('stage_dir') for s in sources):
                lines.append('- Read-only means: never create, edit or delete a file in those artifacts, with any tool. To change their '
                             'memory or skills, write the new version under this project\'s own %s/%s/<the folder named for that '
                             'artifact below>/, with the path the file has under the artifact\'s %s: memory/<name>.md or '
                             'skills/<skill>/SKILL.md (the whole file, new or replacing), <file>.append (lines to add to an existing '
                             'file, e.g. memory/%s.append), an empty <file>.delete (remove that file), and _note.md (why). Then tell '
                             'the user to run "cxt run-ai --apply_pending": run-ai shows each difference and applies it on their word.%s' % (
                                 posix, PEND.PENDING_DIR, AI_DIR, INDEX_FILE,
                                 {'ask': ' A direct change is shown to the user after the run and, unless they keep it, undone and turned into such a proposal.',
                                  'restore': ' A direct change is undone after the run and turned into such a proposal.',
                                  'report': ' A direct change is reported to the user after the run.'}.get(guard, '')))
        if conv is None:
            lines.append('- No conversation is recorded for this run (--no_log).')
        else:
            runs = conv.get('runs') or []
            lines.append('- run-ai records every conversation with this project in %s/%s/<id>.conversation.json and its transcript in '
                         '<id>.transcript.md. This run %s conversation %s%s.' % (
                             posix, LOG_DIR, 'starts the new' if conv_how == 'new' else 'continues the',
                             conv['id'], (' (started %s, %d run(s) before this one)' % (
                                 (conv.get('started') or '')[:16], len(runs))) if conv_how != 'new' else ''))

            # a title is the first words of a conversation's first request: it is quoted to tell conversations apart,
            # and must not read as a request of this run (the title of the current conversation is left out: the
            # harness has that conversation, or is handed its transcript)
            others = [c for c in CONV.list_conversations(log_dir) if c['id'] != conv['id']][:6]
            if others:
                lines.append('- Other conversations with this project, newest first. The quoted words are how each one began - they '
                             'tell the conversations apart and are not requests of this run; the transcript has the details:')
                for c in others:
                    last = (c.get('runs') or [{}])[-1]
                    lines.append('  - %s: "%s" - %d run(s), last %s -> %s/%s/%s.transcript.md' % (
                        c['id'], c.get('title') or '', len(c.get('runs') or []), (last.get('finished') or last.get('started') or '')[:16], posix, LOG_DIR, c['id']))
            else:
                lines.append('- There is no earlier conversation recorded for this project: this one is the first.')
            lines.append('- A question about a previous conversation is answered from those transcripts, never from the harness\'s own '
                         'session history (~/.claude/projects, CODEX_HOME, ...), which is not the record of this project.')
        lines.append('- What you keep for yourself - memories, skills, logs, notes and scratch files of the work - stays in the '
                     'project\'s %s folder, never in the user\'s home: a new memory is a Markdown file in %s/%s/ with a line added '
                     'to MEMORY.md (Claude Code does this by itself there); a new skill is %s/%s/<name>/SKILL.md (loaded on the '
                     'next run), not ~/.claude/skills or .claude/skills.' % (AI_DIR, posix, MEMORY_DIR, posix, SKILLS_DIR))
        # a result is the artifact's, not the AI's (2026-11-03: a session's final message for the user landed in !AI)
        lines.append('- What the user asks you to produce - a document, a message, a report, code or data meant as part of this '
                     'artifact - goes into the artifact\'s own folder (%s) or a sub-folder there, beside its other files, not into '
                     '%s, unless the user names another place.' % (os.path.dirname(ai_root).replace('\\', '/'), AI_DIR))
        # one session file per artifact (2026-12-20, the owner): a file per day scattered the notes and decisions of a long
        # session; one file is searched at once and can be opened through cserver for the artifact
        lines.append('- The session file of this artifact is %s/%s: ONE Markdown file for all its conversations and days - a '
                     'heading `# AI session - YYYY-MM-DD` opens each new day, and the file is only added to. When the user\'s rules '
                     'ask for a record of the session (their messages, notes, summaries), it goes there - never into a file per '
                     'day, nor into %s.' % (os.path.dirname(ai_root).replace('\\', '/'), SESSION_FILE, AI_DIR))
        if test_place and test_place.get('place'):
            # the machine's test place (2026-12-12, the owner: every harness keeps its tests the same way, a folder per
            # test with a record that names this run, so they are found and aggregated across machines)
            lines.append('- Tests, builds, benchmarks and scratch of this run go to this machine\'s test place %s: one folder per '
                         'test, %s/<YYYYMMDD>/<HHMM>.<name>/, made by `cxt test-session --start --type=<name> --why="..." '
                         '--print=sandbox` - its record cmeta-test.json names this project and conversation by itself. While it '
                         'runs: `cxt test-session --id=<YYYYMMDD/HHMM.name> --validated+="..." --went_wrong+="..."`; at its end: '
                         '`cxt test-session --finish --id=... --status=passed|failed|partial|abandoned`. The place keeps an entry '
                         '%s days at most; a result to keep for good is recorded with --record=<repository> (an experiment '
                         'artifact there).' % ((test_place['place'].replace('\\', '/'),) * 2 + ('%g' % float(test_place.get('keep_days') or 90),)))
        lines.append('- The %s folder travels between machines. A location inside a cMeta artifact - in a memory, a skill, a record or '
                     'a reply - is written as {{{<category>::<artifact alias>,<artifact UID>}}}/<relative path, forward slashes>: the '
                     'braces stand for that artifact\'s folder on whichever machine reads it ("cx utils find_by_cid" resolves them; a '
                     'repository root is {{{repo::<alias>,<UID>}}}). A path outside cMeta stays a full path and names its machine.' % AI_DIR)
        if elsewhere:
            lines.append('- A run of this project is recorded as running on another machine (%s): until the next sync its memory files '
                         'may change under this run. Add to the memories rather than rewrite them.' % ', '.join(
                             '%s since %s' % (d.get('host') or '?', str(d.get('started') or '?')[:16]) for d in elsewhere))
        if conflicts:
            lines.append('- The sync kept two versions of these files of %s (changed on two machines): %s. Before anything else, merge '
                         'each pair into the file\'s own name and delete the copies; for %s, rebuild the index from the memory files.' % (
                             AI_DIR, '; '.join('%s (%s)' % (o, ', '.join(cs)) for o, cs in conflicts), INDEX_FILE))
        return '\n'.join(lines) + '\n\n'

    @staticmethod
    def _pull_flag(extra, name):
        """Take --name <value> or --name=<value> out of the flags -> (value or None, the flags without it)."""
        out, value, k = [], None, 0
        while k < len(extra):
            x = extra[k]
            if x == name and k + 1 < len(extra):
                value, k = extra[k + 1], k + 2
                continue
            if x.startswith(name + '='):
                value, k = x.split('=', 1)[1], k + 1
                continue
            out.append(x)
            k += 1
        return value, out

    # ------------------------------------------------------------------ the harness, its tool and its model list
    def _harnesses(self):
        """The harnesses the graph declares (harness_declarations of the tasks tagged ai-harness), found once per run."""
        if getattr(self, '_harness_cache', None) is None:
            r = self.cm.access({'category': TASK_CATEGORY, 'command': 'harnesses', 'con': False})
            self._harness_cache = ({'list': r.get('harnesses') or [], 'index': r.get('index') or {},
                                    'conflicts': r.get('conflicts') or {}} if r.get('return', 1) == 0
                                   else harness_declarations([]))
        return self._harness_cache

    def _harness_decl(self, harness):
        """What the task of a harness declares (by its name or another one), or None."""
        index = self._harnesses()['index']
        h = str(harness or '').strip().lower()
        return index.get(h) or index.get(CONV.harness_key(h))

    def _harness_refs(self, harness):
        """-> (the task that runs the harness, the tool that holds its model list): the task that declares it (alias,UID),
        else run-ai's table (alias,UID), else the task run-<harness> and the tool <harness>."""
        d = self._harness_decl(harness)
        if d:
            return d['task'], d['tool']
        h = HARNESSES.get(harness)
        return (h['task'], h['tool']) if h else ('run-' + harness, harness)

    def _harness_takes(self, harness, word, table):
        """Whether the task of a harness takes a word of run-ai (HARNESS_TAKES): what it declares, else run-ai's table."""
        d = self._harness_decl(harness)
        if d is not None and d.get('takes') is not None:
            return word in d['takes']
        return CONV.harness_key(harness) in table

    def _harness_value(self, harness, key, table):
        """A fact of a harness (read_only, cache_ttl_minutes, resume, chooses_session_id, ...): what its task declares,
        else run-ai's table (or None)."""
        d = self._harness_decl(harness)
        if d is not None:
            if d.get(key) is not None:
                return d[key]
            if key in (d.get('declared') or {}):
                return d['declared'][key]
        return table.get(CONV.harness_key(harness))

    def _gateway_harnesses(self):
        """The harnesses whose task takes a gateway: those that declare it, and the ones of the table that declare nothing."""
        h = self._harnesses()
        declared = [d['name'] for d in h['list'] if d['takes'] is not None and 'gateway' in d['takes']]
        return tuple(declared + [n for n in GATEWAY_HARNESSES if n not in h['index'] and n not in declared])

    def _no_gateway_support(self, harness):
        return 'the harness "%s" has no gateway support (%s have): -ln for its own login' % (harness, ', '.join(self._gateway_harnesses()))

    def _pick_harness(self, default, why = ''):
        """
        A bare --harness at a terminal: the harnesses the graph declares (the tasks tagged ai-harness: run-ai's own,
        those of every plugged repository) as a numbered list with their titles, and a question - which one; Enter
        takes the default (what a run without --harness takes). -> {'return': 0, 'harness': <name>} or an error.
        """
        h = self._harnesses()
        rows = [d for d in h['list'] if d['name'] not in h['conflicts']]
        if not rows:
            return self.cm.error('no harness declared on this machine (no task tagged %s: cx task find --tags=%s)' % (HARNESS_TAG, HARNESS_TAG))
        names = [d['name'] for d in rows]
        default = harness_answer(default, names, h['index'])

        def label(d):
            return d['name'] + (' (%s)' % ', '.join(d['also']) if d['also'] else '')

        w = max(len(label(d)) for d in rows)
        print('')
        print('The harnesses of this machine:')
        for i, d in enumerate(rows, 1):
            print('  %2d  %-*s  %s%s' % (i, w, label(d), d['title'] or 'the task ' + d['task'].split(',')[0],
                                       ('   <- ' + (why or 'the default')) if d['name'] == default else ''))
        for name, tasks in sorted(h['conflicts'].items()):
            print('  (not listed: the harness "%s" is declared by %s)' % (name, ' and '.join(tasks)))
        # an empty line between the list and its question, as the other selections of cMeta
        print('')
        try:
            answer = input('Which one? [1-%d or its name%s]: ' % (len(rows), (', Enter = ' + default) if default else ''))
        except EOFError:
            # the input closed at once: nobody to ask after all (on Windows a NUL input looks like a terminal)
            print('')
            if default:
                print('nobody to answer: the default, %s' % default)
                return {'return': 0, 'harness': default}
            return self.cm.error('no harness chosen (nobody to ask: name one, --harness=<name>)')
        except KeyboardInterrupt:
            return self.cm.error('no harness chosen')
        chosen = harness_answer(answer, names, h['index'], default)
        if not chosen:
            return self.cm.error('no harness chosen ("%s" is none of the list)' % str(answer).strip())
        return {'return': 0, 'harness': chosen}

    def _artifact_path(self, category, ref):
        """The folder of one artifact, or ''."""
        r = self.cm.access({'category': category, 'command': 'find', 'arg1': ref, 'con': False})
        arts = (r.get('artifacts') or []) if r.get('return', 1) == 0 else []
        return os.path.normpath(arts[0]['path']) if len(arts) == 1 else ''

    def _load_models(self, harness):
        """The _desc_models.yaml of the harness's tool -> (dict or None, its path or '', why not)."""
        tool_ref = self._harness_refs(harness)[1]
        path = self._artifact_path(TOOL_CATEGORY, tool_ref)
        if not path:
            return None, '', 'no tool artifact "%s" for the harness "%s"' % (tool_ref, harness)
        fp = os.path.join(path, MODELS_FILE)
        if not os.path.isfile(fp):
            return None, fp, 'no %s in %s' % (MODELS_FILE, path)
        try:
            with open(fp, encoding='utf-8') as f:
                d = yaml.safe_load(f) or {}
        except Exception as e:
            return None, fp, '%s cannot be read: %s' % (fp, e)
        if not isinstance(d, dict):
            return None, fp, '%s is not a mapping' % fp
        return d, fp, ''

    @staticmethod
    def _split_model(model, effort):
        """--model=<model>[,<effort>] and --effort -> (model, effort, note). An explicit --effort wins."""
        if isinstance(model, (list, tuple)):
            model = ','.join(str(x) for x in model)
        model, effort, note = str(model or '').strip(), str(effort or '').strip(), ''
        if ',' in model:
            model, e = [x.strip() for x in model.rsplit(',', 1)]
            if effort and e and e != effort:
                note = 'two efforts given ("%s" in --model, "%s" in --effort): --effort wins' % (e, effort)
            effort = effort or e
        return model, effort, note

    @staticmethod
    def _effort_names(models):
        return [str(e.get('name', '')) if isinstance(e, dict) else str(e) for e in ((models or {}).get('efforts') or [])]

    @staticmethod
    def _model_entry(models, name):
        for m in (models or {}).get('models') or []:
            if isinstance(m, dict) and name in [str(m.get('name', ''))] + [str(a) for a in (m.get('aliases') or [])]:
                return m
        return None

    @staticmethod
    def _template(value, default):
        """A flag template from _desc_models.yaml ("flags: model: ['--model', '{{model}}']"; a string is split on
        spaces) -> a list of tokens, or None when there is none and no default."""
        if value is None:
            return default
        if isinstance(value, str):
            return value.split()
        return [str(x) for x in value]

    def _check_model(self, models, model, effort, today):
        """Warnings about a model and an effort against the list - never an error: the list may be behind the vendor,
        and the harness decides."""
        notes = []
        if not models:
            return notes
        entry = self._model_entry(models, model) if model else None
        if model:
            if entry is None:
                notes.append('model "%s" is not in %s (updated %s): passed through as it is' % (
                    model, MODELS_FILE, models.get('updated', '?')))
            else:
                if entry.get('disabled'):
                    notes.append('model "%s" is retired in %s%s: the harness may refuse it' % (
                        model, MODELS_FILE, (' (%s)' % entry['note']) if entry.get('note') else ''))
                elif entry.get('until') and str(entry['until']) < today:
                    notes.append('model "%s" was announced to go away on %s: the harness may refuse it' % (model, entry['until']))
                if entry.get('unverified'):
                    notes.append('model "%s": the name is not yet confirmed with the harness itself%s' % (
                        model, (' (%s)' % models['list_cmd']) if models.get('list_cmd') else ''))
        if effort:
            if self._template((models.get('flags') or {}).get('effort'), None) is None:
                notes.append('the harness takes no effort flag: --effort=%s is dropped' % effort)
            else:
                allowed = entry.get('efforts') if (entry is not None and entry.get('efforts') is not None) else self._effort_names(models)
                allowed = [str(x) for x in allowed]
                if effort not in allowed:
                    notes.append('effort "%s" is not listed for %s (listed: %s): passed through as it is' % (
                        effort, ('model "%s"' % model) if entry is not None else 'this harness', ', '.join(allowed) or 'none'))
        return notes

    def _native_flags(self, models, model, effort):
        """The harness's own flags for a model and an effort, from "flags:" of its _desc_models.yaml. Without a list
        the defaults are --model and --effort; a list without an effort flag means the harness has none.
        -> (flags, model template, effort template)."""
        flags = (models or {}).get('flags') or {}
        model_t = self._template(flags.get('model'), ['--model', '{{model}}'])
        effort_t = self._template(flags.get('effort'), None if models else ['--effort', '{{effort}}'])
        out = []
        if model and model_t:
            out += [t.replace('{{model}}', model) for t in model_t]
        if effort and effort_t:
            out += [t.replace('{{effort}}', effort) for t in effort_t]
        return out, model_t, effort_t

    def _gateway_row(self, alias):
        """The gateway artifact of this machine with this alias, as ai.gateway lists it, or None when there is none."""
        r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'list', 'arg1': alias, 'con': False})
        rows = (r.get('gateways') or []) if r.get('return', 1) == 0 else []
        return rows[0] if len(rows) == 1 else None

    def _gateway_ref(self, alias):
        """A gateway as a project keeps it (run_ai_config.gateway): alias,UID - found again by its UID at the next run
        when the gateway was renamed meanwhile (2026-12-14); "login" as it is; the name itself when this machine has
        no one gateway of that name (it is said before the run starts)."""
        if alias == 'login':
            return alias
        row = self._gateway_row(alias) or {}
        return '%s,%s' % (row['alias'], row['uid']) if row.get('alias') and row.get('uid') else alias

    def _gateway_line(self, harness, alias, how):
        """What a run talks to, in one line: the tool's own login, or a gateway - its address, where a pass-through
        sends the traffic on, and whose account pays - with where the choice came from."""
        if alias == 'login':
            return 'none - %s on its own login, its own account pays (%s)' % (harness, how)
        row = self._gateway_row(alias) or {}
        auth = str(row.get('auth') or 'none')
        if auth.split(' ')[0] == 'login':
            pays = 'the harness\'s own login, its own account pays'
        elif auth == 'none':
            pays = 'no key'
        else:
            pays = 'a key: ' + auth
        return '%s (%s) - %s%s; %s' % (alias, how, row.get('base_url') or '?',
                                       (' -> ' + row['upstream']) if row.get('upstream') else '', pays)

    def _gateway_own_login(self, alias):
        """A gateway that passes the harness's own login on (its auth.header "login"): a login session in all but
        its address - what a key's gateway takes away (the claude.ai connectors) is not said of it."""
        row = self._gateway_row(alias)
        return bool(row) and str(row.get('auth') or '').split(' ')[0] == 'login'

    def _versions(self):
        """The versions a run is made with -> {'cmeta': the engine's, 'aops': this repository's (its _cmr.yaml)}; '' for
        one that cannot be read."""
        try:
            import cmeta
            engine = str(getattr(cmeta, '__version__', '') or '')
        except Exception:
            engine = ''
        return {'cmeta': engine, 'aops': str(self._repo_meta(os.path.dirname(os.path.abspath(__file__))).get('version') or '')}

    def _harness_prompt_cache(self, task_ref):
        """How the harness of this task is told how long its prompt cache lives: the block "prompt_cache" of the
        task's _desc.yaml as {'minutes': [the lifetimes its ways take], 'variables': [the variables of the environment
        that decide it for the harness]}, or None for a harness whose task declares none."""
        path = self._artifact_path(TASK_CATEGORY, task_ref)
        block = self._read_desc(path).get(PROMPT_CACHE_KEY) if path else None
        ways = block.get('ways') if isinstance(block, dict) else None
        ways = [w for w in ways if isinstance(w, dict)] if isinstance(ways, list) else []
        if not ways:
            return None
        minutes, variables = set(), []
        for way in ways:
            takes = way.get('minutes') if isinstance(way.get('minutes'), dict) else {}
            for k, what in takes.items():
                if str(k).isdigit():
                    minutes.add(int(k))
                for name in ((what or {}).get('env') or {}) if isinstance(what, dict) else {}:
                    if str(name) not in variables:
                        variables.append(str(name))
            for name in way.get('drops') or []:
                if str(name) not in variables:
                    variables.append(str(name))
        return {'minutes': sorted(minutes), 'variables': variables}

    def _main_screen(self, harness, asked, environ=None):
        """
        Whether this run keeps the harness on the terminal's main screen -> (True: yes, False: no - the flag said so,
        None: the harness's own setting; where that came from). The flag (yes or no); else the terminal's own request
        (CMETA_NO_ALT_SCREEN: the sessions of /ai.sessions); else the config key main_screen of task-run-ai; else none.
        """
        environ = os.environ if environ is None else environ
        if asked not in (None, ''):
            on = _truthy(asked)
            return on, 'the flag --%s%s' % (CONFIG_MAIN_SCREEN_KEY, '' if on else '=no')
        if _truthy(environ.get(NO_ALT_SCREEN_ENV)):
            return True, 'this terminal asks (%s)' % NO_ALT_SCREEN_ENV
        value = self._run_ai_config().get(CONFIG_MAIN_SCREEN_KEY)
        if value not in (None, ''):
            on = _truthy(value)
            return (True if on else None), 'config %s %s' % (CONFIG_ARTIFACT, CONFIG_MAIN_SCREEN_KEY)
        return None, ''

    def _harness_block(self, task_ref, key):
        """A block of the harness task's _desc.yaml (autocompact, run_settings ...), or None."""
        path = self._artifact_path(TASK_CATEGORY, task_ref)
        block = self._read_desc(path).get(key) if path else None
        return block if isinstance(block, dict) else None

    def _autocompact(self, harness, task_ref, asked):
        """
        The auto-compact window this run asks the harness for -> (the value as given - auto, or tokens such as 400k -
        or ''; where it came from; an error text or ''). The flag, else the config key autocompact of task-run-ai;
        a harness whose task declares no way (the block autocompact of its _desc.yaml): the flag is an error, the
        config is not applied. The harness task checks the value against the version of the harness.
        """
        value, where = str(asked or '').strip(), 'the flag --%s' % AUTOCOMPACT_KEY
        if not value:
            value = str(self._run_ai_config().get(CONFIG_AUTOCOMPACT_KEY) or '').strip()
            where = 'config %s %s' % (CONFIG_ARTIFACT, CONFIG_AUTOCOMPACT_KEY)
        if not value or value.lower() in ('0', 'no', 'none', 'off'):
            return '', '', ''
        if not AUTOCOMPACT_RE.match(value):
            return '', '', '%s: "%s" - auto, or a number of tokens such as 400k or 400000' % (where, value[:40])
        ways = (self._harness_block(task_ref, AUTOCOMPACT_KEY) or {}).get('ways')
        if not isinstance(ways, list) or not ways:
            if where.startswith('the flag'):
                return '', '', ('--%s: run-ai knows no way to tell the harness "%s" its auto-compact window (the task %s '
                                'declares none in a block %s of its _desc.yaml) - leave the flag out' % (
                                    AUTOCOMPACT_KEY, harness, task_ref.split(',')[0], AUTOCOMPACT_KEY))
            return '', 'the harness decides (run-ai knows no setting of %s for it)' % harness, ''
        if value.lower() != 'auto':
            m = re.match(r'^(\d+(?:\.\d+)?)([kKmM]?)$', value)
            tokens = int(float(m.group(1)) * {'': 1, 'k': 1000, 'K': 1000, 'm': 1000000, 'M': 1000000}[m.group(2)])
            least = max([int(w.get('min_tokens') or 0) for w in ways if isinstance(w, dict)] or [0])
            if tokens < least:
                return '', '', '%s: %s is %s tokens - %s takes at least %s' % (
                    where, value, format(tokens, ',d'), harness, format(least, ',d'))
        return value, where, ''

    def _prompt_cache(self, harness, task_ref, asked, on_key, environ=None, kept=0):
        """
        How long the provider is asked to keep the prompt cache of this run's conversation
        -> (minutes, or 0 when the harness is left to decide; where that came from; an error text or '').

          asked     --prompt_cache_minutes (0 or nothing: not given)
          on_key    the run goes through a gateway with a key: a harness then asks for the short lifetime by itself
          kept      what the last run of this conversation with this harness asked for (0: nothing, or a new conversation)

        In this order: the flag; a variable of the environment that decides it for the harness (the user's own: the
        harness follows it, nothing is set); what the conversation's last run asked for - a provider writes a whole
        conversation again when its lifetime changes, so a conversation keeps the one it has; on a key, the key
        prompt_cache_minutes of the config task-run-ai (60 when it is not there, 0: leave it to the harness); else
        the harness decides. A harness whose task declares no way (the block prompt_cache of its _desc.yaml): a
        lifetime given by the flag is an error, a default is not applied. A lifetime none of the harness's ways
        takes is an error wherever it came from - it is never rounded.
        """
        environ = os.environ if environ is None else environ
        declared = self._harness_prompt_cache(task_ref)

        def minutes_of(value, where):
            try:
                n = int(str(value).strip())
            except ValueError:
                return 0, '%s takes a number of minutes, not "%s"' % (where, str(value)[:40])
            if n < 0:
                return 0, '%s takes a number of minutes, not %d' % (where, n)
            if n and declared and n not in declared['minutes']:
                return 0, '%s=%d: %s keeps its prompt cache for %s minutes, nothing between' % (
                    where, n, harness, ' or '.join(str(m) for m in declared['minutes']))
            return n, ''

        if asked not in (None, '', 0, False):
            n, err = minutes_of(asked, '--' + CONFIG_PROMPT_CACHE_KEY)
            if err:
                return 0, '', err
            if n and not declared:
                return 0, '', ('--%s: run-ai knows no way to tell the harness "%s" how long its prompt cache lives (the task %s '
                               'declares none in a block %s of its _desc.yaml) - leave the flag out' % (
                                   CONFIG_PROMPT_CACHE_KEY, harness, task_ref.split(',')[0], PROMPT_CACHE_KEY))
            if n:
                return n, 'the flag --%s' % CONFIG_PROMPT_CACHE_KEY, ''

        if not declared:
            return 0, 'the harness decides (run-ai knows no setting of %s for it)' % harness, ''

        own = [name for name in declared['variables'] if environ.get(name)]
        if own:
            return 0, 'the harness follows %s of the environment' % ', '.join(own), ''

        if isinstance(kept, int) and not isinstance(kept, bool) and kept in declared['minutes']:
            return kept, 'the conversation keeps what its last run asked for (--%s changes it)' % CONFIG_PROMPT_CACHE_KEY, ''

        if not on_key:
            return 0, 'the harness decides (a run on its own login)', ''

        value = self._run_ai_config().get(CONFIG_PROMPT_CACHE_KEY)
        if value in (None, ''):
            if DEFAULT_PROMPT_CACHE_MINUTES not in declared['minutes']:
                return 0, 'the harness decides (%s takes no lifetime of %d minutes, the default of a run on a key)' % (
                    harness, DEFAULT_PROMPT_CACHE_MINUTES), ''
            return DEFAULT_PROMPT_CACHE_MINUTES, ('the default of a run on a key (cx config set %s --meta.%s=<minutes> changes it, '
                                                  '0 leaves it to the harness)' % (CONFIG_ARTIFACT, CONFIG_PROMPT_CACHE_KEY)), ''
        n, err = minutes_of(value, 'the config %s %s' % (CONFIG_ARTIFACT, CONFIG_PROMPT_CACHE_KEY))
        if err:
            return 0, '', err
        if not n:
            return 0, 'the harness decides (config %s %s is 0)' % (CONFIG_ARTIFACT, CONFIG_PROMPT_CACHE_KEY), ''
        return n, 'config %s %s (a run on a key)' % (CONFIG_ARTIFACT, CONFIG_PROMPT_CACHE_KEY), ''

    def _gateway_flags(self, ctx, harness, gateway, gw, ln, gw_default, gw_unset, con, dry_run = False):
        """The flags of a run that say which gateway, before the choice is made: --gw_unset (this machine's default
        is removed), --gw_default (the gateway becomes this machine's default), a bare -gw or --gw_default (the
        gateways of this machine are shown and one is chosen - by a person at a terminal; else the default is
        taken, as it always was). A dry run changes nothing and says what would change.
        -> (gateway, gw, notes, an error dict or None)."""
        notes = []
        hk = CONV.harness_key(harness)
        given = lambda v: v not in (None, False, '', 'False', 'false')
        asked_default, asked_gw = given(gw_default), given(gw)

        if gw_unset and asked_default:
            return gateway, gw, notes, self.cm.error('--gw_unset (no default gateway) and --gw_default (a default gateway) were both given: one of them')
        if asked_default and (asked_gw or str(gateway or '').strip()):
            return gateway, gw, notes, self.cm.error('--gw_default is -gw and "make it the default" in one: not together with -gw / --gateway')
        if _truthy(ln) and (asked_default or asked_gw):
            return gateway, gw, notes, self.cm.error('-ln (the tool\'s own login) and a gateway flag (-gw, --gw_default) were both given: one of them')
        if (gw_unset or asked_default or asked_gw) and not gateways_here(self.cm):
            # the AI gateways are not found here (a trimmed copy of cmeta-aops): these flags need them
            return gateway, gw, notes, self.cm.error(NO_GATEWAYS)

        if gw_unset:
            if dry_run:
                notes.append('default gateway of this machine: --gw_unset would remove it (a dry run changes nothing)')
            else:
                r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'default', 'unset': True, 'harness': hk, 'con': False})
                if r.get('return', 1) > 0:
                    return gateway, gw, notes, r
                notes.append('default gateway of this machine: %s' % ('removed (%s)' % ', '.join(r['removed']) if r.get('removed') else 'there was none'))

        asked = gw_default if asked_default else gw
        named = '' if (not given(asked) or _bare_flag(asked)) else str(asked).strip()

        # nothing named: a person at a terminal chooses from the list; a run nobody watches takes this machine's
        # default (set-ai-gateway), as a bare -gw always did
        if given(asked) and not named:
            terminal = con and not ctx['control'].get('quiet', False) and bool(getattr(sys.stdin, 'isatty', lambda: False)())
            if terminal:
                r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'pick', 'harness': hk, 'con': True})
                if r.get('return', 1) > 0:
                    return gateway, gw, notes, r
                named = r['gateway']
            elif asked_default:
                return gateway, gw, notes, self.cm.error('--gw_default with nobody to ask needs its gateway: --gw_default=<alias> (cx ai.gateway ls shows them)')

        if asked_default:
            if dry_run:
                notes.append('default gateway of this machine: --gw_default would make it %s (a dry run changes nothing)' % named)
            else:
                r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'default', 'arg1': named, 'harness': hk, 'con': False})
                if r.get('return', 1) > 0:
                    return gateway, gw, notes, r
                notes.append('default gateway of this machine: %s (%s)' % (named, ', '.join(sorted(r.get('written') or {}))))
        if named:
            gateway, gw = named, ''
        return gateway, gw, notes, None

    def _gateway_choice(self, ctx, harness, gateway, gw, ln, project_path = '', recorded = ''):
        """Login or a gateway for a run (set-ai-gateway: the flag, what the project ran with last, what its
        _desc.yaml declares, this machine's config)
        -> (the alias or 'login', how, an error dict or None, a note or ''). This machine's general default (config
        run_ai_gateway) is for the harnesses that take a gateway: another one runs on its own login, with the note;
        a gateway chosen for the run, the project or the harness stays its choice (and the run says it cannot)."""
        project = ''
        if project_path:
            v = self._read_desc(project_path).get(AI_GATEWAY_KEY)
            project = str(v).strip() if isinstance(v, str) else ''
        if not gateways_here(self.cm):
            if _truthy(ln):
                return 'login', 'the flag -ln', None, ''
            # the AI gateways are not found here (a trimmed copy of cmeta-aops): a login run - unless a gateway was
            # named for this run, by the project or by its last run (never the login in a gateway's place without a word)
            named = [(w, v) for w, v in (('the flag', gateway if gateway_asked(gateway, '') else ''), ('the flag -gw', gw if gateway_asked('', gw) else ''),
                                         ("the project's " + AI_GATEWAY_KEY, project if gateway_asked(project, '') else ''),
                                         ('its last run (%s.gateway of its _desc.yaml)' % RUN_AI_CONFIG_KEY, recorded if gateway_asked(recorded, '') else '')) if v]
            if named:
                return '', '', self.cm.error('%s (the gateway "%s", %s)' % (NO_GATEWAYS, named[0][1], named[0][0])), ''
            return 'login', 'no AI gateways on this machine', None, ''
        r = self.cm.access({'category': TASK_CATEGORY, 'command': 'run', 'arg1': SET_AI_GATEWAY, 'ctx': ctx, 'harness': harness,
                            'gateway': gateway, 'gw': gw, 'ln': ln, 'project': project, 'recorded': recorded,
                            'connect': False, 'con': False, 'quiet': True})
        if r.get('return', 1) > 0:
            return '', '', r, ''

        if r['gateway'] != 'login' and r.get('general') and harness and not self._harness_takes(harness, 'gateway', GATEWAY_HARNESSES):
            return 'login', 'its own login: %s takes no gateway' % harness, None, \
                'AI gateway: none for %s - the default gateway %s (%s) is for %s' % (harness, r['gateway'], r['how'], ', '.join(self._gateway_harnesses()))

        # A gateway that is not on this machine is said here, before anything is started - and never replaced by
        # another one: the account that pays would change without a word. One the project ran with last names its record.
        if r['gateway'] != 'login' and not self._gateway_row(r['gateway']):
            if recorded and r['gateway'] == str(recorded).strip():
                return '', '', self.cm.error(
                    'the gateway "%s" this project ran with last (%s.gateway of its _desc.yaml) is not on this machine - '
                    'cx ai.gateway ls shows those that are. -ln runs on the tool\'s own login, -gw=<alias> through another '
                    'gateway; the choice is recorded again' % (r['gateway'], RUN_AI_CONFIG_KEY)), ''
            return '', '', self.cm.error('the gateway "%s" (%s) is not on this machine - cx ai.gateway ls shows those that are' % (
                r['gateway'], r['how'])), ''
        return r['gateway'], r['how'], None, ''

    def _list_models(self, harness, con, gateways = None):
        """--list_models: the models and efforts of one harness, with every --model=<model>,<effort> ready to copy;
        without a harness, a compact list for every known one. "gateways": the gateway each harness would run with
        ({harness: alias or 'login'}); a harness without one lists its own models."""
        names = [harness] if harness else ([d['name'] for d in self._harnesses()['list']] or [h for h in HARNESSES if h != 'agy'])
        compact = not harness
        lines = []
        for h in names:
            task_ref, tool_ref = self._harness_refs(h)
            models, fp, why = self._load_models(h)
            if models is None:
                lines += ['RUN-AI: harness "%s" (task %s): %s' % (h, task_ref, why), '']
                continue
            gateway = (gateways or {}).get(h, '')
            catalog_why = []
            if gateway and gateway != 'login' and self._gateway_own_login(gateway):
                # a gateway that passes the harness's own login on (local-login): the login's models, its address
                # only changes - the same list as without it (the user, 2026-11-19: "it's a pass through")
                fp = '%s - through the gateway %s, which passes the login on' % (fp, gateway)
            elif gateway and gateway != 'login':
                # the gateway's catalog instead of the tool's list: what this harness can use there, now
                g = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'models', 'arg1': gateway, 'harness': h, 'con': False})
                if g.get('return', 1) > 0:
                    lines += ['RUN-AI: gateway "%s" for %s: %s' % (gateway, h, g.get('error', 'no models')), '']
                    continue
                found = g.get('models') or {}
                # a catalog that did not answer says why (a model server that is down: its start command)
                catalog_why = ['%s wire: %s' % (w, e) for w, e in sorted((g.get('errors') or {}).items()) if e]
                names = []
                for wire in sorted(found):
                    prefix = ''
                    if h == 'opencode':
                        prefix = (gateway if wire == 'anthropic' else (gateway + '-openai' if 'anthropic' in found else gateway)) + '/'
                    names += [prefix + n for n in found[wire]]
                default = str((g.get('defaults') or {}).get('default') or '')
                models = dict(models, models=[{'name': n, 'default': bool(default) and n.split('/')[-1] == default} for n in names],
                              updated=time.strftime('%Y-%m-%d'), checked_with='the catalog of the gateway "%s"' % gateway,
                              list_cmd='cx ai.gateway models %s --harness=%s' % (gateway, h))
                fp = 'the gateway %s (%s)' % (gateway, ', '.join(str(u) for u in (g.get('catalogs') or {}).values()))
            flags = models.get('flags') or {}
            model_t = ' '.join(self._template(flags.get('model'), ['--model', '{{model}}']))
            effort_t = ' '.join(self._template(flags.get('effort'), None) or [])
            efforts = [e if isinstance(e, dict) else {'name': str(e)} for e in (models.get('efforts') or [])]
            entries = [m for m in (models.get('models') or []) if isinstance(m, dict)]
            active = [m for m in entries if not m.get('disabled')]
            retired = [m for m in entries if m.get('disabled')]
            lines.append('RUN-AI: models of the harness "%s" (task %s, tool %s)' % (h, task_ref, tool_ref))
            lines.append('  list:    %s (updated %s%s)' % (fp, models.get('updated', '?'),
                                                           ('; checked with %s' % models['checked_with']) if models.get('checked_with') else ''))
            if models.get('list_cmd'):
                lines.append('  the harness itself: %s' % models['list_cmd'])
            if catalog_why and not [m for m in (models.get('models') or []) if isinstance(m, dict)]:
                for why in catalog_why:
                    lines.append('  no models: the catalog of the %s' % why)
            lines.append('  flags:   %s%s' % (model_t, ('; ' + effort_t) if effort_t else '; no effort flag'))
            if efforts:
                lines.append('  efforts: ' + ', '.join(('%s (%s)' % (e.get('name'), e['desc'])) if e.get('desc') else str(e.get('name')) for e in efforts))
            lines.append('')
            for m in active:
                tags = [t for t, on in (('default', m.get('default')), ('legacy', m.get('legacy')), ('free', m.get('free')),
                                        ('unverified name', m.get('unverified')), ('until %s' % m.get('until'), m.get('until'))) if on]
                head = '  %s%s' % (m.get('name'), (' [%s]' % ', '.join(tags)) if tags else '')
                if m.get('aliases'):
                    head += '   also: %s' % ', '.join(str(a) for a in m['aliases'])
                lines.append(head)
                if compact:
                    continue
                if m.get('desc'):
                    lines.append('      %s' % m['desc'])
                facts = []
                for key, label in (('context', 'context'), ('max_output', 'max output'), ('default_effort', 'default effort'),
                                   ('plans', 'plans'), ('auth', 'auth'), ('retirement', 'retirement')):
                    if m.get(key):
                        facts.append('%s %s' % (label, m[key]))
                price = m.get('price_usd_per_mtok')
                if isinstance(price, dict):
                    facts.append('API price USD/MTok: in %s, out %s' % (price.get('input'), price.get('output')))
                if facts:
                    lines.append('      ' + '; '.join(facts))
                if m.get('note'):
                    lines.append('      note: %s' % m['note'])
                m_efforts = [str(x) for x in m['efforts']] if m.get('efforts') is not None else [str(e.get('name')) for e in efforts]
                lines.append('      cxt run-ai --harness=%s --model=%s' % (h, m.get('name')))
                if effort_t:
                    for e in m_efforts:
                        lines.append('      cxt run-ai --harness=%s --model=%s,%s' % (h, m.get('name'), e))
                lines.append('')
            if compact:
                lines.append('')
            if retired:
                lines.append('  retired (kept for reproducibility; run-ai warns, the harness decides):')
                for m in retired:
                    lines.append('      %s%s' % (m.get('name'), ('  - ' + str(m['note'])) if m.get('note') else ''))
                lines.append('')
        text = '\n'.join(lines).rstrip() + '\n'
        if con:
            print('')
            print(text)
        return {'return': 0, 'list_models': True, 'harness': harness, 'text': text}

    # ------------------------------------------------------------------ conversations
    def _list_conversations(self, log_dir, project_path, con, notes=()):
        convs = CONV.list_conversations(log_dir)
        lines = ['RUN-AI: conversations of %s (%s)' % (project_path, log_dir)]
        lines += ['  NOTE: ' + n for n in notes]
        if not convs:
            lines.append('  none yet - the next run starts the first one')
        for c in convs:
            lines.append('  ' + CONV.describe(c))
            for h, s in (c.get('sessions') or {}).items():
                lines.append('      %s session %s (%d run(s), started %s)' % (h, s.get('id') or '?', s.get('runs', 0), (s.get('started') or '?')[:16]))
            for r in c.get('runs') or []:
                if isinstance(r, dict):
                    lines.append('      run %s' % CONV.describe_run(r))
            lines.append('      files: %s, %s' % (os.path.basename(c['_path']), os.path.basename(CONV.transcript_path(c))))
        lines.append('')
        if any(c.get('runs') for c in convs):
            lines.append('  model, effort: what a run was given (--model=<model>,<effort>); "default" = none given, the harness chose')
        lines.append('  cxt run-ai                      continues the first one listed (the latest activity)')
        lines.append('  cxt run-ai --conversation=<id>  continues that one;  cxt run-ai --new  starts another')
        text = '\n'.join(lines) + '\n'
        if con:
            print('')
            print(text)
        return {'return': 0, 'conversations': [{k: v for k, v in c.items() if not k.startswith('_')} for c in convs], 'text': text}

    def _login(self, ctx, harness, tool_ref, sign_in, con):
        """
        --login: the harness signed in on this machine, in this terminal - its tool set up first when missing ("cx tool
        run", -q installs without asking), then the words of "login:" in the tool's _desc.yaml (claude: auth login,
        codex: login --device-auth, ...); then, and with --login_status alone, the words of "login_status:" when the tool
        has them. From another machine in a terminal: add --on=<host>, the login then runs there with this terminal.
        """
        path = self._artifact_path(TOOL_CATEGORY, tool_ref)
        desc = self._read_desc(path) if path else {}
        if 'login' not in desc:
            return self.cm.error('the tool of the harness "%s" (%s) says nothing about its login ("login:" in its _desc.yaml)' % (harness, tool_ref))

        def words(key):
            value = desc.get(key)
            if value is None:
                return None
            return [str(w) for w in value] if isinstance(value, (list, tuple)) else str(value).split()

        tool = tool_ref.split(',')[0]
        quiet = bool(ctx['control'].get('quiet', False))
        out = {'return': 0, 'harness': harness, 'tool': tool_ref}

        if sign_in:
            # a login asks something or shows a code to enter: a terminal, never a background run
            try:
                terminal = sys.stdin.isatty() and sys.stdout.isatty()
            except (AttributeError, ValueError):
                terminal = False
            if not terminal:
                return self.cm.error('a login needs a terminal (it asks, or shows a URL and a code): run "cxt run-ai --login%s" in one; '
                                     'for another machine add --on=<host> there' % ('' if harness == 'claude' else ' --harness=' + harness))
            w = words('login')
            if con:
                print('')
                print('RUN-AI: signing %s in on this machine: cx tool run %s -- %s' % (harness, tool, ' '.join(w)) +
                      (' (an interactive start: sign in, then quit)' if not w else ''))
            r = self.cm.access({'category': TOOL_CATEGORY, 'command': 'run', 'arg1': tool_ref, 'unparsed': w, 'ctx': ctx,
                                'con': True, 'quiet': quiet})
            if r.get('return', 1) > 0:
                return r
            out['login'] = w

        s = words('login_status')
        if s:
            if con:
                print('')
                print('RUN-AI: is %s signed in here? cx tool run %s -- %s' % (harness, tool, ' '.join(s)))
            r = self.cm.access({'category': TOOL_CATEGORY, 'command': 'run', 'arg1': tool_ref, 'unparsed': s, 'ctx': ctx,
                                'con': True, 'quiet': quiet})
            out['status'] = s
            out['status_return'] = r.get('return', 1)
        elif con and not sign_in:
            print('RUN-AI: %s has no status command: start it (cx tool run %s) to see whether it is signed in' % (harness, tool))
        return out

    def _recover_sessions(self, conv, project_path):
        """A run that crashed before its native session was discovered left "session: ''": try again from its start time."""
        notes = []
        for r in conv.get('runs') or []:
            if r.get('session') or CONV.chooses_id(r.get('harness', ''), self._harness_value(r.get('harness', ''), 'chooses_session_id', {})):
                continue
            try:
                t0 = datetime.datetime.fromisoformat(r.get('started')).timestamp()
            except Exception:
                continue
            sid = CONV.discover_session(r.get('harness', ''), project_path, t0)
            if sid:
                r['session'] = sid
                hk = CONV.harness_key(r['harness'])
                s = conv.setdefault('sessions', {}).setdefault(hk, {'id': sid, 'started': r.get('started'), 'runs': 0})
                if not s.get('id'):
                    s['id'] = sid
                notes.append('session of the run %s recovered: %s %s' % (r.get('stamp'), hk, sid))
        return notes

    # ------------------------------------------------------------------ what a run may write
    def _write_mode(self, write, w, yes):
        """--write=<mode> or -w (all), else --yes (project: what it has always meant), else the key "write" of the
        config task-run-ai (this machine's default), else "ask" -> (mode, where it came from, error)."""
        def mode_of(value):
            word = 'all' if value is True else str(value).strip().lower()
            return next((mode for mode, words in WRITE_WORDS.items() if word in words), '')

        if _truthy(w):
            return 'all', '-w', ''
        if write not in ('', None, False):
            mode = mode_of(write)
            if not mode:
                return '', '', '--write must be one of %s (got "%s")' % (', '.join(WRITE_MODES), write)
            if mode == 'ask' and yes:
                return 'project', '--yes', ''
            return mode, '--write=%s' % mode, ''
        if yes:
            return 'project', '--yes', ''
        value = self._run_ai_config().get(CONFIG_WRITE_KEY)
        if value not in ('', None):
            mode = mode_of(value)
            if not mode:
                return '', '', 'the key "%s" of the config %s must be one of %s (got "%s"; cx config show %s)' % (
                    CONFIG_WRITE_KEY, CONFIG_ARTIFACT, ', '.join(WRITE_MODES), value, CONFIG_ARTIFACT)
            return mode, 'the config %s, key %s' % (CONFIG_ARTIFACT, CONFIG_WRITE_KEY), ''
        return 'ask', 'default', ''

    # ------------------------------------------------------------------ --summarize
    def _summarize(self, ctx, log_dir, conversation, harness, task_ref, extra, model_name, project_path, con, verbose, space):
        """--summarize: one prompt to the harness (claude: its "haiku" unless --model says otherwise) writes a summary of
        a conversation's transcript into !AI/log/<id>.summary.md; a later hand-over points to it first. The
        conversation itself is not continued: no native session of it is used, and its order is kept."""
        hk = CONV.harness_key(harness)
        if conversation:
            conv, err = CONV.find_conversation(log_dir, conversation)
            if err:
                return self.cm.error(err)
        else:
            convs = CONV.list_conversations(log_dir)
            conv = convs[0] if convs else None
            if conv is None:
                return self.cm.error('--summarize: there is no conversation in %s yet' % log_dir)
        tp = CONV.transcript_path(conv)
        if not os.path.isfile(tp):
            return self.cm.error('--summarize: the conversation %s has no transcript yet (%s)' % (conv['id'], tp))
        with open(tp, encoding='utf-8', errors='replace') as f:
            transcript = f.read()
        flags = list(extra or [])
        if not model_name and hk == 'claude':
            flags = ['--model', SUMMARY_CLAUDE_MODEL] + flags
        if hk == 'codex' and '--skip-git-repo-check' not in flags:
            flags = ['--skip-git-repo-check'] + flags
        if hk == 'codex':
            flags = CONV.codex_without_memories(flags)
        ask = ('Summarize conversation %s of this project for whoever continues it - a person or another agent. Its '
               'transcript was written by cMeta run-ai. Write Markdown with these sections: Goal; Done (the decisions and '
               'results, with the file paths and commands that matter); State now; Open items and next steps; Facts to keep '
               '(names, ids, paths, numbers agreed on). At most about 60 lines, in the language of the conversation, and '
               'nothing that is not in it. Change no file.' % conv['id'])
        if len(transcript) <= SUMMARY_INLINE_CHARS:
            prompt = ask + ' Use no tool: the transcript follows.\n\n<transcript>\n' + transcript.rstrip() + '\n</transcript>\n'
        else:
            prompt = ask + ' The transcript is long (%d characters): read the file %s, in parts.\n' % (len(transcript), tp.replace('\\', '/'))
        if con:
            print('%sRUN-AI: summarizing conversation %s with %s (%s)' % (space, conv['id'], harness, ' '.join(flags) or 'its default model'))
        rr = self.cm.access({'category': TASK_CATEGORY, 'command': 'run', 'arg1': task_ref, 'ctx': ctx, 'path': project_path,
                             'prompt': prompt, 'interactive': False, 'stats': False, 'skip_output_file': True,
                             'unparsed': flags, 'con': con, 'verbose': verbose})
        text = str(rr.get('output') or '').strip()
        if text.startswith('# '):
            text = text.split('\n', 1)[1].strip() if '\n' in text else ''     # the file has its own title
        if rr.get('return', 1) > 0 or not text:
            return self.cm.error('--summarize: %s gave no summary (%s)' % (harness, rr.get('error') or 'empty output'))
        runs = conv.get('runs') or []
        written = CONV.now_iso()
        model_used = model_name or (SUMMARY_CLAUDE_MODEL if hk == 'claude' else 'the default model')
        sp = CONV.summary_path(conv)
        with open(sp, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# Summary of conversation %s\n\n> Written by `cxt run-ai --summarize` on %s with %s (%s) from the transcript '
                    'as of run %d; the transcript `%s` stays the record.\n\n%s\n' % (
                        conv['id'], written[:16].replace('T', ' '), harness, model_used, len(runs), os.path.basename(tp), text))
        conv['summary'] = {'file': os.path.basename(sp), 'written': written, 'runs': len(runs), 'harness': harness, 'model': model_used}
        CONV.save_conversation(conv, touch=False)
        if con:
            print('%sRUN-AI: summary of conversation %s (%d run(s)): %s' % (space, conv['id'], len(runs), sp))
        return {'return': 0, 'conversation': conv['id'], 'summary': sp, 'runs': len(runs), 'harness': harness, 'model': model_used,
                'inline': len(transcript) <= SUMMARY_INLINE_CHARS, 'text': text}

    # ------------------------------------------------------------------ run
    def run(self,
            ctx: dict,                      # cMeta context
            harness: str = '',              # claude (default) | codex | opencode | openclaw | antigravity (agy) | gemini | hermes | vibe | pi | <x> (then the task run-<x> of a plugged repository)
            agent: str = '',                # the old name of --harness (still accepted)
            cx: bool = False,               # --harness=codex in short
            gateway: str = '',              # an ai.gateway alias (a company's gateway, a llama.cpp server, ...) or "login"; empty: what the project ran with last (run_ai_config), what its _desc.yaml declares (ai_gateway), this machine's config, else login
            gw: str = '',                   # the short form of --gateway: -gw=<alias>; bare = the gateways of this machine to choose from (nobody to ask: this machine's default)
            ln: bool = False,               # the tool's own login, whatever the project or the config says
            gw_default: str = '',           # as -gw, and the gateway becomes this machine's default (cx ai.gateway default): --gw_default=<alias>, bare = choose
            gw_unset: bool = False,         # this machine's default gateway is removed (cx ai.gateway default --unset); the run goes on with what then applies
            project: str = '',              # explicit cRef; default: nearest existing !AI, then the cMeta artifact, else cwd
            log_project = None,             # a dated scratch project under log::local:task-run-ai; optional label after =
            l = None,                       # short form: -l or -l="quick question" (the label names the workspace)
            ai_dir: str = AI_DIR,           # the folder inside the project that holds the agent's memory and records
            model: str = '',                # the model in the harness's own names, or "<model>,<effort>" (--list_models shows them)
            effort: str = '',               # the reasoning effort, in the harness's vocabulary (--list_models shows it)
            prompt_cache_minutes: int = 0,  # how long the model's provider keeps the prompt cache of the conversation, in minutes (claude: 5 or 60); not given: on a key the config key prompt_cache_minutes (60), on the harness's own login the harness decides
            main_screen = None,             # yes: the harness on the terminal's main screen (its output stays in the history); no: its own choice; not given: the terminal's request (CMETA_NO_ALT_SCREEN of /ai.sessions), else the config key main_screen
            autocompact: str = '',          # the harness's auto-compact window: auto, or tokens such as 400k (claude: at least 100k); not given: the config key autocompact, else the harness's own
            list_models: bool = False,      # list the models and efforts of the harness (of every harness without --harness) and stop
            models: bool = False,           # short alias of "list_models"
            new: bool = False,              # start a new conversation instead of continuing the latest one
            conversation: str = '',         # continue this conversation (its id or a prefix; --conversations lists them)
            resume: str = '',               # alias of "conversation"
            conversations: bool = False,    # list the conversations of the project with their runs (harness, model, effort) and stop
            cs: bool = False,               # short alias of "conversations" (--cs)
            summarize: bool = False,       # write !AI/log/<id>.summary.md for the latest (or --conversation=) conversation and stop
            prompt: str = '',               # prompt text
            prompt_file: str = '',          # file with the prompt text
            interactive: bool = False,      # preload the prompt, then stay in the interactive session
            i: bool = False,                # short alias of "interactive" (-i)
            yes: bool = False,              # answer "yes" to the agent's questions (edits, commands, ...)
            reproducible: bool = False,     # the sub-task's flags that cut the run-to-run variation
            stats: bool = True,             # record the token use and cost (ignored in an interactive session)
            no_log: bool = False,           # do not write the output, the stats, the run record and the conversation into !AI/log
            record_prompt: bool = False,    # keep the submitted text prompt in !AI/log and return prompt_file, without adding it to the result
            add_repos: str = '',            # claude only: cMeta repos to add to the context ("alias,alias"; "none")
            codex_state: str = 'home',      # codex only: where its SQLite state (the index of its threads, their history) lives - "home" (CODEX_HOME, as every harness's store) or "project" (<project>/!AI/codex, CODEX_SQLITE_HOME: a self-contained folder)
            context: str = '',              # read-only memory and skills of more sources, ";"-separated: "category::artifact;claude:<folder>;..."
            skip_ai_uses: bool = False,     # do not follow ai_uses: the project's list, its repository's default, this machine's mapping
            no_seed: bool = False,          # claude: do not copy Claude Code's own memory of the folder into an empty !AI/memory
            context_depth: int = 1,         # follow ai_uses transitively this many levels (1: the list itself)
            context_limit: int = 20,        # at most this many context sources
            max_context_tokens: int = 0,    # fail (-q, --yes, no terminal) or ask when the estimated context is over this; 0 = config or 30000
            trim_context: bool = False,     # over that limit, leave context sources out (the last first) until it fits; config: trim_context
            dry_run: bool = False,         # show the project, its !AI, the conversation and the command; run nothing
            pending: bool = False,          # list the changes staged for the artifacts this project uses (!AI/pending) and stop
            apply_pending: bool = False,    # show them and apply them on the user's word (-q or --yes: without a question), then stop
            write: str = '',                # what the run may write: ask (the harness asks; the default) | project (no questions) | all (also the used artifacts' memory, directly) | none (read-only); the config key "write" is the default
            w: bool = False,                # short alias of "write=all" (-w)
            context_guard: str = '',        # a direct change in a used artifact's memory or skills, after the run: ask (keep it? else, and with nobody to ask, as restore) | restore (kept as a proposal, the file put back) | report | keep (kept and recorded) | off; the default follows --write (ask, restore, keep, restore)
            other_runs: str = '',           # a run of this project recorded as running on another machine (the sync brought its marker): report (the default: one line, no question) | ask | refuse; the config key "other_runs" is this machine's default
            login: bool = False,            # sign the harness in on this machine, in this terminal (its tool set up first when missing; the words of "login:" in the tool's _desc.yaml), then its status; --on=<host> does it there
            login_status: bool = False,     # say whether the harness is signed in on this machine (the words of "login_status:" in its tool's _desc.yaml), then stop
            send: str = '',                 # a message typed into the console of the live run of another project (--to), as if typed there, Enter after it, who sends it in front; then stop (Windows)
            to: str = '',                   # with --send: that project - its UID or cRef (category::artifact, alias or alias,UID or the UID on either side; {{{...}}} too); --conversation chooses between two live runs
            as_typed: bool = False,         # with --send: the text alone, nothing in front (a slash command of the harness, an answer to its question)
            unparsed: list = None,          # extra flags for the harness (everything after "--")
    ):
        """Run a coding agent on a cMeta artifact; its memory, skills, logs and conversations live in the artifact's !AI folder."""
        con = ctx['control'].get('con', False)
        verbose = ctx['control'].get('verbose', False)
        space = '  ' * (ctx['tasks']['nested_call'] + 1) if verbose else ''
        today = datetime.date.today().isoformat()

        # --send: a message for the live run of another project, typed into its console; nothing else runs
        if send not in (None, '', False) or str(to or '').strip():
            text = prompt if _bare_flag(send) or send in (None, '', False) else send
            return self._send_message(str(text or ''), to, str(conversation or resume or '').strip(), as_typed, con, ai_dir)

        # a bare --harness (or --agent): the harnesses of this machine listed and one chosen - by a person at a terminal;
        # a run nobody watches takes what a run without the flag takes (below)
        harness_asked = _bare_flag(harness) or _bare_flag(agent)
        if harness_asked:
            if cx:
                return self.cm.error('--cx is --harness=codex in short: not together with a bare --harness (the question which one)')
            harness = agent = ''

        given, harness, err = harness_choice(harness, agent, cx)
        if err:
            return self.cm.error(err)

        # the project's run_ai_config (its _desc.yaml): the harness, the model and the effort of its last run, which a
        # run without those flags takes again (recorded below); the model and the effort go together, and only with
        # their harness - a Claude model never reaches Codex
        saved = self._saved_run_config(project, log_project, l, space, ai_dir)
        saved_notes = []
        if harness_asked:
            terminal = con and not ctx['control'].get('quiet', False) and bool(getattr(sys.stdin, 'isatty', lambda: False)())
            if terminal:
                last = str(saved.get('harness') or '').strip().lower()
                r = self._pick_harness(last or harness, "this project's last run" if last else 'the default')
                if r['return'] > 0:
                    return r
                given = harness = r['harness']
            else:
                saved_notes.append('a bare --harness with nobody to ask: the harness a run without it takes')
        if not given and saved.get('harness'):
            harness = saved['harness'].lower()
            saved_notes.append("the harness %s: the project's %s (its last run; --harness changes it)" % (harness, RUN_AI_CONFIG_KEY))
        if not str(model or '').strip() and not str(effort or '').strip() and saved.get('harness', '').lower() == harness \
                and (saved.get('model') or saved.get('effort')):
            model, effort = saved.get('model', ''), saved.get('effort', '')
            saved_notes.append("the model %s, effort %s: the project's %s" % (model or 'default', effort or 'default', RUN_AI_CONFIG_KEY))
        # no model for this run: the harness picks its own - what its last run here ran with, for the record
        seen = saved.get('last_seen') if isinstance(saved.get('last_seen'), dict) else {}
        if not str(model or '').strip() and seen.get('model') and str(seen.get('harness') or '').lower() == CONV.harness_key(harness):
            saved_notes.append("no model given: the harness picks its own - its last run here ran %s%s (%s.last_seen, since %s)" % (
                seen['model'], ', effort ' + str(seen['effort']) if seen.get('effort') else '', RUN_AI_CONFIG_KEY,
                str(seen.get('since') or '?')[:16]))

        conflict = self._harnesses()['conflicts'].get(str(harness).strip().lower())
        if conflict:
            return self.cm.error('the harness "%s" is declared by %s: one of them must take another name (the "harness" '
                                 'block of its _desc.yaml)' % (harness, ' and '.join(conflict)))
        task_ref, tool_ref = self._harness_refs(harness)
        hk = CONV.harness_key(harness)
        notes = list(saved_notes)
        if agent:
            notes.append('--agent is now called --harness (both work)')

        if list_models or models:
            # the gateway each listed harness would run with: only claude, codex and opencode take one
            gateways = {}
            for h in ([given] if given else list(self._gateway_harnesses())):
                g_name, _, g_err, _ = self._gateway_choice(ctx, h, gateway, gw, ln)
                if g_err:
                    return g_err
                if g_name != 'login' and not self._harness_takes(h, 'gateway', GATEWAY_HARNESSES):
                    return self.cm.error(self._no_gateway_support(h))
                gateways[h] = g_name
            return self._list_models(given, con, gateways)

        if login or login_status:
            return self._login(ctx, harness, tool_ref, bool(login), con)

        # the harness must have its task before anything is written
        if not self._artifact_path(TASK_CATEGORY, task_ref):
            return self.cm.error('no task "%s" for the harness "%s" - the known harnesses are %s (any other <x> needs a task run-<x>)' % (
                task_ref, harness, ', '.join(h for h in HARNESSES if h != 'agy')))

        # a lifetime of the prompt cache that cannot be asked for (the flag's, or this machine's default) stops the run
        # here, before anything is written; which one applies is decided with the gateway, below
        c_err = self._prompt_cache(harness, task_ref, prompt_cache_minutes, True)[2]
        if c_err:
            return self.cm.error(c_err)
        compact_value, compact_from, c_err = self._autocompact(harness, task_ref, autocompact)
        if c_err:
            return self.cm.error(c_err)

        # an interactive session is what the user wants when there is no prompt at all
        interactive = bool(interactive or i) or not (prompt or prompt_file)
        extra = [str(x) for x in (unparsed or [])]
        conversation = str(conversation or resume or '').strip()

        # "--new" is also a control flag of the task engine (a fresh cache entry), which keeps it for itself: read it
        # from the engine's control records as well
        tasks_ctx = ctx.get('tasks') or {}
        new = bool(new or (tasks_ctx.get('run_control') or {}).get('new') or (tasks_ctx.get('cparams') or {}).get('new'))

        # 0. the model and the effort -> the harness's own flags, from the tool's _desc_models.yaml
        model_name, effort_name, note = self._split_model(model, effort)
        model_flags = []
        if model_name or effort_name:
            if note:
                notes.append(note)
            models_desc, models_file, why = self._load_models(harness)
            if models_desc is None:
                notes.append('%s: --model and --effort go to the harness as --model / --effort' % why)
            notes += self._check_model(models_desc, model_name, effort_name, today)
            model_flags, model_t, effort_t = self._native_flags(models_desc, model_name, effort_name)

            # the same flag after "--" would contradict them: run-ai's wins (only for a plain "<flag> <value>" pair)
            for tmpl, what in ((model_t if model_name else None, 'model'), (effort_t if effort_name else None, 'effort')):
                if tmpl and len(tmpl) == 2 and tmpl[1] in ('{{model}}', '{{effort}}') and tmpl[0].startswith('-'):
                    old, extra = self._pull_flag(extra, tmpl[0])
                    if old is not None:
                        notes.append('the %s given after "--" (%s %s) is replaced by --%s=%s' % (
                            what, tmpl[0], old, what, model_name if what == 'model' else effort_name))
            if hk == 'openclaw' and interactive and '--model' in model_flags:
                # OpenClaw's terminal UI refuses --model (only "openclaw agent" takes it): the model is chosen in it
                k = model_flags.index('--model')
                model_flags = model_flags[:k] + model_flags[k + 2:]
                notes.append('openclaw: its terminal UI takes no --model - type "/model %s" in it, or make it the default '
                             'once with "cx tool run openclaw -- models set %s"' % (model_name, model_name))
            extra = model_flags + extra
            if model_flags:
                notes.append('model flags: %s' % ' '.join(model_flags))

        # 1. the project and its !AI folder
        scratch_label = log_project if log_project is not None else l
        scratch = scratch_label is not None and scratch_label is not False
        read_only = dry_run or _truthy(conversations) or _truthy(cs) or _truthy(pending) or _truthy(summarize) or _truthy(apply_pending)
        if scratch:
            if project or conversation:
                return self.cm.error('-l / --log_project creates a new workspace: do not combine it with --project or --conversation')
            if not isinstance(scratch_label, (str, bool)):
                return self.cm.error('-l / --log_project takes a label after =, or a bare flag')
            r = self._log_project(scratch_label, read_only)
            if r['return'] > 0:
                return r
            project_path, cref, how = r['path'], '', 'a temporary log project (-l / --log_project)'
            if prompt_file:
                prompt_file = os.path.abspath(prompt_file)
        else:
            r = self._resolve_project(project, con, space, ai_dir)
            if isinstance(r, dict):
                return r
            project_path, cref, how = r
        alias = self._alias_of(cref, project_path)
        ai_root = os.path.join(project_path, ai_dir)
        mem_dir = os.path.join(ai_root, MEMORY_DIR)
        skills_dir = os.path.join(ai_root, SKILLS_DIR)
        log_dir = os.path.join(ai_root, LOG_DIR)

        if scratch and con:
            print('cMeta info: scratch workspace%s: %s' % (' (preview)' if read_only else '', project_path))
            print('cMeta info: memory and records: %s' % ai_root)
        # (--no_log makes no folder, so there is nothing to ask about)
        if not scratch and not cref and not read_only and not no_log:
            r = self._confirm_new_ai(ctx, project_path, ai_root)
            if r['return'] > 0:
                return r

        # the stamp names the records of this run and, for a new conversation, the conversation (reserved below for a
        # run that writes records)
        stamp, stamp_lock = self._new_stamp(log_dir, False)
        stamp_made = []

        # 1b. the !AI folder as the sync left it: the two copies it keeps of a file changed on two machines are merged
        #     back when the file is a record of run-ai's own, and listed for the agent when it is a memory or a skill;
        #     a run of this project recorded as running elsewhere is reported (--other_runs: report | ask | refuse - a
        #     line and no question by default); a marker left on this machine by a run that is gone is removed
        sync_notes = CONV.consolidate_log(log_dir)
        conflicts = [(os.path.relpath(o, ai_root).replace('\\', '/'), [os.path.basename(c) for c in cs])
                     for o, cs in CONV.conflict_copies(ai_root)] if os.path.isdir(ai_root) else []
        elsewhere, here, cleared = (CONV.other_runs(log_dir, recorded=recorded_process_alive) if os.path.isdir(log_dir)
                                    else ([], [], []))
        for d in cleared:
            sync_notes.append('the marker of run %s (%s) was left by a run of this machine that is gone - removed' % (d.get('stamp'), d.get('harness') or '?'))
        for d in here:
            sync_notes.append('another run of this project is running on this machine: %s (%s, conversation %s, since %s)' % (
                d.get('stamp'), d.get('harness') or '?', d.get('conversation') or '?', str(d.get('started') or '?')[11:16]))
        for d in elsewhere:
            age = d.get('hours')
            stale = age is not None and age >= CONV.STALE_HOURS
            sync_notes.append('a run of this project is recorded as running on %s: %s (%s, conversation %s, started %s%s) - %s' % (
                d.get('host') or 'another machine', d.get('stamp'), d.get('harness') or '?', d.get('conversation') or '?',
                str(d.get('started') or '?')[:16], (', %.0f h ago' % age) if age is not None else '',
                ('probably over and its end not synced yet: delete %s if so' % os.path.basename(d['_path'])) if stale else
                'if it still runs, the memory files of this project may change under this one - work in another project, or go on with care'))
        if conflicts:
            sync_notes.append('the sync kept two versions of %d file(s) of %s (changed on two machines) - to consolidate: %s' % (
                len(conflicts), AI_DIR, '; '.join('%s (%s)' % (o, ', '.join(cs)) for o, cs in conflicts[:8]) + (' ...' if len(conflicts) > 8 else '')))
        live = [d for d in elsewhere if d.get('hours') is None or d['hours'] < CONV.STALE_HOURS]
        other_mode = str(other_runs or self._run_ai_config().get(CONFIG_OTHER_RUNS_KEY) or 'report').strip().lower()
        if other_mode not in OTHER_RUNS_MODES:
            return self.cm.error('--other_runs must be one of %s (got "%s")' % (', '.join(OTHER_RUNS_MODES), other_mode))
        if live and other_mode != 'report' and not (_truthy(conversations) or _truthy(cs) or _truthy(summarize) or dry_run):
            what = 'a run of this project is recorded as running on %s (%s)' % (
                ', '.join(sorted({str(d.get('host') or '?') for d in live})), ', '.join(os.path.basename(d['_path']) for d in live))
            if other_mode == 'ask' and yes:
                sync_notes.append('%s; continued (--yes)' % what)
            elif other_mode == 'refuse' or ctx['control'].get('quiet', False) or not con or not bool(getattr(sys.stdin, 'isatty', lambda: False)()):
                return self.cm.error('%s - delete its marker if that run is over; --other_runs=report goes on regardless' % what)
            else:
                try:
                    answer = input('RUN-AI: %s. Continue anyway? [y/N] ' % what).strip().lower()
                except Exception:
                    answer = ''
                if answer not in ('y', 'yes'):
                    return self.cm.error('stopped: %s' % what)
                sync_notes.append('%s; continued on the user\'s word' % what)
        notes += sync_notes

        if _truthy(conversations) or _truthy(cs):
            return self._list_conversations(log_dir, project_path, con, sync_notes)
        if _truthy(summarize):
            return self._summarize(ctx, log_dir, conversation, harness, task_ref, extra, model_name, project_path, con, verbose, space)

        # what the run may write: --write / -w, else --yes (project), else this machine's config, else "ask"; the guard
        # of the used artifacts follows it unless --context_guard names one
        write_mode, write_from, err = self._write_mode(write, w, yes)
        if err:
            return self.cm.error(err)
        guard_mode = str(context_guard or WRITE_GUARD[write_mode]).strip().lower()
        if guard_mode not in GUARD_MODES:
            return self.cm.error('--context_guard must be one of %s (got "%s")' % (', '.join(GUARD_MODES), context_guard))

        if pending or apply_pending:
            sources, skipped = self._context_sources(project_path, context, max(1, int(context_depth or 1)), context_limit, skip_ai_uses, cref)
            return self._pending(ai_root, '' if no_log else log_dir, cref or project_path, self._stage_sources(sources, ai_root),
                                 bool(apply_pending), bool(yes or ctx['control'].get('quiet', False)), con, space, stamp)

        # the harness's side of the write mode: "yes" for its task (its own flags that stop the questions and lift the
        # sandbox), or its read-only mode
        forward_yes = False
        if write_mode in ('project', 'all'):
            forward_yes = bool(yes) or self._harness_takes(harness, 'yes', YES_HARNESSES)
            notes.append('write: %s (%s) - %s; the memory and skills of the used artifacts %s' % (
                write_mode, write_from,
                ('%s asks nothing and may write' % harness) if forward_yes else
                ('%s has no switch for its questions that run-ai knows: it follows its own settings' % harness),
                'may be changed directly (kept, recorded there, the versions before the run saved)' if guard_mode == 'keep' else
                {'restore': 'take proposals only (a direct change is put back and staged)', 'ask': 'take proposals (you are asked about a direct change)',
                 'report': 'are compared after the run (a direct change is reported)', 'off': 'are not looked at after the run'}[guard_mode]))
        elif write_mode == 'none':
            read_only = self._harness_value(harness, 'read_only', READ_ONLY_FLAGS)

            # the same setting given after "--" is the user's own choice for this run
            names = ('--sandbox', '-s') if hk == 'codex' else ((read_only[0],) if read_only else ())
            own = [x for x in extra if x.split('=')[0] in names or (hk == 'codex' and 'sandbox_mode' in x)]
            if read_only and not own:
                extra = read_only + extra
            notes.append('write: none (%s) - read-only: %s%s' % (
                write_from,
                ('%s runs with %s' % (harness, ' '.join(read_only))) if (read_only and not own) else
                ('the flags after "--" decide (%s)' % ' '.join(own)) if own else
                ('%s has no read-only mode that run-ai knows - it is told to change nothing, and nothing enforces that' % harness),
                '; --yes is left out' if yes else ''))
        elif write_from != 'default':
            notes.append('write: ask (%s) - %s asks before it edits or runs a command' % (write_from, harness))

        # Codex's SQLite state (the index of its threads, their history) stays in its own home, as every harness's store
        # does; what travels with the project is the session's own file under its unique name (!AI/sessions,
        # CONV.NATIVE_COPIED), which is all "codex resume" needs. Until 2026-11-17 that state was put INSIDE the project
        # by default (CODEX_SQLITE_HOME = !AI/codex, honoured since Codex 0.160). It did not work as meant: in every new
        # folder Codex rebuilds the index from ALL the rollouts of the machine (each project got the list of every
        # session, 300 of them); its shared background server writes into the folder it was started with, for days and
        # for every project; and a fixed-name database that two machines change is a conflict in a sync.
        # --codex_state=project still gives a self-contained folder. The lookups of conversations.py read the store in
        # use, before and after the run, and after it the folder those earlier runs left in the project.
        codex_dir = ''
        project_codex = os.path.join(ai_root, 'codex')
        codex_state = str(codex_state or 'home').strip().lower()
        if codex_state not in ('home', 'project'):
            return self.cm.error('--codex_state is "home" (Codex\'s own store, the default) or "project" (%s/codex), not "%s"' % (AI_DIR, codex_state))
        if codex_state == 'project':
            if hk == 'codex':
                codex_dir = project_codex

            # the transcript of a run with another harness re-exports the codex segments of the conversation from there too
            CONV.set_codex_sqlite_home(project_codex if (codex_dir or os.path.isdir(project_codex)) else '')
        else:
            CONV.set_codex_sqlite_home('', earlier=project_codex if os.path.isdir(project_codex) else '')

        # 1a. the conversation: continue the latest (default), a given one, or start a new one
        conv, conv_how, native_sid, new_sid, handover = None, '', '', '', ''
        if no_log:
            notes.append('--no_log: no conversation is recorded or continued (the harness starts a fresh session)')
        else:
            if not dry_run:
                stamp_made = [d for d in (log_dir, ai_root) if not os.path.isdir(d)]
                stamp, stamp_lock = self._new_stamp(log_dir, True)
            if conversation:
                conv, err = CONV.find_conversation(log_dir, conversation)
                if err:
                    self._release_stamp(stamp_lock, stamp_made)
                    return self.cm.error(err)
            elif not new:
                convs = CONV.list_conversations(log_dir)
                conv = convs[0] if convs else None
            if conv is None:
                title = CONV.title_from_prompt(prompt or (('file ' + os.path.basename(prompt_file)) if prompt_file else ''), interactive, stamp)
                conv = CONV.new_conversation(log_dir, stamp, project_path, cref, title)
                conv_how = 'new'
                if new and CONV.list_conversations(log_dir):
                    notes.append('--new: a new conversation %s (the previous ones stay in %s; --conversations lists them)' % (stamp, log_dir))
            else:
                conv_how = 'continued'
                notes += self._recover_sessions(conv, project_path)
            sess = (conv.get('sessions') or {}).get(hk) or {}
            if sess.get('id') and hk in CONV.NATIVE_COPIED:
                # the native session travels with the project: this machine's copy goes up to !AI/sessions (a session
                # made here before the copies existed), and a copy that went on on another machine comes back down
                try:
                    CONV.stash_session(ai_root, harness, sess['id'], project_path)
                    put, why_not = CONV.restore_session(ai_root, harness, sess['id'], project_path)
                except Exception as e:
                    put, why_not = 0, str(e)
                if put:
                    notes.append('%s: the session %s went on on another machine - its copy from %s/%s is put back here: '
                                 'resumed natively' % (hk, sess['id'], AI_DIR, CONV.SESSIONS_DIR))
                elif why_not and not CONV.session_exists(harness, sess['id'], project_path):
                    notes.append('%s: the session %s cannot be resumed here: %s' % (hk, sess['id'], why_not))
            if sess.get('id') and CONV.session_exists(harness, sess['id'], project_path):
                native_sid = sess['id']
                if hk == 'codex':
                    pass        # run-codex --resume=<id> (a sub-command, not a flag)
                else:
                    extra = CONV.resume_flags(harness, native_sid, interactive, self._harness_value(harness, 'resume', {})) + extra
            else:
                if conv_how == 'continued' and conv.get('runs'):
                    # a hand-over needs something to hand over: a session that was quit before its first message
                    # leaves nothing in the store and nothing in the transcript
                    has_content = any(s.get('exported') for s in (conv.get('sessions') or {}).values()) or \
                        any(os.path.isfile(os.path.join(log_dir, '%s.%s.output.txt' % (r.get('stamp'), r.get('harness')))) for r in conv['runs'])
                    if has_content:
                        if not sess.get('id'):
                            why = 'no %s session in it yet' % hk
                        elif hk == 'codex' and CONV.codex_known(sess['id']):
                            # the project's Codex store travels, the session's rollout file does not
                            why = 'its %s session %s ran on another machine and cannot be resumed here' % (hk, sess['id'])
                            notes.append('codex: the session %s ran on another machine (its rollout is not in this machine\'s '
                                         'CODEX_HOME): a new codex session, with the transcript handed over' % sess['id'])
                        else:
                            why = 'its %s session %s is not in the store any more' % (hk, sess['id'])
                        handover = CONV.handover_text(conv, harness, log_dir, why)
                    else:
                        notes.append('the previous run(s) of this conversation left no transcript (quit before the first message): '
                                     'a fresh %s session, nothing to hand over' % hk)
                if CONV.chooses_id(harness, self._harness_value(harness, 'chooses_session_id', {})):
                    new_sid = CONV.new_id()
                    extra = CONV.new_session_flags(harness, new_sid, conv['id'], alias, interactive) + extra

        # 1b. the context: other artifacts' memory and skills, read-only (--context, then ai_uses), after the
        #     orientation every harness gets first (where this project keeps its memory, skills and conversations)
        sources, skipped = self._context_sources(project_path, context, max(1, int(context_depth or 1)), context_limit, skip_ai_uses, cref)
        own_skills = self._list_skills(skills_dir)
        for name, changed, src in self._skill_drift(skills_dir):
            again = 'cxt import-ai "--project=%s" "--skills=%s" --overwrite' % (cref or project_path, src)
            notes.append({'source': 'WARNING: the skill %s is older than the one it was imported from, %s, which changed since: %s renews the copy',
                          'copy': 'the skill %s was changed here since it was imported from %s (which was not): carry the change over there '
                                  'if it should stay - %s would drop it',
                          'both': 'WARNING: the skill %s and the one it was imported from, %s, both changed since the import: compare them; '
                                  '%s takes the source\'s'}[changed] % (name, src, again))

        # the used artifacts are read-only for the run: each gets its staging folder under this project's !AI/pending
        guarded = self._stage_sources(sources, ai_root)

        # a budget, on request: over the token limit, the context sources are left out from the last - the lowest
        # this machine's test place, said to the harness (the task test-session; none - no line)
        test_place = self._test_place()

        # priority: this machine's mapping, the repository's default, the deeper levels - until the estimate fits
        if sources and (_truthy(trim_context) or _truthy(self._run_ai_config().get(CONFIG_TRIM_KEY))):
            limit_now, limit_now_from = self._token_limit(max_context_tokens)
            index_fp = os.path.join(mem_dir, INDEX_FILE)
            index_now = ''
            if os.path.isfile(index_fp):
                with open(index_fp, encoding='utf-8', errors='replace') as f:
                    index_now = f.read()

            def estimate(kept):
                return self._estimate([
                    ('orientation', self._orientation(ai_root, conv, conv_how, log_dir, own_skills, kept, guard_mode,
                                                      own_workspace='~/.openclaw/workspace' if hk == 'openclaw' else '', write=write_mode,
                                                      conflicts=conflicts, elsewhere=elsewhere, test_place=test_place), ''),
                    ('memory index', index_now, ''), ('skills', ' '.join('%s %s' % (n, d) for n, d, fp in own_skills), ''),
                    ('context sources', self._render_context(kept, True, guard_mode == 'keep') if kept else '', ''),
                    ('hand-over', handover, ''), ('prompt', prompt or '', '')])[1]
            left_out = []
            while sources and estimate(sources) > limit_now:
                left_out.insert(0, sources.pop())
            if left_out:
                notes.append('context trimmed to the limit of %s tokens (%s; --trim_context): left out %s' % (
                    '{:,}'.format(limit_now), limit_now_from, '; '.join(s['label'] for s in left_out)))
                skipped += [(s['label'], 'left out to fit the token limit (--trim_context)') for s in left_out]
                guarded = self._stage_sources(sources, ai_root)
        pending_root = os.path.join(ai_root, PEND.PENDING_DIR)

        # OpenClaw runs a turn in its own workspace (~/.openclaw/workspace, from its config), whatever the current
        # directory: it is told where the project is. Its workspace is not moved to the project, since OpenClaw keeps
        # its persona files there (AGENTS.md, SOUL.md, ...)
        orientation = self._orientation(ai_root, conv, conv_how, log_dir, own_skills, sources, guard_mode,
                                        own_workspace='~/.openclaw/workspace' if hk == 'openclaw' else '', write=write_mode,
                                        conflicts=conflicts, elsewhere=elsewhere, test_place=test_place)
        context_text = ''

        # with --no_log the files of the run go to the temp directory under names nobody can guess, and are removed after it
        temp_tag = 'run-ai-%s-%s' % (stamp, CONV.new_id()[:8])
        temp_files = []
        context_file = os.path.join(log_dir, '%s.%s.context.md' % (stamp, harness)) if not no_log else \
            os.path.join(tempfile.gettempdir(), '%s.%s.context.md' % (temp_tag, harness))
        if no_log:
            temp_files.append(context_file)

        # 2. the sub-task's parameters: everything the user gave, plus the records in !AI/log
        # login or a gateway for this run: the flag, the project's _desc.yaml (ai_gateway), this machine's config; the
        # harness task connects (or runs as before with login)
        # ... and, before them all, what the project ran with last (run_ai_config.gateway, with its harness): a run
        # keeps its login or its gateway until a flag says otherwise - never moved to another account by a config
        # that changed meanwhile
        gateway, gw, g_notes, g_err = self._gateway_flags(ctx, harness, gateway, gw, ln, gw_default, gw_unset, con, dry_run)
        if g_err:
            return g_err
        notes += g_notes
        recorded = saved.get('gateway', '') if saved.get('harness', '').lower() == harness else ''
        gateway_name, gateway_how, g_err, g_note = self._gateway_choice(ctx, hk, gateway, gw, ln, project_path, recorded)
        if g_err:
            return g_err
        if g_note:
            notes.append(g_note)
        # what the run talks to, always said (the user, 2026-11-19: "print a line when we start run-ai, what is
        # actually used"): the tool's own login, or a gateway - its address, where it passes the traffic on, who pays
        gateway_line = self._gateway_line(hk, gateway_name, gateway_how)
        if gateway_name != 'login' and hk == 'claude' and not self._gateway_own_login(gateway_name):
            notes.append('the claude.ai connectors (a CRM, Microsoft 365, ...) are unavailable in a gateway session - -ln for a login session')

        # how long the provider is asked to keep the prompt cache of this conversation: the flag; else, on a key -
        # where a harness asks for the short lifetime by itself - this machine's default; else the harness decides
        on_key = gateway_name != 'login' and not self._gateway_own_login(gateway_name)
        kept = 0
        if conv is not None and conv_how == 'continued':
            # the lifetime this conversation has: what its last run with this harness asked for
            for earlier in reversed(conv.get('runs') or []):
                if CONV.harness_key(str(earlier.get('harness') or '')) == hk:
                    kept = earlier.get(CONFIG_PROMPT_CACHE_KEY) or 0
                    break
        cache_minutes, cache_from, c_err = self._prompt_cache(harness, task_ref, prompt_cache_minutes, on_key, kept=kept)
        if c_err:
            self._release_stamp(stamp_lock, stamp_made)
            return self.cm.error(c_err)
        cache_asked = ('%d min - %s' % (cache_minutes, cache_from)) if cache_minutes else cache_from

        params = {'prompt': prompt, 'prompt_file': prompt_file, 'interactive': interactive, 'stats': stats}
        if self._harness_takes(harness, 'gateway', GATEWAY_HARNESSES):
            params['gateway'] = gateway_name        # the harness task connects, or runs as before with login
        elif gateway_name != 'login':
            return self.cm.error(self._no_gateway_support(harness))

        # only when asked for: not every run-<harness> task has them (run-openclaw has neither)
        if cache_minutes:
            params[CONFIG_PROMPT_CACHE_KEY] = cache_minutes
        if compact_value:
            params[AUTOCOMPACT_KEY] = compact_value
        compact_asked = ('%s - %s' % (compact_value, compact_from)) if compact_value else (compact_from or 'the harness decides')

        # the screen of an interactive run: the harness task reads the terminal's request (CMETA_NO_ALT_SCREEN), so the
        # flag and the config put it there - or take it out, with the harness's own variable, for a flag that says no
        screen_on, screen_from = self._main_screen(harness, main_screen)
        screen_env = {}
        if interactive and screen_on is True:
            screen_env[NO_ALT_SCREEN_ENV] = '1'
            if not self._harness_takes(harness, 'main_screen', MAIN_SCREEN_HARNESSES):
                notes.append('main screen asked (%s), but run-ai knows no way to keep %s there: it may keep its history '
                             'inside itself' % (screen_from, harness))
        elif interactive and screen_on is False:
            screen_env.update({k: None for k in (NO_ALT_SCREEN_ENV,) + HARNESS_SCREEN_VARIABLES})
        screen_asked = ('main - %s' % screen_from) if (interactive and screen_on) else (
            ('the harness decides - %s' % screen_from) if (interactive and screen_on is False) else
            ('the harness decides' if interactive else 'none (a prompt run)'))
        if forward_yes:
            params['yes'] = True
        if reproducible:
            params['reproducible'] = True
        if harness == 'claude' and add_repos:
            params['add_repos'] = add_repos
        if native_sid and hk == 'codex':
            params['resume'] = native_sid
        if not no_log:
            params['output_file'] = os.path.join(log_dir, '%s.%s.output.txt' % (stamp, harness))
            if stats and not interactive:
                params['stats_file'] = os.path.join(log_dir, '%s.%s.stats.json' % (stamp, harness))

            # a prompt too long for a command line argument (an interactive session preloads it that way; opencode and
            # openclaw have no stdin mode) is written here by the run task, and the harness is asked to read it first
            if self._harness_takes(harness, 'long_prompt_file', LONG_PROMPT_HARNESSES):
                params['long_prompt_file'] = os.path.join(log_dir, '%s.%s.prompt.md' % (stamp, harness))
        else:
            params['skip_output_file'] = True       # else the run task writes run-<harness>-output.txt into the project
            # (and a long prompt goes to a temporary file the run task removes afterwards)

        # 3. how this harness reads (and, for claude, writes) the project's memory and skills
        env = {}
        settings, settings_file = None, ''
        mem_posix = mem_dir.replace('\\', '/')
        plugin_dirs = []
        if harness == 'claude':
            n_seed, native = self._seed_memory(project_path, mem_dir, apply=not (dry_run or no_seed))
            if n_seed:
                notes.append("%s %d memory file(s) from Claude's native folder %s (left as it is)" % (
                    'NOT copied (--no_seed):' if no_seed else ('would seed' if dry_run else 'seeded'), n_seed, native))
            user, extra, warn = self._user_settings(extra)
            if warn:
                notes.append(warn)
            else:
                settings = self._claude_settings(mem_posix, user)
                settings_file = os.path.join(log_dir, '%s.claude.settings.json' % stamp) if not no_log else \
                    os.path.join(tempfile.gettempdir(), '%s.claude.settings.json' % temp_tag)
                if no_log:
                    temp_files.append(settings_file)
                extra = ['--settings', settings_file] + extra
                notes.append('memory: read and written in %s (autoMemoryDirectory)' % mem_dir)
            if own_skills:
                plugin_file, created = self._ensure_plugin(ai_root, alias, cref, apply=not dry_run)
                plugin_dirs.append(ai_root)
                notes.append('skills: %d in %s, loaded as the plugin "%s" (--plugin-dir%s)' % (
                    len(own_skills), skills_dir, self._plugin_name(alias), '; plugin.json written' if created else ''))
            for s in sources:
                if s['plugin']:
                    plugin_dirs.append(s['plugin'])
            have_plugins = {os.path.normcase(os.path.abspath(extra[k + 1])) for k, x in enumerate(extra) if x == '--plugin-dir' and k + 1 < len(extra)}
            for d in plugin_dirs:
                if os.path.normcase(os.path.abspath(d)) not in have_plugins:
                    extra += ['--plugin-dir', d]

            # the orientation and the context go into the system prompt; a --append-system-prompt[-file] of the user's is
            # kept in front of them
            context_text = orientation + (self._render_context(sources, False, guard_mode == 'keep') if sources else '')
            user_file, extra = self._pull_flag(extra, '--append-system-prompt-file')
            user_text, extra = self._pull_flag(extra, '--append-system-prompt')
            if user_file and os.path.isfile(user_file):
                with open(user_file, encoding='utf-8', errors='replace') as f:
                    user_text = (user_text + '\n\n' if user_text else '') + f.read()
            if user_text:
                context_text = user_text.rstrip() + '\n\n' + context_text
            extra += ['--append-system-prompt-file', context_file]

            # read access to the context folders, so that a memory or a skill can be opened from the project
            have = {os.path.normcase(os.path.abspath(extra[k + 1])) for k, x in enumerate(extra) if x == '--add-dir' and k + 1 < len(extra)}
            for s in sources:
                if os.path.normcase(os.path.abspath(s['root'])) not in have:
                    extra += ['--add-dir', s['root']]
        else:
            own = self._memory_text(ai_root)
            if own_skills:
                own += self._skills_text('this project (%s/%s)' % (AI_DIR, SKILLS_DIR), own_skills)
                notes.append('skills: %d in %s, listed for the harness in the prompt' % (len(own_skills), skills_dir))
            context_text = orientation + (self._render_context(sources, True, guard_mode == 'keep') if sources else '')
            if hk == 'codex' and not interactive and '--skip-git-repo-check' not in extra:
                # "codex exec" refuses a folder that is neither a git repository nor a trusted project without it
                extra = ['--skip-git-repo-check'] + extra
            if hk == 'codex':
                # no --add-dir for the context: codex's --add-dir means "more WRITABLE roots" and codex refuses to start
                # with it under its read-only sandbox; the context is read-only anyway and codex reads the files named
                # in the context text as it is. Instructions that ask codex for session files of its own are overruled:
                # run-ai keeps the conversation itself
                own += ('Session records: run-ai keeps this session in %s/%s (the conversation and its transcript); do not write '
                        'resume scripts or session summaries into the project folder.\n' % (AI_DIR, LOG_DIR))
                if codex_dir:
                    env['CODEX_SQLITE_HOME'] = codex_dir
                    notes.append('codex state: the index of its threads and their history in %s (CODEX_SQLITE_HOME, --codex_state=project)' % codex_dir)
                    if interactive and '--no-daemon' not in extra:
                        # the session itself owns that folder and lets go of it at its end: Codex's shared background
                        # server would keep the folder of the session that started it, for every later session of
                        # every project ("codex exec" does not use that server)
                        extra = ['--no-daemon'] + extra
                        notes.append('codex: --no-daemon - this session keeps its state in the project, so it runs without Codex\'s shared background server')
                elif os.path.isdir(project_codex):
                    notes.append('codex state: in its own home (CODEX_HOME); %s, left by earlier runs, is read for their sessions and no longer written' % project_codex)
                # a run's context is what run-ai hands it: Codex's own memory across sessions stays off
                extra = CONV.codex_without_memories(extra)
            if hk == 'gemini':
                # gemini's equivalent of --add-dir: the context folders join the workspace, so a memory can be read.
                # Gemini CLI splits each value at its commas, so a folder with a comma in its path cannot be mounted:
                # its index is in the prompt all the same
                for s in sources:
                    if ',' in s['root']:
                        notes.append('context: %s is not mounted for gemini (--include-directories splits a path at its commas); '
                                     'its memory index is in the prompt' % s['root'])
                    else:
                        extra += ['--include-directories', s['root']]
            if hk == 'agy':
                # agy takes extra workspace folders like claude (repeatable --add-dir); its own file tools stay inside the
                # workspace by default (allowNonWorkspaceAccess), so a context memory must be mounted to be readable
                for s in sources:
                    extra += ['--add-dir', s['root']]
            memory_text = self._memory_text(ai_root)
            if hk == 'opencode':
                files = [(os.path.join(mem_dir, INDEX_FILE)).replace('\\', '/'), (os.path.join(mem_dir, '*.md')).replace('\\', '/'),
                         context_file.replace('\\', '/')]
                config = {'instructions': files}

                # opencode's --add-dir: a path outside the project is the permission external_directory, "ask" by
                # default and refused in "opencode run" - so the context folders are allowed (subfolders included)
                if sources:
                    config['permission'] = {'external_directory': {s['root'].replace('\\', '/').rstrip('/') + '/*': 'allow' for s in sources}}

                # a refused tool call ends opencode's loop at once: a one-prompt run then returns no text at all
                # (opencode 1.18); with this the model is told about the refusal and answers
                if not interactive:
                    config['experimental'] = {'continue_loop_on_deny': True}

                env['OPENCODE_CONFIG_CONTENT'] = json.dumps(config)
                notes.append('memory: read from %s as instructions (OPENCODE_CONFIG_CONTENT), with the orientation%s; opencode has no memory of its own' % (
                    mem_dir, ' and the context' if sources else ''))
                if sources:
                    notes.append('context folders: readable for opencode (permission external_directory in OPENCODE_CONFIG_CONTENT)')
                text = own.replace(memory_text, '')     # the memory, the orientation and the context go through the instructions
            else:
                text = context_text + own
                # codex: its own memory across sessions is switched off above; the others keep theirs in their home
                its_own = ('%s\'s own memory across sessions is off (--disable memories)' % harness) if (hk == 'codex' and '--disable' in extra) \
                    else ('%s keeps its own memory in its home (v1)' % harness)
                if memory_text.strip():
                    notes.append('memory: the index of %s%s is prepended to the prompt (%d chars); %s' % (
                        mem_dir, ' and the context' if context_text else '', len(text), its_own))
                else:
                    notes.append('memory: %s has nothing yet; %s' % (mem_dir, its_own))
            if text.strip():
                params['prompt'] = text + '\n' + CONV.REQUEST_MARK + '\n' + (prompt or '')
        if handover:
            if CONV.REQUEST_MARK not in (params.get('prompt') or ''):
                params['prompt'] = CONV.REQUEST_MARK + '\n' + (params.get('prompt') or '')
            params['prompt'] = handover + '\n' + params['prompt']
        for s in sources:
            if s.get('plain'):
                notes.append('context: %s (%s) <- a plain artifact (no %s memory or skills): its folder %s is in the context' % (
                    s['label'], s['kind'], AI_DIR, s['root']))
                continue
            notes.append('context: %s (%s) <- %s%s' % (s['label'], s['kind'], s['memory_dir'] if s['has_memory'] else 'no memory',
                                                     (', %d skill(s)%s' % (len(s['skills']), ' as a plugin' if (s['plugin'] and harness == 'claude') else ' listed')) if s['skills'] else ''))
        for label, why in skipped:
            notes.append('context skipped: %s - %s' % (label, why))
        if guarded:
            notes.append('context guard: %s' % {'ask': 'after the run you are asked about any direct change in a used artifact\'s memory or skills; not kept (or nobody to ask), it becomes a proposal in %s and the file is put back' % pending_root,
                                                'restore': 'a direct change in a used artifact\'s memory or skills becomes a proposal in %s and the file is put back' % pending_root,
                                                'report': 'direct changes in the used artifacts\' memory and skills are reported after the run',
                                                'keep': 'direct changes in the used artifacts\' memory and skills are kept: listed after the run, recorded in the '
                                                        'artifact\'s %s/%s, the versions before the run saved in %s' % (
                                                            AI_DIR, LOG_DIR, ('%s/%s.before' % (log_dir, stamp)) if not no_log else 'no folder (--no_log)'),
                                                'off': 'off (--context_guard=off)'}[guard_mode])
            staged_now = PEND.count(pending_root, guarded)
            if staged_now:
                notes.append('%d change(s) for used artifacts are staged: "cxt run-ai --pending" lists them, "--apply_pending" applies them on your word' % staged_now)

        # the estimate of what the harness will be given, against the limit
        index_fp = os.path.join(mem_dir, INDEX_FILE)
        index_text = ''
        if os.path.isfile(index_fp):
            with open(index_fp, encoding='utf-8', errors='replace') as f:
                index_text = f.read()
        parts = [('orientation', orientation, ''),
                 ('memory index', index_text, '%d entries%s' % (index_text.count('\n- ') + (1 if index_text.lstrip().startswith('- ') else 0),
                                                              ', read by claude at start' if harness == 'claude' else ', in the prompt')),
                 ('skills', ' '.join('%s %s' % (n, d) for n, d, fp in own_skills), '%d skill(s)' % len(own_skills)),
                 ('context sources', self._render_context(sources, True, guard_mode == 'keep') if sources else '', '%d source(s): their indexes and skills' % len(sources)),
                 ('hand-over', handover, ''),
                 ('prompt', prompt or '', ('file ' + os.path.basename(prompt_file)) if prompt_file else '')]
        est_rows, est_total = self._estimate(parts)
        limit, limit_from = self._token_limit(max_context_tokens)
        cache_line = self._cache_line(harness, conv if conv_how == 'continued' else None)
        over = est_total > limit

        conv_line = ''
        if conv is not None:
            if conv_how == 'new':
                conv_line = 'new conversation %s' % conv['id']
            elif native_sid:
                conv_line = 'conversation %s continued: %s resumes its session %s' % (conv['id'], hk, native_sid)
            elif handover:
                conv_line = 'conversation %s continued with %s: the transcript is handed over in the prompt' % (conv['id'], hk)
            else:
                conv_line = 'conversation %s continued with a fresh %s session (nothing to hand over)' % (conv['id'], hk)
            if new_sid:
                conv_line += ' (new %s session %s)' % (hk, new_sid)
            elif not native_sid and not CONV.chooses_id(harness, self._harness_value(harness, 'chooses_session_id', {})):
                conv_line += ' (the %s session id is read from its store after the run)' % hk

        if con:
            print('')
            print('%sRUN-AI: harness %s -> task %s' % (space, harness, task_ref))
            print('%s        project: %s' % (space, project_path))
            print('%s                 %s%s' % (space, how, (' - ' + cref) if cref else ''))
            print('%s        !AI:     %s' % (space, ai_root))
            if model_name or effort_name:
                print('%s        model:   %s%s' % (space, model_name or '(the harness default)', (', effort ' + effort_name) if effort_name else ''))
            print('%s        gateway: %s' % (space, gateway_line))
            print('%s        prompt cache: %s' % (space, cache_asked))
            if compact_value or compact_from:
                print('%s        autocompact: %s' % (space, compact_asked))
            if interactive:
                print('%s        screen:  %s' % (space, screen_asked))
            if conv_line:
                print('%s        %s' % (space, conv_line))
            for n in notes:
                print('%s        %s' % (space, n))
            if not no_log:
                print('%s        log:     %s' % (space, os.path.join(log_dir, '%s.%s.*' % (stamp, harness))))
            if extra:
                print('%s        flags:   %s' % (space, ' '.join(extra)))
            if params.get('resume'):
                print('%s        run-codex --resume=%s' % (space, params['resume']))
            if settings is not None:
                print('%s        settings: %s' % (space, json.dumps(settings)))
            if handover:
                print('%s        hand-over: %s' % (space, handover.strip()))
            print('%s        context estimate (chars/%d; the harness counts afterwards):' % (space, TOKEN_CHARS))
            for label, n, note in est_rows:
                print('%s          %-16s %7s tokens%s' % (space, label, '{:,}'.format(n), ('   ' + note) if note else ''))
            print('%s          %-16s %7s tokens   limit %s (%s)%s' % (space, 'total', '{:,}'.format(est_total), '{:,}'.format(limit), limit_from,
                                                                     '   OVER THE LIMIT' if over else ''))
            if cache_line:
                print('%s          %s' % (space, cache_line))

        if dry_run:
            if con:
                print('%sDRY RUN - nothing was run or created.' % space)
            return {'return': 0, 'dry_run': True, 'harness': harness, 'task': task_ref, 'model': model_name, 'effort': effort_name, 'gateway': gateway_name,
                    'model_flags': model_flags, 'project': project_path, 'cref': cref, 'how': how, 'ai_root': ai_root,
                    'conversation': conv['id'] if conv else '', 'conversation_how': conv_how, 'native_session': native_sid,
                    'new_session': new_sid, 'handover': handover, 'skills': [s[0] for s in own_skills], 'plugin_dirs': plugin_dirs,
                    'tokens_estimated': est_total, 'token_limit': limit, 'token_limit_from': limit_from, 'context_depth': context_depth,
                    'prompt_cache_minutes': cache_minutes, 'prompt_cache_from': cache_from,
                    'autocompact': compact_value, 'autocompact_from': compact_from, 'main_screen': screen_on,
                    'main_screen_from': screen_from,
                    'params': params, 'flags': extra, 'env': env, 'settings': settings, 'context': sources, 'context_skipped': skipped,
                    'write': write_mode, 'write_from': write_from, 'context_guard': guard_mode, 'notes': notes,
                    'other_runs': other_mode, 'running_elsewhere': [{k: v for k, v in d.items() if not k.startswith('_')} for d in elsewhere],
                    'conflicts': conflicts, 'log_project': project_path if scratch else ''}

        if over:
            quiet = bool(ctx['control'].get('quiet', False))
            interactive_terminal = bool(getattr(sys.stdin, 'isatty', lambda: False)())
            what = 'the estimated context is %s tokens, over the limit of %s (%s)' % ('{:,}'.format(est_total), '{:,}'.format(limit), limit_from)
            if quiet or yes or not con or not interactive_terminal:
                self._release_stamp(stamp_lock, stamp_made)
                return self.cm.error('%s - lower --context_depth / --context_limit, use --skip_ai_uses, trim the memory index, or raise '
                                     '--max_context_tokens (or cx config set %s --meta.%s=<n>)' % (what, CONFIG_ARTIFACT, CONFIG_TOKENS_KEY))
            try:
                answer = input('RUN-AI: %s. Continue anyway? [y/N] ' % what).strip().lower()
            except Exception:
                answer = ''
            if answer not in ('y', 'yes'):
                self._release_stamp(stamp_lock, stamp_made)
                return self.cm.error('stopped: %s' % what)
            notes.append('the context estimate (%s tokens) is over the limit (%s); continued on the user\'s word' % ('{:,}'.format(est_total), '{:,}'.format(limit)))

        # 3c. the project remembers what this run is made with (run_ai_config of its _desc.yaml) for the next run
        #     without flags - a cMeta artifact only: a plain folder or a scratch workspace has no _desc.yaml to keep it
        if cref and not scratch and not no_log:
            # the gateway as alias,UID: the next run finds it by its UID after a rename (2026-12-14)
            saved_note = self._record_run_config(project_path, {'harness': harness, 'model': model_name, 'effort': effort_name,
                                                                'gateway': self._gateway_ref(gateway_name)})
            if saved_note:
                notes.append(saved_note)
                if con:
                    print('%sRUN-AI: %s' % (space, saved_note))

        # 4. the folders, the settings and context files, the conversation and the run record (written before the run,
        #    so a crash still leaves a trace). --no_log leaves no folder behind: log/ is not made, and neither is a
        #    memory/ that does not exist yet - the one a harness writes a memory into is made by that write
        if not no_log:
            os.makedirs(mem_dir, exist_ok=True)
            os.makedirs(log_dir, exist_ok=True)
        if codex_dir:
            os.makedirs(codex_dir, exist_ok=True)
        if settings is not None:
            os.makedirs(os.path.dirname(settings_file), exist_ok=True)
            with open(settings_file, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(settings, f, indent=1)
        if context_file:
            os.makedirs(os.path.dirname(context_file), exist_ok=True)
            with open(context_file, 'w', encoding='utf-8', newline='\n') as f:
                f.write(context_text)
        run_entry = None
        if conv is not None:
            sid_now = native_sid or new_sid
            sessions = conv.setdefault('sessions', {})
            s = sessions.get(hk)
            if s and s.get('id') and s['id'] != sid_now:
                s.setdefault('previous', []).append({'id': s['id'], 'started': s.get('started', ''), 'runs': s.get('runs', 0),
                                                     'exported': s.get('exported', 0)})
                s['id'] = sid_now
                s['started'] = CONV.now_iso()
                s['runs'] = 0
            elif not s:
                s = sessions[hk] = {'id': sid_now, 'started': CONV.now_iso(), 'runs': 0}
            s['runs'] = int(s.get('runs') or 0) + 1
            s['last'] = CONV.now_iso()
            run_entry = {'stamp': stamp, 'harness': harness, 'mode': 'interactive' if interactive else 'prompt', 'model': model_name, 'gateway': gateway_name,
                         'effort': effort_name, 'prompt': CONV.title_from_prompt(prompt or (('file ' + os.path.basename(prompt_file)) if prompt_file else ''), interactive, stamp),
                         'started': CONV.now_iso(), 'host': CONV.host_name(), 'session': sid_now, 'resumed': bool(native_sid), 'handover': bool(handover),
                         'tokens_estimated': est_total, 'token_limit': limit}
            if cache_minutes:
                run_entry[CONFIG_PROMPT_CACHE_KEY] = cache_minutes
            if compact_value:
                run_entry[AUTOCOMPACT_KEY] = compact_value
            if interactive and screen_on is not None:
                run_entry[CONFIG_MAIN_SCREEN_KEY] = bool(screen_on)
            conv.setdefault('runs', []).append(run_entry)
            CONV.save_conversation(conv)
        record = os.path.join(log_dir, '%s.%s.run.md' % (stamp, harness)) if not no_log else ''
        if record:
            lines = ['# run-ai %s - %s' % (stamp, harness), '',
                     '| | |', '|---|---|',
                     '| harness | `%s` (task `%s`) |' % (harness, task_ref),
                     '| gateway | `%s` (%s) |' % (gateway_name, gateway_how),
                     '| project | `%s` |' % project_path,
                     '| resolved | %s%s |' % (how, (' - `%s`' % cref) if cref else ''),
                     '| started | %s |' % datetime.datetime.now().isoformat(timespec='seconds'),
                     '| host | %s |' % CONV.host_name(),
                     '| mode | %s |' % ('interactive' if interactive else 'one prompt (-p)'),
                     '| model | %s |' % (('`%s`' % model_name) if model_name else 'the harness default'),
                     '| effort | %s |' % (('`%s`' % effort_name) if effort_name else 'the harness default'),
                     '| prompt cache | %s |' % cache_asked,
                     '| autocompact | %s |' % compact_asked,
                     '| screen | %s |' % screen_asked,
                     '| write | `%s` (%s); context guard `%s` |' % (write_mode, write_from, guard_mode),
                     '| conversation | %s |' % (('`%s` - %s' % (conv['id'], conv_how + (', native resume' if native_sid else (', hand-over' if handover else '')))) if conv else 'none (--no_log)'),
                     '| session | %s |' % (('%s `%s`' % (hk, native_sid or new_sid)) if (native_sid or new_sid) else ('%s: read from its store after the run' % hk if conv else '')),
                     '| prompt | %d chars%s |' % (len(params.get('prompt') or ''), (' + file `%s`' % prompt_file) if prompt_file else ''),
                     '| harness flags | `%s` |' % (' '.join(extra) if extra else ''),
                     '| environment | %s |' % (', '.join('`%s`' % k for k in env) if env else ''),
                     '| settings | `%s` |' % (os.path.basename(settings_file) if settings_file else ''),
                     '| skills | %s |' % ((', '.join(s[0] for s in own_skills) + (' (plugin)' if plugin_dirs else ' (listed in the prompt)')) if own_skills else 'none'),
                     '| context | %s `%s` |' % (('%d source(s)' % len(sources)) if sources else 'the orientation only', os.path.basename(context_file)),
                     '| context estimate | %s tokens of %s (%s)%s |' % ('{:,}'.format(est_total), '{:,}'.format(limit), limit_from, ('; ' + cache_line) if cache_line else ''),
                     '| output | `%s` |' % os.path.basename(params.get('output_file', '') or ''),
                     '| stats | `%s` |' % os.path.basename(params.get('stats_file', '') or ''), '']
            lines += ['- ' + n for n in notes]
            if handover:
                lines += ['', '> hand-over: ' + handover.strip()]
            with open(record, 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(lines) + '\n')
        self._release_stamp(stamp_lock)     # the stamp is taken by the records now

        # the marker of this run while it lives (<stamp>.running: the conversation, the harness, this host, the pid): a
        # run of the same project on this machine sees it, a run on another machine sees it once the sync carried it.
        # It also names the folders the run may write - the project and the !AI of the artifacts it uses - which a
        # two-way sync leaves out while the run lives (cx host sync); the session's own commands know the marker by
        # CMETA_RUN_AI_MARKER, so a sync the session itself runs carries its own folders
        running = (CONV.write_running(log_dir, stamp, conv['id'], harness, project=project_path,
                                      areas=[project_path] + [g['ai'] for g in guarded])
                   if (conv is not None and record) else '')
        if running:
            env[RUNNING_MARKER_ENV] = running

        # which cMeta artifact and conversation this run is: a gateway of one's own that asks for it (its run_header)
        # is sent it with every request of the harness, so that its lines name the session they belong to (the user,
        # 2026-11-19: "record which working cMeta artifact the run-ai ran from in stats of gateway")
        # ... and what the run was started with (2026-11-22: "add such cmeta flags and versions to our logs"): the
        # lifetime of its prompt cache, its mode, the versions of cMeta and of this repository, the size of the context
        # it is handed - in the order a gateway that keeps only the first pairs should keep them
        versions = self._versions()
        env[RUN_REF_ENV] = run_reference(cref or project_path, conv['id'] if conv else '', stamp, [
            ('cache_minutes', cache_minutes or ''), ('mode', 'interactive' if interactive else 'prompt'),
            ('cmeta', versions['cmeta']), ('aops', versions['aops']), ('context', est_total),
            ('harness', harness), ('model', model_name), ('effort', effort_name), ('write', write_mode),
            ('resumed', 'yes' if native_sid else ('handover' if handover else 'no')), ('uses', len(sources)),
            ('host', CONV.host_name()),
            # 2026-11-23: the screen and the auto-compact window asked for, then the harness's own settings that
            # decide what a session costs (the block run_settings of its task)
            ('screen', ('main' if screen_on else 'harness') if interactive else ''), ('autocompact', compact_value)] +
            harness_settings(self._harness_block(task_ref, RUN_SETTINGS_KEY)))
        env.update(screen_env)

        # 5. run the harness's task inside the project folder (the engine's "path" control: cd there, back afterwards)
        before = CONV.capture_before(harness, project_path)

        # the memory and skills of the used artifacts as they are now: compared again when the harness is back
        snaps = {g['ai']: PEND.snapshot(g['ai']) for g in guarded} if guard_mode != 'off' else {}
        saved = {k: os.environ.get(k) for k in env}
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)             # taken out for this run (--main_screen=no in a terminal that asks)
            else:
                os.environ[k] = v
        # t0, a time of day, finds the native session and bounds the guard; the run's duration is on the
        # monotonic clock, which nobody sets while it runs
        t0 = time.time()
        started = time.monotonic()
        try:
            rr = self.cm.access(dict(params, category=TASK_CATEGORY, command='run', arg1=task_ref, ctx=ctx,
                                     path=project_path, unparsed=extra, con=con, verbose=verbose))
        finally:
            CONV.remove_running(running)
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        seconds = time.monotonic() - started

        # 6. close the conversation: the native session (discovered now for the harnesses that name it only afterwards)
        #    and the transcript, re-exported from the harnesses' own stores
        after_notes = []
        transcript = ''
        if rr.get('long_prompt_file') and os.path.isfile(rr['long_prompt_file']):
            after_notes.append('the prompt was too long for a command line argument: written to %s, %s was asked to read it first' % (
                os.path.basename(rr['long_prompt_file']), hk))
        if conv is not None and run_entry is not None:
            sid = native_sid or new_sid
            if not sid:
                sid = CONV.discover_session(harness, project_path, t0, rr, before)
                if sid:
                    run_entry['session'] = sid
                    s = conv['sessions'].get(hk) or {}
                    s['id'] = sid
                    conv['sessions'][hk] = s
                    after_notes.append('%s session %s (from its store)' % (hk, sid))
                else:
                    # no session was created (the harness failed to start, or it keeps none): drop the empty placeholder
                    s = conv['sessions'].get(hk) or {}
                    if not s.get('id') and not s.get('previous'):
                        conv['sessions'].pop(hk, None)
                    after_notes.append('no %s session was found in its store%s; the next run with %s hands the transcript over instead' % (
                        hk, (' (the harness exited with code %s)' % rr.get('returncode')) if rr.get('returncode') else '', hk))
            elif new_sid and rr.get('return', 1) > 0:
                # a failed run under a session id run-ai had chosen: did the harness get as far as a conversation? Not
                # when it is not signed in, its account is refused or a flag is wrong - and a session file alone does
                # not say so (Gemini CLI writes one before it checks the account): a session without a single turn
                # is not kept, so that the conversation shows no empty segment for it
                try:
                    started = bool(CONV.session_exists(harness, new_sid, project_path) and CONV.export_session(harness, new_sid, project_path))
                except Exception:
                    started = True      # unreadable: leave things as they are
                if not started:
                    s = conv['sessions'].get(hk) or {}
                    if s.get('id') == new_sid:
                        previous = s.get('previous') or []
                        if previous:
                            # back to the session this one was to replace (the next run finds it gone and starts another)
                            last = previous.pop()
                            last = last if isinstance(last, dict) else {'id': last}
                            for key in ('id', 'started', 'runs', 'exported'):
                                if key in last:
                                    s[key] = last[key]
                            if not previous:
                                s.pop('previous', None)
                        else:
                            conv['sessions'].pop(hk, None)
                    run_entry['session'] = ''
                    after_notes.append('%s did not get as far as a session: the next run with %s starts one and is handed the transcript' % (hk, hk))
            if hk == 'openclaw' and interactive and new_sid and run_entry.get('session') == new_sid:
                # OpenClaw's terminal UI files a new session under an id of its own (the key it was given names
                # run-ai's): that id is the one a later headless turn must name, or the turn would start a file of its own
                real = CONV.openclaw_session_id(new_sid)
                if real and real != new_sid:
                    s = conv['sessions'].get(hk) or {}
                    if s.get('id') == new_sid:
                        s['id'] = real
                    run_entry['session'] = real
                    after_notes.append('openclaw session %s (the id its terminal UI chose)' % real)
            # a copy of the native session's files in !AI/sessions: the conversation goes on natively on any machine
            # the project is synced to (restore_session before the next resume there)
            current = run_entry.get('session') or (conv['sessions'].get(hk) or {}).get('id')
            if current and hk == 'codex' and interactive and not codex_dir:
                # the session is in no store run-ai reads: Codex's background server filed it in the folder it was
                # started with (a project's !AI/codex of an earlier run). The rollout is in CODEX_HOME all the same, so
                # nothing is lost and the next run resumes it; the server is the user's to stop
                try:
                    if CONV.codex_misplaced(current):
                        after_notes.append('codex: this session is not listed in Codex\'s own store - its background server keeps its state in '
                                           'another folder (it was started by a run that kept Codex\'s state in a project, the default until '
                                           '2026-11-17). Nothing is lost (the session\'s file is in CODEX_HOME and in %s/%s). With no Codex '
                                           'session open, stop that server once: codex app-server daemon stop' % (AI_DIR, CONV.SESSIONS_DIR))
                except Exception:
                    pass
            if current and hk in CONV.NATIVE_COPIED:
                try:
                    CONV.stash_session(ai_root, harness, current, project_path)
                except Exception as e:
                    after_notes.append('%s: the session was not copied into %s/%s (%s)' % (hk, AI_DIR, CONV.SESSIONS_DIR, e))
                # what the session says it ran with (the harness's own choice when no model was given): the project's
                # run_ai_config.last_seen, where the next run shows it - a cMeta artifact only, as run_ai_config
                if cref and not scratch and not no_log:
                    try:
                        seen_note = self._record_last_seen(project_path, harness, CONV.seen_in_session(harness, current, project_path))
                        if seen_note:
                            after_notes.append(seen_note)
                    except Exception as e:
                        after_notes.append('%s.last_seen not recorded (%s)' % (RUN_AI_CONFIG_KEY, e))
            run_entry['finished'] = CONV.now_iso()
            run_entry['seconds'] = round(seconds, 1)
            run_entry['return'] = rr.get('return', 1)
            tokens = rr.get('tokens') or {}
            if tokens:
                run_entry['tokens'] = {k: tokens[k] for k in ('sent', 'output', 'total', 'cost_usd') if k in tokens}
            CONV.save_conversation(conv)
            try:
                transcript, t_notes = CONV.write_transcript(conv, log_dir)
                after_notes += t_notes

                # what the transcript exported ("exported" per session) tells the next run whether there is a
                # conversation to hand over - also after an interactive run, which leaves no output file
                CONV.save_conversation(conv)
            except Exception as e:
                after_notes.append('the transcript could not be written: %s' % e)
            # this machine's commands after a run (config task-run-ai, after_run), when it has any
            if not scratch and not no_log:
                try:
                    after_notes += self._after_run(project_path, cref, conv['id'], hk, run_entry.get('session') or current or '',
                                                   sources, log_dir)
                except Exception as e:
                    after_notes.append('after_run: %s' % e)

        # 6b. the used artifacts are read-only for a run: about what changed in their memory and skills without the
        #     user's word the user is asked; not kept - or with nobody to ask - it becomes a proposal and is put back
        #     (or is only reported), for every harness alike. A run with --write=all has that word beforehand: its
        #     changes are kept and recorded, and the versions before the run saved ("keep")
        guard_notes, guard_records = [], []
        if snaps:
            def ask_user(source, ch):
                print('')
                print('%sRUN-AI: %d file(s) in the memory or skills of %s changed during this run - not through %s:' % (
                    space, len(ch), source['label'], pending_root))
                for rel, what, sha in ch[:20]:
                    print('%s          %-8s %s' % (space, what, rel))
                try:
                    return input('%s        Keep %s? [y/N]  (N: put back as before the run, and kept as a proposal for '
                                 '"cxt run-ai --apply_pending") ' % (space, 'it' if len(ch) == 1 else 'them')).strip().lower() in ('y', 'yes')
                except (Exception, KeyboardInterrupt):
                    return False        # no answer: put back, and kept as a proposal

            # somebody to ask: an interactive terminal, and neither -q nor --yes
            ask = ask_user if (guard_mode == 'ask' and con and not yes and not ctx['control'].get('quiet', False)
                               and bool(getattr(sys.stdin, 'isatty', lambda: False)())) else None
            try:
                guard_notes, guard_records = PEND.guard(guarded, snaps, t0, time.time(), guard_mode, pending_root, stamp,
                                                        ask, cref or project_path,
                                                        keep_root=os.path.join(log_dir, '%s.before' % stamp) if not no_log else '')
            except Exception as e:
                guard_notes = ['context guard: the used artifacts could not be compared with their state before the run: %s' % e]
        staged_now = PEND.count(pending_root, guarded) if guarded else 0
        if staged_now:
            guard_notes.append('%d change(s) for used artifacts are staged in %s: "cxt run-ai --pending" lists them, '
                               '"cxt run-ai --apply_pending" applies them on your word' % (staged_now, pending_root))
        if record:
            memories = sorted(os.path.basename(x) for x in _glob(mem_dir, '*.md'))
            with open(record, 'a', encoding='utf-8', newline='\n') as f:
                f.write('\n| finished | %s |\n| duration | %.0f s |\n| return | %s%s |\n' % (
                    datetime.datetime.now().isoformat(timespec='seconds'), seconds, rr.get('return', '?'),
                    (' - ' + str(rr.get('error', ''))) if rr.get('return', 0) > 0 else ''))
                if conv is not None:
                    f.write('| conversation files | `%s`, `%s` |\n' % (os.path.basename(conv['_path']), os.path.basename(transcript) if transcript else '-'))
                    if run_entry and run_entry.get('session'):
                        f.write('| session after the run | %s `%s` |\n' % (hk, run_entry['session']))
                f.write('| memory files after the run | %d%s |\n' % (len(memories), (': ' + ', '.join(memories[:20])) if memories else ''))
                for n in after_notes + guard_notes:
                    f.write('- %s\n' % n.strip())
        if con:
            print('')
            print('%sRUN-AI: done in %.0f s - records in %s' % (space, seconds, ai_root))
            if conv is not None:
                print('%s        conversation %s: %s' % (space, conv['id'], CONV.describe(conv)))
                if transcript:
                    print('%s        transcript:   %s' % (space, transcript))
                for n in after_notes:
                    print('%s        %s' % (space, n))
                print('%s        "cxt run-ai" continues it (any harness, any model); "cxt run-ai --new" starts another' % space)
            for n in guard_notes:
                print('%s        %s' % (space, n))
            if scratch:
                print('cMeta info: scratch workspace: %s' % project_path)
                print('cMeta info: to continue, enter that directory and run cxt run-ai')

        CONV.set_codex_sqlite_home('')
        for fp in temp_files:
            try:
                os.remove(fp)
            except OSError:
                pass
        out = {'return': rr.get('return', 1), 'harness': harness, 'task': task_ref, 'model': model_name, 'effort': effort_name, 'gateway': gateway_name,
               'project': project_path, 'cref': cref, 'ai_root': ai_root, 'record': record, 'seconds': round(seconds, 1),
               'conversation': conv['id'] if conv else '', 'session': (run_entry or {}).get('session', ''), 'transcript': transcript,
               'codex_state': codex_dir or ('home' if hk == 'codex' else ''),
               'write': write_mode, 'write_from': write_from,
               'context_guard': guard_mode, 'context_changes': guard_records, 'pending': staged_now,
               'prompt_cache_minutes': cache_minutes, 'prompt_cache_from': cache_from,
               'autocompact': compact_value, 'main_screen': screen_on}
        if scratch:
            out['log_project'] = project_path
        if record_prompt and not no_log and isinstance(rr.get('prompt'), str):
            # Some adapters keep a long interactive prompt already. Headless consumers can explicitly retain the
            # submitted text too, beside the run record, without returning a growing prompt in every access result.
            prompt_path = os.path.join(log_dir, '%s.%s.prompt.md' % (stamp, harness))
            with open(prompt_path, 'w', encoding='utf-8') as stream:
                stream.write(rr['prompt'])
            out['prompt_file'] = prompt_path
        if rr.get('return', 0) > 0:
            out['error'] = rr.get('error', 'the harness task failed')
        for k in ('output_file', 'stats_file', 'stats', 'returncode', 'tokens'):
            if k in rr:
                out[k] = rr[k]
        return out
