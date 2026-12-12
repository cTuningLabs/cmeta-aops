"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The test place of a machine (2026-12-12): with a place (--place, or the config's test_session.place) a session of the
task test-session is one folder <place>/<YYYYMMDD>/<HHMM>.<type>/ holding its record cmeta-test.json - why, for what
(the AI run of CMETA_AI_RUN), what held and what went wrong, whether it is kept; --prune keeps 90 days and at most a part
of the drive, listing first and asking; --record=<repository> copies a finished session into an experiment artifact.
task/test-session/src/cmeta_tests.py does the same without cMeta. Offline; every place is a folder of tmp_path.
"""

import datetime
import json
import os
import re
import subprocess
import sys

import pytest

RUN = "project=work%3A%3A20261211.finish%20cplatform%20updates%2C690e7c254db34813;conversation=20261211-120716;run=20261212-1500"


@pytest.fixture
def session(cm, monkeypatch):
    monkeypatch.setenv("CMETA_AI_RUN", RUN)
    monkeypatch.delenv("CMETA_GENERATOR", raising=False)

    def run(**params):
        request = {"category": "task", "command": "run", "arg1": "test-session", "con": False, "quiet": True}
        request.update(params)
        return cm.access(request)
    return run


@pytest.fixture(scope="module")
def place_module(repo_root):
    src = str(repo_root / "task" / "test-session" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    import cmeta_tests
    return cmeta_tests


def entry(place, day, name, **rec):
    """A made-up entry of the place, with its record (rec None: a folder without one)."""
    folder = os.path.join(str(place), day, name)
    os.makedirs(folder)
    with open(os.path.join(folder, "data.bin"), "wb") as f:
        f.write(b"x" * rec.pop("size", 1000))
    if rec.get("record", True) is not None:
        rec.pop("record", None)
        with open(os.path.join(folder, "cmeta-test.json"), "w", encoding="utf-8") as f:
            json.dump(dict({"format": "cmeta-test/1", "id": day + "/" + name, "status": "passed"}, **rec), f)
    return folder


def test_a_session_in_the_place_is_one_folder_with_its_record(session, tmp_path):
    place = tmp_path / "cmeta-tests"
    r = session(start=True, place=str(place), type="Sign-in page", why="the one form of D345", title="a look")
    assert r["return"] == 0, r.get("error")
    day, name = r["id"].split("/")
    assert r["sandbox"] == os.path.join(str(place), day, name) and os.path.isdir(r["sandbox"])
    assert re.fullmatch(r"\d{8}", day) and re.fullmatch(r"\d{4}\.sign-in-page", name)
    rec = json.load(open(os.path.join(r["sandbox"], "cmeta-test.json"), encoding="utf-8"))
    assert rec["format"] == "cmeta-test/1" and rec["status"] == "running" and rec["why"] == "the one form of D345"
    assert rec["for"]["ai_run"] == {"project": "work::20261211.finish cplatform updates,690e7c254db34813",
                                    "conversation": "20261211-120716", "run": "20261212-1500"}
    assert rec["place"] == str(place) and rec["keep"] is False and "artifacts" not in rec
    assert os.path.isfile(os.path.join(str(place), "README.md"))
    assert r["log"] == os.path.join(r["sandbox"], "cmeta-test.md") and "the one form of D345" in open(r["log"], encoding="utf-8").read()

    # what held, what went wrong, for what else, kept until a date; then finished - the folder stays, whatever its size
    open(os.path.join(r["sandbox"], "big.bin"), "wb").write(b"x" * 3 * 2**20)
    r = session(id=r["id"], place=str(place), validated=["1273 passed on Windows", "Chrome: 17 checks"],
                went_wrong="the phone's checkbox wrapped", **{"for": "{{{fgg.project::cPlatform,87eb461d20a3412b}}}"},
                keep_until="2027-01-31")
    assert r["return"] == 0, r.get("error")
    r = session(finish=True, id=r["id"], place=str(place), status="partial", max_keep_mib="1", validated="the mix: 241")
    assert r["return"] == 0, r.get("error")
    rec = r["record"]
    assert rec["status"] == "partial" and rec["keep"] == "2027-01-31" and os.path.isfile(os.path.join(r["sandbox"], "big.bin"))
    assert rec["validated"] == ["1273 passed on Windows", "Chrome: 17 checks", "the mix: 241"]
    assert rec["went_wrong"] == ["the phone's checkbox wrapped"]
    assert rec["for"]["refs"] == ["{{{fgg.project::cPlatform,87eb461d20a3412b}}}"]
    md = open(r["log"], encoding="utf-8").read()
    assert "## Validated" in md and "- the mix: 241" in md and "## Went wrong" in md and "until 2027-01-31" in md

    # listed with the place; the sessions of the two artifacts are still found
    listed = session(list=True, place=str(place))["sessions"]
    assert [x["id"] for x in listed if x.get("place")] == [r["id"]]
    old = session(start=True, type="before-the-place")
    assert old["return"] == 0 and "cmeta-aops-test-sessions" in old["sandbox"]
    assert session(finish=True, id=old["id"], place=str(place))["return"] == 0, 'a session of before, found with a place declared'
    assert session(id=r["id"])["return"] > 0, "without the place it is not found: the place is said, never guessed"


def test_where_and_the_config_declare_the_place(session, cm, tmp_path):
    assert session(where=True)["place"] == ""
    place = str(tmp_path / "declared")
    r = cm.access({"category": "config", "command": "set", "arg1": "task", "meta": {"test_session": {"place": place, "keep_days": 30}}})
    assert r["return"] == 0, r.get("error")
    try:
        w = session(where=True)
        assert w["place"] == place and w["keep_days"] == 30 and w["max_drive_percent"] == 30
        r = session(start=True, type="declared")
        assert r["return"] == 0 and r["sandbox"].startswith(place)
        assert session(where=True, place=str(tmp_path / "other"))["place"] == str(tmp_path / "other"), "--place wins"
    finally:
        cm.access({"category": "config", "command": "set", "arg1": "task", "unset": True,
                   "meta": {"test_session": {"place": place, "keep_days": 30}}})
    assert session(where=True)["place"] in ("", None)


def test_the_retention_keeps_what_it_must_and_asks(session, tmp_path, place_module):
    place = tmp_path / "p"
    today = datetime.date.today()
    old = (today - datetime.timedelta(days=120)).strftime("%Y%m%d")
    mid = (today - datetime.timedelta(days=20)).strftime("%Y%m%d")
    mid2 = (today - datetime.timedelta(days=10)).strftime("%Y%m%d")
    now = today.strftime("%Y%m%d")
    entry(place, old, "1200.old-done", why="an old test", status="failed")
    entry(place, old, "1300.old-kept", keep=True)
    entry(place, old, "1400.old-running", status="running")
    entry(place, old, "1500.old-no-record", record=None)
    entry(place, mid, "0900.mid-done", size=5000)
    entry(place, mid, "0930.mid-running", status="running")
    entry(place, mid2, "0900.mid2-done", size=5000)
    entry(place, now, "0800.today")
    os.makedirs(os.path.join(str(place), "20261211-continue"))
    open(os.path.join(str(place), "loose.txt"), "w").write("x")

    # the days alone: the old finished one and the old one that never finished go
    r = session(prune=True, dry_run=True, place=str(place))
    assert r["return"] == 0, r.get("error")
    assert sorted(x["id"] for x in r["plan"]["remove"]) == [f"{old}/1200.old-done", f"{old}/1400.old-running"]
    assert sorted(x["name"] for x in r["plan"]["others"]) == ["20261211-continue", "loose.txt"]
    assert os.path.isfile(os.path.join(str(place), "cmeta-tests-usage.json"))

    # a limit no place meets: then also the oldest finished young ones - never today's, a running one, a kept one
    p = place_module.plan(str(place), 90, 1e-12)
    gone = [e["id"] for e in p["remove"]]
    assert gone[:2] == [f"{old}/1200.old-done", f"{old}/1400.old-running"] and gone[2:] == [f"{mid}/0900.mid-done", f"{mid2}/0900.mid2-done"]
    why = {e["id"]: e["why"] for e in p["keep"]}
    assert why[f"{old}/1300.old-kept"] == "marked keep" and why[f"{now}/0800.today"] == "of today or yesterday"
    assert why[f"{mid}/0930.mid-running"] == "running" and why[f"{old}/1500.old-no-record"].startswith("no cmeta-test.json")
    assert sorted(e["name"] for e in p["others"]) == ["20261211-continue", "loose.txt"]

    # nobody at a console and no --yes: nothing removed
    r = session(prune=True, place=str(place))
    assert r["return"] > 0 and "nothing removed" in r["error"]
    assert os.path.isdir(os.path.join(str(place), old, "1200.old-done"))

    r = session(prune=True, place=str(place), yes=True)
    assert r["return"] == 0, r.get("error")
    assert sorted(r["pruned"]) == [f"{old}/1200.old-done", f"{old}/1400.old-running"]
    assert not os.path.exists(os.path.join(str(place), old, "1200.old-done"))
    assert os.path.isdir(os.path.join(str(place), old, "1300.old-kept")) and os.path.isdir(os.path.join(str(place), "20261211-continue"))
    lines = [json.loads(x) for x in open(os.path.join(str(place), "cmeta-tests-pruned.jsonl"), encoding="utf-8")]
    assert {x["id"]: (x["because"], x.get("why"), x["removed"]) for x in lines} == {
        f"{old}/1200.old-done": ("older than 90 days", "an old test", True),
        f"{old}/1400.old-running": ("older than 90 days (never finished)", None, True)}

    # the next start says when the place needs a look (from folder names and the last measure: quick)
    assert place_module.usage_said(str(place), 90) == "2 entries are older than 90 days"


def test_record_copies_a_finished_session_into_an_experiment(session, cm, tmp_path):
    place = tmp_path / "rec"
    r = session(start=True, place=str(place), type="kept-run", why="for reproducibility", record="local", group="rec-group")
    assert r["return"] == 0, r.get("error")
    folder = r["sandbox"]
    open(os.path.join(folder, "run.sh"), "w").write("echo run\n")
    os.makedirs(os.path.join(folder, "logs"))
    open(os.path.join(folder, "logs", "out.log"), "w").write("ok\n")
    os.makedirs(os.path.join(folder, ".git"))
    open(os.path.join(folder, ".git", "HEAD"), "w").write("ref\n")
    open(os.path.join(folder, "model.bin"), "wb").write(b"x" * 2 * 2**20)

    r = session(finish=True, id=r["id"], place=str(place), record_max_mib="1", validated="it ran")
    assert r["return"] == 0, r.get("error")
    rec = r["record"]
    target = rec["recorded_to"]["path"]
    day, name = rec["id"].split("/")
    assert os.path.basename(target) == name and f"{day}.test-session.rec-group" in target
    assert rec["recorded_to"]["cref"].startswith("{{{experiment::" + f"{day}.test-session.rec-group,")
    assert os.path.isfile(os.path.join(target, "run.sh")) and os.path.isfile(os.path.join(target, "logs", "out.log"))
    assert not os.path.exists(os.path.join(target, "model.bin")) and not os.path.exists(os.path.join(target, ".git"))
    assert sorted(x["path"] for x in rec["recorded_to"]["skipped"]) == [".git/", "model.bin"]
    copy = json.load(open(os.path.join(target, "cmeta-test.json"), encoding="utf-8"))
    assert copy["recorded_to"]["cref"] == rec["recorded_to"]["cref"] and copy["validated"] == ["it ran"]
    assert "for reproducibility" in open(os.path.join(target, "README.md"), encoding="utf-8").read()
    assert "record_to" not in rec

    # the same session again: refused, nothing overwritten
    again = session(finish=True, id=rec["id"], place=str(place), record="local", group="rec-group")
    assert again["return"] > 0 and "recorded there before" in again["error"]


def test_the_place_without_cmeta(repo_root, tmp_path):
    script = str(repo_root / "task" / "test-session" / "src" / "cmeta_tests.py")
    place = str(tmp_path / "bare")
    env = dict(os.environ, CMETA_AI_RUN=RUN)

    def bare(*args):
        return subprocess.run([sys.executable, "-I", script, "--place=" + place] + list(args), capture_output=True,
                              text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)

    r = bare("new", "No cMeta here", "--why=a machine without cMeta")
    assert r.returncode == 0, r.stderr
    folder = r.stdout.strip().splitlines()[-1]
    eid = os.path.relpath(folder, place).replace("\\", "/")
    rec = json.load(open(os.path.join(folder, "cmeta-test.json"), encoding="utf-8"))
    assert rec["type"] == "no-cmeta-here" and rec["for"]["ai_run"]["conversation"] == "20261211-120716"

    r = bare("finish", eid, "--status=failed", "--went_wrong=no GPU", "--validated=the layout")
    assert r.returncode == 0, r.stderr
    rec = json.load(open(os.path.join(folder, "cmeta-test.json"), encoding="utf-8"))
    assert rec["status"] == "failed" and rec["went_wrong"] == ["no GPU"] and rec["validated"] == ["the layout"]

    assert eid in bare("list").stdout
    old = entry(place, "20200101", "1200.ancient")
    r = bare("prune")                                # its input is the null device: never a yes
    assert r.returncode in (0, 1) and os.path.isdir(old)
    r = bare("prune", "--yes")
    assert r.returncode == 0, r.stderr
    assert not os.path.exists(old) and os.path.isdir(folder)


def aged(path, days):
    """A folder and what is at its top made `days` ago (the conversion leaves what changed today or yesterday)."""
    t = (datetime.datetime.now() - datetime.timedelta(days=days)).timestamp()
    for name in os.listdir(path):
        os.utime(os.path.join(path, name), (t, t))
    os.utime(path, (t, t))
    return t


def test_the_folders_of_before_are_converted_and_found_by_their_old_names(session, cm, tmp_path, place_module):
    # the owner (2026-12-12): "convert all existing cmeta-tests on all machines into this format"
    T = place_module
    place = tmp_path / "place"

    def folder(name, days, files=("out.txt",)):
        p = place / name
        p.mkdir(parents=True)
        for f in files:
            (p / f).write_text("x", encoding="utf-8")
        aged(str(p), days)
        return p

    folder("20261101-g5k-a100", 40)
    folder("pytest-aops-head", 30)
    folder("20261101/loose run", 40)                            # inside a day folder, of another shape
    folder("20261102/0930.no-record", 39)                       # an entry without its record
    kept = folder("20261103-has-record", 38)
    (kept / "cmeta-test.json").write_text(json.dumps({"format": "cmeta-test/1", "id": "x", "status": "failed",
                                                      "why": "said before"}), encoding="utf-8")
    aged(str(kept), 38)
    busy = folder("20261211-continue", 0)                       # a session may be using it
    (place / "notes.txt").write_text("a file", encoding="utf-8")
    old_two = folder("20261101-g5k-a100x", 40)
    os.rename(str(old_two), str(place / "20261101-g5k a100"))    # its name becomes the same as another's

    cp = T.convert_plan(str(place))
    moves = {m["from"]: m["id"] for m in cp["moves"]}
    assert set(moves) == {"20261101-g5k-a100", "20261101-g5k a100", "pytest-aops-head", "20261101/loose run",
                          "20261103-has-record"}, moves
    assert re.fullmatch(r"20261101/\d{4}\.g5k-a100(-2)?", moves["20261101-g5k-a100"])
    assert {moves["20261101-g5k-a100"], moves["20261101-g5k a100"]} != {moves["20261101-g5k-a100"]}, "two names, two entries"
    assert re.fullmatch(r"20261101/\d{4}\.loose-run", moves["20261101/loose run"])
    assert re.fullmatch(r"\d{8}/\d{4}\.pytest-aops-head", moves["pytest-aops-head"])
    assert [r["id"] for r in cp["records"]] == ["20261102/0930.no-record"]
    left = {x["name"]: x["why"] for x in cp["left"]}
    assert left == {"20261211-continue": "changed today or yesterday: perhaps in use", "notes.txt": "a file: left where it is"}
    lines = "\n".join(T.convert_lines(cp))
    assert "5 folders of before to move, 1 entry to get a record, 2 left" in lines and "20261211-continue" in lines

    # the task: lists, never moves without a yes (no console here), then --yes
    r = session(convert=True, place=str(place))
    assert r["return"] > 0 and "nothing moved" in r["error"], r
    r = session(convert=True, place=str(place), dry_run=True)
    assert r["return"] == 0 and len(r["plan"]["moves"]) == 5 and os.path.isdir(str(place / "pytest-aops-head"))
    r = session(convert=True, place=str(place), yes=True)
    assert r["return"] == 0 and not r["not_moved"] and len(r["converted"]) == 6, r

    for old, new in moves.items():
        assert not os.path.exists(str(place / old)) and (place / new / "out.txt").is_file(), old
        rec = json.loads((place / new / "cmeta-test.json").read_text(encoding="utf-8"))
        assert rec["id"] == new and rec["converted"]["from"] == old
        if old == "20261103-has-record":
            assert rec["status"] == "failed" and rec["why"] == "said before", "what a record said stays"
        else:
            assert rec["status"] == "converted" and rec["title"] == old and rec["format"] == "cmeta-test/1"
    assert json.loads((place / "20261102" / "0930.no-record" / "cmeta-test.json").read_text(encoding="utf-8"))["status"] == "converted"
    assert busy.is_dir() and (place / "notes.txt").is_file() and (place / "README.md").is_file()

    # a note that names the old path finds the new one
    r = session(was=str(place / "20261101-g5k-a100"), place=str(place))
    assert r["return"] == 0 and os.path.normpath(r["path"]) == os.path.normpath(str(place / moves["20261101-g5k-a100"]))
    assert T.where_now(str(place), "pytest-aops-head") == T.path_of(str(place), moves["pytest-aops-head"])
    assert session(was="20261211-continue", place=str(place))["return"] > 0

    # a second conversion finds nothing more; the retention sees the converted entries as entries
    assert T.convert_plan(str(place))["moves"] == [] and T.convert_plan(str(place))["records"] == []
    p = T.plan(str(place), 30)
    assert {e["id"] for e in p["remove"]} >= set(moves.values()) - {moves["pytest-aops-head"]}

    # --recent: the folder changed today is taken too (the owner, 2026-12-12: "why not to do it sooner so that it's done?")
    assert [m["from"] for m in T.convert_plan(str(place), recent=True)["moves"]] == ["20261211-continue"]
    r = session(convert=True, recent=True, place=str(place), dry_run=True)
    assert r["return"] == 0 and [m["from"] for m in r["plan"]["moves"]] == ["20261211-continue"] and busy.is_dir()
    r = session(convert=True, recent=True, place=str(place), yes=True)
    assert r["return"] == 0 and [c["from"] for c in r["converted"]] == ["20261211-continue"] and not busy.exists()
    now_at = session(was="20261211-continue", place=str(place))
    assert now_at["return"] == 0 and os.path.isfile(os.path.join(now_at["path"], "out.txt"))
    assert re.fullmatch(r"20261211[\\/]\d{4}\.continue", os.path.relpath(now_at["path"], str(place)))


def test_the_conversion_without_cmeta(repo_root, tmp_path):
    script = str(repo_root / "task" / "test-session" / "src" / "cmeta_tests.py")
    place = tmp_path / "bare"
    (place / "20261001-old-run").mkdir(parents=True)
    (place / "20261001-old-run" / "log.txt").write_text("x", encoding="utf-8")
    aged(str(place / "20261001-old-run"), 70)

    def bare(*args):
        return subprocess.run([sys.executable, "-I", script, "--place=" + str(place)] + list(args), capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, timeout=60)

    r = bare("convert", "--dry_run")
    assert r.returncode == 0 and "20261001-old-run" in r.stdout and (place / "20261001-old-run").is_dir()
    r = bare("convert")                              # its input is the null device: never a yes (a terminal on Windows)
    assert r.returncode in (0, 1) and (place / "20261001-old-run").is_dir()
    r = bare("convert", "--yes")
    assert r.returncode == 0, r.stderr
    [new] = [d for d in os.listdir(str(place / "20261001"))]
    assert re.fullmatch(r"\d{4}\.old-run", new) and (place / "20261001" / new / "log.txt").is_file()
    r = bare("where", "20261001-old-run")
    assert r.returncode == 0 and os.path.normpath(r.stdout.strip()) == os.path.normpath(str(place / "20261001" / new))
    assert bare("where", "never-was").returncode == 1

    # a folder of today: left without --recent, moved with it
    (place / "fresh-run").mkdir()
    (place / "fresh-run" / "log.txt").write_text("x", encoding="utf-8")
    r = bare("convert", "--yes")
    assert r.returncode == 0 and (place / "fresh-run").is_dir() and "perhaps in use" in r.stdout
    r = bare("convert", "--yes", "--recent")
    assert r.returncode == 0 and not (place / "fresh-run").exists(), r.stderr
    assert bare("where", "fresh-run").returncode == 0
