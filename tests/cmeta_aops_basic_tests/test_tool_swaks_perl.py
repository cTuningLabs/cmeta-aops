"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of tool/swaks and tool/perl, with stand-ins for cMeta, the download and perl:

- the facts of their _desc.yaml: each default version has its pinned SHA-256 (and Strawberry Perl its release tag),
  swaks is found as swaks.bat / swaks and sets up tool/perl by its UID first;
- swaks: a perl without the modules swaks needs falls back to the system's package (Linux, macOS) or is refused
  with the way out (Windows); with them the release's script is unpacked and a launcher written that runs it with
  that perl and hides passwords (and, on Windows, names the perl's CA bundle);
- perl: Linux and macOS go to the package manager; on Windows the portable zip's perl.exe is found, a version
  without a release tag is refused; the folders a Strawberry Perl needs on PATH.
"""

import io
import os
import pathlib
import tarfile
import zipfile

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CTOOL = "from tool_c393ba5c6fa14f66.api.ctool import InitCTool"
FETCH = "from tool_c393ba5c6fa14f66.api.common_release import fetch_pinned"


def load(tool):
    path = REPO_ROOT / "tool" / tool / "api_v1.py"
    src = path.read_text(encoding = "utf-8")
    for line, replacement in {CTOOL: "InitCTool = object", FETCH: "fetch_pinned = None"}.items():
        assert line in src, line
        src = src.replace(line, replacement)
    ns = {"__name__": f"tool_{tool}_api_v1", "__file__": str(path)}
    exec(compile(src, str(path), "exec"), ns)
    return ns


def desc(tool):
    return yaml.safe_load((REPO_ROOT / "tool" / tool / "_desc.yaml").read_text(encoding = "utf-8"))


def meta(tool):
    return yaml.safe_load((REPO_ROOT / "tool" / tool / "_cmeta.yaml").read_text(encoding = "utf-8"))


class CM:
    def error(self, text):
        return {"return": 1, "error": text}


def make(ns, tool):
    t = object.__new__(ns["CTool"])
    t.cm, t.cdesc = CM(), desc(tool)
    return t


def ctx(uname, uarch = "amd64", perl = None):
    g = {"host": {"os": {"uname": uname, "uarch": uarch}, "vars": {"file_ext_exe": ".exe" if uname == "windows" else ""}}}
    if perl:
        g["perl"] = {"path": perl}
    return {"tasks": {"global": g, "nested_call": 0}, "control": {}}


def test_desc_facts():
    s, p = desc("swaks"), desc("perl")
    assert s["release"]["sha256"][s["default_version"]]["script"]
    build = p["release"]["builds"][p["default_version"]]
    assert p["release"]["sha256"][build]["portable"] and p["release"]["tags"][build]
    assert s["names"] == ["swaks{{global.host.vars.file_ext_bat2}}"]
    uses = s["install_uses"]["all"][0]
    assert uses["name"] == "perl," + meta("perl")["artifact"]
    assert "copyright" not in meta("swaks") and "copyright" not in meta("perl")
    assert not any("Git" in x for x in p["extra_paths"]["windows"])     # Git for Windows' perl lacks Pod::Usage


def tarball(tmp_path, version):
    path = tmp_path / f"swaks-{version}.tar.gz"
    data = b"#!/usr/bin/env perl\nprint 'swaks';\n"
    with tarfile.open(path, "w:gz") as t:
        info = tarfile.TarInfo(f"swaks-{version}/swaks")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    return path, data


@pytest.mark.parametrize("uname", ["linux", "darwin"])
def test_swaks_without_modules_falls_back_to_the_package(tmp_path, monkeypatch, uname):
    ns = load("swaks")
    perl = tmp_path / "perl"
    perl.write_text("")
    ns["missing_modules"] = lambda p, m: ["Net::SSLeay"]
    r = make(ns, "swaks").install(ctx(uname, perl = str(perl)), {"control": {}}, "sudo apt-get install -y swaks")
    assert r == {"return": 16, "install_cmd": "sudo apt-get install -y swaks"}


def test_swaks_without_modules_on_windows_says_the_way_out(tmp_path):
    ns = load("swaks")
    perl = tmp_path / "perl.exe"
    perl.write_text("")
    ns["missing_modules"] = lambda p, m: ["Pod::Usage"]
    r = make(ns, "swaks").install(ctx("windows", perl = str(perl)), {"control": {}}, None)
    assert r["return"] == 1 and "Pod::Usage" in r["error"] and "cx tool setup perl" in r["error"]


def test_swaks_modules_are_what_the_script_needs():
    ns = load("swaks")
    assert "Pod::Usage" in ns["CORE_MODULES"] and ns["TLS_MODULES"] == ["Net::SSLeay"]


@pytest.mark.parametrize("uname", ["windows", "linux"])
def test_swaks_release_and_launcher(tmp_path, monkeypatch, uname):
    ns = load("swaks")
    monkeypatch.chdir(tmp_path)
    version = desc("swaks")["default_version"]
    archive, data = tarball(tmp_path, version)
    perl = tmp_path / ("perl.exe" if uname == "windows" else "perl")
    perl.write_text("")
    asked = {}

    def fetch(tool, c, params, release, kind, v):
        asked.update(kind = kind, version = v)
        return {"return": 0, "path": str(archive)}

    ns["fetch_pinned"] = fetch
    ns["missing_modules"] = lambda p, m: []
    ns["ca_file"] = lambda p: str(tmp_path / "cacert.pem")
    r = make(ns, "swaks").install(ctx(uname, perl = str(perl)), {"control": {}}, None)
    assert r["return"] == 0 and r["install_cmd"] is None
    assert asked == {"kind": "script", "version": version}
    content = tmp_path / "content"
    assert (content / "swaks.pl").read_bytes() == data
    launcher = pathlib.Path(r["found_path"])
    text = launcher.read_text(encoding = "utf-8")
    assert str(perl) in text and "--protect-prompt --auth-hide-password" in text
    if uname == "windows":
        assert launcher.name == "swaks.bat" and '"%~dp0swaks.pl" --protect-prompt --auth-hide-password %*' in text
        assert 'if not defined SSL_CERT_FILE set "SSL_CERT_FILE=' in text
    else:
        assert launcher.name == "swaks" and text.startswith("#!/bin/sh\n") and '"$@"' in text
    assert not archive.exists()


def test_swaks_launcher_keeps_the_users_options_last(tmp_path, monkeypatch):
    """The user's own --no-auth-hide-password must come after the launcher's options to undo them."""
    ns = load("swaks")
    monkeypatch.chdir(tmp_path)
    archive, _ = tarball(tmp_path, desc("swaks")["default_version"])
    perl = tmp_path / "perl"
    perl.write_text("")
    ns["fetch_pinned"] = lambda *a: {"return": 0, "path": str(archive)}
    ns["missing_modules"] = lambda p, m: []
    r = make(ns, "swaks").install(ctx("linux", perl = str(perl)), {"control": {}}, None)
    line = pathlib.Path(r["found_path"]).read_text(encoding = "utf-8").splitlines()[-1]
    assert line.index("--auth-hide-password") < line.index('"$@"')


def test_perl_other_systems_use_the_package_manager():
    ns = load("perl")
    r = make(ns, "perl").install(ctx("linux"), {"control": {}}, "sudo apt-get install -y perl")
    assert r == {"return": 16, "install_cmd": "sudo apt-get install -y perl"}


def test_perl_windows_portable(tmp_path, monkeypatch):
    ns = load("perl")
    monkeypatch.chdir(tmp_path)
    archive = tmp_path / "download" / "strawberry.zip"
    archive.parent.mkdir()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("perl/bin/perl.exe", b"MZ")
        z.writestr("c/bin/libcrypto.dll", b"MZ")
    asked = {}

    def fetch(tool, c, params, release, kind, version):
        asked.update(kind = kind, version = version, urls = release["urls"])
        return {"return": 0, "path": str(archive)}

    ns["fetch_pinned"] = fetch
    p = desc("perl")
    r = make(ns, "perl").install(ctx("windows"), {"control": {}}, None)
    assert r["return"] == 0 and r["found_path"] == str(tmp_path / "content" / "perl" / "bin" / "perl.exe")
    build = p["release"]["builds"][p["default_version"]]
    assert asked["kind"] == "portable" and asked["version"] == build
    assert all("{tag}" not in u and p["release"]["tags"][build] in u for u in asked["urls"])


def test_perl_windows_version_without_a_tag_is_refused():
    ns = load("perl")
    r = make(ns, "perl").install(ctx("windows"), {"control": {}, "version": "5.1.1.1", "version_simple": "5.1.1.1"}, None)
    assert r["return"] == 1 and "release tag" in r["error"]


def test_perl_windows_arm64_is_refused():
    ns = load("perl")
    r = make(ns, "perl").install(ctx("windows", uarch = "arm64"), {"control": {}}, None)
    assert r["return"] == 1 and "arm64" in r["error"]


@pytest.mark.skipif(os.name != "nt", reason = "the Strawberry Perl folders are a Windows matter")
def test_strawberry_folders_on_path(tmp_path):
    ns = load("swaks")
    for d in ("perl/bin", "perl/site/bin", "c/bin"):
        (tmp_path / d).mkdir(parents = True)
    perl = tmp_path / "perl" / "bin" / "perl.exe"
    assert ns["perl_dirs"](str(perl)) == [str(tmp_path / "perl" / "bin"), str(tmp_path / "perl" / "site" / "bin"),
                                          str(tmp_path / "c" / "bin")]
    other = tmp_path / "usr" / "bin"
    other.mkdir(parents = True)
    assert ns["perl_dirs"](str(other / "perl.exe")) == [str(other)]
