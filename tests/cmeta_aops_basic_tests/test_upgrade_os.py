"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

task/upgrade-os: the commands it plans per OS and package manager (from the host task's os_extra), the
sudo rule, --check, --full, --autoremove, --firmware, Windows Update only when asked, and the reboot probes.
Offline: plan() is pure, nothing runs.
"""

import pytest


@pytest.fixture(scope = "module")
def up(task_namespace):
    return task_namespace("upgrade-os")


def names(steps):
    return [s[0] for s in steps]


def cmd_of(steps, name):
    return next(s[1] for s in steps if s[0] == name)


def test_ubuntu_apt(up):
    steps = up["plan"]("linux", {"id": "ubuntu", "package_manager": "apt-get"})
    assert names(steps) == ["update", "mounts aside", "dkms?", "configure", "upgrade", "kept back?", "mounts back", "dkms why?", "reboot?"]
    assert cmd_of(steps, "update") == "apt-get update"
    assert cmd_of(steps, "upgrade").endswith(" upgrade") and "DEBIAN_FRONTEND=noninteractive" in cmd_of(steps, "upgrade")
    assert cmd_of(steps, "configure").endswith("dpkg --configure -a --force-confdef --force-confold")
    assert cmd_of(steps, "reboot?") == "test -f /var/run/reboot-required"
    update, aside, dkms, configure, upgrade, kept, back, why, probe = steps
    assert dkms[3] == "dkms?" and dkms[2] is False and why[3] == "diagnose" and why[2] is False      # probes, no sudo
    assert update[2] is True and upgrade[2] is True and probe[2] is False and probe[3] == "reboot?" and probe[4] == (0,)
    assert kept[1] == "apt list --upgradable" and kept[2] is False and kept[3] == "kept?"      # a probe, no sudo
    assert aside[2] is True and back[2] is True and back[3] == "restore"

    steps = up["plan"]("linux", {"package_manager": "apt-get"}, full = True, autoremove = True)
    assert names(steps) == ["update", "mounts aside", "dkms?", "configure", "upgrade", "autoremove", "mounts back", "dkms why?", "reboot?"]
    assert cmd_of(steps, "upgrade").endswith(" dist-upgrade") and cmd_of(steps, "autoremove").endswith(" autoremove")

    # --check: apt refreshes its index (root), then lists; no upgrade, no reboot probe
    steps = up["plan"]("linux", {"package_manager": "apt"}, check = True)
    assert names(steps) == ["update", "check"] and cmd_of(steps, "check") == "apt list --upgradable"

    # root: nothing needs sudo
    steps = up["plan"]("linux", {"package_manager": "apt-get"}, root = True)
    assert all(s[2] is False for s in steps)


def test_other_linux_package_managers(up):
    steps = up["plan"]("linux", {"package_manager": "dnf"})
    assert names(steps) == ["mounts aside", "upgrade", "mounts back", "reboot?"] and cmd_of(steps, "upgrade") == "dnf -y upgrade --refresh"
    assert cmd_of(steps, "reboot?") == "needs-restarting -r" and steps[-1][4] == (1,)
    steps = up["plan"]("linux", {"package_manager": "zypper"})
    assert names(steps) == ["update", "mounts aside", "upgrade", "mounts back", "reboot?"] and steps[-1][4] == (102,)
    assert names(up["plan"]("linux", {"package_manager": "pacman"})) == ["mounts aside", "upgrade", "mounts back"]
    assert names(up["plan"]("linux", {"package_manager": "apk"})) == ["update", "mounts aside", "upgrade", "mounts back"]
    assert names(up["plan"]("linux", {"package_manager": "dnf"}, check = True)) == ["check"]

    # a package manager this task does not know: nothing planned (the run says so)
    assert up["plan"]("linux", {"package_manager": "emerge"}) == []


def test_firmware_and_brew_on_linux(up):
    steps = up["plan"]("linux", {"package_manager": "apt-get", "brew_present": True}, firmware = True)
    assert names(steps) == ["update", "mounts aside", "dkms?", "configure", "upgrade", "kept back?", "mounts back", "dkms why?",
                            "reboot?", "brew upgrade", "firmware refresh", "firmware update"]
    assert cmd_of(steps, "firmware update") == "fwupdmgr update -y" and cmd_of(steps, "brew upgrade") == "brew update && brew upgrade"
    assert next(s for s in steps if s[0] == "firmware update")[2] is True            # fwupd needs root over ssh
    steps = up["plan"]("linux", {"package_manager": "apt-get"}, firmware = True, check = True, system = False, apps = False)
    assert names(steps) == ["firmware refresh", "firmware check"] and cmd_of(steps, "firmware check") == "fwupdmgr get-updates"


def test_macos(up):
    steps = up["plan"]("darwin", {"id": "darwin", "package_manager": "brew"})
    assert names(steps) == ["system upgrade", "reboot?", "brew upgrade"]
    assert cmd_of(steps, "system upgrade") == "softwareupdate -ia" and steps[0][2] is True and steps[2][2] is False
    # a prepared macOS update is still listed with "Action: restart": the probe reads the text, without root
    assert cmd_of(steps, "reboot?") == "softwareupdate -l" and steps[1][2] is False and steps[1][4] == "Action: restart"
    steps = up["plan"]("darwin", {}, check = True)
    assert names(steps) == ["system check", "brew check"] and cmd_of(steps, "system check") == "softwareupdate -l" and steps[0][2] is False
    assert names(up["plan"]("darwin", {}, firmware = True, system = False, apps = False)) == []     # firmware is in softwareupdate


def test_windows(up):
    steps = up["plan"]("windows", {"id": "windows", "package_manager": "winget"})
    assert names(steps) == ["apps upgrade"] and cmd_of(steps, "apps upgrade").startswith("winget upgrade --all")
    steps = up["plan"]("windows", {"package_manager": "winget"}, windows_update = True)
    assert names(steps) == ["apps upgrade", "windows update", "reboot?"] and steps[-1][4] == (1,)
    # the script next to the task, run without a question (-NonInteractive) and whatever the execution policy
    wu = cmd_of(steps, "windows update")
    script = up["WINDOWS_UPDATE_SCRIPT"]
    assert wu == f'powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{script}"'
    steps = up["plan"]("windows", {"package_manager": "winget"}, check = True, windows_update = True)
    assert names(steps) == ["apps check", "windows update check"] and cmd_of(steps, "windows update check") == wu + " -Check"
    assert all(s[2] is False for s in steps)


def test_the_windows_update_script(up):
    """windows-update.ps1: no question nobody can answer (TLS 1.2 and the NuGet provider before Install-Module), no
    drivers, and the install as SYSTEM in a scheduled task of its own - Windows Update installs nothing for a remote
    session such as ssh ("Access is denied", 2026-10-29) - which is removed when it ends."""
    import pathlib
    text = pathlib.Path(up["WINDOWS_UPDATE_SCRIPT"]).read_text(encoding = "ascii")       # Windows PowerShell reads ANSI
    assert text.index("Tls12") < text.index("Install-PackageProvider -Name NuGet") < text.index("Install-Module PSWindowsUpdate")
    assert "Get-WindowsUpdate -UpdateType Software\n" in text
    assert "Get-WindowsUpdate -UpdateType Software -AcceptAll -Install -IgnoreReboot" in text
    assert "New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\\SYSTEM'" in text and "-AllowStartIfOnBatteries" in text
    assert text.index("Start-ScheduledTask") < text.index("Unregister-ScheduledTask")
    assert "-AsSystem -Log" in text and "$PSCommandPath" in text


def test_a_failed_upgrade_still_puts_the_file_mounts_back(up, monkeypatch):
    """The WSL kernel mounts its perf over /usr/bin/perf of linux-tools-common, and dpkg failed on it (2026-10-29): the
    mounts go aside before the upgrade, and back after it even when it fails - then nothing else runs."""
    import types
    monkeypatch.setattr(up["os"], "geteuid", lambda: 1000, raising=False)     # a user, also when the suite runs as root (a container)
    ran = []

    def run(line, **kw):
        ran.append(line)
        return {"returncode": 100 if "Dpkg::Options" in line else 0, "stdout": "", "stderr": ""}

    task = up["CTask"].__new__(up["CTask"])
    task.cm = types.SimpleNamespace(utils = types.SimpleNamespace(sys = types.SimpleNamespace(run = run)))
    task.logger = None
    ctx = {"control": {"con": False, "quiet": True},
           "tasks": {"global": {"host": {"os": {"uname": "linux"}, "os_extra": {"id": "ubuntu", "package_manager": "apt-get"}}}}}
    r = task.run(ctx, full = True)

    assert r["return"] == 1 and "upgrade failed" in r["error"]
    assert [s["name"] for s in r["steps"]] == ["update", "mounts aside", "dkms?", "configure", "upgrade", "mounts back", "dkms why?"]
    assert "file-mounts.sh" in ran[1] and ran[1].endswith(" aside") and "file-mounts.sh" in ran[-2] and ran[-2].endswith(" back")
    assert all(line.startswith("sudo -n ") for line in ran if "dkms status" not in line)      # the DKMS probes need no root


def test_what_a_plain_upgrade_kept_back(up, monkeypatch):
    """apt upgrade installs no new package, so a new kernel stays listed as upgradable after it (a host needed a second
    round with dist-upgrade on 2026-11-23): the probe after a plain upgrade names those packages in the result and the
    final line, with --full as the way; a failing probe fails nothing; --full has no probe."""
    import types
    monkeypatch.setattr(up["os"], "geteuid", lambda: 1000, raising=False)
    listed = """Listing...
linux-generic/noble-updates 6.8.0-90.91 amd64 [upgradable from: 6.8.0-88.89]
linux-image-generic/noble-updates 6.8.0-90.91 amd64 [upgradable from: 6.8.0-88.89]
"""
    answers = {"apt list --upgradable": (0, listed)}
    ran = []

    def run(line, **kw):
        ran.append(line)
        rc, out = answers.get(line, (0, ""))
        return {"returncode": rc, "stdout": out, "stderr": ""}

    task = up["CTask"].__new__(up["CTask"])
    task.cm = types.SimpleNamespace(utils = types.SimpleNamespace(sys = types.SimpleNamespace(run = run)))
    task.logger = None
    ctx = {"control": {"con": False, "quiet": True},
           "tasks": {"global": {"host": {"os": {"uname": "linux"}, "os_extra": {"id": "ubuntu", "package_manager": "apt-get"}}}}}
    r = task.run(ctx)
    assert r["return"] == 0 and r["kept_back"] == ["linux-generic", "linux-image-generic"]
    assert "apt list --upgradable" in ran                                    # never under sudo

    answers["apt list --upgradable"] = (1, "")
    r = task.run(ctx)
    assert r["return"] == 0 and "kept_back" not in r

    ran.clear()
    r = task.run(ctx, full = True)
    assert r["return"] == 0 and "apt list --upgradable" not in ran and "kept_back" not in r


def test_host_upgrade_passes_full_on():
    """cx host upgrade --system --full runs upgrade-os --full on the host (apt dist-upgrade); without --system it is no
    upgrade of the OS packages, and --full says nothing to the firmware."""
    import importlib.util
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("host_upgrade_os_cmd_test", root / "category" / "host" / "api" / "v1.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cls = next(v for v in vars(module).values() if isinstance(v, type) and hasattr(v, "_upgrade_os_cmd"))
    cmd = cls._upgrade_os_cmd
    assert cmd(True, False, False) == "cx task run upgrade-os -q"
    assert cmd(True, False, False, True) == "cx task run upgrade-os -q --full"
    assert cmd(True, False, True, True) == "cx task run upgrade-os -q --check --full"
    assert cmd(False, True, False, True) == "cx task run upgrade-os -q --system- --apps- --firmware"


def test_the_file_mounts_script(up):
    """file-mounts.sh: only the files a package owns, under the system folders and not /etc, bound to a place of their
    own and unmounted; back over their file, a run cut short first put back; plain sh for any Linux."""
    import pathlib
    path = pathlib.Path(up["FILE_MOUNTS"].split(" ", 1)[1].strip("'\""))
    text = path.read_text(encoding = "ascii")
    assert text.startswith("#!/bin/sh\n") and "\r" not in path.read_bytes().decode("ascii")
    assert "dpkg -S" in text and "rpm -qf" in text and "pacman -Qo" in text and "apk info --who-owns" in text
    assert "/usr/*|/bin/*|/sbin/*|/lib/*" in text and "/etc/*" not in text and '[ -f "$path" ]' in text
    aside = text[text.index("aside() {"):]
    assert aside.index("back || return 1") < aside.index('mount --bind "$path" "$place" && umount "$path"')
    assert 'mount --bind "$place" "$path" && umount "$place"' in text and "STATE=/run/cmeta-upgrade-os" in text


def test_what_a_check_found(up):
    """The counts of a check, carried by the final line ("cx host upgrade --check" shows only the last lines)."""
    apt = "Listing...\nudev/resolute-updates 259.9 amd64 [upgradable from: 259.5]\nsnapd/noble-updates 2.77 amd64 [upgradable from: 2.76]\n"
    assert up["pending"]("check", apt, "apt-get") == (2, [], "packages")
    assert up["pending"]("check", "anything", "dnf") is None
    assert up["kept_back"](apt) == ["udev", "snapd"] and up["kept_back"]("Listing...") == []
    su = ("Software Update found the following new or updated software:\n* Label: macOS 27.2-26B123\n"
          "\tTitle: macOS 27.2, Version: 27.2, Size: 6067473KiB, Recommended: YES, Action: restart,\n")
    assert up["pending"]("system check", su) == (1, ["macOS 27.2-26B123"], "macOS updates")
    assert up["pending"]("system check", "") == (0, [], "macOS updates")
    assert up["pending"]("brew check", "openssl@3\ntailscale\n==> Auto-updated Homebrew!\n") == (2, [], "brew packages")
    assert up["pending"]("apps check", "Name  Id  Version  Available\n...\n8 upgrades available.\n") == (8, [], "winget apps")
    assert up["pending"]("windows update check", "ComputerName Status KB Size Title\nNUC ------- KB5127936 90MB 2026-10 Preview\n") == (1, [], "Windows updates")


def test_sudo_rule(up):
    assert up["with_sudo"]("apt-get update", True, interactive = False) == "sudo -n apt-get update"
    assert up["with_sudo"]("apt-get update", True, interactive = True) == "sudo apt-get update"
    assert up["with_sudo"]("brew upgrade", False, interactive = False) == "brew upgrade"
    assert up["truthy"]("true") and up["truthy"]("1") and not up["truthy"]("no") and not up["truthy"](None)


def release_task(up, monkeypatch, answers, ran):
    """A task whose commands are answered from a table (the first key found in the line), nothing run."""
    import types
    monkeypatch.setattr(up["os"], "geteuid", lambda: 1000, raising=False)
    # an Ubuntu that is not Jetson Linux, wherever the tests run (on a Jetson the real /etc/nv_tegra_release is there)
    monkeypatch.setitem(up, "JETSON_RELEASE_FILE", "/nonexistent/cmeta-test/nv_tegra_release")

    def run(line, **kw):
        ran.append(line)
        for key, answer in answers.items():
            if key in line:
                return {"returncode": answer[0], "stdout": answer[1], "stderr": ""}
        return {"returncode": 0, "stdout": "", "stderr": ""}

    task = up["CTask"].__new__(up["CTask"])
    task.cm = types.SimpleNamespace(utils = types.SimpleNamespace(sys = types.SimpleNamespace(run = run)))
    task.logger = None
    ctx = {"control": {"con": False, "quiet": True},
           "tasks": {"global": {"host": {"os": {"uname": "linux"}, "os_extra": {"id": "ubuntu", "package_manager": "apt-get"}}}}}
    return task, ctx


def test_release_plan(up):
    """--release on Ubuntu: this release up to date (dist-upgrade), a due reboot first, the upgrader and its Prompt,
    the offer, do-release-upgrade detached and followed, the file mounts back, the release after, the reboot probe."""
    steps, why = up["plan_release"]({"id": "ubuntu", "package_manager": "apt-get"})
    assert why is None
    assert names(steps) == ["release before", "update", "mounts aside", "dkms?", "configure", "upgrade", "reboot first?", "upgrader",
                            "prompt", "release?", "release upgrade", "mounts back", "dkms why?", "release after", "reboot?"]
    assert cmd_of(steps, "upgrade").endswith(" dist-upgrade")
    assert cmd_of(steps, "prompt") == "sed -i 's/^Prompt=.*/Prompt=lts/' /etc/update-manager/release-upgrades"
    assert cmd_of(steps, "release?") == "do-release-upgrade -c"
    run = cmd_of(steps, "release upgrade")
    assert run.startswith("sh -c ") and "setsid nohup" in run and "DistUpgradeViewNonInteractive" in run
    assert "/run/cmeta-upgrade-os-release" in run and "following it" in run
    kinds = {s[0]: s[3] for s in steps}
    assert kinds["mounts back"] == "restore" and kinds["reboot first?"] == "reboot-first?" and kinds["release?"] == "release?"
    sudo = {s[0]: s[2] for s in steps}
    assert sudo["release upgrade"] and sudo["prompt"] and not sudo["release?"] and not sudo["release before"]

    steps, _ = up["plan_release"]({"id": "ubuntu", "package_manager": "apt"}, "normal", root = True)
    assert "Prompt=normal" in cmd_of(steps, "prompt") and all(s[2] is False for s in steps)

    assert up["plan_release"]({"id": "debian", "package_manager": "apt-get"})[1].startswith("--release: Ubuntu only")
    assert up["plan_release"]({"id": "fedora", "package_manager": "dnf"})[0] == []
    assert "lts (the next LTS" in up["plan_release"]({"id": "ubuntu", "package_manager": "apt-get"}, "devel")[1]


def test_the_release_script_runs_in_sh(up):
    """The detached run in plain sh: it starts do-release-upgrade (a stand-in here) in a session of its own, waits for
    it, gives its exit code; a second run while one runs follows it instead of starting another."""
    import os, shutil, subprocess, tempfile, pathlib
    if os.name == "nt" or not shutil.which("sh") or not shutil.which("setsid"):
        pytest.skip("a POSIX sh with setsid")
    script = up["RELEASE_RUN"].replace("sleep 30", "sleep 1")
    with tempfile.TemporaryDirectory() as d:
        fake = pathlib.Path(d) / "do-release-upgrade"
        fake.write_text("#!/bin/sh\necho upgrading; sleep 2; echo done; exit 7\n")
        fake.chmod(0o755)
        env = {"PATH": f"{d}:/usr/bin:/bin"}
        p = subprocess.run(["sh", "-c", script.format(log = f"{d}/log", state = f"{d}/state")], capture_output = True,
                           text = True, env = env, timeout = 60)
        assert p.returncode == 7 and "do-release-upgrade runs" in p.stdout and "done" in p.stdout
        assert not os.path.exists(f"{d}/state.pid")


def test_release_reboot_first(up, monkeypatch):
    """A reboot due after this release's own upgrade: do-release-upgrade would refuse - the steps stop there, the file
    mounts go back, the result says so; with --reboot the host reboots."""
    ran = []
    task, ctx = release_task(up, monkeypatch, {"test -f /var/run/reboot-required": (0, ""),
                                               "/etc/os-release": (0, "Ubuntu 24.04.3 LTS\n")}, ran)
    r = task.run(ctx, release = True)
    assert r["return"] == 0 and r["reboot_first"] is True and "run the same command again" in r["next"]
    assert [s["name"] for s in r["steps"]] == ["release before", "update", "mounts aside", "dkms?", "configure", "upgrade",
                                              "reboot first?", "mounts back"]
    assert r["release_done"] is False
    assert r["release_before"] == "Ubuntu 24.04.3 LTS" and not any("do-release-upgrade" in x for x in ran)
    assert "rebooting" not in r

    ran.clear()
    r = task.run(ctx, release = "true", reboot = True)
    assert r["rebooting"] is True and ran[-1] == "sudo -n shutdown -r now"


def test_release_none_offered_and_done(up, monkeypatch):
    """No new release offered: nothing upgraded, said, not a failure. Offered: upgraded, the release after read, the
    reboot the upgrade asks for done with --reboot."""
    ran = []
    answers = {"test -f /var/run/reboot-required": (1, ""), "do-release-upgrade -c": (1, "Checking for a new Ubuntu release\nNo new release found.\n"),
               "/etc/os-release": (0, "Ubuntu 24.04.3 LTS\n")}
    task, ctx = release_task(up, monkeypatch, answers, ran)
    r = task.run(ctx, release = True)
    assert r["return"] == 0 and r["release_offered"] is None and "release_after" not in r
    assert not any("setsid" in x for x in ran) and ran[-2].endswith(" back")
    # the reboot probe still runs: this run's own update may have installed a new kernel
    assert ran[-1] == "test -f /var/run/reboot-required" and r["reboot_required"] is False
    answers["test -f /var/run/reboot-required"] = (0, "")
    r = task.run(ctx, release = True)
    assert r["return"] == 0 and r["reboot_first"] is True      # due before the release check: reboot first, as before
    assert ran.count("test -f /var/run/reboot-required") == 3    # the reboot probe is not asked again after "reboot first"

    ran.clear()
    state = {"upgraded": False}

    def after(line, **kw):
        ran.append(line)
        if "setsid" in line:
            state["upgraded"] = True
            return {"returncode": 0, "stdout": "", "stderr": ""}
        if "do-release-upgrade -c" in line:
            return {"returncode": 0, "stdout": "New release '26.04.1 LTS' available.\nRun 'do-release-upgrade' to upgrade to it.\n", "stderr": ""}
        if "/etc/os-release" in line:
            return {"returncode": 0, "stdout": "Ubuntu 26.04.1 LTS\n" if state["upgraded"] else "Ubuntu 24.04.3 LTS\n", "stderr": ""}
        if "reboot-required" in line:
            return {"returncode": 0 if state["upgraded"] else 1, "stdout": "", "stderr": ""}
        return {"returncode": 0, "stdout": "", "stderr": ""}

    task.cm.utils.sys.run = after
    r = task.run(ctx, release = "lts", reboot = True)
    assert r["return"] == 0 and r["release_offered"] == "26.04.1 LTS"
    assert r["release_before"] == "Ubuntu 24.04.3 LTS" and r["release_after"] == "Ubuntu 26.04.1 LTS"
    assert r["reboot_required"] is True and r["rebooting"] is True and ran[-1] == "sudo -n shutdown -r now"
    assert any(x.startswith("sudo -n sh -c ") and "setsid" in x for x in ran)
    assert r["release_done"] is True and not any("dkms status" in x for x in ran[ran.index(next(x for x in ran if "setsid" in x)):])


def test_release_refused(up, monkeypatch):
    ran = []
    task, ctx = release_task(up, monkeypatch, {}, ran)
    r = task.run(ctx, release = True, check = True)
    assert r["return"] == 1 and "not with --check" in r["error"]
    ctx["tasks"]["global"]["host"]["os_extra"] = {"id": "rhel", "package_manager": "dnf"}
    r = task.run(ctx, release = True)
    assert r["return"] == 1 and "Ubuntu only" in r["error"] and ran == []
    r = task.run(ctx, release = "no")             # --release=no: the usual upgrade
    assert r["return"] == 0 and "release_offered" not in r and any("dnf" in x for x in ran)
    ctx["tasks"]["global"]["host"]["os"]["uname"] = "darwin"
    r = task.run(ctx, release = True)
    assert r["return"] == 1 and "not darwin" in r["error"]



def test_old_kernels_only_when_asked(up):
    """--old_kernels (apt): the step "old kernels" after the file mounts are aside and before "configure", in the plain
    plan and in the plan of --release (ahead of "release?"); never by default, never for another package manager."""
    import shlex
    plain = names(up["plan"]("linux", {"id": "ubuntu", "package_manager": "apt-get"}))
    assert "old kernels" not in plain
    assert "old kernels" not in names(up["plan_release"]({"id": "ubuntu", "package_manager": "apt-get"})[0])

    steps = up["plan"]("linux", {"id": "ubuntu", "package_manager": "apt-get"}, old_kernels = True)
    assert names(steps) == ["update", "mounts aside", "dkms?", "old kernels", "configure", "upgrade", "kept back?", "mounts back",
                            "dkms why?", "reboot?"]
    step = next(s for s in steps if s[0] == "old kernels")
    assert step[1] == "sh -c " + shlex.quote(up["OLD_KERNELS"]) and step[2] is True and step[3] == "system"
    assert names(up["plan"]("linux", {"package_manager": "apt"}, old_kernels = True, root = True))[3] == "old kernels"
    assert "old kernels" not in names(up["plan"]("linux", {"package_manager": "dnf"}, old_kernels = True))
    assert names(up["plan"]("linux", {"package_manager": "apt-get"}, check = True, old_kernels = True)) == ["update", "check"]

    steps, why = up["plan_release"]({"id": "ubuntu", "package_manager": "apt-get"}, old_kernels = True)
    assert why is None
    assert names(steps)[:7] == ["release before", "update", "mounts aside", "dkms?", "old kernels", "configure", "upgrade"]
    assert names(steps).index("old kernels") < names(steps).index("release?")


def test_old_kernels_refused_where_it_cannot_be_done(up, monkeypatch):
    ran = []
    task, ctx = release_task(up, monkeypatch, {}, ran)
    r = task.run(ctx, old_kernels = True, check = True)
    assert r["return"] == 1 and "not with --check" in r["error"]
    r = task.run(ctx, old_kernels = True, system = "no")
    assert r["return"] == 1 and "--system=no" in r["error"]
    ctx["tasks"]["global"]["host"]["os_extra"] = {"id": "fedora", "package_manager": "dnf"}
    r = task.run(ctx, old_kernels = "yes")
    assert r["return"] == 1 and "apt only" in r["error"] and "fedora (dnf)" in r["error"] and ran == []

    # asked on Ubuntu: the step runs between the file mounts and "configure"
    ctx["tasks"]["global"]["host"]["os_extra"] = {"id": "ubuntu", "package_manager": "apt-get"}
    r = task.run(ctx, old_kernels = "true")
    assert r["return"] == 0
    assert [s["name"] for s in r["steps"]][:5] == ["update", "mounts aside", "dkms?", "old kernels", "configure"]
    assert r["steps"][3]["cmd"].startswith("sudo -n sh -c ")


# Stand-ins for the commands the script asks (made-up kernels): what dpkg has installed, what apt can still download
OLD_KERNELS_FAKES = {
    "uname": "#!/bin/sh\necho 7.7.0-20-generic\n",
    "dpkg-query": """#!/bin/sh
for a in "$@"; do last="$a"; done
if [ "$last" = 'linux-*' ]; then
  printf '%s\\n' 'ii  linux-image-7.7.0-20-generic' 'ii  linux-headers-7.7.0-20' 'ii  linux-headers-7.7.0-20-generic' \\
    'ii  linux-image-6.6.0-10-generic' 'ii  linux-headers-6.6.0-10' 'ii  linux-headers-6.6.0-10-generic' \\
    'ii  linux-modules-6.6.0-10-generic' 'ii  linux-image-6.6.0-9-generic' 'rc  linux-image-6.5.0-1-generic' \\
    'ii  linux-image-generic' 'ii  linux-firmware'
elif [ -z "$NOT_PACKAGED" ]; then
  echo 'ii '
fi
""",
    "apt-cache": """#!/bin/sh
echo "$2:"; echo "  Installed: 1.0"; echo "  Version table:"; echo " *** 1.0 100"
case "$2" in *-6.6.0-10*) [ -n "$ALL_THERE" ] && echo "        500 http://archive.example.org/ubuntu next/main amd64 Packages";;
                *) echo "        500 http://archive.example.org/ubuntu next/main amd64 Packages";; esac
echo "        100 /var/lib/dpkg/status"
""",
    "apt-get": "#!/bin/sh\necho \"$DEBIAN_FRONTEND $*\" >> \"$PURGED\"\n",
}


def test_the_old_kernels_script_runs_in_sh(up):
    """The script in plain sh with stand-ins: it purges only what apt can no longer download and never the running
    kernel's packages; nothing when the running kernel is no package, or when every kernel can still be downloaded."""
    import os, shutil, subprocess, tempfile, pathlib
    if os.name == "nt" or not shutil.which("sh") or not shutil.which("awk") or not shutil.which("grep"):
        pytest.skip("a POSIX sh with awk and grep")
    with tempfile.TemporaryDirectory() as d:
        for name, text in OLD_KERNELS_FAKES.items():
            fake = pathlib.Path(d) / name
            fake.write_text(text)
            fake.chmod(0o755)
        purged = pathlib.Path(d) / "purged"

        def go(**extra):
            env = {"PATH": f"{d}:/usr/bin:/bin", "PURGED": str(purged), **extra}
            return subprocess.run(["sh", "-c", up["OLD_KERNELS"]], capture_output = True, text = True, env = env, timeout = 60)

        p = go()
        assert p.returncode == 0, p.stderr
        assert purged.read_text().split() == ["noninteractive", "purge", "-y", "linux-image-6.6.0-10-generic", "linux-headers-6.6.0-10",
                                              "linux-headers-6.6.0-10-generic", "linux-modules-6.6.0-10-generic"]
        assert "never the running kernel's (7.7.0-20-generic)" in p.stdout

        purged.unlink()
        p = go(NOT_PACKAGED = "1")
        assert p.returncode == 0 and "no kernel removed" in p.stdout and not purged.exists()
        p = go(ALL_THERE = "1")
        assert p.returncode == 0 and "no kernel to remove" in p.stdout and not purged.exists()


# What DKMS_PROBE prints (made-up module, packages and kernels): one module installed for the running kernel only, a
# second kernel's headers there, another module only added; both forms of "dkms status"
DKMS_SEEN = """@@STATUS exampledrv/1.2.3-4, 7.7.0-20-generic, x86_64: installed
@@STATUS otherdrv, 0.9, 7.7.0-20-generic, x86_64: installed (WARNING! Diff between built and installed module!)
@@STATUS otherdrv, 0.9, 7.7.0-21-generic, x86_64: built
@@STATUS handmade/2.0: added
@@SRC exampledrv-1.2.3-4 exampledrv-dkms
@@SRC otherdrv-0.9 otherdrv-dkms
@@SRC handmade-2.0 
@@SRC linux-headers-7.7.0-21 linux-headers-7.7.0-21
@@HEADERS 7.7.0-20-generic
@@HEADERS 7.7.0-21-generic
@@RUNNING 7.7.0-20-generic
@@MAKELOG /var/lib/dkms/exampledrv/1.2.3-4/build/make.log
@@ERROR example.c:10:2: error: implicit declaration of function 'old_call'
"""


def test_what_dkms_has(up):
    """The probe's lines read: per module its version, package, the kernels it is installed / built for, and the kernels
    with headers it is missing on; the last build's log and errors. Nothing from a folder DKMS does not list."""
    found = up["dkms_modules"](DKMS_SEEN)
    mods = {m["module"]: m for m in found["modules"]}
    assert set(mods) == {"exampledrv", "otherdrv", "handmade"}
    assert mods["exampledrv"]["version"] == "1.2.3-4" and mods["exampledrv"]["package"] == "exampledrv-dkms"
    assert mods["exampledrv"]["installed"] == ["7.7.0-20-generic"] and mods["exampledrv"]["missing"] == ["7.7.0-21-generic"]
    assert mods["otherdrv"]["installed"] == ["7.7.0-20-generic"] and mods["otherdrv"]["built"] == ["7.7.0-21-generic"]
    assert mods["handmade"]["package"] == "" and mods["handmade"]["installed"] == []
    assert found["headers"] == ["7.7.0-20-generic", "7.7.0-21-generic"] and found["running"] == "7.7.0-20-generic"
    assert found["make_log"].endswith("/exampledrv/1.2.3-4/build/make.log") and "implicit declaration" in found["errors"][0]
    assert up["dkms_modules"]("") == {"modules": [], "headers": [], "running": "", "make_log": "", "errors": []}

    before = up["dkms_said"](found)
    assert len(before) == 1 and "--remove_dkms" in before[0] and "exampledrv 1.2.3-4 (package exampledrv-dkms)" in before[0]
    after = up["dkms_said"](found, failed = True)
    assert any("exampledrv 1.2.3-4 (package exampledrv-dkms) is not installed for the kernel(s) 7.7.0-21-generic" in x for x in after)
    assert any(x.startswith("upgrade-os: the last DKMS build log: /var/lib/dkms/exampledrv/") for x in after)
    assert after[-1].startswith("upgrade-os: next: run again with --remove_dkms (exampledrv-dkms otherdrv-dkms removed first)")
    assert up["dkms_said"]({"modules": []}) == [] and up["dkms_said"](None, failed = True) == []


def test_remove_dkms_only_when_asked(up):
    """--remove_dkms (apt): the step "remove dkms" after the probe, before "old kernels" and "configure", in both plans;
    never by default, never for another package manager or a check."""
    import shlex
    assert "remove dkms" not in names(up["plan"]("linux", {"package_manager": "apt-get"}))
    steps = up["plan"]("linux", {"package_manager": "apt-get"}, remove_dkms = True, old_kernels = True)
    assert names(steps)[:6] == ["update", "mounts aside", "dkms?", "remove dkms", "old kernels", "configure"]
    step = next(s for s in steps if s[0] == "remove dkms")
    assert step[1] == "sh -c " + shlex.quote(up["REMOVE_DKMS"]) and step[2] is True and step[3] == "dkms-remove"
    assert "remove dkms" not in names(up["plan"]("linux", {"package_manager": "dnf"}, remove_dkms = True))
    assert names(up["plan"]("linux", {"package_manager": "apt-get"}, check = True, remove_dkms = True)) == ["update", "check"]
    steps, why = up["plan_release"]({"id": "ubuntu", "package_manager": "apt-get"}, remove_dkms = True)
    assert why is None and names(steps)[3:6] == ["dkms?", "remove dkms", "configure"]


def test_remove_dkms_refused_where_it_cannot_be_done(up, monkeypatch):
    ran = []
    task, ctx = release_task(up, monkeypatch, {}, ran)
    r = task.run(ctx, remove_dkms = True, check = True)
    assert r["return"] == 1 and "--remove_dkms: not with --check" in r["error"]
    r = task.run(ctx, remove_dkms = True, system = "no")
    assert r["return"] == 1 and "--system=no" in r["error"]
    ctx["tasks"]["global"]["host"]["os_extra"] = {"id": "fedora", "package_manager": "dnf"}
    r = task.run(ctx, remove_dkms = "yes")
    assert r["return"] == 1 and "apt only" in r["error"] and ran == []


def test_a_dkms_build_that_stops_the_upgrade(up, monkeypatch):
    """2026-12-11: a module that does not build for the new kernel fails that kernel's package and the upgrade. The
    probe says the modules before; after the failure the diagnosis names the module, the kernel and the way on, in the
    result and its error; with --remove_dkms the packages go first and the upgrade passes."""
    ran = []
    answers = {"dkms status": (0, DKMS_SEEN), "Dpkg::Options": (100, ""), "/etc/os-release": (0, "Ubuntu 24.04.3 LTS\n"),
               "test -f /var/run/reboot-required": (1, "")}
    task, ctx = release_task(up, monkeypatch, answers, ran)
    r = task.run(ctx, release = True)
    assert r["return"] == 1 and [m["module"] for m in r["dkms"]] == ["exampledrv", "otherdrv", "handmade"]
    assert [s["name"] for s in r["steps"]][-2:] == ["mounts back", "dkms why?"]
    assert {m["module"] for m in r["dkms_missing"]} == {"exampledrv", "otherdrv", "handmade"}
    assert "DKMS: exampledrv not installed for 7.7.0-21-generic" in r["error"] and "(--remove_dkms)" in r["error"]
    assert r["next"].startswith("run again with --remove_dkms") and r["release_done"] is False
    assert not any("do-release-upgrade" in x for x in ran)

    # the packages removed first: what went is read from the step's own line; the upgrade then passes
    ran.clear()
    answers["Dpkg::Options"] = (0, "")
    answers["apt-get remove"] = (0, "upgrade-os: the packages of DKMS modules go before the upgrade\n@@REMOVED exampledrv-dkms otherdrv-dkms\n")
    answers["do-release-upgrade -c"] = (1, "No new release found.\n")
    r = task.run(ctx, release = True, remove_dkms = True)
    assert r["return"] == 0 and r["dkms_removed"] == ["exampledrv-dkms", "otherdrv-dkms"] and "dkms_missing" not in r
    removal = next(x for x in ran if "apt-get remove" in x)
    assert removal.startswith("sudo -n sh -c ") and ran.index(removal) < next(i for i, x in enumerate(ran) if "dpkg --configure" in x)

    # the removal failing stops the run like any system step
    answers["apt-get remove"] = (100, "")
    r = task.run(ctx, release = True, remove_dkms = True)
    assert r["return"] == 1 and "remove dkms failed" in r["error"]


def test_a_release_upgrade_that_changed_nothing_fails(up, monkeypatch):
    """do-release-upgrade can end with 0 and leave the release as it was: that is a failure, said with its log."""
    ran = []
    answers = {"test -f /var/run/reboot-required": (1, ""), "/etc/os-release": (0, "Ubuntu 24.04.3 LTS\n"),
               "do-release-upgrade -c": (0, "New release '26.04.1 LTS' available.\n")}
    task, ctx = release_task(up, monkeypatch, answers, ran)
    r = task.run(ctx, release = True)
    assert r["return"] == 1 and "release upgrade failed" in r["error"] and r["release_done"] is False
    assert "still Ubuntu 24.04.3 LTS" in r["next"] and up["RELEASE_LOG"] in r["next"]


def test_the_dkms_scripts_run_in_sh(up):
    """The probe and the removal in plain sh with stand-ins (made-up module): the probe prints its tags and never fails;
    the removal removes only what a package owns, says it, records it, and says when there is nothing."""
    import os, shutil, subprocess, tempfile, pathlib
    if os.name == "nt" or not shutil.which("sh") or not shutil.which("sed") or not shutil.which("grep"):
        pytest.skip("a POSIX sh with sed and grep")
    with tempfile.TemporaryDirectory() as d:
        fakes = {"dkms": "#!/bin/sh\necho 'exampledrv/1.2.3, 7.7.0-20-generic, x86_64: installed'\n",
                 "uname": "#!/bin/sh\necho 7.7.0-20-generic\n",
                 "dpkg": "#!/bin/sh\ncase \"$2\" in *exampledrv*) echo \"exampledrv-dkms: $2\";; *) exit 1;; esac\n",
                 "apt-get": "#!/bin/sh\necho \"$*\" >> \"$REMOVED_LOG\"\n"}
        for name, text in fakes.items():
            fake = pathlib.Path(d) / name
            fake.write_text(text)
            fake.chmod(0o755)
        env = {"PATH": f"{d}:/usr/bin:/bin", "REMOVED_LOG": f"{d}/apt.log"}
        p = subprocess.run(["sh", "-c", up["DKMS_PROBE"]], capture_output = True, text = True, env = env, timeout = 60)
        assert p.returncode == 0 and "@@STATUS exampledrv/1.2.3" in p.stdout and "@@RUNNING 7.7.0-20-generic" in p.stdout

        # the removal reads /usr/src and writes its record on the host: here both moved into the test folder
        src = pathlib.Path(d) / "src"
        (src / "exampledrv-1.2.3").mkdir(parents = True)
        (src / "exampledrv-1.2.3" / "dkms.conf").write_text("PACKAGE_NAME=exampledrv\n")
        (src / "handmade-2.0").mkdir()
        (src / "handmade-2.0" / "dkms.conf").write_text("PACKAGE_NAME=handmade\n")
        record = pathlib.Path(d) / "state" / "dkms-removed"
        script = up["REMOVE_DKMS"].replace("/usr/src/", f"{src}/").replace(up["REMOVED_DKMS"], str(record)) \
                                  .replace(os.path.dirname(up["REMOVED_DKMS"]), str(record.parent))
        p = subprocess.run(["sh", "-c", script], capture_output = True, text = True, env = env, timeout = 60)
        assert p.returncode == 0, p.stderr
        assert "@@REMOVED exampledrv-dkms" in p.stdout and "handmade-2.0 is no package - left" in p.stdout
        assert pathlib.Path(env["REMOVED_LOG"]).read_text().split() == ["remove", "-y", "exampledrv-dkms"]
        assert record.read_text().strip().endswith(" exampledrv-dkms")

        shutil.rmtree(src / "exampledrv-1.2.3")
        p = subprocess.run(["sh", "-c", script], capture_output = True, text = True, env = env, timeout = 60)
        assert p.returncode == 0 and "no package of a DKMS module to remove" in p.stdout


def test_the_state_line(up, monkeypatch):
    """A run in a terminal ends with one JSON line that says where it left the host - what cx host upgrade --complete
    reads on the other machine."""
    import json
    line = up["state_line"]({"release_before": "Ubuntu 24.04.3 LTS", "reboot_first": True, "kept_back": ["a", "b"],
                             "dkms_missing": [{"module": "exampledrv"}], "steps": []}, [])
    assert line.startswith(up["STATE_PREFIX"])
    state = json.loads(line[len(up["STATE_PREFIX"]):])
    assert state["return"] == 0 and state["reboot_first"] is True and state["kept_back"] == 2 and state["dkms_missing"] == ["exampledrv"]
    assert state["kernel"] and "steps" not in state
    assert json.loads(up["state_line"]({}, ["upgrade"])[len(up["STATE_PREFIX"]):])["failed"] == ["upgrade"]

    printed = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: printed.append(" ".join(str(x) for x in a)))
    ran = []
    task, ctx = release_task(up, monkeypatch, {"test -f /var/run/reboot-required": (0, ""), "/etc/os-release": (0, "Ubuntu 24.04.3 LTS\n")}, ran)
    ctx["control"]["con"] = True
    task.run(ctx, release = True)
    assert printed[-1].startswith(up["STATE_PREFIX"]) and '"reboot_first": true' in printed[-1]


def host_class():
    import importlib.util
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("host_upgrade_complete_test", root / "category" / "host" / "api" / "v1.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return next(v for v in vars(module).values() if isinstance(v, type) and hasattr(v, "_upgrade_os_complete"))


def test_host_upgrade_passes_the_os_words_on():
    cmd = host_class()._upgrade_os_cmd
    assert cmd(True, False, False, False, release = True) == "cx task run upgrade-os -q --release"
    assert cmd(True, False, False, False, release = "normal", old_kernels = True, remove_dkms = True) == \
        "cx task run upgrade-os -q --release=normal --old_kernels --remove_dkms"
    assert cmd(False, True, False, False, release = True, remove_dkms = True) == "cx task run upgrade-os -q --system- --apps- --firmware"
    assert cmd(True, False, False) == "cx task run upgrade-os -q"          # as before


def test_what_complete_does_after_a_run():
    """--complete decides from each run's state line: done when no reboot is asked (kept-back packages never ask for
    another run), a reboot when one is asked, a stop after a failed run, a run without a state line, or a reboot that
    changed nothing."""
    nxt = host_class()._upgrade_os_next
    first = {"return": 0, "failed": [], "kernel": "7.7.0-20-generic", "release_before": "Ubuntu 24.04.3 LTS", "reboot_first": True}
    assert nxt(first, None)[0] == "reboot"
    assert nxt(dict(first, reboot_first = False, kept_back = 3), None) == ("done", "no reboot asked - Ubuntu 24.04.3 LTS; 3 package(s) kept back")
    assert nxt(None, None)[0] == "stop" and "update cmeta-aops on the host" in nxt(None, None)[1]
    assert nxt(dict(first, failed = ["upgrade"], **{"return": 1}), None)[0] == "stop"
    same = nxt(dict(first), first)
    assert same[0] == "stop" and same[1].startswith("no progress")
    # the reboot booted the new kernel: progress, even when a reboot is asked again
    assert nxt(dict(first, kernel = "7.7.0-21-generic"), first)[0] == "reboot"
    # the release changed: progress
    assert nxt(dict(first, reboot_first = False, reboot_required = True, release_after = "Ubuntu 26.04.1 LTS"), first)[0] == "reboot"


def test_complete_runs_until_done_and_never_loops(monkeypatch):
    """A fake host answers the runs of upgrade-os in turn: the release takes three runs with two reboots; a reboot that
    changes nothing stops it; so does a failed run; --rounds bounds it; nothing runs after a stop."""
    import json
    cls = host_class()
    host = cls.__new__(cls)

    def line(**state):
        base = {"return": 0, "failed": [], "kernel": "7.7.0-20-generic", "release_before": "Ubuntu 24.04.3 LTS"}
        base.update(state)
        return "upgrade-os: ubuntu (apt-get): ...\nupgrade-os state: " + json.dumps(base) + "\n"

    def drive(answers, rounds = 5):
        calls = {"runs": 0, "restarts": 0}
        host._cmd_run = lambda ctx, h, cmd: {"return": 0, "cmd": cmd}

        def run_local(cmd, **kw):
            rc, out = answers[calls["runs"]]
            calls["runs"] += 1
            return {"returncode": rc, "stdout": out, "stderr": ""}
        host._run_local = run_local

        def restart(ctx, arg1 = None, yes = False, timeout = 600):
            calls["restarts"] += 1
            return {"return": 0, "result": "restarted"}
        host.restart_ = restart
        ok, note = host._upgrade_os_complete({}, {"alias": "test-node"}, "cx task run upgrade-os -q --release", rounds, True, 600, False, False)
        return ok, note, calls

    release = [(0, line(reboot_first = True)),
               (0, line(kernel = "7.7.0-21-generic", release_after = "Ubuntu 26.04.1 LTS", release_done = True, reboot_required = True)),
               (0, line(kernel = "8.0.0-5-generic", release_before = "Ubuntu 26.04.1 LTS"))]
    ok, note, calls = drive(release)
    assert ok and note.startswith("complete after 3 run(s)") and calls == {"runs": 3, "restarts": 2}

    # the reboot changed nothing: stopped after the second run, no third reboot
    ok, note, calls = drive([(0, line(reboot_first = True)), (0, line(reboot_first = True)), (0, line())])
    assert not ok and "no progress" in note and calls == {"runs": 2, "restarts": 1}

    # a failed run is never tried again
    ok, note, calls = drive([(1, line(failed = ["upgrade"], **{"return": 1}))])
    assert not ok and "upgrade-os failed: upgrade" in note and calls == {"runs": 1, "restarts": 0}
    ok, note, calls = drive([(255, "ssh: connection closed\n")])
    assert not ok and "exit code 255" in note and calls == {"runs": 1, "restarts": 0}

    # an upgrade-os from before --complete prints no state: stopped, said
    ok, note, calls = drive([(0, "upgrade-os: ubuntu (apt-get): update, upgrade ok; a reboot is required\n")])
    assert not ok and "update cmeta-aops on the host" in note and calls["restarts"] == 0

    # --rounds: at most that many runs
    ok, note, calls = drive(release, rounds = 2)
    assert not ok and note.startswith("not complete after 2 run(s)") and calls == {"runs": 2, "restarts": 1}


# ---------------------------------------------------------------------------------------------------------------------
# --release on Jetson Linux: NVIDIA's apt server, never do-release-upgrade (as on a Jetson Nano with R32.5.1, 2026-12-25)

NANO_RELEASE = "# R32 (release), REVISION: 5.1, GCID: 27362550, BOARD: t210ref, EABI: aarch64, DATE: Wed May 19 18:07:59 UTC 2021\n"
NANO_SOURCE = ("deb https://repo.download.nvidia.com/jetson/common r32.5 main\n"
               "deb https://repo.download.nvidia.com/jetson/t210 r32.5 main\n")


def jetson_files(up, monkeypatch, tmp_path, release = NANO_RELEASE, source = NANO_SOURCE):
    (tmp_path / "nv_tegra_release").write_text(release)
    if source is not None:
        (tmp_path / "nvidia-l4t-apt-source.list").write_text(source)
    monkeypatch.setitem(up, "JETSON_RELEASE_FILE", str(tmp_path / "nv_tegra_release"))
    monkeypatch.setitem(up, "JETSON_SOURCE", str(tmp_path / "nvidia-l4t-apt-source.list"))


def test_jetson_linux_is_read_from_its_release_file(up, monkeypatch, tmp_path):
    assert up["jetson_linux"](str(tmp_path / "none")) is None                       # not a Jetson
    jetson_files(up, monkeypatch, tmp_path)
    assert up["jetson_linux"]() == {"release": "32.5.1", "major": 32, "minor": 5, "key": (32, 5, 1), "branch": "r32.5"}
    jetson_files(up, monkeypatch, tmp_path, source = "deb https://repo.download.nvidia.com/jetson/common r32.7 main\n")
    assert up["jetson_linux"]()["branch"] == "r32.7"                                 # what apt follows, a run cut short
    (tmp_path / "nvidia-l4t-apt-source.list").unlink()
    assert up["jetson_linux"]()["branch"] == "r32.5"                                 # no apt source: from the release
    jetson_files(up, monkeypatch, tmp_path, release = "something else\n")
    assert up["jetson_linux"]() is None


def test_the_newest_release_of_the_major_is_asked_of_nvidia_one_by_one(up):
    asked = []

    def exists(branch):
        asked.append(branch)
        return branch in ("r32.6", "r32.7")

    nano = {"release": "32.5.1", "major": 32, "minor": 5, "branch": "r32.5"}
    assert up["jetson_target"](nano, exists) == "r32.7" and asked == ["r32.6", "r32.7", "r32.8"]
    assert up["jetson_target"](dict(nano, release = "32.7.6", minor = 7, branch = "r32.7"), exists) is None
    # the apt source names r32.7 already, the release is still 32.5: that upgrade is finished
    assert up["jetson_target"](dict(nano, branch = "r32.7"), exists) == "r32.7"

    def down(branch):
        raise OSError("no network")

    with pytest.raises(OSError):
        up["jetson_target"](nano, down)


def test_the_plan_on_jetson_linux_never_uses_do_release_upgrade(up, monkeypatch):
    monkeypatch.setitem(up, "JETSON_UPGRADE", "/home/u/CMETA/repos/aops/task/upgrade-os/jetson-upgrade.sh")   # as on the board
    nano = {"release": "32.5.1", "major": 32, "minor": 5, "branch": "r32.5", "target": "r32.7"}
    steps, why = up["plan_release_jetson"]({"id": "ubuntu", "package_manager": "apt-get"}, nano)
    assert why is None
    assert names(steps) == ["release before", "configure", "release upgrade", "release after", "reboot?"]
    assert not any("do-release-upgrade" in s[1] or "release-upgrades" in s[1] for s in steps)    # nor its Prompt
    run = cmd_of(steps, "release upgrade")
    assert run.startswith("sh -c ") and "jetson-upgrade.sh r32.7" in run and "setsid nohup" in run
    assert [s[2] for s in steps] == [False, True, True, False, False]
    assert "nv_tegra_release" in cmd_of(steps, "release before")
    assert up["plan_release_jetson"]({"id": "ubuntu", "package_manager": "dnf"}, nano)[0] == []
    monkeypatch.setitem(up, "JETSON_UPGRADE", "/home/u/my folder/jetson-upgrade.sh")      # the detached sh -c '...' cannot take it
    assert "cannot take" in up["plan_release_jetson"]({"id": "ubuntu", "package_manager": "apt-get"}, nano)[1]


def test_release_on_jetson_linux_follows_nvidia(up, monkeypatch, tmp_path):
    ran = []
    state = {"upgraded": False}
    task, ctx = release_task(up, monkeypatch, {}, ran)
    jetson_files(up, monkeypatch, tmp_path)                 # after release_task, which says "not a Jetson"
    monkeypatch.setitem(up, "JETSON_UPGRADE", "/home/u/CMETA/repos/aops/task/upgrade-os/jetson-upgrade.sh")
    monkeypatch.setitem(up, "nvidia_branch_exists", lambda branch: branch in ("r32.6", "r32.7"))

    def run(line, **kw):
        ran.append(line)
        if "setsid" in line:
            state["upgraded"] = True
        if "nv_tegra_release" in line:
            return {"returncode": 0, "stdout": "Jetson Linux R32.7.6\n" if state["upgraded"] else "Jetson Linux R32.5.1\n", "stderr": ""}
        if "reboot-required" in line:
            return {"returncode": 1, "stdout": "", "stderr": ""}       # NVIDIA's packages do not say it: the release does
        return {"returncode": 0, "stdout": "", "stderr": ""}

    task.cm.utils.sys.run = run
    r = task.run(ctx, release = True)
    assert r["return"] == 0 and r["release_offered"] == "r32.7" and r["jetson_linux"]["branch"] == "r32.5"
    assert r["release_before"] == "Jetson Linux R32.5.1" and r["release_after"] == "Jetson Linux R32.7.6"
    assert r["release_done"] is True and r["reboot_required"] is True
    assert not any("do-release-upgrade" in x for x in ran) and any(x.startswith("sudo -n sh -c ") and "jetson-upgrade.sh r32.7" in x for x in ran)

    # the newest already: nothing runs, not a failure
    jetson_files(up, monkeypatch, tmp_path, release = NANO_RELEASE.replace("REVISION: 5.1", "REVISION: 7.6"),
                 source = NANO_SOURCE.replace("r32.5", "r32.7"))
    ran.clear()
    r = task.run(ctx, release = True)
    assert r["return"] == 0 and r["release_offered"] is None and r["steps"] == [] and ran == []

    # words that do not fit, a release too old, a server that cannot be asked: refused, nothing runs
    r = task.run(ctx, release = True, old_kernels = True)
    assert r["return"] == 1 and "Jetson Linux" in r["error"] and ran == []
    jetson_files(up, monkeypatch, tmp_path, release = "# R28 (release), REVISION: 2.1, GCID: 1\n")
    r = task.run(ctx, release = True)
    assert r["return"] == 1 and "32.3.1" in r["error"] and ran == []
    jetson_files(up, monkeypatch, tmp_path)

    def down(branch):
        raise OSError("no network")

    monkeypatch.setitem(up, "nvidia_branch_exists", down)
    r = task.run(ctx, release = True)
    assert r["return"] == 1 and "cannot be asked" in r["error"] and ran == []


def test_the_jetson_script_changes_only_the_release_of_nvidias_two_lines(up, tmp_path):
    """The sed line of jetson-upgrade.sh on a copy of the apt source: both deb lines to r32.7, nothing else."""
    import pathlib, re, shutil, subprocess
    if not shutil.which("sh"):
        pytest.skip("a POSIX sh")

    # the script runs on Jetson Linux, whose sed is GNU's: BSD sed (macOS) reads the word after -i as a suffix of a
    # backup file - its sed is taken only when it is GNU's, else brew's gsed, else the test is skipped
    def gnu(name):
        found = shutil.which(name)
        if not found:
            return ""
        v = subprocess.run([found, "--version"], capture_output = True, text = True, timeout = 30)
        return name if v.returncode == 0 and "GNU" in v.stdout else ""

    sed = gnu("sed") or gnu("gsed")
    if not sed:
        pytest.skip("GNU sed (the script is for Jetson Linux)")
    script = (pathlib.Path(up["JETSON_UPGRADE"])).read_text(encoding = "utf-8")
    line = next(x for x in script.splitlines() if x.startswith("sed -i -E "))
    source = tmp_path / "source.list"
    source.write_text(NANO_SOURCE + "# deb https://example.org/other r32.5 main\n")
    line = sed + line[len("sed"):]
    p = subprocess.run(["sh", "-c", line.replace('"$F"', '"' + source.as_posix() + '"').replace("$B", "r32.7")],
                       capture_output = True, text = True, timeout = 30)
    assert p.returncode == 0, p.stderr
    assert source.read_text() == NANO_SOURCE.replace("r32.5", "r32.7") + "# deb https://example.org/other r32.5 main\n"
