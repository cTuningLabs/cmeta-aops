# host - the login endpoints of a fleet

A **host** is one thing a command can be run on: an OS reachable over ssh (this machine included), a
WSL distro, a container, a phone over adb. A **machine** (category `machine`) is the asset it lives on -
one laptop carries a Windows host, a WSL host and a Docker host. The host points at its machine with
`machine: <cRef>`, and may be reached `via` another host (a container on a remote machine).

**A device that moves between machines** (a phone or a tablet plugged into whichever machine is at
hand) is still one machine and one host: the host is the Android OS on that device, the parent is only
the route to it. Its `via` is a **list** of candidate parents; `status`, `probe`, `run` and `restart` ask
every candidate at once, and among the parents whose adb lists the serial the one that saw it last
(`state.yaml`: `via_now`, `via_seen_at`) wins, then the declared order. adb on a parent is taken from
PATH, else from the copy cMeta set up as a tool (`cx tool run adb -q --con-`, which installs the
platform tools on first use). `status` shows the device `up ... via <parent> (moves)` or
`down ... (moves: <the candidates>)` - what each parent answered, with the time it took, is in the result
(`parents`) and under the row with `-d`. One host per machine-device pairing would duplicate the declared facts,
split the probed state and put something that changes into an alias; when the route matters for a
measurement, it is provenance of that run, not a second identity.

**A USB device** (`type: usb`: a development board, a debug probe, an accelerator stick) is a host too, so that
`cx host status` and `cx host ls` say which machine it is plugged into, the way they do for a phone. It runs no
command of its own: `run`, `ssh` and `restart` say so, and a program reaches it through its compute target. See
"USB devices" below.

Declared by hand in `_desc.yaml`; observed by `cx host probe` in `state.yaml` (never edited by hand).

## Naming

`<owner>-<machine>` for machines, `<machine>-<environment>` for hosts:

```
my-pc            my-pc-win   my-pc-wsl2   my-pc-docker-ubuntu24-amd64
lab-laptop                lab-laptop-ubuntu
lab-mac                  lab-mac-macos
my-phone         my-phone-android
my-azure-vm              my-azure-vm-ubuntu         
prod-azure-vm      prod-azure-vm-ubuntu
prod-vm-2   prod-vm-2-ubuntu
```

Nothing that changes (OS version, IP, Tailscale name) goes into an alias - those are fields. A docker host's
alias carries the architecture of its image (`-amd64`, `-arm64`): Docker Desktop runs several under emulation
and one machine may hold both (since 2026-10-08).

Renames use `cx host migrate <old> <new>` to preserve the host UID and leave an alias redirect.
Host fleet lists and selections skip redirect stubs; an explicit old alias resolves to the renamed host.
The Azure host was renamed on 2026-10-10; its underlying machine alias remains `prod-azure-vm`.

## Commands

```
cx host ls [--tags=ubuntu] [--machine=my-pc] [--type=ssh] [--status|--active] [--made]   (--made: the instances cMeta made, also for status)
                                      columns: HOST TYPE MACHINE (STATUS) OS SUDO DOCKER PODMAN CMETA AOPS PROBED
                                      (DOCKER/PODMAN: the client version the probe saw, "-" = not installed,
                                      "(daemon down)" = a Docker client without a running daemon)
cx host status [host] [-d] [--timeout=3] [--cmd_timeout=20] [--public_timeout=10]
                                      one line per host: HOST TYPE OS STATUS ADDRESS; -d (--details) adds TIME and, under a
                                      moving device, what each parent answered and how long it took
                                      here | up | stopped (a WSL distro between uses: wsl.exe starts it for the next command, so probe, sync, upgrade and restart take it) | down | missing | via <parent> down | timeout (...)
                                      an ssh host whose port THIS machine refuses to Python (WinError 10013: a local firewall, or a VPN
                                      with per-program split tunnelling that lets ssh out and not Python) is asked through its own ssh
                                      command ("exit" there, ~1 s): up | down (through ssh) | timeout (..., through ssh); never otherwise
                                      a failed login says why under the table ("why: <ssh's last line>", the row's "why")
cx host probe [host|selection]        -> state.yaml: OS, kernel, GPU, sudo, python, uv, cx, cMeta version/home, AOPS version, disk, repos
cx host show <host>                   _desc.yaml + state.yaml
cx host run <host> "<command>"        locally when the host is this machine, else ssh / wsl.exe / docker exec / adb shell
cx host run <host> -- <command words> the same, the words after "--" joined (cMeta parses none of them; a word with a space is quoted)
cx host run --tags=ubuntu "<command>" the same on a selection (--machine, --type, --all)
cx host run <host> --script=<file>    a local script on the host's shell stdin ("bash -l -s < file"; PowerShell: base64 lines on stdin, decoded as UTF-8 and run by an -EncodedCommand reader - never "-Command -")
cx host run <host> "<command>" --interactive   a terminal for the command (ssh -t / docker exec -it): it can ask its questions; needs a terminal here (not with --capture or --script)
cx host ssh <host> [--screen[=<name>]] [--x11] [--forward=1455,8080:80] [--dry_run]   interactive shell (also: shell, login)
cx host ssh <host> --as=<account>     the shell of ANOTHER account of the host (below: "Another account of a host")
cx host run <host> "<command>" --as=<account>   the command, or the --script, as that account
cx host screens <host|selection> [--quit=<name>]   the GNU Screen sessions there: name, pid, state, start time, window titles (read only; --quit ends one first)
                                      a host without cMeta (a testbed's frontend): its own GNU Screen lists them; neither there: said
cx host wait <host> --until="<shell condition>" [--every=30] [--timeout=3600]   wait on the host until the condition
                                      holds there (exit 0 of a POSIX shell command), in ONE login - a loop there, not a
                                      login from here for every try; a lost connection is tried again (5 in a row at most)
cx host key <host | <category>::<artifact>/<file>>   the key cx uses to reach the host, as this machine finds it, and the public key beside it (paths only)
cx host up|down <host>                WSL distro, container (created from its image on the first up), or "commands: up/down"
cx host destroy <instance> [--image] [--keep_artifact] [--force]   an instance cMeta made (get-host--docker / get-host--wsl): the container (or the WSL distribution and its disk), the artifact, with --image its image
cx host snapshot <instance> [--name=<name>] [--note=<text>]       the instance's state kept: docker/podman commit to cmeta/snapshot:<instance>-<name>, a WSL export next to its disk; recorded under "snapshots" in its _desc
cx host restore <instance> [--name=<snapshot>]                    the instance back to a snapshot (the last one by default): the container made again from the image, the distribution imported again
cx host restart <host> [--yes] [--no-wait] [--timeout=600] [--skip_after] [--skip_check] [--check_timeout=300] [--dry_run]   (also: reboot)
cx host sync [host|selection] [--repos=a,b] [--resync [--resync_mode=newer|path1|path2]] [--unlock] [--dry_run] [--skip_after] [--backup]
             [--progress] [--transfers=N]   a line every 10 s (files and bytes moved, %, speed, time left); N files at once (4, or the host's sync: transfers)
             [--conflicts=ask|ask-all|newer] [--resolve=suggested|here|host|newer|both|later|<file>] [--include_sessions]   a file both sides changed: see below
cx host conflicts [host|selection] [--repos=a] [--diff=<path>]    the files a sync stopped at, each with its suggestion; --diff: what differs in one
cx host push <host> <repo> --dirs=task/x/,tool/y/ [--dry_run] [--delete] [--index-]   then "cx repo reindex <repo>" on the host, so a new artifact is found there
cx host push <host> <local path> --to=<remote path>      a folder goes under --to, a single file lands AT --to (rclone copyto)
cx host pull <host> <remote file or folder> [--to=<local folder>] [--files=*.jsonl,steps.txt] [--dry_run]   the other way: host -> here (rclone copy --from_remote of rclone-to-ssh); nothing here is deleted
                                      (push and pull with -q set rclone up again when the cMeta cache was cleaned)
cx host push|pull <container | WSL instance> ...   an instance of this machine: the engine's own cp, or cp through wsl.exe (a push needs --to);
                                      a container that ANOTHER machine carries: one tar stream through that machine (the engine's "cp -" there
                                      reads or writes it on the connection), nothing written on it - for a carrier with a POSIX login shell
cx host backup <host> [--to=<folder>] [--dry_run] [--skip_commands]   what only the host has (its "backup:" block: config, state, secrets, scripts; root-only files through sudo)
                                      into <its machine artifact>/backup/<host>/<YYYYMMDD-HHMM>/ with backup.yaml
cx host restore <host> [--source=<backup folder>] [--into=<folder>] [--paths=a,b] [--dry_run] [--yes]   a backup back onto the host (the newest of its own by default,
                                      --source: another host's - a rebuilt VM), then "backup: commands: after_restore"; a production host needs --yes; --into: under a folder (a test)
cx host archive <host> [--dry_run] [--to=BACKUP1,BACKUP2] [--paths=~,/etc] [--exclude=~/.cache] [--keep=N] [--copy_only] [--check=no | --verify=no]
                                      the whole host as one dated <host>-<YYYYMMDD-HHMM>.tar.zst on this machine's drives (its "archive:" block),
                                      each step named ("step 2 of 4: ..."), a line every 10 s (share done, speed, time left - the check and the copies too);
                                      --copy_only: the newest one to the drives that were away; --check=no: not read back, the older archives kept
cx host archives [host|wildcard]      the drives attached here and, for every host with an "archive:" block, its archives on each of them and its last runs
cx host upgrade [host|selection] [--version=0.33.0] [--sync] [--restart [--yes] [--timeout=600]] [--dry_run]
                                      (sync, upgrade and restart probe the host again afterwards: "cx host ls" shows what is there now)
cx host upgrade <host> [--engine-] --system [--firmware] [--check]   the OS packages (and firmware) too: "cx task run upgrade-os" on the host
cx host upgrade <host> --engine- --system --full                       apt's dist-upgrade: also what a plain upgrade keeps back (a new kernel)
```

## Another account of a host

A host's record names ONE login (`access: user:`). A machine often has more accounts than that one - the account
that runs a site, with no password, no sudo and no key of its own: nobody signs in to it from outside, and its
administrator becomes it with `sudo`. `--as=<account>` does that step:

```console
cx host ssh my-server --as=site-runner                 # a login shell of that account, as "sudo -iu site-runner" gives
cx host run my-server "id -un" --as=site-runner        # a command as that account, from its home
cx host run my-server --script=check.sh --as=site-runner
```

- **An ssh host:** the login user of the record becomes the account with `sudo`, so that user must be allowed to. A
  command and a script run in the host's shell as the account, from its home (`/` when it has none), and `sudo` asks
  nothing (`sudo -n`): where it would want a password the command fails and says so. `cx host ssh` and `cx host run
  ... --interactive` have a terminal: there `sudo` may ask.
- **A WSL distro and a container** take an account themselves (`wsl.exe --user`, `exec -u`): no `sudo` is involved.
- **Not for** a Windows host, a phone, or this machine when it runs Windows; not together with `--screen`,
  `--project` or `--raw`. The name is checked before anything runs (letters, digits, `_`, `.`, `-`).
- Nothing is written into the host's record, and without the flag every command line is what it was.
- A record may name the other accounts of its machine - `users:`, a mapping by name (what each entry holds is read
  by whatever sets the machine up). `cx host ls -j` lists their names for every host (`accounts`): a page offers them
  beside the host's own login. `--as` takes any account of the host, declared or not.

## Persistent terminals with GNU Screen

```console
cx host ssh my-host --screen
cx host ssh my-host --screen=work
cxt run-ai --project="work::my-project" --on=my-host --on_screen
cxt run-ai --project="work::another-project" --on=my-host --on_screen=another-task
cx host screens my-host
```

`cx host screens <host> --quit=<name>` ends the session of that name there before listing what is left (Screen's `-X
quit`: its shell ends, and with it whatever ran inside - a run-ai session included; the records the run had written
stay). `cx host screens <host>` lists the screens of the host's user from here: name, pid, state (attached, detached), the
start time where Screen prints one, and the titles of the windows (a run-ai terminal shows its project) where Screen
answers `-Q` (4.2+). It asks the same Screen the terminals run with, installs nothing, and exits 0 also when there is
no session or no Screen ("no screens"); `--tags` / `--machine` / `--type` list several hosts, `-j` gives the rows.

A bare or explicitly empty `--screen` / `--screen=` uses `cx-host`. A bare or explicitly empty
`--on_screen` / `--on_screen=` uses the command's artifact alias (`run-ai` for
`cxt run-ai`). A name selects a screen belonging to the remote user on that host. Names contain 1-64 letters,
digits, underscores or hyphens and start with a letter or digit. Omit the flag to keep the usual shell/task behavior.

The first invocation creates the screen and starts its shell or task. Repeating it reconnects to that screen;
the new command, prompt and project are ignored while the existing session lives. The existing window titles
are printed before attaching, including a run-ai project's reference. Use distinct names for independent tasks.
Reattaching transfers the screen's display from its previous connection.

Closing SSH or hibernating the client leaves the remote programs running. Repeat the same command after
reconnecting. `Ctrl-a d` detaches deliberately. `exit` at the shell prompt closes its window; quitting an AI
harness normally lets run-ai save its records and finish. The screen ends with its last window. A later
invocation creates a new terminal; run-ai retains its normal conversation continuation rules.

GNU Screen is detected or installed through `tool/screen` on the target POSIX host (Linux/macOS, WSL or a
container); any version works. A Screen with `-Q` (4.2 or later) also lists the windows of an existing session before
attaching; an older one (macOS's own `/usr/bin/screen` is 4.00.03) answers `-Q` with its usage, so nothing is listed,
and creating, detaching and reattaching work the same (Apple's 4.00.03 accepts a reattach about a second after a
drop, no earlier - a real reconnect takes longer). Of several copies the newest is used (Homebrew's next to Apple's
on a Mac), for the session and for the list of its windows alike. An interactive terminal is required on the client. A native Windows target and Android are refused.
`--on_screen` cannot be combined with `--on_detach`, `--on_pull`, `--on_rm` or `--on_isolated`: disconnecting
from a terminal must not clean up an environment whose task is still running. A target reboot ends its screens.
Screen keeps terminal processes alive; concurrent sessions still share the host's files and repositories.

`cx host run my-host "my-command" --screen=my-task` uses the same behavior. A screen run does not support
capture, scripts on stdin, raw commands, timeouts or a host selection. Its return code describes the terminal
attachment; the task's own records describe its outcome.

A Windows batch launcher can pass an optional first argument as `--screen="%~1"`. With no argument the empty
value selects `cx-host`; an argument selects that name. Omit the flag entirely for an ordinary SSH shell.

## Status: what is checked, and how long it takes

Set `retired: true` in a host's `_desc.yaml` to keep its historical record without
checking its old endpoint. Both `cx host ls` and `cx host status` show `retired`;
`status` skips transport and project-server checks, and `--active` excludes it.
JSON rows include `retired: true`, including saved listings. A failed connection
or an alias containing `destroyed` does not declare retirement. Remove the flag
or set it to `false` when reusing a host with its new connection details.
The linked machine has its own `retired: true` declaration: retiring an OS host
does not automatically retire a machine that may still have other active hosts.

`status` (and `ls --status`) checks every host at once: an ssh host is a TCP connect to its port and sshd's
identification line (`--timeout`, 3 s): `up` when the line comes, `refused` when the port accepts and closes
without it (a wedged sshd, a source penalised by OpenSSH 9.8+), `no banner` when it stays silent - the last two
cannot run a command, whatever the port says; a WSL distro `wsl -l -v`; a container `docker inspect`; an adb device `adb devices` (a USB device the USB listing) on
its parent, through the parent's ssh when the parent is another machine - and a device that moves asks all
its candidate parents at once. Every check that runs a command is killed at `--cmd_timeout` (20 s) and
reported as `timeout (...)`: a hung adb server or ssh never holds the table. The table appears when the
slowest check has answered, so a warm fleet takes 2-3 s and a cold one (peers asleep behind Tailscale, adb
servers not yet started, Python and cMeta caches cold, the WSL service down) tens of seconds the first
time - that is the fleet waking up, not a check waiting. `-d` (`--details`, also for `ls --status`) adds a
TIME column and, for a moving device, the answer of each parent with its time, to see which host was slow;
`--cmd_timeout=120` gives a slow host a thorough chance. The result carries the same (`hosts[].status_time`,
`parents`). The OS column is the declared `os:` of the host (ubuntu, windows, macos, android); `ls` shows
the probed one. (The global `-v` is not the switch: `CMETA_VERBOSE=true` sits in the user's environment.)

A host named outright that is down is an error; in a selection it is skipped and reported.
`restart` asks y/N unless `--yes` or `-q`, reboots (`sudo -n shutdown -r now`; Windows `shutdown /r /t 5`;
WSL `wsl -t` + start; `docker restart`; `adb reboot`; or the host's `commands: restart` - a USB device has no
restart of its own, so it says so), waits until the
host answers again, then runs its `commands: after_restart` on it (the servers to bring up).

A host with `projects` is then waited for (since 2026-10-29): every project's server URL is checked on the host
and its `public` URLs from here, as `cx host status` does - once just before the restart, then every 15 s after
it until everything that answered before answers again or `--check_timeout` (300 s) runs out. The table of the
last check is printed, and a check that answered before and still does not makes the restart fail (exit code 1,
the projects named) - so does `cx host upgrade --restart`. A project that did not answer before the restart (a
server started on demand only, or one already broken) is printed with a note, not required. A launcher
that detaches returns 0 at once, so the exit code of `after_restart` says nothing about the servers: on 2026-10-28
a VM came back, its `_start.sh` returned 0, and one site's backend failed at every start, unseen for two days.
`--skip_check` restarts without the wait; `--skip_after` skips it too (no server was started).

`upgrade` replaces the engine under whatever runs on the host and never stops or restarts a server:
a running cserver keeps the modules it has loaded and reads every later import from the new tree (or
fails when `uv tool install --force` has removed the old one). The start scripts declared as
`after_restart` do not kill a running server either, so the full update of a host that runs servers is
**sync, then upgrade, then restart - in that order** (a reboot before the upgrade brings the servers up
on the old engine, and they would need a second one). `--sync` and `--restart` do the three steps per
host: `cx host upgrade my-azure-vm-ubuntu --sync --restart --yes`. The restart asks y/N like
`cx host restart`, happens only after a successful upgrade (including "already <version>"), and this
machine is never restarted when it is part of a selection. Services are not declared per host on purpose
(the user's decision, 2026-10-06): the reboot is the restart.

`--system` (and `--firmware`) upgrade the operating system too, before the engine: the public task
`upgrade-os` runs on the host (`cx task run upgrade-os -q [--firmware] [--check]`) and picks the OS's own
commands from what its host task detected - apt/dnf/zypper/pacman/apk on Linux, `softwareupdate` and
Homebrew on macOS, `winget upgrade --all` on Windows, fwupd for the firmware on Linux - with `sudo -n`,
so a host whose `state.sudo` is `password` is skipped with a note (run the task in a terminal on it, or
add a NOPASSWD rule). `--check` only lists what would be upgraded (no sudo needed where the OS allows;
apt's index refresh is then skipped with a note), `--engine-` leaves the engine alone, and the result line
carries the task's verdict, including whether the OS asks for a reboot: `OS: ubuntu (apt-get): update,
upgrade ok; a reboot is required` - then `--restart --yes`, or `cx host restart`.
`cx host upgrade lab-laptop-ubuntu --engine- --system --firmware --check` shows what is pending.

## _desc.yaml

```yaml
machine: machine,fc0812696c6a4145::lab-laptop,bca369ecc0aa4b0e
type: ssh                      # ssh | wsl | docker | adb | ios | usb
os: ubuntu
via: host,...::my-pc-win,...     # wsl / docker / adb / ios / usb only: the host that runs wsl.exe / docker / adb, the Mac, the machine a USB device is plugged into
via:                                     # or a LIST of candidate parents for a device that moves (adb, usb):
  - host,...::lab-thinkpad-ubuntu,...   #   tried after the one in state.yaml via_now, first that sees the serial wins
  - host,...::my-pc-win,...

access:
  hostname: lab-laptop       # the OS hostname: when it is the local one, commands run here without ssh
  address: lab-laptop.local  # DNS / Tailscale name or IP (ssh)
  user: user
  key: my.keys::ssh-lab/2025/id_ed25519_lab
                               # <category>::<artifact>/<file>, or a path: C:\keys\id_ed25519, ~/.ssh/id_ed25519, %USERPROFILE%\...
                               # a reference whose artifact is not on this machine: the copy a secret holds ("cx secret
                               # which"), else ~/.ssh/<file name> with a warning (see "Another orchestrator")
  port: 22                     # optional
  options: "-o ..."            # extra ssh flags, optional
  jump: host,...::bastion,...  # ssh through another ssh host (a bastion that lets no shell in), optional: that host's
                               # own ssh command (its key, user, port, options) becomes the ProxyCommand; the address
                               # is resolved there; status = the jump's status, then a login through it. Checked with
                               # status, run and probe (Grid'5000, 2026-12-06); push and sync build their ssh from
                               # the same parts. No path with spaces in the jump's command.
                               # A CHAIN (2026-12-27): the jump host may have a jump of its own (a bastion on the
                               # internet -> a machine of an office network -> the host), up to 8 of them, no loop.
                               # cMeta writes them into an ssh config file of this machine (state::local:host-jump-
                               # chains, <last jump host>.<batch|interactive>.ssh_config, made again from the records
                               # at every use), each opening the one before it from that file - nothing nested in
                               # quotes, so cmd.exe runs it too. A jump host's options there are -o Key=Value (and
                               # -4 -6 -A -C) only; its gate runs before the ssh that opens it. Status goes hop by
                               # hop (the first one's banner, a login on each one after it). Checked with status, run,
                               # an interactive ssh and push through two jump hosts from Windows (2026-12-27)
  relay:                       # optional (2026-12-28): another ssh host in front of this one, for a host whose owner
    host: home-box             # lets in some public addresses only (a bastion's allowlist), reached from elsewhere
    unless_from: [198.51.100.7]  # through a machine that has one of them. It forwards only (ssh -W): the keys stay on
    use: auto                  # this machine. It is a jump host when it applies: unless_from lists this machine's
                               # public addresses that reach the host directly (read once per process from
                               # address_url, https://api.ipify.org by default; an address that cannot be read is an
                               # error, never a guess); none listed = always; use: yes / no = always / never.
                               # "relay: <host>" alone = always. On the first host of a chain (not with jump); the
                               # host's status = the relay's, then its banner through the relay (no login on it)
  share: auto                  # ONE approved connection for every command (2026-12-26), optional: a gateway that asks for
                               # an approval at every login (a link to open in a browser) - "cx host connect <host>" in a
                               # window of its own opens it (approve there, keep the window open; --check, --stop), then
                               # every ssh of cMeta to the host goes through it and none logs in by itself (it stops at
                               # once while the connection is not open). auto: the system ssh's sharing on Linux / macOS;
                               # on Windows the ssh of a WSL distro (wsl, wsl:<distro>), else PuTTY's plink -share (plink)
                               # - Windows' own ssh cannot share a connection, Git's cannot pass a command through one.
                               # push / pull / sync go through it too (rclone's sftp: share wsl or ssh - plink carries
                               # commands only). Not with jump
  gate:                        # in a JUMP host's record, optional: cMeta's own pace of the new connections through it,
    gap: 1                     # shared by every cx process of this machine (files/gate.py runs before the jump's ssh in
    per_minute: 20             # the ProxyCommand, the starts in state::local:host-gate): gap seconds apart, at most
    max_wait: 300              # per_minute in any 60 s, a connection waits max_wait at most (its ssh waits that long
                               # too). Your setting for that gate, never guessed: a testbed's access machine closed a
                               # dozen logins at once, and a dozen more soon after, before any login (2026-12-06).
                               # A status asks a jump host's own status once for all the hosts behind it
  x11: true                    # ssh -X for "cx host ssh", optional
  shell: bash -l               # bash -l (default) | sh | powershell | cmd | none - wraps every command
  distro: ubuntu-24.04-on-usb-x        # wsl
  container: cmeta-ubuntu24-amd64            # docker (+ image, keepalive, run_args for the first "up"; engine: podman for a podman container)
  serial: R52Y80BXRAK                  # adb
  usb: {vendor: '0483', serial: '...'} # usb (see "USB devices")

cmeta:
  home: /home/user/CMETA
  install: uv-tool             # uv-tool | pip | editable (+ source) - drives "upgrade"
  extras: [server]             # uv-tool: the extras to keep on an upgrade (else read from uv's receipt of the tool)
  upgrade: uv tool upgrade cmeta       # or the literal command

sync:
  repos_path: /home/user/CMETA/repos   # optional; without it: <the cMeta home of the last probe>/repos (what "cx --version"
                               # reports there), else <cmeta: home>/repos, else ~/CMETA/repos; "cx host sync" says which
  default: git                 # bisync (two-way, rclone over ssh) | copy (one-way, never deletes) | git (pull --ff-only there) | none
  workdir: '%LOCALAPPDATA%\rclone\bisync-<name>'   # bisync listings and lock (default: bisync-<alias>)
  blacklist: [tmp*/, __pycache__/, .venv/, .git/, .claude/, __symlinks/, '*.sqlite-wal', '*.sqlite-shm', '*.sqlite-journal', '*.sqlite-maintenance.lock']
  repos:
    - ctuninglabs@cmeta-aops
    - myorg@my-private-repo: {method: copy}
    - myorg@my-lab: {blacklist: [runs/, my-lab.egg-info/]}
    - some-repo: {remote: /other/path, workdir: ...}
    - plugged-elsewhere: {local: D:/work/that-repo}     # a repository outside this machine's repositories folder (default: <repos folder>/<name>)
    - my-big-repo:             # a PARTIAL repository: only these artifacts travel (cRef patterns, see below)
        artifacts: [my.project::x/!AI, work::2026*, machine::*]
  after: [some command]        # run on the host after a sync that did something (a reindex is not needed: see below)

commands:                      # optional
  up: az vm start ...          # run locally: a cloud VM, a service
  down: az vm deallocate ...
  restart: ...                 # run locally, instead of the default reboot command
  after_restart:               # run ON THE HOST once it answers again (servers); let ssh return:
    - setsid nohup ~/work/start-server.sh > ~/cmeta-tests/server.log 2>&1 < /dev/null &

backup:                        # optional: what only this host has ("cx host backup", see below)
  paths:                       # on the host, relative to the login home (or absolute): a folder, a file, or a few files of a folder
    - CMETA/repos/local/config
    - CMETA/repos/local/state
    - {path: CMETA, files: ["__run_*.sh"]}
    - _start.sh
  sudo_paths:                  # root-only files and folders, read through sudo (passwordless) into a staging folder first
    - /etc/cloudflared/token
  exclude: ["**/__pycache__/**", "**/*.tmp"]   # rclone filter patterns left out of every folder
  keep: 10                     # dated backups kept per host (older ones removed after a successful one; default: all)
  commands:
    before: []                 # on the host before the copy (a dump, a stop)
    after_restore: [cx --reindex]   # on the host after "cx host restore" put the files back

requires: the USB drive        # free text, shown to agents
ai:                            # what an agent may do there (declared; the probe writes the observed "sudo" to state.yaml)
  workdir: /home/user/cmeta-tests
  sudo: passwordless
  do_not_touch: [/home/user/CMETA]
  disposable: true
  production: true
  notes: ...
```

## Project environments

A host can retain its global `cx` / cMeta home and also declare independent projects:

```yaml
projects:
  my-server:
    path: /home/user/projects/my-server
    venv: /home/user/projects/my-server/.venv
    cmeta:
      home: /home/user/projects/my-server/CMR
      install: pip
    server:
      url: http://127.0.0.1:8118/
      # expected_status: [200, 302]  # optional; default: any HTTP 200-399
      # ca: ~/projects/my-server/tls/site.crt
      #                               # optional, for an https url: the server's own certificate, a file ON THE HOST
      # public:                       # the same server as the world sees it, checked FROM the orchestrator
      #   - https://my-site.example/healthz
      # public_expected_status: [401] # optional; default: any HTTP 200-399 (a sign-in proxy answers 401)
      # start: setsid nohup ~/projects/my-server/start.sh > ~/cmeta-tests/my-server.log 2>&1 < /dev/null &
      #                               # optional: run ON THE HOST by "cx host up <host> --project=my-server"
      # stop: ~/projects/my-server/stop.sh
      #                               # optional: run ON THE HOST by "cx host down <host> --project=my-server"
    # sync: {repos_path: ..., default: copy, repos: [...], after: [...]}

  cserver:                       # a server of the host's GLOBAL cMeta: no venv; path and home are the host's
    path: /home/user/CMETA
    cmeta:
      home: /home/user/CMETA
    server:
      url: http://127.0.0.1:8004/
      expected_status: [200, 401]  # a password gate answers 401
      start: setsid nohup cx app run cserver --param.host=0.0.0.0 --param.port=8004 > ~/cmeta-tests/cserver.log 2>&1 < /dev/null &
```

`server.start` is the command that starts the server on the host. `cx host up <host> --project=<name>` runs it
there unless the server already answers, then checks `server.url` every 5 s until it answers or `--check_timeout`
(120 s; 0 = no wait) runs out; the host page of the cserver shows a Start button and the command for a server
that does not answer. Like an `after_restart` line, it must detach (`setsid nohup ... &` with its output
redirected), or ssh waits for the server. A project without a `venv` is a server of the host's global
environment: `probe` probes it with the host, and `--project` selects it only for `up` and `down` (it has no
environment of its own).

`server.stop` is the command that stops the server on the host. `cx host down <host> --project=<name>` runs it
there unless nothing answers at `server.url` already, then checks that URL every 2 s until nothing answers or
`--check_timeout` (30 s; 0 = no wait) runs out. The host itself is not touched: without `--project`, `down` stops
the host, as before. A server that answers with an error, or not in time, counts as running and is stopped. The
host page offers it as a Stop button beside Start.

### A server the host keeps: `server.run`

A server can declare its command **in the foreground** instead of a start and a stop command:

```yaml
projects:
  my-server:
    path: /home/user/projects/my-server
    cmeta:
      home: /home/user/CMETA
    server:
      url: http://127.0.0.1:8401/health
      run: cxt run-my-server --foreground      # its command in the foreground: the task start-after-restart keeps it
      # workdir: /home/user/work               # optional: the folder it starts in (default: the user's)
      # stop: cxt run-my-server --action=stop  # optional: also stops one that was started another way
```

The task [`start-after-restart`](../../task/start-after-restart/README.md) on the host then keeps that server under
the project's name: it starts it without a window, starts it again when it ends, stops it, and starts it after
every restart of the host, before anyone logs in, when that is switched on. No `start` or `stop` command is needed:

```bash
cx host up my-host --project=my-server              # cxt start-after-restart start --what=my-server, on the host
cx host up my-pc --project=my-server --window       # a Windows host: in a console window of its own, its output in it
cx host down my-host --project=my-server            # cxt start-after-restart stop --what=my-server
cx host autostart my-host                           # each kept server: on, off (registered) or not registered; running?
cx host autostart my-host on --project=my-server    # it starts after every restart
cx host autostart my-pc login --project=my-server   # a Windows host: when you log in there, in a window of its own
cx host autostart my-host off --project=my-server   # ... no longer (neither); a server that runs keeps running
```

- `down` runs the task's stop first. A server that still answers was started another way (by hand, by its own
  task): its `server.stop`, when it declares one, follows. A kept server that is down already has its supervisor
  stopped all the same: one that waits to start it again (a server that ends at once) would go on trying.
- `login` (a Windows host) starts the server when the user logs in there, in a console window of its own, in that
  user's session: what it opens shows on the desktop (a page that opens Far or a shell needs that). It is the user's
  own Run key, so no administrator is asked; it switches the start after a restart off, and `on` removes it: one or
  the other.
- The first `autostart ... on` of a server registers its start on the host. On Windows that needs an administrator
  there: Windows asks (UAC). After that `on` and `off` ask nothing. In the session without a login Windows cannot
  ask: the command then says what to run once in a terminal of that machine.
- A project that declares both `run` and `start` is a kept server: `start` is for a cmeta-aops from before 0.75.1
  that reads the same artifact.
- The ssh server of a host is kept the same way when its access says so (the portable OpenSSH server of
  `run-openssh`, not the system's own):

  ```yaml
  access:
    port: 2222
    server: start-after-restart      # cx host autostart my-host on|off --ssh
  ```

The host page of the cserver shows a kept server with the button **AutoStart on Boot** (or **Turn off autostart on
boot**) and, on a Windows host, **AutoStart at Login (window)** (or **Turn off autostart at login**) and a
**window** tick beside Start (Start, and its tick, show only while the server does not answer). The rows of `cx host
ls` carry `kept` and `run` for such a project, and `ssh_kept` for such a host.

`server.url` is checked on the host (through its ssh: a local address stays local); `server.public` lists the
URLs of the same server as the world sees them - a site behind a tunnel or a proxy - checked from this machine
by `status`, one line each under the project: `works` (HTTP 2xx or 3xx; a redirect is not followed, so a sign-in
page answers 303), `http <code>`, `timeout`, `unreachable`. A `server.url` that is not a loopback, private or
link-local address is checked from here the same way (the static sites). The host page of the cserver shows them
as links.

Those checks run at the same time as the checks of the hosts and wait `--public_timeout` (10 s) for an answer -
longer than a host's TCP probe, since a busy site, or a front server waiting for a stuck backend, answers in
seconds; `timeout` then says the seconds waited (`no answer within 10 s`). Each result keeps the `seconds` its
check took, and one that `works` but took more than 3 s is `slow` (`slow: 4.2 s` beside its line): the site
answers, late. The status words stay the ones above for every reader of them.

A site whose public address answers otherwise when all is well says which answers are the right ones:
`server.public_expected_status`, one status or a list, as `expected_status` is for the check on the host. A site
behind a sign-in proxy answers 401 to a request that carries no sign-in: that is such a site at work, not a broken
one. With `public_expected_status: [401]` its line reads `works`; every other answer reads `http <code>` - a 200
too, which there would say that the proxy no longer asks. List both (`[200, 401]`) where both are fine.

A server that answers over https with a certificate of its own - one that no authority signed, as a site behind a
proxy that pins its key has - names that certificate: `server.ca`, a file on the host (`~` is the home of the user
the check runs as). The check then trusts that file, and nothing else, for that server; the address in `server.url`
must be one the certificate names. Without `ca` such a server reads `down`, as every https address the host's own
authorities do not vouch for; a `ca` that cannot be read as a certificate reads `ca file unreadable`. For an http
address the file is not read.

`path`, `venv`, and `cmeta.home` are required. Use absolute paths. A named project does
not inherit the global cMeta upgrade command, sync repositories or restart commands.
POSIX and PowerShell shells support project environments; cmd-only and Android shells
do not. The project's `cx` must exist: a missing project/venv fails instead of falling
back to global cx. POSIX projects require the venv activation script; PowerShell uses
the venv's Scripts directory explicitly.

```text
cx host run <host> "cx --version" --project=my-server
cx host run <host> --script=inspect.sh --project=my-server
cx host probe <host> --project=my-server
cx host sync <host> --project=my-server --dry_run
cx host push <host> <repo> --dirs=category/example/ --project=my-server
cx host upgrade <host> --project=my-server --dry_run
cx host show <host> --project=my-server
```

Run/scripts, probes, sync after-hooks, push indexing and upgrades select the project's
working directory, venv and CMETA_HOME. A pip project upgrades through `uv pip install
--python <project interpreter>`; a literal `cmeta.upgrade` can override this. Without
`--project`, operations retain the existing global environment. A global `probe` also
probes declared projects, storing their observations under `state.yaml: projects`;
a selected project's probe preserves the global and other project observations.

Both `ls` and `status` show project lines beginning with `  * ` below their host.
Plain `ls` uses the last probe's server result. `status` and `ls --status` check HTTP
readiness live from the host, separately from SSH liveness, with bounded timeouts.
`--project=<name>` limits the child rows/checks to that project. JSON host rows include
a `projects` list. Readiness does not follow redirects or use HTTP proxies: a redirect
response can be healthy without accidentally checking another public server. HTTP
errors report `unhealthy`; connection failures report `down` or `timeout`; missing
server configuration reports `not configured`. The host needs Python for HTTP checks.
These checks never start a project and do not test external firewall reachability.

Reboots and OS/firmware upgrades remain host-wide. `upgrade --project` rejects
`--restart`, `--system`, and `--firmware`; use a separate whole-host command explicitly.
Interactive `ssh`, `up/down`, and `restart` remain host operations.

## Probe observations

`probe` writes `probed_at`, `hostname`, `os`, `kernel`, `arch`, `uptime`, `user`, `home`, `sudo`, `python`,
`uv`, `git`, `docker`, `cx`, `cmeta_version`, `cmeta_home`, `aops_version`, `disk`, `gpu`, `cpus` and `repos`
(per registered repository - `cx repo find`, plugged ones included; the folders under `<cMeta home>/repos`
when there is no `cx`: git branch/commit/date/changed files or `copy`, the `_cmr.yaml` `version` and
`artifact`). `aops_version` is the version of the cMeta AOPS repository (ctuninglabs@cmeta-aops, recognised
by its UID whatever its folder is called); `cx host ls` shows it as AOPS - `none` when a probed host has
no AOPS, `-` when the host was never probed.

`sudo` is what an unattended system upgrade needs to know: `passwordless` (`sudo -n true` works), `password`,
`none` (no sudo), `root`. Windows has no sudo - there it is `elevated` (the session holds an Administrator
token: true for an OpenSSH login of a member of Administrators, false for a UAC-limited desktop shell) or
`not elevated`; `windows_sudo: available` when "sudo for Windows" (11 24H2+) is enabled.

## Sync, push and the bisync baseline

`sync` is the declared method per repository. A **bisync** pair keeps a baseline (rclone's listings in
`workdir`); when one side was replaced behind rclone's back (a `git archive | tar`, a fresh clone), the
next run stops with "Safety abort: all files were changed" - run it once with `--resync` (`--resync_mode`:
`newer` = the newer file wins on each side, `path1` = this machine wins, `path2` = the host wins), as the
old `_7-resync-*.bat` did. A few directories once are a one-way **push** (`rclone copy` with an anchored
whitelist, `--dirs`).

`--dry_run` shows what would move and changes nothing (rclone `--dry-run`, `git fetch --dry-run`).

**The indexes follow the files** (since 2026-10-26). After a sync that moved files, the repository is reindexed
where its files changed, so a new artifact is found at once on both sides: on the host, `cx repo reindex <repo>`
(plugged there the first time, as a push does) after a `git` pull or a `copy`, and after a `bisync` when one of
rclone's listings of that side (before and after the run, in `workdir`) shows a changed meta file (`_cmeta.*`,
`_cmr.*`); on this machine, after a `bisync` whose listing of this side shows one: an artifact whose meta is new
or changed by itself (`cx <category> reindex <repo>:<alias>`, a fraction of a second), the whole repository
(`cx repo reindex`, seconds - 50 s for the largest on a Windows) when a meta is gone or `_cmr.*` changed. A sync
that moved no meta file - records, notes, code - touches no index. Each step prints an `INDEX (...)` line; a
reindex that fails is a warning (the files are there) with the command to run by hand. `sync: after:` is for
other commands (an older `after: [cx --reindex]` still works, and now rebuilds an index that is already current).

**The run finishes and proves it** (since 2026-10-26). A repository that fails does not stop the others: every
repository of every selected host is synced, the table says per repository what moved (`ok: 1213 to host`, `ok:
nothing to move`, `FAILED: ...`), the run ends with `STATUS: SUCCESS` or `STATUS: FAILED` in large letters with the
problems under it, and its exit code is 1 when anything needs a person. A failing bisync is repaired where the cure
is known and run again: a file another process holds (a SQLite lock, an open document - rclone cannot read it, copies
everything else, holds the deletions back and drops the pair's listings) is probed a few times and, when it stays held,
left out of a second run with the pre-run listings put back, so the deletions and the rest go through and the file is
one ordinary change at the next run - the result says `skipped this run, synced next time: <files>`, never a resync;
a stale lock is dropped; rclone's delete guard ("too many deletes (>50%)") is passed with
`--force` when the side that lost the files is still a repository (its `_cmr.*` there, not empty - the deleted
files are kept in the host's sync-backup artifact), never for a wiped or detached side; a new pair (nothing on the
host yet) is seeded from this machine; a transient error is tried again (`--retries`, 2). A pair whose baseline is
gone while both sides hold files is reported with the `--resync --resync_mode=path1|path2 --dry_run` to read and
run: which side wins is a person's call.

**A file both sides changed** (since 2026-11-17). A two-way sync looks at both sides before it changes anything:
the files changed since the pair's last good run, here and on the host (the host's by its own Python, without
rclone's full listing of both sides). A file changed on BOTH sides and different now is a conflict:

- one that loses nothing is settled and said (`SETTLED: ...`): the same bytes, a copy that is the beginning of the
  other or holds its every line (the other is an earlier state of the same file), a memory index (`MEMORY.md`, merged
  memory by memory);
- any other stops the run of that repository BEFORE anything is changed there, each shown with its two copies and a
  suggestion; the run ends with `STATUS: CONFLICTS`, exit code 1, and keeps the list beside the pair's listings
  (`cmeta-conflicts-<repository>.json`). `cx host conflicts` shows it again, `--diff=<path>` what differs in one file.

Decide, and sync again:

```
cx host sync my-host --repos=my-repo --resolve=suggested            # every one as suggested
cx host sync my-host --repos=my-repo --resolve=here                 # or host | newer | both | later, for every one shown
cx host sync my-host --repos=my-repo --resolve=<the JSON file>      # per file: "choice" filled in there
```

`here` / `host` put that side's copy on both sides, `both` keeps the newer under the name and the other beside it as
`<name>.conflict1`, `later` leaves the file as it is on each side (the next sync asks again). What a choice replaces
is kept first in the `sync-backup--<repository>` artifact of that side. A word decides the conflicts the stop showed;
the ones that lose nothing are settled as before.

`--conflicts` says how a conflict is met - `ask` (the default, above), `ask-all` (the ones that lose nothing wait
too), `newer` (the run never stops: the newer copy keeps the name and the other stays beside it as
`<name>.conflict1` on both sides). A machine's own default is the key `sync_conflicts` of the config artifact
`host`: `cx config set host --meta.sync_conflicts=newer`. Whatever the mode, rclone is told that the newer copy
keeps the name (`--conflict-resolve newer --conflict-loser num`), so a conflict the look could not see - a file
written with an old time - never loses its name on both sides, as rclone's own default does; in the asking modes
such a file is reported after the run (`STATUS: CONFLICTS`, both sides in step, the copy that lost beside it).

**Open sessions.** The folders of the run-ai sessions that are open on this machine or on the host are left out of
a run and said (`LEFT OUT: ...`): a session's own project and the `!AI` of the artifacts it may write - their files
are being written. The next sync after the session has ended carries them, each as one ordinary change. A session
says where it writes in its marker (`<project>/!AI/log/<stamp>.running`: host, process, `areas`); a marker counts
only while it is from after the machine's last start and its process did not begin after it was written, so a
marker a killed session left behind keeps nothing out. The session that runs the sync is never left out (run-ai
gives it `CMETA_RUN_AI_MARKER`); `--include_sessions` leaves none out.

**A run that fails leaves no name missing.** What rclone had renamed while it worked through the conflicts goes
back, each side its own copy; a file another process holds (it cannot be renamed or deleted: a database a program
keeps open) is left out of a second run and synced next time; the listings of the pair's last good run stay its
base (an abort renames them to `.lst-err`: they are put back). A `--resync` - which brings back every file deleted
on one side since the last good run - is asked for a new pair only. A run that was cut - rclone's process ended
from outside, the machine slept - is tried again by the same command.

**What an interrupted run leaves behind does not travel later.** Two things a run that did not end well leaves are
unknown to the pair's base, so the next run would carry each to the other side as a new file; the look finds them and
puts them aside first, into the sync backup of their own side (`LEFTOVER: ...`; nothing is deleted):

- rclone's temporary files of the transfers that were cut (`<name>.<8 hex>.partial`) - also between two attempts of
  one command;
- the copy the run had carried of a file that was deleted (or moved away) on its own side afterwards: it was on the
  other side when the interrupted run began (rclone's listings of that run, kept beside the base), it is gone from
  there now, and the copy is still exactly what was there then - so it follows the file it was copied from, instead
  of coming back. A copy that was changed since is that side's own work and stays.

`cx host ls` says in its SYNCED column when a
host's pairs were last in step (`ok 11-17 16:23`) and names a repository that is apart (`! my-repo (ok 11-13 20:09)`).

**The check.** After every sync the two sides are compared name by name and size by size (`rclone check
--size-only` with the sync's own filters, one way for a `copy`): `identical (2384)` in the CHECK column, or
`DIFFERENCES: 3 missing there, 1 differ` with the listing kept in the bisync workdir (`check-<repository>.txt`).
A difference right after a good sync is a file that changed during the run (the other side at work): the
repository is synced once more and compared again. Conflict copies (`<name>.conflict<n>`, the copy that lost of a
file changed on both sides) are counted (`3 conflict copies to look at`) until they are removed; the ones of a memory
index (`MEMORY.md`, two sessions each adding a line) are merged and settled on both sides by the run itself.
`--skip_check` turns the
check off (a few seconds per repository: one listing of both sides); a dry run never checks; `git` has no check
beyond its pull. On problems the run waits for Enter when a person is at the terminal, never with `-q` or
`--pause-`.

`--backup` keeps what a run overwrites or deletes: on each side of a bisync (on the host for a copy) the old file
goes, with its path inside the repository, to the result artifact `sync-backup--<repository>` of that side's `local`
repository, under `<the other side>/<run id>/` (rclone's `--backup-dir1` / `--backup-dir2`), as the named syncs of
`cxt sync` do on every run. The artifact is made here at the first run and listed by `cx result ls`; the host's copy
gets its `_cmeta` after a run that put files there, and the host's `local` repository is reindexed so that `cx result
ls` shows it there too. rclone makes a run folder only when a file goes there; nothing prunes them. It is the undo
of a repository that is not git: a sync that took a wrong file leaves its previous version there.

**Folders a run leaves behind.** rclone never lists, copies or deletes what the blacklist leaves out (SQLite side
files and locks, `__pycache__/`, `.venv/`, `tmp*/` ...), and it removes a folder only once it is empty: a folder
deleted on one side used to stay on the other when it still held such files (2026-11-12: `work/2026` of a
repository deleted here stayed on the host, kept by five SQLite side files of Codex). After every two-way run (not
a dry run, not a `--resync`) the folders it emptied of every file it carries - from rclone's listings before and after
the run - are looked at on each side: one still there with nothing but files the blacklist leaves out goes, whole,
into the run's folder of that side's `sync-backup--<repository>` artifact (with `--backup`, beside what the run
deleted from it), the host's side done by the host's own Python. A folder whose files changed in the last 10 minutes
(a program may be at work there) is looked at again by the next run (the list is kept beside the listings,
`<pair>.leftovers.json`); one that holds a file the sync carries (a partial repository's other artifacts) or a cMeta
artifact stays. The run prints a `LEFTOVERS (<side>): <folder>/ ...` line for each, and its line in the table names the
folders moved. The named syncs of `cxt sync` do the same after their runs (`cx host sync_leftovers`).

### A partial repository: `artifacts:`

A repository too big to copy (a personal one of hundreds of GB) can travel as a selection of its artifacts, two-way
like any other, with `artifacts:` in its sync entry (or `--artifacts="a;b"` on a push) - cRef patterns whose
aliases compare without case, `*` and `?` as wildcards:

```
my.project::cMeta/!AI      the !AI folder of that artifact, with its _cmeta and _desc (not the rest of it)
my.project::cmeta-aops     the whole artifact (it must exist on this machine)
work::2026*                every artifact of the category whose alias starts with 2026 - a folder glob through
                           the category's shard folders (work/2026/2026*), so an artifact made later on EITHER
                           side is in it
machine::*                 every artifact of that category
```

The repository's `_cmr.yaml` and the definitions of the categories it holds itself come along (an artifact found
in the folder of a nested repository - the engine's internal repository inside a source tree - is not one of
it), so the copy is a repository the host's cMeta indexes: the first sync or push plugs it there, later ones
reindex it. rclone filters by the anchored rules the patterns give (`--ignore-case`, as cMeta's aliases).

A **filtered bisync** is safe only while the filter stays the same - rclone's listings hold what it let through,
and other rules would read the difference as deletions. The rules depend on the patterns, not on which artifacts
exist, and `cx host sync` keeps the rules of the last run next to the listings (`cmeta-selection-<repo>.txt` in
the bisync workdir): a run whose rules changed - or the first one - stops and asks for one
`--resync --resync_mode=path1`. After every sync or push the host's copy gets `PARTIAL.md` at its root: what it
holds, from which machine, since when (outside the rules, so it never comes back). An artifact made on the host
outside the patterns stays there.

A partial repository is never pushed whole: `cx host push <host> <repo>` without `--dirs` takes its patterns.

A file whose **name is longer than the host holds** (255 bytes of UTF-8 on Linux and macOS: a title of 160
Cyrillic letters is 319 bytes) is refused there; the run that meets it leaves it out of that pair for good (the
names are kept next to the listings, `cmeta-long-names-<repo>.txt`), the verdict names it, the check does not count
it as a difference - renamed shorter, it syncs again.

### A repository of secrets

A repository whose `_cmr.yaml` says `secrets: true` (the `secret` category's identities and keys) is never synced -
`cx host sync` refuses it - and goes to a host only by name, on purpose:

```
cx host push <host> my-secrets --artifacts="secret::git-work-without-pass;secret::ssh-azure-x" --secrets
```

The folder there is made readable by the host's user alone first (`chmod 700`), then the secrets are copied,
the repository is plugged, and `cx secret check --fix` there makes every private key owner-only (rclone's sftp
does not keep a file's mode: the keys arrive as 664). The repository is not a registered repository of the host's
sync list: `push` finds it by its alias here and sends it to `<repos path>/<folder>` there.

## Backup and restore: what only the host has

A host's repositories come back from their sources (git, a bisync pair); what does not is what the host alone holds:
cMeta's own configuration artifacts there (`<home>/repos/local/config`), the state of its sites (accounts, API
keys, runtime data), the secrets its servers read, the scripts that start them, a tunnel token under `/etc`. The
host's `backup:` block names those paths and `cx host backup <host>` copies them, one way, into a dated folder of
the **machine artifact** the host belongs to - `<machine>/backup/<host alias>/<YYYYMMDD-HHMM>/` - with
`backup.yaml` saying what came, from where (the login home), how big it was and which mode it had - and, for a
folder, the mode of everything inside it (`modes`, up to 5,000 entries; GNU find's `-printf`), since the copy
itself keeps no mode. The machine artifact is the asset's record and a private repository on the orchestrating
machine, so the files of a rebuild sit next to it; a repository of secrets stays one (`secrets: true`: it is
never synced, see above).

- Relative paths are under the login home and land under `home/<path>` of the backup, absolute ones under
  `root/<path>`; a few files of a folder: `{path: CMETA, files: ["__run_*.sh"]}` (rclone include patterns).
- `sudo_paths` are copied by `sudo cp -a` into a staging folder the host's user owns, fetched, and the staging
  folder is removed again - the host needs passwordless sudo (`ai: sudo: passwordless`).
- `--dry_run` asks the host what each path is (a folder, a file, missing) and how big, copies nothing.
- `keep: N` removes the oldest dated backups beyond N after a successful one; without it every backup stays.

`cx host restore <host>` puts the newest backup of that host back where it came from - or `--source=<folder>`,
any backup folder: the backup of the host this one replaces, on a freshly set-up VM, once cMeta is installed
there and its repositories synced (the order of a rebuild: install cx, `cx host sync`, `cx host restore
--source=...`, then the host's `commands: after_restart`). Root-only paths go back through sudo; every recorded
mode is put back (a private key lands owner-only again, as it was); a folder that was empty on the host has no
copy in the backup and is made again, empty; then the host's `backup: commands: after_restore` run (`cx
--reindex` for the config artifacts).
`--into=<folder>` lands everything under that folder on the host instead (a look at what a backup holds, or a
test of the mechanics on a disposable host), with no sudo and no after commands; `--paths=a,b` restores a part. A
production host (`ai: production: true`) restores only with `--yes`. Nothing on the host is deleted by a restore:
what the backup does not hold stays as it is.

## Archive: the whole host on this machine's drives

`cx host backup` keeps what only the host has, small and file by file. `cx host archive <host>` keeps what a full
restore needs - the home with every cMeta home and site in it, `/etc`, `/var/www`, root's home, the crontabs - as one
file on the drives of the machine that runs it (USB drives of a laptop, usually two: the first gets the stream, the
next ones a copy). The host's `archive:` block says what and where:

    archive:
      paths: ['~', /etc, /var/www, /root, /var/spool/cron]   # these are the defaults; '~' quoted: a bare ~ is null in YAML (read as the home anyway)
      exclude: [~/.cache]
      to: [BACKUP1, BACKUP2]     # drive labels: the volume label on Windows, the filesystem label on Linux, the volume name on macOS
      keep: 1                    # archives kept per drive: 1 = the new one replaces the old one once it is checked
      every: 7d                  # how often it should run (the /backups page of cmeta-aops-ext2 colours its age)
      level: 3                   # zstd's level
      protect: my-admins-key     # locked for the holders of this key as it arrives (below); none: a plain archive

- **One stream, nothing written on the host.** `sudo tar` reads the paths there (owners as numbers, modes, links;
  tar and not zip, which keeps none of them; ACLs and extended attributes are not kept) and `zstd -T0` compresses
  them with all the host's cores. The stream comes over ssh straight into
  `<drive>/cmeta-backup/<host>/<host>-<YYYYMMDD-HHMM>.tar.zst.part` (`cmeta_backup` before 2026-12-11: a drive that
  has only that folder keeps it, a drive with both is refused): the many small files of a home travel as one
  stream instead of a round trip each, and a host with a full disk can still be archived. A path is there when
  tar will find it - the user sees it, or sudo does: one inside another account's home of mode 700 is archived
  (before 2026-12-15 it was missing). The paths missing on the host are named and left out; none there: nothing is sent.
- **A line every 10 s.** The size is estimated first (`du` of the paths, less the excluded ones); tar's checkpoints
  say how much it has read, so each line gives the percentage, the speed of the last 30 s and the time left. A drive
  with less than half the estimate free is refused before anything is sent.
- **Checked before anything old goes.** The archive is read back to its end (zstd frames and every tar header; a
  Python before 3.14 has no zstd and checks only that it is not empty: `checked: false`), its entries and bytes
  counted, and only then renamed from `.part`; a `.json` beside it holds what was read, its size, entries, sha256,
  tar's warnings and the restore command. Tar's exit 1 (a file changed while it was read - a log, a database) is a
  warning; 2 is a failure and nothing is kept. Each copy to the next drives is read back and compared by its sha256.
  Only then are the older archives of that host removed from each drive that holds the new one (`keep`).
- **Each step says its number** when it starts - `step 1 of 4: reading on the host ...`, `step 2 of 4: checking ...`,
  `step 3 of 4: copy to BACKUP2`, `step 4 of 4: copy to BACKUP2 read back ...` - and has its own lines every 10 s: the
  check says the share of the archive's file it has read back (a locked one: of the locked file), the speed and the
  time left, as the stream and the copies do (2026-12-14). The /backups page starts its bar again at each step.
- **`--check=no`** (or `--verify=no`, the same word: what the /backups page calls it) leaves the read-back of the new archive out (on a slow drive it takes as long as the stream). The
  archive is kept as it came and recorded as not checked (`checked: false` and `not_checked` in its `.json` and in the
  run), and the older archives of that host stay on every drive beside it: an archive nobody read back never replaces
  one that was. The next checked run removes them as `keep` says. The copies to the next drives are still compared by
  their sha256. A machine that archives itself is given the word too (an older cmeta-aops there ignores it and checks).
- **A drive that is away** is named; `cx host archive <host> --copy_only` copies the newest archive to it once it is
  attached.
- Every run is recorded in this machine's `state::local:host-archives` (`runs.json`): when, how long, how big, the
  drives, the warnings, the error - what `cx host archives` and the /backups page show.
- **The tools come from cMeta.** The machine that runs tar sets GNU tar and zstd up through cMeta's tools (`cx task
  run setup gnu-tar` and `zstd` there: found, else installed - the distribution's package, Homebrew's `gnu-tar` on
  macOS, whose own tar is bsdtar) and the script gets their paths; every run names them. A host without cMeta, or
  with an older cmeta-aops, takes them from its PATH, with a warning. The host needs passwordless sudo; this machine
  needs `ssh` and its drives.
- **A machine that archives itself** (`on_host: true` in the block: a fleet machine with its own backup drive): the
  command runs there - started here, its lines come back here - and writes onto that machine's drives, its runs
  recorded there (`cx host archives <host>` asks it). The /backups page runs one job per writing machine at a time.
- **Windows: the Python archiver.** A Windows machine that archives itself has no GNU tar: Python walks its paths and
  writes the archive with `tarfile` (zstd of Python 3.14, else the zstd tool of cMeta). The names are the paths
  without the colon of their drive (`C/Users/me/...`); junctions are not followed; OneDrive's online-only files stay
  where they are (reading one would download it); a file in use - the user's registry hive - is a warning (a shadow
  copy would need administrator rights). Its increments keep the files whose size or time changed since the chain's
  snapshot (`<host>-<chain>.snar`, its own: gzip JSON of every name with its size and time) and list what was removed
  in `.cmeta-archive/deleted.txt`, the increment's first member.
- **Incremental** (`incremental: true` in the block, or `--incremental=yes` for one run; off by default): GNU tar's
  `--listed-incremental`. A full archive starts a CHAIN (`<host>-<when>.tar.zst`); each later run adds an increment
  (`<host>-<chain>+<when>.tar.zst`) with only what changed since the chain's newest part, deletions recorded. tar's
  snapshot file (`<host>-<chain>.snar`) is kept with the chain on the drive: sent to the host for the next
  increment (in a private folder under /tmp - Linux's protected_regular forbids even root to open another user's
  file in /tmp itself), brought back updated once the increment is checked. A new full archive after `full_every`
  (30d by default), with `--full`, or when the newest archive has no snapshot file. `keep` counts chains, removed
  whole (full, increments, snapshot). A drive that was away is completed first - every part of the newest chain it
  lacks, in order. An increment's progress line says what it has read so far (no share of a whole).
- A dry run says what the run would make ("a full archive: the first of a new chain", "increment 3 of the chain of
  ...") and records its estimate; the next run expects the host's own last ratio and speed (else half the read
  size, and the last speed of another host as a rough guide) - `cx host archives` and the /backups page show it.
- The copy to the next drive is read back to its end with a line every 10 s too (it takes as long as the copy).

**A protected archive** - `protect: <key>` in the block (or `--protect=<key>` for one run; `--protect=no` for a run
that is not locked). The key is one of cMeta's own (`cx protection.key status`): a person's, or a team's - then
every holder of the team's key opens the archive.

- **Sealed as it arrives.** The stream is sealed on this machine while it comes in, into
  `<host>-<when>.tar.zst.locked` (the form of the task `lock-file`: a short description, then the content sealed
  as `cx protection` seals a file). Nothing plain is written here, not for a moment.
- **Nothing is asked to make it.** A key is made for the one archive and sealed once for the public half of each
  holder. So a run nobody watches locks its archive, on a machine that could not open it again. Who may open it
  is asked of cMeta's keys before anything is read; a key that nobody here could use is refused at once.
- **Checked through the lock.** The read-back check runs as for a plain archive, with the key of that one archive
  still in memory; then the key is forgotten. Copies, the pruning (`keep`) and the listings treat a locked archive
  as any other: the sha256 that a copy is compared by is the locked file's.
- **Increments work unchanged, and ask nothing.** The next increment needs the chain's snapshot, never an earlier
  archive. The snapshot lists every name of the host, so the one of a locked chain is kept in this machine's
  state (`state::local:host-archives`, `snapshots/`), never on a drive. When it is not there - another machine
  took over, the state was lost - the next run makes a new full archive by itself. A chain is of one kind: a
  locked run starts a chain of its own after a plain one, and a plain run after a locked one.
- **What a drive tells.** The `.json` beside a locked archive names its sizes, its times, the paths of the block
  and for whom it is locked - no file name of the host (tar's warning lines are left out).
- **Restore** is `cx host restore <host> --archive` as for any archive: one of the holders opens the chain with
  their own key and its passphrase, asked once. Each part is opened here piece by piece - every piece checked
  before it is passed on - and sent to the host: nothing plain is written on this machine on the way back either.
  `--identity=<person key>` names the key when it is not the one of who I am here.
- **A locked archive keeps its content secret; it does not say who made it.** Anybody who knows the holders'
  public halves can lock a file for them. This machine therefore keeps, in its own record of each run, the
  fingerprint of the key of the archive it made, and a restore refuses a part under that name whose key is another
  one (a file put in its place on the drive). A part this machine has no record of - made elsewhere, or long ago
  - is restored with a line that says so. (The check is made for ssh hosts; not yet for a Windows machine that
  restores its own archives through the untar task.)
- A machine that archives itself (`on_host`) locks with the keys that are on that machine: the holders' public
  halves must be there (`cx protection.key person <name> --public=<their public half>` puts one there).

**Restore** - `cx host restore <host> --archive`: the chain's parts in order (its full archive, then every increment,
each with `--listed-incremental=/dev/null` so that what was deleted between them is deleted again), streamed from a
drive here into the host's `zstd | tar` - both set up by cMeta there - with a line every 10 s:

    cx host restore my-vm --archive --dry_run                          # the parts, where they would go
    cx host restore my-vm --archive --into=cmeta-restore/look          # under the host user's home: a look
    cx host restore my-vm --archive --paths=~/work --into=cmeta-restore/work   # only that folder
    cx host restore my-vm --archive=my-vm-20261110-0800+20261112-0800.tar.zst --into=/tmp/r   # the chain up to that part
    cx host restore my-vm --archive --until=20261111 --yes             # in place, as it was on that day

Into a folder, tar runs as the host's user: the files - and the whole folder - are that user's (modes kept). In place
(`/`) only with `--yes`, through sudo: owners and modes as they were, and the increments' deletions applied. A machine
that archives itself restores from its own drives (the command runs there); a Windows one through the untar task.
The /backups page has a Restore button per host: the part, a folder or in place (behind "I am sure"), some paths, a
dry run first.

By hand, on any machine that holds the parts (zstd and tar set up by cMeta; the Python archiver's parts by Python;
locked parts with `--identity=<person key>` when it is not who I am there - the passphrase is asked once):

    cx task run untar <host>-<chain>+<when>.tar.zst --chain --directory=restore            # the chain up to that part
    cx task run untar <host>-<chain>.tar.zst --chain --until=20261120 --directory=restore   # up to a day
    for a in <host>-<chain>.tar.zst <host>-<chain>+*.tar.zst; do zstd -dc $a | ssh <host> "sudo tar -xpf - --listed-incremental=/dev/null --numeric-owner -C /"; done

## USB devices

A board on a machine's USB is declared by what that machine's USB listing shows of it - its vendor id and its
serial number, the product id when only one product of the vendor is meant - and is reached through that machine
(`via:`: one parent, or a list of candidates for a board that moves between machines):

```yaml
machine: machine,...::lab-board-1,...
type: usb
os: none                       # bare metal: the OS column says so
via:                           # the machines it may be plugged into, asked all at once
  - host,...::lab-laptop-win,...
  - host,...::lab-pc-ubuntu,...
access:
  usb:
    vendor: '0483'             # 4 hex digits, QUOTED: YAML reads a bare 0x0483 or 1155 as a number (refused)
    product: '374b'            # optional
    serial: 'ABCD00001111222233334444'   # as the parent lists it; compared without regard to case
```

`status` lists the USB devices present on each candidate parent - Windows `Get-PnpDevice -PresentOnly`
(`USB\VID_xxxx&PID_yyyy\<serial>`), Linux the `idVendor`, `idProduct`, `serial` and `product` files of
`/sys/bus/usb/devices/*`, macOS `ioreg -p IOUSB -l` - once per parent for the whole table. The board is `up` where
its serial is listed (`usb 0483:<serial> via <parent> (moves)`), else `down`, and the parent that saw it is kept in
`state.yaml` (`via_now`, `via_seen_at`) as for a phone. Which listing a parent gives comes from its shell
(PowerShell or cmd: Windows), then the kernel its last probe recorded, then its declared `os:`; a parent that none of
these describes is reported, not guessed. A host without a serial says `no serial declared (connected: <vendor>:<product>
<serial>, ...)` - any board of that vendor would do, so it is never `up`.

A device that reports **no serial number** (an accelerator stick) declares `serial: none` with its product id; it is
`up` when one device with these ids is plugged in, and two of them cannot be told apart (`several connected, no
serial tells them apart (...)`, and the probe refuses). A device that shows **other ids in another state** - a boot
loader before its firmware is loaded - lists them under `also:`; it is found by either, and the probe records by which
(`usb: state:`):

```yaml
access:
  usb:
    vendor: 'aa01'             # the ids it shows when it runs
    product: '0002'
    serial: none               # it has none: the ids alone say which device it is
    also:                      # the ids it shows before its firmware is loaded
      - {vendor: 'bb03', product: '0004', state: firmware not loaded}
``` `probe` records what the listing says
of it (`usb:` vendor, product, serial, name, and `probed_via`). `run`, `ssh` and `restart` refuse it: flashing,
resetting and running a program on a board belong to its compute target, which knows the board's tools
(`cx program run <program> --compute=<target> --use.target--<target>.device=<machine>`).

## Drivers

Every verb is built on four primitives per type - status, up/down, run, push/pull - so a new access
type is one more branch in `_cmd_run`, `_status`, `_up_one`, `_down_one` of `api/v1.py`. Commands are
wrapped in the host's shell: `bash -l -c '...'` through ssh (the remote shell parses it), `bash -l -c "..."`
for a local Windows process (wsl.exe, docker, adb get their arguments from cmd.exe, which only groups with
double quotes). On Windows a remote command holding a double quote (or `^`, `%`) is sent on the host shell's
stdin from a temporary script instead - cmd.exe toggles its quoting on every `"`, so a `|` behind one would
run locally. Keep commands simple; anything with quotes of its own is better off in `--script` (in PowerShell
write `--script=$path`, not `--script=(...)`, which PowerShell splits into two arguments). The cMeta CLI
parser also reads `-la` or `*` inside a quoted command as its own flags - the same answer: `--script`.

A Windows host with an OpenSSH server is `type: ssh` with `shell: powershell` (untested until one exists).

## WSL and Docker hosts (tested 2026-10-06 on my-pc)

Both are reached through the host that runs `wsl.exe` / `docker` (`via:`); when that host is this machine
the commands run directly, otherwise through its ssh.

**WSL** (`type: wsl`, `access: {distro, user, shell}`): `status` parses `wsl -l -v` (missing | down | up);
`up` = `wsl -d <distro> -- true`, `down` = `wsl -t <distro>` (refused while someone has a session open in the distro - a terminal tab, another `cx host run`; Docker Desktop's integration does not count - since the stop would end it; `--force` ends it with the distro), `restart` = both; `run` = `wsl -d <distro>
--user <user> -- bash -l -c "..."`; `probe` = the same with `bash -l -s < probe.sh`. The distro of the main
PC lives on the USB drive (`requires:`), sees the Windows repositories through `/mnt/d` (so `sync: none`)
and reports `sudo: password` - `user` is not in its sudoers without a password (the ThinkPads' script
`1a-current-user-to-sudoers-without-password.sh` would change that). Its cMeta is a pip install in
`/home/user/work999/.venv` (`cmeta: install: pip` + the literal `upgrade:` command).

**Docker** (`type: docker`, `access: {container, image, keepalive, run_args, user, shell, engine}`; `engine:
podman` makes every command below a podman one - the two engines share the words): `status` =
`docker inspect` (missing | down | up); the first `up` creates the container from `image` with
`docker run -d --name <container> <run_args> <image> <keepalive>` (default `sleep infinity`), later `up`/`down`/
`restart` = `docker start/stop/restart`; `run` = `docker exec <container> bash -l -c "..."`, `probe` adds `-i`
for stdin. The container keeps its files across stop/start; `docker rm <container>` throws it away and the
next `up` creates a fresh one. A plain `ubuntu:24.04` has no python3 and no `cx` (the probe shows `cMeta -`):
for cMeta work use one of the `cmeta/host-ubuntu:24.04-cmetalocal-*` images as `image:`, or install inside
with `cx host run`. Inside the container the user is `root` (`sudo: root`). `--gpus all` goes into
`run_args` (Docker Desktop on the main PC supports it). Docker Desktop itself lives on the USB drive and is
started by the user, never by `cx host up`.

**after_restart commands** run through ssh: a script that starts servers must detach, or ssh waits for the
servers' stdout. `nohup ... &` alone is not enough when the script's stdout is a pipe (no terminal, so nohup
does not redirect); write `setsid nohup bash <script> > <log> 2>&1 < /dev/null &`, or make the script redirect.
The `bash` matters: a script without a `#!` line is run by bash when typed as `./script` in an interactive
bash, but `nohup`'s exec of it fails and falls back to `/bin/sh` - dash on Ubuntu, no `pushd`, different
quoting (seen on a server: every line "not found", no servers after the reboot).

## Another orchestrator

The artifacts are not tied to one machine: whichever machine runs `cx host` sees the host whose
`access.hostname` is its own as "here" and reaches the others over ssh. For that it needs the repository
with the host artifacts, `cx`, `rclone` (set up by the first sync) and the keys.

**The keys of another orchestrator** (since 2026-10-22). A host names its key by a reference into a private
repository (`key: my.keys::ssh-x/2026/id_ed25519`) that stays on the first machine. The second one gets the
`secret` artifacts that hold copies of those keys - their `files.from` names the referenced folder and
`files.names` the file - pushed once with `--secrets` (above). `cx host` then finds a key whose artifact is not
there through `cx secret which <the reference>`; a key without such a secret falls back, as before, to
`~/.ssh/<file name>`, with a warning (names in `~/.ssh` can collide). `cx host key <host>` shows which file this
machine would use and the public key beside it, and `cx task run run-openssh --host=<host>` on the machine that host
artifact describes allows exactly that public key: a worker serves the fleet with the key the fleet reaches it with,
whichever orchestrator starts it.

**Its known hosts.** The new machine has never seen the servers' host keys, and a batch ssh refuses an unknown
host ("Host key verification failed") - before any key is tried. Compare what it sees
(`ssh-keyscan -t ed25519 <address> | ssh-keygen -lf -`) with the fingerprint the first machine trusts
(`ssh-keygen -lF <address>`) and add only a key that matches; never `StrictHostKeyChecking=no`.

**The orchestrator's own repositories.** The second machine works on a partial copy of the first one's private
repository (`artifacts:`, above) and keeps its own `local` repository (its cache, its test sessions). The first
machine stays the hub that runs the syncs and holds the git clones: what the second one changes comes back by
bisync.
