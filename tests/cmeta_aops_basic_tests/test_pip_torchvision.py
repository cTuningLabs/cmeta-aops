"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of tool/pip-torchvision: the torch / torchvision pairing by PyTorch's numbering, and the
pairing on AMD's index of its ROCm distribution (the versions a simple index page holds for a local tag,
the choice among them - the pair, its pre-release, or the newest final release that pairs with an older
torch - and the channel torch came from); and the pair taken from what the releases themselves say when the one
the numbering gives is not released (made-up answers of PyPI - no network).
"""

import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(rel_path, imports = {}, inject = {}):
    """The module's namespace, with its cMeta imports replaced and names injected."""
    path = REPO_ROOT / rel_path
    src = path.read_text(encoding = "utf-8")
    for line, replacement in imports.items():
        assert line in src
        src = src.replace(line, replacement)
    ns = {"__name__": path.parent.name, "__file__": str(path)}
    ns.update(inject)
    exec(compile(src, str(path), "exec"), ns)
    return ns


@pytest.fixture(scope = "module")
def tv():
    return load("tool/pip-torchvision/api_v1.py",
                {"from tool_c393ba5c6fa14f66.api.ctool import InitCTool": "class InitCTool: pass"})


# What AMD's stable index showed for torchvision on 2026-10-08 (torch had 2.14.0+rocm10.1.0)
INDEX_HTML = """<html><body>
<a href="torchvision-0.26.0%2Brocm10.0.0-cp312-cp312-linux_x86_64.whl">torchvision-0.26.0+rocm10.0.0-cp312-cp312-linux_x86_64.whl</a>
<a href="torchvision-0.27.0%2Brocm10.0.0-cp312-cp312-linux_x86_64.whl">...</a>
<a href="torchvision-0.27.0%2Brocm10.1.0-cp312-cp312-linux_x86_64.whl">...</a>
<a href="torchvision-0.28.0%2Brocm10.0.0-cp313-cp313-linux_x86_64.whl">...</a>
<a href="torchvision-0.28.0%2Brocm10.1.0-cp312-cp312-linux_x86_64.whl">...</a>
<a href="torchvision-0.28.0%2Brocm10.1.0-cp313-cp313-linux_x86_64.whl">...</a>
<a href="torchvision-0.29.0a0%2Brocm10.1.0-cp312-cp312-linux_x86_64.whl">...</a>
</body></html>"""


@pytest.mark.parametrize("torch, torchvision", [
    ("2.14.0", "0.29.0"), ("2.13.0", "0.28.0"), ("2.7.1", "0.22.1"), ("2.0.0", "0.15.0"),
    ("1.13.1", "0.14.1"), ("2.14.0+rocm10.1.0", "0.29.0"), ("2.13.0+rocm7.2", "0.28.0"),
    ("2.12.0a0+git0d62256", "0.27.0"), ("2.14", "0.29"), ("3.0.0", None), ("x", None),
])
def test_torchvision_for_torch(tv, torch, torchvision):
    assert tv["torchvision_for_torch"](torch) == torchvision


@pytest.mark.parametrize("torchvision, torch", [
    ("0.29.0", "2.14.0"), ("0.28.0", "2.13.0"), ("0.22.1", "2.7.1"), ("0.14.1", "1.13.1"),
    ("0.28.0+rocm10.1.0", "2.13.0"), ("0.29.0a0", "2.14.0"), ("bad", None),
])
def test_torch_for_torchvision(tv, torchvision, torch):
    assert tv["torch_for_torchvision"](torchvision) == torch


def test_versions_on_index(tv):
    f = tv["versions_on_index"]
    assert f(INDEX_HTML, "torchvision", "rocm10.1.0") == ["0.27.0", "0.28.0", "0.29.0a0"]
    assert f(INDEX_HTML, "torchvision", "rocm10.0.0") == ["0.26.0", "0.27.0", "0.28.0"]
    assert f(INDEX_HTML, "torch", "rocm10.1.0") == []
    assert f(None, "torchvision", "rocm10.1.0") == []
    assert f("", "torchvision", "rocm10.1.0") == []


def test_version_key_orders_pre_release_before_final(tv):
    key = tv["version_key"]
    assert sorted(["0.29.0", "0.28.0", "0.29.0a0", "0.29.0rc1"], key = key) == ["0.28.0", "0.29.0a0", "0.29.0rc1", "0.29.0"]


def test_choose_torchvision(tv):
    choose = tv["choose_torchvision"]
    available = ["0.27.0", "0.28.0", "0.29.0a0"]

    # The pair is there
    assert choose("0.28.0", available) == ("0.28.0", "exact")

    # The pair is pending: its pre-release
    assert choose("0.29.0", available) == ("0.29.0a0", "pre-release")

    # Neither: the newest final release, which pairs with an older torch
    assert choose("0.30.0", available) == (None, "0.28.0")

    # An empty index (not read): nothing to say
    assert choose("0.29.0", []) == (None, None)

    # Several pre-releases: the newest
    assert choose("0.29.0", ["0.29.0a0", "0.29.0rc1", "0.28.0"]) == ("0.29.0rc1", "pre-release")


def test_amd_channel_of(tv):
    f = tv["amd_channel_of"]
    assert f({"version": "2.14.0+rocm10.1.0"}, {}) == "stable"
    assert f({"version": "2.14.0+rocm10.1.0"}, {"rocm_channel": "Nightly"}) == "nightly"
    recorded = {"version": "2.14.0+rocm10.1.0",
                "params": {"with": {"post_flags": "--index-url https://nightly.repo.amd.com/rocm/whl-next/"}}}
    assert f(recorded, {}) == "nightly"
    assert f(None, None) == "stable"


def test_amd_index_url(tv):
    assert tv["AMD_INDEX"].format(channel = "stable") == "https://stable.repo.amd.com/rocm/whl-next/"


@pytest.mark.parametrize("requirement, version, answer", [
    ("torch>=2.14.0", "2.15.0", True), ("torch>=2.14.0", "2.13.1", False),
    ("torch==2.14.0", "2.14.0", True), ("torch==2.14.0", "2.15.0", False),
    ("torch (>=2.14,<2.16)", "2.15.0", True), ("torch (>=2.14,<2.16)", "2.16.0", False),
    ("torch==2.14.*", "2.14.1", True), ("torch==2.14.*", "2.15.0", False), ("torch!=2.14.*", "2.15.0", True),
    ("torch~=2.14.1", "2.14.3", True), ("torch~=2.14.1", "2.15.0", False), ("torch~=2.14.1", "2.14.0", False),
    ("torch!=2.15.0,>=2.14", "2.15.0", False), ("torch", "2.15.0", True), ("Torch >= 2.14", "2.15.0+cu132", True),
    # what decides nothing: another package, a condition, a form that is not read
    ("torchvision>=0.29", "2.15.0", None), ("torch-directml>=1", "2.15.0", None),
    ("torch>=2.14; extra == 'gpu'", "2.15.0", None), ("torch @ file:///wheels/torch.whl", "2.15.0", None),
    ("torch>=2.14.0+cpu", "2.15.0", None), ("torch<=2.15.*", "2.15.0", None),
])
def test_admits(tv, requirement, version, answer):
    assert tv["admits"](requirement, version) is answer


def test_released_torch_is_what_pytorch_s_own_wheels_name(tv):
    import re
    rule = tv["RELEASED_TORCH"]
    for version in ("2.15.0", "2.15.0+cu132", "2.15.0+cpu", "1.13.1"):
        assert re.fullmatch(rule, version), version
    # a source build, a pre-release and AMD's wheels keep their own ways
    for version in ("2.12.0a0+git0d62256", "2.15.0rc1", "2.14.0+rocm10.1.0", "2.15", "2.15.0.dev20261001"):
        assert not re.fullmatch(rule, version), version


def pypi(releases, requirements, calls = None):
    """A stand-in for PyPI: the JSON of the package and of each release; an address it does not know gives None."""
    import json

    def read(url, timeout = None):
        if calls is not None:
            calls.append(url)
        if url == "https://pypi.org/pypi/torchvision/json":
            return json.dumps({"releases": releases})
        for version, wanted in requirements.items():
            if url == "https://pypi.org/pypi/torchvision/%s/json" % version:
                return json.dumps({"info": {"requires_dist": wanted}})
        return None

    return read


FILE = [{"yanked": False}]

# What PyPI said on 2026-12-03: torch 2.15.0 had come with torchvision 0.29.2, and 0.29.1 on no longer names one torch
RELEASES = {"0.28.0": FILE, "0.29.0": FILE, "0.29.1": FILE, "0.29.2": FILE,
            "0.30.0rc1": FILE, "0.27.9": [{"yanked": True}], "0.27.0": []}
REQUIREMENTS = {"0.28.0": ["numpy", "torch==2.13.0", "pillow!=8.3.*,>=5.3.0"],
                "0.29.0": ["numpy", "torch==2.14.0"],
                "0.29.1": ["numpy", "torch>=2.14.0"],
                "0.29.2": ["numpy", "torch>=2.14.0", "scipy; extra == 'scipy'"]}


def test_released_reads_the_final_releases_that_can_be_installed(tv):
    import json
    assert tv["released"](json.dumps({"releases": RELEASES})) == ["0.28.0", "0.29.0", "0.29.1", "0.29.2"]
    assert tv["released"](None) is None
    assert tv["released"]("<html>") is None
    assert tv["released"]("{}") is None


def test_torch_requirement_of_a_release(tv):
    import json
    f = tv["torch_requirement"]
    assert f(json.dumps({"info": {"requires_dist": REQUIREMENTS["0.29.2"]}})) == "torch>=2.14.0"
    assert f(json.dumps({"info": {"requires_dist": ["torchaudio", "torch-directml", "torch>=2; extra == 'x'"]}})) is None
    assert f(json.dumps({"info": {"requires_dist": None}})) is None
    assert f(None) is None


def test_released_pair_keeps_the_numbering_when_its_release_is_there(tv):
    calls = []
    read = pypi(RELEASES, REQUIREMENTS, calls)
    assert tv["released_pair"]("2.14.1", "0.29.1", read) == ("0.29.1", None)
    assert tv["released_pair"]("2.13.0", "0.28.0", read) == ("0.28.0", None)
    assert calls == ["https://pypi.org/pypi/torchvision/json"] * 2     # one question each: nothing else is asked


def test_released_pair_takes_what_the_releases_say_when_the_numbering_s_is_missing(tv):
    version, note = tv["released_pair"]("2.15.0", "0.30.0", pypi(RELEASES, REQUIREMENTS))
    assert version == "0.29.2"
    assert "0.30.0" in note and "2.15.0" in note and "torch>=2.14.0" in note

    # an older torch that the newer releases do not take: the newest that does
    older = dict(REQUIREMENTS, **{"0.29.1": ["torch==2.14.1"], "0.29.2": ["torch==2.15.0"]})
    assert tv["released_pair"]("2.14.1", "0.29.9", pypi(RELEASES, older))[0] == "0.29.1"


def test_released_pair_changes_nothing_it_cannot_ground(tv):
    f = tv["released_pair"]

    # PyPI cannot be read: the numbering, as before
    assert f("2.15.0", "0.30.0", lambda url, timeout = None: None) == ("0.30.0", None)

    # no release says it takes this torch: the numbering, and pip's own answer follows
    pinned = {v: ["torch==2.13.0"] for v in REQUIREMENTS}
    assert f("2.15.0", "0.30.0", pypi(RELEASES, pinned)) == ("0.30.0", None)

    # the releases cannot be asked one by one: the same
    assert f("2.15.0", "0.30.0", pypi(RELEASES, {})) == ("0.30.0", None)

    # only as many releases as asked are looked at, the newest first
    calls = []
    f("2.15.0", "0.30.0", pypi(RELEASES, pinned, calls), most = 2)
    assert calls == ["https://pypi.org/pypi/torchvision/json", "https://pypi.org/pypi/torchvision/0.29.2/json",
                     "https://pypi.org/pypi/torchvision/0.29.1/json"]
