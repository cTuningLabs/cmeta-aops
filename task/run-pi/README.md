# run-pi: Pi as a cMeta task and a harness of run-ai

[Pi](https://pi.dev) ([source](https://github.com/earendil-works/pi), MIT) is a minimal terminal coding agent: four
tools by default (read, bash, edit, write), any provider, sessions as files, skills, `AGENTS.md` / `CLAUDE.md` as
context files. This task runs it the way the sister tasks run their harnesses (`run-claude`, `run-codex`,
`run-opencode`, `run-gemini`, `run-hermes`, `run-vibe`), with the same flags, on Linux, macOS and Windows.

```
cx tool setup pi                                   # found, else installed into the cache with cMeta's Node.js
cx tool run pi -- --version

cx task run run-pi "one prompt"                    # headless: the prompt on stdin, the answer printed and recorded
cx task run run-pi --prompt_file=p.md --stats      # the tokens, the cost and the session at the end
cx task run run-pi                                 # an interactive session
cx task run run-pi "..." -gw=llama-cpp-local       # through a cMeta AI gateway
cx task run run-pi "..." -- --model anthropic/claude-sonnet-5-5 --thinking high

cxt run-ai --harness=pi "one prompt"               # with the project's memory, skills, context and conversations
cxt run-ai --harness=pi --login                    # sign in: Pi starts, type /login, then quit
cxt run-ai --harness=pi -gw=<alias> --list_models  # the models of a gateway
```

## What Pi needs

Each need is a dependency of the tool (`tool/pi/_desc.yaml`, `api_v1.py`), set up with it:

| System | Needs | How |
|---|---|---|
| every system | Node.js, the version the package asks for (`engines.node` of its `package.json`: 22.19 or newer for Pi 1.x) | cMeta's `node-js` tool: the one found, else its default when the one found is older |
| Windows | Git for Windows: Pi runs its bash tool and its `!` commands through Git Bash (`%ProgramFiles%\Git\bin\bash.exe`, else a `bash.exe` on the `PATH`) | cMeta's `git` tool; the launcher puts the `bin` folder of that Git first on Pi's `PATH`, so a Git outside `%ProgramFiles%` is found and the WSL launcher is not |
| Windows | PowerShell, for Pi's optional `powershell` tool | part of Windows |
| Linux, macOS | bash | part of the system |

Nothing goes into the system: the npm package is installed into the tool's cache entry (`npm install --prefix
content --ignore-scripts`), with a launcher beside it. A `pi` the user installed (`npm install -g`, Pi's own
installer) is found first, as any tool is; for such a `pi` on Windows this task puts Git Bash on its `PATH` itself.

## The model's shell on Windows

On native Windows pi gives the model a `bash` tool that runs through Git Bash - its own default, and the one that is
the same on Linux and macOS. It also has an optional `powershell` tool (`pwsh.exe` when there is one, else Windows
PowerShell). Which of them the model gets is a setting of this task:

| `windows_shell` | The model gets | pi is started with |
|---|---|---|
| `bash` (the default) | Git Bash | nothing added |
| `powershell` | PowerShell instead of bash | `--tools -bash,+powershell` |
| `both` | PowerShell beside bash - it picks | `--tools +powershell` |

```
cx task run run-pi "..." --windows_shell=both                  :: one run
cxt run-ai --harness=pi -- --tools +powershell                 :: one run of run-ai: pi's own words after "--"
cx config set task-run-pi --meta.windows_shell=both            :: this machine; the pages /configs and /settings show the key
cx config set task-run-pi --meta.windows_shell=bash            :: back to the default
```

- Nothing is added on Linux and macOS (pi has the tool only as a native Windows process), nor to a run that names
  its tools itself after `--` (`--tools`, `--no-tools`, `--no-builtin-tools`) or is read-only (`run-ai --write=none`
  gives `--tools read,grep,find,ls`): such a run keeps its own.
- Whether this pi has the tool is read from its own `--help` (asked only when PowerShell is wanted). A pi without it,
  or without the `+name` form of `--tools`, is an error - never a silent bash.
- pi's `!` and `!!` commands use bash in every case, so Git for Windows stays a dependency.
- Which PowerShell: pi takes `pwsh.exe` (PowerShell 7) when it is on the `PATH`, else Windows PowerShell 5.1. PowerShell 7
  is cMeta's tool `powershell`: `cx tool install powershell` (winget, for this user), `cx tool upgrade powershell`.

## Login or a gateway

- **Login** (`-ln`, or no gateway configured): Pi's own logins and stored keys - `/login` inside Pi (a subscription
  in the browser, or an API key). The provider variables of the terminal (`ANTHROPIC_*`, `OPENAI_*`, ...) are left
  out of a login run, as for OpenCode: in cMeta a key is a gateway.
- **A gateway** (`-gw`, `--gateway=<alias>`, the project's or this machine's default: the rules of `set-ai-gateway`):
  the gateway's providers are registered for this run alone by the extension `files/cmeta-gateway.ts` (`pi -e`).
  Nothing is written into Pi's own folder. A provider per wire the gateway offers: `<alias>` for the Anthropic
  Messages wire, `<alias>-openai` for the OpenAI chat-completions wire beside it (`<alias>` when it is the only
  one); their models are the gateway's catalog. What the gateway asks with each request (its key, a client key, the
  run's reference) travels as headers whose values Pi reads from variables of the run's environment - never on a
  command line, in a file or in what is printed.

A model is named as the gateway names it (`--model=<id>`, or `<provider>/<id>`). A bare id goes to the wire whose
catalog lists it; listed by both or by none, to the anthropic wire when it starts with `claude`, else to the openai
wire. Without a model: the gateway's declared default (`models: pi: default:` in its `_desc.yaml`, else its default
for every harness), else the first id of its catalog.

What a gateway's catalog does not say about a model is taken as: text input, a context window of 128000 tokens
(`--context_window`), answers of at most 16384 tokens (`--max_tokens`), reasoning only when the run names a thinking
level. A gateway that passes a harness's own login on (`auth.header: login`) has no recipe for Pi. Needs Pi 0.50.0
or newer; how a value names its variable follows the version (`$NAME` since 0.77.0, the bare name before).

## With run-ai

`cxt run-ai --harness=pi` finds this task and the tool by their names (`run-pi`, `pi`). The memory index, the
skills and the context are prepended to the prompt; Pi reads `AGENTS.md` / `CLAUDE.md` of the project by itself. A
conversation's session gets the id run-ai chooses (`--session-id`, Pi 0.76.0 and newer) and is resumed by it
(`--session`); the transcript is read from Pi's own session file (`~/.pi/agent/sessions/`; `PI_CODING_AGENT_DIR`
moves Pi's folder). `--write=none` gives Pi the tools that only read (`--tools read,grep,find,ls`). `--yes` adds
nothing: Pi asks nothing before a tool call.

## Limits

- A headless Pi ignores a project's own `.pi` settings and `.agents/skills` unless they are trusted: `-- --approve`.
- A session store moved by the setting `sessionDir` of Pi's `settings.json` is not found by run-ai (the variables
  are): the conversation then continues in a new session with the transcript handed over.
- Through a gateway every model is registered as text-only: pictures are not sent.
- The catalog of a gateway that asks its clients for a key of their own is not read (the gateway category asks it
  without that key): only the model of the run is registered.

## Tests

```
python -m pytest task/run-pi/tests -q -p no:cacheprovider --basetemp=<a scratch folder>
```

Offline: the rules of the task with a stand-in for the program; they need `cx` and a plugged `cmeta-aops` (the task
category's helpers are the real ones).
