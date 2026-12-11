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
    assert names(steps) == ["update", "mounts aside", "configure", "upgrade", "kept back?", "mounts back", "reboot?"]
    assert cmd_of(steps, "update") == "apt-get update"
    assert cmd_of(steps, "upgrade").endswith(" upgrade") and "DEBIAN_FRONTEND=noninteractive" in cmd_of(steps, "upgrade")
    assert cmd_of(steps, "configure").endswith("dpkg --configure -a --force-confdef --force-confold")
    assert cmd_of(steps, "reboot?") == "test -f /var/run/reboot-required"
    update, aside, configure, upgrade, kept, back, probe = steps
    assert update[2] is True and upgrade[2] is True and probe[2] is False and probe[3] == "reboot?" and probe[4] == (0,)
    assert kept[1] == "apt list --upgradable" and kept[2] is False and kept[3] == "kept?"      # a probe, no sudo
    assert aside[2] is True and back[2] is True and back[3] == "restore"

    steps = up["plan"]("linux", {"package_manager": "apt-get"}, full = True, autoremove = True)
    assert names(steps) == ["update", "mounts aside", "configure", "upgrade", "autoremove", "mounts back", "reboot?"]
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
    assert names(steps) == ["update", "mounts aside", "configure", "upgrade", "kept back?", "mounts back", "reboot?",
                            "brew upgrade", "firmware refresh", "firmware update"]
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
    assert [s["name"] for s in r["steps"]] == ["update", "mounts aside", "configure", "upgrade", "mounts back"]
    assert "file-mounts.sh" in ran[1] and ran[1].endswith(" aside") and "file-mounts.sh" in ran[-1] and ran[-1].endswith(" back")
    assert all(line.startswith("sudo -n ") for line in ran)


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
    assert names(steps) == ["release before", "update", "mounts aside", "configure", "upgrade", "reboot first?", "upgrader",
                            "prompt", "release?", "release upgrade", "mounts back", "release after", "reboot?"]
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
    assert [s["name"] for s in r["steps"]] == ["release before", "update", "mounts aside", "configure", "upgrade",
                                              "reboot first?", "mounts back"]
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
    assert not any("setsid" in x for x in ran) and ran[-1].endswith(" back")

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
    assert names(steps) == ["update", "mounts aside", "old kernels", "configure", "upgrade", "kept back?", "mounts back", "reboot?"]
    step = next(s for s in steps if s[0] == "old kernels")
    assert step[1] == "sh -c " + shlex.quote(up["OLD_KERNELS"]) and step[2] is True and step[3] == "system"
    assert names(up["plan"]("linux", {"package_manager": "apt"}, old_kernels = True, root = True))[2] == "old kernels"
    assert "old kernels" not in names(up["plan"]("linux", {"package_manager": "dnf"}, old_kernels = True))
    assert names(up["plan"]("linux", {"package_manager": "apt-get"}, check = True, old_kernels = True)) == ["update", "check"]

    steps, why = up["plan_release"]({"id": "ubuntu", "package_manager": "apt-get"}, old_kernels = True)
    assert why is None
    assert names(steps)[:6] == ["release before", "update", "mounts aside", "old kernels", "configure", "upgrade"]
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
    assert [s["name"] for s in r["steps"]][:4] == ["update", "mounts aside", "old kernels", "configure"]
    assert r["steps"][2]["cmd"].startswith("sudo -n sh -c ")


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
