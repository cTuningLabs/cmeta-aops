"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline tests of the core clusters of task/target--android-cpu: each core's capacity and frequency range (sysfs) and
its CPU part (/proc/cpuinfo) become the performance levels, the most capable first. Made-up devices only.
"""

import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope = "module")
def target():
    """The module-level code of the target's api_v1.py, up to its class (which needs cMeta)."""
    path = REPO_ROOT / "task" / "target--android-cpu" / "api_v1.py"
    src = path.read_text(encoding = "utf-8")
    head = src[:src.index("\nclass CTask")].replace("from task_c36be4b9314a45e0.api.ctask import InitCTask", "")
    ns = {"__name__": "helpers"}
    exec(compile(head, str(path), "exec"), ns)
    return ns


def sysfs(rows):
    """The output of CORE_FACTS_SCRIPT for {cpu: (capacity, max kHz, min kHz)}; None leaves a file out."""
    names = (("cpu_capacity", ""), ("cpuinfo_max_freq", "cpufreq/"), ("cpuinfo_min_freq", "cpufreq/"))
    lines = []
    for i, (name, sub) in enumerate(names):
        for cpu, facts in sorted(rows.items()):
            if facts[i] is not None:
                lines.append(f"/sys/devices/system/cpu/cpu{cpu}/{sub}{name}:{facts[i]}")
    return "\n".join(lines) + "\n"


CPUINFO = """processor\t: 0
BogoMIPS\t: 38.40
CPU implementer\t: 0x41
CPU part\t: 0xd05

processor\t: 1
CPU implementer\t: 0x41
CPU part\t: 0xd05

processor\t: 2
CPU implementer\t: 0x41
CPU part\t: 0xd0d

processor\t: 3
CPU implementer\t: 0x41
CPU part\t: 0xd44

Hardware\t: Made-up SoC
"""


def test_three_clusters_the_most_capable_first(target):
    cores = target["parse_core_facts"](sysfs({0: (300, 1000000, 200000), 1: (300, 1000000, 200000),
                                              2: (800, 2000000, 500000), 3: (1024, 3000000, 600000)}))
    levels = target["core_clusters"](cores, target["parse_cpu_parts"](CPUINFO))

    assert [level["cpus"] for level in levels] == [[3], [2], [0, 1]]
    assert [level["perflevel"] for level in levels] == [0, 1, 2]
    assert levels[0] == {"perflevel": 0, "logicalcpu": 1, "physicalcpu": 1, "cpus": [3], "capacity": 1024,
                         "max_freq_khz": 3000000, "min_freq_khz": 600000, "cpu_parts": ["0x41:0xd44"]}
    assert levels[2]["logicalcpu"] == 2 and levels[2]["cpu_parts"] == ["0x41:0xd05"]


def test_same_capacity_other_frequencies_are_two_clusters(target):
    cores = target["parse_core_facts"](sysfs({0: (1024, 2000000, 300000), 1: (1024, 2500000, 300000)}))
    levels = target["core_clusters"](cores)
    assert [level["cpus"] for level in levels] == [[1], [0]], "the higher maximum first"
    assert levels[0]["cpu_parts"] == []


def test_a_kernel_without_capacities_groups_by_frequencies(target):
    cores = target["parse_core_facts"](sysfs({0: (None, 1500000, 300000), 1: (None, 1500000, 300000),
                                              2: (None, 2200000, 300000)}))
    levels = target["core_clusters"](cores)
    assert [level["cpus"] for level in levels] == [[2], [0, 1]]
    assert "capacity" not in levels[0]


def test_nothing_readable_gives_no_clusters(target):
    assert target["parse_core_facts"]("") == {}
    assert target["parse_core_facts"]("grep: /sys/devices/system/cpu/cpu0/cpu_capacity: No such file\n") == {}
    assert target["core_clusters"]({}) == []


def test_the_script_reads_on_the_device_only(target):
    """One argument of adb: the globs and the redirection are the device's, never a shell of this machine."""
    script = target["CORE_FACTS_SCRIPT"]
    assert script.startswith("grep -H . ")
    for name in ("cpu_capacity", "cpufreq/cpuinfo_max_freq", "cpufreq/cpuinfo_min_freq"):
        assert f"/sys/devices/system/cpu/cpu[0-9]*/{name}" in script
    assert '"' not in script and "'" not in script
