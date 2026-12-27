"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of tool/rar, tool/unrar and tool/winrar, and of install_rarlab (category/tool/api/common_release.py),
with a stand-in for the network:

- the facts of the three descriptions: one release block (in tool/rar) pins every package of its default version,
  tool/unrar takes it from there, and all three find an installed WinRAR in its folders;
- install_rarlab: a package of this system is unpacked whole and the binary asked for is the found path (executable);
  a system without a RARLAB package answers 16 (the declarative install, else the help text); a wrong file is
  refused by its digest; the Windows package needs 7-Zip.
"""

import hashlib
import io
import os
import pathlib
import stat
import tarfile

import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def desc(tool):
    return yaml.safe_load((REPO_ROOT / "tool" / tool / "_desc.yaml").read_text(encoding = "utf-8"))


def cmeta(tool):
    return yaml.safe_load((REPO_ROOT / "tool" / tool / "_cmeta.yaml").read_text(encoding = "utf-8"))


@pytest.fixture(scope = "module")
def release():
    path = REPO_ROOT / "category" / "tool" / "api" / "common_release.py"
    ns = {"__name__": "common_release", "__file__": str(path)}
    exec(compile(path.read_text(encoding = "utf-8"), str(path), "exec"), ns)
    return ns


class CM:
    def error(self, text):
        return {"return": 1, "error": text}


class Tool:
    def __init__(self, name):
        self.cm, self.cdesc = CM(), desc(name)


def ctx(uname, uarch, **known):
    known["host"] = {"os": {"uname": uname, "uarch": uarch}}
    return {"control": {"con": False}, "tasks": {"global": known, "local": {}, "nested_call": 0}}


############################################################
# the descriptions

def test_one_release_block_pins_every_package_of_its_default_version():
    rar = desc("rar")
    version = rar["default_version"]
    pins = rar["release"]["sha256"][version]

    # The packages of the default version: the common names, with the names of that version (files_by_version) over
    # them; a null means that version has no package for that system
    files = dict(rar["release"]["files"])
    for system, name in ((rar["release"].get("files_by_version") or {}).get(version) or {}).items():
        if name:
            files[system] = name
        else:
            files.pop(system, None)

    assert set(pins) == set(files)
    assert {"linux-amd64", "darwin-arm64", "windows-amd64"} <= set(files) <= {"linux-amd64", "darwin-arm64", "darwin-amd64", "windows-amd64"}
    assert all(len(d) == 64 and int(d, 16) >= 0 for d in pins.values())
    assert all("{rar_version}" in f for f in files.values())
    assert files["windows-amd64"].startswith("winrar-x64-")          # the versioned package, never unrarw64.exe
    assert rar["release"]["urls"] == ["https://www.rarlab.com/rar/{file}"]


def test_unrar_takes_its_package_from_tool_rar():
    unrar = desc("unrar")
    assert unrar["release_from"] == "rar," + cmeta("rar")["artifact"]
    assert "release" not in unrar and "default_version" not in unrar and unrar.get("unpinned")


def test_all_three_find_an_installed_winrar():
    for tool in ("rar", "unrar", "winrar"):
        paths = desc(tool)["extra_paths"]["windows"]
        assert "C:\\Program Files\\WinRAR" in paths and "C:\\Program Files (x86)\\WinRAR" in paths, tool
    assert "install_cmd" not in desc("winrar") and "release" not in desc("winrar")


############################################################
# install_rarlab

def package(names = ("rar", "unrar", "license.txt")):
    """A RARLAB-like .tar.gz: the folder rar/ with the binaries and the licence."""
    buf = io.BytesIO()
    with tarfile.open(fileobj = buf, mode = "w:gz") as t:
        info = tarfile.TarInfo("rar")
        info.type = tarfile.DIRTYPE
        t.addfile(info)
        for name in names:
            data = f"#!/bin/sh\necho {name}\n".encode()
            info = tarfile.TarInfo("rar/" + name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def installing(release, monkeypatch, tmp_path, data):
    asked = []

    def download(tool, c, params, url, directory, filename):
        asked.append(url)
        path = os.path.join(os.getcwd(), directory, filename)
        os.makedirs(os.path.dirname(path), exist_ok = True)
        with open(path, "wb") as f:
            f.write(data)
        return {"return": 0, "path": path}

    monkeypatch.setitem(release, "_download", download)
    monkeypatch.chdir(tmp_path)
    return asked


def block(data):
    return {"urls": ["https://example.test/rar/{file}"],
            "files": {"linux-amd64": "rarlinux-x64-{rar_version}.tar.gz", "windows-amd64": "winrar-x64-{rar_version}.exe"},
            "sha256": {"7.23": {"linux-amd64": hashlib.sha256(data).hexdigest(), "windows-amd64": "0" * 64}}}


def test_a_package_is_unpacked_and_the_binary_asked_for_is_found(release, monkeypatch, tmp_path):
    data = package()
    asked = installing(release, monkeypatch, tmp_path, data)

    r = release["install_rarlab"](Tool("unrar"), ctx("linux", "amd64"), {}, "unrar", block(data), "7.23")

    assert r["return"] == 0 and r["install_cmd"] is None
    found = pathlib.Path(r["found_path"])
    assert found == tmp_path / "content" / "rar" / "unrar" and found.is_file()
    assert (tmp_path / "content" / "rar" / "license.txt").is_file()
    if os.name != "nt":
        assert found.stat().st_mode & stat.S_IXUSR
    assert asked == ["https://example.test/rar/rarlinux-x64-723.tar.gz"]
    assert not (tmp_path / "download" / "rarlinux-x64-723.tar.gz").exists()      # the package does not stay

    # rar from the same package, into a fresh entry
    (tmp_path / "second").mkdir()
    installing(release, monkeypatch, tmp_path / "second", data)
    r = release["install_rarlab"](Tool("rar"), ctx("linux", "amd64"), {}, "rar", block(data), "7.23")
    assert r["return"] == 0 and r["found_path"].endswith(os.path.join("content", "rar", "rar"))


def test_a_python_without_the_data_filter_unpacks_the_same(release, monkeypatch, tmp_path):
    # a Python without tarfile.data_filter (macOS's 3.9 in CI): the folder member of the package has TarInfo's
    # default mode 0o644 (no x); applied to the folder, it made the files after it unwritable (2026-12-11).
    # Such a Python is played here: the helper sees a tarfile without data_filter, and an extraction applies every
    # mode, as Pythons before PEP 706 did (the module itself keeps its data_filter: tarfile uses it inside)
    class WithoutDataFilter:
        def __getattr__(self, name):
            if name == "data_filter":
                raise AttributeError(name)
            return getattr(tarfile, name)

    monkeypatch.setitem(release, "tarfile", WithoutDataFilter())
    if hasattr(tarfile, "fully_trusted_filter"):
        monkeypatch.setattr(tarfile.TarFile, "extraction_filter", staticmethod(tarfile.fully_trusted_filter))
    data = package()
    installing(release, monkeypatch, tmp_path, data)
    r = release["install_rarlab"](Tool("unrar"), ctx("linux", "amd64"), {}, "unrar", block(data), "7.23")
    assert r["return"] == 0, r
    found = pathlib.Path(r["found_path"])
    assert found == tmp_path / "content" / "rar" / "unrar" and found.is_file()
    assert (tmp_path / "content" / "rar" / "license.txt").is_file()
    if os.name != "nt":
        assert found.stat().st_mode & stat.S_IXUSR


def test_a_system_without_a_package_answers_16(release, monkeypatch, tmp_path):
    asked = installing(release, monkeypatch, tmp_path, package())
    r = release["install_rarlab"](Tool("unrar"), ctx("linux", "arm64"), {}, "unrar", block(package()), "7.23")
    assert r["return"] == 16 and "linux-arm64" in r["error"] and asked == []


def test_a_version_names_its_own_files(release, monkeypatch, tmp_path):
    # RAR 7.30 (2026-12): the macOS ARM64 package is rarmacos-arm64-730.tar.gz (7.23: rarmacos-arm-723.tar.gz) and
    # there is no macOS x64 package - files_by_version of the version changes or removes the file of a system
    data = package()
    b = block(data)
    b["files"].update({"darwin-arm64": "rarmacos-arm-{rar_version}.tar.gz", "darwin-amd64": "rarmacos-x64-{rar_version}.tar.gz"})
    b["files_by_version"] = {"7.30": {"darwin-arm64": "rarmacos-arm64-{rar_version}.tar.gz", "darwin-amd64": None}}
    b["sha256"]["7.30"] = {"darwin-arm64": hashlib.sha256(data).hexdigest()}
    b["sha256"]["7.23"]["darwin-arm64"] = hashlib.sha256(data).hexdigest()

    asked = installing(release, monkeypatch, tmp_path, data)
    r = release["install_rarlab"](Tool("rar"), ctx("darwin", "arm64"), {}, "rar", b, "7.30")
    assert r["return"] == 0, r
    assert asked == ["https://example.test/rar/rarmacos-arm64-730.tar.gz"]

    # the version of before keeps its own name
    (tmp_path / "older").mkdir()
    asked = installing(release, monkeypatch, tmp_path / "older", data)
    r = release["install_rarlab"](Tool("rar"), ctx("darwin", "arm64"), {}, "rar", b, "7.23")
    assert r["return"] == 0, r
    assert asked == ["https://example.test/rar/rarmacos-arm-723.tar.gz"]

    # a system the version has no package for: 16, nothing downloaded, and the error names the version
    (tmp_path / "intel").mkdir()
    asked = installing(release, monkeypatch, tmp_path / "intel", data)
    r = release["install_rarlab"](Tool("rar"), ctx("darwin", "amd64"), {}, "rar", b, "7.30")
    assert r["return"] == 16 and "7.30" in r["error"] and "darwin-amd64" in r["error"] and asked == []


def test_a_wrong_file_is_refused_by_its_digest(release, monkeypatch, tmp_path):
    installing(release, monkeypatch, tmp_path, b"not the package")
    r = release["install_rarlab"](Tool("unrar"), ctx("linux", "amd64"), {}, "unrar", block(package()), "7.23")
    assert r["return"] == 1 and "SHA-256" in r["error"]
    assert not (tmp_path / "content").exists()


def test_the_windows_package_needs_7zip(release, monkeypatch, tmp_path):
    data = b"a windows package"
    installing(release, monkeypatch, tmp_path, data)
    b = block(package())
    b["sha256"]["7.23"]["windows-amd64"] = hashlib.sha256(data).hexdigest()
    r = release["install_rarlab"](Tool("unrar"), ctx("windows", "amd64"), {}, "unrar", b, "7.23")
    assert r["return"] == 1 and "7-Zip" in r["error"]
