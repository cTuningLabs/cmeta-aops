# mcp - cMeta for AI harnesses and programs

One set of **actions** over the artifacts of a cMeta home, behind three doors: MCP over stdio, MCP over HTTP, and
plain calls. **Read-only.** A prototype (started 2026-11-18; in this repository since 2026-12-10).

An artifact of this category describes **a server**: `mcp::cmeta` is this cMeta itself. A site where cMeta runs for
many people answers MCP at its own `/mcp` address ("For a host" below); a harness is given that address
(`cx mcp connect <address>/mcp`).

## The actions

| action | what it answers |
|---|---|
| `whoami` | who is calling, their clearance, every repository they read with its sensitivity label |
| `repositories`, `categories` | what is here: repositories and kinds of artifacts, with counts |
| `search`, `artifacts` | artifacts by words, tags, categories, repositories, dates, file names and texts; a row each, paged |
| `get` | one artifact: meta, description, tags, connections both ways |
| `files`, `file` | the files of an artifact; one file, or a slice of it |
| `graph` | what connects to what, around an artifact or among the results of a query |
| `records` | the dated records of an artifact (`ck/<day>/<name>`), newest first; `read` returns their content |

They read through the engine's browse category, so they follow the same rules as the pages. Answers are small on
purpose; a list says when there is more and how to ask for it; a failure carries a stable `code` and a `hint`
that says what to do next. The table of tools is in `api/v1.py` (`TOOLS`): nothing else can be called.

## Inside an AI tool: connect

```
cx mcp connect                     mcp::cmeta in every harness found on this machine
cx mcp connect --dry_run           what would be done; nothing is changed
cx mcp connect --repos=a,b         a session then reads only these repositories
cx mcp connect --ceiling=public    ... or only up to this label
cx mcp connect --harness=claude    one harness only
cx mcp status                      what each harness really holds, compared with cMeta's own record
cx mcp disconnect
cx mcp list                        the servers described here
```

`connect` registers the server in each harness by the harness's own way, proves it by starting it the way the
strictest harness does (a few basic variables, a neutral folder) and writes a small skill beside it. It installs
nothing: a harness that is not found is said and passed over. What it prints first is **what a session will read**:
what is read goes to the session's AI provider.

| Harness | How it is registered | Where its skill goes |
|---|---|---|
| Claude Code | `claude mcp add-json -s user`, `claude mcp remove` | `<settings>/skills/cmeta/SKILL.md` |
| Codex | `codex mcp add`, `codex mcp get --json`, `codex mcp remove` | `<settings>/skills/cmeta/SKILL.md` |
| OpenCode | the entry `mcp.<name>` of its settings file, set in place (its comments stay) | `<settings>/skills/cmeta/SKILL.md` |
| OpenClaw | `openclaw mcp add`, `openclaw mcp show --json`, `openclaw mcp unset` | no place described yet |

The ways are declared per harness in `_desc.yaml` (`harnesses`), the newest first, each with the versions it was
really done with; a harness that changes gets a way added, the older ones stay. What was registered is kept as the
artifact `mcp::registered` of the machine's own `local` repository; `status` asks each harness and does not trust
that record alone.

The registered command stands on its own - the full path of this cMeta's Python and of its home:

```
<python> -m cmeta --home=<home> mcp serve cmeta [--repos=a,b] [--ceiling=<label>]
```

**In a session nobody can be asked in** (Claude Code with `-p`), a server's tools run only when they are allowed by
name: `--allowedTools mcp__cmeta`. In an open session the person is asked once.

## A described server: mcp::cmeta

```yaml
title: cMeta on this machine
kind: child                 # started by the harness: no port, nothing listens
server_name: cmeta          # the name the harnesses know it by
guide: guide.md             # the text a harness is given about this server
tools: [whoami, repositories, categories, search, artifacts, get, files, file, graph, records]
ceiling: general            # the highest label a plain session reads
repos: []                   # only these repositories; empty: every one the ceiling leaves
read_only: true
skill: skill                # written into each harness's skills by connect
```

The code keeps the functions; an artifact can only choose among them. Another audience is another artifact (a
smaller set of tools, another guide), not a change of code. `cx mcp serve` without a name stays as it was: every
tool, no ceiling, as a shell.

A repository without a label is public on a machine that sets no default, so a ceiling does not keep a session away
from it: name the repositories (`repos:` or `--repos=`) to keep a session to them.

## From a shell

```
cx mcp tools                       the actions, with their arguments
cx mcp tools --schemas             the same as MCP tool definitions (JSON)
cx mcp call search --query="sla model" --cats=<category> --limit=5
cx mcp call get --cref="category::mcp"
cx mcp call whoami --ceiling=general
```

On a command line the argument `q` is typed `--query=` and `category` is typed `--cats=`: `--q` and `--category` are
cMeta's own words there. From code and over MCP the names are `q` and `category`.

Play the harness by hand (cmd.exe):

```
echo {"jsonrpc":"2.0","id":1,"method":"tools/list"} | cx mcp serve cmeta
```

## What a harness starts: stdio

The harness starts the registered command as its own child program, writes one JSON-RPC message per line to the
child's standard input and reads the answers, one per line, from its standard output. Nothing listens: there is no
host and no port, and the program ends when the harness closes its input. One loop answers one message at a time.
The standard output carries protocol messages only; everything else this process or its children print goes to the
standard error.

Both protocol eras are answered, also in one process: the revision 2026-07-28 (no handshake; every request says its
version in `_meta`; `server/discover`) and the earlier ones (`initialize` first).

In the revision 2026-07-28 the two answers a tool may keep, `server/discover` and `tools/list`, say for how long
and for whom: `ttlMs` (five minutes) and `cacheScope` (`private`: the tools depend on who asks). The schema of that
revision requires both, and a tool that checks the answers against it refuses an answer without them ("Couldn't
reload tools from the server"). The answers of the earlier revisions are as they were. To check every answer against
the official schema: take `schema/2026-07-28/schema.json` of the specification and a JSON Schema validator (the
tests here check the required fields only, with the standard library).

## For a host: MCP over HTTP

A site answers its `/mcp` address by handing each POST to the command `message`:

```python
r = cm.access({'category': 'mcp', 'command': 'message', 'message': body_text, 'headers': dict(request.headers),
               'scope': scope_of_the_caller, 'ceiling': 'confidential',
               'caller': {'who': name, 'door': 'mcp', 'write': False,
                          'server': {'name': 'my-site', 'title': 'My site'},    # the name it answers under
                          'instructions': guide_text, 'tools': ['search', 'get']},       # fewer tools, never more
               'con': False})
# send r['response'] with the HTTP status r['status']; None with 202 is a notification that needs no body
# r['said'] is for the host's log: {method, tool, version, outcome} - never an argument or an answer
```

The host finds out who is calling and passes their **scope** - the engine's scope of a call: `clearance`,
`allow_repos`, `hide_repos`, `write_repos`, `default_sensitivity`. The scope travels as data and is pushed around the
action. **The ceiling of a door** is the highest label that door serves, whoever asks: the lower of the two
clearances holds, and a named grant does not reach over it. The rules of the HTTP binding are applied here: the
mirrored headers must say what the body says, an unknown method is 404, an unsupported version 400.

## What is guarded

- Only the tools of the table can be called; a caller that may not write is not offered a write action.
- A file path that climbs out of an artifact, or is absolute, is refused.
- The registry record of a repository (its folder is the whole repository) is never served under a scope.
- A scope that this engine cannot hold (cMeta before 0.44) is refused, never ignored.
- A repository named for a session that is no repository here is refused: nothing is guessed.

## Not there yet

Write actions, tools declared by other categories, a log of the calls of a child, descriptions of other people's
servers (`kind: remote` is read, none is shipped), a plugin per harness, `/mcp` on the engine's cserver, and the
check of Linux and macOS for the harness ways (done on Windows so far).

## Tests

```
python -B -m pytest tests -q -p no:cacheprovider --basetemp=<a folder outside the repositories>
```

`tests/test_mcp.py` (25): the actions from a shell and from code, the scope and the ceiling of a caller, a real
stdio session in both eras, the rules of a message over HTTP. `tests/test_mcp_servers.py` (28): a described server
started by name, what a door may change, a session kept to named repositories, the pointer from a name in the wrong
category, a settings file with comments changed in place. They read the home they run in and write nothing.
