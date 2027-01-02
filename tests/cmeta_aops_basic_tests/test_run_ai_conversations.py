"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The run-ai task, conversations.py: the conversation files of a project, the adapters of the harnesses (how a session
is started, resumed, found and exported) and the transcript. Offline: the session stores are small files written
here in the layout each harness uses - no harness runs.
"""

import importlib.util
import json
import os
import pathlib

import pytest

# the module is plain Python (standard library only), loaded by its path and not registered in sys.modules
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("run_ai_conversations_under_test", str(REPO_ROOT / "task" / "run-ai" / "conversations.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

SID = "5ab0c0de-1234-4abc-8def-0123456789ab"


def put(path, lines):
    path = pathlib.Path(path)
    path.parent.mkdir(parents = True, exist_ok = True)
    path.write_text("".join(json.dumps(x) + "\n" if not isinstance(x, str) else x for x in lines), encoding = "utf-8")
    return path


# ---------------------------------------------------------------------------------------------- the conversation files
def conversation(log_dir, cid, title = "a title", updated = None):
    conv = C.new_conversation(str(log_dir), cid, str(log_dir.parent), "project::p", title)
    C.save_conversation(conv)
    if updated:      # save_conversation stamps "now": write the wanted time straight into the file
        data = json.loads(pathlib.Path(conv["_path"]).read_text(encoding = "utf-8"))
        data["updated"] = updated
        pathlib.Path(conv["_path"]).write_text(json.dumps(data), encoding = "utf-8")
    return conv


def test_conversations_are_listed_newest_activity_first_and_found_by_prefix(tmp_path):
    log = tmp_path / "!AI" / "log"
    conversation(log, "20261004-181659", updated = "2026-10-06T08:00:00")      # the oldest one, continued last
    conversation(log, "20261005-090000", updated = "2026-10-05T09:10:00")
    conversation(log, "20261005-120000", updated = "2026-10-05T12:30:00")
    assert [c["id"] for c in C.list_conversations(str(log))] == ["20261004-181659", "20261005-120000", "20261005-090000"]

    assert C.find_conversation(str(log), "20261004-181659")[0]["id"] == "20261004-181659"
    assert C.find_conversation(str(log), "20261004")[0]["id"] == "20261004-181659"         # a prefix that matches one
    conv, error = C.find_conversation(str(log), "20261005")                                 # ... and one that matches two
    assert conv is None and "matches 2 conversations" in error
    conv, error = C.find_conversation(str(log), "2027")
    assert conv is None and "no conversation" in error and str(log) in error
    assert C.list_conversations(str(tmp_path / "nothing-here")) == []


def test_the_file_keeps_no_private_keys_and_the_title_comes_from_the_prompt(tmp_path):
    conv = conversation(tmp_path / "log", "20261005-090000")
    data = json.loads(pathlib.Path(conv["_path"]).read_text(encoding = "utf-8"))
    assert "_path" not in data and data["id"] == "20261005-090000" and data["runs"] == [] and data["sessions"] == {}
    assert C.transcript_path(conv).endswith("20261005-090000.transcript.md")
    assert C.title_from_prompt("  fix   the\ntests ", False, "s") == "fix the tests"
    assert C.title_from_prompt("x" * 200, False, "s") == "x" * 90 + "..."
    assert C.title_from_prompt("", True, "20261005-090000") == "interactive session 20261005-090000"
    assert C.title_from_prompt("", False, "20261005-090000") == "run 20261005-090000"


def test_a_run_is_described_by_its_harness_and_the_model_and_effort_it_was_given():
    run = {"stamp": "20261005-090000", "harness": "codex", "mode": "prompt", "model": "gpt-x", "effort": "high",
           "started": "2026-10-05T09:00:00", "finished": "2026-10-05T09:02:30", "return": 0}
    assert C.describe_run(run) == "20261005-090000  codex  model: gpt-x  effort: high  prompt  2026-10-05T09:00 - 2026-10-05T09:02"

    # none given: the harness chose ("default"); a run that is going on, or one that died, has no end
    run = {"stamp": "20261005-100000", "harness": "claude", "mode": "interactive", "model": "", "effort": "", "started": "2026-10-05T10:00:00"}
    assert C.describe_run(run) == "20261005-100000  claude  model: default  effort: default  interactive  2026-10-05T10:00 - (no end yet)"

    # a model without an effort, and a run that failed
    run = {"stamp": "s", "harness": "gemini", "mode": "prompt", "model": "g-pro", "started": "2026-10-05T11:00:00", "finished": "2026-10-05T11:00:05", "return": 1}
    assert C.describe_run(run) == "s  gemini  model: g-pro  effort: default  prompt  2026-10-05T11:00 - 2026-10-05T11:00  (return 1)"
    assert C.describe_run({}) == "?  ?  model: default  effort: default  ?  ? - (no end yet)"      # a record written by hand


# ---------------------------------------------------------------------------------------------- the adapters
def test_how_each_harness_starts_and_resumes_a_session():
    assert C.harness_key("antigravity") == "agy" and C.harness_key("claude") == "claude"

    # run-ai chooses the session id for these, and learns it after the run for the others
    assert [h for h in ("claude", "codex", "opencode", "openclaw", "antigravity", "agy", "gemini") if C.chooses_id(h)] == ["claude", "openclaw", "gemini"]
    assert C.new_session_flags("claude", "ID", "20261005-090000", "my-app") == ["--session-id", "ID", "--name", "run-ai 20261005-090000 my-app"]
    assert C.new_session_flags("gemini", "ID", "c", "a") == ["--session-id", "ID"]
    assert C.new_session_flags("codex", "ID", "c", "a") == []
    assert C.resume_flags("claude", "ID") == ["--resume", "ID"]
    assert C.resume_flags("antigravity", "ID") == ["--conversation", "ID"]
    assert C.resume_flags("opencode", "ID") == ["--session", "ID"]
    assert C.resume_flags("openclaw", "ID") == ["--session-id", "ID"]
    assert C.resume_flags("gemini", "ID") == ["--resume", "ID"]
    assert C.resume_flags("hermes", "20261007_164201_45c8de") == ["--resume", "20261007_164201_45c8de"]
    assert not C.chooses_id("hermes")                      # hermes names its sessions itself: read back after the run
    assert C.resume_flags("codex", "ID") == []           # a sub-command of codex: run-codex --resume=<id>

    # OpenClaw's terminal UI takes the key of the session, not its id
    assert C.new_session_flags("openclaw", "ID", "c", "a", interactive = True) == ["--session", "agent:main:explicit:ID"]
    assert C.resume_flags("openclaw", "ID", interactive = True) == ["--session", "agent:main:explicit:ID"]
    assert C.resume_flags("claude", "ID", interactive = True) == ["--resume", "ID"]
    for h in ("claude", "codex", "agy", "opencode", "openclaw", "gemini", "hermes"):
        assert C.native_store_hint(h)
    assert C.session_exists("some-new-harness", "ID", ".") is True      # unknown harness: let it try
    assert C.discover_session("some-new-harness", ".", 0, {"stats": {"session_id": "S"}}) == "S"
    assert len(C.new_id()) == 36


def test_a_codex_session_resumes_only_where_its_rollout_is(tmp_path, monkeypatch):
    """A row in a Codex store (state_*.sqlite) is not the session: "codex resume <id>" works where the rollout file is,
    in the CODEX_HOME of that machine, and only there (2026-11-03, the store then travelling in the project's !AI: a
    session of a Linux laptop continued on the laptop ended with "No saved session found with ID ...")."""
    import sqlite3
    home, store = tmp_path / "codex-home", tmp_path / "project" / "!AI" / "codex"
    store.mkdir(parents = True)
    monkeypatch.setenv("CODEX_HOME", str(home))
    con = sqlite3.connect(str(store / "state_5.sqlite"))
    con.execute("create table threads (id text, created_at integer, source text, cwd text)")
    con.execute("insert into threads values (?, 1, 'cli', '/elsewhere')", (SID,))
    con.commit()
    con.close()
    C.set_codex_sqlite_home(str(store))
    try:
        assert C.codex_known(SID) and not C.codex_known("other")
        assert not C.session_exists("codex", SID, "."), "the thread alone: a new session with the transcript handed over"
        put(home / "sessions" / "2026" / "11" / "02" / ("rollout-2026-11-02T17-50-37-%s.jsonl" % SID), [{"type": "session_meta"}])
        assert C.session_exists("codex", SID, "."), "its rollout is here: resumed natively"
    finally:
        C.set_codex_sqlite_home("")


def test_a_claude_session_travels_with_the_project(tmp_path, monkeypatch):
    """A copy of the session file goes into !AI/sessions/claude after a run; on another machine (another config folder,
    another path of the project) it is put back into that machine's Claude Code folder and the session resumes there;
    a copy that went on elsewhere (bigger) replaces the local file, an older one does not (2026-11-03)."""
    ai = tmp_path / "project" / "!AI"
    here, there = tmp_path / "laptop" / "task", tmp_path / "lab-linux" / "task"
    here.mkdir(parents = True)
    there.mkdir(parents = True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-laptop"))
    slug = lambda p: __import__("re").sub(r"[^A-Za-z0-9]", "-", __import__("os").path.normpath(str(p)))
    fp = put(tmp_path / "claude-laptop" / "projects" / slug(here) / (SID + ".jsonl"), [{"type": "user", "cwd": str(here)}])
    put(tmp_path / "claude-laptop" / "projects" / slug(here) / SID / "subagents" / "a.jsonl", [{"x": 1}])
    assert C.stash_session(str(ai), "claude", SID, str(here)) == 2
    assert (ai / "sessions" / "claude" / (SID + ".jsonl")).is_file() and (ai / "sessions" / "claude" / SID / "subagents" / "a.jsonl").is_file()
    assert C.stash_session(str(ai), "claude", SID, str(here)) == 0, "a copy as new as the file is left"

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-lab-linux"))
    assert not C.session_exists("claude", SID, str(there))
    assert C.restore_session(str(ai), "claude", SID, str(there)) == (2, "")
    assert C.session_exists("claude", SID, str(there))
    assert (tmp_path / "claude-lab-linux" / "projects" / slug(there) / SID / "subagents" / "a.jsonl").is_file()

    # it goes on on the Linux laptop: its copy grows, and the laptop takes it back
    local = tmp_path / "claude-lab-linux" / "projects" / slug(there) / (SID + ".jsonl")
    local.write_text(local.read_text(encoding = "utf-8") + json.dumps({"type": "assistant"}) + "\n", encoding = "utf-8")
    assert C.stash_session(str(ai), "claude", SID, str(there)) == 1
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-laptop"))
    assert C.restore_session(str(ai), "claude", SID, str(here)) == (1, "")
    assert fp.read_text(encoding = "utf-8").count("\n") == 2
    assert C.restore_session(str(ai), "claude", SID, str(here)) == (0, ""), "nothing newer: nothing to put back"
    assert C.restore_session(str(ai), "claude", "other", str(here))[1] == "no copy of the session in the project"


def test_a_codex_session_travels_with_the_project(tmp_path, monkeypatch):
    """The rollout file goes into !AI/sessions/codex/<date>/ after a run and comes back under CODEX_HOME/sessions/<date>/
    on another machine, where "codex resume <id>" then finds it (2026-11-03)."""
    ai = tmp_path / "project" / "!AI"
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-lab-linux"))
    name = "rollout-2026-11-02T17-50-37-%s.jsonl" % SID
    put(tmp_path / "codex-lab-linux" / "sessions" / "2026" / "11" / "02" / name, [{"type": "session_meta"}])
    assert C.stash_session(str(ai), "codex", SID, ".") == 1
    assert (ai / "sessions" / "codex" / "2026" / "11" / "02" / name).is_file()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-laptop"))
    assert not C.session_exists("codex", SID, ".")
    assert C.restore_session(str(ai), "codex", SID, ".") == (1, "")
    assert C.session_exists("codex", SID, ".")
    assert C.stash_session(str(ai), "gemini", SID, ".") == 0 and C.restore_session(str(ai), "gemini", SID, ".") == (0, "")


def codex_store(folder, threads = (), items = ()):
    """A Codex store as Codex >= 0.160 writes it: state_5.sqlite (threads: id, created, cwd) and
    thread_history_1.sqlite (items: thread, type, json)."""
    import sqlite3
    folder = pathlib.Path(folder)
    folder.mkdir(parents = True, exist_ok = True)
    con = sqlite3.connect(str(folder / "state_5.sqlite"))
    con.execute("create table threads (id text, created_at integer, source text, cwd text)")
    con.executemany("insert into threads values (?, ?, 'cli', ?)", threads)
    con.commit()
    con.close()
    con = sqlite3.connect(str(folder / "thread_history_1.sqlite"))
    con.execute("create table thread_items (thread_id text, item_type text, item_json text, created_at_ms integer, rollout_ordinal integer)")
    con.executemany("insert into thread_items values (?, ?, ?, 0, ?)",
                    [(t, kind, json.dumps(body), n) for n, (t, kind, body) in enumerate(items)])
    con.commit()
    con.close()
    return folder


def test_codex_keeps_its_store_at_home_and_an_earlier_project_store_is_still_read(tmp_path, monkeypatch):
    """Since 2026-11-17 Codex's SQLite state stays in CODEX_HOME, as every harness's store (until then run-ai put it
    into <project>/!AI/codex, where every project got the list of all the machine's sessions and a sync a fixed-name
    database changed on two machines). The lookups read the store in use, then the folder those runs left: a thread
    only it lists is known, and a thread's history comes from the store that holds the most of it."""
    project = tmp_path / "project"
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.delenv("CODEX_SQLITE_HOME", raising = False)
    said = lambda t, text: (t, "agentMessage", {"text": text})
    asked = lambda t, text: (t, "userMessage", {"content": [{"text": text}]})
    codex_store(home, threads = [("resumed", 30, str(project)), ("elsewhere", 40, str(tmp_path / "other"))],
                items = [asked("resumed", "one"), said("resumed", "alpha"), asked("resumed", "two"), said("resumed", "alpha")])
    earlier = codex_store(project / "!AI" / "codex", threads = [("old", 10, str(project)), ("resumed", 20, str(project))],
                          items = [asked("old", "then"), said("old", "so"), asked("resumed", "one"), said("resumed", "alpha")])
    try:
        C.set_codex_sqlite_home("")                              # the default: Codex's own home
        assert C.codex_sqlite_home() == str(home) and C.codex_stores() == [str(home)]
        assert C.codex_known("resumed") and not C.codex_known("old")
        assert [t[0] for t in C.codex_threads(str(project))] == ["resumed"]

        C.set_codex_sqlite_home("", earlier = str(earlier))      # a project that has a folder of earlier runs
        assert C.codex_stores() == [str(home), str(earlier)]
        assert C.codex_known("old") and C.codex_known("resumed") and not C.codex_known("never")
        assert [text for _, _, ((_, text),) in C.codex_export("old")] == ["then", "so"]
        assert len(C.codex_export("resumed")) == 4, "resumed at home: whole there, half in the earlier store"
        assert [t[0] for t in C.codex_threads(str(project))] == ["resumed"], "the store in use answers first"
        assert [t[0] for t in C.codex_threads(str(project), since = 5)] == ["resumed"]

        C.set_codex_sqlite_home(str(earlier))                    # --codex_state=project: that folder is the store
        assert C.codex_stores() == [str(earlier)]
        assert [t[0] for t in C.codex_threads(str(project))] == ["resumed", "old"]
        C.set_codex_sqlite_home(str(earlier), earlier = str(earlier))
        assert C.codex_stores() == [str(earlier)], "not read twice"
    finally:
        C.set_codex_sqlite_home("")
    assert C.codex_stores() == [str(home)], "a run's end resets both"


def test_a_codex_session_filed_elsewhere_by_its_background_server_is_noticed(tmp_path, monkeypatch):
    """Codex's shared background server keeps the folder it was started with: a session whose rollout is here and that
    no store lists was written into another project's folder (2026-11-17: two days of sessions of every project in
    one project's !AI/codex). A machine whose Codex keeps no state database (the rollouts alone) is not in that case."""
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.delenv("CODEX_SQLITE_HOME", raising = False)
    C.set_codex_sqlite_home("")
    put(home / "sessions" / "2026" / "11" / "17" / ("rollout-2026-11-17T10-21-39-%s.jsonl" % SID), [{"type": "session_meta"}])
    assert not C.codex_misplaced(SID), "no state database at home: nothing to be listed in"
    codex_store(home, threads = [("another", 1, "/x")])
    assert C.codex_misplaced(SID)
    assert not C.codex_misplaced("another"), "no rollout here: it did not run on this machine"
    assert not C.codex_misplaced("")
    import sqlite3
    con = sqlite3.connect(str(home / "state_5.sqlite"))
    con.execute("insert into threads values (?, 2, 'cli', '/x')", (SID,))
    con.commit()
    con.close()
    assert not C.codex_misplaced(SID)


def test_codex_runs_without_its_own_memory_across_sessions():
    """A run's context is what run-ai hands it: Codex's feature "memories" (drawn from every session of the machine)
    is switched off, unless the flags after "--" name it."""
    assert C.codex_without_memories([]) == ["--disable", "memories"]
    assert C.codex_without_memories(None) == ["--disable", "memories"]
    assert C.codex_without_memories(["--json", "-c", 'sandbox_mode="read-only"']) == \
        ["--disable", "memories", "--json", "-c", 'sandbox_mode="read-only"']
    for own in (["--enable", "memories"], ["--disable", "memories"], ["-c", "features.memories=true"],
                ["-c", "features.memories = false"]):
        assert C.codex_without_memories(["--json"] + own) == ["--json"] + own
    assert C.codex_without_memories(["--disable", "other"]) == ["--disable", "memories", "--disable", "other"]


def test_claude_sessions_are_found_and_exported(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    project = tmp_path / "my project, with a comma"
    project.mkdir()
    folder = pathlib.Path(C.claude_project_dirs(str(project))[0])
    assert folder.parent == tmp_path / "claude" / "projects" and "," not in folder.name and " " not in folder.name
    put(folder / "sess-1.jsonl", [
        {"type": "user", "timestamp": "2026-10-05T07:00:00.000Z", "message": {"content": "what is in this folder?"}},
        {"type": "user", "isMeta": True, "message": {"content": "a caveat the user never typed"}},
        {"type": "user", "message": {"content": "<command-name>/model</command-name>"}},
        {"type": "assistant", "timestamp": "2026-10-05T07:00:05.000Z", "message": {"content": [
            {"type": "text", "text": "Let me look."},
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls   -la"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "a.txt"}]}},
        {"type": "assistant", "isSidechain": True, "message": {"content": "a subagent's turn"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "One file: a.txt."}]}},
        "not json at all\n",
    ])
    assert C.session_exists("claude", "sess-1", str(project)) and not C.session_exists("claude", "other", str(project))
    messages = C.export_session("claude", "sess-1", str(project))
    assert [(role, blocks) for role, ts, blocks in messages] == [
        ("user", [("text", "what is in this folder?")]),
        ("assistant", [("text", "Let me look."), ("tool", "Bash ls -la")]),
        ("assistant", [("text", "One file: a.txt.")])]
    assert messages[0][1]            # the UTC stamp, as local time
    assert C.export_session("claude", "other", str(project)) is None


def test_claude_messages_sent_during_a_turn_are_the_persons_and_the_harness_own_turns_are_not(tmp_path, monkeypatch):
    # 2027-01-02: a message typed while a turn runs is an attachment in Claude Code's record (every transcript lacked
    # it); the summary of a compaction and the notice of a background task are user entries the person never typed
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    project = tmp_path / "p"
    project.mkdir()
    folder = pathlib.Path(C.claude_project_dirs(str(project))[0])
    put(folder / "sess-2.jsonl", [
        {"type": "user", "timestamp": "2027-01-02T16:00:00.000Z", "message": {"content": "build the page"}},
        {"type": "assistant", "timestamp": "2027-01-02T16:00:05.000Z", "message": {"content": [{"type": "text", "text": "Building it."}]}},
        {"type": "queue-operation", "operation": "enqueue", "timestamp": "2027-01-02T16:00:09.000Z", "content": "and a dark theme"},
        {"type": "attachment", "timestamp": "2027-01-02T16:00:09.000Z", "attachment": {
            "type": "queued_command", "prompt": "and a dark theme", "commandMode": "prompt", "origin": {"kind": "human"},
            "timestamp": "2027-01-02T16:00:09.000Z"}},
        {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "an older record names no origin"}},
        {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "from a program", "origin": {"kind": "cron"}}},
        {"type": "attachment", "attachment": {"type": "edited_text_file", "filename": "a.txt"}},
        {"type": "user", "timestamp": "2027-01-02T16:10:00.000Z", "origin": {"kind": "task-notification"},
         "message": {"content": "<task-notification>\n<task-id>b1</task-id>\n</task-notification>"}},
        {"type": "user", "message": {"content": "<task-notification>\n<task-id>b2</task-id>\n</task-notification>"}},
        {"type": "user", "timestamp": "2027-01-02T16:20:00.000Z", "isCompactSummary": True, "isVisibleInTranscriptOnly": True,
         "message": {"content": "This session is being continued from a previous conversation ..."}},
        {"type": "assistant", "timestamp": "2027-01-02T16:20:05.000Z", "message": {"content": [{"type": "text", "text": "Done, both."}]}},
    ])
    messages = C.export_session("claude", "sess-2", str(project))
    assert [(role, blocks) for role, ts, blocks in messages] == [
        ("user", [("text", "build the page")]),
        ("assistant", [("text", "Building it.")]),
        ("user", [("text", "and a dark theme")]),
        ("user", [("text", "an older record names no origin")]),
        ("assistant", [("text", "Done, both.")])]
    assert messages[2][1] and messages[2][1] >= messages[1][1]      # its time: when it was sent


def test_a_long_project_path_finds_the_folder_claude_code_shortened(tmp_path, monkeypatch):
    # Claude Code cuts a slug longer than 200 characters to 200 and appends "-<hash of the path>"; the hash depends on
    # its runtime, so run-ai takes the folders with the prefix - not one whose sessions ran in another folder
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    deep = tmp_path / ("d" * 120) / ("e" * 90)
    other = tmp_path / ("d" * 120) / ("e" * 90 + "-other")
    projects = tmp_path / "claude" / "projects"
    slug = C.re.sub(r"[^A-Za-z0-9]", "-", os.path.normpath(str(deep)))
    assert len(slug) > C.CLAUDE_SLUG_MAX
    assert C.claude_project_dirs(str(deep)) == []                       # nothing yet: no folder made up
    mine = projects / (slug[:C.CLAUDE_SLUG_MAX] + "-a1b2c3")
    theirs = projects / (slug[:C.CLAUDE_SLUG_MAX] + "-x0abcd")
    try:
        put(mine / "sess-1.jsonl", [{"type": "user", "cwd": str(deep), "message": {"content": "hello from deep"}}])
    except OSError:
        pytest.skip("this file system does not take paths this long (Windows without LongPathsEnabled)")
    put(theirs / "sess-2.jsonl", [{"type": "user", "cwd": str(other), "message": {"content": "hello from other"}}])
    (projects / slug[:C.CLAUDE_SLUG_MAX]).mkdir()                       # the bare prefix is no shortened slug
    found = [pathlib.Path(d) for d in C.claude_project_dirs(str(deep))]
    assert found == [mine]
    assert C.claude_session_file(str(deep), "sess-1") == str(mine / "sess-1.jsonl")
    assert C.claude_session_file(str(deep), "sess-2") == ""
    assert [b for role, ts, b in C.export_session("claude", "sess-1", str(deep))] == [[("text", "hello from deep")]]

    # a folder whose sessions say nothing about their directory (only a memory) is taken
    (mine / "sess-1.jsonl").unlink()
    (mine / "memory").mkdir()
    assert [pathlib.Path(d) for d in C.claude_project_dirs(str(deep))] == [mine]

    # a short path keeps its plain slug
    short = tmp_path / "short"
    assert C.claude_project_dirs(str(short))[0].endswith(C.re.sub(r"[^A-Za-z0-9]", "-", os.path.normpath(str(short))))


def test_openclaw_sessions_are_found_through_its_index_and_exported(tmp_path, monkeypatch):
    # OpenClaw 2026.6: <state>/agents/<agent>/sessions/<file>.jsonl and the index sessions.json (key -> session id);
    # a headless turn names the file after the id run-ai chose, its terminal UI after an id of its own
    monkeypatch.setenv("OPENCLAW_STATE_DIR", str(tmp_path / "oc"))
    sessions = tmp_path / "oc" / "agents" / "main" / "sessions"
    headless, tui_key, tui_real = SID, "11111111-2222-4333-8444-555555555555", "99999999-8888-4777-8666-555555555555"
    put(sessions / (headless + ".jsonl"), [
        {"type": "session", "version": 3, "id": headless, "timestamp": "2026-10-05T21:17:24.445Z", "cwd": "C:\\ws"},
        {"type": "message", "timestamp": "2026-10-05T21:17:24.445Z", "message": {"role": "user", "content": "<!-- the context -->\n" + C.REQUEST_MARK + "\nRead notes.txt"}},
        {"type": "message", "timestamp": "2026-10-05T21:17:30.000Z", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "Let me read it."}, {"type": "toolCall", "name": "read", "arguments": {"path": "D:/p/notes.txt"}}]}},
        {"type": "message", "message": {"role": "toolResult", "content": [{"type": "text", "text": "The mascot is a heron."}]}},
        {"type": "message", "timestamp": "2026-10-05T21:17:35.000Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "Heron."}]}},
        "not json\n"])
    put(sessions / (headless + ".trajectory.jsonl"), [{"traceSchema": "openclaw-trajectory", "type": "model.fallback_step"}])
    put(sessions / (tui_real + ".jsonl"), [{"type": "message", "message": {"role": "user", "content": "hello from the UI"}}])
    (sessions / "sessions.json").write_text(json.dumps({
        "agent:main:explicit:" + headless: {"sessionId": headless, "sessionFile": str(sessions / (headless + ".jsonl"))},
        "agent:main:explicit:" + tui_key: {"sessionId": tui_real}}), encoding = "utf-8")

    assert C.session_exists("openclaw", headless, ".") and not C.session_exists("openclaw", "nope", ".")
    messages = C.export_session("openclaw", headless, ".")
    assert [(role, blocks) for role, ts, blocks in messages] == [
        ("user", [("text", "<!-- the context -->\n" + C.REQUEST_MARK + "\nRead notes.txt")]),
        ("assistant", [("text", "Let me read it."), ("tool", "read D:/p/notes.txt")]),
        ("assistant", [("text", "Heron.")])]
    assert messages[0][1] and not messages[0][1].endswith("Z")         # local time

    # the key run-ai gave the terminal UI leads to the session it filed under its own id
    assert C.openclaw_session_id(tui_key) == tui_real
    assert C.openclaw_session_file(tui_key).endswith(tui_real + ".jsonl")
    assert C.export_session("openclaw", tui_key, ".")[0][2] == [("text", "hello from the UI")]
    assert C.openclaw_session_id("nope") == "" and C.export_session("openclaw", "nope", ".") is None


def test_the_transcript_keeps_the_request_not_what_run_ai_put_before_it():
    lines = C._render_messages([("user", "2026-10-05 23:00:00", [("text", "the hand-over\n# the orientation\n" + C.REQUEST_MARK + "\nwhich word?")]),
                                ("assistant", "", [("text", "Heron. " + C.REQUEST_MARK)])], {"user": "User", "assistant": "OpenClaw"})
    text = "\n".join(lines)
    assert "which word?" in text and "the hand-over" not in text and "# the orientation" not in text
    assert C.PREPENDED_NOTE in text
    assert "Heron. " + C.REQUEST_MARK in text           # an answer is kept as it is


def gemini_session(home, sid = SID, project = "my-app"):
    """A session file as Gemini CLI 0.62 writes it: a header line, the list of messages as a "$set", then single
    messages added to it - a streamed answer written again under its id as it grows."""
    context = {"id": "ctx", "timestamp": "2026-10-05T18:38:50.073Z", "type": "user",
               "content": [{"text": "<session_context>\nThis is the Gemini CLI. ..."}]}
    return put(pathlib.Path(home) / ".gemini" / "tmp" / project / "chats" / ("session-2026-10-05T18-38-%s.jsonl" % sid[:8]), [
        {"sessionId": sid, "projectHash": "e68f", "startTime": "2026-10-05T18:38:50.072Z", "kind": "main"},
        {"$set": {"messages": [context]}},
        {"id": "u1", "timestamp": "2026-10-05T18:38:50.156Z", "type": "user", "content": [{"text": "Which file is the largest?"}]},
        {"$set": {"lastUpdated": "2026-10-05T18:38:50.156Z"}},
        {"id": "g1", "timestamp": "2026-10-05T18:38:52.000Z", "type": "gemini", "content": "Let me",
         "toolCalls": [{"name": "run_shell_command", "args": {"command": "du -a   ."}}]},
        {"id": "g1", "timestamp": "2026-10-05T18:38:53.000Z", "type": "gemini", "content": "Let me check.",
         "toolCalls": [{"name": "run_shell_command", "args": {"command": "du -a   ."}}], "model": "gemini-3.1-pro-preview"},
        {"id": "i1", "type": "info", "content": "an update is available"},
        {"id": "g2", "timestamp": "2026-10-05T18:38:55.000Z", "type": "gemini", "content": "It is data.bin."},
        "a broken line\n",
    ])


def test_gemini_sessions_are_found_by_id_and_exported_once_per_message(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path / "home"))
    path = gemini_session(tmp_path / "home")
    gemini_session(tmp_path / "home", sid = "5ab0c0de-0000-0000-0000-000000000000", project = "another")   # the same first 8 characters
    assert C.gemini_home() == os.path.join(str(tmp_path / "home"), ".gemini")
    assert C.gemini_chat_file(SID) == str(path)
    assert C.session_exists("gemini", SID, ".") and not C.session_exists("gemini", "ffffffff-1234-4abc-8def-0123456789ab", ".")

    assert [m.get("id") for m in C.gemini_messages(str(path))] == ["ctx", "u1", "g1", "i1", "g2"]
    messages = C.export_session("gemini", SID, ".")
    assert [(role, blocks) for role, ts, blocks in messages] == [
        ("user", [("text", "Which file is the largest?")]),
        ("assistant", [("text", "Let me check."), ("tool", "run_shell_command du -a .")]),      # the last version of g1
        ("assistant", [("text", "It is data.bin.")])]
    assert messages[0][1] == C.local_ts("2026-10-05T18:38:50.156Z")        # the UTC stamp, as local time
    assert C.export_session("gemini", "ffffffff-1234-4abc-8def-0123456789ab", ".") is None


def test_gemini_message_list_replaced_by_a_later_set(tmp_path):
    path = put(tmp_path / "session.jsonl", [
        {"sessionId": "x"},
        {"$set": {"messages": [{"id": "a", "type": "user", "content": [{"text": "one"}]}]}},
        {"id": "b", "type": "gemini", "content": "two"},
        {"$set": {"messages": [{"id": "a", "type": "user", "content": [{"text": "one"}]},
                               {"id": "b", "type": "gemini", "content": "two, compressed"}]}},
    ])
    assert [(m["id"], m["content"] if isinstance(m["content"], str) else m["content"][0]["text"]) for m in C.gemini_messages(str(path))] == [
        ("a", "one"), ("b", "two, compressed")]


# ---------------------------------------------------------------------------------------------- the transcript
def test_transcript_has_a_segment_per_session_and_keeps_one_whose_store_is_gone(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path / "home"))
    project = tmp_path / "proj"
    log = project / "!AI" / "log"
    conv = C.new_conversation(str(log), "20261005-090000", str(project), "project,1::proj,2", "Which file is the largest?")
    put(pathlib.Path(C.claude_project_dirs(str(project))[0]) / "sess-1.jsonl", [
        {"type": "user", "message": {"content": "Which file is the largest?"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "data.bin, by far."}]}}])
    gemini_session(tmp_path / "home")
    conv["runs"] = [{"stamp": "20261005-090000", "harness": "claude", "mode": "prompt", "session": "sess-1", "started": "2026-10-05T09:00:00", "finished": "2026-10-05T09:00:09"},
                    {"stamp": "20261005-091500", "harness": "gemini", "mode": "prompt", "session": SID, "started": "2026-10-05T09:15:00", "finished": "2026-10-05T09:15:20"}]
    conv["sessions"] = {"claude": {"id": "sess-1", "started": "2026-10-05T09:00:00", "runs": 1},
                        "gemini": {"id": SID, "started": "2026-10-05T09:15:00", "runs": 1}}
    path, notes = C.write_transcript(conv, str(log))
    text = pathlib.Path(path).read_text(encoding = "utf-8")
    assert notes == [] and path == C.transcript_path(conv)
    assert text.index("## claude - session `sess-1`") < text.index("## gemini - session `%s`" % SID)     # in the order they started
    assert "### User" in text and "### Claude" in text and "data.bin, by far." in text
    assert "### Gemini" in text and "`-> run_shell_command du -a .`" in text and "It is data.bin." in text
    assert "<session_context>" not in text
    assert conv["sessions"]["claude"]["exported"] == 2 and conv["sessions"]["gemini"]["exported"] == 3

    # the claude store goes away (another machine, a cleaned home): its segment stays as it was written
    for f in pathlib.Path(C.claude_project_dirs(str(project))[0]).glob("*.jsonl"):
        f.unlink()
    path, notes = C.write_transcript(conv, str(log))
    text = pathlib.Path(path).read_text(encoding = "utf-8")
    assert "data.bin, by far." in text and "It is data.bin." in text
    assert len(notes) == 1 and "claude" in notes[0] and "kept" in notes[0]


def test_a_replaced_session_keeps_its_segment_and_headings_in_answers_do_not_cut_it(tmp_path, monkeypatch):
    """When a harness's session is gone from its store, run-ai starts another and keeps the old one under "previous":
    the transcript still shows both, the old one from the previous export, whole - also when an answer has headings."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    project = tmp_path / "proj"
    log = project / "!AI" / "log"
    folder = pathlib.Path(C.claude_project_dirs(str(project))[0])
    answer = "Plan:\n\n## Step 1\n\nRead the notes.\n\n## Step 2\n\nAnswer."
    put(folder / "sess-a.jsonl", [{"type": "user", "message": {"content": "make a plan"}},
                                  {"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}}])
    conv = C.new_conversation(str(log), "20260101-090000", str(project), "", "make a plan")
    conv["runs"] = [{"harness": "claude", "session": "sess-a"}]
    conv["sessions"] = {"claude": {"id": "sess-a", "started": "2026-01-01T09:00:00", "runs": 1}}
    path, notes = C.write_transcript(conv, str(log))
    assert "## Step 2" in read(path) and notes == []

    # the store forgets sess-a; a new claude session sess-b replaces it
    (folder / "sess-a.jsonl").unlink()
    put(folder / "sess-b.jsonl", [{"type": "user", "message": {"content": "go on"}},
                                  {"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}}])
    conv["sessions"]["claude"] = {"id": "sess-b", "started": "2026-01-01T10:00:00", "runs": 1,
                                  "previous": [{"id": "sess-a", "started": "2026-01-01T09:00:00", "runs": 1}]}
    path, notes = C.write_transcript(conv, str(log))
    text = read(path)
    assert text.index("## claude - session `sess-a`") < text.index("## claude - session `sess-b`")
    assert "Read the notes." in text and "## Step 2" in text and "Answer." in text and "Done." in text
    assert len(notes) == 1 and "kept" in notes[0]

    # and again: the kept text survives a second export unchanged
    assert C.write_transcript(conv, str(log))[0] and read(path).count("Read the notes.") == 1 and "Answer." in read(path)

    # an older conversation file lists previous sessions by their ids only
    conv["sessions"]["claude"]["previous"] = ["sess-a"]
    text = read(C.write_transcript(conv, str(log))[0])
    assert "## claude - session `sess-a`" in text and "Answer." in text


def read(path):
    return pathlib.Path(path).read_text(encoding = "utf-8")


def test_hand_over_names_the_transcript_and_the_reason(tmp_path):
    conv = C.new_conversation(str(tmp_path / "log"), "20261005-090000", str(tmp_path), "", "Which file is the largest?")
    conv["runs"] = [{"harness": "claude", "finished": "2026-10-05T09:00:09"}, {"harness": "claude"}, {"harness": "codex", "started": "2026-10-05T09:30:00"}]
    text = C.handover_text(conv, "gemini", str(tmp_path / "log"), "no gemini session in it yet")
    assert "20261005-090000.transcript.md" in text and "\\" not in text
    assert text.startswith("You continue conversation 20261005-090000 of this project (no gemini session in it yet)")
    assert "3 run(s) so far with claude, codex" in text and "2026-10-05T09:30" in text
    assert "Before anything else, read its transcript" in text and "answer the request at the end of this message" in text

    # the title is the first words of the first request: quoted in front of a prompt it would read as an instruction
    assert "Which file is the largest?" not in text


# ---------------------------------------------------------------------------------------------- the machines and the sync
def test_this_process_is_alive_a_finished_one_is_not_and_the_host_has_a_name():
    import subprocess
    import sys
    assert C.pid_alive(os.getpid()) is True
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert C.pid_alive(p.pid) is False
    assert C.pid_alive("x") is None and C.pid_alive(0) is None
    assert C.host_name() and C.host_name() == C.host_name().lower() and "." not in C.host_name()


def test_markers_of_this_machine_are_checked_by_pid_and_those_of_others_reported_with_their_age(tmp_path):
    log = tmp_path / "log"
    mine = C.write_running(str(log), "20261022-100000", "20261022-100000", "claude")
    data = json.loads(pathlib.Path(mine).read_text(encoding = "utf-8"))
    assert data["host"] == C.host_name() and data["pid"] == os.getpid() and data["conversation"] == "20261022-100000"

    # a run of this machine that is gone, a fresh run on another machine, and one on another machine long ago
    put(log / "20261022-090000.running", [{"stamp": "20261022-090000", "host": C.host_name(), "pid": 999999999, "harness": "codex", "started": "2026-10-22T09:00:00"}])
    put(log / "20261022-080000.running", [{"stamp": "20261022-080000", "host": "lab-linux", "pid": 4242, "harness": "claude", "started": C.now_iso(), "conversation": "x"}])
    put(log / "20261001-080000.running", [{"stamp": "20261001-080000", "host": "lab-linux", "pid": 4243, "harness": "claude", "started": "2026-10-01T08:00:00"}])
    elsewhere, here, cleared = C.other_runs(str(log), mine = mine)
    assert here == [] and [d["stamp"] for d in cleared] == ["20261022-090000"] and not (log / "20261022-090000.running").exists()
    assert [(d["stamp"], d["host"]) for d in elsewhere] == [("20261001-080000", "lab-linux"), ("20261022-080000", "lab-linux")]
    assert elsewhere[0]["hours"] > C.STALE_HOURS and elsewhere[1]["hours"] < 1
    assert (log / "20261022-080000.running").exists(), "a marker of another machine is never removed here"

    # without "mine", this process's own marker is a live run of this machine
    elsewhere, here, cleared = C.other_runs(str(log))
    assert [d["stamp"] for d in here] == ["20261022-100000"] and cleared == []
    C.remove_running(mine)
    assert not pathlib.Path(mine).exists()
    C.remove_running("")                                               # nothing to remove: no error


def test_a_marker_names_the_folders_its_run_may_write(tmp_path):
    """The project and the !AI of the artifacts the run uses: a two-way sync leaves them out while the run lives
    (cx host sync reads "areas"; a marker without them, of an older run-ai, stands for its own project)."""
    log = tmp_path / "work" / "item" / "!AI" / "log"
    project, used = str(tmp_path / "work" / "item"), str(tmp_path / "my.project" / "cmeta-aops" / "!AI")
    mine = C.write_running(str(log), "20261117-144547", "20261117-144547", "claude", project = project, areas = [project, used, ""])
    data = json.loads(pathlib.Path(mine).read_text(encoding = "utf-8"))
    assert data["project"] == project and data["areas"] == [project, used]
    assert data["host"] == C.host_name() and data["pid"] == os.getpid()
    # as before without them
    plain = json.loads(pathlib.Path(C.write_running(str(log), "20261117-150000", "x", "codex")).read_text(encoding = "utf-8"))
    assert "areas" not in plain and "project" not in plain


def test_two_versions_of_a_conversation_record_are_merged_into_one(tmp_path):
    log = tmp_path / "log"
    a = C.new_conversation(str(log), "20261022-100000", "D:/p", "work::p", "a title")
    a["runs"] = [{"stamp": "20261022-100000", "harness": "claude", "started": "2026-10-22T10:00:00", "finished": "2026-10-22T10:05:00", "host": "laptop"},
                 {"stamp": "20261022-110000", "harness": "claude", "started": "2026-10-22T11:00:00", "host": "laptop"}]        # no end on this side
    a["sessions"] = {"claude": {"id": "s1", "started": "2026-10-22T10:00:00", "runs": 2}}
    a["updated"] = "2026-10-22T11:00:00"
    a_data = {k: v for k, v in a.items() if not k.startswith("_")}
    b = json.loads(json.dumps(a_data))
    b["runs"] = [dict(a["runs"][0]), dict(a["runs"][1], finished = "2026-10-22T11:09:00"),
                 {"stamp": "20261022-120000", "harness": "codex", "started": "2026-10-22T12:00:00", "finished": "2026-10-22T12:30:00", "host": "lab-linux"}]
    b["sessions"] = {"claude": {"id": "s2", "started": "2026-10-22T12:00:00", "runs": 1, "previous": [{"id": "s1", "started": "2026-10-22T10:00:00", "runs": 2}]},
                     "codex": {"id": "t1", "started": "2026-10-22T12:00:00", "runs": 1}}
    b["updated"] = "2026-10-22T12:30:00"
    b["summary"] = {"runs": 3}

    # the sync renamed both sides away: only the two copies are left, and the conversation is invisible
    put(log / "20261022-100000.conversation.json.conflict1", [a_data])
    put(log / "20261022-100000.conversation.json.conflict2", [b])
    assert C.list_conversations(str(log)) == []
    notes = C.consolidate_log(str(log))
    assert len(notes) == 1 and "2 copies" in notes[0] and "3 run(s)" in notes[0] and "claude 2 session(s)" in notes[0], notes
    assert not list(log.glob("*.conflict*"))
    convs = C.list_conversations(str(log))
    assert [c["id"] for c in convs] == ["20261022-100000"]
    m = convs[0]
    assert [r["stamp"] for r in m["runs"]] == ["20261022-100000", "20261022-110000", "20261022-120000"]
    assert m["runs"][1]["finished"] == "2026-10-22T11:09:00", "the version of a run that has an end wins"
    assert [r.get("host") for r in m["runs"]] == ["laptop", "laptop", "lab-linux"]
    assert m["sessions"]["claude"]["id"] == "s2" and [p["id"] for p in m["sessions"]["claude"]["previous"]] == ["s1"]
    assert m["sessions"]["codex"]["id"] == "t1" and m["updated"] == "2026-10-22T12:30:00" and m["summary"] == {"runs": 3}
    assert m["started"] == a_data["started"] and m["title"] == "a title"
    assert C.consolidate_log(str(log)) == [], "nothing left to fold"
    assert C.merge_conversations([]) is None


def test_the_transcript_keeps_the_longest_copy_of_a_segment_the_sync_left(tmp_path, monkeypatch):
    log = tmp_path / "log"
    conv = conversation(log, "20261022-100000")
    conv["sessions"] = {"claude": {"id": "gone-1", "started": "2026-10-22T10:00:00", "runs": 1}}
    monkeypatch.setattr(C, "export_session", lambda h, sid, project: None)      # no store on this machine
    head = "# Conversation 20261022-100000\n\n---\n\n## claude - session `gone-1` (started 2026-10-22T10:00:00, 1 run(s))\n\n"
    put(log / "20261022-100000.transcript.md.conflict1", [head + "**User:** a\n\n**Claude:** b\n\n"])
    put(log / "20261022-100000.transcript.md.conflict2", [head + "**User:** a\n\n**Claude:** b\n\n**User:** c\n\n**Claude:** d\n\n"])
    path, notes = C.write_transcript(conv, str(log))
    text = pathlib.Path(path).read_text(encoding = "utf-8")
    assert "**User:** c" in text and "**Claude:** d" in text and text.count("session `gone-1`") == 1
    assert "# Conversation 20261022-100000\n\n---" not in text.split("session `gone-1`")[1], "a copy's own head is not part of the segment"
    assert not list(log.glob("*.conflict*")) and any("2 copies" in n for n in notes), notes

    # the copies of other files are left alone
    put(log / "other.md.conflict1", ["x"])
    C.write_transcript(conv, str(log))
    assert (log / "other.md.conflict1").exists()
    assert [(pathlib.Path(o).name, [pathlib.Path(c).name for c in cs]) for o, cs in C.conflict_copies(str(log))] == [("other.md", ["other.md.conflict1"])]


def test_what_a_session_ran_with_is_read_from_its_end(tmp_path, monkeypatch):
    """The model and the effort of a session's last reply (2026-11-03): Claude Code writes them on every reply (a switch
    inside the session shows as the last one, a "<synthetic>" reply is not a model), Codex on every turn; read from the
    end of the file, which may be tens of megabytes."""
    f = tmp_path / "claude.jsonl"
    put(f, [{"type": "assistant", "message": {"model": "claude-opus-5-5"}, "effort": "xhigh", "timestamp": "2026-11-01T12:14:32Z"},
            {"type": "user", "message": {"content": "go on"}},
            {"type": "assistant", "message": {"model": "claude-fable-5-1"}, "effort": "max", "timestamp": "2026-11-03T11:03:42Z"},
            {"type": "assistant", "message": {"model": "<synthetic>"}, "timestamp": "2026-11-03T11:04:00Z"}])
    assert C.seen_in_files("claude", [str(f)]) == {"model": "claude-fable-5-1", "effort": "max", "since": "2026-11-03T11:03:42Z"}
    # a window smaller than the file: only its end is read, and the line it cuts is skipped
    monkeypatch.setattr(C, "SEEN_TAIL_BYTES", 200)
    with open(f, "a", encoding="utf-8") as out:
        for _ in range(50):
            out.write(json.dumps({"type": "progress", "data": "x" * 40}) + "\n")
    assert C.seen_in_files("claude", [str(f)]) == {}
    monkeypatch.setattr(C, "SEEN_TAIL_BYTES", 4 * 1024 * 1024)

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    put(tmp_path / "codex" / "sessions" / "2026" / "11" / "02" / ("rollout-2026-11-02T17-50-37-%s.jsonl" % SID),
        [{"type": "session_meta", "payload": {}},
         {"type": "turn_context", "payload": {"model": "gpt-6.1-sol", "effort": None}, "timestamp": "2026-11-02T16:50:38Z"},
         {"type": "turn_context", "payload": {"model": "gpt-6.1-sol", "effort": "xhigh"}, "timestamp": "2026-11-02T16:56:42Z"},
         {"type": "event_msg", "payload": {}}])
    assert C.seen_in_session("codex", SID, ".") == {"model": "gpt-6.1-sol", "effort": "xhigh", "since": "2026-11-02T16:56:42Z"}
    assert C.seen_in_session("codex", "no-such-session", ".") == {} and C.seen_in_files("gemini", [str(f)]) == {}


def test_a_marker_whose_number_went_to_another_process_is_a_run_that_is_gone(tmp_path):
    """The number alone is not the run: a marker written before the process that has its number now began - the
    machine restarted, or the run died and its number was given out again - is cleared, never reported as running
    (recorded_process_alive of the task API, which run-ai hands to other_runs)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ctask_for_markers", str(REPO_ROOT / "category" / "task" / "api" / "ctask.py"))
    ctask = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ctask)

    log = tmp_path / "log"
    old = C.write_running(str(log), "20261022-100000", "20261022-100000", "claude")       # this process's number ...
    day_ago = pathlib.Path(old).stat().st_mtime - 86400
    os.utime(old, (day_ago, day_ago))                                                     # ... on a marker a day older than it
    new = C.write_running(str(log), "20261023-100000", "20261023-100000", "claude")       # the marker it wrote itself

    # the number alone: both look alive (what an older caller sees)
    elsewhere, here, cleared = C.other_runs(str(log))
    assert [d["stamp"] for d in here] == ["20261022-100000", "20261023-100000"] and cleared == []

    elsewhere, here, cleared = C.other_runs(str(log), recorded = ctask.recorded_process_alive)
    assert [d["stamp"] for d in here] == ["20261023-100000"] and [d["stamp"] for d in cleared] == ["20261022-100000"]
    assert not pathlib.Path(old).exists() and pathlib.Path(new).exists()
